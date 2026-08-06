from __future__ import annotations

import asyncio
import json

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.base import Base
from app.database.models import ModelPrediction, PredictionLocation, RawSignal
from app.modules.geospatial.schemas import GeocodeCandidate
from app.modules.geospatial.service import (
    GeospatialService,
    normalize_location_text,
    resolve_unresolved_predictions,
)


def _database() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return Session(engine, expire_on_commit=False)


def _prediction(db: Session, *, key: str, location: str | None, complaint: bool = True) -> ModelPrediction:
    signal = RawSignal(
        signal_hash=f"signal-{key}",
        platform="instagram",
        raw_text="Keluhan uji geospasial.",
    )
    db.add(signal)
    db.flush()
    prediction = ModelPrediction(
        inference_key=f"inference-{key}",
        signal_id=signal.id,
        model_provider="test",
        model_id="test-model",
        model_version="test-v1",
        prompt_version="test-prompt",
        taxonomy_version="taxonomy-v2",
        is_complaint=complaint,
        category="Road and Transportation" if complaint else "Other",
        urgency="medium" if complaint else "none",
        summary="Ringkasan uji.",
        location_mentions_json=json.dumps([{"text": location}]) if location else "[]",
        evidence_spans_json="[]",
        reason_codes_json="[]",
        selected_as_candidate=True,
        needs_human_review=True,
        uncertainty_reasons_json="[]",
        schema_valid=True,
        fallback_used=False,
    )
    db.add(prediction)
    db.flush()
    return prediction


def test_normalization_removes_polluted_legacy_location_clause() -> None:
    assert normalize_location_text("Jl. Apakah Selama Ini Sudah Ada Tindakan") == ""
    assert normalize_location_text("Lokasi di Jl. Ngagel, macet parah") == "jalan ngagel"
    assert normalize_location_text("Jl. Ngagel, Surabaya") == "jalan ngagel"


def test_local_gazetteer_does_not_turn_substrings_into_precise_matches(project_root) -> None:
    service = GeospatialService(
        settings=Settings(project_root=project_root, external_geocoding_enabled=False)
    )

    assert service._local_candidates("Darmo Permai Selatan V") == []
    assert service._local_candidates("Jalan Sepanjang 7A Manukan Lor") == []
    assert service._local_candidates("Jalan Ngagel Jaya Selatan") == []
    assert service._local_candidates("Jl. Apakah Selama Ini Sudah Ada Tindakan") == []
    assert service._local_candidates("Jl. Ngagel, Surabaya")[0].display_name.startswith("Jalan Ngagel")


def test_street_centroid_is_approximate_and_point_landmark_can_resolve(project_root) -> None:
    async def scenario() -> None:
        with _database() as db:
            settings = Settings(project_root=project_root, external_geocoding_enabled=False)
            service = GeospatialService(db, settings)

            street = await service.resolve_prediction(
                _prediction(db, key="street", location="Jl. Ngagel, Surabaya")
            )
            assert street.status == "APPROXIMATE_STREET"
            assert street.latitude is None and street.longitude is None
            assert street.display_name.startswith("Jalan Ngagel")

            landmark = await service.resolve_prediction(
                _prediction(db, key="landmark", location="Tugu Pahlawan")
            )
            assert landmark.status == "RESOLVED"
            assert landmark.latitude is not None and landmark.longitude is not None

    asyncio.run(scenario())


def test_missing_mentions_and_geocoder_failures_are_distinct_and_coordinate_free(project_root) -> None:
    async def scenario() -> None:
        with _database() as db:
            settings = Settings(project_root=project_root, external_geocoding_enabled=True)
            service = GeospatialService(db, settings)

            missing = await service.resolve_prediction(
                _prediction(db, key="missing", location=None)
            )
            assert missing.status == "NO_MENTION"
            assert missing.latitude is None and missing.longitude is None

            async def failed_candidates(_location_text: str) -> list[GeocodeCandidate]:
                service.last_lookup_status = "GEOCODER_ERROR"
                return []

            service.candidates = failed_candidates  # type: ignore[method-assign]
            failed = await service.resolve_prediction(
                _prediction(db, key="error", location="Tempat yang tidak ada di gazetteer")
            )
            assert failed.status == "GEOCODER_ERROR"
            assert failed.latitude is None and failed.longitude is None

    asyncio.run(scenario())


def test_close_candidates_abstain_as_ambiguous(project_root) -> None:
    async def scenario() -> None:
        with _database() as db:
            settings = Settings(project_root=project_root, external_geocoding_enabled=True)
            service = GeospatialService(db, settings)
            close_candidates = [
                GeocodeCandidate(
                    query="Lokasi A",
                    normalized_query="lokasi a",
                    display_name="Lokasi A, Kota Surabaya",
                    latitude=-7.25,
                    longitude=112.73,
                    provider="test",
                    match_type="building",
                    administrative_boundary="Kota Surabaya",
                    confidence=0.91,
                ),
                GeocodeCandidate(
                    query="Lokasi A",
                    normalized_query="lokasi a",
                    display_name="Lokasi A lainnya, Kota Surabaya",
                    latitude=-7.26,
                    longitude=112.74,
                    provider="test",
                    match_type="building",
                    administrative_boundary="Kota Surabaya",
                    confidence=0.88,
                ),
            ]

            async def ambiguous_candidates(_location_text: str) -> list[GeocodeCandidate]:
                service.last_lookup_status = "CANDIDATES_FOUND"
                return close_candidates

            service.candidates = ambiguous_candidates  # type: ignore[method-assign]
            location = await service.resolve_prediction(
                _prediction(db, key="ambiguous", location="Lokasi A")
            )
            assert location.status == "AMBIGUOUS"
            assert location.latitude is None and location.longitude is None
            assert location.display_name == "Lokasi A, Kota Surabaya"

    asyncio.run(scenario())


def test_retry_requires_an_explicit_status_allowlist(project_root) -> None:
    async def scenario() -> None:
        with _database() as db:
            settings = Settings(project_root=project_root, external_geocoding_enabled=False)
            prediction = _prediction(db, key="retry", location="Tugu Pahlawan")
            db.add(PredictionLocation(prediction_id=prediction.id, status="NOT_FOUND"))
            db.commit()

            skipped = await resolve_unresolved_predictions(db, settings, limit=10)
            assert skipped["attempted"] == 0

            retried = await resolve_unresolved_predictions(
                db, settings, limit=10, retry_statuses={"NOT_FOUND"}
            )
            assert retried == {"attempted": 1, "resolved": 1, "approximate": 0}
            stored = db.scalar(
                select(PredictionLocation).where(PredictionLocation.prediction_id == prediction.id)
            )
            assert stored.status == "RESOLVED"

    asyncio.run(scenario())
