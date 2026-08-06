"""
FINAL COMPLETENESS CHECK - trace exact numbers through the entire pipeline
"""
import sys, os, json, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

print("=" * 70)
print("FINAL PIPELINE TRACE - Database vs API vs Frontend")
print("=" * 70)

with Session(engine) as db:
    # === DATABASE GROUND TRUTH ===
    # 1. What _latest_prediction_subquery returns
    latest_subq = (
        select(
            ModelPrediction.signal_id,
            func.max(ModelPrediction.id).label("pred_id"),
        )
        .where(ModelPrediction.selected_as_candidate.is_(True))
        .group_by(ModelPrediction.signal_id)
        .subquery()
    )
    
    # 2. How many complaints after joining with latest subquery
    db_complaints = db.scalar(
        select(func.count(ModelPrediction.id))
        .join(latest_subq, ModelPrediction.id == latest_subq.c.pred_id)
        .where(ModelPrediction.is_complaint.is_(True))
    )
    
    # 3. How many have RESOLVED locations
    db_resolved = db.scalar(
        select(func.count(ModelPrediction.id))
        .join(latest_subq, ModelPrediction.id == latest_subq.c.pred_id)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    )
    
    # 4. Urgency breakdown
    db_urgencies = db.execute(
        select(ModelPrediction.urgency, func.count())
        .join(latest_subq, ModelPrediction.id == latest_subq.c.pred_id)
        .where(ModelPrediction.is_complaint.is_(True))
        .group_by(ModelPrediction.urgency)
    ).all()
    
    # 5. Category breakdown  
    db_categories = db.execute(
        select(ModelPrediction.category, func.count())
        .join(latest_subq, ModelPrediction.id == latest_subq.c.pred_id)
        .where(ModelPrediction.is_complaint.is_(True))
        .group_by(ModelPrediction.category)
    ).all()

    print(f"\n[DB GROUND TRUTH]")
    print(f"  Complaints (via latest subquery): {db_complaints}")
    print(f"  RESOLVED locations:               {db_resolved}")
    print(f"  Urgencies:")
    db_urgent_total = 0
    for urg, cnt in sorted(db_urgencies, key=lambda x: -x[1]):
        marker = "*" if urg in ("critical", "high") else " "
        print(f"    {marker} {urg or 'NULL':15s} {cnt}")
        if urg in ("critical", "high"):
            db_urgent_total += cnt
    print(f"  → Total urgent (critical+high): {db_urgent_total}")
    print(f"  Categories:")
    db_cat_total = 0
    for cat, cnt in sorted(db_categories, key=lambda x: -x[1]):
        print(f"    {cat or 'NULL':45s} {cnt}")
        db_cat_total += cnt
    print(f"  → Total categorized: {db_cat_total}")

# === API CHECK ===
try:
    api_data = json.loads(urllib.request.urlopen(
        'http://127.0.0.1:8000/api/analytics/dashboard?period=all&quality=all&page=1&per_page=20'
    ).read())
    
    m = api_data['metrics']
    items = api_data['table']['items']
    map_pts = api_data['map_points']
    urgent = api_data['urgent_items']
    
    print(f"\n[API RESPONSE]")
    print(f"  total_problems:      {m['total_problems']}")
    print(f"  located:             {m['located']}")
    print(f"  urgent:              {m['urgent']}")
    print(f"  analyzed_comments:   {m['analyzed_comments']}")
    print(f"  map_points count:    {len(map_pts)}")
    print(f"  urgent_items count:  {len(urgent)}")
    print(f"  table items count:   {len(items)}")
    
    # Check if all map_points have valid lat/lon
    map_invalid = 0
    for pt in map_pts:
        loc = pt.get('location', {})
        if loc.get('latitude') is None or loc.get('longitude') is None:
            map_invalid += 1
    print(f"  map_points without coords: {map_invalid}")
    
    # Check categories
    cat_total = sum(c['count'] for c in api_data['category_distribution'])
    print(f"  Category sum:        {cat_total}")
    for c in api_data['category_distribution']:
        print(f"    {c['label']:45s} {c['count']}")
    
    # === CROSS-CHECK ===
    print(f"\n[CROSS-CHECK: DB vs API]")
    checks = [
        ("Total complaints", db_complaints, m['total_problems']),
        ("RESOLVED locations", db_resolved, m['located']),
        ("Urgent (critical+high)", db_urgent_total, m['urgent']),
        ("Map points", db_resolved, len(map_pts)),
        ("Category sum", db_cat_total, cat_total),
    ]
    all_pass = True
    for label, db_val, api_val in checks:
        status = "PASS" if db_val == api_val else "FAIL"
        if status == "FAIL":
            all_pass = False
        print(f"  {status}: {label:30s} DB={db_val:5d}  API={api_val:5d}")
    
    if all_pass:
        print(f"\n  ALL CHECKS PASSED! Zero data loss from DB to API.")
    else:
        print(f"\n  SOME CHECKS FAILED! Data loss detected!")

except Exception as e:
    print(f"\n[API CHECK FAILED] {e}")
    print("  Make sure server is running on port 8000")
