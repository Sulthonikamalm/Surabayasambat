from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.modules.routing.service import RoutingService


router = APIRouter(prefix="/api/routing", tags=["routing"])


@router.get("/suggest")
def suggest_route(category: str | None = None, settings: Settings = Depends(get_settings)):
    return RoutingService(settings.config_dir).suggest(category)

