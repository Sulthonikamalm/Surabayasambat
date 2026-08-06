from app.config import Settings
from app.modules.intelligence.circuit_breaker import CircuitBreaker
from app.modules.intelligence.orchestrator import IntelligenceOrchestrator
from app.modules.intelligence.providers.rule_based import RuleBasedProvider
from app.modules.intelligence.providers.sahabat_ai import SahabatAIProvider
from app.modules.intelligence.taxonomy import TaxonomyRegistry


def build_orchestrator(settings: Settings) -> IntelligenceOrchestrator:
    rule_based = RuleBasedProvider()
    primary = rule_based if settings.llm_provider == "rule_based" else SahabatAIProvider(settings)
    return IntelligenceOrchestrator(
        primary=primary,
        fallback=rule_based,
        taxonomy=TaxonomyRegistry.load(settings.config_dir),
        circuit_breaker=CircuitBreaker(
            settings.circuit_failure_threshold,
            settings.circuit_cooldown_seconds,
            settings.circuit_half_open_successes,
        ),
    )
