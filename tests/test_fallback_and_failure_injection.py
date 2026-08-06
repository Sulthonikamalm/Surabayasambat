from __future__ import annotations

import asyncio

from app.modules.intelligence.circuit_breaker import CircuitBreaker, CircuitState
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.providers.base import IntelligenceProvider, ProviderError, ProviderSchemaError
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.taxonomy import TaxonomyRegistry


class FailingProvider(IntelligenceProvider):
    provider_name = "injected_failure"
    model_id = "failure-test"
    model_version = "test"
    quantization = None

    def __init__(self):
        self.calls = 0

    async def analyze(self, text: str):
        self.calls += 1
        raise ProviderError("injected timeout", latency_ms=50)

    async def health_check(self) -> bool:
        return False


class SchemaFailingProvider(FailingProvider):
    provider_name = "injected_schema_failure"

    async def analyze(self, text: str):
        self.calls += 1
        raise ProviderSchemaError(
            "injected invalid structured response",
            raw_response='{"category":"invented"}',
            latency_ms=25,
        )


def test_fallback_is_audited_and_open_circuit_skips_primary(project_root) -> None:
    async def scenario():
        primary = FailingProvider()
        breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=60)
        orchestrator = IntelligenceOrchestrator(
            primary=primary,
            fallback=RuleBasedProvider(),
            taxonomy=TaxonomyRegistry.load(project_root / "config"),
            circuit_breaker=breaker,
        )
        text = "Tolong jalan di Ngagel berlubang dan berbahaya."
        first = await orchestrator.analyze(text)
        second = await orchestrator.analyze(text)
        third = await orchestrator.analyze(text)

        assert first.attempts[0].error_type == "ProviderError"
        assert first.final_attempt.fallback_used is True
        assert first.final_attempt.fallback_reason == "ProviderError"
        assert breaker.state == CircuitState.OPEN
        assert third.attempts[0].error_type == "circuit_open"
        assert third.final_attempt.fallback_reason == "circuit_open"
        assert primary.calls == 2

    asyncio.run(scenario())


def test_schema_quality_failure_never_opens_infrastructure_circuit(project_root) -> None:
    async def scenario():
        primary = SchemaFailingProvider()
        breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=60)
        orchestrator = IntelligenceOrchestrator(
            primary=primary,
            fallback=RuleBasedProvider(),
            taxonomy=TaxonomyRegistry.load(project_root / "config"),
            circuit_breaker=breaker,
        )
        text = "Tolong jalan di Ngagel berlubang dan berbahaya."

        outcomes = [await orchestrator.analyze(text) for _ in range(3)]

        assert primary.calls == 3
        assert breaker.state == CircuitState.CLOSED
        assert breaker.failure_count == 0
        assert all(outcome.attempts[0].error_type == "ProviderSchemaError" for outcome in outcomes)
        assert all(outcome.attempts[0].raw_response == '{"category":"invented"}' for outcome in outcomes)
        assert all(outcome.final_attempt.fallback_used is True for outcome in outcomes)

    asyncio.run(scenario())
