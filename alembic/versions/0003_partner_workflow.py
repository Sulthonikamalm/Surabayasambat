"""Add partner desk review and field verification workflow.

Revision ID: 0003
Revises: 0002
"""

from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    return {item["name"] for item in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    tables = _tables()
    if "desk_reviews" not in tables:
        op.create_table(
            "desk_reviews",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("prediction_id", sa.Integer(), sa.ForeignKey("model_predictions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reviewer_id", sa.String(128), nullable=False),
            sa.Column("reviewer_name", sa.String(255), nullable=False),
            sa.Column("reviewer_role", sa.String(32), nullable=False),
            sa.Column("decision", sa.String(40), nullable=False, server_default="NEW"),
            sa.Column("corrected_category", sa.String(128)),
            sa.Column("corrected_urgency", sa.String(32)),
            sa.Column("corrected_summary", sa.Text()),
            sa.Column("corrected_location", sa.String(512)),
            sa.Column("reason", sa.Text()),
            sa.Column("merged_into_prediction_id", sa.Integer(), sa.ForeignKey("model_predictions.id", ondelete="RESTRICT")),
            sa.Column("review_duration_ms", sa.Integer()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("prediction_id"),
        )
        for name in ("prediction_id", "reviewer_id", "reviewer_role", "decision", "corrected_category", "corrected_urgency", "merged_into_prediction_id", "created_at"):
            op.create_index(f"ix_desk_reviews_{name}", "desk_reviews", [name])

    tables = _tables()
    if "field_verifications" not in tables:
        op.create_table(
            "field_verifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("prediction_id", sa.Integer(), sa.ForeignKey("model_predictions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("desk_review_id", sa.Integer(), sa.ForeignKey("desk_reviews.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("case_id", sa.Integer(), sa.ForeignKey("complaint_cases.id", ondelete="SET NULL")),
            sa.Column("assigned_to", sa.String(128)),
            sa.Column("assigned_team", sa.String(255)),
            sa.Column("assigned_by", sa.String(128), nullable=False),
            sa.Column("assigned_unit", sa.String(255), nullable=False),
            sa.Column("priority", sa.String(16), nullable=False, server_default="MEDIUM"),
            sa.Column("instructions", sa.Text()),
            sa.Column("due_at", sa.DateTime(timezone=True)),
            sa.Column("status", sa.String(32), nullable=False, server_default="ASSIGNED"),
            sa.Column("started_at", sa.DateTime(timezone=True)),
            sa.Column("started_by", sa.String(128)),
            sa.Column("result", sa.String(32)),
            sa.Column("actual_location", sa.String(512)),
            sa.Column("latitude", sa.Float()),
            sa.Column("longitude", sa.Float()),
            sa.Column("location_source", sa.String(32)),
            sa.Column("location_confidence", sa.Float()),
            sa.Column("notes", sa.Text()),
            sa.Column("evidence_url", sa.String(1024)),
            sa.Column("completed_at", sa.DateTime(timezone=True)),
            sa.Column("completed_by", sa.String(128)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("prediction_id"),
            sa.UniqueConstraint("case_id"),
        )
        for name in ("prediction_id", "desk_review_id", "case_id", "assigned_to", "assigned_team", "assigned_by", "assigned_unit", "priority", "due_at", "status", "started_by", "result", "completed_at", "completed_by", "created_at"):
            op.create_index(f"ix_field_verifications_{name}", "field_verifications", [name])

    tables = _tables()
    if "finding_events" not in tables:
        op.create_table(
            "finding_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("prediction_id", sa.Integer(), sa.ForeignKey("model_predictions.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.String(128), nullable=False),
            sa.Column("actor_name", sa.String(255), nullable=False),
            sa.Column("actor_role", sa.String(32), nullable=False),
            sa.Column("event_type", sa.String(64), nullable=False),
            sa.Column("description", sa.Text(), nullable=False),
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        for name in ("prediction_id", "actor_id", "actor_role", "event_type", "created_at"):
            op.create_index(f"ix_finding_events_{name}", "finding_events", [name])

    case_columns = _columns("complaint_cases")
    with op.batch_alter_table("complaint_cases") as batch:
        if "verification_method" not in case_columns:
            batch.add_column(sa.Column("verification_method", sa.String(32), nullable=False, server_default="FIELD"))
            batch.create_index("ix_complaint_cases_verification_method", ["verification_method"])
        if "verified_by" not in case_columns:
            batch.add_column(sa.Column("verified_by", sa.String(128)))
            batch.create_index("ix_complaint_cases_verified_by", ["verified_by"])
        if "verified_at" not in case_columns:
            batch.add_column(sa.Column("verified_at", sa.DateTime(timezone=True)))
            batch.create_index("ix_complaint_cases_verified_at", ["verified_at"])


def downgrade() -> None:
    case_columns = _columns("complaint_cases")
    with op.batch_alter_table("complaint_cases") as batch:
        for name in ("verified_at", "verified_by", "verification_method"):
            if name in case_columns:
                batch.drop_index(f"ix_complaint_cases_{name}")
                batch.drop_column(name)
    for table in ("finding_events", "field_verifications", "desk_reviews"):
        if table in _tables():
            op.drop_table(table)
