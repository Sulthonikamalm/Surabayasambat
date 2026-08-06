from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class SignalIn(BaseModel):
    platform: str = "instagram"
    comment_id: str | None = None
    post_id: str | None = None
    post_url: str | None = None
    source_account: str | None = None
    raw_text: str = ""
    comment_created_at: datetime | None = None
    discovered_at: datetime | None = None
    scraped_at: datetime | None = None
    is_baseline: bool = False
    ingestion_run_id: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    # Collection must remain useful with AI disabled. Callers opt in only after
    # reading the persisted system switch.
    request_analysis: bool = False


class SignalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    signal_hash: str
    platform: str
    source_account: str | None
    post_id: str | None
    post_url: str | None
    raw_text: str
    comment_created_at: datetime | None
    is_baseline: bool
    analysis_status: str
    created_at: datetime


class IngestSummary(BaseModel):
    inserted: int
    duplicates: int
    signal_ids: list[int]
