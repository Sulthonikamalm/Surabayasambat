from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AIStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class AIStatusPublic(BaseModel):
    ai_enabled: bool
    provider: str
    model_id: str
    available: bool
    message: str
    updated_at: datetime | None = None


class AnalyzePendingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=10, ge=1, le=10000)
    include_baseline: bool = False
    scope: Literal["recent", "all", "legacy", "fallback", "failed", "outdated"] = "recent"


class AnalysisProgressPublic(BaseModel):
    run_id: str | None
    status: str
    requested_count: int = 0
    processed_count: int = 0
    succeeded_count: int = 0
    failed_count: int = 0
    fallback_count: int = 0
    current_signal_id: int | None = None
    error_message: str | None = None
    progress_percent: int = 0
    eligible_count: int = 0
    not_requested_count: int = 0
    pending_count: int = 0
    eligible_new_count: int = 0
    eligible_archive_count: int = 0
    analyzed_count: int = 0
    total_comments: int = 0
    empty_comments: int = 0
    started_at: datetime | None = None
    finished_at: datetime | None = None


class AnalysisAuditFeedbackUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verdict: Literal["accurate", "questionable"]


class AnalysisAuditFeedbackPublic(BaseModel):
    prediction_id: int
    verdict: Literal["accurate", "questionable"]
    reviewed_at: datetime


class AnalysisAuditPublic(BaseModel):
    items: list[dict[str, Any]]
    counts: dict[str, int | float | None]
    total: int
    page: int
    per_page: int
    pages: int
