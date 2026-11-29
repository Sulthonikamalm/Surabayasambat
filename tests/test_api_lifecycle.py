from __future__ import annotations

import asyncio

import httpx

from app.config import Settings
from conftest import create_test_app as create_app
from app.modules.intelligence.circuit_breaker import CircuitBreaker
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.taxonomy import TaxonomyRegistry


def _app(project_root, tmp_path):
    settings = Settings(
        project_root=project_root,
        database_url=f"sqlite:///{(tmp_path / 'integration.db').as_posix()}",
        scheduler_enabled=False,
    )
    provider = RuleBasedProvider()
    orchestrator = IntelligenceOrchestrator(
        primary=provider,
        fallback=provider,
        taxonomy=TaxonomyRegistry.load(project_root / "config"),
        circuit_breaker=CircuitBreaker(2, 1),
    )
    return create_app(settings, orchestrator)


async def _ingest_and_analyze(client: httpx.AsyncClient, text: str) -> int:
    ingested = await client.post("/api/signals/ingest", json=[{
        "platform": "instagram",
        "source_account": "@test-source",
        "raw_text": text,
        "request_analysis": False,
        "provenance": {"test": True},
    }])
    assert ingested.status_code == 200, ingested.text
    signal_id = ingested.json()["signal_ids"][0]
    analyzed = await client.post(f"/api/intelligence/analyze/{signal_id}")
    assert analyzed.status_code == 200, analyzed.text
    assert analyzed.json()["final"]["needs_human_review"] is True
    return analyzed.json()["final"]["id"]


ADMIN_HEADERS = {"X-User-Id": "admin-test", "X-User-Name": "Admin Test", "X-User-Role": "ADMIN"}


def test_signal_prediction_review_case_and_audit_are_separate(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                health = (await client.get("/api/health")).json()
                assert health["database"] == "connected"
                assert health["api_contract"] == "unified-dashboard-v2"

                rejected_prediction = await _ingest_and_analyze(
                    client, "Tolong jalan di Ngagel berlubang dan berbahaya."
                )
                rejected = await client.post(f"/api/reviews/{rejected_prediction}", headers=ADMIN_HEADERS, json={
                    "reviewer_id": "reviewer-test",
                    "verification_status": "REJECTED",
                    "verified_is_complaint": False,
                    "reason_codes": ["NOT_MUNICIPAL_COMPLAINT"],
                })
                assert rejected.status_code == 200, rejected.text
                assert rejected.json()["case"] is None
                assert (await client.get("/api/cases")).json() == []

                accepted_prediction = await _ingest_and_analyze(
                    client, "Mohon sampah menumpuk di Rungkut segera diangkut."
                )
                accepted = await client.post(f"/api/reviews/{accepted_prediction}", headers=ADMIN_HEADERS, json={
                    "reviewer_id": "reviewer-test",
                    "verification_status": "VERIFIED_COMPLAINT",
                    "verified_is_complaint": True,
                    "verified_category": "Waste and Environmental Cleanliness",
                    "verified_urgency": "medium",
                    "verified_summary": "Petugas memverifikasi penumpukan sampah.",
                    "verified_location": "Rungkut",
                    "latitude": -7.321,
                    "longitude": 112.781,
                    "location_provider": "human",
                    "assigned_unit": "Dinas Lingkungan Hidup",
                    "reason_codes": ["HUMAN_CONFIRMED"],
                })
                assert accepted.status_code == 200, accepted.text
                case = accepted.json()["case"]
                assert case["verified_summary"] == "Petugas memverifikasi penumpukan sampah."
                assert case["workflow_status"] == "ASSIGNED"

                cases = (await client.get("/api/cases")).json()
                assert len(cases) == 1
                events = (await client.get(f"/api/cases/{case['id']}/events")).json()
                assert events[0]["event_type"] == "HUMAN_REVIEW"
                summary = (await client.get("/api/analytics/summary")).json()
                assert summary["verified_complaints"] == 1
                assert summary["review_queue"] == 0
    asyncio.run(scenario())


def test_ingestion_is_idempotent(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                payload = [{"platform": "instagram", "comment_id": "same-id", "raw_text": "teks sama", "request_analysis": False}]
                first = (await client.post("/api/signals/ingest", json=payload)).json()
                second = (await client.post("/api/signals/ingest", json=payload)).json()
                assert first["inserted"] == 1
                assert second["inserted"] == 0
                assert second["duplicates"] == 1
                assert first["signal_ids"] == second["signal_ids"]
    asyncio.run(scenario())
