from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user, require_roles
from app.config import Settings, get_settings
from app.database.session import get_db
from app.domain import UserRole
from app.modules.findings.schemas import DeskReviewRequest, FieldAssignmentRequest
from app.modules.findings.service import FindingService
from app.modules.intelligence.taxonomy import TaxonomyRegistry
from app.presentation import CATEGORY_LABELS, URGENCY_LABELS


router = APIRouter(prefix="/api/findings", tags=["partner findings"])
partner_router = APIRouter(prefix="/api/partner", tags=["partner workspace"])


def _service(db: Session, settings: Settings) -> FindingService:
    return FindingService(db, TaxonomyRegistry.load(settings.config_dir))


@router.get("")
def list_findings(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    search: str | None = Query(default=None, max_length=200),
    status: str | None = Query(default=None, max_length=64),
    urgency: str | None = Query(default=None, max_length=32),
    category: str | None = Query(default=None, max_length=128),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
):
    return _service(db, settings).list_findings(
        page=page, per_page=per_page, search=search, status=status, urgency=urgency, category=category
    )


@router.get("/{finding_id}")
def finding_detail(
    finding_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
):
    try:
        return _service(db, settings).detail(finding_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{finding_id}/desk-review")
def desk_review(
    finding_id: int,
    payload: DeskReviewRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(require_roles(UserRole.OPERATOR, UserRole.SUPERVISOR, UserRole.ADMIN)),
):
    try:
        return _service(db, settings).review(finding_id, payload, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{finding_id}/assign-field-check")
def assign_field_check(
    finding_id: int,
    payload: FieldAssignmentRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(require_roles(UserRole.OPERATOR, UserRole.SUPERVISOR, UserRole.ADMIN)),
):
    try:
        return _service(db, settings).assign(finding_id, payload, user)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@partner_router.get("/dashboard")
def partner_dashboard(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
):
    return _service(db, settings).dashboard()


@partner_router.get("/history")
def partner_history(
    page: int = Query(1, ge=1),
    per_page: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
):
    return _service(db, settings).history(page, per_page)


@partner_router.get("/map")
def partner_map(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    _: CurrentUser = Depends(get_current_user),
):
    return _service(db, settings).map_points()


@partner_router.get("/options")
def partner_options(
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(get_current_user),
):
    taxonomy = TaxonomyRegistry.load(settings.config_dir)
    return {
        "categories": [{"value": value, "label": CATEGORY_LABELS.get(value, value)} for value in taxonomy.categories],
        "urgencies": [{"value": value, "label": URGENCY_LABELS.get(value, value)} for value in taxonomy.urgency_levels],
        "user": {"id": user.id, "name": user.name, "role": str(user.role), "development_context": user.development_context},
    }
