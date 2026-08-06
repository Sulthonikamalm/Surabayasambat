from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.session import get_db
from app.modules.intelligence.service import IntelligenceService, prediction_public


router = APIRouter(prefix="/api/intelligence", tags=["intelligence"])


def _orchestrator(request: Request):
    return request.app.state.intelligence_orchestrator


@router.post("/analyze/{signal_id}")
async def analyze_signal(
    signal_id: int,
    request: Request,
    force: bool = Query(False, description="Run a new inference even when a selected prediction exists"),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    try:
        scheduler = getattr(request.app.state, "analysis_scheduler", None)
        if scheduler is not None:
            rows = await scheduler.analyze_one(signal_id, force=force)
        else:  # keeps the module usable in isolated unit tests
            rows = await IntelligenceService(db, settings, _orchestrator(request)).analyze_signal(signal_id, force=force)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    final = next((row for row in rows if row.selected_as_candidate), None)
    return {"attempts": [prediction_public(row) for row in rows], "final": prediction_public(final) if final else None}


@router.get("/predictions/{signal_id}")
def predictions(signal_id: int, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    rows = IntelligenceService(db, settings, _orchestrator(request)).list_predictions(signal_id)
    return [prediction_public(row) for row in rows]


@router.get("/health")
async def health(request: Request):
    orchestrator = _orchestrator(request)
    available = await orchestrator.primary.health_check()
    return {
        "provider": orchestrator.primary.provider_name,
        "model_id": orchestrator.primary.model_id,
        "available": available,
        "circuit": orchestrator.circuit_breaker.snapshot(),
    }
