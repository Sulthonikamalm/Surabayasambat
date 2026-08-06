from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import RawSignal


class SignalRepository:
    def __init__(self, db: Session):
        self.db = db

    def by_hash(self, signal_hash: str) -> RawSignal | None:
        return self.db.scalar(select(RawSignal).where(RawSignal.signal_hash == signal_hash))

    def get(self, signal_id: int) -> RawSignal | None:
        return self.db.get(RawSignal, signal_id)

    def add(self, signal: RawSignal) -> RawSignal:
        self.db.add(signal)
        self.db.flush()
        return signal

    def list_recent(self, limit: int = 100) -> list[RawSignal]:
        return list(self.db.scalars(select(RawSignal).order_by(RawSignal.created_at.desc()).limit(limit)))

