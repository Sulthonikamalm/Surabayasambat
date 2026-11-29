"""Single FastAPI entry point for the unified modular monolith."""

from __future__ import annotations

import asyncio
import logging
from contextlib import aclosing, asynccontextmanager

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth import COOKIE, install_access_boundary, session_user, validate_origin
from app.config import Settings, get_settings
from app.domain import UserRole
from app.staff import LoginLimits, admin as staff_admin_router, router as auth_router
from app.database import session as db_session
from app.database.migrate import upgrade_database
from app.database.models import AcquisitionSource, IngestionRun, ModelPrediction, RawSignal
from app.database.session import get_db
from app.events import EventBroker
from app.modules.acquisition.routes import router as acquisition_router
from app.modules.acquisition.coordinator import AcquisitionBusyError, AcquisitionCoordinator
from app.modules.acquisition.service import AcquisitionService
from app.modules.analytics.routes import router as analytics_router
from app.modules.cases.routes import router as cases_router
from app.modules.evaluation.routes import router as evaluation_router
from app.modules.field_tasks.routes import router as field_tasks_router
from app.modules.findings.routes import partner_router, router as findings_router
from app.modules.geospatial.routes import router as geospatial_router
from app.modules.intelligence.factory import build_orchestrator
from app.modules.intelligence.routes import router as intelligence_router
from app.modules.intelligence.scheduler import AnalysisScheduler
from app.modules.system.routes import router as system_router
from app.modules.reviews.routes import router as reviews_router
from app.modules.routing.routes import router as routing_router
from app.modules.signals.routes import router as signals_router


logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)


def create_app(settings_override: Settings | None = None, orchestrator_override=None, *, test_identity=None) -> FastAPI:
    settings = settings_override or get_settings()
    validate_origin(settings.auth_origin)
    if test_identity is not None and settings_override is None:
        raise ValueError("Test identity requires explicitly injected settings")
    settings.ensure_directories()
    db_session.configure_database(settings)
    orchestrator = orchestrator_override or build_orchestrator(settings)
    broker = EventBroker()
    scheduler = AnalysisScheduler(settings, orchestrator, event_broker=broker)
    acquisition = AcquisitionCoordinator(settings, event_broker=broker)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        upgrade_database(settings)
        application.state.settings = settings
        application.state.intelligence_orchestrator = orchestrator
        application.state.event_broker = broker
        application.state.analysis_scheduler = scheduler
        application.state.acquisition_coordinator = acquisition
        acquisition.start()
        if settings.scheduler_enabled:
            scheduler.start()
        async def _bootstrap_locations() -> None:
            from app.modules.geospatial.service import resolve_unresolved_predictions

            db = db_session.SessionLocal()
            try:
                result = await resolve_unresolved_predictions(db, settings, limit=100)
                logger.info("Location bootstrap complete: %s", result)
                broker.publish("geospatial.completed", result)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning("Location bootstrap failed safely: %s", type(exc).__name__)
            finally:
                db.close()

        geospatial_task = asyncio.create_task(_bootstrap_locations(), name="geospatial-bootstrap")
        logger.info("SurabayaSambat started: database=%s scheduler=%s", settings.database_url, settings.scheduler_enabled)
        try:
            yield
        finally:
            if not geospatial_task.done():
                geospatial_task.cancel()
                await asyncio.gather(geospatial_task, return_exceptions=True)
            await acquisition.shutdown()
            scheduler.shutdown()
            db_session.engine.dispose()
            logger.info("SurabayaSambat shutdown complete")

    application = FastAPI(
        title="SurabayaSambat",
        description="Plug-and-play monitoring and civic issue intelligence for Surabaya partners",
        version="0.2.0",
        lifespan=lifespan,
    )
    if settings_override is not None:
        application.dependency_overrides[get_settings] = lambda: settings
    application.state.login_limits = LoginLimits()
    install_access_boundary(application, settings.auth_origin, test_identity)
    application.include_router(auth_router)
    application.include_router(staff_admin_router)
    application.include_router(acquisition_router)
    application.include_router(signals_router)
    application.include_router(intelligence_router)
    application.include_router(system_router)
    application.include_router(reviews_router)
    application.include_router(findings_router)
    application.include_router(partner_router)
    application.include_router(field_tasks_router)
    application.include_router(cases_router)
    application.include_router(routing_router)
    application.include_router(geospatial_router)
    application.include_router(analytics_router)
    application.include_router(evaluation_router)

    static_dir = settings.project_root / "app" / "web" / "static"
    templates_dir = settings.project_root / "app" / "web" / "templates"
    application.mount("/static", StaticFiles(directory=static_dir), name="static")

    @application.get("/", include_in_schema=False)
    def index(request: Request):
        user = request.state.staff_user
        if user is None:
            return RedirectResponse("/login")
        if user.role != UserRole.ADMIN or user.must_change_password:
            return RedirectResponse("/account")
        return FileResponse(templates_dir / "index.html", headers={"Cache-Control": "no-store"})

    @application.get("/login", include_in_schema=False)
    @application.get("/account", include_in_schema=False)
    def account_page(request: Request):
        user = request.state.staff_user
        if request.url.path == "/account" and user is None:
            return RedirectResponse("/login")
        if request.url.path == "/login" and user is not None:
            return RedirectResponse("/" if user.role == UserRole.ADMIN and not user.must_change_password else "/account")
        return FileResponse(templates_dir / "staff.html", headers={"Cache-Control": "no-store"})

    @application.get("/api/health")
    def health(db: Session = Depends(get_db)):
        db.execute(select(1)).scalar_one()
        return {
            "status": "ok",
            "database": "connected",
            "paper_scope": "plug-and-play civic issue intelligence",
            "api_contract": "unified-dashboard-v2",
        }

    @application.get("/api/status")
    def compatibility_status(db: Session = Depends(get_db)):
        summary = AcquisitionService(db, settings).health_summary()
        acquisition_status = AcquisitionService(db, settings).status_public(acquisition.is_running)
        monitoring = AcquisitionService(db, settings).get_monitoring_settings()
        return {
            "system_active": monitoring["monitoring_enabled"],
            "is_scraping": acquisition_status["is_running"],
            "runtime_persistence": "database",
            "scheduler": scheduler.status(),
            "acquisition": acquisition_status,
            "monitoring": monitoring,
            **summary,
        }

    @application.get("/api/sync-status")
    def compatibility_sync_status(db: Session = Depends(get_db)):
        return {
            "last_sync_at": None,
            "total_raw": db.scalar(select(func.count(RawSignal.id))) or 0,
            "total_processed": db.scalar(select(func.count(ModelPrediction.id))) or 0,
            "total_complaints": db.scalar(select(func.count(ModelPrediction.id)).where(ModelPrediction.is_complaint.is_(True))) or 0,
            "is_running": bool(db.scalar(select(func.count(RawSignal.id)).where(RawSignal.analysis_status == "RUNNING"))),
            "last_error": None,
            "contract": "database ingestion; legacy CSV sync removed",
        }

    @application.get("/api/comments")
    def compatibility_comments(page: int = Query(1, ge=1), per_page: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
        total = db.scalar(select(func.count(RawSignal.id))) or 0
        rows = db.scalars(select(RawSignal).order_by(RawSignal.created_at.desc()).offset((page - 1) * per_page).limit(per_page)).all()
        return {
            "comments": [
                {
                    "signal_id": row.id,
                    "comment_id_hash": row.signal_hash,
                    "source_account": row.source_account,
                    "comment_text": row.raw_text,
                    "comment_created_at": row.comment_created_at,
                    "post_url": row.post_url,
                    "is_baseline": row.is_baseline,
                    "analysis_status": row.analysis_status,
                }
                for row in rows
            ],
            "total": total,
            "page": page,
            "per_page": per_page,
        }

    @application.get("/api/sources")
    def compatibility_sources(db: Session = Depends(get_db)):
        sources = AcquisitionService(db, settings).list_sources()
        return {
            "sources": [
                {
                    "source_id": source.source_key,
                    "source_account": source.source_account,
                    "platform": source.platform,
                    "priority_level": source.priority_level,
                    "monitoring_window_days": source.monitoring_window_days,
                    "status": source.status,
                    "notes": source.notes,
                    "is_active": source.status == "active",
                }
                for source in sources
            ],
            "active_count": sum(source.status == "active" for source in sources),
        }

    @application.get("/api/usage")
    def compatibility_usage(db: Session = Depends(get_db)):
        token_summary = getattr(acquisition.adapter, "token_summary", None)
        return AcquisitionService(db, settings).usage_public(token_summary)

    @application.get("/api/dashboard-init")
    def dashboard_init(db: Session = Depends(get_db)):
        acquisition_service = AcquisitionService(db, settings)
        return {
            "status": compatibility_status(db),
            "usage": compatibility_usage(db),
            "sources": compatibility_sources(db),
            "stats": {
                "total_posts": acquisition_service.posts_public(1, 1)["total"],
                "total_comments": acquisition_service.comments_public(1, 1)["total"],
                **acquisition_service.health_summary(),
            },
        }

    @application.post("/api/scrape", include_in_schema=False, status_code=202)
    async def compatibility_scrape():
        try:
            return await acquisition.start_fetch(trigger="manual")
        except AcquisitionBusyError as exc:
            return JSONResponse(status_code=409, content={"success": False, "error": str(exc)})

    @application.post("/api/stop-scrape", include_in_schema=False)
    async def compatibility_stop_scrape():
        return await acquisition.request_stop()

    @application.get("/api/posts", include_in_schema=False)
    def compatibility_posts(
        page: int = Query(1, ge=1),
        per_page: int = Query(50, ge=1, le=200),
        db: Session = Depends(get_db),
    ):
        return AcquisitionService(db, settings).posts_public(page, per_page)

    @application.get("/api/events")
    async def events(request: Request):
        async def stream():
            async with aclosing(broker.stream()) as messages:
                async for message in messages:
                    if not request.state.staff_user.development_context:
                        user = await run_in_threadpool(session_user, request.cookies.get(COOKIE))
                        if user is None or user.must_change_password or user.role != UserRole.ADMIN:
                            break
                    yield message
        return StreamingResponse(stream(), media_type="text/event-stream")

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith(("/api/auth/", "/api/admin/users")):
            return JSONResponse({"detail": "Periksa kembali format dan kelengkapan isian."}, status_code=422,
                                headers={"Cache-Control": "no-store"})
        return await request_validation_exception_handler(request, exc)

    @application.exception_handler(Exception)
    async def unhandled_exception(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s", request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return application


app = create_app()
