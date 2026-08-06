"""Deep location scanner: scan ALL raw_text for gazetteer matches.

Unlike re_resolve_locations.py which only re-resolves existing location_mentions,
this script directly scans the raw_text of EVERY complaint for gazetteer entries.
This catches locations in legacy results that never had location_mentions extracted.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
GAZETTEER_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "surabaya_gazetteer.yaml")

# Load gazetteer
with open(GAZETTEER_PATH, "r", encoding="utf-8") as f:
    gazetteer = yaml.safe_load(f)

# Build lookup: alias -> (name, lat, lon, type)
alias_map: dict[str, tuple[str, float, float, str]] = {}
for place in gazetteer.get("places", []):
    name = place["name"]
    lat = place["latitude"]
    lon = place["longitude"]
    ptype = place.get("type", "area")
    alias_map[name.lower()] = (name, lat, lon, ptype)
    for alias in place.get("aliases", []):
        alias_map[alias.lower()] = (name, lat, lon, ptype)

# Sort aliases by length descending (longer = more specific = match first)
MIN_ALIAS_LEN = 4
sorted_aliases = [a for a in sorted(alias_map.keys(), key=len, reverse=True) if len(a) >= MIN_ALIAS_LEN]

print(f"Loaded {len(sorted_aliases)} aliases from gazetteer (min {MIN_ALIAS_LEN} chars)")


def find_locations_in_text(text: str) -> list[tuple[str, str, float, float, str]]:
    """Find gazetteer matches in raw text."""
    text_lower = text.lower()
    found = []
    found_names = set()
    for alias in sorted_aliases:
        if alias in text_lower:
            canonical_name, lat, lon, ptype = alias_map[alias]
            if canonical_name not in found_names:
                found.append((alias, canonical_name, lat, lon, ptype))
                found_names.add(canonical_name)
    return found


def main():
    engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

    with Session(engine) as db:
        rows = db.execute(
            select(ModelPrediction, RawSignal, PredictionLocation)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
            .where(
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.is_complaint.is_(True),
            )
        ).all()

        total = len(rows)
        already_resolved = 0
        scanned = 0
        new_locations_found = 0
        updated_locations = 0

        print(f"Found {total} complaints to deep-scan")

        for prediction, signal, location in rows:
            if location and location.status == "RESOLVED":
                already_resolved += 1
                continue

            scanned += 1
            raw_text = signal.raw_text or ""
            if not raw_text.strip():
                continue

            matches = find_locations_in_text(raw_text)
            if not matches:
                continue

            best_alias, best_name, lat, lon, ptype = matches[0]
            new_locations_found += 1

            match_type_map = {"street": "street", "area": "area", "landmark": "landmark", "district": "area"}
            match_type = match_type_map.get(ptype, "area")

            if location is None:
                location = PredictionLocation(
                    prediction_id=prediction.id,
                    raw_location_text=best_alias,
                    normalized_location_text=best_alias.lower(),
                    status="RESOLVED",
                    display_name=f"{best_name}, Kota Surabaya",
                    latitude=lat,
                    longitude=lon,
                    confidence=0.80,
                    provider="deep_text_scan",
                    match_type=match_type,
                    administrative_boundary="Kota Surabaya",
                )
                db.add(location)
                updated_locations += 1
            else:
                location.raw_location_text = best_alias
                location.normalized_location_text = best_alias.lower()
                location.status = "RESOLVED"
                location.display_name = f"{best_name}, Kota Surabaya"
                location.latitude = lat
                location.longitude = lon
                location.confidence = 0.80
                location.provider = "deep_text_scan"
                location.match_type = match_type
                location.administrative_boundary = "Kota Surabaya"
                updated_locations += 1

            if scanned % 25 == 0:
                print(f"  Scanned: {scanned} | Found: {new_locations_found} | Updated: {updated_locations}")

        db.commit()

        print(f"\n=== DEEP SCAN RESULTS ===")
        print(f"  Total complaints: {total}")
        print(f"  Already resolved: {already_resolved}")
        print(f"  Scanned (unresolved): {scanned}")
        print(f"  Locations found in text: {new_locations_found}")
        print(f"  DB records updated: {updated_locations}")
        print(f"\nDone! Database updated.")


if __name__ == "__main__":
    main()
