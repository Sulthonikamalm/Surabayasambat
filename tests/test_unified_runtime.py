from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import httpx
from sqlalchemy import select

from app.config import Settings
from app.database import session as db_session
from app.database.models import AnalysisRun, ModelPrediction, RawSignal
from conftest import create_test_app as create_app
from app.modules.acquisition.adapters.base import AcquisitionAdapter, AcquisitionResult, ExternalAttempt
from app.modules.intelligence.circuit_breaker import CircuitBreaker
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.providers.base import IntelligenceProvider, ProviderError
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.taxonomy import TaxonomyRegistry
from app.modules.system.service import analysis_run_public


def _app(project_root, database, *, external_geocoding_enabled=False):
    settings = Settings(
        project_root=project_root,
        database_url=f"sqlite:///{database.as_posix()}",
        scheduler_enabled=False,
        external_geocoding_enabled=external_geocoding_enabled,
    )
    provider = RuleBasedProvider()
    orchestrator = IntelligenceOrchestrator(
        primary=provider,
        fallback=provider,
        taxonomy=TaxonomyRegistry.load(project_root / "config"),
        circuit_breaker=CircuitBreaker(2, 1),
    )
    return create_app(settings, orchestrator)


def test_historical_run_does_not_double_count_fallback_as_success() -> None:
    run = AnalysisRun(
        id="legacy-progress",
        status="COMPLETED",
        requested_count=10,
        processed_count=10,
        succeeded_count=10,
        failed_count=0,
        fallback_count=10,
    )

    payload = analysis_run_public(run)

    assert payload["succeeded_count"] == 0
    assert payload["fallback_count"] == 10


async def _wait_until(client: httpx.AsyncClient, path: str, predicate, attempts: int = 100):
    latest = None
    for _ in range(attempts):
        response = await client.get(path)
        assert response.status_code == 200, response.text
        latest = response.json()
        if predicate(latest):
            return latest
        await asyncio.sleep(0.02)
    raise AssertionError(f"Condition not reached for {path}: {latest}")


def test_ai_toggle_persists_and_manual_batch_updates_dashboard(project_root, tmp_path) -> None:
    async def scenario():
        database = tmp_path / "ai-dashboard.db"
        app = _app(project_root, database)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                initial = (await client.get("/api/system/ai-status")).json()
                assert initial["ai_enabled"] is False
                ingested = await client.post("/api/signals/ingest", json=[{
                    "platform": "instagram",
                    "comment_id": "manual-ai-1",
                    "source_account": "@warga",
                    "raw_text": "Mohon perbaikan di Jalan Ngagel, jalannya berlubang dan berbahaya.",
                }])
                signal_id = ingested.json()["signal_ids"][0]
                with db_session.SessionLocal() as db:
                    assert db.get(RawSignal, signal_id).analysis_status == "NOT_REQUESTED"

                enabled = await client.put("/api/system/ai-status", json={"enabled": True})
                assert enabled.status_code == 200
                assert enabled.json()["ai_enabled"] is True
                started = await client.post("/api/system/analyze-pending", json={"limit": 5})
                assert started.status_code == 202, started.text
                progress = await _wait_until(
                    client,
                    "/api/system/analysis-progress",
                    lambda data: data["status"] == "COMPLETED",
                )
                assert progress["requested_count"] == 1
                assert progress["succeeded_count"] == 1

                dashboard = (await client.get("/api/analytics/dashboard")).json()
                assert dashboard["metrics"]["total_problems"] == 1
                assert dashboard["metrics"]["urgent"] == 1
                # A bare street name resolves to a corridor, not the exact
                # position of the defect. It must remain off the precision map.
                assert dashboard["metrics"]["located"] == 0
                assert dashboard["metrics"]["unlocated"] == 1
                assert dashboard["map_points"] == []
                assert dashboard["location_funnel"]["approximate_street"] == 1

                empty = (await client.get(
                    "/api/analytics/dashboard",
                    params={"category": "Water and Utilities"},
                )).json()
                assert empty["metrics"]["total_problems"] == 0

                audit = (await client.get("/api/system/analysis-audit")).json()
                assert audit["counts"]["total_comments"] == 1
                assert audit["counts"]["analyzed"] == 1
                assert audit["counts"]["primary_valid"] == 1
                assert audit["items"][0]["raw_text"].startswith("Mohon perbaikan")
                assert audit["items"][0]["grounding"]["evidence_exact"] is True
                prediction_id = audit["items"][0]["prediction"]["id"]
                feedback = await client.put(
                    f"/api/system/analysis-audit/{prediction_id}/feedback",
                    json={"verdict": "questionable"},
                )
                assert feedback.status_code == 200, feedback.text
                filtered = (await client.get(
                    "/api/system/analysis-audit",
                    params={"verdict": "questionable"},
                )).json()
                assert filtered["total"] == 1
                assert filtered["items"][0]["human_feedback"] == "questionable"

        recreated = _app(project_root, database)
        async with recreated.router.lifespan_context(recreated):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=recreated), base_url="http://test"
            ) as client:
                assert (await client.get("/api/system/ai-status")).json()["ai_enabled"] is True

    asyncio.run(scenario())


def test_manual_all_scope_includes_explicit_archive(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path / "archive-scope.db")
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                ingested = await client.post("/api/signals/ingest", json=[
                    {
                        "platform": "instagram",
                        "comment_id": "archive-1",
                        "source_account": "@arsip",
                        "raw_text": "Tolong jalan di Ngagel yang berlubang segera diperbaiki.",
                    },
                    {
                        "platform": "instagram",
                        "comment_id": "new-1",
                        "source_account": "@baru",
                        "raw_text": "Sampah menumpuk dan bau, mohon segera diambil.",
                    },
                ])
                with db_session.SessionLocal() as db:
                    db.get(RawSignal, ingested.json()["signal_ids"][0]).is_baseline = True
                    db.commit()

                before = (await client.get("/api/system/analysis-progress")).json()
                assert before["eligible_new_count"] == 1
                assert before["eligible_archive_count"] == 1

                await client.put("/api/system/ai-status", json={"enabled": True})
                started = await client.post(
                    "/api/system/analyze-pending",
                    json={"limit": 10, "scope": "all"},
                )
                assert started.status_code == 202, started.text
                assert started.json()["requested_count"] == 2
                done = await _wait_until(
                    client,
                    "/api/system/analysis-progress",
                    lambda data: data["status"] == "COMPLETED",
                )
                assert done["processed_count"] == 2
                assert done["succeeded_count"] == 2

    asyncio.run(scenario())


class _UnavailablePrimary(IntelligenceProvider):
    provider_name = "unavailable_primary"
    model_id = "failure-injection"
    model_version = "test"
    quantization = None

    async def analyze(self, text: str):
        raise ProviderError("injected connection failure")

    async def health_check(self) -> bool:
        return False


def test_fallback_is_reviewable_and_not_reselected_as_new(project_root, tmp_path) -> None:
    async def scenario():
        settings = Settings(
            project_root=project_root,
            database_url=f"sqlite:///{(tmp_path / 'fallback-scope.db').as_posix()}",
            scheduler_enabled=False,
            external_geocoding_enabled=False,
        )
        orchestrator = IntelligenceOrchestrator(
            primary=_UnavailablePrimary(),
            fallback=RuleBasedProvider(),
            taxonomy=TaxonomyRegistry.load(project_root / "config"),
            circuit_breaker=CircuitBreaker(2, 1),
        )
        app = create_app(settings, orchestrator)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                ingested = await client.post("/api/signals/ingest", json=[{
                    "platform": "instagram",
                    "comment_id": "fallback-review-1",
                    "source_account": "@warga",
                    "raw_text": "Tolong jalan di Ngagel berlubang dan berbahaya.",
                }])
                signal_id = ingested.json()["signal_ids"][0]
                await client.put("/api/system/ai-status", json={"enabled": True})

                first = await client.post(
                    "/api/system/analyze-pending", json={"limit": 1, "scope": "recent"}
                )
                first_id = first.json()["run_id"]
                done = await _wait_until(
                    client,
                    f"/api/system/analysis-progress?run_id={first_id}",
                    lambda data: data["status"] == "COMPLETED",
                )
                assert done["succeeded_count"] == 0
                assert done["failed_count"] == 0
                assert done["fallback_count"] == 1
                while app.state.analysis_scheduler._manual_task is not None:
                    await asyncio.sleep(0.01)

                with db_session.SessionLocal() as db:
                    signal = db.get(RawSignal, signal_id)
                    attempts = list(db.scalars(
                        select(ModelPrediction).where(ModelPrediction.signal_id == signal_id)
                    ))
                    assert signal.analysis_status == "REVIEW_REQUIRED"
                    assert signal.analysis_run_id is None
                    assert any(row.fallback_used for row in attempts)
                    assert not any(row.selected_as_candidate for row in attempts)

                    # Simulate the misleading status left by an older runtime;
                    # startup reconciliation must recover the auditable state.
                    signal.analysis_status = "COMPLETED"
                    db.commit()
                app.state.analysis_scheduler._recover_interrupted_work()
                with db_session.SessionLocal() as db:
                    assert db.get(RawSignal, signal_id).analysis_status == "REVIEW_REQUIRED"

                audit = (await client.get("/api/system/analysis-audit")).json()
                assert audit["counts"]["fallback_review"] == 1
                assert audit["counts"]["waiting_new"] == 0

                new_scope = await client.post(
                    "/api/system/analyze-pending", json={"limit": 1, "scope": "recent"}
                )
                assert new_scope.json()["requested_count"] == 0

                retry = await client.post(
                    "/api/system/analyze-pending", json={"limit": 1, "scope": "fallback"}
                )
                assert retry.status_code == 202, retry.text
                assert retry.json()["requested_count"] == 1

    asyncio.run(scenario())


class _FakeAcquisitionAdapter(AcquisitionAdapter):
    def __init__(self):
        self.post_round = 0
        self.comment_round = 0
        self.closed = False

    @property
    def token_summary(self):
        return {"configured": 1, "available": 1, "token_status": [{"index": 1, "status": "active"}]}

    async def fetch_posts(self, platform, profile_url, limit=10, only_newer_than=None):
        self.post_round += 1
        count = 5 if self.post_round == 1 else 6
        return AcquisitionResult(
            items=[{
                "url": "https://www.instagram.com/p/test-post/",
                "shortCode": "test-post",
                "caption": "Laporan jalan rusak, banjir, sampah, dan macet di Surabaya",
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "commentsCount": count,
            }],
            token_index=1,
            api_status="success",
            status_code=200,
            attempts=(ExternalAttempt(1, 200, "success", 1),),
        )

    async def fetch_comments(self, post_url, limit=100, platform="instagram"):
        self.comment_round += 1
        items = [{
            "id": "comment-1",
            "text": "Mohon jalan rusak di Jalan Ngagel segera diperbaiki.",
            "postUrl": post_url,
            "shortCode": "test-post",
        }]
        if self.comment_round > 1:
            items.append({
                "id": "comment-2",
                "text": "Pipa bocor di Rungkut, air mengalir terus.",
                "postUrl": post_url,
                "shortCode": "test-post",
            })
        return AcquisitionResult(
            items=items,
            token_index=1,
            api_status="success",
            status_code=200,
            attempts=(ExternalAttempt(1, 200, "success", len(items)),),
        )

    async def health_check(self):
        return True

    async def aclose(self):
        self.closed = True


def test_account_discovery_pipeline_respects_ai_switch_and_deduplicates(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path / "acquisition.db")
        fake = _FakeAcquisitionAdapter()
        async with app.router.lifespan_context(app):
            app.state.acquisition_coordinator.adapter = fake
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                source = await client.post("/api/acquisition/sources", json={
                    "profile_url": "https://www.instagram.com/dishubsurabaya/",
                    "priority_level": 1,
                })
                assert source.status_code == 201, source.text

                first = await client.post("/api/acquisition/fetch-latest")
                assert first.status_code == 202, first.text
                status = await _wait_until(client, "/api/acquisition/status", lambda data: not data["is_running"])
                assert status["run"]["status"] == "COMPLETED"
                comments = (await client.get("/api/acquisition/comments")).json()
                assert comments["total"] == 1
                assert comments["comments"][0]["analysis_status"] == "NOT_REQUESTED"

                await client.put("/api/system/ai-status", json={"enabled": True})
                second = await client.post("/api/acquisition/fetch-latest")
                assert second.status_code == 202
                await _wait_until(client, "/api/acquisition/status", lambda data: not data["is_running"])
                comments = (await client.get("/api/acquisition/comments", params={"per_page": 10})).json()
                assert comments["total"] == 2
                statuses = {row["signal_hash"]: row["analysis_status"] for row in comments["comments"]}
                assert sorted(statuses.values()) == ["NOT_REQUESTED", "PENDING"]

                usage = (await client.get("/api/acquisition/usage")).json()
                assert usage["total_calls"] == 4
                assert usage["total_cost"] == 0.128
                runs = (await client.get("/api/acquisition/runs")).json()
                assert runs["total"] == 2

                source_key = source.json()["source"]["source_key"]
                assert (await client.delete(f"/api/acquisition/sources/{source_key}")).status_code == 200
        assert fake.closed is True

    asyncio.run(scenario())


def test_missing_geocoder_never_creates_city_center_fallback(project_root, tmp_path) -> None:
    async def scenario():
        app = _app(project_root, tmp_path / "no-geocoder.db", external_geocoding_enabled=False)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                candidate = await client.get("/api/geospatial/candidates", params={"location": "lokasi tidak diketahui xyz"})
                assert candidate.status_code == 200
                assert candidate.json()["candidates"] == []
                assert candidate.json()["status"] == "EXTERNAL_DISABLED"

    asyncio.run(scenario())
