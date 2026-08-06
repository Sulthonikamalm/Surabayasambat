"""Add persisted monitoring, AI batch progress, and responsible locations.

Revision ID: 0004
Revises: 0003
"""

from alembic import op
import sqlalchemy as sa


revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def _inspector():
    return sa.inspect(op.get_bind())


def _tables() -> set[str]:
    return set(_inspector().get_table_names())


def _columns(table: str) -> set[str]:
    return {item["name"] for item in _inspector().get_columns(table)}


def _indexes(table: str) -> set[str]:
    return {item["name"] for item in _inspector().get_indexes(table)}


def _add_column(table: str, column: sa.Column) -> None:
    if column.name not in _columns(table):
        op.add_column(table, column)


def _add_index(table: str, name: str, columns: list[str], *, unique: bool = False) -> None:
    if name not in _indexes(table):
        op.create_index(name, table, columns, unique=unique)


def upgrade() -> None:
    additions = (
        sa.Column("billable_request_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost", sa.Float(), nullable=False, server_default="0"),
        sa.Column("current_stage", sa.String(64)),
        sa.Column("progress_message", sa.Text()),
        sa.Column("source_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("queue_total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("queue_processed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("comment_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("baseline_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("stop_requested", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
    )
    for column in additions:
        _add_column("ingestion_runs", column)
    _add_index("ingestion_runs", "ix_ingestion_runs_current_stage", ["current_stage"])
    _add_index("ingestion_runs", "ix_ingestion_runs_stop_requested", ["stop_requested"])

    if "system_state" not in _tables():
        op.create_table(
            "system_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("ai_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("monitoring_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("monitoring_interval_minutes", sa.Integer(), nullable=False, server_default="120"),
            sa.Column("max_posts_per_source", sa.Integer(), nullable=False, server_default="10"),
            sa.Column("comments_per_post", sa.Integer(), nullable=False, server_default="100"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    _add_index("system_state", "ix_system_state_ai_enabled", ["ai_enabled"])
    _add_index("system_state", "ix_system_state_monitoring_enabled", ["monitoring_enabled"])

    if "analysis_runs" not in _tables():
        op.create_table(
            "analysis_runs",
            sa.Column("id", sa.String(64), primary_key=True),
            sa.Column("status", sa.String(32), nullable=False),
            sa.Column("requested_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("succeeded_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("fallback_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("current_signal_id", sa.Integer()),
            sa.Column("error_message", sa.Text()),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name in ("status", "current_signal_id", "started_at"):
        _add_index("analysis_runs", f"ix_analysis_runs_{name}", [name])

    # SQLite cannot add a foreign key without recreating this large table. The
    # application relationship is enforced for fresh databases; migrated rows
    # receive the nullable reference plus an index without a destructive copy.
    _add_column("raw_signals", sa.Column("analysis_run_id", sa.String(64)))
    _add_index("raw_signals", "ix_raw_signals_analysis_run_id", ["analysis_run_id"])

    if "prediction_locations" not in _tables():
        op.create_table(
            "prediction_locations",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("prediction_id", sa.Integer(), sa.ForeignKey("model_predictions.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("raw_location_text", sa.String(512)),
            sa.Column("normalized_location_text", sa.String(512)),
            sa.Column("display_name", sa.String(1024)),
            sa.Column("status", sa.String(32), nullable=False, server_default="NOT_FOUND"),
            sa.Column("latitude", sa.Float()),
            sa.Column("longitude", sa.Float()),
            sa.Column("confidence", sa.Float()),
            sa.Column("provider", sa.String(64)),
            sa.Column("match_type", sa.String(64)),
            sa.Column("administrative_boundary", sa.String(255)),
            sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name in ("prediction_id", "normalized_location_text", "status", "provider"):
        _add_index("prediction_locations", f"ix_prediction_locations_{name}", [name], unique=(name == "prediction_id"))

    if "acquisition_queue" not in _tables():
        op.create_table(
            "acquisition_queue",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("run_id", sa.String(64), sa.ForeignKey("ingestion_runs.id", ondelete="CASCADE"), nullable=False),
            sa.Column("post_id", sa.Integer(), sa.ForeignKey("acquisition_posts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("reason", sa.String(64), nullable=False),
            sa.Column("status", sa.String(32), nullable=False, server_default="PENDING"),
            sa.Column("observed_comment_count", sa.Integer()),
            sa.Column("new_comments", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("baseline_comments", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duplicate_comments", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_message", sa.Text()),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True)),
            sa.Column("finished_at", sa.DateTime(timezone=True)),
            sa.UniqueConstraint("run_id", "post_id", name="uq_acquisition_queue_run_post"),
        )
    for name in ("run_id", "post_id", "reason", "status", "created_at"):
        _add_index("acquisition_queue", f"ix_acquisition_queue_{name}", [name])

    if "external_request_logs" not in _tables():
        op.create_table(
            "external_request_logs",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("run_id", sa.String(64), sa.ForeignKey("ingestion_runs.id", ondelete="SET NULL")),
            sa.Column("method", sa.String(32), nullable=False),
            sa.Column("target", sa.String(1024)),
            sa.Column("token_index", sa.Integer()),
            sa.Column("status_code", sa.Integer()),
            sa.Column("api_status", sa.String(64), nullable=False),
            sa.Column("result_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("estimated_cost", sa.Float(), nullable=False, server_default="0"),
            sa.Column("error_type", sa.String(128)),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
    for name in ("run_id", "method", "api_status", "created_at"):
        _add_index("external_request_logs", f"ix_external_request_logs_{name}", [name])


def downgrade() -> None:
    for table in ("external_request_logs", "acquisition_queue", "prediction_locations"):
        if table in _tables():
            op.drop_table(table)
    if "analysis_run_id" in _columns("raw_signals"):
        index = "ix_raw_signals_analysis_run_id"
        if index in _indexes("raw_signals"):
            op.drop_index(index, table_name="raw_signals")
        op.drop_column("raw_signals", "analysis_run_id")
    for table in ("analysis_runs", "system_state"):
        if table in _tables():
            op.drop_table(table)
    for index in ("ix_ingestion_runs_stop_requested", "ix_ingestion_runs_current_stage"):
        if index in _indexes("ingestion_runs"):
            op.drop_index(index, table_name="ingestion_runs")
    for name in (
        "updated_at", "stop_requested", "failed_count", "baseline_count", "comment_count",
        "queue_processed", "queue_total", "source_processed", "source_total", "progress_message",
        "current_stage", "estimated_cost", "billable_request_count",
    ):
        if name in _columns("ingestion_runs"):
            op.drop_column("ingestion_runs", name)
