from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser
from app.database.models import (
    CaseEvent,
    ComplaintCase,
    DeskReview,
    FieldVerification,
    FindingEvent,
    ModelPrediction,
    RawSignal,
)
from app.domain import FieldTaskStatus, FieldVerificationResult, UserRole, VerificationStatus, WorkflowStatus
from app.modules.field_tasks.schemas import CompleteFieldTaskRequest
from app.modules.findings.service import field_assignment_public
from app.presentation import FIELD_RESULT_LABELS, category_label, urgency_label


class FieldTaskService:
    def __init__(self, db: Session):
        self.db = db

    def list_tasks(self, user: CurrentUser, status: str | None = None, limit: int = 100) -> list[dict]:
        query = select(FieldVerification).order_by(FieldVerification.created_at.desc()).limit(limit)
        if user.role == UserRole.FIELD_OFFICER:
            query = query.where(or_(FieldVerification.assigned_to == user.id, FieldVerification.assigned_to.is_(None)))
        if status:
            if status.upper() in {item.value for item in FieldTaskStatus}:
                query = query.where(FieldVerification.status == status.upper())
            elif status.upper() in {item.value for item in FieldVerificationResult}:
                query = query.where(FieldVerification.result == status.upper())
        return [self.detail(task.id, user) for task in self.db.scalars(query)]

    def detail(self, task_id: int, user: CurrentUser) -> dict:
        task = self._get_authorized(task_id, user)
        prediction = self.db.get(ModelPrediction, task.prediction_id)
        signal = self.db.get(RawSignal, prediction.signal_id) if prediction else None
        desk = self.db.get(DeskReview, task.desk_review_id)
        output = field_assignment_public(task)
        output.update({
            "finding_id": task.prediction_id,
            "finding_reference": f"TMN-{task.prediction_id:05d}",
            "summary": (desk.corrected_summary if desk else None) or (prediction.summary if prediction else None) or (signal.raw_text if signal else ""),
            "raw_text": signal.raw_text if signal else "",
            "category": (desk.corrected_category if desk else None) or (prediction.category if prediction else None),
            "category_label": category_label((desk.corrected_category if desk else None) or (prediction.category if prediction else None)),
            "urgency": (desk.corrected_urgency if desk else None) or (prediction.urgency if prediction else None),
            "urgency_label": urgency_label((desk.corrected_urgency if desk else None) or (prediction.urgency if prediction else None)),
            "location_indication": (desk.corrected_location if desk else None),
            "started_at": task.started_at,
            "result_label": FIELD_RESULT_LABELS.get(task.result or ""),
            "actual_location": task.actual_location,
            "notes": task.notes,
            "evidence_url": task.evidence_url,
            "completed_at": task.completed_at,
        })
        return output

    def start(self, task_id: int, user: CurrentUser) -> dict:
        task = self._get_authorized(task_id, user)
        if task.status == FieldTaskStatus.IN_PROGRESS:
            return {"field_task": self.detail(task_id, user), "idempotent": True}
        if task.status != FieldTaskStatus.ASSIGNED:
            raise ValueError("Only an assigned field task can be started")
        task.status = FieldTaskStatus.IN_PROGRESS
        task.started_at = datetime.now(timezone.utc)
        task.started_by = user.id
        self._finding_event(task.prediction_id, user, "FIELD_TASK_STARTED", f"{user.name} memulai pengecekan lapangan.", {"task_id": task.id})
        self.db.commit()
        return {"field_task": self.detail(task_id, user), "idempotent": False}

    def complete(self, task_id: int, payload: CompleteFieldTaskRequest, user: CurrentUser) -> dict:
        task = self._get_authorized(task_id, user)
        if task.status == FieldTaskStatus.COMPLETED:
            if task.result == payload.result:
                return {"field_task": self.detail(task_id, user), "case_id": task.case_id, "idempotent": True}
            raise ValueError("The task was already completed with a different result")
        if task.status != FieldTaskStatus.IN_PROGRESS:
            raise ValueError("The field task must be started before it can be completed")
        now = datetime.now(timezone.utc)
        task.status = FieldTaskStatus.COMPLETED
        task.result = payload.result
        task.actual_location = payload.actual_location
        task.latitude = payload.latitude
        task.longitude = payload.longitude
        task.location_source = payload.location_source
        task.location_confidence = payload.location_confidence
        task.notes = payload.notes
        task.evidence_url = str(payload.evidence_url) if payload.evidence_url else None
        task.completed_at = now
        task.completed_by = user.id
        case = None
        if payload.result == FieldVerificationResult.CONFIRMED:
            case = self.db.scalar(select(ComplaintCase).where(ComplaintCase.prediction_id == task.prediction_id))
            if case is None:
                prediction = self.db.get(ModelPrediction, task.prediction_id)
                signal = self.db.get(RawSignal, prediction.signal_id)
                desk = self.db.get(DeskReview, task.desk_review_id)
                case = ComplaintCase(
                    signal_id=prediction.signal_id,
                    prediction_id=prediction.id,
                    verification_status=VerificationStatus.VERIFIED_COMPLAINT,
                    verified_is_complaint=True,
                    verified_category=(desk.corrected_category if desk else None) or prediction.category or "Other Municipal Issues",
                    verified_urgency=(desk.corrected_urgency if desk else None) or prediction.urgency or "medium",
                    verified_summary=(desk.corrected_summary if desk else None) or prediction.summary or signal.raw_text[:2000],
                    verified_location=payload.actual_location,
                    latitude=payload.latitude,
                    longitude=payload.longitude,
                    location_confidence=payload.location_confidence,
                    location_provider=(payload.location_source or "FIELD").lower(),
                    workflow_status=WorkflowStatus.UNASSIGNED,
                    verification_method="FIELD",
                    verified_by=user.id,
                    verified_at=now,
                )
                self.db.add(case)
                self.db.flush()
                task.case_id = case.id
                self.db.add(CaseEvent(
                    case_id=case.id,
                    actor=f"{user.name} ({user.id})",
                    event_type="CASE_CREATED_FROM_FIELD_VERIFICATION",
                    old_state=None,
                    new_state=json.dumps({"workflow_status": str(case.workflow_status), "verification_method": "FIELD"}),
                    notes=payload.notes,
                ))
        label = FIELD_RESULT_LABELS[str(payload.result)]
        self._finding_event(task.prediction_id, user, "FIELD_TASK_COMPLETED", f"{user.name} menyelesaikan pengecekan: {label.lower()}.", {
            "task_id": task.id, "result": str(payload.result), "case_id": case.id if case else None,
        })
        self.db.commit()
        return {"field_task": self.detail(task_id, user), "case_id": task.case_id, "idempotent": False}

    def _get_authorized(self, task_id: int, user: CurrentUser) -> FieldVerification:
        task = self.db.get(FieldVerification, task_id)
        if not task:
            raise LookupError("Field task not found")
        if user.role == UserRole.FIELD_OFFICER and task.assigned_to and task.assigned_to != user.id:
            raise PermissionError("This task is assigned to another officer")
        return task

    def _finding_event(self, prediction_id: int, user: CurrentUser, event_type: str, description: str, metadata: dict) -> None:
        self.db.add(FindingEvent(
            prediction_id=prediction_id,
            actor_id=user.id,
            actor_name=user.name,
            actor_role=str(user.role),
            event_type=event_type,
            description=description,
            metadata_json=json.dumps(metadata, ensure_ascii=False, default=str),
        ))
