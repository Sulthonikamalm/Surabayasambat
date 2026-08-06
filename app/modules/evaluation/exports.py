from __future__ import annotations

import csv
import io
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import ComplaintCase, HumanReview, ModelPrediction, RawSignal


ANNOTATION_FIELDS = [
    "signal_id", "signal_hash", "raw_text", "platform", "source_account_hash", "comment_created_at",
    "prediction_id", "model_provider", "model_id", "model_version", "prompt_version", "taxonomy_version",
    "predicted_is_complaint", "predicted_category", "predicted_urgency", "predicted_location_mentions",
    "evidence_spans", "schema_valid", "selected_as_candidate", "fallback_used", "latency_ms",
    "review_status", "human_is_complaint", "human_category", "human_urgency", "human_location", "routing_unit", "ambiguity_flag",
]


def annotation_csv(db: Session) -> str:
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=ANNOTATION_FIELDS)
    writer.writeheader()
    rows = db.execute(
        select(RawSignal, ModelPrediction, HumanReview, ComplaintCase)
        .outerjoin(ModelPrediction, ModelPrediction.signal_id == RawSignal.id)
        .outerjoin(HumanReview, HumanReview.prediction_id == ModelPrediction.id)
        .outerjoin(ComplaintCase, ComplaintCase.prediction_id == ModelPrediction.id)
        .order_by(RawSignal.id, ModelPrediction.created_at)
    ).all()
    for signal, prediction, review, case in rows:
        corrected = json.loads(review.corrected_values_json) if review else {}
        writer.writerow({
            "signal_id": signal.id,
            "signal_hash": signal.signal_hash,
            "raw_text": signal.raw_text,
            "platform": signal.platform,
            "source_account_hash": signal.source_account_hash,
            "comment_created_at": signal.comment_created_at.isoformat() if signal.comment_created_at else "",
            "prediction_id": prediction.id if prediction else "",
            "model_provider": prediction.model_provider if prediction else "",
            "model_id": prediction.model_id if prediction else "",
            "model_version": prediction.model_version if prediction else "",
            "prompt_version": prediction.prompt_version if prediction else "",
            "taxonomy_version": prediction.taxonomy_version if prediction else "",
            "predicted_is_complaint": prediction.is_complaint if prediction else "",
            "predicted_category": prediction.category if prediction else "",
            "predicted_urgency": prediction.urgency if prediction else "",
            "predicted_location_mentions": prediction.location_mentions_json if prediction else "[]",
            "evidence_spans": prediction.evidence_spans_json if prediction else "[]",
            "schema_valid": prediction.schema_valid if prediction else "",
            "selected_as_candidate": prediction.selected_as_candidate if prediction else "",
            "fallback_used": prediction.fallback_used if prediction else "",
            "latency_ms": prediction.latency_ms if prediction else "",
            "review_status": corrected.get("verification_status", ""),
            "human_is_complaint": case.verified_is_complaint if case else corrected.get("verified_is_complaint", ""),
            "human_category": case.verified_category if case else "",
            "human_urgency": case.verified_urgency if case else "",
            "human_location": case.verified_location if case else "",
            "routing_unit": case.assigned_unit if case else "",
            "ambiguity_flag": corrected.get("verification_status") == "NEEDS_MORE_INFORMATION",
        })
    return output.getvalue()
