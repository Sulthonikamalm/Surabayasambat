from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.modules.evaluation.exports import annotation_csv


router = APIRouter(prefix="/api/evaluation", tags=["evaluation"])


@router.get("/annotations.csv")
def export_annotations(db: Session = Depends(get_db)):
    content = annotation_csv(db)
    return StreamingResponse(
        iter([content]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=surabayasambat_annotations.csv"},
    )

