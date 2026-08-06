"""Export database data to static JSON files for Vercel demo deployment.

Run from the project root:
    python scripts/export_demo_data.py

Generates JSON files in vercel-demo/api/ that mirror the FastAPI endpoint responses.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

# Ensure project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
os.chdir(PROJECT_ROOT)

from app.config import get_settings
from app.database import session as db_session
from app.database.models import (
    AcquisitionSource,
    AnalysisRun,
    IngestionRun,
    ModelPrediction,
    RawSignal,
    SystemState,
)
from app.modules.analytics.service import AnalyticsService, DashboardFilters
from app.modules.acquisition.service import AcquisitionService
from sqlalchemy import func, select


OUTPUT_DIR = PROJECT_ROOT / "vercel-demo" / "api"


def json_serial(obj):
    """JSON serializer for objects not serializable by default json code."""
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, set):
        return list(obj)
    raise TypeError(f"Type {type(obj)} not serializable")


def write_json(name: str, data):
    path = OUTPUT_DIR / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, default=json_serial, indent=None, separators=(",", ":"))
    size_kb = path.stat().st_size / 1024
    print(f"  [OK] {name}.json ({size_kb:.1f} KB)")


def export_dashboard(db, settings):
    """Export the main analytics dashboard (default: all data, no filters)."""
    service = AnalyticsService(db, settings.prompt_version)

    # Export default (all data) dashboard
    filters = DashboardFilters(page=1, per_page=20)
    dashboard = service.dashboard(filters)
    write_json("analytics_dashboard", dashboard)

    # Export a few pages for pagination demo
    total_pages = dashboard.get("table", {}).get("pages", 1)
    for page_num in range(2, min(total_pages + 1, 6)):  # max 5 pages
        page_filters = DashboardFilters(page=page_num, per_page=20)
        page_data = service.dashboard(page_filters)
        write_json(f"analytics_dashboard_page_{page_num}", page_data)

    # Export summary
    summary_data = {**service.summary(), "model_health": service.model_health()}
    write_json("analytics_summary", summary_data)


def export_sources(db, settings):
    """Export acquisition sources."""
    sources = db.scalars(select(AcquisitionSource).order_by(AcquisitionSource.id)).all()
    data = {
        "sources": [
            {
                "source_id": s.source_key,
                "source_account": s.source_account,
                "platform": s.platform,
                "priority_level": s.priority_level,
                "monitoring_window_days": s.monitoring_window_days,
                "status": s.status,
                "notes": s.notes,
                "is_active": s.status == "active",
            }
            for s in sources
        ],
        "active_count": sum(s.status == "active" for s in sources),
    }
    write_json("sources", data)


def export_comments(db, settings):
    """Export recent raw signals/comments."""
    total = db.scalar(select(func.count(RawSignal.id))) or 0
    rows = db.scalars(
        select(RawSignal).order_by(RawSignal.created_at.desc()).limit(200)
    ).all()
    data = {
        "comments": [
            {
                "signal_id": row.id,
                "comment_id_hash": row.signal_hash,
                "source_account": row.source_account,
                "comment_text": row.raw_text,
                "comment_created_at": row.comment_created_at.isoformat() if row.comment_created_at else None,
                "post_url": row.post_url,
                "is_baseline": row.is_baseline,
                "analysis_status": row.analysis_status,
            }
            for row in rows
        ],
        "total": total,
        "page": 1,
        "per_page": 200,
    }
    write_json("comments", data)


def export_system_status(db, settings):
    """Export system status for monitoring view."""
    # System state
    state = db.scalars(select(SystemState)).first()
    monitoring = {
        "monitoring_enabled": state.monitoring_enabled if state else False,
        "monitoring_interval_minutes": state.monitoring_interval_minutes if state else 120,
        "max_posts_per_source": state.max_posts_per_source if state else 10,
        "comments_per_post": state.comments_per_post if state else 100,
    }

    # Ingestion runs
    runs = db.scalars(
        select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(20)
    ).all()
    runs_data = [
        {
            "id": r.id,
            "trigger": r.trigger,
            "status": r.status,
            "source": r.source,
            "discovered_count": r.discovered_count,
            "inserted_count": r.inserted_count,
            "duplicate_count": r.duplicate_count,
            "comment_count": r.comment_count,
            "baseline_count": r.baseline_count,
            "estimated_cost": r.estimated_cost,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        }
        for r in runs
    ]

    # Total stats
    total_raw = db.scalar(select(func.count(RawSignal.id))) or 0
    total_processed = db.scalar(select(func.count(ModelPrediction.id))) or 0
    total_complaints = db.scalar(
        select(func.count(ModelPrediction.id)).where(ModelPrediction.is_complaint.is_(True))
    ) or 0

    status_data = {
        "system_active": monitoring["monitoring_enabled"],
        "is_scraping": False,
        "runtime_persistence": "database",
        "scheduler": {"status": "demo", "next_run": None},
        "acquisition": {
            "is_running": False,
            "active_run": None,
            "last_completed": runs_data[0] if runs_data else None,
        },
        "monitoring": monitoring,
        "total_raw": total_raw,
        "total_processed": total_processed,
        "total_complaints": total_complaints,
    }
    write_json("status", status_data)

    # Sync status
    sync_data = {
        "last_sync_at": None,
        "total_raw": total_raw,
        "total_processed": total_processed,
        "total_complaints": total_complaints,
        "is_running": False,
        "last_error": None,
        "contract": "database ingestion; demo mode",
    }
    write_json("sync-status", sync_data)

    # Usage
    acquisition_service = AcquisitionService(db, settings)
    usage = acquisition_service.usage_public(None)
    write_json("usage", usage)

    # Runs
    write_json("acquisition_runs", {"runs": runs_data, "total": len(runs_data)})

    # Posts
    posts = acquisition_service.posts_public(1, 50)
    write_json("posts", posts)

    # Acquisition status (for /api/acquisition/status)
    acq_status = acquisition_service.status_public(False)
    write_json("acquisition_status", acq_status)

    # Acquisition sources in module format (for /api/acquisition/sources)
    acq_sources = acquisition_service.sources_public()
    write_json("acquisition_sources", acq_sources)

    # Monitoring settings (for /api/acquisition/monitoring-settings)
    write_json("monitoring-settings", monitoring)

    # Acquisition comments (for /api/acquisition/comments)
    acq_comments = acquisition_service.comments_public(1, 20)
    write_json("acquisition_comments", acq_comments)

    # Acquisition runs in module format (for /api/acquisition/runs)
    acq_runs = acquisition_service.runs_public(1, 15)
    write_json("acquisition_runs_page", acq_runs)


def export_ai_status(db, settings):
    """Export AI analysis status for AI analysis view."""
    state = db.scalars(select(SystemState)).first()
    ai_status = {
        "ai_enabled": state.ai_enabled if state else False,
        "model_connected": False,
        "model_id": settings.llm_model_id,
        "model_version": settings.llm_model_version,
        "provider": settings.llm_provider,
    }
    write_json("ai-status", ai_status)

    # Analysis runs
    analysis_runs = db.scalars(
        select(AnalysisRun).order_by(AnalysisRun.started_at.desc()).limit(20)
    ).all()
    analysis_progress = {
        "is_running": False,
        "current_run": None,
        "recent_runs": [
            {
                "id": r.id,
                "status": r.status,
                "requested_count": r.requested_count,
                "processed_count": r.processed_count,
                "succeeded_count": r.succeeded_count,
                "failed_count": r.failed_count,
                "fallback_count": r.fallback_count,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in analysis_runs
        ],
    }
    write_json("analysis-progress", analysis_progress)

    # Analysis audit — recent predictions with their raw text
    recent_predictions = db.execute(
        select(ModelPrediction, RawSignal)
        .outerjoin(RawSignal, ModelPrediction.signal_id == RawSignal.id)
        .order_by(ModelPrediction.created_at.desc())
        .limit(100)
    ).all()
    audit_items = []
    for pred, signal in recent_predictions:
        audit_items.append({
            "prediction_id": pred.id,
            "signal_id": pred.signal_id,
            "model_provider": pred.model_provider,
            "model_id": pred.model_id,
            "model_version": pred.model_version,
            "prompt_version": pred.prompt_version,
            "is_complaint": pred.is_complaint,
            "category": pred.category,
            "urgency": pred.urgency,
            "summary": pred.summary,
            "schema_valid": pred.schema_valid,
            "fallback_used": pred.fallback_used,
            "fallback_reason": pred.fallback_reason,
            "latency_ms": pred.latency_ms,
            "created_at": pred.created_at.isoformat() if pred.created_at else None,
            "raw_text": signal.raw_text if signal else None,
            "source_account": signal.source_account if signal else None,
            "comment_created_at": signal.comment_created_at.isoformat() if signal and signal.comment_created_at else None,
        })
    write_json("analysis-audit", {"items": audit_items, "total": len(audit_items)})


def export_health(db, settings):
    """Export health endpoint data."""
    total_raw = db.scalar(select(func.count(RawSignal.id))) or 0
    health = {
        "status": "ok",
        "database": "connected",
        "scheduler": {"status": "demo"},
        "acquisition": {"is_running": False},
        "paper_scope": "plug-and-play civic issue intelligence",
        "api_contract": "unified-dashboard-v2",
    }
    write_json("health", health)


def export_dashboard_init(db, settings):
    """Export combined dashboard-init endpoint."""
    total_raw = db.scalar(select(func.count(RawSignal.id))) or 0
    total_processed = db.scalar(select(func.count(ModelPrediction.id))) or 0
    total_complaints = db.scalar(
        select(func.count(ModelPrediction.id)).where(ModelPrediction.is_complaint.is_(True))
    ) or 0
    sources = db.scalars(select(AcquisitionSource)).all()
    state = db.scalars(select(SystemState)).first()

    data = {
        "status": {
            "system_active": state.monitoring_enabled if state else False,
            "is_scraping": False,
            "runtime_persistence": "database",
            "scheduler": {"status": "demo"},
            "acquisition": {"is_running": False},
            "monitoring": {
                "monitoring_enabled": state.monitoring_enabled if state else False,
                "monitoring_interval_minutes": state.monitoring_interval_minutes if state else 120,
            },
            "total_raw": total_raw,
            "total_processed": total_processed,
            "total_complaints": total_complaints,
        },
        "usage": {"tokens": [], "total_cost": 0, "total_requests": 0},
        "sources": {
            "sources": [
                {
                    "source_id": s.source_key,
                    "source_account": s.source_account,
                    "platform": s.platform,
                    "status": s.status,
                    "is_active": s.status == "active",
                }
                for s in sources
            ],
            "active_count": sum(s.status == "active" for s in sources),
        },
        "stats": {
            "total_posts": 0,
            "total_comments": total_raw,
            "total_raw": total_raw,
            "total_processed": total_processed,
            "total_complaints": total_complaints,
        },
    }
    write_json("dashboard-init", data)


def export_geospatial(db, settings):
    """Export geospatial candidates."""
    from app.database.models import PredictionLocation
    locations = db.scalars(
        select(PredictionLocation)
        .where(PredictionLocation.status == "RESOLVED")
        .limit(500)
    ).all()
    candidates = [
        {
            "prediction_id": loc.prediction_id,
            "raw_location_text": loc.raw_location_text,
            "normalized_location_text": loc.normalized_location_text,
            "display_name": loc.display_name,
            "status": loc.status,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "confidence": loc.confidence,
            "provider": loc.provider,
            "match_type": loc.match_type,
            "administrative_boundary": loc.administrative_boundary,
        }
        for loc in locations
    ]
    write_json("geospatial_candidates", {"candidates": candidates, "total": len(candidates)})


def main():
    print("=" * 60)
    print("SurabayaSambat - Export Demo Data for Vercel")
    print("=" * 60)

    settings = get_settings()
    db_session.configure_database(settings)

    # Run Alembic migrations to ensure schema is up to date
    from app.database.migrate import upgrade_database
    upgrade_database(settings)

    db = db_session.SessionLocal()

    try:
        print(f"\nDatabase: {settings.database_url}")
        print(f"Output:   {OUTPUT_DIR}\n")
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

        print("Exporting data...")
        export_dashboard(db, settings)
        export_sources(db, settings)
        export_comments(db, settings)
        export_system_status(db, settings)
        export_ai_status(db, settings)
        export_health(db, settings)
        export_dashboard_init(db, settings)
        export_geospatial(db, settings)

        print(f"\n[DONE] All data exported to {OUTPUT_DIR}")
        print("   Run 'cd vercel-demo && npx serve .' to test locally")
    finally:
        db.close()


if __name__ == "__main__":
    main()
