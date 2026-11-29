"""Vercel runtime for staff login and the existing read-only dashboard."""

import json
import logging
import os
from datetime import timedelta
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.auth import install_access_boundary, token_digest, validate_origin
from app.config import PROJECT_ROOT, get_settings
from app.database import session
from app.database.models import utcnow
from app.staff import admin, install_staff_pages, router

ROOT = Path(PROJECT_ROOT)
SNAPSHOTS = json.loads((ROOT / "app/hosted_snapshots.json").read_text())
settings = get_settings()
if os.getenv("VERCEL") == "1" and not settings.database_url.startswith("postgresql+psycopg://"):
    raise RuntimeError("Configure the persistent Vercel staff database.")


class HostedLoginLimits:
    """Enforce the same login limits across Vercel instances."""

    def take(self, address: str, username: str) -> None:
        now = utcnow()
        expires = now + timedelta(minutes=15)
        counts = []
        with session.SessionLocal.begin() as db:
            db.execute(text("DELETE FROM staff_login_limits WHERE expires_at <= :now"), {"now": now})
            for scope, value, cap in (("address", address, 20), ("account", username, 5)):
                key = f"{scope}:{token_digest(value)}"
                count = db.scalar(text("""
                    INSERT INTO staff_login_limits (key, count, expires_at) VALUES (:key, 1, :expires)
                    ON CONFLICT (key) DO UPDATE
                    SET count = LEAST(staff_login_limits.count + 1, :ceiling)
                    RETURNING count
                """), {"key": key, "expires": expires, "ceiling": cap + 1})
                counts.append(count > cap)
        if any(counts):
            raise HTTPException(429, "Terlalu banyak percobaan. Coba lagi dalam 15 menit.")

    def success(self, username: str) -> None:
        with session.SessionLocal.begin() as db:
            db.execute(text("DELETE FROM staff_login_limits WHERE key = :key"),
                       {"key": f"account:{token_digest(username)}"})


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.state.login_limits = HostedLoginLimits()
install_access_boundary(app, validate_origin(settings.auth_origin))
app.include_router(router)
app.include_router(admin)
install_staff_pages(app, ROOT / "app/web/templates")
app.mount("/static", StaticFiles(directory=ROOT / "app/web/static"), name="static")


@app.get("/api/health")
def health():
    try:
        with session.SessionLocal() as db:
            db.execute(text("SELECT 1 FROM staff_accounts LIMIT 1"))
    except SQLAlchemyError as exc:
        cause = str(getattr(exc, "orig", "")).lower()
        signatures = ("tenant or user not found", "password authentication failed", "timeout",
                      "could not translate host", "permission denied", "does not exist")
        reason = next((signature for signature in signatures if signature in cause), type(exc).__name__)
        logging.getLogger(__name__).warning("Hosted staff database unavailable: %s", reason)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok", "mode": "snapshot"}


@app.get("/api/{endpoint:path}")
def snapshot(endpoint: str, page: int = 1):
    name = SNAPSHOTS.get(endpoint)
    if name is None:
        raise HTTPException(404, "Data tidak tersedia pada deployment ini.")
    if endpoint == "analytics/dashboard" and 2 <= page <= 5:
        name = f"analytics_dashboard_page_{page}.json"
    return FileResponse(ROOT / "api" / name, media_type="application/json")


@app.exception_handler(405)
async def read_only(request: Request, exc):
    return JSONResponse({"detail": "Perubahan data dashboard tersedia di server FastAPI internal."}, status_code=405)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc):
    return JSONResponse({"detail": "Periksa kembali format dan kelengkapan isian."},
                        status_code=422, headers={"Cache-Control": "no-store"})
