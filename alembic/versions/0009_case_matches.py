"""Persist finding links, recurrence decisions and official ticket numbers."""
from alembic import op

from app.database.models import CaseMatchLink, CaseOfficialTicket

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    for model in (CaseMatchLink, CaseOfficialTicket):
        model.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    op.drop_table("case_official_tickets")
    op.drop_table("case_match_links")
