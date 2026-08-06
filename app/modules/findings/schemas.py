from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, model_validator

from app.domain import DeskReviewDecision


class DeskReviewRequest(BaseModel):
    action: DeskReviewDecision
    corrected_category: str | None = Field(default=None, max_length=128)
    corrected_urgency: str | None = Field(default=None, max_length=32)
    corrected_summary: str | None = Field(default=None, max_length=2000)
    corrected_location: str | None = Field(default=None, max_length=512)
    reason: str | None = Field(default=None, max_length=2000)
    merged_into_finding_id: int | None = Field(default=None, ge=1)
    review_duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)

    @model_validator(mode="after")
    def valid_decision(self):
        if self.action == DeskReviewDecision.NEW:
            raise ValueError("NEW is not a review action")
        if self.action in {
            DeskReviewDecision.NOT_RELEVANT,
            DeskReviewDecision.NEEDS_INFORMATION,
            DeskReviewDecision.MONITORING,
        } and not (self.reason or "").strip():
            raise ValueError("This decision requires a reason")
        if self.action == DeskReviewDecision.MERGED and not self.merged_into_finding_id:
            raise ValueError("Merged decision requires a target finding")
        if self.action == DeskReviewDecision.DESK_VERIFIED:
            if not all((self.corrected_category, self.corrected_urgency, self.corrected_summary, self.reason)):
                raise ValueError("Administrative verification requires category, urgency, summary, and evidence reason")
        return self


class FieldAssignmentRequest(BaseModel):
    assigned_to: str | None = Field(default=None, max_length=128)
    assigned_team: str | None = Field(default=None, max_length=255)
    assigned_unit: str = Field(min_length=2, max_length=255)
    priority: str = Field(default="MEDIUM", pattern="^(LOW|MEDIUM|HIGH|CRITICAL)$")
    instructions: str | None = Field(default=None, max_length=2000)
    due_at: datetime | None = None

    @model_validator(mode="after")
    def assignee_is_present(self):
        if not (self.assigned_to or self.assigned_team):
            raise ValueError("An officer or team must be assigned")
        return self
