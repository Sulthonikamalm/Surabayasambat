from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.database.base import Base
from app.database.models import ExternalRequestLog, IngestionRun
from app.modules.evaluation.legacy_migration import LegacyMigrator, snapshot_manifest


def _write_minimal_snapshot(root: Path) -> None:
    monitoring = root / "monitoring"
    dashboard = root / "dashboard"
    monitoring.mkdir(parents=True)
    dashboard.mkdir(parents=True)
    (monitoring / "source_registry.csv").write_text(
        "source_id,source_account,platform,priority_level,monitoring_window_days,status,notes\n",
        encoding="utf-8",
    )
    (monitoring / "raw_instagram_posts.csv").write_text("post_id_hash\n", encoding="utf-8")
    (monitoring / "raw_comments.csv").write_text("comment_id_hash\n", encoding="utf-8")
    history = [{
        "timestamp": "2026-06-06T05:46:10Z",
        "trigger": "manual",
        "posts_discovered": 4,
        "new_posts": 3,
        "new_comments": 1,
        "baseline_comments": 1,
        "saved_comments": 2,
        "skipped_low_relevance": 1,
        "skipped_zero_comments": 1,
        "api_calls_session": 2,
        "estimated_cost_session": 0.064,
    }]
    duplicate_request = {
        "timestamp": "2026-06-06T05:40:00Z",
        "method": "comments",
        "target_url": "https://www.instagram.com/p/example/",
        "token_index": 1,
        "status_code": 201,
        "result_count": 10,
        "api_status": "success",
        "estimated_cost": 0.032,
    }
    usage = [
        duplicate_request,
        dict(duplicate_request),
        {
            "timestamp": "2026-07-05T06:00:37Z",
            "method": "posts",
            "target_url": "https://www.instagram.com/example/",
            "token_index": 2,
            "status_code": 201,
            "result_count": 5,
            "api_status": "success",
            "estimated_cost": 0.032,
        },
    ]
    (monitoring / "scrape_history.json").write_text(json.dumps(history), encoding="utf-8")
    (monitoring / "api_usage_log.json").write_text(json.dumps(usage), encoding="utf-8")
    connection = sqlite3.connect(dashboard / "complaints_v2.db")
    connection.execute("CREATE TABLE complaints (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()


def test_monitoring_history_and_usage_are_preserved_idempotently(tmp_path) -> None:
    snapshot = tmp_path / "snapshot"
    _write_minimal_snapshot(snapshot)
    before = snapshot_manifest(snapshot)
    engine = create_engine(f"sqlite:///{(tmp_path / 'target.db').as_posix()}")
    Base.metadata.create_all(engine)

    with Session(engine) as db:
        first = LegacyMigrator(db, snapshot).run()
        assert first.ingestion_runs_inserted == 1
        assert first.external_requests_inserted == 3
        assert first.external_requests_existing == 0

        historical = db.scalar(
            select(IngestionRun).where(IngestionRun.source == "legacy-monitoring")
        )
        assert historical is not None
        assert historical.status == "COMPLETED"
        assert historical.external_request_count == 2
        assert historical.billable_request_count == 2
        assert historical.estimated_cost == 0.064
        assert historical.discovered_count == 4
        assert historical.inserted_count == 2
        assert historical.comment_count == 2
        assert historical.baseline_count == 1
        assert historical.rejected_count == 2
        assert historical.queue_total == 2

        linked = db.scalar(
            select(func.count(ExternalRequestLog.id)).where(
                ExternalRequestLog.run_id == historical.id
            )
        )
        unassigned = db.scalar(
            select(func.count(ExternalRequestLog.id)).where(
                ExternalRequestLog.run_id.is_(None)
            )
        )
        assert linked == 2
        assert unassigned == 1

        import_run = db.get(IngestionRun, "legacy-csv-v1")
        assert import_run is not None
        import_audit_before = {
            "status": import_run.status,
            "discovered_count": import_run.discovered_count,
            "inserted_count": import_run.inserted_count,
            "duplicate_count": import_run.duplicate_count,
            "rejected_count": import_run.rejected_count,
            "started_at": import_run.started_at,
            "finished_at": import_run.finished_at,
        }

        second = LegacyMigrator(db, snapshot).run()
        assert second.ingestion_runs_inserted == 0
        assert second.ingestion_runs_existing == 1
        assert second.external_requests_inserted == 0
        assert second.external_requests_existing == 3
        assert db.scalar(select(func.count(ExternalRequestLog.id))) == 3
        assert db.scalar(select(func.count(IngestionRun.id))) == 2  # import run + monitoring run
        db.refresh(import_run)
        assert {
            "status": import_run.status,
            "discovered_count": import_run.discovered_count,
            "inserted_count": import_run.inserted_count,
            "duplicate_count": import_run.duplicate_count,
            "rejected_count": import_run.rejected_count,
            "started_at": import_run.started_at,
            "finished_at": import_run.finished_at,
        } == import_audit_before

    engine.dispose()
    assert snapshot_manifest(snapshot) == before
