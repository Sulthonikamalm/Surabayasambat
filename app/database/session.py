"""Engine/session creation with explicit SQLite behavior."""

from __future__ import annotations

import os
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from app.config import Settings, get_settings


def build_engine(settings: Settings) -> Engine:
    kwargs: dict = {"pool_pre_ping": True}
    if settings.database_url.startswith("sqlite:"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    if os.getenv("VERCEL") == "1" and settings.database_url.startswith("postgresql+psycopg:"):
        kwargs.update(poolclass=NullPool, connect_args={"prepare_threshold": None, "connect_timeout": 5})
    engine = create_engine(settings.database_url, **kwargs)
    if settings.database_url.startswith("sqlite:"):
        @event.listens_for(engine, "connect")
        def set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.close()
    return engine


settings = get_settings()
engine = build_engine(settings)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def configure_database(new_settings: Settings) -> None:
    """Rebind database infrastructure before app startup (also used by tests)."""
    global settings, engine, SessionLocal
    try:
        engine.dispose()
    except NameError:
        pass
    settings = new_settings
    engine = build_engine(new_settings)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
