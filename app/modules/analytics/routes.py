from __future__ import annotations

import csv
from datetime import date
import io
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.assignments import enrich_dashboard
from app.case_matching import flag_recurrences
from app.domain import UserRole

from app.database.session import get_db
from app.config import Settings, get_settings
from app.modules.analytics.service import AnalyticsService, DashboardFilters


router = APIRouter(tags=["analytics"])


def _filters(
    start_date: date | None = None,
    end_date: date | None = None,
    category: str | None = None,
    urgency: str | None = None,
    search: str | None = None,
    quality: Literal["current", "all", "legacy", "outdated", "fallback"] = "all",
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
) -> DashboardFilters:
    if start_date and end_date and start_date > end_date:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    return DashboardFilters(
        start_date=start_date,
        end_date=end_date,
        category=category,
        urgency=urgency,
        search=search,
        quality=quality,
        page=page,
        per_page=per_page,
    )


def _service(db: Session, settings: Settings) -> AnalyticsService:
    # Settings is injected so create_app(settings_override=...) and tests use
    # the same active prompt as inference. Calling cached get_settings() here
    # would silently classify the application's current predictions as old.
    return AnalyticsService(db, settings.prompt_version)


@router.get("/api/analytics/dashboard")
def dashboard(
    request: Request,
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    data = _service(db, settings).dashboard(filters)
    flag_recurrences(db, data["table"]["items"])
    if getattr(getattr(request.state, "staff_user", None), "role", None) == UserRole.OPERATOR:
        return data
    return enrich_dashboard(db, data)


@router.get("/api/analytics/problems/{prediction_id}")
def problem_detail(
    prediction_id: int,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    item = _service(db, settings).problem(prediction_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Problem not found")
    return item


@router.get("/api/analytics/summary")
def analytics_summary(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    service = _service(db, settings)
    return {**service.summary(), "model_health": service.model_health()}


@router.get("/api/stats")
def compatibility_stats(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    metrics = _service(db, settings).dashboard(filters)["metrics"]
    return {
        "total": metrics["total_problems"],
        "critical": metrics["critical"],
        "high": metrics["high"],
        "medium": metrics["medium"],
        "low": metrics["low"],
        "Urgent": metrics["critical"] + metrics["high"],
        "Penting": metrics["medium"],
        "Rendah": metrics["low"],
    }


@router.get("/api/categories")
def compatibility_categories(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return {
        item["key"]: item["count"]
        for item in _service(db, settings).dashboard(filters)["category_distribution"]
    }


@router.get("/api/urgent-complaints")
def urgent_complaints(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return _service(db, settings).dashboard(filters)["urgent_items"]


@router.get("/api/map-data")
def map_data(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return _service(db, settings).dashboard(filters)["map_points"]


@router.get("/api/all-complaints")
def all_complaints(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    table = _service(db, settings).dashboard(filters)["table"]
    return {
        "status": "success",
        "data": table["items"],
        "total": table["total"],
        "page": table["page"],
        "total_pages": table["pages"],
    }


@router.get("/api/timeline")
def timeline(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return _service(db, settings).dashboard(filters)["timeline"]


@router.get("/api/export-csv")
def export_problems(
    filters: DashboardFilters = Depends(_filters),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    service = _service(db, settings)
    export_filters = DashboardFilters(
        start_date=filters.start_date,
        end_date=filters.end_date,
        category=filters.category,
        urgency=filters.urgency,
        search=filters.search,
        quality=filters.quality,
        page=1,
        per_page=100,
    )
    data = service.dashboard(export_filters)
    # Export all rows by walking the same canonical filter, not only the current page.
    rows = data["table"]["items"]
    if data["table"]["pages"] > 1:
        rows = []
        for page in range(1, data["table"]["pages"] + 1):
            page_filters = DashboardFilters(
                start_date=filters.start_date,
                end_date=filters.end_date,
                category=filters.category,
                urgency=filters.urgency,
                search=filters.search,
                quality=filters.quality,
                page=page,
                per_page=100,
            )
            rows.extend(service.dashboard(page_filters)["table"]["items"])
    output = io.StringIO()
    fields = ["id", "timestamp", "source_account", "category", "urgency", "summary", "location", "raw_text", "post_url"]
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for item in rows:
        writer.writerow({
            "id": item["id"],
            "timestamp": item["timestamp"],
            "source_account": item["source_account"],
            "category": item["category_label"],
            "urgency": item["urgency_label"],
            "summary": item["summary"],
            "location": item["location"].get("display_name") or item["location"].get("raw_text"),
            "raw_text": item["raw_text"],
            "post_url": item["post_url"],
        })
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=surabayasambat_masalah.csv"},
    )
