from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.models import AnalysisRun, ModelPrediction, RawSignal
from app.domain import AnalysisStatus
from app.database.session import get_db
from app.modules.system.analysis_audit import analysis_audit_page, save_analysis_feedback
from app.modules.system.schemas import (
    AIStatusPublic,
    AIStatusUpdate,
    AnalysisAuditFeedbackPublic,
    AnalysisAuditFeedbackUpdate,
    AnalysisAuditPublic,
    AnalysisProgressPublic,
    AnalyzePendingRequest,
)
from app.modules.system.service import SystemStateService, analysis_run_public


router = APIRouter(prefix="/api/system", tags=["system"])


def _scheduler(request: Request):
    scheduler = getattr(request.app.state, "analysis_scheduler", None)
    if scheduler is None:
        raise HTTPException(status_code=503, detail="Analysis runtime is not ready")
    return scheduler


async def _ai_status_payload(request: Request, state, settings: Settings) -> dict:
    orchestrator = getattr(request.app.state, "intelligence_orchestrator", None)
    provider = orchestrator.primary if orchestrator is not None else None
    available = False
    if provider is not None:
        try:
            available = bool(await provider.health_check())
        except Exception:
            available = False
    if not state.ai_enabled:
        message = "AI tidak aktif — data tetap dikumpulkan tanpa analisis."
    elif not available:
        message = "Sahabat-AI tidak tersambung — periksa Ollama."
    else:
        message = "AI aktif — komentar baru akan dianalisis."
    return {
        "ai_enabled": bool(state.ai_enabled),
        "provider": getattr(provider, "provider_name", settings.llm_provider),
        "model_id": getattr(provider, "model_id", settings.llm_model_id),
        "available": available,
        "message": message,
        "updated_at": state.updated_at,
    }


@router.get("/ai-status", response_model=AIStatusPublic)
async def get_ai_status(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    state = SystemStateService(db).get()
    return await _ai_status_payload(request, state, settings)


@router.put("/ai-status", response_model=AIStatusPublic)
async def update_ai_status(
    payload: AIStatusUpdate,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    # Deliberately only persist the switch. Enabling AI must never enqueue the
    # historical NOT_REQUESTED corpus without an explicit user action.
    state = SystemStateService(db).set_ai_enabled(payload.enabled)
    response = await _ai_status_payload(request, state, settings)
    broker = getattr(request.app.state, "event_broker", None)
    if broker is not None:
        broker.publish("system.ai_status", jsonable_encoder(response))
    return response


@router.post("/analyze-pending", response_model=AnalysisProgressPublic, status_code=202)
async def analyze_pending(
    request: Request,
    payload: AnalyzePendingRequest = Body(default_factory=AnalyzePendingRequest),
):
    try:
        return await _scheduler(request).start_manual_run(
            limit=payload.limit,
            include_baseline=payload.include_baseline,
            scope=payload.scope,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/analysis-progress", response_model=AnalysisProgressPublic)
def analysis_progress(run_id: str | None = None, db: Session = Depends(get_db)):
    if run_id:
        run = db.get(AnalysisRun, run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Analysis run not found")
    else:
        run = db.scalar(select(AnalysisRun).order_by(AnalysisRun.started_at.desc()).limit(1))
    selected_candidate = exists().where(
        ModelPrediction.signal_id == RawSignal.id,
        ModelPrediction.selected_as_candidate.is_(True),
    )
    has_analysis_attempt = exists().where(ModelPrediction.signal_id == RawSignal.id)
    available_filters = (
        RawSignal.analysis_run_id.is_(None),
        ~has_analysis_attempt,
        func.length(func.trim(RawSignal.raw_text)) > 0,
        RawSignal.analysis_status.in_((
            AnalysisStatus.NOT_REQUESTED,
            AnalysisStatus.PENDING,
            AnalysisStatus.FAILED,
            AnalysisStatus.REVIEW_REQUIRED,
        )),
    )
    not_requested = db.scalar(
        select(func.count(RawSignal.id)).where(
            *available_filters,
            RawSignal.analysis_status == AnalysisStatus.NOT_REQUESTED,
        )
    ) or 0
    pending = db.scalar(
        select(func.count(RawSignal.id)).where(
            *available_filters,
            RawSignal.analysis_status == AnalysisStatus.PENDING,
        )
    ) or 0
    eligible_new = db.scalar(select(func.count(RawSignal.id)).where(
        *available_filters,
        RawSignal.is_baseline.is_(False),
    )) or 0
    eligible_archive = db.scalar(select(func.count(RawSignal.id)).where(
        *available_filters,
        RawSignal.is_baseline.is_(True),
    )) or 0
    analyzed = db.scalar(select(func.count(RawSignal.id)).where(selected_candidate)) or 0
    total_comments = db.scalar(select(func.count(RawSignal.id))) or 0
    empty_comments = db.scalar(select(func.count(RawSignal.id)).where(
        func.length(func.trim(RawSignal.raw_text)) == 0,
    )) or 0
    response = analysis_run_public(run)
    response.update({
        "eligible_count": eligible_new + eligible_archive,
        "not_requested_count": not_requested,
        "pending_count": pending,
        "eligible_new_count": eligible_new,
        "eligible_archive_count": eligible_archive,
        "analyzed_count": analyzed,
        "total_comments": total_comments,
        "empty_comments": empty_comments,
    })
    return response


@router.get("/analysis-audit", response_model=AnalysisAuditPublic)
def get_analysis_audit(
    page: int = Query(1, ge=1),
    per_page: int = Query(10, ge=1, le=100),
    status: Literal[
        "NOT_REQUESTED", "PENDING", "RUNNING", "COMPLETED", "FAILED", "REVIEW_REQUIRED", "LEGACY"
    ] | None = None,
    verdict: Literal[
        "complaint", "not_complaint", "review", "accurate", "questionable"
    ] | None = None,
    search: str | None = Query(None, max_length=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return analysis_audit_page(
        db,
        page=page,
        per_page=per_page,
        status=status or "",
        verdict=verdict or "",
        search=search or "",
        current_prompt_version=settings.prompt_version,
    )


@router.put(
    "/analysis-audit/{prediction_id}/feedback",
    response_model=AnalysisAuditFeedbackPublic,
)
def update_analysis_audit_feedback(
    prediction_id: int,
    payload: AnalysisAuditFeedbackUpdate,
    db: Session = Depends(get_db),
):
    try:
        return save_analysis_feedback(db, prediction_id, payload.verdict)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
