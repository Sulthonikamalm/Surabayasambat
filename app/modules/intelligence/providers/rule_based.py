from __future__ import annotations

import re
import time

from app.modules.intelligence.grounding import (
    ACTIONABLE_CUES,
    CATEGORY_KEYWORDS,
    first_supported_cue,
    grounded_urgency,
    is_actionable,
    strongest_category,
)
from app.modules.intelligence.providers.base import IntelligenceProvider, ProviderResult
from app.modules.intelligence.schemas import ComplaintPrediction, LocationMention


LOCATION_PATTERN = re.compile(r"\b(?:jl\.?|jalan)\s+([\w .'-]{3,60})", re.IGNORECASE)
KNOWN_AREAS = ("ngagel", "rungkut", "wonokromo", "gubeng", "kenjeran", "peneleh", "tunjungan", "bulak banteng")


def _exact_span(text: str, marker: str) -> str:
    index = text.casefold().find(marker.casefold())
    return text[index:index + len(marker)] if index >= 0 else marker


class RuleBasedProvider(IntelligenceProvider):
    provider_name = "rule_based"
    model_id = "surabayasambat-rules-v1"
    model_version = "1.0.0"
    quantization = None

    async def analyze(self, text: str) -> ProviderResult:
        started = time.perf_counter()
        folded = text.casefold()
        is_complaint = is_actionable(text)
        category = None
        reason_codes: list[str] = []
        if is_complaint:
            category, _ = strongest_category(text)
            category = category or "Other Municipal Issues"
            reason_codes.append("RULE_KEYWORD_MATCH")
        urgency = grounded_urgency(text) if is_complaint else None
        locations: list[LocationMention] = []
        match = LOCATION_PATTERN.search(text)
        if match:
            raw_location = match.group(0).strip(" .,!")
            locations.append(LocationMention(text=raw_location, type="street", evidence_span=raw_location))
        else:
            for area in KNOWN_AREAS:
                if area in folded:
                    exact = _exact_span(text, area)
                    locations.append(LocationMention(text=exact, type="area", evidence_span=exact))
                    break
        evidence_marker = None
        if is_complaint:
            candidates = sorted(
                {*ACTIONABLE_CUES, *CATEGORY_KEYWORDS.get(category or "", ())},
                key=len,
                reverse=True,
            )
            evidence_marker = first_supported_cue(text, candidates)
        evidence = [_exact_span(text, evidence_marker)] if evidence_marker else ([text.strip()[:500]] if is_complaint else [])
        prediction = ComplaintPrediction(
            is_complaint=is_complaint,
            complaint_type="municipal_issue" if is_complaint else None,
            category=category,
            urgency=urgency,
            location_mentions=locations,
            summary=(text.strip()[:500] if is_complaint else None),
            evidence_spans=evidence,
            reason_codes=reason_codes,
            needs_human_review=True,
            uncertainty_reasons=["RULE_BASED_PROVIDER"] + ([] if locations or not is_complaint else ["LOCATION_NOT_MENTIONED"]),
        )
        return ProviderResult(prediction, None, int((time.perf_counter() - started) * 1000))

    async def health_check(self) -> bool:
        return True
