"""Persist assignments from the analysis dashboard."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    # Revision 0001 already builds current metadata for a fresh database.
    if sa.inspect(op.get_bind()).has_table("finding_assignments"):
        return
    op.create_table(
        "finding_assignments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("finding_ref", sa.String(80), nullable=False, unique=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("assignee_id", sa.String(36), sa.ForeignKey("staff_accounts.id"), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("staff_accounts.id"), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=False),
        sa.Column("location_hint", sa.String(512)),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("context_json", sa.Text(), nullable=False),
    )
    op.create_index("ix_finding_assignments_assignee_id", "finding_assignments", ["assignee_id"])


def downgrade():
    op.drop_table("finding_assignments")
