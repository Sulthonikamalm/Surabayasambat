from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.auth import CurrentUser, require_roles
from app.config import Settings, get_settings
from app.database.session import get_db
from app.domain import UserRole
from app.modules.cases.service import case_public
from app.modules.intelligence.taxonomy import TaxonomyRegistry
from app.modules.reviews.schemas import ReviewRequest
from app.modules.reviews.service import ReviewService


router = APIRouter(prefix="/api/reviews", tags=["reviews"])


def _service(db: Session, settings: Settings) -> ReviewService:
    return ReviewService(db, TaxonomyRegistry.load(settings.config_dir))


@router.get("/queue")
def review_queue(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    return _service(db, settings).queue(limit)


@router.post("/{prediction_id}")
def review_prediction(
    prediction_id: int,
    payload: ReviewRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: CurrentUser = Depends(require_roles(UserRole.ADMIN)),
):
    try:
        payload = payload.model_copy(update={"reviewer_id": user.id})
        case = _service(db, settings).review(prediction_id, payload)
        return {"reviewed": True, "case": case_public(case) if case else None}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
