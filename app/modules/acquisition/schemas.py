from pydantic import BaseModel, Field, model_validator


class SourceCreate(BaseModel):
    profile_url: str | None = None
    source_key: str | None = None
    platform: str | None = None
    source_account: str | None = None
    priority_level: int = Field(3, ge=1, le=3)
    monitoring_window_days: int | None = Field(30, ge=1, le=365)
    status: str = "active"
    notes: str | None = None

    @model_validator(mode="after")
    def require_source(self):
        if not (self.profile_url or self.source_account):
            raise ValueError("profile_url atau source_account harus diisi")
        return self


class ScrapePostRequest(BaseModel):
    post_url: str
    source_account: str | None = None
    limit: int = Field(100, ge=1, le=1000)
    request_analysis: bool | None = None


class MonitoringSettingsUpdate(BaseModel):
    monitoring_enabled: bool | None = None
    monitoring_interval_minutes: int | None = Field(None, ge=5, le=10080)
    max_posts_per_source: int | None = Field(None, ge=1, le=100)
    comments_per_post: int | None = Field(None, ge=1, le=1000)
