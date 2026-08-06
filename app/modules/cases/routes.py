from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, get_current_user, require_roles
from app.database.session import get_db
from app.domain import UserRole
from app.modules.cases.schemas import WorkflowUpdate
from app.modules.cases.service import CaseService, case_public


router = APIRouter(prefix="/api/cases", tags=["cases"])


@router.get("")
def list_cases(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return [case_public(case) for case in CaseService(db).list_cases(limit)]


@router.patch("/{case_id}/workflow")
def update_workflow(
    case_id: int,
    payload: WorkflowUpdate,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(UserRole.SUPERVISOR, UserRole.ADMIN)),
):
    try:
        return case_public(CaseService(db).update_workflow(case_id, payload, actor=f"{user.name} ({user.id})"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{case_id}/events")
def case_events(case_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return [
        {
            "id": event.id,
            "actor": event.actor,
            "event_type": event.event_type,
            "old_state": json_or_value(event.old_state),
            "new_state": json_or_value(event.new_state),
            "notes": event.notes,
            "created_at": event.created_at,
        }
        for event in CaseService(db).events(case_id)
    ]


@router.get("/{case_id}")
def case_detail(case_id: int, db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    service = CaseService(db)
    try:
        case = service.get_case(case_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    output = case_public(case)
    output["timeline"] = [
        {
            "id": event.id,
            "actor": event.actor,
            "type": event.event_type,
            "description": _event_description(event),
            "notes": event.notes,
            "created_at": event.created_at,
        }
        for event in service.events(case_id)
    ]
    return output


def json_or_value(value):
    import json
    if not value:
        return None
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def _event_description(event):
    if event.event_type == "CASE_CREATED_FROM_FIELD_VERIFICATION":
        return "Kasus dibentuk setelah masalah dikonfirmasi di lapangan."
    if event.event_type == "WORKFLOW_TRANSITION":
        new_state = json_or_value(event.new_state) or {}
        from app.presentation import workflow_label
        return f"Status penanganan diubah menjadi {workflow_label(new_state.get('workflow_status'))}."
    return "Aktivitas kasus diperbarui."
