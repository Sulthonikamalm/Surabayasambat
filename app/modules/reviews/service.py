from __future__ import annotations

import json
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import CaseEvent, ComplaintCase, HumanReview, ModelPrediction, RawSignal
from app.domain import VerificationStatus, WorkflowStatus
from app.modules.intelligence.taxonomy import TaxonomyRegistry
from app.modules.reviews.schemas import ReviewRequest


class ReviewService:
    def __init__(self, db: Session, taxonomy: TaxonomyRegistry):
        self.db = db
        self.taxonomy = taxonomy

    def queue(self, limit: int = 100) -> list[dict]:
        rows = self.db.execute(
            select(ModelPrediction, RawSignal)
            .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
            .outerjoin(HumanReview, HumanReview.prediction_id == ModelPrediction.id)
            .where(HumanReview.id.is_(None))
            .where(ModelPrediction.selected_as_candidate.is_(True))
            .where(ModelPrediction.needs_human_review.is_(True))
            .order_by(ModelPrediction.created_at.desc())
            .limit(limit)
        ).all()
        return [
            {
                "prediction_id": prediction.id,
                "signal_id": signal.id,
                "raw_text": signal.raw_text,
                "source_account": signal.source_account,
                "post_url": signal.post_url,
                "comment_created_at": signal.comment_created_at,
                "provider": prediction.model_provider,
                "model_id": prediction.model_id,
                "category": prediction.category,
                "urgency": prediction.urgency,
                "summary": prediction.summary,
                "is_complaint": prediction.is_complaint,
                "evidence_spans": json.loads(prediction.evidence_spans_json or "[]"),
                "location_mentions": json.loads(prediction.location_mentions_json or "[]"),
                "uncertainty_reasons": json.loads(prediction.uncertainty_reasons_json or "[]"),
                "schema_valid": prediction.schema_valid,
                "fallback_used": prediction.fallback_used,
            }
            for prediction, signal in rows
        ]

    def review(self, prediction_id: int, payload: ReviewRequest) -> ComplaintCase | None:
        prediction = self.db.get(ModelPrediction, prediction_id)
        if not prediction:
            raise ValueError("Prediction not found")
        if payload.verified_category and payload.verified_category not in self.taxonomy.categories:
            raise ValueError("Verified category is not in active taxonomy")
        if payload.verified_urgency and payload.verified_urgency not in self.taxonomy.urgency_levels:
            raise ValueError("Verified urgency is not in active rubric")
        case = self.db.scalar(select(ComplaintCase).where(ComplaintCase.prediction_id == prediction_id))
        if payload.verification_status == VerificationStatus.VERIFIED_COMPLAINT and not case:
            case = ComplaintCase(
                signal_id=prediction.signal_id,
                prediction_id=prediction.id,
                verification_status=VerificationStatus.UNREVIEWED,
                workflow_status=WorkflowStatus.UNASSIGNED,
                verification_method="DESK_LEGACY",
                verified_by=payload.reviewer_id,
                verified_at=datetime.now(timezone.utc),
            )
            self.db.add(case)
            self.db.flush()
        if case is not None:
            previous = _case_values(case)
            case.verification_status = payload.verification_status
            case.verified_is_complaint = payload.verified_is_complaint
            case.verified_category = payload.verified_category
            case.verified_urgency = payload.verified_urgency
            case.verified_summary = payload.verified_summary
            case.verified_location = payload.verified_location
            case.latitude = payload.latitude
            case.longitude = payload.longitude
            case.location_confidence = payload.location_confidence
            case.location_provider = payload.location_provider
            case.administrative_boundary = payload.administrative_boundary
            case.assigned_unit = payload.assigned_unit
            if payload.assigned_unit and case.workflow_status == WorkflowStatus.UNASSIGNED:
                case.workflow_status = WorkflowStatus.ASSIGNED
            corrected = _case_values(case)
        else:
            previous = {"verification_status": str(VerificationStatus.UNREVIEWED)}
            corrected = {
                "verification_status": str(payload.verification_status),
                "verified_is_complaint": payload.verified_is_complaint,
                "reason_codes": payload.reason_codes,
            }
        self.db.add(HumanReview(
            prediction_id=prediction.id,
            case_id=case.id if case else None,
            reviewer_id=payload.reviewer_id,
            previous_values_json=json.dumps(previous, ensure_ascii=False, default=str),
            corrected_values_json=json.dumps(corrected, ensure_ascii=False, default=str),
            reason_codes_json=json.dumps(payload.reason_codes, ensure_ascii=False),
            review_duration_ms=payload.review_duration_ms,
        ))
        if case is not None:
            self.db.add(CaseEvent(
                case_id=case.id,
                actor=payload.reviewer_id,
                event_type="HUMAN_REVIEW",
                old_state=json.dumps(previous, ensure_ascii=False, default=str),
                new_state=json.dumps(corrected, ensure_ascii=False, default=str),
                notes=payload.notes,
            ))
        self.db.commit()
        if case is not None:
            self.db.refresh(case)
        return case


def _case_values(case: ComplaintCase) -> dict:
    return {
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
    }
