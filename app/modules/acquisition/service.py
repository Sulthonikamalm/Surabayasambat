"""Database-facing acquisition queries and source/settings management."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import (
    AcquisitionPost,
    AcquisitionSource,
    ExternalRequestLog,
    IngestionRun,
    RawSignal,
    SystemState,
)
from app.domain import AnalysisStatus
from app.modules.acquisition.adapters.base import AcquisitionAdapter, ExternalAttempt
from app.modules.acquisition.coordinator import COST_PER_SUCCESSFUL_CALL, _progress_percent, _run_payload
from app.modules.acquisition.normalization import detect_source, normalize_comment, source_key
from app.modules.acquisition.schemas import MonitoringSettingsUpdate, ScrapePostRequest, SourceCreate
from app.modules.signals.normalization import make_signal_hash, source_hash
from app.modules.signals.schemas import SignalIn
from app.modules.system.service import SystemStateService


class AcquisitionService:
    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings

    def list_sources(self) -> list[AcquisitionSource]:
        return list(
            self.db.scalars(
                select(AcquisitionSource).order_by(
                    AcquisitionSource.priority_level,
                    AcquisitionSource.source_key,
                )
            )
        )

    def sources_public(self) -> dict[str, Any]:
        rows = self.list_sources()
        return {
            "sources": [source_public(row) for row in rows],
            "active_count": sum(row.status == "active" for row in rows),
            "total": len(rows),
        }

    def add_source(self, payload: SourceCreate) -> AcquisitionSource:
        raw = payload.profile_url or payload.source_account or ""
        platform, account, _ = detect_source(raw, payload.platform)
        account_digest = source_hash(account) or ""
        duplicate = self.db.scalar(
            select(AcquisitionSource).where(
                AcquisitionSource.platform == platform,
                AcquisitionSource.source_account_hash == account_digest,
            )
        )
        if duplicate:
            raise ValueError(f"Akun {account} sudah ada di daftar pantauan")
        key = (payload.source_key or source_key(platform, account)).strip()
        if not key or len(key) > 64:
            raise ValueError("Source key tidak valid")
        if self.db.scalar(select(AcquisitionSource.id).where(AcquisitionSource.source_key == key)):
            raise ValueError("Source key already exists")
        status = payload.status.strip().casefold()
        if status not in {"active", "inactive"}:
            raise ValueError("Status sumber harus active atau inactive")
        source = AcquisitionSource(
            source_key=key,
            platform=platform,
            source_account=account,
            source_account_hash=account_digest,
            priority_level=payload.priority_level,
            monitoring_window_days=payload.monitoring_window_days,
            status=status,
            notes=payload.notes or f"Ditambahkan melalui dashboard ({platform})",
        )
        self.db.add(source)
        self.db.commit()
        self.db.refresh(source)
        return source

    def delete_source(self, identifier: str) -> bool:
        source = self.db.scalar(select(AcquisitionSource).where(AcquisitionSource.source_key == identifier))
        if source is None and identifier.isdigit():
            source = self.db.get(AcquisitionSource, int(identifier))
        if source is None:
            return False
        self.db.delete(source)
        self.db.commit()
        return True

    def posts_public(self, page: int, per_page: int) -> dict[str, Any]:
        total = self.db.scalar(select(func.count(AcquisitionPost.id))) or 0
        rows = self.db.scalars(
            select(AcquisitionPost)
            .order_by(AcquisitionPost.discovered_at.desc(), AcquisitionPost.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        ).all()
        return {
            "posts": [post_public(row) for row in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    def comments_public(self, page: int, per_page: int) -> dict[str, Any]:
        total = self.db.scalar(select(func.count(RawSignal.id))) or 0
        rows = self.db.scalars(
            select(RawSignal)
            .order_by(RawSignal.scraped_at.desc(), RawSignal.id.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        ).all()
        return {
            "comments": [comment_public(row) for row in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    def runs_public(self, page: int, per_page: int) -> dict[str, Any]:
        total = self.db.scalar(select(func.count(IngestionRun.id))) or 0
        rows = self.db.scalars(
            select(IngestionRun)
            .order_by(IngestionRun.started_at.desc())
            .offset((page - 1) * per_page)
            .limit(per_page)
        ).all()
        return {
            "runs": [{**_run_payload(row), "progress_percent": _progress_percent(row)} for row in rows],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    def status_public(self, is_running: bool) -> dict[str, Any]:
        run = self.db.scalar(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1))
        if run is None:
            return {
                "is_running": False,
                "run": None,
                "progress_percent": 0,
                "stage": "IDLE",
                "message": "Belum ada riwayat pengambilan data",
            }
        payload = _run_payload(run)
        progress = _progress_percent(run)
        return {
            "is_running": is_running,
            "run": payload,
            "progress_percent": progress,
            "stage": run.current_stage,
            "message": run.progress_message,
        }

    def usage_public(self, token_summary: dict[str, Any] | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week = today - timedelta(days=today.weekday())

        def aggregate(since: datetime | None) -> tuple[int, float]:
            query = select(func.count(ExternalRequestLog.id), func.coalesce(func.sum(ExternalRequestLog.estimated_cost), 0.0))
            if since is not None:
                query = query.where(ExternalRequestLog.created_at >= since)
            count, cost = self.db.execute(query).one()
            return int(count or 0), round(float(cost or 0.0), 4)

        total_calls, total_cost = aggregate(None)
        today_calls, today_cost = aggregate(today)
        week_calls, week_cost = aggregate(week)
        billable = self.db.scalar(
            select(func.count(ExternalRequestLog.id)).where(ExternalRequestLog.status_code.in_([200, 201]))
        ) or 0
        summary = token_summary or {
            "configured": len(self.settings.apify_tokens),
            "available": len(self.settings.apify_tokens),
        }
        exhausted_count = max(0, int(summary.get("configured", 0)) - int(summary.get("available", 0)))
        return {
            "total_calls": total_calls,
            "total_cost": total_cost,
            "today_calls": today_calls,
            "today_cost": today_cost,
            "week_calls": week_calls,
            "week_cost": week_cost,
            "cost_per_call": COST_PER_SUCCESSFUL_CALL,
            "billable_successes": int(billable),
            "tokens_total": int(summary.get("configured", 0)),
            "tokens_available": int(summary.get("available", 0)),
            "token_status": summary.get("token_status") or [
                {"index": index + 1, "status": "exhausted" if index < exhausted_count else "active"}
                for index in range(int(summary.get("configured", 0)))
            ],
        }

    def get_monitoring_settings(self) -> dict[str, Any]:
        state = SystemStateService(self.db).get()
        return monitoring_settings_public(state)

    def update_monitoring_settings(self, payload: MonitoringSettingsUpdate) -> dict[str, Any]:
        state = SystemStateService(self.db).get()
        values = payload.model_dump(exclude_none=True)
        for field, value in values.items():
            setattr(state, field, value)
        self.db.commit()
        self.db.refresh(state)
        return monitoring_settings_public(state)

    def health_summary(self) -> dict[str, Any]:
        signal_count = self.db.scalar(select(func.count(RawSignal.id))) or 0
        source_count = self.db.scalar(select(func.count(AcquisitionSource.id))) or 0
        pending = self.db.scalar(
            select(func.count(RawSignal.id)).where(RawSignal.analysis_status == AnalysisStatus.PENDING)
        ) or 0
        latest = self.db.scalar(select(IngestionRun).order_by(IngestionRun.started_at.desc()).limit(1))
        return {
            "sources": source_count,
            "signals": signal_count,
            "analysis_pending": pending,
            "apify_tokens_configured": len(self.settings.apify_tokens),
            "latest_run_status": latest.status if latest else None,
            "runtime_persistence": "database",
        }

    async def scrape_post(self, payload: ScrapePostRequest, adapter: AcquisitionAdapter) -> dict[str, Any]:
        """Compatibility-only direct URL ingestion using the app-scoped adapter."""

        run = IngestionRun(
            id=f"manual-{uuid.uuid4().hex}",
            trigger="manual_post",
            status="RUNNING",
            source="apify",
            current_stage="COMMENTS",
            queue_total=1,
            progress_message="Mengambil komentar dari postingan manual",
        )
        self.db.add(run)
        self.db.commit()
        platform = "facebook" if "facebook.com" in payload.post_url.casefold() else "instagram"
        result = await adapter.fetch_comments(payload.post_url, payload.limit, platform)
        attempts = result.attempts or (
            (
                ExternalAttempt(
                    result.token_index,
                    result.status_code,
                    result.api_status,
                    len(result.items),
                    result.error_type,
                ),
            )
            if result.token_index
            else ()
        )
        for attempt in attempts:
            billable = attempt.status_code in {200, 201}
            self.db.add(
                ExternalRequestLog(
                    run_id=run.id,
                    method="comments",
                    target=payload.post_url,
                    token_index=attempt.token_index,
                    status_code=attempt.status_code,
                    api_status=attempt.api_status,
                    result_count=attempt.result_count,
                    estimated_cost=COST_PER_SUCCESSFUL_CALL if billable else 0.0,
                    error_type=attempt.error_type,
                )
            )
            run.external_request_count += 1
            run.billable_request_count += int(billable)
            run.billable_success = run.billable_success or billable
            run.estimated_cost += COST_PER_SUCCESSFUL_CALL if billable else 0.0
        if result.api_status != "success":
            run.status = "FAILED"
            run.current_stage = "FAILED"
            run.error_type = result.error_type
            run.progress_message = result.error_message or "Pengambilan komentar gagal"
            run.finished_at = datetime.now(timezone.utc)
            self.db.commit()
            return {
                "status": result.api_status,
                "error_type": result.error_type,
                "message": result.error_message,
                "ingestion_run_id": run.id,
            }
        ai_enabled = bool(SystemStateService(self.db).get().ai_enabled)
        inserted = duplicates = rejected = 0
        seen: set[str] = set()
        for item in result.items:
            normalized = normalize_comment(item)
            if normalized is None:
                rejected += 1
                continue
            signal_input = SignalIn(
                platform=platform,
                comment_id=normalized["comment_id"],
                post_url=payload.post_url,
                source_account=payload.source_account,
                raw_text=normalized["text"],
                comment_created_at=normalized["created_at"],
                scraped_at=datetime.now(timezone.utc),
                ingestion_run_id=run.id,
                provenance={"adapter": "apify", "mode": "manual_post"},
                request_analysis=ai_enabled,
            )
            digest = make_signal_hash(signal_input)
            if digest in seen or self.db.scalar(select(RawSignal.id).where(RawSignal.signal_hash == digest)):
                duplicates += 1
                continue
            seen.add(digest)
            self.db.add(
                RawSignal(
                    signal_hash=digest,
                    platform=platform,
                    source_account=payload.source_account,
                    source_account_hash=source_hash(payload.source_account),
                    post_url=payload.post_url,
                    raw_text=normalized["text"],
                    comment_created_at=normalized["created_at"],
                    scraped_at=signal_input.scraped_at,
                    is_baseline=False,
                    ingestion_run_id=run.id,
                    provenance_json=json.dumps(signal_input.provenance, ensure_ascii=False),
                    analysis_status=AnalysisStatus.PENDING if ai_enabled else AnalysisStatus.NOT_REQUESTED,
                )
            )
            self.db.flush()
            inserted += 1
        run.status = "COMPLETED"
        run.current_stage = "COMPLETED"
        run.discovered_count = len(result.items)
        run.comment_count = len(result.items)
        run.inserted_count = inserted
        run.duplicate_count = duplicates
        run.rejected_count = rejected
        run.queue_processed = 1
        run.progress_message = "Pengambilan komentar manual selesai"
        run.finished_at = datetime.now(timezone.utc)
        self.db.commit()
        return {
            "status": "ok",
            "inserted": inserted,
            "duplicates": duplicates,
            "rejected": rejected,
            "ingestion_run_id": run.id,
        }


def source_public(source: AcquisitionSource) -> dict[str, Any]:
    return {
        "id": source.id,
        "source_key": source.source_key,
        "source_id": source.source_key,
        "source_account": source.source_account,
        "platform": source.platform,
        "priority_level": source.priority_level,
        "monitoring_window_days": source.monitoring_window_days,
        "status": source.status,
        "notes": source.notes,
        "is_active": source.status == "active",
        "created_at": source.created_at,
        "updated_at": source.updated_at,
    }


def post_public(post: AcquisitionPost) -> dict[str, Any]:
    return {
        "id": post.id,
        "post_hash": post.post_hash,
        "platform": post.platform,
        "post_url": post.post_url,
        "post_shortcode": post.post_shortcode,
        "source_keys": _decode_list(post.source_keys_json),
        "caption": post.caption_raw,
        "post_created_at": post.post_created_at,
        "discovered_at": post.discovered_at,
        "last_checked_at": post.last_checked_at,
        "comment_count": post.comment_count_last_seen,
        "relevance_label": post.relevance_label,
        "relevance_score": post.relevance_score,
        "relevance_reasons": _decode_list(post.relevance_reasons_json),
    }


def comment_public(signal: RawSignal) -> dict[str, Any]:
    return {
        "id": signal.id,
        "signal_id": signal.id,
        "signal_hash": signal.signal_hash,
        "platform": signal.platform,
        "source_account": signal.source_account,
        "post_id": signal.post_id,
        "post_url": signal.post_url,
        "raw_text": signal.raw_text,
        "comment_text": signal.raw_text,
        "comment_created_at": signal.comment_created_at,
        "scraped_at": signal.scraped_at,
        "is_baseline": signal.is_baseline,
        "ingestion_run_id": signal.ingestion_run_id,
        "analysis_status": signal.analysis_status,
    }


def monitoring_settings_public(state: SystemState) -> dict[str, Any]:
    return {
        "monitoring_enabled": state.monitoring_enabled,
        "monitoring_interval_minutes": state.monitoring_interval_minutes,
        "max_posts_per_source": state.max_posts_per_source,
        "comments_per_post": state.comments_per_post,
        "updated_at": state.updated_at,
    }


def _decode_list(value: str | None) -> list[Any]:
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except (TypeError, json.JSONDecodeError):
        return []
