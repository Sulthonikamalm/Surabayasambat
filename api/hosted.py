"""Vercel runtime for staff login, snapshots, and dashboard assignments."""

import json
import logging
import mimetypes
import os
from datetime import timedelta
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.assignment_evidence import EvidenceStorage
from app.assignments import assignment_router, enrich_dashboard, snapshot_ref
from app.case_matching import flag_recurrences, matching_router
from app.auth import install_access_boundary, token_digest, validate_origin
from app.config import PROJECT_ROOT, get_settings
from app.database import session
from app.database.models import utcnow
from app.domain import UserRole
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


@lru_cache
def dashboard_pages():
    directory = ROOT / "api"
    pages = [directory / SNAPSHOTS["analytics/dashboard"]]
    for page in range(2, 6):
        path = directory / f"analytics_dashboard_page_{page}.json"
        if not path.is_file():
            break
        pages.append(path)
    return pages


@lru_cache
def snapshot_match_metadata():
    return json.loads((ROOT / "api" / "analytics_match_metadata.json").read_text())


def snapshot_findings(data):
    for item in [*data["table"]["items"], *data.get("urgent_items", []), *data.get("map_points", [])]:
        if not item.get("signal_id"):
            continue
        ref = snapshot_ref(item)
        item["assignment_ref"] = ref
        stored = snapshot_match_metadata().get(ref, {})
        item.setdefault("comment_created_at", stored.get("comment_created_at"))
        item.setdefault("location", {}).setdefault("match_type", stored.get("match_type"))
        yield item


@lru_cache
def snapshot_catalog():
    return {item["assignment_ref"]: item for path in dashboard_pages()
            for item in snapshot_findings(json.loads(path.read_text()))}


@lru_cache
def snapshot_table_count():
    return sum(len(json.loads(path.read_text())["table"]["items"]) for path in dashboard_pages())


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.state.login_limits = HostedLoginLimits()
install_access_boundary(app, validate_origin(settings.auth_origin))
app.include_router(router)
app.include_router(admin)
app.include_router(assignment_router(lambda ref: snapshot_catalog().get(ref)))
app.include_router(matching_router(lambda ref: snapshot_catalog().get(ref)))
install_staff_pages(app, ROOT / "app/web/templates")
# The Vercel runtime can lack OS MIME registry entries for WebP and SVG.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")
app.mount("/static", StaticFiles(directory=ROOT / "app/web/static"), name="static")


@lru_cache(maxsize=1)
def verify_evidence_storage():
    EvidenceStorage(hosted=True).exchange("POST", "")


@app.get("/api/health")
def health(evidence: bool = False):
    try:
        with session.SessionLocal() as db:
            db.execute(text("SELECT 1 FROM staff_accounts LIMIT 1"))
            db.execute(text("SELECT 1 FROM finding_assignments LIMIT 1"))
            db.execute(text("SELECT evidence_key FROM finding_assignment_updates LIMIT 1"))
            db.execute(text("SELECT 1 FROM case_match_links LIMIT 1"))
            db.execute(text("SELECT 1 FROM case_official_tickets LIMIT 1"))
    except SQLAlchemyError as exc:
        cause = str(getattr(exc, "orig", "")).lower()
        signatures = ("tenant or user not found", "password authentication failed", "timeout",
                      "could not translate host", "permission denied", "does not exist")
        reason = next((signature for signature in signatures if signature in cause), type(exc).__name__)
        logging.getLogger(__name__).warning("Hosted staff database unavailable: %s", reason)
        return JSONResponse({"status": "unavailable"}, status_code=503)
    if evidence:
        try:
            verify_evidence_storage()
        except HTTPException:
            return JSONResponse({"status": "unavailable", "evidence": "unavailable"}, status_code=503)
        return {"status": "ok", "mode": "snapshot", "evidence": "ready"}
    return {"status": "ok", "mode": "snapshot"}


@app.get("/api/{endpoint:path}")
def snapshot(endpoint: str, request: Request, page: int = 1):
    name = SNAPSHOTS.get(endpoint)
    if name is None:
        raise HTTPException(404, "Data tidak tersedia pada deployment ini.")
    if endpoint == "analytics/dashboard":
        paths = dashboard_pages()
        if not 1 <= page <= len(paths):
            raise HTTPException(404, "Halaman snapshot tidak tersedia.")
        data = json.loads(paths[page - 1].read_text())
        data["table"]["pages"] = len(paths)
        data["table"]["total"] = snapshot_table_count()
        for _ in snapshot_findings(data):
            pass
        with session.SessionLocal() as db:
            flag_recurrences(db, data["table"]["items"], snapshot_catalog().get)
            if request.state.staff_user.role == UserRole.OPERATOR:
                return data
            return enrich_dashboard(db, data, hosted=True)
    return FileResponse(ROOT / "api" / name, media_type="application/json")


@app.exception_handler(405)
async def read_only(request: Request, exc):
    return JSONResponse({"detail": "Perubahan data dashboard tersedia di server FastAPI internal."}, status_code=405)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc):
    return JSONResponse({"detail": "Periksa kembali format dan kelengkapan isian."},
                        status_code=422, headers={"Cache-Control": "no-store"})
