"""Alembic upgrade helper used by the single app lifespan and scripts."""

from __future__ import annotations

from alembic import command
from alembic.config import Config

from app.config import Settings


def upgrade_database(settings: Settings) -> None:
    config = Config(str(settings.project_root / "alembic.ini"))
    config.set_main_option("script_location", str(settings.project_root / "alembic"))
    config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
    command.upgrade(config, "head")

