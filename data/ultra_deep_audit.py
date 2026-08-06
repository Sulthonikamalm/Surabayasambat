"""
ULTRA-DEEP LINE-BY-LINE AUDIT
Traces every SQL query path to find data loss points.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select, func, and_, or_, text
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

with Session(engine) as db:
    print("=" * 75)
    print("ULTRA-DEEP DATA LOSS AUDIT")
    print("=" * 75)

    # ===== AUDIT 1: _latest_prediction_subquery =====
    # This is the CORE gate. It takes MAX(id) per signal where selected_as_candidate=True.
    # Risk: if signal has 2 selected predictions, only the highest ID is used.
    # If the highest ID one is NOT a complaint but lower ID one IS, complaint is lost!
    print("\n[AUDIT 1] _latest_prediction_subquery: MAX(id) complaint override risk")
    
    # Find signals where the MAX(id) selected prediction is NOT complaint,
    # but an earlier selected prediction IS complaint
    latest_subq = (
        select(
            ModelPrediction.signal_id,
            func.max(ModelPrediction.id).label("max_pred_id"),
        )
        .where(ModelPrediction.selected_as_candidate.is_(True))
        .group_by(ModelPrediction.signal_id)
        .subquery()
    )
    
    # Get signals where max pred is NOT complaint
    max_not_complaint = db.execute(
        select(latest_subq.c.signal_id, latest_subq.c.max_pred_id)
        .join(ModelPrediction, ModelPrediction.id == latest_subq.c.max_pred_id)
        .where(or_(ModelPrediction.is_complaint.is_(False), ModelPrediction.is_complaint.is_(None)))
    ).all()
    
    lost_by_max_id = 0
    for signal_id, max_pred_id in max_not_complaint:
        # Check if this signal has ANY selected complaint prediction with lower ID
        has_complaint = db.scalar(
            select(func.count(ModelPrediction.id))
            .where(
                ModelPrediction.signal_id == signal_id,
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.is_complaint.is_(True),
                ModelPrediction.id < max_pred_id,
            )
        )
        if has_complaint and has_complaint > 0:
            lost_by_max_id += 1
    
    if lost_by_max_id > 0:
        print(f"  CRITICAL: {lost_by_max_id} complaints LOST because MAX(id) picked non-complaint!")
    else:
        print(f"  OK: No complaints lost by MAX(id) selection")

    # ===== AUDIT 2: is_complaint NULL =====
    print("\n[AUDIT 2] Predictions with is_complaint=NULL (ambiguous)")
    null_complaint = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(None),
        )
    )
    print(f"  is_complaint=NULL (selected): {null_complaint}")
    if null_complaint > 0:
        # Check what these look like
        samples = db.execute(
            select(ModelPrediction.id, ModelPrediction.category, ModelPrediction.summary)
            .where(
                ModelPrediction.selected_as_candidate.is_(True),
                ModelPrediction.is_complaint.is_(None),
            )
            .limit(3)
        ).all()
        for pid, cat, summary in samples:
            print(f"    pred={pid} cat={cat} summary={(summary or '')[:80]}")

    # ===== AUDIT 3: Complaints with category=NULL or urgency=NULL =====
    print("\n[AUDIT 3] Complaints missing category or urgency")
    no_category = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            or_(ModelPrediction.category.is_(None), ModelPrediction.category == ''),
        )
    )
    no_urgency = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            or_(ModelPrediction.urgency.is_(None), ModelPrediction.urgency == ''),
        )
    )
    print(f"  No category: {no_category}")
    print(f"  No urgency: {no_urgency}")

    # ===== AUDIT 4: Location records with RESOLVED but NULL lat/lon =====
    print("\n[AUDIT 4] Location data integrity")
    resolved_no_coords = db.scalar(
        select(func.count(PredictionLocation.id))
        .where(
            PredictionLocation.status == "RESOLVED",
            or_(
                PredictionLocation.latitude.is_(None),
                PredictionLocation.longitude.is_(None),
            )
        )
    )
    print(f"  RESOLVED but missing lat/lon: {resolved_no_coords}")
    
    # Coords outside Surabaya bounds
    out_of_bounds = db.scalar(
        select(func.count(PredictionLocation.id))
        .where(
            PredictionLocation.status == "RESOLVED",
            PredictionLocation.latitude.isnot(None),
            or_(
                PredictionLocation.latitude < -7.36,
                PredictionLocation.latitude > -7.14,
                PredictionLocation.longitude < 112.57,
                PredictionLocation.longitude > 112.88,
            )
        )
    )
    print(f"  RESOLVED but outside Surabaya bounds: {out_of_bounds}")

    # ===== AUDIT 5: PredictionLocation orphans =====
    print("\n[AUDIT 5] Orphaned location records")
    orphan_locations = db.scalar(
        select(func.count(PredictionLocation.id))
        .outerjoin(ModelPrediction, ModelPrediction.id == PredictionLocation.prediction_id)
        .where(ModelPrediction.id.is_(None))
    )
    print(f"  Location records with no prediction: {orphan_locations}")

    # ===== AUDIT 6: Multiple PredictionLocations per prediction =====
    print("\n[AUDIT 6] Multiple location records per prediction")
    multi_loc = db.execute(
        select(PredictionLocation.prediction_id, func.count(PredictionLocation.id))
        .group_by(PredictionLocation.prediction_id)
        .having(func.count(PredictionLocation.id) > 1)
    ).all()
    print(f"  Predictions with >1 location record: {len(multi_loc)}")

    # ===== AUDIT 7: EXTERNAL_DISABLED and NO_RECORD =====
    print("\n[AUDIT 7] Unresolved location statuses (potential rescuable)")
    status_breakdown = db.execute(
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
    for status, count in sorted(status_breakdown, key=lambda x: -x[1]):
        print(f"  {status:25s} {count}")

    # ===== AUDIT 8: NO_RECORD complaints - these have NO location row at all =====
    print("\n[AUDIT 8] Complaints with NO PredictionLocation record")
    no_record = db.execute(
        select(ModelPrediction.id, RawSignal.raw_text)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.id.is_(None),
        )
    ).all()
    print(f"  Total with NO location record: {len(no_record)}")
    
    # Count how many of these could be resolved via gazetteer text scan
    import yaml
    GAZETTEER_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "surabaya_gazetteer.yaml")
    with open(GAZETTEER_PATH, "r", encoding="utf-8") as f:
        gaz = yaml.safe_load(f)
    alias_set = set()
    for place in gaz.get("places", []):
        alias_set.add(place["name"].lower())
        for alias in place.get("aliases", []):
            if len(alias) >= 4:
                alias_set.add(alias.lower())
    
    rescuable_no_record = 0
    for pred_id, raw_text in no_record:
        text_lower = (raw_text or "").lower()
        for alias in alias_set:
            if alias in text_lower:
                rescuable_no_record += 1
                break
    
    print(f"  Rescuable via text scan: {rescuable_no_record}")
    if rescuable_no_record > 0:
        print(f"  ACTION NEEDED: These need PredictionLocation records created!")

    # ===== AUDIT 9: RawSignal timestamps =====
    print("\n[AUDIT 9] Timestamp coverage")
    null_timestamps = db.scalar(
        select(func.count(RawSignal.id))
        .where(
            RawSignal.comment_created_at.is_(None),
            RawSignal.created_at.is_(None),
        )
    )
    print(f"  Signals with no timestamp at all: {null_timestamps}")

    # ===== AUDIT 10: Frontend JS validCoordinate check =====
    print("\n[AUDIT 10] Frontend validCoordinate() simulation")
    # validCoordinate checks: status RESOLVED or empty, lat/lon finite, in [-90,90]/[-180,180]
    resolved_locs = db.execute(
        select(PredictionLocation)
        .where(PredictionLocation.status == "RESOLVED")
    ).scalars().all()
    
    would_fail_js = 0
    for loc in resolved_locs:
        lat = loc.latitude
        lon = loc.longitude
        if lat is None or lon is None:
            would_fail_js += 1
        elif not (-90 <= lat <= 90 and -180 <= lon <= 180):
            would_fail_js += 1
    print(f"  RESOLVED locations that would fail JS validCoordinate: {would_fail_js}")

    # ===== SUMMARY =====
    print(f"\n{'=' * 75}")
    print("ULTRA-DEEP AUDIT COMPLETE")
    print(f"{'=' * 75}")
    
    total_complaints = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    )
    total_resolved = db.scalar(
        select(func.count(PredictionLocation.id))
        .join(ModelPrediction, ModelPrediction.id == PredictionLocation.prediction_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    )
    
    print(f"  Total complaints (selected): {total_complaints}")
    print(f"  Total RESOLVED locations: {total_resolved}")
    print(f"  Coverage: {round(total_resolved/total_complaints*100, 1) if total_complaints else 0}%")
    
    critical_issues = []
    if lost_by_max_id > 0:
        critical_issues.append(f"  {lost_by_max_id} complaints overwritten by MAX(id)")
    if null_complaint > 0:
        critical_issues.append(f"  {null_complaint} with is_complaint=NULL")
    if resolved_no_coords > 0:
        critical_issues.append(f"  {resolved_no_coords} RESOLVED without coordinates")
    if rescuable_no_record > 0:
        critical_issues.append(f"  {rescuable_no_record} can be rescued (no PredictionLocation)")
    if would_fail_js > 0:
        critical_issues.append(f"  {would_fail_js} would fail frontend display")
    
    if critical_issues:
        print("\nACTION ITEMS:")
        for issue in critical_issues:
            print(issue)
    else:
        print("\n  ALL CLEAR - No data loss detected!")
