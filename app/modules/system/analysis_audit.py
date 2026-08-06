"""Partner-facing audit view over raw comments and every analysis attempt."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
import json
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import HumanReview, ModelPrediction, RawSignal
from app.domain import AnalysisStatus
from app.modules.intelligence.grounding import assess_fields
from app.modules.intelligence.service import prediction_public


AUDIT_REVIEWER_ID = "partner-ai-audit"
ACTIVE_STATUSES = {AnalysisStatus.PENDING, AnalysisStatus.RUNNING}


def _json_list(value: str | None) -> list[Any]:
    try:
        parsed = json.loads(value or "[]")
    except (json.JSONDecodeError, TypeError):
        return []
    return parsed if isinstance(parsed, list) else []


def _json_dict(value: str | None) -> dict[str, Any]:
    try:
        parsed = json.loads(value or "{}")
    except (json.JSONDecodeError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _time_key(value: datetime | None) -> float:
    if value is None:
        return 0.0
    try:
        return value.timestamp()
    except (OSError, ValueError):
        return 0.0


def _prediction_priority(row: ModelPrediction) -> tuple[int, float, int]:
    # Legacy rows intentionally remain visible for audit even though they do
    # not satisfy the current schema. Their quality badge makes that explicit.
    usable = row.is_complaint is not None
    return (
        2 if row.selected_as_candidate and usable else 1 if usable else 0,
        _time_key(row.created_at),
        row.id,
    )


def _quality_state(row: ModelPrediction | None, current_prompt_version: str | None = None) -> str:
    if row is None:
        return "BELUM_DIANALISIS"
    if (
        not row.schema_valid
        or row.model_provider.casefold().startswith("legacy")
        or row.prompt_version.casefold().startswith("legacy")
    ):
        return "HASIL_LAMA"
    if row.fallback_used:
        return "FALLBACK_PERLU_DIPERIKSA"
    if current_prompt_version and row.prompt_version != current_prompt_version:
        return "AI_OUTDATED"
    if row.selected_as_candidate:
        return "SAHABAT_VALID"
    return "PERLU_DIPERIKSA"


def _display_status(
    signal: RawSignal,
    prediction: ModelPrediction | None,
    latest: ModelPrediction | None,
    current_prompt_version: str | None = None,
) -> str:
    if signal.analysis_status in ACTIVE_STATUSES:
        return signal.analysis_status
    quality = _quality_state(prediction, current_prompt_version)
    if quality == "SAHABAT_VALID":
        return AnalysisStatus.COMPLETED
    if quality == "HASIL_LAMA":
        return "LEGACY"
    if quality in {"FALLBACK_PERLU_DIPERIKSA", "PERLU_DIPERIKSA", "AI_OUTDATED"}:
        return AnalysisStatus.REVIEW_REQUIRED
    if latest is not None and latest.error_type:
        return AnalysisStatus.FAILED
    return signal.analysis_status


def _feedback_verdict(review: HumanReview | None) -> str | None:
    if review is None:
        return None
    verdict = _json_dict(review.corrected_values_json).get("verdict")
    return verdict if verdict in {"accurate", "questionable"} else None


def _prediction_payload(row: ModelPrediction | None) -> dict[str, Any] | None:
    if row is None:
        return None
    payload = prediction_public(row)
    payload["created_at"] = row.created_at
    return payload


def _build_items(db: Session, current_prompt_version: str | None = None) -> list[dict[str, Any]]:
    signals = list(db.scalars(select(RawSignal)))
    predictions_by_signal: dict[int, list[ModelPrediction]] = defaultdict(list)
    for prediction in db.scalars(select(ModelPrediction)):
        predictions_by_signal[prediction.signal_id].append(prediction)

    latest_reviews: dict[int, HumanReview] = {}
    for review in db.scalars(
        select(HumanReview)
        .where(HumanReview.reviewer_id == AUDIT_REVIEWER_ID)
        .order_by(HumanReview.reviewed_at, HumanReview.id)
    ):
        latest_reviews[review.prediction_id] = review

    items: list[dict[str, Any]] = []
    for signal in signals:
        attempts = sorted(
            predictions_by_signal.get(signal.id, ()),
            key=lambda row: (_time_key(row.created_at), row.id),
            reverse=True,
        )
        effective = max(attempts, key=_prediction_priority) if attempts else None
        # Never present an error-only row as an analysis result.
        if effective is not None and effective.is_complaint is None:
            effective = None
        latest = attempts[0] if attempts else None
        quality = _quality_state(effective, current_prompt_version)
        assessment = None
        if effective is not None:
            assessment = assess_fields(
                raw_text=signal.raw_text,
                is_complaint=effective.is_complaint,
                category=effective.category,
                urgency=effective.urgency,
                summary=effective.summary,
                evidence_spans=_json_list(effective.evidence_spans_json),
                location_mentions=[
                    item for item in _json_list(effective.location_mentions_json)
                    if isinstance(item, dict)
                ],
                schema_valid=effective.schema_valid,
                fallback_used=effective.fallback_used,
                provider=effective.model_provider,
            ).as_dict()
        review = latest_reviews.get(effective.id) if effective is not None else None
        latest_error = None
        if latest is not None and latest.error_type:
            latest_error = {
                "provider": latest.model_provider,
                "error_type": latest.error_type,
                "fallback_reason": latest.fallback_reason,
                "created_at": latest.created_at,
            }
        items.append({
            "signal_id": signal.id,
            "raw_text": signal.raw_text,
            "source_account": signal.source_account,
            "post_url": signal.post_url,
            "comment_created_at": signal.comment_created_at,
            "created_at": signal.created_at,
            "is_baseline": signal.is_baseline,
            "analysis_status": _display_status(signal, effective, latest, current_prompt_version),
            "quality_state": quality if effective is not None else (
                "GAGAL" if latest_error else "BELUM_DIANALISIS"
            ),
            "prediction_id": effective.id if effective is not None else None,
            "prediction": _prediction_payload(effective),
            "grounding": assessment,
            "attempt_count": len(attempts),
            "attempts": [{
                "id": attempt.id,
                "provider": attempt.model_provider,
                "model_id": attempt.model_id,
                "prompt_version": attempt.prompt_version,
                "schema_valid": attempt.schema_valid,
                "fallback_used": attempt.fallback_used,
                "error_type": attempt.error_type,
                "latency_ms": attempt.latency_ms,
                "created_at": attempt.created_at,
            } for attempt in attempts[:10]],
            "latest_error": latest_error,
            "human_feedback": _feedback_verdict(review),
            "feedback_reviewed_at": review.reviewed_at if review is not None else None,
        })
    items.sort(
        key=lambda item: (
            _time_key(item["comment_created_at"] or item["created_at"]),
            item["signal_id"],
        ),
        reverse=True,
    )
    return items


def _counts(items: list[dict[str, Any]]) -> dict[str, int | float | None]:
    result: dict[str, int | float | None] = {
        "total_comments": len(items),
        "analyzed": 0,
        "primary_valid": 0,
        "primary_outdated": 0,
        "legacy_unverified": 0,
        "fallback_review": 0,
        "waiting_new": 0,
        "waiting_archive": 0,
        "failed": 0,
        "in_progress": 0,
        "grounded_strong": 0,
        "grounded_review": 0,
        "grounded_weak": 0,
        "average_latency_ms": None,
        "empty_comments": 0,
    }
    latencies: list[int] = []
    for item in items:
        if not str(item.get("raw_text") or "").strip():
            result["empty_comments"] += 1
        prediction = item["prediction"]
        quality = item["quality_state"]
        if prediction is None:
            if quality == "GAGAL":
                result["failed"] += 1
            elif item["analysis_status"] in ACTIVE_STATUSES:
                result["in_progress"] += 1
            elif item["is_baseline"]:
                result["waiting_archive"] += 1
            else:
                result["waiting_new"] += 1
            continue
        result["analyzed"] += 1
        if quality == "SAHABAT_VALID":
            result["primary_valid"] += 1
        elif quality == "AI_OUTDATED":
            result["primary_outdated"] += 1
        elif quality == "HASIL_LAMA":
            result["legacy_unverified"] += 1
        elif quality == "FALLBACK_PERLU_DIPERIKSA":
            result["fallback_review"] += 1
        grounding_label = (item.get("grounding") or {}).get("label")
        if grounding_label in {"strong", "review", "weak"}:
            result[f"grounded_{grounding_label}"] += 1
        latencies.extend(
            int(attempt["latency_ms"])
            for attempt in item.get("attempts", ())
            if attempt.get("provider") == "sahabat_ai" and attempt.get("latency_ms") is not None
        )
    if latencies:
        result["average_latency_ms"] = round(sum(latencies) / len(latencies))
    return result


def analysis_audit_page(
    db: Session,
    *,
    page: int = 1,
    per_page: int = 10,
    status: str = "",
    verdict: str = "",
    search: str = "",
    current_prompt_version: str | None = None,
) -> dict[str, Any]:
    all_items = _build_items(db, current_prompt_version)
    counts = _counts(all_items)
    normalized_status = status.strip().upper()
    normalized_verdict = verdict.strip().casefold()
    needle = search.strip().casefold()

    def keep(item: dict[str, Any]) -> bool:
        if normalized_status:
            item_status = str(item["analysis_status"]).upper()
            if normalized_status == "PENDING":
                if item_status not in {"PENDING", "RUNNING", "QUEUED"}:
                    return False
            elif item_status != normalized_status:
                return False
        if needle and needle not in f"{item['raw_text']} {item['source_account'] or ''}".casefold():
            return False
        prediction = item["prediction"]
        if normalized_verdict == "complaint" and not (prediction and prediction["is_complaint"] is True):
            return False
        if normalized_verdict == "not_complaint" and not (prediction and prediction["is_complaint"] is False):
            return False
        if normalized_verdict == "review" and not (
            item["quality_state"] in {"HASIL_LAMA", "FALLBACK_PERLU_DIPERIKSA", "PERLU_DIPERIKSA", "AI_OUTDATED"}
            or (item.get("grounding") or {}).get("label") in {"review", "weak"}
        ):
            return False
        if normalized_verdict in {"accurate", "questionable"} and item["human_feedback"] != normalized_verdict:
            return False
        return True

    filtered = [item for item in all_items if keep(item)]
    total = len(filtered)
    pages = max(1, math.ceil(total / per_page))
    page = min(max(1, page), pages)
    start = (page - 1) * per_page
    return {
        "items": filtered[start:start + per_page],
        "total": total,
        "page": page,
        "per_page": per_page,
        "pages": pages,
        "counts": counts,
    }


def save_analysis_feedback(db: Session, prediction_id: int, verdict: str) -> dict[str, Any]:
    prediction = db.get(ModelPrediction, prediction_id)
    if prediction is None:
        raise LookupError("Analysis result not found")
    latest = db.scalar(
        select(HumanReview)
        .where(
            HumanReview.prediction_id == prediction_id,
            HumanReview.reviewer_id == AUDIT_REVIEWER_ID,
        )
        .order_by(HumanReview.reviewed_at.desc(), HumanReview.id.desc())
        .limit(1)
    )
    if latest is not None and _feedback_verdict(latest) == verdict:
        return {
            "prediction_id": prediction_id,
            "verdict": verdict,
            "reviewed_at": latest.reviewed_at,
        }
    review = HumanReview(
        prediction_id=prediction_id,
        case_id=None,
        reviewer_id=AUDIT_REVIEWER_ID,
        previous_values_json=json.dumps(prediction_public(prediction), ensure_ascii=False),
        corrected_values_json=json.dumps({"verdict": verdict}, ensure_ascii=False),
        reason_codes_json=json.dumps([
            "AI_AUDIT_ACCURATE" if verdict == "accurate" else "AI_AUDIT_QUESTIONABLE"
        ]),
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return {
        "prediction_id": prediction_id,
        "verdict": verdict,
        "reviewed_at": review.reviewed_at,
    }
