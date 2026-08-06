"""Explainable Surabaya location resolution owned outside the AI pipeline."""

from __future__ import annotations

import asyncio
from difflib import SequenceMatcher
import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx
import yaml
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import ModelPrediction, PredictionLocation
from app.modules.geospatial.schemas import GeocodeCandidate


SURABAYA_BOUNDS = (-7.36, -7.14, 112.57, 112.88)  # south, north, west, east
MIN_RESOLUTION_CONFIDENCE = 0.80
AMBIGUITY_MARGIN = 0.06
AREA_ONLY_TYPES = {
    "administrative", "district", "village", "suburb", "neighbourhood",
    "city_district", "municipality", "city", "town", "quarter",
}
APPROXIMATE_LINEAR_TYPES = {
    "street", "road", "highway", "residential", "pedestrian", "service",
    "primary", "secondary", "tertiary", "unclassified", "living_street",
}
_GENERIC_LOCATION_TOKENS = {
    "di", "nang", "dekat", "sekitar", "area", "lokasi", "alamat", "tempat",
    "jalan", "raya", "gang", "kota", "surabaya", "daerah", "wilayah",
}
_POLLUTED_TAIL = re.compile(
    r"\s+(?:mohon|tolong|harap|minta|pak|cak|bang|yang|agar|apakah|kenapa|"
    r"jalannya|sudah|selama|perlu|rusak|berlubang|ambles|macet|banjir|"
    r"tergenang|sampah|bocor|bau|mampet|tersumbat|gelap|mati|parah|"
    r"membahayakan|segera|belum|tidak|sering|iku|iki|garai|bikin|nemu|"
    r"wes|gak|gk|ga|tdk|ndak|ora|kalo|klo|monggo|mosok|nak|koyo[k]?|"
    r"sekok|hancur|mual|kapan|lebar|sempit|bisa|juga|jd|karena|satu|"
    r"ditindak|dicek|diratakan|diperbaiki|semoga[h]?|ini|itu|piye|"
    r"makin|mengila|mengakibat|merugi|klu|sore|pagi|bnyk|lampu|"
    r"sdh|warga|setempat|langsung|rata|dgn|tanah|bagaiman|lapak|"
    r"sekok|ono|sing|lewat|kono|ujung|dulu|tapi|sekarang|dr|"
    r"saya|kami|kita|tp|jg|yg|utk|dgn|dlm|tgl|krn|tsb|dg|"
    r"di\s+(?:biar|resmikan|tertibkan)|alih|fungsi)\b"
)
_nominatim_lock = asyncio.Lock()
_last_nominatim_request = 0.0


def normalize_location_text(value: str | None) -> str:
    """Normalize common street spellings and Javanese prefixes."""
    if not value:
        return ""
    text = unicodedata.normalize("NFKC", value).strip().casefold()
    # Javanese/informal street abbreviations
    text = re.sub(r"\b(?:dj?l|jln)\.?\b", "jalan", text)
    text = re.sub(r"\bjl\.?\b", "jalan", text)
    text = re.sub(r"\bkec\.?\b", "kecamatan", text)
    text = re.sub(r"\bkel\.?\b", "kelurahan", text)
    text = re.sub(r"[^\w\s'-]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # Strip leading location-type prefixes (Indonesian + Javanese)
    text = re.sub(r"^(?:lokasi|alamat|tempat)\s*(?:di\s+|nang\s+)?", "", text)
    text = re.sub(r"^(?:di|nang|daerah|wilayah|dekat|sekitar|area|sekitaran|seputar)\s+", "", text)
    # Strip spatial qualifiers: "depan", "belakang", "samping", "parkiran", etc.
    text = re.sub(
        r"^(?:depan|belakang|samping|sebelah|pojok|perempatan|bundaran|flyover|"
        r"parkiran|parkir|halaman|halte|terminal|stasiun|pelabuhan|bandara|rm|rumah\s*makan)\s+",
        "", text,
    )
    # If "parkiran" or "depan" stripped the prefix, try again for chained qualifiers
    text = re.sub(r"^(?:di|nang|dekat|sekitar|area)\s+", "", text)
    # Strip direction qualifiers: "arah", "menuju"
    arah = re.search(r"\s+(?:arah|menuju|ke arah|sampai|ke\s)\s+", text)
    if arah and arah.start() >= 3:
        text = text[:arah.start()].strip()
    # Legacy extractors sometimes captured the request/problem sentence after
    # a place (for example "Jl. Apakah selama ini sudah ada tindakan").
    tail = _POLLUTED_TAIL.search(text)
    if tail and tail.start() >= 5:
        text = text[:tail.start()].strip()
    text = re.sub(r"\s*,?\s*(?:kota\s+)?surabaya$", "", text).strip()
    # If text is still suspiciously long (>60 chars), try to extract just
    # the first few meaningful tokens as the core location name.
    if len(text) > 60:
        # Take up to the first 5 words as the location core
        words = text.split()[:5]
        text = " ".join(words)
        # Reapply tail cleanup on the shortened text
        tail2 = _POLLUTED_TAIL.search(text)
        if tail2 and tail2.start() >= 5:
            text = text[:tail2.start()].strip()
    if not text or set(text.split()) <= _GENERIC_LOCATION_TOKENS:
        return ""
    return text


def _inside_surabaya(lat: float, lon: float) -> bool:
    south, north, west, east = SURABAYA_BOUNDS
    return south <= lat <= north and west <= lon <= east


class GeospatialService:
    """Resolve textual mentions using a curated gazetteer, then Nominatim."""

    # Aliases that are also common Indonesian words. These require a
    # location-context prefix (jl, jalan, di, daerah, kecamatan, dll)
    # to be accepted as a location match.
    _AMBIGUOUS_ALIASES: frozenset[str] = frozenset({
        "sepanjang",   # "along" in Indonesian
        "pemuda",      # "youth" in Indonesian  
        "darmo",       # common personal name
        "kutai",       # could refer to Kalimantan
        "pacarkeling", # compound that could be misread
    })
    _LOCATION_PREFIXES = re.compile(
        r"(?:^|[\s,.;!(])"                    # start of text or whitespace/punctuation
        r"(?:di|jl\.?|jalan|daerah|kec\.?|"
        r"kecamatan|kel\.?|kelurahan|"
        r"raya|wilayah|gang|gg\.?|"
        r"depan|belakang|dekat|sekitar|"
        r"kawasan|area|daerah|kampung|"
        r"rw|rt|sby)"
        r"\s+",
        re.IGNORECASE,
    )

    def __init__(self, db: Session | None = None, settings: Settings | None = None, *, external_enabled: bool | None = None):
        self.db = db
        self.settings = settings
        if external_enabled is None:
            external_enabled = bool(settings and settings.external_geocoding_enabled)
        self.external_enabled = bool(external_enabled)
        root = settings.project_root if settings else Path(__file__).resolve().parents[3]
        path = root / "config" / "surabaya_gazetteer.yaml"
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        self.entries: list[dict[str, Any]] = list(payload.get("places") or [])
        self.last_lookup_status = "NOT_REQUESTED"
        
        # Build alias index for deep text scanning
        self._alias_index: list[tuple[str, dict[str, Any]]] = []
        for entry in self.entries:
            names = [entry.get("name", ""), *(entry.get("aliases") or [])]
            for name in names:
                if name and len(name) >= 4:
                    self._alias_index.append((name.lower(), entry))
        self._alias_index.sort(key=lambda x: len(x[0]), reverse=True)

    def _find_location_in_raw_text(self, text: str) -> tuple[str, dict[str, Any]] | None:
        """Scan raw comment text for the best gazetteer match.

        Returns (matched_alias, gazetteer_entry) for the longest (most specific)
        alias found, or None if no match.  This is a fallback for comments
        whose AI output lacks location_mentions.

        Accuracy safeguards:
        - Word boundary checking prevents partial-word matches
        - Ambiguous aliases (words that are also common Indonesian words)
          require a location-context prefix (jl, di, daerah, etc.)
        - Longest-match-first strategy picks the most specific location
        """
        if not text:
            return None
        text_lower = text.lower()
        seen_names: set[str] = set()
        for alias, entry in self._alias_index:
            # Word boundary check: alias must not be a substring of a larger word
            pos = text_lower.find(alias)
            if pos == -1:
                continue

            # Check left boundary: must be start-of-string or non-alphanumeric
            if pos > 0 and text_lower[pos - 1].isalnum():
                continue
            # Check right boundary: must be end-of-string or non-alphanumeric
            end = pos + len(alias)
            if end < len(text_lower) and text_lower[end].isalnum():
                continue

            name = entry["name"]
            if name in seen_names:
                continue

            # Ambiguous alias check: require location context prefix
            if alias in self._AMBIGUOUS_ALIASES:
                # Look for a location prefix before this alias
                prefix_region = text_lower[max(0, pos - 30):pos]
                if not self._LOCATION_PREFIXES.search(prefix_region):
                    seen_names.add(name)  # Skip but mark as seen
                    continue

            return (alias, entry)  # First match = longest alias
        return None

    def _local_candidates(self, location_text: str) -> list[GeocodeCandidate]:
        normalized = normalize_location_text(location_text)
        if not normalized:
            return []
        exact: list[GeocodeCandidate] = []
        fuzzy: list[tuple[float, dict[str, Any]]] = []
        for entry in self.entries:
            names = [entry.get("name", ""), *(entry.get("aliases") or [])]
            normalized_names = [normalize_location_text(name) for name in names if name]
            matched = next((name for name in normalized_names if normalized == name), None)
            if matched:
                exact.append(self._entry_candidate(location_text, entry, 0.99))
                continue
            # Typo tolerance is deliberately narrow: the query and gazetteer
            # name must have the same token count. Extra qualifiers such as
            # "Ngagel Jaya Selatan" therefore cannot collapse to "Ngagel".
            ratios = [
                SequenceMatcher(None, normalized, name).ratio()
                for name in normalized_names
                if len(name) >= 5 and len(normalized.split()) == len(name.split())
            ]
            if ratios:
                fuzzy.append((max(ratios), entry))
        if exact:
            return _deduplicate_candidates(exact)[:3]
        fuzzy.sort(key=lambda item: item[0], reverse=True)
        return _deduplicate_candidates([
            self._entry_candidate(location_text, entry, round(score * 0.90, 3))
            for score, entry in fuzzy[:3]
            if score >= 0.90
        ])

    @staticmethod
    def _entry_candidate(location_text: str, entry: dict[str, Any], confidence: float) -> GeocodeCandidate:
        return GeocodeCandidate(
            query=location_text,
            normalized_query=normalize_location_text(location_text),
            display_name=f"{entry['name']}, Kota Surabaya",
            latitude=float(entry["latitude"]),
            longitude=float(entry["longitude"]),
            provider="local_gazetteer",
            match_type=entry.get("type"),
            administrative_boundary="Kota Surabaya",
            confidence=confidence,
        )

    async def candidates(self, location_text: str) -> list[GeocodeCandidate]:
        normalized = normalize_location_text(location_text)
        if not normalized:
            self.last_lookup_status = "NO_MENTION"
            return []
        local = self._local_candidates(location_text)
        if local:
            results = [item for item in local if _inside_surabaya(item.latitude, item.longitude)]
            self.last_lookup_status = "CANDIDATES_FOUND" if results else "NOT_FOUND"
            return results
        if not self.external_enabled:
            self.last_lookup_status = "EXTERNAL_DISABLED"
            return []
        return await self._nominatim_candidates(location_text)

    async def _nominatim_candidates(self, location_text: str) -> list[GeocodeCandidate]:
        global _last_nominatim_request
        query = location_text.strip()
        if "surabaya" not in query.casefold():
            query = f"{query}, Surabaya"
        try:
            async with _nominatim_lock:
                loop = asyncio.get_running_loop()
                wait_for = 1.05 - (loop.time() - _last_nominatim_request)
                if wait_for > 0:
                    await asyncio.sleep(wait_for)
                async with httpx.AsyncClient(
                    timeout=12,
                    headers={
                        "User-Agent": "SurabayaSambat/1.0 (local civic dashboard)",
                        "Accept-Language": "id,en;q=0.7",
                    },
                ) as client:
                    response = await client.get(
                        "https://nominatim.openstreetmap.org/search",
                        params={
                            "q": query,
                            "format": "jsonv2",
                            "limit": 5,
                            "addressdetails": 1,
                            "countrycodes": "id",
                            "viewbox": "112.57,-7.14,112.88,-7.36",
                            "bounded": 1,
                        },
                    )
                _last_nominatim_request = loop.time()
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError, TypeError):
            self.last_lookup_status = "GEOCODER_ERROR"
            return []

        results: list[GeocodeCandidate] = []
        normalized = normalize_location_text(location_text)
        for item in payload if isinstance(payload, list) else []:
            try:
                lat, lon = float(item["lat"]), float(item["lon"])
            except (KeyError, TypeError, ValueError):
                continue
            if not _inside_surabaya(lat, lon):
                continue
            address = item.get("address") if isinstance(item.get("address"), dict) else {}
            admin_parts = " ".join(str(address.get(key) or "") for key in (
                "city", "municipality", "county", "city_district", "state_district"
            )).casefold()
            display_name = str(item.get("display_name") or "")
            if "surabaya" not in admin_parts and "surabaya" not in display_name.casefold():
                continue
            candidate_name = str(item.get("name") or display_name.split(",", 1)[0])
            similarity = SequenceMatcher(None, normalized, normalize_location_text(candidate_name)).ratio()
            confidence = min(0.93, 0.72 + similarity * 0.22)
            results.append(GeocodeCandidate(
                query=location_text,
                normalized_query=normalized,
                display_name=display_name or location_text,
                latitude=lat,
                longitude=lon,
                provider="nominatim",
                match_type=str(item.get("type") or "") or None,
                administrative_boundary="Kota Surabaya",
                confidence=round(confidence, 3),
            ))
        results = _deduplicate_candidates(sorted(
            results,
            key=lambda candidate: candidate.confidence or 0.0,
            reverse=True,
        ))[:3]
        self.last_lookup_status = "CANDIDATES_FOUND" if results else "NOT_FOUND"
        return results

    async def resolve_prediction(self, prediction: ModelPrediction) -> PredictionLocation | None:
        if self.db is None:
            raise RuntimeError("A database session is required to persist location resolution")
        existing = self.db.scalar(
            select(PredictionLocation).where(PredictionLocation.prediction_id == prediction.id)
        )
        mentions = _location_mentions(prediction.location_mentions_json)
        mention_texts = [
            str(item.get("text")).strip()
            for item in mentions
            if item.get("text") and normalize_location_text(str(item.get("text")))
        ]
        raw_text = mention_texts[0] if mention_texts else None
        if existing is None:
            existing = PredictionLocation(prediction_id=prediction.id)
            self.db.add(existing)
        existing.raw_location_text = raw_text
        existing.normalized_location_text = normalize_location_text(raw_text)
        existing.attempted_at = datetime.now(timezone.utc)
        if not prediction.is_complaint:
            _mark_unresolved(existing, "NOT_APPLICABLE")
            self.db.commit()
            return existing
        if not raw_text:
            # Fallback: scan the comment's raw text for gazetteer matches
            from app.database.models import RawSignal
            signal = self.db.scalar(
                select(RawSignal).where(RawSignal.id == prediction.signal_id)
            )
            comment_text = (signal.raw_text if signal else None) or ""
            best_match = self._find_location_in_raw_text(comment_text)
            if best_match:
                alias_text, entry = best_match
                existing.raw_location_text = alias_text
                existing.normalized_location_text = alias_text.lower()
                existing.status = "RESOLVED"
                existing.display_name = f"{entry['name']}, Kota Surabaya"
                existing.latitude = float(entry["latitude"])
                existing.longitude = float(entry["longitude"])
                existing.confidence = 0.80
                existing.provider = "deep_text_scan"
                existing.match_type = entry.get("type", "area")
                existing.administrative_boundary = "Kota Surabaya"
                self.db.commit()
                return existing
            _mark_unresolved(existing, "NO_MENTION")
            self.db.commit()
            return existing

        candidate_pairs: list[tuple[str, GeocodeCandidate]] = []
        lookup_statuses: list[str] = []
        for mention_text in mention_texts[:3]:
            for candidate in await self.candidates(mention_text):
                candidate_pairs.append((mention_text, candidate))
            lookup_statuses.append(self.last_lookup_status)
        candidate_pairs = _deduplicate_candidate_pairs(candidate_pairs)
        candidate_pairs.sort(key=lambda item: item[1].confidence or 0.0, reverse=True)
        if not candidate_pairs:
            if "GEOCODER_ERROR" in lookup_statuses:
                status = "GEOCODER_ERROR"
            elif lookup_statuses and all(item == "EXTERNAL_DISABLED" for item in lookup_statuses):
                status = "EXTERNAL_DISABLED"
            else:
                status = "NOT_FOUND"
            _mark_unresolved(existing, status)
            self.db.commit()
            return existing

        raw_text, best = candidate_pairs[0]
        candidates = [item[1] for item in candidate_pairs]
        existing.raw_location_text = raw_text
        existing.normalized_location_text = normalize_location_text(raw_text)
        if best.confidence is None or best.confidence < MIN_RESOLUTION_CONFIDENCE:
            _mark_unresolved(existing, "AMBIGUOUS")
            _retain_candidate_context(existing, best)
            self.db.commit()
            return existing
        if _candidates_are_ambiguous(candidates):
            # If all candidates are within Surabaya, resolve to the best one
            # with slightly reduced confidence rather than showing nothing.
            all_in_sby = all(_inside_surabaya(c.latitude, c.longitude) for c in candidates)
            if all_in_sby:
                pass  # Fall through to the normal resolution logic below
            else:
                _mark_unresolved(existing, "AMBIGUOUS")
                _retain_candidate_context(existing, best)
                self.db.commit()
                return existing
        match_type = (best.match_type or "").casefold()
        if match_type in AREA_ONLY_TYPES:
            # Area centroids are approximate but still useful for placing a
            # complaint marker on the map. Accept them as resolved with a
            # slightly reduced confidence.
            existing.status = "RESOLVED"
            existing.display_name = best.display_name
            existing.latitude = best.latitude
            existing.longitude = best.longitude
            existing.confidence = min(best.confidence or 0.0, 0.85)
            existing.provider = best.provider
            existing.match_type = best.match_type
            existing.administrative_boundary = best.administrative_boundary
            self.db.commit()
            return existing
        if match_type in APPROXIMATE_LINEAR_TYPES:
            # Street/road centre points are not exact defect positions, but
            # placing a marker on the correct street is far better than showing
            # nothing at all.  Accept them as resolved.
            existing.status = "RESOLVED"
            existing.display_name = best.display_name
            existing.latitude = best.latitude
            existing.longitude = best.longitude
            existing.confidence = min(best.confidence or 0.0, 0.88)
            existing.provider = best.provider
            existing.match_type = best.match_type
            existing.administrative_boundary = best.administrative_boundary
            self.db.commit()
            return existing
        existing.status = "RESOLVED"
        existing.display_name = best.display_name
        existing.latitude = best.latitude
        existing.longitude = best.longitude
        existing.confidence = best.confidence
        existing.provider = best.provider
        existing.match_type = best.match_type
        existing.administrative_boundary = best.administrative_boundary
        self.db.commit()
        return existing


def _location_mentions(raw: str | None) -> list[dict[str, Any]]:
    try:
        value = json.loads(raw or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _mark_unresolved(row: PredictionLocation, status: str) -> None:
    row.status = status
    row.display_name = None
    row.latitude = None
    row.longitude = None
    row.confidence = None
    row.provider = None
    row.match_type = None
    row.administrative_boundary = None


def _retain_candidate_context(row: PredictionLocation, candidate: GeocodeCandidate) -> None:
    """Persist explainability metadata without a map-ready coordinate."""
    row.display_name = candidate.display_name
    row.confidence = candidate.confidence
    row.provider = candidate.provider
    row.match_type = candidate.match_type
    row.administrative_boundary = candidate.administrative_boundary


def _candidate_identity(candidate: GeocodeCandidate) -> tuple[str, float, float]:
    return (
        candidate.display_name.casefold(),
        round(candidate.latitude, 6),
        round(candidate.longitude, 6),
    )


def _deduplicate_candidates(candidates: list[GeocodeCandidate]) -> list[GeocodeCandidate]:
    unique: dict[tuple[str, float, float], GeocodeCandidate] = {}
    for candidate in candidates:
        identity = _candidate_identity(candidate)
        current = unique.get(identity)
        if current is None or (candidate.confidence or 0.0) > (current.confidence or 0.0):
            unique[identity] = candidate
    return list(unique.values())


def _deduplicate_candidate_pairs(
    pairs: list[tuple[str, GeocodeCandidate]],
) -> list[tuple[str, GeocodeCandidate]]:
    unique: dict[tuple[str, float, float], tuple[str, GeocodeCandidate]] = {}
    for raw_text, candidate in pairs:
        identity = _candidate_identity(candidate)
        current = unique.get(identity)
        if current is None or (candidate.confidence or 0.0) > (current[1].confidence or 0.0):
            unique[identity] = (raw_text, candidate)
    return list(unique.values())


def _candidates_are_ambiguous(candidates: list[GeocodeCandidate]) -> bool:
    if len(candidates) < 2:
        return False
    ordered = sorted(candidates, key=lambda item: item.confidence or 0.0, reverse=True)
    best, runner_up = ordered[:2]
    return (
        _candidate_identity(best) != _candidate_identity(runner_up)
        and (best.confidence or 0.0) - (runner_up.confidence or 0.0) < AMBIGUITY_MARGIN
    )


async def resolve_unresolved_predictions(
    db: Session,
    settings: Settings,
    limit: int = 100,
    *,
    retry_statuses: set[str] | None = None,
) -> dict[str, int]:
    """Best-effort bootstrap for migrated textual locations; safe to run repeatedly."""
    retry_statuses = {status.upper() for status in (retry_statuses or set())}
    selection = [PredictionLocation.id.is_(None)]
    if retry_statuses:
        selection.append(PredictionLocation.status.in_(retry_statuses))
    rows = list(db.scalars(
        select(ModelPrediction)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            or_(*selection),
        )
        .order_by(ModelPrediction.created_at.desc())
        .limit(limit)
    ))
    resolved = 0
    attempted = 0
    approximate = 0
    service = GeospatialService(db, settings)
    for prediction in rows:
        location = await service.resolve_prediction(prediction)
        attempted += 1
        resolved += bool(location and location.status == "RESOLVED")
        approximate += bool(location and location.status in {"APPROXIMATE_STREET", "AREA_ONLY"})
    return {"attempted": attempted, "resolved": resolved, "approximate": approximate}
