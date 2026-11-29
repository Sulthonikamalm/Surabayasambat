"""Keep evidence, review decisions, and action handoffs in the assignment journal."""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TABLE = "finding_assignment_updates"


def upgrade():
    existing = {column["name"] for column in sa.inspect(op.get_bind()).get_columns(TABLE)}
    if "phase" in existing:
        return
    with op.batch_alter_table(TABLE) as batch:
        batch.add_column(sa.Column("phase", sa.String(10)))
        batch.add_column(sa.Column("evidence_key", sa.String(36)))
        batch.add_column(sa.Column("request_signature", sa.String(64)))
        batch.add_column(sa.Column("action_assignee_id", sa.String(36)))
        batch.create_foreign_key("fk_assignment_action_assignee", "staff_accounts", ["action_assignee_id"], ["id"])
        batch.add_column(sa.Column("action_assignee_name", sa.String(128)))
        batch.add_column(sa.Column("action_due_at", sa.DateTime(timezone=True)))
        batch.add_column(sa.Column("action_instructions", sa.Text()))
        batch.create_index("ix_finding_assignment_updates_action_assignee_id", ["action_assignee_id"])


def downgrade():
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_index("ix_finding_assignment_updates_action_assignee_id")
        batch.drop_constraint("fk_assignment_action_assignee", type_="foreignkey")
        for name in ("phase", "evidence_key", "request_signature", "action_assignee_id", "action_assignee_name",
                     "action_due_at", "action_instructions"):
            batch.drop_column(name)
