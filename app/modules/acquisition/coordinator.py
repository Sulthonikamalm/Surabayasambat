"""One-process acquisition coordinator with durable progress and history."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import (
    AcquisitionPost,
    AcquisitionQueue,
    AcquisitionSource,
    ExternalRequestLog,
    IngestionRun,
    RawSignal,
    SystemState,
)
from app.domain import AnalysisStatus
from app.modules.acquisition.adapters.apify_instagram import ApifyInstagramAdapter
from app.modules.acquisition.adapters.base import AcquisitionAdapter, AcquisitionResult, ExternalAttempt
from app.modules.acquisition.normalization import (
    detect_source,
    normalize_comment,
    normalize_post,
    post_age_days,
)
from app.modules.acquisition.relevance import score_post_relevance
from app.modules.signals.normalization import make_signal_hash, source_hash
from app.modules.signals.schemas import SignalIn
from app.modules.system.service import SystemStateService


logger = logging.getLogger(__name__)
COST_PER_SUCCESSFUL_CALL = 0.032
ACTIVE_RUN_STATUSES = {"QUEUED", "RUNNING", "STOPPING"}


def _default_session_factory() -> Session:
    # Resolve dynamically because tests and create_app may rebind SessionLocal.
    from app.database import session as database_session

    return database_session.SessionLocal()


class AcquisitionBusyError(RuntimeError):
    pass


class AcquisitionCoordinator:
    """Coordinates account discovery and comment ingestion without extra infrastructure."""

    def __init__(
        self,
        settings: Settings,
        *,
        session_factory: Callable[[], Session] | None = None,
        adapter: AcquisitionAdapter | None = None,
        event_broker: Any | None = None,
    ) -> None:
        self.settings = settings
        self._session_factory = session_factory or _default_session_factory
        self.adapter = adapter or ApifyInstagramAdapter(
            settings.apify_tokens,
            settings.apify_request_timeout_seconds,
        )
        self.event_broker = event_broker
        self._lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._active_task: asyncio.Task | None = None
        self._monitor_task: asyncio.Task | None = None
        self._closing = False

    def start(self) -> None:
        """Start the lightweight persisted monitoring loop from FastAPI lifespan."""

        if self._monitor_task is None or self._monitor_task.done():
            self._recover_interrupted_runs()
            self._closing = False
            self._monitor_task = asyncio.create_task(self._monitor_loop(), name="acquisition-monitor")

    async def shutdown(self) -> None:
        self._closing = True
        self._stop_event.set()
        tasks = [task for task in (self._active_task, self._monitor_task) if task and not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        await self.adapter.aclose()

    async def start_fetch(self, trigger: str = "manual") -> dict[str, Any]:
        if self.is_running:
            raise AcquisitionBusyError("Pengambilan data sedang berjalan. Tunggu atau tekan Hentikan proses.")
        self._stop_event.clear()
        run_id = f"acq-{uuid.uuid4().hex}"
        with self._session_factory() as db:
            sources = db.scalar(
                select(func.count(AcquisitionSource.id)).where(AcquisitionSource.status == "active")
            ) or 0
            run = IngestionRun(
                id=run_id,
                trigger=trigger,
                status="QUEUED",
                source="apify",
                current_stage="QUEUED",
                progress_message="Menyiapkan pengambilan data",
                source_total=sources,
            )
            db.add(run)
            db.commit()
        # No await occurs between the running check and task assignment, so two
        # requests on the same event loop cannot both claim this coordinator.
        self._active_task = asyncio.create_task(self._execute(run_id), name=f"acquisition-{run_id}")
        self._publish("acquisition.progress", {"run_id": run_id, "status": "QUEUED", "progress_percent": 0})
        return {"success": True, "run_id": run_id, "status": "QUEUED"}

    async def request_stop(self) -> dict[str, Any]:
        run_id = self.active_run_id
        if not self.is_running or not run_id:
            return {"success": False, "run_id": None, "status": "IDLE", "message": "Tidak ada proses yang berjalan"}
        self._stop_event.set()
        with self._session_factory() as db:
            run = db.get(IngestionRun, run_id)
            if run:
                run.stop_requested = True
                run.status = "STOPPING"
                run.progress_message = "Permintaan berhenti diterima; menyelesaikan panggilan aktif"
                db.commit()
        self._publish("acquisition.progress", {"run_id": run_id, "status": "STOPPING"})
        return {"success": True, "run_id": run_id, "status": "STOPPING"}

    @property
    def is_running(self) -> bool:
        return bool(self._active_task and not self._active_task.done()) or self._lock.locked()

    @property
    def active_run_id(self) -> str | None:
        if not self._active_task:
            return None
        name = self._active_task.get_name()
        return name.removeprefix("acquisition-") if name.startswith("acquisition-") else None

    async def _execute(self, run_id: str) -> None:
        async with self._lock:
            try:
                await self._execute_locked(run_id)
            except asyncio.CancelledError:
                self._finish_cancelled(run_id)
                raise
            except Exception as exc:  # defensive boundary: acquisition must not kill FastAPI
                logger.exception("Acquisition run %s failed", run_id)
                self._finish_failed(run_id, type(exc).__name__, "Pengambilan data gagal karena kesalahan internal")

    async def _execute_locked(self, run_id: str) -> None:
        with self._session_factory() as db:
            run = db.get(IngestionRun, run_id)
            if run is None:
                return
            sources = list(
                db.scalars(
                    select(AcquisitionSource)
                    .where(AcquisitionSource.status == "active")
                    .order_by(AcquisitionSource.priority_level, AcquisitionSource.source_key)
                )
            )
            run.source_total = len(sources)
            run.status = "RUNNING"
            run.current_stage = "DISCOVERY"
            run.progress_message = "Mencari postingan terbaru dari akun pantauan"
            db.commit()
            self._emit_progress(run)

            if not sources:
                self._mark_failed(db, run, "no_active_sources", "Belum ada akun sumber aktif")
                return
            token_summary = getattr(self.adapter, "token_summary", None)
            if token_summary is not None and not token_summary.get("configured", 0):
                self._mark_failed(
                    db,
                    run,
                    "missing_token",
                    "Token Apify belum dikonfigurasi. Aplikasi tetap dapat digunakan, tetapi data terbaru belum bisa diambil.",
                )
                return

            state = _get_or_create_state(db)
            max_posts = state.max_posts_per_source
            comments_per_post = state.comments_per_post
            fatal_error: tuple[str, str] | None = None
            for source in sources:
                if self._stop_event.is_set():
                    self._mark_stopped(db, run)
                    return
                try:
                    _, _, profile_url = detect_source(source.source_account, source.platform)
                except ValueError:
                    run.failed_count += 1
                    run.source_processed += 1
                    run.progress_message = f"Akun {source.source_account} tidak valid dan dilewati"
                    db.commit()
                    self._emit_progress(run)
                    continue
                newer_than = None
                if source.platform == "instagram" and source.monitoring_window_days:
                    newer_than = (datetime.now(timezone.utc) - timedelta(days=source.monitoring_window_days)).date().isoformat()
                result = await self.adapter.fetch_posts(
                    source.platform,
                    profile_url,
                    limit=max_posts,
                    only_newer_than=newer_than,
                )
                self._record_external(db, run, result, "posts", profile_url)
                if result.api_status != "success":
                    run.failed_count += 1
                    run.source_processed += 1
                    run.progress_message = f"Gagal membaca {source.source_account}: {result.error_message or result.api_status}"
                    db.commit()
                    self._emit_progress(run)
                    if result.error_type in {"missing_token", "all_tokens_exhausted"}:
                        fatal_error = (result.error_type, result.error_message or "Semua token Apify tidak tersedia")
                        break
                    continue
                run.discovered_count += len(result.items)
                for item in result.items:
                    normalized = normalize_post(item, source.platform)
                    if normalized is None:
                        run.rejected_count += 1
                        continue
                    self._upsert_post_and_queue(db, run, source, normalized)
                run.source_processed += 1
                run.progress_message = f"Selesai memeriksa {source.source_account}"
                db.commit()
                self._emit_progress(run)

            if fatal_error:
                self._mark_failed(db, run, fatal_error[0], fatal_error[1])
                return
            if self._stop_event.is_set():
                self._mark_stopped(db, run)
                return

            queues = list(
                db.scalars(
                    select(AcquisitionQueue)
                    .where(AcquisitionQueue.run_id == run.id, AcquisitionQueue.status == "PENDING")
                    .order_by(AcquisitionQueue.id)
                )
            )
            run.queue_total = len(queues)
            run.current_stage = "COMMENTS"
            run.progress_message = (
                f"Mengambil komentar dari {len(queues)} postingan"
                if queues else "Tidak ada postingan baru atau berubah yang perlu diambil"
            )
            db.commit()
            self._emit_progress(run)

            for queue in queues:
                if self._stop_event.is_set():
                    self._mark_remaining_skipped(db, run)
                    self._mark_stopped(db, run)
                    return
                post = db.get(AcquisitionPost, queue.post_id)
                if post is None or not post.post_url:
                    queue.status = "FAILED"
                    queue.error_message = "Postingan tidak memiliki URL"
                    queue.finished_at = datetime.now(timezone.utc)
                    run.failed_count += 1
                    run.queue_processed += 1
                    db.commit()
                    continue
                queue.status = "RUNNING"
                queue.started_at = datetime.now(timezone.utc)
                db.commit()
                result = await self.adapter.fetch_comments(
                    post.post_url,
                    limit=comments_per_post,
                    platform=post.platform,
                )
                self._record_external(db, run, result, "comments", post.post_url)
                if result.api_status != "success":
                    if result.error_type == "all_tokens_exhausted":
                        queue.status = "PENDING"
                        queue.error_message = "Kuota Apify habis; akan dicoba pada proses berikutnya"
                        db.commit()
                        self._mark_failed(db, run, result.error_type, result.error_message or queue.error_message)
                        return
                    queue.status = "FAILED"
                    queue.error_message = result.error_message or result.api_status
                    queue.finished_at = datetime.now(timezone.utc)
                    run.failed_count += 1
                    run.queue_processed += 1
                    run.progress_message = f"Gagal mengambil komentar: {post.post_url}"
                    db.commit()
                    self._emit_progress(run)
                    continue

                found, inserted, baseline, duplicates = self._ingest_comments(db, run, queue, post, result.items)
                queue.status = "COMPLETED"
                queue.new_comments = inserted - baseline
                queue.baseline_comments = baseline
                queue.duplicate_comments = duplicates
                queue.finished_at = datetime.now(timezone.utc)
                post.comment_count_last_seen = (
                    queue.observed_comment_count
                    if queue.observed_comment_count is not None
                    else max(found, post.comment_count_last_seen or 0)
                )
                post.last_checked_at = datetime.now(timezone.utc)
                run.comment_count += found
                run.inserted_count += inserted
                run.baseline_count += baseline
                run.duplicate_count += duplicates
                run.queue_processed += 1
                run.progress_message = f"Komentar tersimpan: {run.inserted_count}; duplikat: {run.duplicate_count}"
                db.commit()
                self._emit_progress(run)

            run.status = "COMPLETED_WITH_ERRORS" if run.failed_count else "COMPLETED"
            run.current_stage = "COMPLETED"
            run.progress_message = (
                "Pengambilan data selesai dengan beberapa kegagalan"
                if run.failed_count
                else "Pengambilan data terbaru selesai"
            )
            run.finished_at = datetime.now(timezone.utc)
            db.commit()
            payload = _run_payload(run)
            payload["progress_percent"] = 100
            self._publish("acquisition.completed", payload)

    def _upsert_post_and_queue(
        self,
        db: Session,
        run: IngestionRun,
        source: AcquisitionSource,
        normalized: dict[str, Any],
    ) -> None:
        post = db.scalar(select(AcquisitionPost).where(AcquisitionPost.post_hash == normalized["post_hash"]))
        is_new = post is None
        now = datetime.now(timezone.utc)
        if post is None:
            post = AcquisitionPost(
                post_hash=normalized["post_hash"],
                platform=source.platform,
                discovered_at=now,
                source_keys_json="[]",
                relevance_reasons_json="[]",
            )
            db.add(post)
            db.flush()
        source_keys = _json_list(post.source_keys_json)
        if source.source_key not in source_keys:
            source_keys.append(source.source_key)
        previous_count = post.comment_count_last_seen
        score = score_post_relevance(
            normalized["caption"],
            source.priority_level,
            normalized["comment_count"] or 0,
            post_age_days(normalized["created_at"]),
        )
        post.platform = source.platform
        post.post_url = normalized["post_url"]
        post.post_shortcode = normalized["post_shortcode"]
        post.source_keys_json = json.dumps(source_keys, ensure_ascii=False)
        post.caption_raw = normalized["caption"]
        post.post_created_at = normalized["created_at"]
        post.last_checked_at = now
        post.relevance_label = score["label"]
        post.relevance_score = score["score"]
        post.relevance_reasons_json = json.dumps(score["reasons"], ensure_ascii=False)
        post.raw_payload_json = json.dumps(normalized["raw"], ensure_ascii=False, default=str)

        observed = normalized["comment_count"]
        reason = None
        if score["label"] in {"high", "medium"} and observed and observed > 0:
            if is_new:
                reason = "new_post"
            elif previous_count is None or observed >= previous_count + 1:
                reason = "comment_count_changed"
        if reason and not db.scalar(
            select(AcquisitionQueue.id).where(
                AcquisitionQueue.run_id == run.id,
                AcquisitionQueue.post_id == post.id,
            )
        ):
            db.add(
                AcquisitionQueue(
                    run_id=run.id,
                    post_id=post.id,
                    reason=reason,
                    status="PENDING",
                    observed_comment_count=observed,
                )
            )
            db.flush()
        elif reason is None:
            # Posts filtered from the comment queue still retain an honest
            # observed count for monitoring statistics.
            post.comment_count_last_seen = observed

    def _ingest_comments(
        self,
        db: Session,
        run: IngestionRun,
        queue: AcquisitionQueue,
        post: AcquisitionPost,
        items: list[dict[str, Any]],
    ) -> tuple[int, int, int, int]:
        ai_enabled = bool(SystemStateService(db).get().ai_enabled)
        source_account = _source_account_for_post(db, post)
        target_shortcode = (post.post_shortcode or "").casefold()
        found = inserted = baseline = duplicates = 0
        seen_this_response: set[str] = set()
        for item in items:
            normalized = normalize_comment(item)
            if normalized is None:
                run.rejected_count += 1
                continue
            item_shortcode = (normalized["shortcode"] or "").casefold()
            if target_shortcode and item_shortcode and target_shortcode != item_shortcode:
                run.rejected_count += 1
                continue
            found += 1
            is_baseline = _is_before(normalized["created_at"], post.discovered_at)
            signal_input = SignalIn(
                platform=post.platform,
                comment_id=normalized["comment_id"],
                post_id=post.post_shortcode,
                post_url=post.post_url,
                source_account=source_account,
                raw_text=normalized["text"],
                comment_created_at=normalized["created_at"],
                discovered_at=post.discovered_at,
                scraped_at=datetime.now(timezone.utc),
                is_baseline=is_baseline,
                ingestion_run_id=run.id,
                provenance={
                    "adapter": "apify",
                    "queue_id": queue.id,
                    "post_hash": post.post_hash,
                },
                request_analysis=ai_enabled,
            )
            digest = make_signal_hash(signal_input)
            if digest in seen_this_response or db.scalar(select(RawSignal.id).where(RawSignal.signal_hash == digest)):
                duplicates += 1
                continue
            seen_this_response.add(digest)
            db.add(
                RawSignal(
                    signal_hash=digest,
                    platform=post.platform,
                    source_account=source_account,
                    source_account_hash=source_hash(source_account),
                    post_id=post.post_shortcode,
                    post_url=post.post_url,
                    raw_text=normalized["text"],
                    comment_created_at=normalized["created_at"],
                    discovered_at=post.discovered_at,
                    scraped_at=signal_input.scraped_at,
                    is_baseline=is_baseline,
                    ingestion_run_id=run.id,
                    provenance_json=json.dumps(signal_input.provenance, ensure_ascii=False, default=str),
                    analysis_status=(AnalysisStatus.PENDING if ai_enabled else AnalysisStatus.NOT_REQUESTED),
                )
            )
            db.flush()
            inserted += 1
            baseline += int(is_baseline)
        return found, inserted, baseline, duplicates

    def _record_external(
        self,
        db: Session,
        run: IngestionRun,
        result: AcquisitionResult,
        method: str,
        target: str,
    ) -> None:
        attempts = result.attempts
        if not attempts and result.token_index is not None:
            attempts = (
                ExternalAttempt(
                    token_index=result.token_index,
                    status_code=result.status_code,
                    api_status=result.api_status,
                    result_count=len(result.items),
                    error_type=result.error_type,
                ),
            )
        for attempt in attempts:
            billable = attempt.status_code in {200, 201}
            cost = COST_PER_SUCCESSFUL_CALL if billable else 0.0
            db.add(
                ExternalRequestLog(
                    run_id=run.id,
                    method=method,
                    target=target,
                    token_index=attempt.token_index,
                    status_code=attempt.status_code,
                    api_status=attempt.api_status,
                    result_count=attempt.result_count,
                    estimated_cost=cost,
                    error_type=attempt.error_type,
                )
            )
            run.external_request_count += 1
            if billable:
                run.billable_success = True
                run.billable_request_count += 1
                run.estimated_cost += cost
        run.api_token_index = result.token_index
        db.commit()

    def _emit_progress(self, run: IngestionRun) -> None:
        payload = _run_payload(run)
        payload["progress_percent"] = _progress_percent(run)
        self._publish("acquisition.progress", payload)

    def _publish(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.event_broker is not None:
            try:
                self.event_broker.publish(event_type, payload)
            except Exception:
                logger.debug("Could not publish %s", event_type, exc_info=True)

    def _mark_failed(self, db: Session, run: IngestionRun, error_type: str, message: str) -> None:
        run.status = "FAILED"
        run.current_stage = "FAILED"
        run.error_type = error_type
        run.progress_message = message[:1000]
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        payload = _run_payload(run)
        payload["progress_percent"] = _progress_percent(run)
        self._publish("acquisition.failed", payload)

    def _mark_stopped(self, db: Session, run: IngestionRun) -> None:
        run.status = "STOPPED"
        run.current_stage = "STOPPED"
        run.stop_requested = True
        run.progress_message = "Pengambilan data dihentikan. Data yang sudah tersimpan tetap aman."
        run.finished_at = datetime.now(timezone.utc)
        db.commit()
        payload = _run_payload(run)
        payload["progress_percent"] = _progress_percent(run)
        self._publish("acquisition.completed", payload)

    def _mark_remaining_skipped(self, db: Session, run: IngestionRun) -> None:
        for queue in db.scalars(
            select(AcquisitionQueue).where(
                AcquisitionQueue.run_id == run.id,
                AcquisitionQueue.status == "PENDING",
            )
        ):
            queue.status = "SKIPPED"
            queue.error_message = "Dihentikan oleh pengguna"
            queue.finished_at = datetime.now(timezone.utc)
        db.commit()

    def _finish_failed(self, run_id: str, error_type: str, message: str) -> None:
        with self._session_factory() as db:
            run = db.get(IngestionRun, run_id)
            if run:
                self._mark_failed(db, run, error_type, message)

    def _finish_cancelled(self, run_id: str) -> None:
        with self._session_factory() as db:
            run = db.get(IngestionRun, run_id)
            if run and run.status in ACTIVE_RUN_STATUSES:
                self._mark_stopped(db, run)

    def _recover_interrupted_runs(self) -> None:
        """Make progress history truthful after an unclean local shutdown."""

        with self._session_factory() as db:
            rows = db.scalars(select(IngestionRun).where(IngestionRun.status.in_(ACTIVE_RUN_STATUSES))).all()
            if not rows:
                return
            now = datetime.now(timezone.utc)
            for run in rows:
                run.status = "FAILED"
                run.current_stage = "FAILED"
                run.error_type = "application_restarted"
                run.progress_message = "Proses sebelumnya terputus saat aplikasi ditutup; data yang sudah tersimpan tetap aman."
                run.finished_at = now
            db.commit()

    async def _monitor_loop(self) -> None:
        while not self._closing:
            try:
                if not self.is_running and self._automatic_run_due():
                    await self.start_fetch(trigger="automatic")
            except (AcquisitionBusyError, asyncio.CancelledError):
                if self._closing:
                    return
            except Exception:
                logger.exception("Automatic acquisition check failed")
            try:
                await asyncio.wait_for(asyncio.Event().wait(), timeout=30)
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                return

    def _automatic_run_due(self) -> bool:
        with self._session_factory() as db:
            state = _get_or_create_state(db)
            if not state.monitoring_enabled:
                return False
            latest = db.scalar(
                select(IngestionRun)
                .where(IngestionRun.trigger == "automatic")
                .order_by(IngestionRun.started_at.desc())
                .limit(1)
            )
            if latest is None:
                return True
            started = _as_utc(latest.started_at)
            return datetime.now(timezone.utc) >= started + timedelta(minutes=state.monitoring_interval_minutes)


def _get_or_create_state(db: Session) -> SystemState:
    return SystemStateService(db).get()


def _json_list(value: str | None) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except (TypeError, json.JSONDecodeError):
        return []


def _source_account_for_post(db: Session, post: AcquisitionPost) -> str | None:
    keys = _json_list(post.source_keys_json)
    if not keys:
        return None
    return db.scalar(select(AcquisitionSource.source_account).where(AcquisitionSource.source_key == keys[0]))


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _is_before(left: datetime | None, right: datetime | None) -> bool:
    return bool(left and right and _as_utc(left) < _as_utc(right))


def _progress_percent(run: IngestionRun) -> int:
    if run.status in {"COMPLETED", "COMPLETED_WITH_ERRORS"}:
        return 100
    if run.current_stage == "DISCOVERY":
        return min(40, round(40 * run.source_processed / max(run.source_total, 1)))
    if run.current_stage == "COMMENTS":
        return min(99, 40 + round(59 * run.queue_processed / max(run.queue_total, 1)))
    if run.current_stage == "QUEUED":
        return 0
    return min(99, round(40 * run.source_processed / max(run.source_total, 1)))


def _run_payload(run: IngestionRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "run_id": run.id,
        "trigger": run.trigger,
        "status": run.status,
        "current_stage": run.current_stage,
        "stage": run.current_stage,
        "progress_message": run.progress_message,
        "message": run.progress_message,
        "source_total": run.source_total,
        "source_processed": run.source_processed,
        "queue_total": run.queue_total,
        "queue_processed": run.queue_processed,
        "discovered_count": run.discovered_count,
        "inserted_count": run.inserted_count,
        "duplicate_count": run.duplicate_count,
        "rejected_count": run.rejected_count,
        "comment_count": run.comment_count,
        "baseline_count": run.baseline_count,
        "failed_count": run.failed_count,
        "external_request_count": run.external_request_count,
        "billable_request_count": run.billable_request_count,
        "estimated_cost": round(run.estimated_cost or 0.0, 4),
        "stop_requested": run.stop_requested,
        "error_type": run.error_type,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "updated_at": run.updated_at,
    }
