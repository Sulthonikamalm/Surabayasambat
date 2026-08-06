from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.modules.intelligence.schemas import ComplaintPrediction, VerificationResult


@dataclass(frozen=True)
class ProviderResult:
    prediction: ComplaintPrediction
    raw_response: str | None
    latency_ms: int


@dataclass(frozen=True)
class VerificationProviderResult:
    verification: VerificationResult
    raw_response: str | None
    latency_ms: int


class ProviderError(RuntimeError):
    def __init__(self, message: str, *, raw_response: str | None = None, latency_ms: int | None = None):
        super().__init__(message)
        self.raw_response = raw_response
        self.latency_ms = latency_ms


class ProviderSchemaError(ProviderError):
    pass


class IntelligenceProvider(ABC):
    provider_name: str
    model_id: str
    model_version: str
    quantization: str | None

    @abstractmethod
    async def analyze(self, text: str) -> ProviderResult:
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        raise NotImplementedError
