from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CategoryName = Literal[
    "Road and Transportation",
    "Drainage and Flooding",
    "Waste and Environmental Cleanliness",
    "Water and Utilities",
    "Public Facilities",
    "Administrative Services",
    "Public Order and Safety",
    "Other Municipal Issues",
]
UrgencyLevel = Literal["critical", "high", "medium", "low"]
LocationType = Literal["street", "area", "landmark", "district", "village", "location", "other"]


class LocationMention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=256)
    type: LocationType
    evidence_span: str = Field(min_length=1, max_length=512)


class ComplaintPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_complaint: bool
    complaint_type: str | None = Field(default=None, max_length=128)
    category: CategoryName | None = None
    urgency: UrgencyLevel | None = None
    location_mentions: list[LocationMention] = Field(default_factory=list)
    summary: str | None = Field(default=None, max_length=500)
    evidence_spans: list[str] = Field(default_factory=list, max_length=20)
    reason_codes: list[str] = Field(default_factory=list, max_length=30)
    needs_human_review: bool = True
    uncertainty_reasons: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("evidence_spans")
    @classmethod
    def clean_evidence(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value and value.strip()]

    @model_validator(mode="after")
    def complaint_fields_are_explicit(self):
        if self.is_complaint and (not self.category or not self.urgency or not self.summary):
            raise ValueError("Complaint output requires category, urgency, and summary")
        if self.is_complaint and not self.evidence_spans:
            raise ValueError("Complaint output requires at least one evidence span")
        if not self.is_complaint and any((self.category, self.urgency)):
            raise ValueError("Non-complaint output must not carry category or urgency")
        return self


class VerificationResult(BaseModel):
    """Independent, evidence-only check for a risky draft prediction."""

    model_config = ConfigDict(extra="forbid")

    complaint_supported: bool
    category_supported: bool
    urgency_supported: bool
    summary_supported: bool
    exact_evidence: list[str] = Field(default_factory=list, max_length=6)
    corrected_category: CategoryName | None = None
    corrected_urgency: UrgencyLevel | None = None
    issues: list[str] = Field(default_factory=list, max_length=12)


class PredictionPublic(BaseModel):
    id: int
    signal_id: int
    model_provider: str
    model_id: str
    model_version: str
    quantization: str | None
    prompt_version: str
    taxonomy_version: str
    is_complaint: bool | None
    complaint_type: str | None
    category: str | None
    urgency: str | None
    summary: str | None
    location_mentions: list[dict]
    evidence_spans: list[str]
    reason_codes: list[str]
    selected_as_candidate: bool
    needs_human_review: bool
    uncertainty_reasons: list[str]
    schema_valid: bool
    latency_ms: int | None
    fallback_used: bool
    fallback_reason: str | None
    error_type: str | None
