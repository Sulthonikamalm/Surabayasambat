from __future__ import annotations

import asyncio

import pytest

from app.modules.intelligence.circuit_breaker import CircuitBreaker, CircuitOpenError, CircuitState
from app.modules.intelligence.grounding import (
    assess_prediction,
    extract_literal_locations,
    is_actionable,
    repair_and_calibrate,
    strongest_category,
)
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.schemas import ComplaintPrediction
from app.modules.intelligence.taxonomy import TaxonomyRegistry


def test_structured_output_rejects_complaint_without_evidence() -> None:
    with pytest.raises(ValueError, match="evidence span"):
        ComplaintPrediction(
            is_complaint=True,
            category="Road and Transportation",
            urgency="high",
            summary="A road is damaged.",
        )


def test_taxonomy_rejects_hallucinated_evidence(project_root) -> None:
    registry = TaxonomyRegistry.load(project_root / "config")
    prediction = ComplaintPrediction(
        is_complaint=True,
        category="Road and Transportation",
        urgency="high",
        summary="Jalan rusak.",
        evidence_spans=["jembatan roboh"],
    )
    with pytest.raises(ValueError, match="does not occur"):
        registry.validate(prediction, "Tolong jalan di Ngagel rusak dan berbahaya")


def test_rule_provider_has_exact_evidence_and_no_default_truth(project_root) -> None:
    text = "Tolong jalan di Ngagel berlubang dan berbahaya."
    result = asyncio.run(RuleBasedProvider().analyze(text))
    assert result.prediction.is_complaint is True
    assert result.prediction.category == "Road and Transportation"
    assert result.prediction.urgency == "high"
    assert all(span.casefold() in text.casefold() for span in result.prediction.evidence_spans)
    TaxonomyRegistry.load(project_root / "config").validate(result.prediction, text)


def test_circuit_breaker_closed_open_half_open_closed() -> None:
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=5, half_open_successes=1)
    breaker.record_failure(now=10)
    assert breaker.state == CircuitState.CLOSED
    breaker.record_failure(now=11)
    assert breaker.state == CircuitState.OPEN
    with pytest.raises(CircuitOpenError):
        breaker.before_call(now=15)
    assert breaker.before_call(now=16) == CircuitState.HALF_OPEN
    breaker.record_success()
    assert breaker.state == CircuitState.CLOSED


def test_grounding_abstains_from_generic_criticism() -> None:
    text = "Kontenmu katah, nyatanya apa ?"
    draft = ComplaintPrediction(
        is_complaint=True,
        complaint_type="municipal_issue",
        category="Administrative Services",
        urgency="high",
        summary="Keluhan layanan publik",
        evidence_spans=[text],
    )

    repaired = repair_and_calibrate(draft, text)

    assert repaired.is_complaint is False
    assert repaired.category is None
    assert repaired.urgency is None
    assert repaired.summary is None
    assert "SELECTIVE_ABSTENTION_NO_ACTIONABLE_EVIDENCE" in repaired.reason_codes


def test_grounding_repairs_category_urgency_summary_and_evidence_from_source() -> None:
    text = "Pak benerin jl lontar pak tolong sama hr muhammad pak tolongggg sama kutai"
    draft = ComplaintPrediction(
        is_complaint=True,
        complaint_type="municipal_issue",
        category="Administrative Services",
        urgency="high",
        summary="Keluhan tentang parkir liar dan jukir nakal di Surabaya",
        evidence_spans=["Pak"],
    )

    repaired = repair_and_calibrate(draft, text)
    assessment = assess_prediction(repaired, text, provider="sahabat_ai")

    assert repaired.category == "Road and Transportation"
    assert repaired.urgency == "medium"
    assert repaired.summary == text
    assert repaired.evidence_spans == [text]
    assert all(span.casefold() in text.casefold() for span in repaired.evidence_spans)
    assert assessment.evidence_exact is True
    assert assessment.summary_supported is True


def test_grounding_drops_locations_not_present_in_comment() -> None:
    text = "Sampah menumpuk dan bau, mohon segera diambil."
    draft = ComplaintPrediction(
        is_complaint=True,
        complaint_type="municipal_issue",
        category="Waste and Environmental Cleanliness",
        urgency="medium",
        summary=text,
        evidence_spans=["Sampah menumpuk dan bau"],
        location_mentions=[{
            "text": "Jalan Tunjungan",
            "type": "street",
            "evidence_span": "Jalan Tunjungan",
        }],
    )

    repaired = repair_and_calibrate(draft, text)

    assert repaired.location_mentions == []
    assert "UNSUPPORTED_LOCATION_DROPPED" in repaired.uncertainty_reasons


def test_short_keywords_do_not_match_inside_unrelated_words() -> None:
    # "anggota" contains the letters "got" and "otomatis" contains "mati";
    # neither is evidence of drainage trouble or a utility outage.
    text = "Anggota panitia otomatis hadir dalam acara tersebut."

    assert is_actionable(text) is False
    result = asyncio.run(RuleBasedProvider().analyze(text))
    assert result.prediction.is_complaint is False


@pytest.mark.parametrize("text", [
    "pikire lewat kunu cek ga macet",
    "Jalan Ngagel tidak rusak kok.",
    "Got depan rumah tidak mampet.",
    "Tidak ada sampah menumpuk di sini.",
    "Kalau hujan mungkin banjir kali ya?",
    "wkwkwk Surabaya utara",
])
def test_grounding_rejects_negated_hypothetical_and_contextless_reactions(text: str) -> None:
    assert is_actionable(text) is False


@pytest.mark.parametrize(("text", "expected_category"), [
    ("Dalan nang Jl Lontar jeglong, tulung didandani.", "Road and Transportation"),
    ("Got Jalan Ngagel tumpat, banyune nggenang.", "Drainage and Flooding"),
    ("Sampah nang pasar numpuk lan mambu, tulung resiki.", "Waste and Environmental Cleanliness"),
    ("Pipa PDAM Jalan Darmo bocor, tulung dibenerno.", "Water and Utilities"),
    ("Laporan saya durung ditanggapi kelurahan.", "Administrative Services"),
    ("Parkir liar nutupi trotoar, mohon ditertibkan.", "Public Order and Safety"),
])
def test_grounding_supports_concrete_indonesian_and_surabaya_javanese(
    text: str,
    expected_category: str,
) -> None:
    assert is_actionable(text) is True
    assert strongest_category(text)[0] == expected_category


@pytest.mark.parametrize(("text", "expected_category"), [
    ("Sampah menumpuk di Jalan Darmo, mohon segera diambil.", "Waste and Environmental Cleanliness"),
    ("Banjir menggenang di Jalan Ngagel, mohon salurannya dibenahi.", "Drainage and Flooding"),
    ("Parkir liar menutup jalan dan trotoar, mohon ditertibkan.", "Public Order and Safety"),
])
def test_problem_category_wins_over_location_or_surface_word(
    text: str,
    expected_category: str,
) -> None:
    assert strongest_category(text)[0] == expected_category


def test_active_taxonomy_has_research_annotation_rules(project_root) -> None:
    import yaml

    payload = yaml.safe_load((project_root / "config" / "taxonomy.yaml").read_text(encoding="utf-8"))
    registry = TaxonomyRegistry.load(project_root / "config")

    assert registry.version == "taxonomy-v2"
    assert set(payload["category_rules"]) == set(registry.categories)
    assert all(payload["category_rules"][name]["include"] for name in registry.categories)
    assert payload["precedence_examples"]


def test_literal_street_extractor_does_not_lose_later_real_street_name() -> None:
    text = "Mohon perbaiki jalan berlubang dan berbahaya di Jalan Ngagel, Surabaya."

    locations = extract_literal_locations(text)

    assert [item.text for item in locations] == ["Jalan Ngagel"]
    assert locations[0].evidence_span in text
