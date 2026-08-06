from __future__ import annotations

from dataclasses import dataclass

from app.modules.intelligence.circuit_breaker import CircuitBreaker, CircuitOpenError
from app.modules.intelligence.grounding import assess_prediction, repair_and_calibrate
from app.modules.intelligence.providers.base import (
    IntelligenceProvider,
    ProviderError,
    ProviderSchemaError,
)
from app.modules.intelligence.risk_gating import apply_risk_gating
from app.modules.intelligence.schemas import ComplaintPrediction
from app.modules.intelligence.taxonomy import TaxonomyRegistry


@dataclass(frozen=True)
class AnalysisAttempt:
    provider: str
    model_id: str
    model_version: str
    quantization: str | None
    prediction: ComplaintPrediction | None
    raw_response: str | None
    latency_ms: int | None
    schema_valid: bool
    fallback_used: bool
    fallback_reason: str | None
    error_type: str | None


@dataclass(frozen=True)
class OrchestrationOutcome:
    attempts: tuple[AnalysisAttempt, ...]
    final_attempt_index: int | None

    @property
    def final_attempt(self) -> AnalysisAttempt | None:
        return self.attempts[self.final_attempt_index] if self.final_attempt_index is not None else None


class IntelligenceOrchestrator:
    def __init__(
        self,
        primary: IntelligenceProvider,
        fallback: IntelligenceProvider,
        taxonomy: TaxonomyRegistry,
        circuit_breaker: CircuitBreaker,
    ):
        self.primary = primary
        self.fallback = fallback
        self.taxonomy = taxonomy
        self.circuit_breaker = circuit_breaker

    async def analyze(self, text: str) -> OrchestrationOutcome:
        attempts: list[AnalysisAttempt] = []
        fallback_reason: str | None = None
        try:
            self.circuit_breaker.before_call()
            result = await self.primary.analyze(text)
            # A model response proves the runtime is reachable. Semantic/schema
            # quality failures must not open the infrastructure circuit.
            self.circuit_breaker.record_success()
            try:
                prediction = repair_and_calibrate(result.prediction, text)
                self.taxonomy.validate(prediction, text)
                prediction = await self._selective_verify(text, prediction)
                self.taxonomy.validate(prediction, text)
            except ValueError as exc:
                raise ProviderSchemaError(
                    f"Sahabat-AI grounding validation failed: {exc}",
                    raw_response=result.raw_response,
                    latency_ms=result.latency_ms,
                ) from exc
            prediction = apply_risk_gating(prediction, fallback_used=False)
            attempts.append(self._success(self.primary, prediction, result.raw_response, result.latency_ms, False, None))
            return OrchestrationOutcome(tuple(attempts), 0)
        except CircuitOpenError as exc:
            fallback_reason = "circuit_open"
            attempts.append(self._failure(self.primary, exc, False, None))
        except ProviderSchemaError as exc:
            # Invalid structured output is a quality failure, not an outage.
            self.circuit_breaker.record_success()
            fallback_reason = "schema_validation_error"
            attempts.append(self._failure(self.primary, exc, False, None))
        except ValueError as exc:
            fallback_reason = "grounding_validation_error"
            attempts.append(self._failure(self.primary, exc, False, None))
        except ProviderError as exc:
            self.circuit_breaker.record_failure()
            fallback_reason = _classify_error(exc)
            attempts.append(self._failure(self.primary, exc, False, None))
        except Exception as exc:
            self.circuit_breaker.record_failure()
            fallback_reason = _classify_error(exc)
            attempts.append(self._failure(self.primary, exc, False, None))

        try:
            result = await self.fallback.analyze(text)
            prediction = repair_and_calibrate(result.prediction, text)
            self.taxonomy.validate(prediction, text)
            prediction = apply_risk_gating(prediction, fallback_used=True)
            attempts.append(self._success(self.fallback, prediction, result.raw_response, result.latency_ms, True, fallback_reason))
            return OrchestrationOutcome(tuple(attempts), len(attempts) - 1)
        except Exception as exc:
            attempts.append(self._failure(self.fallback, exc, True, fallback_reason))
            return OrchestrationOutcome(tuple(attempts), None)

    async def _selective_verify(self, text: str, prediction: ComplaintPrediction) -> ComplaintPrediction:
        """Run an independent second pass only for risky or weakly grounded drafts."""
        if not prediction.is_complaint:
            return prediction
        assessment = assess_prediction(
            prediction,
            text,
            schema_valid=True,
            fallback_used=False,
            provider=self.primary.provider_name,
        )
        risky = prediction.urgency in {"critical", "high"} or assessment.label != "strong"
        verify = getattr(self.primary, "verify", None)
        if not risky or not callable(verify):
            return prediction
        try:
            result = await verify(text, prediction)
            verdict = result.verification
        except Exception:
            return prediction.model_copy(update={
                "needs_human_review": True,
                "uncertainty_reasons": list(dict.fromkeys([
                    *prediction.uncertainty_reasons,
                    "SELECTIVE_VERIFIER_UNAVAILABLE",
                ])),
            })

        reasons = list(prediction.reason_codes)
        uncertainty = list(prediction.uncertainty_reasons)
        if not verdict.complaint_supported:
            return prediction.model_copy(update={
                "is_complaint": False,
                "complaint_type": None,
                "category": None,
                "urgency": None,
                "location_mentions": [],
                "summary": None,
                "evidence_spans": [],
                "reason_codes": list(dict.fromkeys([*reasons, "SELECTIVE_VERIFIER_ABSTAINED"])),
                "needs_human_review": True,
                "uncertainty_reasons": list(dict.fromkeys([*uncertainty, *verdict.issues, "VERIFIER_REJECTED_COMPLAINT"])),
            })

        updates: dict = {}
        if verdict.exact_evidence:
            updates["evidence_spans"] = verdict.exact_evidence
        if not verdict.category_supported and verdict.corrected_category:
            updates["category"] = verdict.corrected_category
            reasons.append("VERIFIER_CORRECTED_CATEGORY")
        if not verdict.urgency_supported and verdict.corrected_urgency:
            updates["urgency"] = verdict.corrected_urgency
            reasons.append("VERIFIER_CORRECTED_URGENCY")
        if not verdict.summary_supported:
            updates["summary"] = text.strip()[:500]
            reasons.append("VERIFIER_REPLACED_SUMMARY")
        if all((verdict.category_supported, verdict.urgency_supported, verdict.summary_supported)):
            reasons.append("SELECTIVE_VERIFIER_PASSED")
        else:
            uncertainty.extend(verdict.issues or ["SELECTIVE_VERIFIER_REQUESTED_REVIEW"])
        updates["reason_codes"] = list(dict.fromkeys(reasons))
        updates["uncertainty_reasons"] = list(dict.fromkeys(uncertainty))
        updates["needs_human_review"] = True
        return repair_and_calibrate(prediction.model_copy(update=updates), text)

    @staticmethod
    def _success(provider, prediction, raw_response, latency_ms, fallback_used, fallback_reason):
        return AnalysisAttempt(
            provider=provider.provider_name,
            model_id=provider.model_id,
            model_version=provider.model_version,
            quantization=provider.quantization,
            prediction=prediction,
            raw_response=raw_response,
            latency_ms=latency_ms,
            schema_valid=True,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            error_type=None,
        )

    @staticmethod
    def _failure(provider, error, fallback_used, fallback_reason):
        return AnalysisAttempt(
            provider=provider.provider_name,
            model_id=provider.model_id,
            model_version=provider.model_version,
            quantization=provider.quantization,
            prediction=None,
            raw_response=getattr(error, "raw_response", None),
            latency_ms=getattr(error, "latency_ms", None),
            schema_valid=False,
            fallback_used=fallback_used,
            fallback_reason=fallback_reason,
            error_type=_classify_error(error),
        )


def _classify_error(error: Exception) -> str:
    if isinstance(error, CircuitOpenError):
        return "circuit_open"
    if isinstance(error, ProviderError):
        return type(error).__name__
    if isinstance(error, ValueError):
        return "validation_error"
    return type(error).__name__
