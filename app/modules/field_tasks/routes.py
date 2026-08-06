from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, require_roles
from app.database.session import get_db
from app.domain import UserRole
from app.modules.field_tasks.schemas import CompleteFieldTaskRequest
from app.modules.field_tasks.service import FieldTaskService


router = APIRouter(prefix="/api/field-tasks", tags=["field tasks"])
FIELD_ROLES = (UserRole.FIELD_OFFICER, UserRole.SUPERVISOR, UserRole.ADMIN)
READ_ROLES = (UserRole.OPERATOR, UserRole.FIELD_OFFICER, UserRole.SUPERVISOR, UserRole.ADMIN)


@router.get("")
def list_field_tasks(
    status: str | None = Query(default=None, max_length=32),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(*READ_ROLES)),
):
    return FieldTaskService(db).list_tasks(user, status, limit)


@router.get("/{task_id}")
def field_task_detail(
    task_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(*READ_ROLES)),
):
    try:
        return FieldTaskService(db).detail(task_id, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{task_id}/start")
def start_field_task(
    task_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(*FIELD_ROLES)),
):
    try:
        return FieldTaskService(db).start(task_id, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/{task_id}/complete")
def complete_field_task(
    task_id: int,
    payload: CompleteFieldTaskRequest,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(require_roles(*FIELD_ROLES)),
):
    try:
        return FieldTaskService(db).complete(task_id, payload, user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
