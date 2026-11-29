"""Persist staff accounts and sessions."""

from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    # Revision 0001 creates current metadata when bootstrapping an empty database.
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    if "staff_accounts" not in tables:
        op.create_table(
            "staff_accounts",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("username", sa.String(64), unique=True, nullable=False),
            sa.Column("name", sa.String(128), nullable=False),
            sa.Column("role", sa.String(32), nullable=False),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("active", sa.Boolean(), nullable=False),
            sa.Column("must_change_password", sa.Boolean(), nullable=False),
        )
    if "staff_sessions" not in tables:
        op.create_table(
            "staff_sessions",
            sa.Column("token_hash", sa.String(64), primary_key=True),
            sa.Column("account_id", sa.String(36), sa.ForeignKey("staff_accounts.id", ondelete="CASCADE"), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_staff_sessions_account_id", "staff_sessions", ["account_id"])
        op.create_index("ix_staff_sessions_expires_at", "staff_sessions", ["expires_at"])


def downgrade():
    op.drop_table("staff_sessions")
    op.drop_table("staff_accounts")
