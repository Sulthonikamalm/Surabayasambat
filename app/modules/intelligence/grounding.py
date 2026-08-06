"""Deterministic grounding, calibration, and selective abstention.

The local LLM proposes structured fields. This module decides whether those
fields are actually supported by the source comment. It never treats a model's
self-reported confidence as a probability.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any, Iterable

from app.modules.intelligence.schemas import ComplaintPrediction, LocationMention


CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Road and Transportation": (
        "jalan", "jalannya", "jalane", "dalan", "dalane", "aspal", "nambal",
        "ditambal", "tembel", "lubang", "berlubang", "jeglong", "trotoar",
        "jembatan", "rambu", "lampu merah", "lampu lalu lintas", "macet", "pju",
        "bergelombang", "ambles", "amblas", "paving", "marka jalan",
    ),
    "Drainage and Flooding": (
        "banjir", "genangan", "drainase", "selokan", "saluran", "got", "mampet",
        "meluap", "banyu", "air menggenang", "menggenang", "nggenang", "mbanjir",
        "tumpat", "salurannya", "selokannya", "gotnya",
    ),
    "Waste and Environmental Cleanliness": (
        "sampah", "limbah", "kotor", "bau", "depo", "tps", "air kencing",
        "bakar sampah", "pembakaran sampah", "uwuh", "menumpuk", "numpuk",
        "mambu", "reged",
    ),
    "Water and Utilities": (
        "pdam", "pipa", "pipo", "bocor", "air mati", "banyu mati", "listrik mati",
        "kabel", "utilitas",
    ),
    "Public Facilities": (
        "taman", "halte", "fasilitas", "puskesmas", "sekolah", "pasar", "toilet",
    ),
    "Administrative Services": (
        "pelayanan", "layanan", "kelurahan", "kecamatan", "perizinan", "dokumen",
        "administrasi", "tidak ditanggapi", "belum ditanggapi", "gak ditanggapi",
        "ga ditanggapi", "ora ditanggapi", "durung ditanggapi", "dipersulit",
    ),
    "Public Order and Safety": (
        "begal", "maling", "jukir", "parkir liar", "pungli", "kriminal", "bully",
        "perundungan", "bangunan liar", "balap liar", "preman", "ugal-ugalan",
        "kebut-kebutan", "gak onok aturan", "ora ana aturan",
    ),
    "Other Municipal Issues": (),
}

REQUEST_CUES = (
    "tolong", "mohon", "lapor", "benerin", "benahi", "perbaiki", "tertibkan",
    "tindak", "perhatikan", "njaluk tulung", "njaluk tolong", "didandani",
    "ndandani", "dibenerno", "aspalno", "tambalno",
)
ACTION_REQUEST_CUES = (
    "benerin", "benahi", "perbaiki", "tertibkan", "tindak", "didandani",
    "ndandani", "dibenerno", "aspalno", "tambalno", "bersihkan", "resiki",
)
ACTIONABLE_CUES = (
    "rusak", "hancur", "berlubang", "lubang", "jeglong", "banjir", "genangan",
    "mampet", "bocor", "mati", "tidak berfungsi", "gak berfungsi", "ga berfungsi",
    "menumpuk", "numpuk", "kotor", "bau", "liar", "pungli", "begal", "maling",
    "macet", "jatuh", "kecelakaan", "laka", "bahaya", "berbahaya",
    "mengganggu", "ganggu", "jarang diambil", "tidak diambil", "belum ditanggapi",
    "tidak ditanggapi", "gak ditanggapi", "ga ditanggapi", "ora ditanggapi",
    "durung ditanggapi", "rugi", "dirugikan", "bakar sampah", "air kencing",
    "nggenang", "mbanjir", "tumpat", "mambu", "reged", "padam", "peteng",
    "amblas", "ambles", "ora fungsi", "gak nyala", "ga nyala", "ra nyala",
    "ugal-ugalan", "kebut-kebutan", "gak onok aturan", "ora ana aturan",
)
NEGATION_CUES = frozenset(("tidak", "gak", "ga", "nggak", "enggak", "ora", "ra", "tanpa", "bukan"))
HYPOTHETICAL_CUES = (
    "mungkin", "barangkali", "seandainya", "andaikan", "andaikata", "kalau saja",
    "kayaknya bakal", "bisa jadi",
)
CRITICAL_CUES = (
    "korban meninggal", "meninggal dunia", "darurat sekarang", "kebakaran besar",
    "terisolasi", "jembatan ambruk", "bangunan ambruk", "ancaman nyawa langsung",
)
HIGH_CUES = (
    "kecelakaan", "laka", "jatuh", "bahaya", "berbahaya", "parah", "rawan",
    "mengancam", "mengganggu kesehatan", "banjir tinggi", "begal", "kebakaran",
)
GENERIC_EVIDENCE = {
    "tolong", "mohon", "pak", "cak", "lapor", "surabaya", "sby", "perhatikan",
}
STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "ini", "itu", "ada",
    "sudah", "belum", "tidak", "gak", "ga", "nggak", "kok", "pak", "cak", "mohon",
    "tolong", "nya", "kota", "surabaya", "sby", "sama", "agar", "karena", "buat",
    "juga", "masih", "jadi", "kami", "saya", "aku", "warga", "segera", "harap",
}
TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
STREET_MENTION_RE = re.compile(
    # Lookahead allows overlapping matches. Without it, a generic phrase such
    # as "jalan berlubang ... di Jalan Ngagel" consumed the second, real
    # street mention before the polluted first match was discarded.
    r"(?=(\b(?:jl(?:n)?\.?|jalan)\s+[\w'-]+(?:\s+[\w'-]+){0,4}))",
    re.IGNORECASE,
)
STREET_STOPWORDS = {
    "di", "ke", "dari", "pak", "pakkk", "pakkkk", "tolong", "mohon", "sama", "dan", "yang",
    "arah", "dekat", "daerah", "sekitar", "agar", "karena", "buat", "rusak",
    "berlubang", "jeglong", "macet", "banjir", "mampet", "bocor", "kotor",
    "numpuk", "menumpuk", "peteng", "gelap", "ambrol", "amblas", "ambles",
}
NORMALIZATION_RULES = (
    (re.compile(r"\bjl(?:n)?\.?\b", re.IGNORECASE), "jalan"),
    (re.compile(r"\bjmbtn\b", re.IGNORECASE), "jembatan"),
    (re.compile(r"\bdln\b", re.IGNORECASE), "dalan"),
    (re.compile(r"\bsampahnya\b", re.IGNORECASE), "sampah"),
)


@dataclass(frozen=True)
class GroundingAssessment:
    score: int
    label: str
    evidence_exact: bool
    evidence_problem_specific: bool
    location_exact: bool
    summary_supported: bool
    category_supported: bool
    urgency_supported: bool
    issues: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _fold(value: str | None) -> str:
    return (value or "").casefold().strip()


def _normalized_text(value: str | None) -> str:
    normalized = _fold(value)
    for pattern, replacement in NORMALIZATION_RULES:
        normalized = pattern.sub(replacement, normalized)
    return normalized


def _contains(text: str, values: Iterable[str]) -> bool:
    return any(_phrase_match(text, value) is not None for value in values)


def _phrase_match(text: str, value: str):
    phrase = _fold(value)
    if not phrase:
        return None
    return re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text)


def first_supported_cue(raw_text: str, values: Iterable[str]) -> str | None:
    """Return the first whole-word/phrase cue that occurs in source text."""
    folded = _fold(raw_text)
    return next((value for value in values if _phrase_match(folded, value)), None)


def _cue_is_explicit_problem(cue: str) -> bool:
    """Negative wording can itself describe a failure ("tidak berfungsi")."""
    tokens = TOKEN_RE.findall(_fold(cue))
    return bool(tokens and tokens[0] in NEGATION_CUES and len(tokens) > 1)


def _has_positive_cue(text: str, values: Iterable[str]) -> bool:
    """Find a cue that is not locally negated.

    This prevents phrases such as ``cek ga macet`` or ``tidak banjir`` from
    becoming complaints merely because the positive keyword occurs. Explicit
    failure phrases such as ``tidak berfungsi`` remain actionable.
    """
    folded = _fold(text)
    for cue in values:
        phrase = _fold(cue)
        if not phrase:
            continue
        for match in re.finditer(rf"(?<!\w){re.escape(phrase)}(?!\w)", folded):
            if _cue_is_explicit_problem(phrase):
                return True
            prefix_tokens = TOKEN_RE.findall(folded[max(0, match.start() - 40):match.start()])[-3:]
            if any(token in NEGATION_CUES for token in prefix_tokens):
                continue
            return True
    return False


def _exact(source: str, value: str | None) -> bool:
    return bool(value and _fold(value) in _fold(source))


def _dedupe(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        cleaned = (value or "").strip()
        key = cleaned.casefold()
        if cleaned and key not in seen:
            seen.add(key)
            result.append(cleaned)
    return result


def category_scores(raw_text: str) -> dict[str, int]:
    folded = _normalized_text(raw_text)
    return {
        # A specific multi-word cue (for example ``parkir liar``) carries more
        # evidence than a surface word such as ``jalan`` that may only be the
        # location. This small, documented weighting prevents category collapse
        # without pretending the score is a calibrated probability.
        category: sum(
            3 if len(TOKEN_RE.findall(keyword)) > 1 else 1
            for keyword in keywords
            if _phrase_match(folded, keyword)
        )
        for category, keywords in CATEGORY_KEYWORDS.items()
    }


def strongest_category(raw_text: str) -> tuple[str | None, int]:
    scores = category_scores(raw_text)
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked or ranked[0][1] <= 0:
        return None, 0
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None, ranked[0][1]
    return ranked[0]


def is_actionable(raw_text: str) -> bool:
    folded = _fold(raw_text)
    if _contains(folded, HYPOTHETICAL_CUES) and not _contains(folded, ACTION_REQUEST_CUES):
        return False
    category_terms = (term for terms in CATEGORY_KEYWORDS.values() for term in terms)
    category_cue = _has_positive_cue(_normalized_text(raw_text), category_terms)
    return _has_positive_cue(folded, ACTIONABLE_CUES) or (
        category_cue and _contains(folded, ACTION_REQUEST_CUES)
    )


def _problem_specific(span: str, category: str | None) -> bool:
    folded = _fold(span)
    category_terms = CATEGORY_KEYWORDS.get(category or "", ())
    return (
        len(folded) >= 5
        and folded not in GENERIC_EVIDENCE
        and (
            _contains(folded, ACTIONABLE_CUES)
            or _contains(_normalized_text(span), category_terms)
            or is_actionable(span)
        )
    )


def extract_literal_locations(raw_text: str) -> list[LocationMention]:
    """Extract only explicit street phrases; never infer a missing place.

    This is a conservative safety net for a small local model. Every returned
    character is copied from the source and still has to pass geospatial
    candidate validation before coordinates can be shown.
    """
    mentions: list[LocationMention] = []
    seen: set[str] = set()
    for match in STREET_MENTION_RE.finditer(raw_text):
        words = match.group(1).split()
        kept = words[:1]
        for word in words[1:]:
            cleaned = word.casefold().strip(".,!?;:")
            if cleaned in STREET_STOPWORDS or cleaned.startswith("pak"):
                break
            kept.append(word)
        value = " ".join(kept).strip(" .,!?:;")
        if len(kept) < 2 or value.casefold() in seen:
            continue
        seen.add(value.casefold())
        mentions.append(LocationMention(text=value, type="street", evidence_span=value))
    return mentions


def _source_excerpt(raw_text: str, category: str | None, max_length: int = 240) -> str:
    folded = _fold(raw_text)
    cues = (*ACTIONABLE_CUES, *CATEGORY_KEYWORDS.get(category or "", ()), *REQUEST_CUES)
    match = next((_phrase_match(folded, cue) for cue in cues if _phrase_match(folded, cue)), None)
    index = match.start() if match else -1
    if index < 0 or len(raw_text) <= max_length:
        return raw_text.strip()[:max_length]
    start = max(0, index - max_length // 3)
    end = min(len(raw_text), start + max_length)
    while start > 0 and not raw_text[start - 1].isspace():
        start -= 1
    while end < len(raw_text) and not raw_text[end].isspace():
        end += 1
    return raw_text[start:end].strip()


def _tokens(value: str | None) -> set[str]:
    return {
        token.casefold()
        for token in TOKEN_RE.findall(value or "")
        if len(token) > 2 and token.casefold() not in STOPWORDS
    }


def summary_supported(raw_text: str, summary: str | None) -> bool:
    if not summary:
        return False
    if _exact(raw_text, summary):
        return True
    summary_tokens = _tokens(summary)
    if not summary_tokens:
        return False
    overlap = summary_tokens & _tokens(raw_text)
    return len(overlap) >= 3 or len(overlap) / len(summary_tokens) >= 0.5


def grounded_urgency(raw_text: str) -> str:
    folded = _fold(raw_text)
    if _contains(folded, CRITICAL_CUES):
        return "critical"
    if _contains(folded, HIGH_CUES):
        return "high"
    # A concrete municipal subject plus a repair/request cue is actionable
    # even when the writer does not use a damage adjective (for example,
    # "tolong aspal jalan ..."). That deserves medium, not a forced low label.
    if is_actionable(raw_text):
        return "medium"
    return "low"


def repair_and_calibrate(prediction: ComplaintPrediction, raw_text: str) -> ComplaintPrediction:
    """Repair unsupported spans and abstain instead of forcing a weak finding."""
    reasons = list(prediction.reason_codes)
    uncertainty = list(prediction.uncertainty_reasons)
    if prediction.is_complaint and not is_actionable(raw_text):
        return prediction.model_copy(update={
            "is_complaint": False,
            "complaint_type": None,
            "category": None,
            "urgency": None,
            "location_mentions": [],
            "summary": None,
            "evidence_spans": [],
            "reason_codes": _dedupe([*reasons, "SELECTIVE_ABSTENTION_NO_ACTIONABLE_EVIDENCE"]),
            "needs_human_review": True,
            "uncertainty_reasons": _dedupe([*uncertainty, "ABSTAINED_WEAK_GROUNDING"]),
        })

    if not prediction.is_complaint:
        return prediction.model_copy(update={
            "category": None,
            "urgency": None,
            "summary": None,
            "evidence_spans": [],
            "location_mentions": [],
            "needs_human_review": True,
        })

    valid_evidence = _dedupe(
        span for span in prediction.evidence_spans if _exact(raw_text, span)
    )
    if not any(_problem_specific(span, prediction.category) for span in valid_evidence):
        excerpt = _source_excerpt(raw_text, prediction.category)
        valid_evidence = [excerpt] if excerpt else []
        reasons.append("EVIDENCE_REPAIRED_FROM_SOURCE")
        uncertainty.append("MODEL_EVIDENCE_WAS_NOT_SPECIFIC")

    valid_locations: list[LocationMention] = []
    for mention in prediction.location_mentions:
        if _exact(raw_text, mention.text) and _exact(raw_text, mention.evidence_span):
            valid_locations.append(mention)
        elif _exact(raw_text, mention.evidence_span):
            valid_locations.append(mention.model_copy(update={"text": mention.evidence_span}))
            reasons.append("LOCATION_ALIGNED_TO_EXACT_QUOTE")
        else:
            uncertainty.append("UNSUPPORTED_LOCATION_DROPPED")
    if not valid_locations:
        extracted_locations = extract_literal_locations(raw_text)
        if extracted_locations:
            valid_locations = extracted_locations
            reasons.append("LOCATION_EXTRACTED_LITERAL_FROM_SOURCE")

    category = prediction.category
    strongest, strongest_score = strongest_category(raw_text)
    scores = category_scores(raw_text)
    predicted_score = scores.get(category or "", 0)
    if strongest and strongest != category and strongest_score > predicted_score:
        category = strongest
        reasons.append("CATEGORY_CALIBRATED_FROM_SOURCE")
        uncertainty.append("MODEL_CATEGORY_CONFLICTED_WITH_TEXT")

    urgency = prediction.urgency or "low"
    supported_urgency = grounded_urgency(raw_text)
    rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    if urgency != supported_urgency:
        previous_rank = rank.get(urgency, 0)
        urgency = supported_urgency
        reasons.append("URGENCY_CALIBRATED_FROM_SOURCE")
        if previous_rank > rank[supported_urgency]:
            uncertainty.append("MODEL_URGENCY_EXCEEDED_TEXT_RISK")

    summary = prediction.summary
    if not summary_supported(raw_text, summary):
        summary = _source_excerpt(raw_text, category, max_length=500)
        reasons.append("SUMMARY_REPLACED_WITH_SOURCE_TEXT")
        uncertainty.append("MODEL_SUMMARY_WAS_WEAKLY_SUPPORTED")

    return prediction.model_copy(update={
        "category": category or "Other Municipal Issues",
        "urgency": urgency,
        "summary": summary,
        "evidence_spans": valid_evidence,
        "location_mentions": valid_locations,
        "reason_codes": _dedupe(reasons),
        "needs_human_review": True,
        "uncertainty_reasons": _dedupe(uncertainty),
    })


def assess_fields(
    *,
    raw_text: str,
    is_complaint: bool | None,
    category: str | None,
    urgency: str | None,
    summary: str | None,
    evidence_spans: Iterable[str] = (),
    location_mentions: Iterable[dict[str, Any]] = (),
    schema_valid: bool = False,
    fallback_used: bool = False,
    provider: str | None = None,
) -> GroundingAssessment:
    issues: list[str] = []
    if is_complaint is not True:
        score = 70 if schema_valid else 50
        if fallback_used:
            score -= 20
            issues.append("Hasil berasal dari fallback aturan, bukan Sahabat-AI utama.")
        if (provider or "").startswith("legacy"):
            score -= 15
            issues.append("Hasil lama belum memakai pemeriksaan bukti terbaru.")
        issues.append("Keputusan bukan keluhan tetap perlu diperiksa manusia.")
        return GroundingAssessment(
            score=max(0, score), label="review", evidence_exact=True,
            evidence_problem_specific=True, location_exact=True,
            summary_supported=True, category_supported=True,
            urgency_supported=True, issues=tuple(_dedupe(issues)),
        )

    evidence = _dedupe(evidence_spans)
    evidence_exact = bool(evidence) and all(_exact(raw_text, span) for span in evidence)
    evidence_specific = evidence_exact and any(_problem_specific(span, category) for span in evidence)
    if not evidence_exact:
        issues.append("Cuplikan bukti tidak ditemukan persis di komentar.")
    elif not evidence_specific:
        issues.append("Cuplikan bukti belum menunjukkan masalah secara jelas.")

    locations = list(location_mentions)
    location_exact = all(
        _exact(raw_text, str(item.get("text") or ""))
        and _exact(raw_text, str(item.get("evidence_span") or ""))
        for item in locations
    )
    if not location_exact:
        issues.append("Ada lokasi yang tidak didukung kutipan komentar.")

    summary_ok = summary_supported(raw_text, summary)
    if not summary_ok:
        issues.append("Ringkasan memuat informasi yang belum cukup didukung komentar.")

    scores = category_scores(raw_text)
    category_ok = bool(category) and (
        scores.get(category, 0) > 0
        or (category == "Other Municipal Issues" and max(scores.values(), default=0) == 0)
    )
    if not category_ok:
        issues.append("Kategori belum memiliki petunjuk yang cukup pada komentar.")

    supported_level = grounded_urgency(raw_text)
    rank = {"low": 0, "medium": 1, "high": 2, "critical": 3}
    urgency_ok = urgency in rank and rank[urgency] <= rank[supported_level]
    if not urgency_ok:
        issues.append("Tingkat urgensi lebih tinggi daripada risiko yang tertulis.")

    score = 0
    score += 25 if evidence_exact else 0
    score += 15 if evidence_specific else 0
    score += 20 if summary_ok else 0
    score += 15 if category_ok else 0
    score += 10 if urgency_ok else 0
    score += 5 if location_exact else 0
    score += 10 if schema_valid else 0
    if not schema_valid:
        issues.append("Hasil belum memakai schema analisis terbaru.")
    if fallback_used:
        score -= 20
        issues.append("Hasil berasal dari fallback aturan, bukan Sahabat-AI utama.")
    if (provider or "").startswith("legacy"):
        score -= 10
        issues.append("Hasil lama belum memakai pemeriksaan bukti terbaru.")

    blocking = not evidence_exact or not evidence_specific or not summary_ok
    if score >= 80 and not blocking and not fallback_used and schema_valid:
        label = "strong"
    elif score < 50 or blocking:
        label = "weak"
    else:
        label = "review"
    return GroundingAssessment(
        score=max(0, min(100, score)),
        label=label,
        evidence_exact=evidence_exact,
        evidence_problem_specific=evidence_specific,
        location_exact=location_exact,
        summary_supported=summary_ok,
        category_supported=category_ok,
        urgency_supported=urgency_ok,
        issues=tuple(_dedupe(issues)),
    )


def assess_prediction(
    prediction: ComplaintPrediction,
    raw_text: str,
    *,
    schema_valid: bool = True,
    fallback_used: bool = False,
    provider: str | None = None,
) -> GroundingAssessment:
    return assess_fields(
        raw_text=raw_text,
        is_complaint=prediction.is_complaint,
        category=prediction.category,
        urgency=prediction.urgency,
        summary=prediction.summary,
        evidence_spans=prediction.evidence_spans,
        location_mentions=[item.model_dump() for item in prediction.location_mentions],
        schema_valid=schema_valid,
        fallback_used=fallback_used,
        provider=provider,
    )
