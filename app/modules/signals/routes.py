from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.modules.signals.repository import SignalRepository
from app.modules.signals.schemas import IngestSummary, SignalIn, SignalOut
from app.modules.signals.service import SignalService


router = APIRouter(prefix="/api/signals", tags=["signals"])


@router.post("/ingest", response_model=IngestSummary)
def ingest_signals(payload: list[SignalIn], db: Session = Depends(get_db)) -> IngestSummary:
    if not payload:
        raise HTTPException(status_code=400, detail="At least one signal is required")
    return SignalService(db).ingest_many(payload)


@router.get("", response_model=list[SignalOut])
def list_signals(limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db)):
    return SignalRepository(db).list_recent(limit)


@router.get("/{signal_id}", response_model=SignalOut)
def get_signal(signal_id: int, db: Session = Depends(get_db)):
    signal = SignalRepository(db).get(signal_id)
    if not signal:
        raise HTTPException(status_code=404, detail="Signal not found")
    return signal

