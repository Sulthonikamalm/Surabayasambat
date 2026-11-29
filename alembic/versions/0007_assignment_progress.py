"""Add the assignment progress journal."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    if sa.inspect(op.get_bind()).has_table("finding_assignment_updates"):
        return
    op.create_table(
        "finding_assignment_updates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("assignment_id", sa.String(36), sa.ForeignKey("finding_assignments.id"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("blocker", sa.Text()),
        sa.Column("result", sa.String(20)),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("staff_accounts.id"), nullable=False),
        sa.Column("actor_name", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("assignment_id", "revision"),
        sa.UniqueConstraint("assignment_id", "request_id"),
    )


def downgrade():
    op.drop_table("finding_assignment_updates")
