"""Check hidden complaints: predictions with is_complaint=True but selected_as_candidate=False.
Are they duplicates of already-visible ones, or are they unique complaints being hidden?
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select, func, and_, or_
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

with Session(engine) as db:
    # Get all hidden complaints
    hidden = db.execute(
        select(ModelPrediction, RawSignal)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(False),
            ModelPrediction.is_complaint.is_(True),
        )
    ).all()

    # Get all visible complaint signal_ids
    visible_signal_ids = set(db.scalars(
        select(ModelPrediction.signal_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    ).all())

    # Get all visible non-complaint signal_ids
    visible_noncomp_signal_ids = set(db.scalars(
        select(ModelPrediction.signal_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(False),
        )
    ).all())

    already_visible = 0
    overridden_by_noncomp = 0
    truly_hidden = 0
    override_samples = []

    for pred, sig in hidden:
        if pred.signal_id in visible_signal_ids:
            already_visible += 1
        elif pred.signal_id in visible_noncomp_signal_ids:
            overridden_by_noncomp += 1
            if len(override_samples) < 5:
                override_samples.append({
                    "signal_id": pred.signal_id,
                    "text": (sig.raw_text or "")[:120],
                    "category": pred.category,
                    "hidden_pred_version": pred.prompt_version,
                })
        else:
            truly_hidden += 1

    print(f"=== HIDDEN COMPLAINTS ANALYSIS ===")
    print(f"Total hidden (selected_as_candidate=False, is_complaint=True): {len(hidden)}")
    print(f"  Already visible as complaint (duplicate):  {already_visible}")
    print(f"  Overridden by newer non-complaint pred:    {overridden_by_noncomp}")
    print(f"  Truly hidden (no visible pred at all):     {truly_hidden}")
    
    if overridden_by_noncomp > 0:
        print(f"\n  These {overridden_by_noncomp} were COMPLAINT in old analysis")
        print(f"  but newer AI said NOT complaint. Check samples:")
        for s in override_samples:
            print(f"    signal={s['signal_id']} [{s['category']}] ({s['hidden_pred_version']})")
            print(f"      {s['text']}...")
    
    # Check the 16 unanalyzed
    print(f"\n=== UNANALYZED SIGNALS ===")
    unanalyzed = db.execute(
        select(RawSignal)
        .outerjoin(ModelPrediction, ModelPrediction.signal_id == RawSignal.id)
        .where(ModelPrediction.id.is_(None))
        .limit(5)
    ).scalars().all()
    
    for sig in unanalyzed:
        print(f"  signal_id={sig.id}: {(sig.raw_text or '')[:100]}...")
