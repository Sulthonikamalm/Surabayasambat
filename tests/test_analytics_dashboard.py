from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import json

from fastapi import FastAPI
import httpx
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.database.base import Base
from app.database.models import ModelPrediction, RawSignal
from app.database.session import get_db
from app.modules.analytics.routes import router
from app.modules.analytics.service import AnalyticsService, DashboardFilters


ACTIVE_PROMPT = "active-v3"


def _database() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return Session(engine)


def _add_prediction(
    db: Session,
    *,
    number: int,
    category: str,
    raw_text: str,
    provider: str = "sahabat_ai",
    prompt: str = ACTIVE_PROMPT,
    schema_valid: bool = True,
    fallback_used: bool = False,
) -> None:
    source_time = datetime(2026, 1, number, 12, tzinfo=timezone.utc)
    signal = RawSignal(
        signal_hash=f"signal-{number}",
        platform="instagram",
        source_account="@warga",
        post_url=f"https://example.test/post/{number}",
        raw_text=raw_text,
        comment_created_at=source_time,
        created_at=source_time,
    )
    db.add(signal)
    db.flush()
    db.add(ModelPrediction(
        inference_key=f"prediction-{number}",
        signal_id=signal.id,
        model_provider=provider,
        model_id="test-model",
        model_version="test",
        prompt_version=prompt,
        taxonomy_version="taxonomy-v2",
        is_complaint=True,
        complaint_type="municipal_issue",
        category=category,
        urgency="medium",
        summary=raw_text,
        location_mentions_json="[]",
        evidence_spans_json=json.dumps([raw_text]),
        reason_codes_json="[]",
        selected_as_candidate=True,
        needs_human_review=True,
        uncertainty_reasons_json="[]",
        schema_valid=schema_valid,
        fallback_used=fallback_used,
        created_at=datetime(2026, 7, number, 12, tzinfo=timezone.utc),
    ))


def _seed_quality_matrix(db: Session) -> None:
    _add_prediction(
        db,
        number=1,
        category="Road and Transportation",
        raw_text="Mohon perbaiki jalan berlubang yang membahayakan warga.",
    )
    _add_prediction(
        db,
        number=2,
        category="Drainage and Flooding",
        raw_text="Tolong bersihkan drainase mampet yang menyebabkan genangan.",
    )
    _add_prediction(
        db,
        number=3,
        category="Administrative Services",
        raw_text="Pelayanan administrasi belum ditanggapi, mohon diperbaiki.",
        provider="Legacy-Ollama",
        prompt="Legacy-V1",
    )
    _add_prediction(
        db,
        number=4,
        category="Waste and Environmental Cleanliness",
        raw_text="Sampah menumpuk dan bau, tolong segera bersihkan.",
        provider="rule_based",
        fallback_used=True,
    )
    _add_prediction(
        db,
        number=5,
        category="Water and Utilities",
        raw_text="Pipa bocor mengalir terus, mohon segera perbaiki.",
        prompt="active-v2",
    )
    db.commit()


def _distribution(payload: dict) -> dict[str, dict]:
    return {item["key"]: item for item in payload["category_distribution"]}


def test_category_and_quality_filters_are_independent_facets() -> None:
    db = _database()
    try:
        _seed_quality_matrix(db)
        service = AnalyticsService(db, ACTIVE_PROMPT)

        road = service.dashboard(DashboardFilters(
            category="Road and Transportation",
            quality="all",
        ))
        categories = _distribution(road)

        assert road["metrics"]["total_problems"] == 1
        # The active category does not erase sibling category card counts.
        assert categories["Road and Transportation"]["count"] == 1
        assert categories["Drainage and Flooding"]["count"] == 1
        assert categories["Administrative Services"]["count"] == 1
        assert categories["Waste and Environmental Cleanliness"]["count"] == 1
        # Quality availability remains scoped to the active Road category.
        assert road["available_quality_counts"] == {
            "current": 1,
            "outdated": 0,
            "legacy": 0,
            "fallback": 0,
        }

        expected = {
            "current": 2,
            "outdated": 1,
            "legacy": 1,
            "fallback": 1,
            "all": 5,
        }
        for quality, total in expected.items():
            payload = service.dashboard(DashboardFilters(quality=quality))
            assert payload["metrics"]["total_problems"] == total

        current = service.dashboard(DashboardFilters(quality="current"))
        assert current["metrics"]["current_ai_problems"] == 2
        assert current["metrics"]["strongly_grounded_ai_problems"] == 2
        assert current["metrics"]["trusted_ai_problems"] == 2
        assert current["table"]["items"][0]["analysis"]["grounding"]["label"] == "strong"
    finally:
        db.close()


def test_analysis_activity_uses_inference_time_and_dataset_range_uses_source_time() -> None:
    db = _database()
    try:
        _seed_quality_matrix(db)
        payload = AnalyticsService(db, ACTIVE_PROMPT).dashboard(DashboardFilters(
            start_date=date(2026, 7, 1),
            end_date=date(2026, 7, 2),
            quality="all",
        ))

        # Source comments are from January, so the occurrence-based problem
        # table is empty, while the analysis activity correctly records the
        # two inference completions in the requested July interval.
        assert payload["metrics"]["total_problems"] == 0
        assert payload["analysis_activity"] == [
            {"date": "2026-07-01", "count": 1},
            {"date": "2026-07-02", "count": 1},
        ]
        assert payload["dataset_range"] == {
            "start_date": "2026-01-01",
            "end_date": "2026-01-05",
        }
    finally:
        db.close()


def test_routes_use_injected_active_prompt(project_root) -> None:
    async def scenario() -> None:
        db = _database()
        try:
            _seed_quality_matrix(db)
            application = FastAPI()
            application.include_router(router)
            application.dependency_overrides[get_db] = lambda: db
            application.dependency_overrides[get_settings] = lambda: Settings(
                project_root=project_root,
                database_url="sqlite:///:memory:",
                prompt_version=ACTIVE_PROMPT,
                scheduler_enabled=False,
            )

            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application),
                base_url="http://test",
            ) as client:
                response = await client.get(
                    "/api/analytics/dashboard", params={"quality": "current"}
                )
                assert response.status_code == 200, response.text
                assert response.json()["metrics"]["total_problems"] == 2

                invalid = await client.get(
                    "/api/analytics/dashboard", params={"quality": "invented"}
                )
                assert invalid.status_code == 422
        finally:
            db.close()

    asyncio.run(scenario())
