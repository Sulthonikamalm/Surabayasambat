"""Add final-candidate selection, prediction-linked review, and usage audit.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _columns(table: str) -> dict[str, dict]:
    return {item["name"]: item for item in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    ingestion = _columns("ingestion_runs")
    with op.batch_alter_table("ingestion_runs") as batch:
        if "api_token_index" not in ingestion:
            batch.add_column(sa.Column("api_token_index", sa.Integer(), nullable=True))
        if "external_request_count" not in ingestion:
            batch.add_column(sa.Column("external_request_count", sa.Integer(), nullable=False, server_default="0"))
        if "billable_success" not in ingestion:
            batch.add_column(sa.Column("billable_success", sa.Boolean(), nullable=False, server_default=sa.false()))
            batch.create_index("ix_ingestion_runs_billable_success", ["billable_success"])

    predictions = _columns("model_predictions")
    if "selected_as_candidate" not in predictions:
        with op.batch_alter_table("model_predictions") as batch:
            batch.add_column(sa.Column("selected_as_candidate", sa.Boolean(), nullable=False, server_default=sa.false()))
            batch.create_index("ix_model_predictions_selected_as_candidate", ["selected_as_candidate"])

    reviews = _columns("human_reviews")
    with op.batch_alter_table("human_reviews") as batch:
        if "prediction_id" not in reviews:
            batch.add_column(sa.Column("prediction_id", sa.Integer(), nullable=True))
            batch.create_foreign_key("fk_human_reviews_prediction_id", "model_predictions", ["prediction_id"], ["id"], ondelete="RESTRICT")
            batch.create_index("ix_human_reviews_prediction_id", ["prediction_id"])
        if not reviews["case_id"]["nullable"]:
            batch.alter_column("case_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # Downgrade is intentionally explicit; it may lose rejected-review linkage.
    reviews = _columns("human_reviews")
    if "prediction_id" in reviews:
        with op.batch_alter_table("human_reviews") as batch:
            batch.drop_index("ix_human_reviews_prediction_id")
            batch.drop_constraint("fk_human_reviews_prediction_id", type_="foreignkey")
            batch.drop_column("prediction_id")
    predictions = _columns("model_predictions")
    if "selected_as_candidate" in predictions:
        with op.batch_alter_table("model_predictions") as batch:
            batch.drop_index("ix_model_predictions_selected_as_candidate")
            batch.drop_column("selected_as_candidate")
    ingestion = _columns("ingestion_runs")
    with op.batch_alter_table("ingestion_runs") as batch:
        if "billable_success" in ingestion:
            batch.drop_index("ix_ingestion_runs_billable_success")
            batch.drop_column("billable_success")
        if "external_request_count" in ingestion:
            batch.drop_column("external_request_count")
        if "api_token_index" in ingestion:
            batch.drop_column("api_token_index")
