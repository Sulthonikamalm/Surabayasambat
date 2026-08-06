from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ExternalAttempt:
    """One HTTP attempt, retained so usage/cost accounting is auditable."""

    token_index: int | None
    status_code: int | None
    api_status: str
    result_count: int = 0
    error_type: str | None = None


@dataclass(frozen=True)
class AcquisitionResult:
    items: list[dict[str, Any]]
    token_index: int | None
    api_status: str
    error_type: str | None = None
    error_message: str | None = None
    status_code: int | None = None
    attempts: tuple[ExternalAttempt, ...] = ()


class AcquisitionAdapter(ABC):
    @abstractmethod
    async def fetch_posts(
        self,
        platform: str,
        profile_url: str,
        limit: int = 10,
        only_newer_than: str | None = None,
    ) -> AcquisitionResult:
        raise NotImplementedError

    @abstractmethod
    async def fetch_comments(
        self,
        post_url: str,
        limit: int = 100,
        platform: str = "instagram",
    ) -> AcquisitionResult:
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        raise NotImplementedError

    async def aclose(self) -> None:
        """Adapters may override when they own network clients."""
