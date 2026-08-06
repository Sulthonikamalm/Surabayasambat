from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import CaseEvent, ComplaintCase, RawSignal
from app.domain import VerificationStatus, WorkflowStatus, validate_workflow_transition
from app.modules.cases.schemas import WorkflowUpdate


class CaseService:
    def __init__(self, db: Session):
        self.db = db

    def list_cases(self, limit: int = 100) -> list[ComplaintCase]:
        return list(self.db.scalars(select(ComplaintCase).order_by(ComplaintCase.updated_at.desc()).limit(limit)))

    def update_workflow(self, case_id: int, payload: WorkflowUpdate, actor: str | None = None) -> ComplaintCase:
        case = self.db.get(ComplaintCase, case_id)
        if not case:
            raise ValueError("Case not found")
        if case.verification_status != VerificationStatus.VERIFIED_COMPLAINT:
            raise ValueError("Only a verified complaint can enter operational workflow")
        validate_workflow_transition(str(case.workflow_status), str(payload.workflow_status))
        if payload.workflow_status == WorkflowStatus.ASSIGNED and not (payload.assigned_unit or case.assigned_unit):
            raise ValueError("ASSIGNED requires an assigned unit")
        old = {"workflow_status": str(case.workflow_status), "assigned_unit": case.assigned_unit}
        case.workflow_status = payload.workflow_status
        if payload.assigned_unit is not None:
            case.assigned_unit = payload.assigned_unit
        new = {"workflow_status": str(case.workflow_status), "assigned_unit": case.assigned_unit}
        self.db.add(CaseEvent(
            case_id=case.id,
            actor=actor or payload.actor or "unknown",
            event_type="WORKFLOW_TRANSITION",
            old_state=json.dumps(old),
            new_state=json.dumps(new),
            notes=payload.notes,
        ))
        self.db.commit()
        self.db.refresh(case)
        return case

    def events(self, case_id: int) -> list[CaseEvent]:
        return list(self.db.scalars(select(CaseEvent).where(CaseEvent.case_id == case_id).order_by(CaseEvent.created_at)))

    def get_case(self, case_id: int) -> ComplaintCase:
        case = self.db.get(ComplaintCase, case_id)
        if not case:
            raise LookupError("Case not found")
        return case


def case_public(case: ComplaintCase) -> dict:
    return {
        "id": case.id,
        "signal_id": case.signal_id,
        "prediction_id": case.prediction_id,
        "verification_status": str(case.verification_status),
        "verified_is_complaint": case.verified_is_complaint,
        "verified_category": case.verified_category,
        "verified_urgency": case.verified_urgency,
        "verified_summary": case.verified_summary,
        "verified_location": case.verified_location,
        "latitude": case.latitude,
        "longitude": case.longitude,
        "location_confidence": case.location_confidence,
        "assigned_unit": case.assigned_unit,
        "workflow_status": str(case.workflow_status),
        "workflow_status_label": workflow_label(str(case.workflow_status)),
        "verification_method": case.verification_method,
        "verified_by": case.verified_by,
        "verified_at": case.verified_at,
        "created_at": case.created_at,
        "updated_at": case.updated_at,
    }


from app.presentation import workflow_label
