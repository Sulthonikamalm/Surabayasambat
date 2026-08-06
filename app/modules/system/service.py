from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import AnalysisRun, SystemState


class SystemStateService:
    """Read and update the singleton application switches.

    The database, rather than process memory, is the source of truth so a browser
    refresh or an application restart never silently changes the AI setting.
    """

    STATE_ID = 1

    def __init__(self, db: Session):
        self.db = db

    def get(self) -> SystemState:
        state = self.db.get(SystemState, self.STATE_ID)
        if state is not None:
            return state
        state = SystemState(id=self.STATE_ID, ai_enabled=False)
        self.db.add(state)
        try:
            self.db.commit()
        except IntegrityError:
            # A concurrent first request may have inserted the singleton.
            self.db.rollback()
            state = self.db.get(SystemState, self.STATE_ID)
            if state is None:  # pragma: no cover - only possible after DB damage
                raise
        return state

    def set_ai_enabled(self, enabled: bool) -> SystemState:
        state = self.get()
        state.ai_enabled = enabled
        self.db.commit()
        self.db.refresh(state)
        return state


def analysis_run_public(run: AnalysisRun | None) -> dict:
    if run is None:
        return {
            "run_id": None,
            "status": "IDLE",
            "requested_count": 0,
            "processed_count": 0,
            "succeeded_count": 0,
            "failed_count": 0,
            "fallback_count": 0,
            "current_signal_id": None,
            "error_message": None,
            "progress_percent": 0,
            "started_at": None,
            "finished_at": None,
        }
    requested = max(run.requested_count or 0, 0)
    processed = max(run.processed_count or 0, 0)
    succeeded = max(run.succeeded_count or 0, 0)
    failed = max(run.failed_count or 0, 0)
    fallback = max(run.fallback_count or 0, 0)
    # Runs created before fallback became a separate outcome counted the same
    # item as both success and fallback. Normalize those historical responses
    # without rewriting the audit row in the database.
    if succeeded + failed + fallback > processed:
        succeeded = max(0, processed - failed - fallback)
    if requested == 0:
        progress = 100 if run.status == "COMPLETED" else 0
    else:
        progress = min(100, round(processed * 100 / requested))
    return {
        "run_id": run.id,
        "status": run.status,
        "requested_count": requested,
        "processed_count": processed,
        "succeeded_count": succeeded,
        "failed_count": failed,
        "fallback_count": fallback,
        "current_signal_id": run.current_signal_id,
        "error_message": run.error_message,
        "progress_percent": progress,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
    }
