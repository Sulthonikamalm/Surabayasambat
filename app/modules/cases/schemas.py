from pydantic import BaseModel, Field

from app.domain import WorkflowStatus


class WorkflowUpdate(BaseModel):
    actor: str | None = Field(default=None, max_length=128, description="Deprecated; actor comes from user context")
    workflow_status: WorkflowStatus
    assigned_unit: str | None = Field(default=None, max_length=255)
    notes: str | None = Field(default=None, max_length=2000)
