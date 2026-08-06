"""CLI for the frozen, idempotent legacy data migration."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import Settings
from app.database.migrate import upgrade_database
from app.database.models import (
    ComplaintCase,
    ExternalRequestLog,
    IngestionRun,
    ModelPrediction,
    RawSignal,
)
from app.database.session import build_engine
from app.modules.evaluation.legacy_migration import (
    LegacyMigrator,
    snapshot_manifest,
    write_migration_artifacts,
)
from sqlalchemy.orm import Session


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=ROOT / "baseline" / "legacy_data")
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "surabayasambat_unified.db")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "migration")
    args = parser.parse_args()

    before = snapshot_manifest(args.snapshot)
    database = args.database.resolve()
    database.parent.mkdir(parents=True, exist_ok=True)
    settings = Settings(project_root=ROOT, database_url=f"sqlite:///{database.as_posix()}", scheduler_enabled=False)
    settings.ensure_directories()
    upgrade_database(settings)
    engine = build_engine(settings)
    with Session(engine) as db:
        summary = LegacyMigrator(db, args.snapshot.resolve()).run()
        counts = {
            "raw_signals": db.scalar(select(func.count(RawSignal.id))),
            "model_predictions": db.scalar(select(func.count(ModelPrediction.id))),
            "verified_cases": db.scalar(select(func.count(ComplaintCase.id))),
            "ingestion_runs": db.scalar(select(func.count(IngestionRun.id))),
            "external_request_logs": db.scalar(select(func.count(ExternalRequestLog.id))),
            "external_estimated_cost": round(
                float(db.scalar(select(func.coalesce(func.sum(ExternalRequestLog.estimated_cost), 0.0))) or 0.0),
                4,
            ),
        }
    after = snapshot_manifest(args.snapshot)
    if before != after:
        raise RuntimeError("Frozen snapshot checksum changed during migration")
    write_migration_artifacts(summary, args.output.resolve())
    print(json.dumps({"migration": summary.public_dict(), "database": counts, "snapshot_unchanged": True}, indent=2))
    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
