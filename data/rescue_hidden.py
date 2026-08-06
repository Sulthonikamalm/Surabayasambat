"""Rescue hidden complaints: for signals that have NO selected_as_candidate prediction,
promote the best complaint prediction to selected_as_candidate=True.

This recovers 163 complaints that were analyzed but never surfaced.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

with Session(engine) as db:
    # Find signal_ids that have NO selected_as_candidate prediction at all
    signals_with_selected = set(db.scalars(
        select(ModelPrediction.signal_id)
        .where(ModelPrediction.selected_as_candidate.is_(True))
    ).all())

    # Find all complaint predictions that are NOT selected
    hidden_complaints = db.execute(
        select(ModelPrediction)
        .where(
            ModelPrediction.selected_as_candidate.is_(False),
            ModelPrediction.is_complaint.is_(True),
        )
        .order_by(ModelPrediction.signal_id, ModelPrediction.id.desc())
    ).scalars().all()

    promoted = 0
    skipped_has_selected = 0
    promoted_by_signal = set()

    for pred in hidden_complaints:
        if pred.signal_id in signals_with_selected:
            skipped_has_selected += 1
            continue
        
        if pred.signal_id in promoted_by_signal:
            continue  # Already promoted one for this signal
        
        pred.selected_as_candidate = True
        promoted += 1
        promoted_by_signal.add(pred.signal_id)

    db.commit()
    
    print(f"=== RESCUE RESULTS ===")
    print(f"  Hidden complaints found:    {len(hidden_complaints)}")
    print(f"  Already have selected pred: {skipped_has_selected}")
    print(f"  PROMOTED to visible:        {promoted}")
    print(f"\nDone! {promoted} complaints are now visible on the dashboard.")

if __name__ == "__main__":
    pass
