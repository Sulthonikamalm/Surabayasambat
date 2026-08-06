from __future__ import annotations

import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import ModelHealthEvent, ModelPrediction, RawSignal
from app.domain import AnalysisStatus
from app.modules.intelligence.orchestrator import AnalysisAttempt, IntelligenceOrchestrator


logger = logging.getLogger(__name__)


class IntelligenceService:
    def __init__(self, db: Session, settings: Settings, orchestrator: IntelligenceOrchestrator):
        self.db = db
        self.settings = settings
        self.orchestrator = orchestrator

    async def analyze_signal(self, signal_id: int, *, force: bool = False) -> list[ModelPrediction]:
        signal = self.db.get(RawSignal, signal_id)
        if not signal:
            raise ValueError("Signal not found")
        existing_candidates = list(self.db.scalars(
            select(ModelPrediction)
            .where(
                ModelPrediction.signal_id == signal_id,
                ModelPrediction.selected_as_candidate.is_(True),
            )
            .order_by(ModelPrediction.created_at.desc(), ModelPrediction.id.desc())
        ))
        existing = existing_candidates[0] if existing_candidates else None
        if existing is not None and not force:
            # Idempotency is important for retries and for scheduler/manual races.
            for obsolete in existing_candidates[1:]:
                obsolete.selected_as_candidate = False
            signal.analysis_status = AnalysisStatus.COMPLETED
            self.db.commit()
            await self._resolve_location_safely(existing)
            return [existing]

        signal.analysis_status = AnalysisStatus.RUNNING
        self.db.commit()
        try:
            outcome = await self.orchestrator.analyze(signal.raw_text)
            trusted_index = next((
                index for index, attempt in enumerate(outcome.attempts)
                if attempt.prediction is not None
                and attempt.schema_valid
                and not attempt.fallback_used
                and attempt.provider == self.orchestrator.primary.provider_name
            ), None)
            if trusted_index is not None:
                for previous in existing_candidates:
                    previous.selected_as_candidate = False
            stored: list[ModelPrediction] = []
            for index, attempt in enumerate(outcome.attempts):
                stored.append(self._persist_attempt(signal, attempt, index == trusted_index))
            signal.analysis_status = (
                AnalysisStatus.COMPLETED
                if trusted_index is not None
                else AnalysisStatus.REVIEW_REQUIRED
                if outcome.final_attempt is not None
                else AnalysisStatus.FAILED
            )
            self.db.commit()
            selected = next((row for row in stored if row.selected_as_candidate), None)
            if selected is not None:
                await self._resolve_location_safely(selected)
            return stored
        except Exception:
            self.db.rollback()
            signal = self.db.get(RawSignal, signal_id)
            if signal is None:
                raise
            signal.analysis_status = AnalysisStatus.FAILED
            self.db.commit()
            raise

    async def _resolve_location_safely(self, prediction: ModelPrediction) -> None:
        """Let geospatial own coordinates without coupling inference success to it."""
        if not prediction.is_complaint:
            return
        try:
            # Local import keeps the intelligence schema independent of the
            # geocoder and avoids making geocoder availability a startup need.
            from app.modules.geospatial.service import GeospatialService

            await GeospatialService(self.db, self.settings).resolve_prediction(prediction)
        except (AttributeError, TypeError):
            # During rolling upgrades the legacy geospatial service may not yet
            # expose resolve_prediction; analysis remains valid without a point.
            logger.info("Geospatial resolver hook is not available for prediction %s", prediction.id)
            self.db.rollback()
        except Exception as exc:
            logger.warning(
                "Geospatial resolution failed for prediction %s: %s",
                prediction.id,
                type(exc).__name__,
            )
            self.db.rollback()

    def _persist_attempt(self, signal: RawSignal, attempt: AnalysisAttempt, selected_as_candidate: bool) -> ModelPrediction:
        prediction = attempt.prediction
        row = ModelPrediction(
            inference_key=f"runtime-{uuid.uuid4().hex}",
            signal_id=signal.id,
            model_provider=attempt.provider,
            model_id=attempt.model_id,
            model_version=attempt.model_version,
            quantization=attempt.quantization,
            prompt_version=self.settings.prompt_version,
            taxonomy_version=self.settings.taxonomy_version,
            is_complaint=prediction.is_complaint if prediction else None,
            complaint_type=prediction.complaint_type if prediction else None,
            category=prediction.category if prediction else None,
            urgency=prediction.urgency if prediction else None,
            summary=prediction.summary if prediction else None,
            location_mentions_json=json.dumps([item.model_dump() for item in prediction.location_mentions], ensure_ascii=False) if prediction else "[]",
            evidence_spans_json=json.dumps(prediction.evidence_spans, ensure_ascii=False) if prediction else "[]",
            reason_codes_json=json.dumps(prediction.reason_codes, ensure_ascii=False) if prediction else "[]",
            selected_as_candidate=selected_as_candidate,
            needs_human_review=prediction.needs_human_review if prediction else False,
            uncertainty_reasons_json=json.dumps(prediction.uncertainty_reasons, ensure_ascii=False) if prediction else json.dumps(["PROVIDER_ATTEMPT_FAILED"]),
            schema_valid=attempt.schema_valid,
            latency_ms=attempt.latency_ms,
            fallback_used=attempt.fallback_used,
            fallback_reason=attempt.fallback_reason,
            error_type=attempt.error_type,
            raw_response=(attempt.raw_response[:20000] if attempt.raw_response else None),
        )
        self.db.add(row)
        self.db.flush()
        self.db.add(ModelHealthEvent(
            provider=attempt.provider,
            model_id=attempt.model_id,
            event_type="inference_success" if attempt.schema_valid else "inference_failure",
            latency_ms=attempt.latency_ms,
            error_type=attempt.error_type,
            fallback_triggered=attempt.fallback_used or bool(attempt.fallback_reason),
            details_json=json.dumps({"circuit": self.orchestrator.circuit_breaker.snapshot()}, default=str),
        ))
        return row

    def list_predictions(self, signal_id: int) -> list[ModelPrediction]:
        return list(self.db.scalars(
            select(ModelPrediction).where(ModelPrediction.signal_id == signal_id).order_by(ModelPrediction.created_at)
        ))


def prediction_public(row: ModelPrediction) -> dict:
    return {
        "id": row.id,
        "signal_id": row.signal_id,
        "model_provider": row.model_provider,
        "model_id": row.model_id,
        "model_version": row.model_version,
        "quantization": row.quantization,
        "prompt_version": row.prompt_version,
        "taxonomy_version": row.taxonomy_version,
        "is_complaint": row.is_complaint,
        "complaint_type": row.complaint_type,
        "category": row.category,
        "urgency": row.urgency,
        "summary": row.summary,
        "location_mentions": json.loads(row.location_mentions_json or "[]"),
        "evidence_spans": json.loads(row.evidence_spans_json or "[]"),
        "reason_codes": json.loads(row.reason_codes_json or "[]"),
        "selected_as_candidate": row.selected_as_candidate,
        "needs_human_review": row.needs_human_review,
        "uncertainty_reasons": json.loads(row.uncertainty_reasons_json or "[]"),
        "schema_valid": row.schema_valid,
        "latency_ms": row.latency_ms,
        "fallback_used": row.fallback_used,
        "fallback_reason": row.fallback_reason,
        "error_type": row.error_type,
    }
