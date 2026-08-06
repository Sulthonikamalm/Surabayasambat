from app.modules.intelligence.schemas import ComplaintPrediction


def apply_risk_gating(prediction: ComplaintPrediction, *, fallback_used: bool) -> ComplaintPrediction:
    reasons = list(dict.fromkeys(prediction.uncertainty_reasons))
    if fallback_used:
        reasons.append("FALLBACK_USED")
    if prediction.is_complaint and prediction.urgency in {"critical", "high"}:
        reasons.append("HIGH_RISK_COMPLAINT")
    if prediction.is_complaint and not prediction.location_mentions:
        reasons.append("LOCATION_NOT_MENTIONED")
    reasons = list(dict.fromkeys(reasons))
    return prediction.model_copy(update={"needs_human_review": True, "uncertainty_reasons": reasons})

