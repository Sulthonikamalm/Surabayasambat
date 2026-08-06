from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.session import get_db
from app.modules.acquisition.coordinator import AcquisitionBusyError, AcquisitionCoordinator
from app.modules.acquisition.schemas import MonitoringSettingsUpdate, ScrapePostRequest, SourceCreate
from app.modules.acquisition.service import AcquisitionService, source_public


router = APIRouter(prefix="/api/acquisition", tags=["acquisition"])


def _coordinator(request: Request) -> AcquisitionCoordinator:
    coordinator = getattr(request.app.state, "acquisition_coordinator", None)
    if coordinator is None:
        raise HTTPException(status_code=503, detail="Koordinator pengambilan data belum siap")
    return coordinator


@router.get("/sources")
def list_sources(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return AcquisitionService(db, settings).sources_public()


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def add_source(
    payload: SourceCreate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    try:
        source = AcquisitionService(db, settings).add_source(payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"success": True, "source": source_public(source)}


@router.delete("/sources/{source_key}")
def delete_source(
    source_key: str,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    if not AcquisitionService(db, settings).delete_source(source_key):
        raise HTTPException(status_code=404, detail="Akun sumber tidak ditemukan")
    return {"success": True, "source_key": source_key}


@router.post("/fetch-latest", status_code=status.HTTP_202_ACCEPTED)
async def fetch_latest(request: Request):
    try:
        return await _coordinator(request).start_fetch(trigger="manual")
    except AcquisitionBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/stop")
async def stop_fetch(request: Request):
    return await _coordinator(request).request_stop()


@router.get("/status")
def acquisition_status(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    coordinator = _coordinator(request)
    return AcquisitionService(db, settings).status_public(coordinator.is_running)


@router.get("/runs")
@router.get("/history", include_in_schema=False)
def acquisition_runs(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AcquisitionService(db, settings).runs_public(page, per_page)


@router.get("/posts")
def acquisition_posts(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AcquisitionService(db, settings).posts_public(page, per_page)


@router.get("/comments")
def acquisition_comments(
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AcquisitionService(db, settings).comments_public(page, per_page)


@router.get("/usage")
def acquisition_usage(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    coordinator = _coordinator(request)
    token_summary = getattr(coordinator.adapter, "token_summary", None)
    return AcquisitionService(db, settings).usage_public(token_summary)


@router.get("/monitoring-settings")
def monitoring_settings(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AcquisitionService(db, settings).get_monitoring_settings()


@router.put("/monitoring-settings")
def update_monitoring_settings(
    payload: MonitoringSettingsUpdate,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    result = AcquisitionService(db, settings).update_monitoring_settings(payload)
    return {"success": True, "settings": result}


@router.post("/scrape-post")
async def scrape_post(
    payload: ScrapePostRequest,
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    coordinator = _coordinator(request)
    if coordinator.is_running:
        raise HTTPException(status_code=409, detail="Pengambilan data akun sedang berjalan")
    result = await AcquisitionService(db, settings).scrape_post(payload, coordinator.adapter)
    if result.get("status") != "ok":
        raise HTTPException(status_code=503, detail=result)
    return result


@router.get("/health")
def acquisition_health(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return AcquisitionService(db, settings).health_summary()
