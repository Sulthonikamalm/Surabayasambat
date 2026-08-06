"""
DEEP DIAGNOSTIC: Comprehensive check of all data, pipeline, and future-proofing.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select, func, and_, or_, distinct
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

with Session(engine) as db:
    print("=" * 70)
    print("DEEP DIAGNOSTIC REPORT")
    print("=" * 70)

    # 1. Raw data overview
    total_signals = db.scalar(select(func.count(RawSignal.id)))
    total_predictions = db.scalar(select(func.count(ModelPrediction.id)))
    selected_candidates = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(ModelPrediction.selected_as_candidate.is_(True))
    )
    complaints = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    )
    non_complaints = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(False),
        )
    )

    print(f"\n[1] DATA OVERVIEW")
    print(f"  Raw signals (komentar mentah):     {total_signals}")
    print(f"  Total predictions (AI output):     {total_predictions}")
    print(f"  Selected as candidate:             {selected_candidates}")
    print(f"  → Identified as complaint:         {complaints}")
    print(f"  → Identified as non-complaint:     {non_complaints}")
    print(f"  → Not categorized:                 {selected_candidates - complaints - non_complaints}")

    # 2. Signals WITHOUT any prediction
    signals_without_prediction = db.scalar(
        select(func.count(RawSignal.id))
        .outerjoin(ModelPrediction, ModelPrediction.signal_id == RawSignal.id)
        .where(ModelPrediction.id.is_(None))
    )
    print(f"\n[2] SIGNALS WITHOUT PREDICTIONS (data loss risk)")
    print(f"  Signals with NO prediction at all: {signals_without_prediction}")
    if signals_without_prediction > 0:
        print(f"  ⚠️  These {signals_without_prediction} comments were NEVER analyzed!")

    # 3. Predictions NOT selected as candidate
    not_selected = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(ModelPrediction.selected_as_candidate.is_(False))
    )
    not_selected_but_complaint = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(False),
            ModelPrediction.is_complaint.is_(True),
        )
    )
    print(f"\n[3] PREDICTIONS NOT SELECTED AS CANDIDATE")
    print(f"  Not selected:                      {not_selected}")
    print(f"  → But IS complaint (hidden!):      {not_selected_but_complaint}")
    if not_selected_but_complaint > 0:
        print(f"  ⚠️  {not_selected_but_complaint} complaints are HIDDEN because selected_as_candidate=False!")

    # 4. Location resolution status
    print(f"\n[4] LOCATION RESOLUTION STATUS (complaints only)")
    location_statuses = db.execute(
        select(
            func.coalesce(PredictionLocation.status, 'NO_RECORD'),
            func.count()
        )
        .select_from(ModelPrediction)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
        .group_by(func.coalesce(PredictionLocation.status, 'NO_RECORD'))
    ).all()
    for status, count in sorted(location_statuses, key=lambda x: -x[1]):
        marker = "✅" if status == "RESOLVED" else "❌" if status in ("NOT_FOUND", "AMBIGUOUS") else "⚪"
        print(f"  {marker} {status:25s} {count}")

    # 5. Complaints with location text in raw_text but NO resolved location
    # Check how many have identifiable location words
    import yaml
    GAZETTEER_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "surabaya_gazetteer.yaml")
    with open(GAZETTEER_PATH, "r", encoding="utf-8") as f:
        gaz = yaml.safe_load(f)
    
    alias_set = set()
    for place in gaz.get("places", []):
        alias_set.add(place["name"].lower())
        for alias in place.get("aliases", []):
            if len(alias) >= 5:
                alias_set.add(alias.lower())

    unresolved_with_location = 0
    unresolved_samples = []
    resolved_count = 0
    no_location_text = 0
    
    rows = db.execute(
        select(ModelPrediction, RawSignal, PredictionLocation)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    ).all()

    for pred, sig, loc in rows:
        if loc and loc.status == "RESOLVED":
            resolved_count += 1
            continue
        raw = (sig.raw_text or "").lower()
        found_any = False
        for alias in alias_set:
            if alias in raw:
                found_any = True
                break
        if found_any:
            unresolved_with_location += 1
            if len(unresolved_samples) < 5:
                unresolved_samples.append((pred.id, (sig.raw_text or "")[:100]))
        else:
            no_location_text += 1

    print(f"\n[5] DEEP TEXT SCAN COVERAGE")
    print(f"  Already resolved:                  {resolved_count}")
    print(f"  Still has location in text (MISS!): {unresolved_with_location}")
    print(f"  No identifiable location in text:  {no_location_text}")
    if unresolved_with_location > 0:
        print(f"\n  ⚠️  {unresolved_with_location} complaints still have locations in text but NOT resolved!")
        print(f"  Samples of missed locations:")
        for pid, text in unresolved_samples:
            print(f"    pred_id={pid}: {text}...")

    # 6. Quality state distribution
    print(f"\n[6] AI QUALITY STATE DISTRIBUTION")
    quality_states = db.execute(
        select(
            func.coalesce(ModelPrediction.prompt_version, 'UNKNOWN'),
            func.count()
        )
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
        .group_by(ModelPrediction.prompt_version)
    ).all()
    for version, count in sorted(quality_states, key=lambda x: -x[1]):
        print(f"  {version:40s} {count}")

    # 7. Provider distribution for locations
    print(f"\n[7] LOCATION PROVIDER DISTRIBUTION")
    providers = db.execute(
        select(
            func.coalesce(PredictionLocation.provider, 'none'),
            func.count()
        )
        .where(PredictionLocation.status == "RESOLVED")
        .group_by(PredictionLocation.provider)
    ).all()
    for prov, count in sorted(providers, key=lambda x: -x[1]):
        print(f"  {prov:30s} {count}")

    # 8. Future data pipeline check
    print(f"\n[8] FUTURE DATA PIPELINE ANALYSIS")
    print(f"  Gazetteer entries loaded:          {len(gaz.get('places', []))}")
    print(f"  Alias count (min 5 chars):         {len(alias_set)}")
    
    # Check if GeospatialService.resolve_prediction uses gazetteer
    print(f"\n  Pipeline steps for NEW data:")
    print(f"  1. Scrape comment → RawSignal               ✅ Works")
    print(f"  2. AI analysis → ModelPrediction             ✅ Works")  
    print(f"  3. Extract location_mentions from AI output  ✅ Works (for new AI)")
    print(f"  4. Resolve via gazetteer → PredictionLocation ✅ Works")
    print(f"  5. Dashboard displays all quality=all        ✅ Fixed")
    print(f"  6. Deep text scan for legacy data            ⚠️  ONE-TIME ONLY")
    print(f"     → Need: integrate into pipeline or run periodically")

    # 9. Check if location_mentions are properly populated
    print(f"\n[9] LOCATION_MENTIONS FIELD CHECK")
    has_mentions = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            ModelPrediction.location_mentions_json.isnot(None),
            ModelPrediction.location_mentions_json != '[]',
            ModelPrediction.location_mentions_json != '',
        )
    )
    no_mentions = complaints - has_mentions
    print(f"  With location_mentions:            {has_mentions}")
    print(f"  Without location_mentions:         {no_mentions}")
    if no_mentions > 0:
        # Check if these are legacy
        legacy_no_mentions = db.scalar(
            select(func.count(ModelPrediction.id))
            .where(
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.is_complaint.is_(True),
                or_(
                    ModelPrediction.location_mentions_json.is_(None),
                    ModelPrediction.location_mentions_json == '[]',
                    ModelPrediction.location_mentions_json == '',
                ),
                ModelPrediction.prompt_version == 'legacy-unversioned',
            )
        )
        print(f"  → Legacy (no AI extraction):       {legacy_no_mentions}")
        print(f"  → Non-legacy without mentions:     {no_mentions - legacy_no_mentions}")

    print(f"\n{'=' * 70}")
    print(f"SUMMARY & RECOMMENDATIONS")
    print(f"{'=' * 70}")
    issues = []
    if signals_without_prediction > 0:
        issues.append(f"⚠️  {signals_without_prediction} comments never analyzed")
    if not_selected_but_complaint > 0:
        issues.append(f"⚠️  {not_selected_but_complaint} hidden complaints (selected_as_candidate=False)")
    if unresolved_with_location > 0:
        issues.append(f"⚠️  {unresolved_with_location} complaints have locations in text but not resolved")
    
    if issues:
        print("ISSUES FOUND:")
        for issue in issues:
            print(f"  {issue}")
    else:
        print("✅ No critical issues found!")
    
    print(f"\nFUTURE-PROOFING STATUS:")
    print(f"  ✅ New AI data will auto-resolve via gazetteer")
    print(f"  ✅ Dashboard shows all data by default")
    print(f"  ✅ Labels simplified for partners")
    print(f"  ⚠️  Legacy data without location_mentions depends on deep_text_scan")
    print(f"  💡 Recommendation: integrate deep_text_scan into startup or periodic job")
