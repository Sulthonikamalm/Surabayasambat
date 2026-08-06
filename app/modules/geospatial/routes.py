from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.session import get_db
from app.modules.geospatial.service import GeospatialService, normalize_location_text, resolve_unresolved_predictions


router = APIRouter(prefix="/api/geospatial", tags=["geospatial"])


class ResolveRequest(BaseModel):
    limit: int = Field(25, ge=1, le=250)
    retry_statuses: list[Literal[
        "NOT_FOUND",
        "GEOCODER_ERROR",
        "AMBIGUOUS",
        "AREA_ONLY",
        "APPROXIMATE_STREET",
        "EXTERNAL_DISABLED",
        "RESOLVED",
    ]] = Field(default_factory=list)


@router.get("/candidates")
async def geocode_candidates(location: str, settings: Settings = Depends(get_settings)):
    service = GeospatialService(settings=settings)
    candidates = await service.candidates(location)
    return {
        "query": location,
        "normalized_query": normalize_location_text(location),
        "external_enabled": settings.external_geocoding_enabled,
        # Candidate discovery is not a precision claim. Only
        # resolve_prediction() may persist RESOLVED after ambiguity/type checks.
        "status": service.last_lookup_status,
        "candidates": candidates,
    }


@router.post("/resolve-pending")
async def resolve_pending(
    payload: ResolveRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    return await resolve_unresolved_predictions(
        db,
        settings,
        payload.limit,
        retry_statuses=set(payload.retry_statuses),
    )
