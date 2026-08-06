from __future__ import annotations

import time
from enum import StrEnum


class CircuitState(StrEnum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitOpenError(RuntimeError):
    pass


class CircuitBreaker:
    def __init__(self, failure_threshold: int, cooldown_seconds: float, half_open_successes: int = 1):
        if failure_threshold < 1 or half_open_successes < 1:
            raise ValueError("Circuit thresholds must be positive")
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.half_open_successes = half_open_successes
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.half_open_success_count = 0
        self.opened_at: float | None = None

    def before_call(self, now: float | None = None) -> CircuitState:
        current = time.monotonic() if now is None else now
        if self.state == CircuitState.OPEN:
            if self.opened_at is not None and current - self.opened_at >= self.cooldown_seconds:
                self.state = CircuitState.HALF_OPEN
                self.half_open_success_count = 0
            else:
                raise CircuitOpenError("Primary provider circuit is OPEN")
        return self.state

    def record_success(self) -> None:
        if self.state == CircuitState.HALF_OPEN:
            self.half_open_success_count += 1
            if self.half_open_success_count < self.half_open_successes:
                return
        self.state = CircuitState.CLOSED
        self.failure_count = 0
        self.half_open_success_count = 0
        self.opened_at = None

    def record_failure(self, now: float | None = None) -> None:
        current = time.monotonic() if now is None else now
        if self.state == CircuitState.HALF_OPEN:
            self._open(current)
            return
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self._open(current)

    def _open(self, now: float) -> None:
        self.state = CircuitState.OPEN
        self.opened_at = now
        self.half_open_success_count = 0

    def snapshot(self) -> dict:
        return {
            "state": self.state,
            "failure_count": self.failure_count,
            "failure_threshold": self.failure_threshold,
            "cooldown_seconds": self.cooldown_seconds,
        }

