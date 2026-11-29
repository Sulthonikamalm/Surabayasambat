"""Persistence models separated by data lifecycle, never by dashboard view."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.domain import (
    AnalysisStatus,
    DeskReviewDecision,
    FieldTaskStatus,
    VerificationStatus,
    WorkflowStatus,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AcquisitionSource(Base):
    __tablename__ = "acquisition_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    source_account: Mapped[str] = mapped_column(String(255))
    source_account_hash: Mapped[str] = mapped_column(String(64), index=True)
    priority_level: Mapped[int] = mapped_column(Integer, default=3)
    monitoring_window_days: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AcquisitionPost(Base):
    __tablename__ = "acquisition_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(32), default="instagram", index=True)
    post_url: Mapped[str | None] = mapped_column(String(1024))
    post_shortcode: Mapped[str | None] = mapped_column(String(128), index=True)
    source_keys_json: Mapped[str] = mapped_column(Text, default="[]")
    caption_raw: Mapped[str | None] = mapped_column(Text)
    post_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    comment_count_last_seen: Mapped[int | None] = mapped_column(Integer)
    relevance_label: Mapped[str | None] = mapped_column(String(16), index=True)
    relevance_score: Mapped[int | None] = mapped_column(Integer)
    relevance_reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    raw_payload_json: Mapped[str | None] = mapped_column(Text)


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trigger: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), index=True)
    source: Mapped[str] = mapped_column(String(64))
    discovered_count: Mapped[int] = mapped_column(Integer, default=0)
    inserted_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    api_token_index: Mapped[int | None] = mapped_column(Integer)
    external_request_count: Mapped[int] = mapped_column(Integer, default=0)
    billable_success: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    billable_request_count: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost: Mapped[float] = mapped_column(Float, default=0.0)
    current_stage: Mapped[str | None] = mapped_column(String(64), index=True)
    progress_message: Mapped[str | None] = mapped_column(Text)
    source_total: Mapped[int] = mapped_column(Integer, default=0)
    source_processed: Mapped[int] = mapped_column(Integer, default=0)
    queue_total: Mapped[int] = mapped_column(Integer, default=0)
    queue_processed: Mapped[int] = mapped_column(Integer, default=0)
    comment_count: Mapped[int] = mapped_column(Integer, default=0)
    baseline_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    stop_requested: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    error_type: Mapped[str | None] = mapped_column(String(128))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class RawSignal(Base):
    __tablename__ = "raw_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    signal_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    platform: Mapped[str] = mapped_column(String(32), index=True)
    source_account: Mapped[str | None] = mapped_column(String(255))
    source_account_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    post_id: Mapped[str | None] = mapped_column(String(128), index=True)
    post_url: Mapped[str | None] = mapped_column(String(1024))
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    comment_created_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    discovered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scraped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_baseline: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    ingestion_run_id: Mapped[str | None] = mapped_column(String(64), index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(
        ForeignKey("analysis_runs.id", ondelete="SET NULL"), index=True
    )
    provenance_json: Mapped[str] = mapped_column(Text, default="{}")
    analysis_status: Mapped[str] = mapped_column(String(32), default=AnalysisStatus.NOT_REQUESTED, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_raw_signals_pending", "analysis_status", "created_at"),)


class ModelPrediction(Base):
    __tablename__ = "model_predictions"

    id: Mapped[int] = mapped_column(primary_key=True)
    inference_key: Mapped[str] = mapped_column(String(96), unique=True, index=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("raw_signals.id", ondelete="CASCADE"), index=True)
    model_provider: Mapped[str] = mapped_column(String(64), index=True)
    model_id: Mapped[str] = mapped_column(String(255))
    model_version: Mapped[str] = mapped_column(String(128))
    quantization: Mapped[str | None] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(128), index=True)
    taxonomy_version: Mapped[str] = mapped_column(String(128), index=True)
    is_complaint: Mapped[bool | None] = mapped_column(Boolean, index=True)
    complaint_type: Mapped[str | None] = mapped_column(String(128))
    category: Mapped[str | None] = mapped_column(String(128), index=True)
    urgency: Mapped[str | None] = mapped_column(String(32), index=True)
    summary: Mapped[str | None] = mapped_column(Text)
    location_mentions_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_spans_json: Mapped[str] = mapped_column(Text, default="[]")
    reason_codes_json: Mapped[str] = mapped_column(Text, default="[]")
    selected_as_candidate: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    uncertainty_reasons_json: Mapped[str] = mapped_column(Text, default="[]")
    schema_valid: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    fallback_reason: Mapped[str | None] = mapped_column(String(255))
    error_type: Mapped[str | None] = mapped_column(String(128))
    raw_response: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class SystemState(Base):
    """Persisted singleton switches for the one-process local application."""

    __tablename__ = "system_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    ai_enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    monitoring_enabled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    monitoring_interval_minutes: Mapped[int] = mapped_column(Integer, default=120)
    max_posts_per_source: Mapped[int] = mapped_column(Integer, default=10)
    comments_per_post: Mapped[int] = mapped_column(Integer, default=100)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AnalysisRun(Base):
    __tablename__ = "analysis_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32), index=True)
    requested_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, default=0)
    succeeded_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    fallback_count: Mapped[int] = mapped_column(Integer, default=0)
    current_signal_id: Mapped[int | None] = mapped_column(Integer, index=True)
    error_message: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class PredictionLocation(Base):
    """Coordinates produced by the geospatial module, never by the AI provider."""

    __tablename__ = "prediction_locations"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("model_predictions.id", ondelete="CASCADE"), unique=True, index=True
    )
    raw_location_text: Mapped[str | None] = mapped_column(String(512))
    normalized_location_text: Mapped[str | None] = mapped_column(String(512), index=True)
    display_name: Mapped[str | None] = mapped_column(String(1024))
    status: Mapped[str] = mapped_column(String(32), default="NOT_FOUND", index=True)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    provider: Mapped[str | None] = mapped_column(String(64), index=True)
    match_type: Mapped[str | None] = mapped_column(String(64))
    administrative_boundary: Mapped[str | None] = mapped_column(String(255))
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AcquisitionQueue(Base):
    __tablename__ = "acquisition_queue"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("ingestion_runs.id", ondelete="CASCADE"), index=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("acquisition_posts.id", ondelete="CASCADE"), index=True)
    reason: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    observed_comment_count: Mapped[int | None] = mapped_column(Integer)
    new_comments: Mapped[int] = mapped_column(Integer, default=0)
    baseline_comments: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_comments: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("run_id", "post_id", name="uq_acquisition_queue_run_post"),)


class ExternalRequestLog(Base):
    __tablename__ = "external_request_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[str | None] = mapped_column(
        ForeignKey("ingestion_runs.id", ondelete="SET NULL"), index=True
    )
    method: Mapped[str] = mapped_column(String(32), index=True)
    target: Mapped[str | None] = mapped_column(String(1024))
    token_index: Mapped[int | None] = mapped_column(Integer)
    status_code: Mapped[int | None] = mapped_column(Integer)
    api_status: Mapped[str] = mapped_column(String(64), index=True)
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    estimated_cost: Mapped[float] = mapped_column(Float, default=0.0)
    error_type: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ComplaintCase(Base):
    __tablename__ = "complaint_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    signal_id: Mapped[int] = mapped_column(ForeignKey("raw_signals.id", ondelete="RESTRICT"), index=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("model_predictions.id", ondelete="RESTRICT"), unique=True, index=True)
    verification_status: Mapped[str] = mapped_column(String(40), default=VerificationStatus.UNREVIEWED, index=True)
    verified_is_complaint: Mapped[bool | None] = mapped_column(Boolean)
    verified_category: Mapped[str | None] = mapped_column(String(128), index=True)
    verified_urgency: Mapped[str | None] = mapped_column(String(32), index=True)
    verified_summary: Mapped[str | None] = mapped_column(Text)
    verified_location: Mapped[str | None] = mapped_column(String(512))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_confidence: Mapped[float | None] = mapped_column(Float)
    location_provider: Mapped[str | None] = mapped_column(String(64))
    administrative_boundary: Mapped[str | None] = mapped_column(String(255))
    assigned_unit: Mapped[str | None] = mapped_column(String(255), index=True)
    workflow_status: Mapped[str] = mapped_column(String(32), default=WorkflowStatus.UNASSIGNED, index=True)
    duplicate_cluster_id: Mapped[str | None] = mapped_column(String(64), index=True)
    verification_method: Mapped[str] = mapped_column(String(32), default="FIELD", index=True)
    verified_by: Mapped[str | None] = mapped_column(String(128), index=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class HumanReview(Base):
    __tablename__ = "human_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(ForeignKey("model_predictions.id", ondelete="RESTRICT"), index=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("complaint_cases.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[str] = mapped_column(String(128), index=True)
    previous_values_json: Mapped[str] = mapped_column(Text)
    corrected_values_json: Mapped[str] = mapped_column(Text)
    reason_codes_json: Mapped[str] = mapped_column(Text, default="[]")
    review_duration_ms: Mapped[int | None] = mapped_column(Integer)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class DeskReview(Base):
    """Operator decision before any claim of field truth."""

    __tablename__ = "desk_reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("model_predictions.id", ondelete="RESTRICT"), unique=True, index=True
    )
    reviewer_id: Mapped[str] = mapped_column(String(128), index=True)
    reviewer_name: Mapped[str] = mapped_column(String(255))
    reviewer_role: Mapped[str] = mapped_column(String(32), index=True)
    decision: Mapped[str] = mapped_column(String(40), default=DeskReviewDecision.NEW, index=True)
    corrected_category: Mapped[str | None] = mapped_column(String(128), index=True)
    corrected_urgency: Mapped[str | None] = mapped_column(String(32), index=True)
    corrected_summary: Mapped[str | None] = mapped_column(Text)
    corrected_location: Mapped[str | None] = mapped_column(String(512))
    reason: Mapped[str | None] = mapped_column(Text)
    merged_into_prediction_id: Mapped[int | None] = mapped_column(
        ForeignKey("model_predictions.id", ondelete="RESTRICT"), index=True
    )
    review_duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FieldVerification(Base):
    """Assignment, execution, and result of one field check."""

    __tablename__ = "field_verifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("model_predictions.id", ondelete="RESTRICT"), unique=True, index=True
    )
    desk_review_id: Mapped[int] = mapped_column(ForeignKey("desk_reviews.id", ondelete="RESTRICT"), index=True)
    case_id: Mapped[int | None] = mapped_column(
        ForeignKey("complaint_cases.id", ondelete="SET NULL"), unique=True, index=True
    )
    assigned_to: Mapped[str | None] = mapped_column(String(128), index=True)
    assigned_team: Mapped[str | None] = mapped_column(String(255), index=True)
    assigned_by: Mapped[str] = mapped_column(String(128), index=True)
    assigned_unit: Mapped[str] = mapped_column(String(255), index=True)
    priority: Mapped[str] = mapped_column(String(16), default="MEDIUM", index=True)
    instructions: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(32), default=FieldTaskStatus.ASSIGNED, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_by: Mapped[str | None] = mapped_column(String(128), index=True)
    result: Mapped[str | None] = mapped_column(String(32), index=True)
    actual_location: Mapped[str | None] = mapped_column(String(512))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    location_source: Mapped[str | None] = mapped_column(String(32))
    location_confidence: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)
    evidence_url: Mapped[str | None] = mapped_column(String(1024))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    completed_by: Mapped[str | None] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class FindingEvent(Base):
    """Partner-readable audit trail before and around case creation."""

    __tablename__ = "finding_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    prediction_id: Mapped[int] = mapped_column(
        ForeignKey("model_predictions.id", ondelete="CASCADE"), index=True
    )
    actor_id: Mapped[str] = mapped_column(String(128), index=True)
    actor_name: Mapped[str] = mapped_column(String(255))
    actor_role: Mapped[str] = mapped_column(String(32), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    description: Mapped[str] = mapped_column(Text)
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class CaseEvent(Base):
    __tablename__ = "case_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    case_id: Mapped[int] = mapped_column(ForeignKey("complaint_cases.id", ondelete="CASCADE"), index=True)
    actor: Mapped[str] = mapped_column(String(128), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    old_state: Mapped[str | None] = mapped_column(Text)
    new_state: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ModelHealthEvent(Base):
    __tablename__ = "model_health_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), index=True)
    model_id: Mapped[str] = mapped_column(String(255), index=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error_type: Mapped[str | None] = mapped_column(String(128), index=True)
    fallback_triggered: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    details_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class StaffAccount(Base):
    __tablename__ = "staff_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(String(32))
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=True)


class StaffSession(Base):
    __tablename__ = "staff_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class FindingAssignment(Base):
    __tablename__ = "finding_assignments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    finding_ref: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(20))
    assignee_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id"), index=True)
    created_by: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id"))
    instructions: Mapped[str] = mapped_column(Text)
    location_hint: Mapped[str | None] = mapped_column(String(512))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    context_json: Mapped[str] = mapped_column(Text)


class FindingAssignmentUpdate(Base):
    __tablename__ = "finding_assignment_updates"
    __table_args__ = (
        UniqueConstraint("assignment_id", "revision"),
        UniqueConstraint("assignment_id", "request_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    assignment_id: Mapped[str] = mapped_column(ForeignKey("finding_assignments.id"), nullable=False)
    revision: Mapped[int] = mapped_column(Integer)
    request_id: Mapped[str] = mapped_column(String(36))
    action: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text)
    blocker: Mapped[str | None] = mapped_column(Text)
    result: Mapped[str | None] = mapped_column(String(20))
    actor_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id"))
    actor_name: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    phase: Mapped[str | None] = mapped_column(String(10))
    evidence_key: Mapped[str | None] = mapped_column(String(36))
    request_signature: Mapped[str | None] = mapped_column(String(64))
    action_assignee_id: Mapped[str | None] = mapped_column(ForeignKey("staff_accounts.id", name="fk_assignment_action_assignee"), index=True)
    action_assignee_name: Mapped[str | None] = mapped_column(String(128))
    action_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    action_instructions: Mapped[str | None] = mapped_column(Text)


class CaseMatchLink(Base):
    __tablename__ = "case_match_links"
    __table_args__ = (UniqueConstraint("finding_ref", "case_ref", "kind"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    finding_ref: Mapped[str] = mapped_column(String(80))
    case_ref: Mapped[str] = mapped_column(String(80), index=True)
    kind: Mapped[str] = mapped_column(String(16))
    decision: Mapped[str] = mapped_column(String(16))
    assignment_ref: Mapped[str | None] = mapped_column(String(80), unique=True)
    note: Mapped[str | None] = mapped_column(Text)
    comment_json: Mapped[str] = mapped_column(Text)
    actor_name: Mapped[str] = mapped_column(String(128))
    actor_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CaseOfficialTicket(Base):
    __tablename__ = "case_official_tickets"

    case_ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    number: Mapped[str] = mapped_column(String(128))
    actor_id: Mapped[str] = mapped_column(ForeignKey("staff_accounts.id"))
    actor_name: Mapped[str] = mapped_column(String(128))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
