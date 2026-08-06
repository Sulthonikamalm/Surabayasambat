"""Idempotent migration from the frozen legacy CSV and SQLite snapshots.

Legacy NLP rows are imported as *predictions*, never as verified complaint cases.
This distinction is the core safety invariant of the unified application.
"""

from __future__ import annotations

import csv
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import (
    AcquisitionPost,
    AcquisitionSource,
    ExternalRequestLog,
    IngestionRun,
    ModelPrediction,
    RawSignal,
)
from app.domain import AnalysisStatus
from app.modules.signals.normalization import source_hash


csv.field_size_limit(min(sys.maxsize, 2_147_483_647))


CATEGORY_MAP = {
    "Infrastruktur Jalan": "Road and Transportation",
    "Drainase & Banjir": "Drainage and Flooding",
    "Sampah & Lingkungan": "Waste and Environmental Cleanliness",
    "Layanan Publik": "Administrative Services",
}
URGENCY_MAP = {"Urgent": "critical", "Penting": "high", "Rendah": "low"}


@dataclass
class MigrationSummary:
    sources_inserted: int = 0
    sources_existing: int = 0
    posts_inserted: int = 0
    posts_existing: int = 0
    post_rows_merged: int = 0
    signals_inserted: int = 0
    signals_existing: int = 0
    predictions_inserted: int = 0
    predictions_existing: int = 0
    ingestion_runs_inserted: int = 0
    ingestion_runs_existing: int = 0
    external_requests_inserted: int = 0
    external_requests_existing: int = 0
    rejected: list[dict[str, str]] = field(default_factory=list)

    def public_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["rejected_count"] = len(self.rejected)
        del result["rejected"]
        return result


def _parse_datetime(value: str | None) -> datetime | None:
    if not value or not value.strip():
        return None
    normalized = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _bool(value: Any) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes"}


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _json_list(value: str | None) -> list[Any]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, list) else [parsed]
    except json.JSONDecodeError:
        return [item.strip() for item in value.split("|") if item.strip()]


def _legacy_monitoring_run_id(row: dict[str, Any], ordinal: int) -> str:
    timestamp = str(row.get("timestamp") or "unknown").replace("-", "").replace(":", "")
    timestamp = "".join(character for character in timestamp if character.isalnum())[:20]
    canonical = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    digest = hashlib.sha256(f"{ordinal}|{canonical}".encode("utf-8")).hexdigest()[:10]
    return f"legacy-monitor-{timestamp or 'unknown'}-{digest}"[:64]


def _datetime_key(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    return aware.isoformat(timespec="microseconds")


def _external_request_signature(
    *,
    run_id: str | None,
    method: str,
    target: str | None,
    token_index: int | None,
    status_code: int | None,
    api_status: str,
    result_count: int,
    estimated_cost: float,
    error_type: str | None,
    created_at: datetime,
) -> tuple[Any, ...]:
    return (
        run_id,
        method,
        target,
        token_index,
        status_code,
        api_status,
        result_count,
        round(float(estimated_cost or 0.0), 8),
        error_type,
        _datetime_key(created_at),
    )


def _external_request_signature_from_model(row: ExternalRequestLog) -> tuple[Any, ...]:
    return _external_request_signature(
        run_id=row.run_id,
        method=row.method,
        target=row.target,
        token_index=row.token_index,
        status_code=row.status_code,
        api_status=row.api_status,
        result_count=row.result_count,
        estimated_cost=row.estimated_cost,
        error_type=row.error_type,
        created_at=row.created_at,
    )


class LegacyMigrator:
    def __init__(self, db: Session, snapshot_root: Path) -> None:
        self.db = db
        self.snapshot_root = snapshot_root
        self.monitoring = snapshot_root / "monitoring"
        self.dashboard = snapshot_root / "dashboard"
        self.summary = MigrationSummary()

    def run(self) -> MigrationSummary:
        required = (
            self.monitoring / "source_registry.csv",
            self.monitoring / "raw_instagram_posts.csv",
            self.monitoring / "raw_comments.csv",
            self.dashboard / "complaints_v2.db",
        )
        missing = [str(path) for path in required if not path.exists()]
        if missing:
            raise FileNotFoundError(f"Missing frozen legacy input(s): {', '.join(missing)}")

        run = self.db.get(IngestionRun, "legacy-csv-v1")
        run_created = run is None
        if run_created:
            run = IngestionRun(
                id="legacy-csv-v1",
                trigger="migration",
                status="running",
                source="frozen-legacy-snapshot",
                started_at=datetime.now(timezone.utc),
            )
            self.db.add(run)
            self.db.flush()

        try:
            self._migrate_sources()
            self._migrate_posts()
            self._migrate_monitoring_history()
            self._migrate_signals()
            self._migrate_predictions()
            # Preserve the original import audit record on later idempotent
            # reruns. Otherwise ``finished_at`` and the inserted/duplicate
            # counters would describe the latest check rather than the import.
            if run_created:
                run.status = "completed"
                run.discovered_count = self.summary.signals_inserted + self.summary.signals_existing
                run.inserted_count = self.summary.signals_inserted
                run.duplicate_count = self.summary.signals_existing
                run.rejected_count = len(self.summary.rejected)
                run.error_type = None
                run.finished_at = datetime.now(timezone.utc)
            self.db.commit()
        except Exception as exc:
            self.db.rollback()
            # The input snapshots remain immutable; only the target transaction rolls back.
            raise RuntimeError(f"Legacy migration rolled back: {type(exc).__name__}") from exc
        return self.summary

    def _migrate_sources(self) -> None:
        with (self.monitoring / "source_registry.csv").open(encoding="utf-8-sig", newline="") as handle:
            for row_number, row in enumerate(csv.DictReader(handle), start=2):
                source_key = (row.get("source_id") or "").strip()
                account = (row.get("source_account") or "").strip()
                if not source_key or not account:
                    self._reject("source_registry.csv", row_number, "missing source_id or source_account")
                    continue
                existing = self.db.scalar(select(AcquisitionSource).where(AcquisitionSource.source_key == source_key))
                if existing:
                    self.summary.sources_existing += 1
                    continue
                self.db.add(AcquisitionSource(
                    source_key=source_key,
                    platform=(row.get("platform") or "instagram").strip().lower(),
                    source_account=account,
                    source_account_hash=source_hash(account),
                    priority_level=_int(row.get("priority_level")) or 3,
                    monitoring_window_days=_int(row.get("monitoring_window_days")),
                    status=(row.get("status") or "active").strip(),
                    notes=row.get("notes") or None,
                ))
                self.summary.sources_inserted += 1
        self.db.flush()

    def _migrate_monitoring_history(self) -> None:
        """Preserve legacy completed runs and every auditable Apify request.

        ``scrape_history.json`` was only written after a billable session
        completed. API rows outside a recorded session therefore remain
        deliberately unassigned instead of being attached to an invented run.
        """

        history_rows = self._load_json_rows(self.monitoring / "scrape_history.json")
        usage_rows = self._load_json_rows(self.monitoring / "api_usage_log.json")

        valid_usage: list[tuple[int, dict[str, Any], datetime]] = []
        for row_number, row in usage_rows:
            timestamp = _parse_datetime(str(row.get("timestamp") or ""))
            if timestamp is None:
                self._reject("api_usage_log.json", row_number, "invalid or missing timestamp")
                continue
            valid_usage.append((row_number, row, timestamp))
        valid_usage.sort(key=lambda item: (item[2], item[0]))

        valid_history: list[tuple[int, dict[str, Any], datetime]] = []
        for row_number, row in history_rows:
            timestamp = _parse_datetime(str(row.get("timestamp") or ""))
            if timestamp is None:
                self._reject("scrape_history.json", row_number, "invalid or missing timestamp")
                continue
            valid_history.append((row_number, row, timestamp))
        valid_history.sort(key=lambda item: (item[2], item[0]))

        usage_run_ids: dict[int, str] = {}
        previous_history_end: datetime | None = None
        for ordinal, (_row_number, row, finished_at) in enumerate(valid_history, start=1):
            requested_calls = _int(row.get("api_calls_session"))
            candidates = [
                item
                for item in valid_usage
                if item[0] not in usage_run_ids
                and item[2] <= finished_at
                and (previous_history_end is None or item[2] > previous_history_end)
            ]
            if requested_calls is not None:
                # A history row stores billable calls for that completed session.
                # Taking the last N in its time window avoids claiming earlier,
                # unfinished requests as part of the completed run.
                candidates = candidates[-max(requested_calls, 0):] if requested_calls else []
            run_id = _legacy_monitoring_run_id(row, ordinal)
            for usage_row_number, _usage_row, _timestamp in candidates:
                usage_run_ids[usage_row_number] = run_id
            self._upsert_monitoring_run(run_id, row, finished_at, candidates)
            previous_history_end = finished_at

        existing_counts = Counter(
            _external_request_signature_from_model(item)
            for item in self.db.scalars(select(ExternalRequestLog)).all()
        )
        source_occurrences: Counter[tuple[Any, ...]] = Counter()
        for row_number, row, timestamp in valid_usage:
            run_id = usage_run_ids.get(row_number)
            normalized = {
                "run_id": run_id,
                "method": str(row.get("method") or "unknown").strip().lower() or "unknown",
                "target": str(row.get("target_url") or row.get("target") or "").strip() or None,
                "token_index": _int(row.get("token_index")),
                "status_code": _int(row.get("status_code")),
                "api_status": str(row.get("api_status") or "unknown").strip() or "unknown",
                "result_count": _int(row.get("result_count")) or 0,
                "estimated_cost": _float(row.get("estimated_cost")) or 0.0,
                "error_type": None,
                "created_at": timestamp,
            }
            if normalized["api_status"].casefold() != "success":
                normalized["error_type"] = normalized["api_status"][:128]
            signature = _external_request_signature(**normalized)
            source_occurrences[signature] += 1
            if existing_counts[signature] >= source_occurrences[signature]:
                self.summary.external_requests_existing += 1
                continue
            self.db.add(ExternalRequestLog(**normalized))
            self.summary.external_requests_inserted += 1
        self.db.flush()

    def _load_json_rows(self, path: Path) -> list[tuple[int, dict[str, Any]]]:
        if not path.exists():
            return []
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            self._reject(path.name, 0, "invalid JSON document")
            return []
        if not isinstance(payload, list):
            self._reject(path.name, 0, "JSON root must be a list")
            return []
        rows: list[tuple[int, dict[str, Any]]] = []
        for row_number, row in enumerate(payload, start=1):
            if not isinstance(row, dict):
                self._reject(path.name, row_number, "JSON entry must be an object")
                continue
            rows.append((row_number, row))
        return rows

    def _upsert_monitoring_run(
        self,
        run_id: str,
        row: dict[str, Any],
        finished_at: datetime,
        usage_rows: list[tuple[int, dict[str, Any], datetime]],
    ) -> None:
        run = self.db.get(IngestionRun, run_id)
        if run is None:
            run = IngestionRun(id=run_id, trigger="migration", status="COMPLETED", source="legacy-monitoring")
            self.db.add(run)
            self.summary.ingestion_runs_inserted += 1
        else:
            self.summary.ingestion_runs_existing += 1

        declared_calls = _int(row.get("api_calls_session"))
        declared_cost = _float(row.get("estimated_cost_session"))
        post_calls = sum(str(item[1].get("method") or "").casefold() == "posts" for item in usage_rows)
        comment_calls = sum(str(item[1].get("method") or "").casefold() == "comments" for item in usage_rows)
        failed_calls = sum(str(item[1].get("api_status") or "").casefold() != "success" for item in usage_rows)
        saved_comments = _int(row.get("saved_comments")) or 0
        baseline_comments = _int(row.get("baseline_comments")) or 0
        skipped_low = _int(row.get("skipped_low_relevance")) or 0
        skipped_zero = _int(row.get("skipped_zero_comments")) or 0
        first_request_at = min((item[2] for item in usage_rows), default=finished_at)

        run.trigger = str(row.get("trigger") or "legacy").strip() or "legacy"
        run.status = "COMPLETED"
        run.source = "legacy-monitoring"
        run.discovered_count = _int(row.get("posts_discovered")) or 0
        run.inserted_count = saved_comments
        run.duplicate_count = 0
        run.rejected_count = skipped_low + skipped_zero
        run.api_token_index = None
        run.external_request_count = declared_calls if declared_calls is not None else len(usage_rows)
        run.billable_success = run.external_request_count > 0
        run.billable_request_count = declared_calls if declared_calls is not None else sum(
            _int(item[1].get("status_code")) in {200, 201} for item in usage_rows
        )
        run.estimated_cost = declared_cost if declared_cost is not None else sum(
            _float(item[1].get("estimated_cost")) or 0.0 for item in usage_rows
        )
        run.current_stage = "COMPLETED"
        run.progress_message = (
            "Riwayat monitoring lama: "
            f"{run.discovered_count} post ditemukan, {_int(row.get('new_posts')) or 0} post baru; "
            f"{_int(row.get('new_comments')) or 0} komentar baru dan {baseline_comments} baseline."
        )
        run.source_total = post_calls
        run.source_processed = post_calls
        run.queue_total = comment_calls
        run.queue_processed = comment_calls
        run.comment_count = saved_comments
        run.baseline_count = baseline_comments
        run.failed_count = failed_calls
        run.stop_requested = False
        run.error_type = None
        run.started_at = first_request_at
        run.finished_at = finished_at
        run.updated_at = finished_at
        self.db.flush()

    def _migrate_posts(self) -> None:
        with (self.monitoring / "raw_instagram_posts.csv").open(encoding="utf-8-sig", newline="") as handle:
            for row_number, row in enumerate(csv.DictReader(handle), start=2):
                post_hash = (row.get("post_id_hash") or "").strip()
                if not post_hash:
                    self._reject("raw_instagram_posts.csv", row_number, "missing post_id_hash")
                    continue
                source_key = (row.get("source_id") or "").strip()
                existing = self.db.scalar(select(AcquisitionPost).where(AcquisitionPost.post_hash == post_hash))
                if existing:
                    keys = set(_json_list(existing.source_keys_json))
                    before = len(keys)
                    if source_key:
                        keys.add(source_key)
                    existing.source_keys_json = json.dumps(sorted(keys), ensure_ascii=False)
                    self.summary.posts_existing += 1
                    self.summary.post_rows_merged += int(len(keys) > before)
                    continue
                reasons = _json_list(row.get("relevance_reasons"))
                self.db.add(AcquisitionPost(
                    post_hash=post_hash,
                    platform="instagram",
                    post_url=row.get("post_url") or None,
                    post_shortcode=row.get("post_shortcode") or None,
                    source_keys_json=json.dumps([source_key] if source_key else [], ensure_ascii=False),
                    caption_raw=row.get("caption_raw") or None,
                    post_created_at=_parse_datetime(row.get("post_created_at")),
                    discovered_at=_parse_datetime(row.get("discovered_at")),
                    last_checked_at=_parse_datetime(row.get("last_checked_at")),
                    comment_count_last_seen=_int(row.get("comment_count_last_seen")),
                    relevance_label=row.get("post_relevance") or None,
                    relevance_score=_int(row.get("relevance_score")),
                    relevance_reasons_json=json.dumps(reasons, ensure_ascii=False),
                    raw_payload_json=row.get("raw_json") or None,
                ))
                self.summary.posts_inserted += 1
        self.db.flush()

    def _migrate_signals(self) -> None:
        with (self.monitoring / "raw_comments.csv").open(encoding="utf-8-sig", newline="") as handle:
            for row_number, row in enumerate(csv.DictReader(handle), start=2):
                signal_hash = (row.get("comment_id_hash") or "").strip()
                if not signal_hash:
                    self._reject("raw_comments.csv", row_number, "missing comment_id_hash")
                    continue
                existing = self.db.scalar(select(RawSignal.id).where(RawSignal.signal_hash == signal_hash))
                if existing is not None:
                    self.summary.signals_existing += 1
                    continue
                account = (row.get("source_account") or "").strip() or None
                raw_text = row.get("comment_text") or ""
                provenance = {
                    "migration": "legacy-csv-v1",
                    "legacy_comment_id": row.get("comment_id") or None,
                    "legacy_queue_id": row.get("queue_id") or None,
                    "legacy_scraping_status": row.get("scraping_status") or None,
                    "empty_text_preserved": raw_text == "",
                }
                self.db.add(RawSignal(
                    signal_hash=signal_hash,
                    platform="instagram",
                    source_account=account,
                    source_account_hash=source_hash(account) if account else None,
                    post_id=row.get("post_id_hash") or None,
                    post_url=row.get("post_url") or None,
                    raw_text=raw_text,
                    comment_created_at=_parse_datetime(row.get("comment_created_at")),
                    scraped_at=_parse_datetime(row.get("scraped_at")),
                    discovered_at=_parse_datetime(row.get("scraped_at")),
                    is_baseline=_bool(row.get("is_baseline")),
                    ingestion_run_id="legacy-csv-v1",
                    provenance_json=json.dumps(provenance, ensure_ascii=False),
                    # Import does not silently submit historical personal data to a model.
                    analysis_status=AnalysisStatus.NOT_REQUESTED,
                ))
                self.summary.signals_inserted += 1
        self.db.flush()

    def _migrate_predictions(self) -> None:
        database_path = self.dashboard / "complaints_v2.db"
        # Even a SQLite `mode=ro` connection can update/checkpoint WAL sidecars.
        # Work on a disposable byte-for-byte trio so the frozen baseline remains frozen.
        with tempfile.TemporaryDirectory(prefix="surabayasambat-legacy-sqlite-") as temporary:
            work_dir = Path(temporary)
            for suffix in ("", "-wal", "-shm"):
                source = Path(f"{database_path}{suffix}")
                if source.exists():
                    shutil.copy2(source, work_dir / source.name)
            work_database = work_dir / database_path.name
            connection = sqlite3.connect(str(work_database))
            connection.row_factory = sqlite3.Row
            rows = connection.execute("SELECT * FROM complaints ORDER BY id").fetchall()
            connection.close()
            for row in rows:
                signal = self.db.scalar(select(RawSignal).where(RawSignal.signal_hash == row["comment_id_hash"]))
                if signal is None:
                    self._reject("complaints_v2.db", int(row["id"]), "prediction has no matching raw signal")
                    continue
                inference_key = f"legacy-db-{row['id']}-{row['comment_id_hash'][:16]}"
                existing = self.db.scalar(select(ModelPrediction.id).where(ModelPrediction.inference_key == inference_key))
                if existing is not None:
                    self.summary.predictions_existing += 1
                    continue

                location_mentions = []
                if row["extracted_location"]:
                    location_mentions.append({
                        "text": row["extracted_location"],
                        "start": None,
                        "end": None,
                        "legacy_coordinates": {"lat": row["lat"], "lon": row["lon"]},
                    })
                engine = row["nlp_engine"] or "unknown"
                self.db.add(ModelPrediction(
                    inference_key=inference_key,
                    signal_id=signal.id,
                    model_provider=f"legacy-{engine}",
                    model_id="qwen2.5:1.5b" if engine == "ollama" else "legacy-rules",
                    model_version="legacy-unverified",
                    quantization=None,
                    prompt_version="legacy-unversioned",
                    taxonomy_version="legacy-taxonomy",
                    is_complaint=bool(row["is_complaint"]) if row["is_complaint"] is not None else None,
                    complaint_type=None,
                    category=CATEGORY_MAP.get(row["category"], row["category"]),
                    urgency=URGENCY_MAP.get(row["priority"], row["priority"]),
                    summary=row["summary"],
                    location_mentions_json=json.dumps(location_mentions, ensure_ascii=False),
                    evidence_spans_json="[]",
                    reason_codes_json=json.dumps(["LEGACY_IMPORT"], ensure_ascii=False),
                    selected_as_candidate=True,
                    needs_human_review=True,
                    uncertainty_reasons_json=json.dumps(
                        ["legacy prediction lacks evidence spans and versioned schema"], ensure_ascii=False
                    ),
                    schema_valid=False,
                    fallback_used=engine in {"rule_based", "skip"},
                    fallback_reason="legacy engine" if engine in {"rule_based", "skip"} else None,
                    raw_response=None,
                    created_at=_parse_datetime(row["processed_at"]) or datetime.now(timezone.utc),
                ))
                self.summary.predictions_inserted += 1
        self.db.flush()

    def _reject(self, source: str, row: int, reason: str) -> None:
        self.summary.rejected.append({"source": source, "row": str(row), "reason": reason})


def write_migration_artifacts(summary: MigrationSummary, output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    with (output_dir / "rejected_rows.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=("source", "row", "reason"))
        writer.writeheader()
        writer.writerows(summary.rejected)
    (output_dir / "migration_result.json").write_text(
        json.dumps(summary.public_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def snapshot_manifest(snapshot_root: Path) -> dict[str, str]:
    """Return SHA-256 values without mutating the frozen source files."""
    result: dict[str, str] = {}
    for path in sorted(item for item in snapshot_root.rglob("*") if item.is_file()):
        result[path.relative_to(snapshot_root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result
