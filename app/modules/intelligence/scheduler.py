from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi.encoders import jsonable_encoder
from sqlalchemy import exists, func, select

from app.config import Settings
from app.database import session as db_session
from app.database.models import AnalysisRun, ModelPrediction, RawSignal
from app.domain import AnalysisStatus
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.service import IntelligenceService
from app.modules.system.service import SystemStateService, analysis_run_public


logger = logging.getLogger(__name__)
_UNSET = object()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AnalysisScheduler:
    """Single-process scheduler and bounded manual analysis runner.

    A shared asyncio lock serializes scheduled, manual, and explicit analyses.
    Database status updates claim work before the expensive inference call so the
    same signal cannot be selected twice by this application process.
    """

    def __init__(self, settings: Settings, orchestrator: IntelligenceOrchestrator, event_broker=None):
        self.settings = settings
        self.orchestrator = orchestrator
        self.event_broker = event_broker
        self.scheduler = AsyncIOScheduler(job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 30})
        self._analysis_lock = asyncio.Lock()
        self._claim_lock = asyncio.Lock()
        self._manual_task: asyncio.Task | None = None

    def start(self) -> None:
        if self.scheduler.running:
            return
        self._recover_interrupted_work()
        self.scheduler.add_job(
            self.process_pending,
            "interval",
            seconds=self.settings.analysis_interval_seconds,
            id="analysis-pending-signals",
            replace_existing=True,
        )
        self.scheduler.start()

    def _recover_interrupted_work(self) -> None:
        """Release durable claims left behind by an interrupted local process."""
        db = db_session.SessionLocal()
        try:
            enabled = bool(SystemStateService(db).get().ai_enabled)
            interrupted_runs = list(db.scalars(
                select(AnalysisRun).where(AnalysisRun.status.in_(("QUEUED", "RUNNING")))
            ))
            for run in interrupted_runs:
                run.status = "CANCELLED"
                run.current_signal_id = None
                run.error_message = "Proses sebelumnya terhenti; tekan Analisis Data Sekarang untuk melanjutkan."
                run.finished_at = _utcnow()
            # No manual runner survives a process restart. Release every durable
            # claim, including rows left attached to an already-completed run by
            # older versions of the application.
            bound = list(db.scalars(
                select(RawSignal).where(RawSignal.analysis_run_id.is_not(None))
            ))
            self._restore_claimed_signals(db, bound)
            self._reconcile_runtime_attempt_statuses(db)
            scheduled = list(db.scalars(
                select(RawSignal).where(
                    RawSignal.analysis_status == AnalysisStatus.RUNNING,
                    RawSignal.analysis_run_id.is_(None),
                )
            ))
            for signal in scheduled:
                signal.analysis_status = AnalysisStatus.PENDING if enabled else AnalysisStatus.NOT_REQUESTED
            db.commit()
        finally:
            db.close()

    @staticmethod
    def _reconcile_runtime_attempt_statuses(db) -> None:
        """Normalize statuses written by older runtime versions.

        A schema-valid primary result is completed, a fallback-only result must
        stay reviewable, and a runtime attempt with neither is failed. Legacy
        imports remain untouched and continue to use the explicit legacy scope.
        """
        runtime_filters = (
            ~ModelPrediction.model_provider.like("legacy%"),
            ~ModelPrediction.prompt_version.like("legacy%"),
        )
        attempted_ids = set(db.scalars(
            select(ModelPrediction.signal_id).where(*runtime_filters)
        ))
        if not attempted_ids:
            return
        trusted_ids = set(db.scalars(
            select(ModelPrediction.signal_id).where(
                *runtime_filters,
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.schema_valid.is_(True),
                ModelPrediction.fallback_used.is_(False),
            )
        ))
        fallback_ids = set(db.scalars(
            select(ModelPrediction.signal_id).where(
                *runtime_filters,
                ModelPrediction.schema_valid.is_(True),
                ModelPrediction.fallback_used.is_(True),
            )
        )) - trusted_ids
        signals = db.scalars(select(RawSignal).where(RawSignal.id.in_(attempted_ids)))
        for signal in signals:
            if signal.id in trusted_ids:
                signal.analysis_status = AnalysisStatus.COMPLETED
            elif signal.id in fallback_ids:
                signal.analysis_status = AnalysisStatus.REVIEW_REQUIRED
            else:
                signal.analysis_status = AnalysisStatus.FAILED
            signal.analysis_run_id = None

    def shutdown(self) -> None:
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        if self._manual_task is not None and not self._manual_task.done():
            self._manual_task.cancel()

    def set_event_broker(self, event_broker) -> None:
        """Compatibility hook for applications that construct the broker later."""
        self.event_broker = event_broker

    def _publish(self, event_type: str, payload: dict) -> None:
        if self.event_broker is not None:
            self.event_broker.publish(event_type, jsonable_encoder(payload))

    def _ai_enabled(self) -> bool:
        db = db_session.SessionLocal()
        try:
            return bool(SystemStateService(db).get().ai_enabled)
        finally:
            db.close()

    async def start_manual_run(
        self,
        *,
        limit: int = 10,
        include_baseline: bool = False,
        scope: str = "recent",
    ) -> dict:
        """Claim a bounded set and return immediately while it runs in background."""
        limit = max(1, min(int(limit), 10000))
        async with self._claim_lock:
            if self._manual_task is not None and not self._manual_task.done():
                raise RuntimeError("Analisis data masih berjalan")

            db = db_session.SessionLocal()
            try:
                if not SystemStateService(db).get().ai_enabled:
                    raise PermissionError("Aktifkan Analisis AI sebelum menganalisis data")

                selected_candidate = exists().where(
                    ModelPrediction.signal_id == RawSignal.id,
                    ModelPrediction.selected_as_candidate.is_(True),
                )
                has_analysis_attempt = exists().where(
                    ModelPrediction.signal_id == RawSignal.id,
                )
                if include_baseline and scope == "recent":
                    scope = "all"
                available_statuses = (
                    AnalysisStatus.NOT_REQUESTED,
                    AnalysisStatus.PENDING,
                    AnalysisStatus.FAILED,
                    AnalysisStatus.REVIEW_REQUIRED,
                )
                query = select(RawSignal).where(
                    RawSignal.analysis_run_id.is_(None),
                    func.length(func.trim(RawSignal.raw_text)) > 0,
                )
                force = False
                if scope == "recent":
                    query = query.where(
                        RawSignal.analysis_status.in_(available_statuses),
                        RawSignal.is_baseline.is_(False),
                        ~has_analysis_attempt,
                    )
                elif scope == "all":
                    query = query.where(
                        RawSignal.analysis_status.in_(available_statuses),
                        ~has_analysis_attempt,
                    )
                elif scope == "legacy":
                    legacy_candidate = exists().where(
                        ModelPrediction.signal_id == RawSignal.id,
                        ModelPrediction.selected_as_candidate.is_(True),
                        (
                            ModelPrediction.model_provider.like("legacy%")
                            | ModelPrediction.schema_valid.is_(False)
                        ),
                    )
                    query = query.where(legacy_candidate)
                    force = True
                elif scope == "fallback":
                    fallback_candidate = exists().where(
                        ModelPrediction.signal_id == RawSignal.id,
                        ModelPrediction.fallback_used.is_(True),
                        ModelPrediction.schema_valid.is_(True),
                        ~ModelPrediction.model_provider.like("legacy%"),
                        ~ModelPrediction.prompt_version.like("legacy%"),
                    )
                    trusted_candidate = exists().where(
                        ModelPrediction.signal_id == RawSignal.id,
                        ModelPrediction.selected_as_candidate.is_(True),
                        ModelPrediction.schema_valid.is_(True),
                        ModelPrediction.fallback_used.is_(False),
                        ~ModelPrediction.model_provider.like("legacy%"),
                    )
                    query = query.where(fallback_candidate, ~trusted_candidate)
                    force = True
                elif scope == "outdated":
                    outdated_candidate = exists().where(
                        ModelPrediction.signal_id == RawSignal.id,
                        ModelPrediction.selected_as_candidate.is_(True),
                        ModelPrediction.schema_valid.is_(True),
                        ModelPrediction.fallback_used.is_(False),
                        ~ModelPrediction.model_provider.like("legacy%"),
                        ModelPrediction.prompt_version != self.settings.prompt_version,
                    )
                    query = query.where(outdated_candidate)
                    force = True
                elif scope == "failed":
                    query = query.where(RawSignal.analysis_status.in_((
                        AnalysisStatus.FAILED,
                        AnalysisStatus.REVIEW_REQUIRED,
                    )))
                    force = True
                else:
                    raise ValueError(f"Unknown analysis scope: {scope}")
                query = query.order_by(
                    RawSignal.is_baseline.asc(),
                    RawSignal.created_at.desc(),
                    RawSignal.id.desc(),
                ).limit(limit)
                signals = list(db.scalars(query))

                run = AnalysisRun(
                    id=f"analysis-{uuid.uuid4().hex}",
                    status="QUEUED",
                    requested_count=len(signals),
                    processed_count=0,
                    succeeded_count=0,
                    failed_count=0,
                    fallback_count=0,
                )
                db.add(run)
                signal_ids: list[int] = []
                for signal in signals:
                    signal.analysis_status = AnalysisStatus.PENDING
                    signal.analysis_run_id = run.id
                    signal_ids.append(signal.id)
                if not signal_ids:
                    run.status = "COMPLETED"
                    run.finished_at = _utcnow()
                db.commit()
                response = analysis_run_public(run)
            finally:
                db.close()

            self._publish("analysis.progress", response)
            if signal_ids:
                self._manual_task = asyncio.create_task(
                    self._run_manual(run.id, signal_ids, force=force),
                    name=f"analysis-run:{run.id}",
                )
            return response

    async def _run_manual(self, run_id: str, signal_ids: list[int], *, force: bool = False) -> None:
        try:
            async with self._analysis_lock:
                self._update_run(run_id, status="RUNNING")
                for signal_id in signal_ids:
                    if not self._ai_enabled():
                        self._cancel_remaining(run_id, signal_ids, "Analisis AI dinonaktifkan")
                        return

                    self._update_run(run_id, current_signal_id=signal_id)
                    succeeded = False
                    fallback_used = False
                    db = db_session.SessionLocal()
                    try:
                        rows = await IntelligenceService(db, self.settings, self.orchestrator).analyze_signal(signal_id, force=force)
                        selected = next((row for row in rows if row.selected_as_candidate), None)
                        succeeded = selected is not None
                        # Fallback attempts are deliberately retained for audit,
                        # but are no longer promoted as trusted AI results.
                        fallback_used = any(row.fallback_used and row.schema_valid for row in rows)
                    except Exception as exc:
                        logger.error("Manual analysis failed for signal %s: %s", signal_id, type(exc).__name__)
                    finally:
                        db.close()
                    self._release_completed_claim(signal_id, run_id)
                    self._increment_run(run_id, succeeded=succeeded, fallback_used=fallback_used)

                self._update_run(run_id, status="COMPLETED", current_signal_id=None, finished=True)
                # Post-analysis consistency check: rescue hidden complaints
                # and resolve unresolved locations via deep text scan.
                self._post_analysis_check()
        except asyncio.CancelledError:
            self._cancel_remaining(run_id, signal_ids, "Aplikasi dihentikan saat analisis berjalan")
            raise
        except Exception as exc:  # isolate task failure from the web process
            logger.exception("Analysis run %s failed", run_id)
            self._fail_run(run_id, f"{type(exc).__name__}: {exc}")
        finally:
            if self._manual_task is asyncio.current_task():
                self._manual_task = None

    def _update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        current_signal_id: int | None | object = _UNSET,
        finished: bool = False,
    ) -> None:
        db = db_session.SessionLocal()
        try:
            run = db.get(AnalysisRun, run_id)
            if run is None:
                return
            if status is not None:
                run.status = status
            if current_signal_id is not _UNSET:
                run.current_signal_id = current_signal_id
            if finished:
                run.finished_at = _utcnow()
            db.commit()
            payload = analysis_run_public(run)
        finally:
            db.close()
        self._publish("analysis.progress", payload)

    def _release_completed_claim(self, signal_id: int, run_id: str) -> None:
        """Release a processed item so it can enter an explicit retry scope.

        ``analysis_run_id`` is a live-work claim, not historical provenance.
        AnalysisRun already records the batch itself, while predictions retain
        every model attempt. Keeping the claim after completion made fallback
        and failed items impossible to select for a later retry.
        """
        db = db_session.SessionLocal()
        try:
            signal = db.get(RawSignal, signal_id)
            if signal is None or signal.analysis_run_id != run_id:
                return
            if signal.analysis_status in (AnalysisStatus.PENDING, AnalysisStatus.RUNNING):
                signal.analysis_status = AnalysisStatus.FAILED
            signal.analysis_run_id = None
            db.commit()
        finally:
            db.close()

    def _increment_run(self, run_id: str, *, succeeded: bool, fallback_used: bool) -> None:
        db = db_session.SessionLocal()
        try:
            run = db.get(AnalysisRun, run_id)
            if run is None:
                return
            run.processed_count = (run.processed_count or 0) + 1
            if succeeded:
                run.succeeded_count = (run.succeeded_count or 0) + 1
            elif fallback_used:
                run.fallback_count = (run.fallback_count or 0) + 1
            else:
                run.failed_count = (run.failed_count or 0) + 1
            db.commit()
            payload = analysis_run_public(run)
        finally:
            db.close()
        self._publish("analysis.progress", payload)

    def _cancel_remaining(self, run_id: str, signal_ids: list[int], reason: str) -> None:
        db = db_session.SessionLocal()
        try:
            run = db.get(AnalysisRun, run_id)
            if run is None:
                return
            remaining = list(db.scalars(
                select(RawSignal).where(
                    RawSignal.id.in_(signal_ids),
                    RawSignal.analysis_run_id == run_id,
                    RawSignal.analysis_status.in_((AnalysisStatus.PENDING, AnalysisStatus.RUNNING)),
                )
            ))
            self._restore_claimed_signals(db, remaining)
            run.status = "CANCELLED"
            run.current_signal_id = None
            run.error_message = reason
            run.finished_at = _utcnow()
            db.commit()
            payload = analysis_run_public(run)
        finally:
            db.close()
        self._publish("analysis.progress", payload)

    def _fail_run(self, run_id: str, message: str) -> None:
        db = db_session.SessionLocal()
        try:
            run = db.get(AnalysisRun, run_id)
            if run is None:
                return
            run.status = "FAILED"
            run.current_signal_id = None
            run.error_message = message[:2000]
            run.finished_at = _utcnow()
            # Claimed but untouched rows become eligible for a future explicit run.
            remaining = list(db.scalars(select(RawSignal).where(
                RawSignal.analysis_run_id == run_id,
                RawSignal.analysis_status.in_((AnalysisStatus.PENDING, AnalysisStatus.RUNNING)),
            )))
            self._restore_claimed_signals(db, remaining)
            db.commit()
            payload = analysis_run_public(run)
        finally:
            db.close()
        self._publish("analysis.progress", payload)

    async def process_pending(self) -> None:
        """Process only explicitly pending new data while AI is enabled."""
        if not self._ai_enabled() or self._analysis_lock.locked():
            return
        signal_ids: list[int] = []
        try:
            async with self._analysis_lock:
                async with self._claim_lock:
                    db = db_session.SessionLocal()
                    try:
                        selected_candidate = exists().where(
                            ModelPrediction.signal_id == RawSignal.id,
                            ModelPrediction.selected_as_candidate.is_(True),
                        )
                        signals = list(db.scalars(
                            select(RawSignal)
                            .where(
                                RawSignal.analysis_status == AnalysisStatus.PENDING,
                                RawSignal.analysis_run_id.is_(None),
                                ~selected_candidate,
                            )
                            .order_by(RawSignal.created_at, RawSignal.id)
                            .limit(self.settings.analysis_batch_size)
                        ))
                        signal_ids = [signal.id for signal in signals]
                        for signal in signals:
                            signal.analysis_status = AnalysisStatus.RUNNING
                        db.commit()
                    finally:
                        db.close()

                for index, signal_id in enumerate(signal_ids):
                    if not self._ai_enabled():
                        self._release_scheduled(signal_ids[index:])
                        break
                    db = db_session.SessionLocal()
                    try:
                        rows = await IntelligenceService(db, self.settings, self.orchestrator).analyze_signal(signal_id)
                        selected = next((row for row in rows if row.selected_as_candidate), None)
                        fallback_used = any(row.fallback_used and row.schema_valid for row in rows)
                        self._publish("analysis.signal", {
                            "signal_id": signal_id,
                            "status": (
                                "COMPLETED" if selected is not None
                                else "REVIEW_REQUIRED" if fallback_used
                                else "FAILED"
                            ),
                            "fallback_used": fallback_used,
                        })
                    except Exception as exc:
                        logger.error("Scheduled analysis failed for signal %s: %s", signal_id, type(exc).__name__)
                    finally:
                        db.close()
                # Post-analysis consistency check after scheduled batch
                if signal_ids:
                    self._post_analysis_check()
        except asyncio.CancelledError:
            self._release_scheduled(signal_ids)
            raise
        except Exception:
            self._release_scheduled(signal_ids)
            raise

    def _post_analysis_check(self) -> None:
        """Automatic consistency check after analysis batches.

        Rescues hidden complaints and resolves unresolved locations via
        deep text scan to ensure no data is lost between analysis runs.
        """
        db = db_session.SessionLocal()
        try:
            from data.post_analysis_check import post_analysis_check
            result = post_analysis_check(db, project_root=str(self.settings.project_root))
            if result["rescued_complaints"] > 0 or result["locations_resolved"] > 0:
                logger.info(
                    "Post-analysis check: rescued %d complaints, resolved %d locations",
                    result["rescued_complaints"],
                    result["locations_resolved"],
                )
        except Exception as exc:
            logger.warning("Post-analysis check failed (non-critical): %s", exc)
        finally:
            db.close()

    def _release_scheduled(self, signal_ids: list[int]) -> None:
        if not signal_ids:
            return
        db = db_session.SessionLocal()
        try:
            rows = list(db.scalars(select(RawSignal).where(
                RawSignal.id.in_(signal_ids),
                RawSignal.analysis_status == AnalysisStatus.RUNNING,
                RawSignal.analysis_run_id.is_(None),
            )))
            for signal in rows:
                signal.analysis_status = AnalysisStatus.NOT_REQUESTED
            db.commit()
        finally:
            db.close()

    @staticmethod
    def _restore_claimed_signals(db, signals: list[RawSignal]) -> None:
        """Release manual-run claims without erasing the prior quality state.

        A cancelled legacy recheck must not make an existing result look
        unanalysed. Likewise, an auditable fallback attempt remains marked as
        requiring review instead of silently returning to NOT_REQUESTED.
        """
        if not signals:
            return
        signal_ids = [signal.id for signal in signals]
        selected_ids = set(db.scalars(
            select(ModelPrediction.signal_id).where(
                ModelPrediction.signal_id.in_(signal_ids),
                ModelPrediction.selected_as_candidate.is_(True),
            )
        ))
        fallback_ids = set(db.scalars(
            select(ModelPrediction.signal_id).where(
                ModelPrediction.signal_id.in_(signal_ids),
                ModelPrediction.fallback_used.is_(True),
                ModelPrediction.schema_valid.is_(True),
            )
        ))
        for signal in signals:
            if signal.id in selected_ids:
                signal.analysis_status = AnalysisStatus.COMPLETED
            elif signal.id in fallback_ids:
                signal.analysis_status = AnalysisStatus.REVIEW_REQUIRED
            else:
                signal.analysis_status = AnalysisStatus.NOT_REQUESTED
            signal.analysis_run_id = None

    async def analyze_one(self, signal_id: int, *, force: bool = False) -> list[ModelPrediction]:
        """Compatibility path for the explicit per-signal developer endpoint."""
        async with self._analysis_lock:
            db = db_session.SessionLocal()
            try:
                return await IntelligenceService(db, self.settings, self.orchestrator).analyze_signal(signal_id, force=force)
            finally:
                db.close()

    def status(self) -> dict:
        jobs = self.scheduler.get_jobs() if self.scheduler.running else []
        return {
            "running": self.scheduler.running,
            "job_count": len(jobs),
            "analysis_busy": self._analysis_lock.locked(),
            "manual_run_active": bool(self._manual_task is not None and not self._manual_task.done()),
            "jobs": [{"id": job.id, "next_run_time": job.next_run_time.isoformat() if job.next_run_time else None} for job in jobs],
        }
