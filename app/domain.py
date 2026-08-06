"""Shared lifecycle values and transition rules."""

from __future__ import annotations

from enum import StrEnum


class AnalysisStatus(StrEnum):
    NOT_REQUESTED = "NOT_REQUESTED"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class VerificationStatus(StrEnum):
    UNREVIEWED = "UNREVIEWED"
    UNDER_REVIEW = "UNDER_REVIEW"
    VERIFIED_COMPLAINT = "VERIFIED_COMPLAINT"
    REJECTED = "REJECTED"
    NEEDS_MORE_INFORMATION = "NEEDS_MORE_INFORMATION"


class WorkflowStatus(StrEnum):
    UNASSIGNED = "UNASSIGNED"
    ASSIGNED = "ASSIGNED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    RESOLVED = "RESOLVED"
    CLOSED = "CLOSED"


class UserRole(StrEnum):
    OPERATOR = "OPERATOR"
    FIELD_OFFICER = "FIELD_OFFICER"
    SUPERVISOR = "SUPERVISOR"
    ADMIN = "ADMIN"
    RESEARCHER = "RESEARCHER"


class DeskReviewDecision(StrEnum):
    NEW = "NEW"
    SENT_FOR_FIELD_CHECK = "SENT_FOR_FIELD_CHECK"
    NOT_RELEVANT = "NOT_RELEVANT"
    NEEDS_INFORMATION = "NEEDS_INFORMATION"
    MONITORING = "MONITORING"
    MERGED = "MERGED"
    DESK_VERIFIED = "DESK_VERIFIED"


class FieldTaskStatus(StrEnum):
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class FieldVerificationResult(StrEnum):
    CONFIRMED = "CONFIRMED"
    NOT_FOUND = "NOT_FOUND"
    INCONCLUSIVE = "INCONCLUSIVE"
    WRONG_LOCATION = "WRONG_LOCATION"


WORKFLOW_TRANSITIONS: dict[WorkflowStatus, set[WorkflowStatus]] = {
    WorkflowStatus.UNASSIGNED: {WorkflowStatus.ASSIGNED},
    WorkflowStatus.ASSIGNED: {WorkflowStatus.UNASSIGNED, WorkflowStatus.ACKNOWLEDGED},
    WorkflowStatus.ACKNOWLEDGED: {WorkflowStatus.IN_PROGRESS, WorkflowStatus.ASSIGNED},
    WorkflowStatus.IN_PROGRESS: {WorkflowStatus.RESOLVED, WorkflowStatus.ACKNOWLEDGED},
    WorkflowStatus.RESOLVED: {WorkflowStatus.IN_PROGRESS, WorkflowStatus.CLOSED},
    WorkflowStatus.CLOSED: {WorkflowStatus.IN_PROGRESS},
}


def validate_workflow_transition(current: str, target: str) -> None:
    current_value = WorkflowStatus(current)
    target_value = WorkflowStatus(target)
    if current_value == target_value:
        return
    if target_value not in WORKFLOW_TRANSITIONS[current_value]:
        raise ValueError(f"Invalid workflow transition: {current_value} -> {target_value}")
