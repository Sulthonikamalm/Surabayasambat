"""Vercel runtime for staff login, interactive demo simulation, and dashboard assignments."""

import json
import logging
import mimetypes
import os
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.assignment_evidence import EvidenceStorage
from app.assignments import assignment_router, enrich_dashboard, snapshot_ref
from app.auth import install_access_boundary, require_roles, token_digest, validate_origin
from app.case_matching import flag_recurrences, matching_router
from app.config import PROJECT_ROOT, get_settings
from app.database import session
from app.database.models import utcnow
from app.domain import UserRole
from app.hosted_demo import (
    acquisition_comments_payload,
    acquisition_posts_payload,
    acquisition_runs_payload,
    acquisition_status_payload,
    acquisition_usage_payload,
    add_demo_source,
    ai_status_payload,
    analysis_audit_payload,
    analysis_progress_payload,
    build_dynamic_dashboard,
    delete_demo_source,
    effective_sources,
    ensure_demo_assignments,
    load_demo_state,
    monitoring_settings_payload,
    save_demo_feedback,
    set_ai_enabled,
    should_seed_demo_assignments,
    start_acquisition,
    start_ai_analysis,
    stop_acquisition,
    update_monitoring_settings,
    write_state_cookie,
)
from app.hosted_demo_corpus import prebuilt_demo_catalog
from app.public_tracking import public_tracking_router
from app.staff import LoginLimits, admin, install_staff_pages, router

ROOT = Path(PROJECT_ROOT)
SNAPSHOTS = json.loads((ROOT / "app/hosted_snapshots.json").read_text(encoding="utf-8"))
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
    return json.loads((ROOT / "api" / "analytics_match_metadata.json").read_text(encoding="utf-8"))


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
def _base_snapshot_catalog():
    return {item["assignment_ref"]: item for path in dashboard_pages()
            for item in snapshot_findings(json.loads(path.read_text(encoding="utf-8")))}


def snapshot_catalog():
    catalog = dict(_base_snapshot_catalog())
    catalog.update(prebuilt_demo_catalog())
    return catalog


@lru_cache
def snapshot_table_count():
    return sum(len(json.loads(path.read_text(encoding="utf-8"))["table"]["items"]) for path in dashboard_pages())


def _demo_json(payload: Any, state: dict[str, Any], *, dirty: bool = False, status_code: int = 200) -> JSONResponse:
    response = JSONResponse(jsonable_encoder(payload), status_code=status_code)
    if dirty:
        write_state_cookie(response, state, settings)
    return response


def _maybe_seed_assignments() -> None:
    if not should_seed_demo_assignments():
        return
    with session.SessionLocal() as db:
        ensure_demo_assignments(db)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.state.login_limits = LoginLimits() if settings.database_url.startswith("sqlite:") else HostedLoginLimits()


@app.middleware("http")
async def seed_demo_assignments_once(request: Request, call_next):
    path = request.url.path
    if should_seed_demo_assignments() and (
        path.startswith("/api/assignments")
        or path.startswith("/api/admin/users")
        or path.startswith("/api/public/track")
        or path == "/api/analytics/dashboard"
    ):
        _maybe_seed_assignments()
    return await call_next(request)


install_access_boundary(app, validate_origin(settings.auth_origin))
app.include_router(router)
app.include_router(admin)
app.include_router(assignment_router(lambda ref: snapshot_catalog().get(ref)))
app.include_router(matching_router(lambda ref: snapshot_catalog().get(ref)))
app.include_router(public_tracking_router(hosted=True))
install_staff_pages(app, ROOT / "app/web/templates")
# The Vercel runtime can lack OS MIME registry entries for WebP, SVG, and ICO.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/x-icon", ".ico")
app.mount("/static", StaticFiles(directory=ROOT / "app/web/static"), name="static")

admin_only = [Depends(require_roles(UserRole.ADMIN))]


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
            if should_seed_demo_assignments():
                ensure_demo_assignments(db)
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
        return {"status": "ok", "mode": "snapshot", "evidence": "ready", "simulation_demo": True}
    return {"status": "ok", "mode": "snapshot", "simulation_demo": True}


# ---------------------------------------------------------------------------
# Vercel Interactive Demo: Acquisition (Monitoring Data)
# ---------------------------------------------------------------------------

@app.post("/api/acquisition/fetch-latest", status_code=202, dependencies=admin_only)
def demo_fetch_latest(request: Request):
    state, _ = load_demo_state(request)
    payload = start_acquisition(state)
    return _demo_json(payload, state, dirty=True, status_code=202)


@app.post("/api/acquisition/stop", dependencies=admin_only)
def demo_stop_fetch(request: Request):
    state, _ = load_demo_state(request)
    payload = stop_acquisition(state)
    return _demo_json(payload, state, dirty=True)


@app.get("/api/acquisition/status", dependencies=admin_only)
def demo_acquisition_status(request: Request):
    state, dirty = load_demo_state(request)
    return _demo_json(acquisition_status_payload(state), state, dirty=dirty)


@app.get("/api/acquisition/runs", dependencies=admin_only)
@app.get("/api/acquisition/history", include_in_schema=False, dependencies=admin_only)
def demo_acquisition_runs(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(15, ge=1, le=200),
):
    state, dirty = load_demo_state(request)
    return _demo_json(acquisition_runs_payload(state, page=page, per_page=per_page), state, dirty=dirty)


@app.get("/api/acquisition/posts", dependencies=admin_only)
def demo_acquisition_posts(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=200),
):
    state, dirty = load_demo_state(request)
    return _demo_json(acquisition_posts_payload(state, page=page, per_page=per_page), state, dirty=dirty)


@app.get("/api/acquisition/comments", dependencies=admin_only)
def demo_acquisition_comments(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=200),
):
    state, dirty = load_demo_state(request)
    return _demo_json(acquisition_comments_payload(state, page=page, per_page=per_page), state, dirty=dirty)


@app.get("/api/acquisition/usage", dependencies=admin_only)
def demo_acquisition_usage(request: Request):
    state, dirty = load_demo_state(request)
    return _demo_json(acquisition_usage_payload(state), state, dirty=dirty)


@app.get("/api/acquisition/sources", dependencies=admin_only)
def demo_acquisition_sources(request: Request):
    state, dirty = load_demo_state(request)
    sources = effective_sources(state)
    return _demo_json({"sources": sources, "active_count": len(sources), "total": len(sources)}, state, dirty=dirty)


@app.post("/api/acquisition/sources", status_code=201, dependencies=admin_only)
def demo_add_source(request: Request, payload: dict[str, Any] = Body(...)):
    state, _ = load_demo_state(request)
    result = add_demo_source(state, str(payload.get("profile_url") or ""), int(payload.get("priority_level") or 3))
    return _demo_json(result, state, dirty=True, status_code=201)


@app.delete("/api/acquisition/sources/{source_key}", dependencies=admin_only)
def demo_delete_source(source_key: str, request: Request):
    state, _ = load_demo_state(request)
    result = delete_demo_source(state, source_key)
    return _demo_json(result, state, dirty=True)


@app.get("/api/acquisition/monitoring-settings", dependencies=admin_only)
def demo_get_monitoring_settings(request: Request):
    state, dirty = load_demo_state(request)
    return _demo_json(monitoring_settings_payload(state), state, dirty=dirty)


@app.put("/api/acquisition/monitoring-settings", dependencies=admin_only)
def demo_put_monitoring_settings(request: Request, payload: dict[str, Any] = Body(...)):
    state, _ = load_demo_state(request)
    result = update_monitoring_settings(state, payload)
    return _demo_json(result, state, dirty=True)


# ---------------------------------------------------------------------------
# Vercel Interactive Demo: System / AI Analysis (Analisis AI)
# ---------------------------------------------------------------------------

@app.get("/api/system/ai-status", dependencies=admin_only)
def demo_ai_status(request: Request):
    state, dirty = load_demo_state(request)
    return _demo_json(ai_status_payload(state), state, dirty=dirty)


@app.put("/api/system/ai-status", dependencies=admin_only)
def demo_update_ai_status(request: Request, payload: dict[str, Any] = Body(...)):
    state, _ = load_demo_state(request)
    result = set_ai_enabled(state, bool(payload.get("enabled", True)))
    return _demo_json(result, state, dirty=True)


@app.post("/api/system/analyze-pending", status_code=202, dependencies=admin_only)
def demo_analyze_pending(request: Request, payload: dict[str, Any] = Body(default_factory=dict)):
    state, _ = load_demo_state(request)
    result = start_ai_analysis(
        state,
        limit=int(payload.get("limit", 10)),
        scope=str(payload.get("scope", "recent")),
        include_baseline=bool(payload.get("include_baseline", False)),
    )
    return _demo_json(result, state, dirty=True, status_code=202)


@app.get("/api/system/analysis-progress", dependencies=admin_only)
def demo_analysis_progress(request: Request):
    state, dirty = load_demo_state(request)
    return _demo_json(analysis_progress_payload(state), state, dirty=dirty)


@app.get("/api/system/analysis-audit", dependencies=admin_only)
def demo_analysis_audit(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(10, ge=1, le=100),
    status: str = Query(""),
    verdict: str = Query(""),
    search: str = Query("", max_length=200),
):
    state, dirty = load_demo_state(request)
    payload = analysis_audit_payload(
        state,
        page=page,
        per_page=per_page,
        status=status,
        verdict=verdict,
        search=search,
    )
    return _demo_json(payload, state, dirty=dirty)


@app.put("/api/system/analysis-audit/{prediction_id}/feedback", dependencies=admin_only)
def demo_analysis_feedback(prediction_id: int, request: Request, payload: dict[str, Any] = Body(...)):
    state, _ = load_demo_state(request)
    result = save_demo_feedback(state, prediction_id, str(payload.get("verdict") or ""))
    return _demo_json(result, state, dirty=True)


# ---------------------------------------------------------------------------
# Vercel Interactive Demo: Dynamic Dashboard + Fallback Snapshots
# ---------------------------------------------------------------------------

@app.get("/api/analytics/dashboard")
def hosted_dashboard(
    request: Request,
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    category: str | None = None,
    urgency: str | None = None,
    search: str | None = None,
    quality: str = "all",
    start_date: str | None = None,
    end_date: str | None = None,
):
    state, dirty = load_demo_state(request)
    data = build_dynamic_dashboard(
        state,
        page=page,
        per_page=per_page,
        category=category,
        urgency=urgency,
        search=search,
        quality=quality,
        start_date=start_date,
        end_date=end_date,
    )
    with session.SessionLocal() as db:
        flag_recurrences(db, data["table"]["items"], snapshot_catalog().get)
        if request.state.staff_user.role != UserRole.OPERATOR:
            data = enrich_dashboard(db, data, hosted=True)
    return _demo_json(data, state, dirty=dirty)


@app.get("/api/{endpoint:path}")
def snapshot(endpoint: str, request: Request, page: int = 1):
    name = SNAPSHOTS.get(endpoint)
    if name is None:
        raise HTTPException(404, "Data tidak tersedia pada deployment ini.")
    return FileResponse(ROOT / "api" / name, media_type="application/json")


@app.exception_handler(405)
async def read_only(request: Request, exc):
    return JSONResponse({"detail": "Perubahan data dashboard tersedia di server FastAPI internal."}, status_code=405)


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc):
    return JSONResponse({"detail": "Periksa kembali format dan kelengkapan isian."},
                        status_code=422, headers={"Cache-Control": "no-store"})
