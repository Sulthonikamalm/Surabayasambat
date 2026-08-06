from pydantic import BaseModel, Field, model_validator

from app.domain import VerificationStatus


class ReviewRequest(BaseModel):
    reviewer_id: str = Field(min_length=1, max_length=128)
    verification_status: VerificationStatus
    verified_is_complaint: bool | None = None
    verified_category: str | None = None
    verified_urgency: str | None = None
    verified_summary: str | None = Field(default=None, max_length=2000)
    verified_location: str | None = Field(default=None, max_length=512)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_confidence: float | None = Field(default=None, ge=0, le=1)
    location_provider: str | None = Field(default="human", max_length=64)
    administrative_boundary: str | None = Field(default=None, max_length=255)
    assigned_unit: str | None = Field(default=None, max_length=255)
    reason_codes: list[str] = Field(default_factory=list)
    review_duration_ms: int | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def decision_is_consistent(self):
        if self.verification_status == VerificationStatus.VERIFIED_COMPLAINT:
            if self.verified_is_complaint is not True:
                raise ValueError("Verified complaint requires verified_is_complaint=true")
            if not self.verified_category or not self.verified_urgency or not self.verified_summary:
                raise ValueError("Verified complaint requires category, urgency, and summary")
        if self.verification_status == VerificationStatus.REJECTED and self.verified_is_complaint is not False:
            raise ValueError("Rejected review requires verified_is_complaint=false")
        return self

