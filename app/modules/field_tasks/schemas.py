from __future__ import annotations

from pydantic import AnyHttpUrl, BaseModel, Field, model_validator

from app.domain import FieldVerificationResult


class CompleteFieldTaskRequest(BaseModel):
    result: FieldVerificationResult
    notes: str = Field(min_length=2, max_length=4000)
    actual_location: str | None = Field(default=None, max_length=512)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    location_source: str | None = Field(default=None, pattern="^(DEVICE|SEARCH|CANDIDATE|PIN|UNCERTAIN)$")
    location_confidence: float | None = Field(default=None, ge=0, le=1)
    evidence_url: AnyHttpUrl | None = None

    @model_validator(mode="after")
    def location_is_consistent(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Latitude and longitude must be supplied together")
        if self.result == FieldVerificationResult.CONFIRMED and not self.actual_location:
            raise ValueError("Confirmed result requires the actual location")
        if self.result == FieldVerificationResult.CONFIRMED and self.location_source == "UNCERTAIN":
            raise ValueError("Confirmed result requires a definite location source")
        if self.actual_location and not self.location_source:
            raise ValueError("A location source is required when a location is supplied")
        return self
