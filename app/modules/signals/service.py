from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.database.models import RawSignal
from app.domain import AnalysisStatus
from app.modules.signals.normalization import make_signal_hash, normalize_platform, source_hash
from app.modules.signals.repository import SignalRepository
from app.modules.signals.schemas import IngestSummary, SignalIn


class SignalService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = SignalRepository(db)

    def ingest_many(self, inputs: list[SignalIn]) -> IngestSummary:
        inserted = 0
        duplicates = 0
        signal_ids: list[int] = []
        for payload in inputs:
            digest = make_signal_hash(payload)
            existing = self.repo.by_hash(digest)
            if existing:
                duplicates += 1
                signal_ids.append(existing.id)
                # Deduplication is side-effect free. In particular, re-scraping a
                # historical row must never silently opt it into AI analysis.
                continue
            signal = RawSignal(
                signal_hash=digest,
                platform=normalize_platform(payload.platform),
                source_account=payload.source_account,
                source_account_hash=source_hash(payload.source_account),
                post_id=payload.post_id,
                post_url=payload.post_url,
                raw_text=payload.raw_text,
                comment_created_at=payload.comment_created_at,
                discovered_at=payload.discovered_at,
                scraped_at=payload.scraped_at,
                is_baseline=payload.is_baseline,
                ingestion_run_id=payload.ingestion_run_id,
                provenance_json=json.dumps(payload.provenance, ensure_ascii=False, default=str),
                analysis_status=(AnalysisStatus.PENDING if payload.request_analysis else AnalysisStatus.NOT_REQUESTED),
            )
            self.repo.add(signal)
            inserted += 1
            signal_ids.append(signal.id)
        self.db.commit()
        return IngestSummary(inserted=inserted, duplicates=duplicates, signal_ids=signal_ids)
