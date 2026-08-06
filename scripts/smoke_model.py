"""Actual smoke test for the configured Sahabat-AI provider.

The command deliberately fails when Ollama/Sahabat-AI is unavailable or when the
orchestrator silently falls back.  This makes it useful as a release/runtime
check instead of merely proving that *some* provider returned a result.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.modules.intelligence.factory import build_orchestrator


SMOKE_CASES = (
    {
        "name": "keluhan_jalan_dengan_bukti",
        "text": "Mohon perbaiki jalan berlubang dan berbahaya di Jalan Ngagel, Surabaya.",
        "is_complaint": True,
        "category": "Road and Transportation",
        "location": "Jalan Ngagel",
    },
    {
        "name": "negasi_bukan_keluhan",
        "text": "pikire lewat kunu cek ga macet",
        "is_complaint": False,
        "category": None,
        "location": None,
    },
)


async def run() -> int:
    orchestrator = build_orchestrator(get_settings())
    available = await orchestrator.primary.health_check()
    results = []
    all_passed = bool(available)
    for case in SMOKE_CASES:
        outcome = await orchestrator.analyze(case["text"])
        final_attempt = outcome.final_attempt
        prediction = final_attempt.prediction if final_attempt else None
        primary_succeeded = bool(
            available
            and final_attempt
            and final_attempt.provider == orchestrator.primary.provider_name
            and final_attempt.model_id == orchestrator.primary.model_id
            and final_attempt.schema_valid
            and not final_attempt.fallback_used
            and prediction is not None
        )
        location_texts = [item.text for item in prediction.location_mentions] if prediction else []
        decision_matches = bool(
            prediction is not None
            and prediction.is_complaint is case["is_complaint"]
            and prediction.category == case["category"]
            and (
                case["location"] is None
                or case["location"].casefold() in {item.casefold() for item in location_texts}
            )
        )
        case_passed = primary_succeeded and decision_matches
        all_passed = all_passed and case_passed
        results.append({
            "name": case["name"],
            "synthetic_input": True,
            "text": case["text"],
            "expected": {
                "is_complaint": case["is_complaint"],
                "category": case["category"],
                "location": case["location"],
            },
            "primary_sahabatai_succeeded": primary_succeeded,
            "decision_matches": decision_matches,
            "passed": case_passed,
            "attempts": [{
                "provider": item.provider,
                "schema_valid": item.schema_valid,
                "fallback_used": item.fallback_used,
                "fallback_reason": item.fallback_reason,
                "error_type": item.error_type,
                "latency_ms": item.latency_ms,
                "prediction": item.prediction.model_dump() if item.prediction else None,
            } for item in outcome.attempts],
        })
    print(json.dumps({
        "provider_available": available,
        "model_id": orchestrator.primary.model_id,
        "circuit": orchestrator.circuit_breaker.snapshot(),
        "all_cases_passed": all_passed,
        "cases": results,
    }, ensure_ascii=False, indent=2, default=str))
    return 0 if all_passed else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
