"""Check EXTERNAL_DISABLED and NO_MENTION locations for rescue opportunities."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
GAZETTEER_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "surabaya_gazetteer.yaml")

with open(GAZETTEER_PATH, "r", encoding="utf-8") as f:
    gaz = yaml.safe_load(f)

alias_map = {}
for place in gaz.get("places", []):
    name = place["name"]
    lat = place["latitude"]
    lon = place["longitude"]
    ptype = place.get("type", "area")
    alias_map[name.lower()] = (name, lat, lon, ptype)
    for alias in place.get("aliases", []):
        if len(alias) >= 4:
            alias_map[alias.lower()] = (name, lat, lon, ptype)

sorted_aliases = sorted(alias_map.keys(), key=len, reverse=True)

engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

with Session(engine) as db:
    # Get EXTERNAL_DISABLED and NO_MENTION complaints
    rows = db.execute(
        select(ModelPrediction, RawSignal, PredictionLocation)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .join(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status.in_(["EXTERNAL_DISABLED", "NO_MENTION"]),
        )
    ).all()

    print(f"Checking {len(rows)} EXTERNAL_DISABLED + NO_MENTION complaints...")
    
    rescued = 0
    rescued_samples = []
    
    for pred, sig, loc in rows:
        raw_text = (sig.raw_text or "").lower()
        for alias in sorted_aliases:
            if alias in raw_text:
                canonical, lat, lon, ptype = alias_map[alias]
                # Rescue!
                loc.raw_location_text = alias
                loc.normalized_location_text = alias.lower()
                loc.status = "RESOLVED"
                loc.display_name = f"{canonical}, Kota Surabaya"
                loc.latitude = lat
                loc.longitude = lon
                loc.confidence = 0.80
                loc.provider = "deep_text_scan"
                loc.match_type = ptype
                loc.administrative_boundary = "Kota Surabaya"
                rescued += 1
                if len(rescued_samples) < 5:
                    rescued_samples.append(f"  pred={pred.id} [{canonical}] text: {sig.raw_text[:80]}...")
                break
    
    db.commit()
    
    print(f"\nRescued: {rescued} locations from EXTERNAL_DISABLED/NO_MENTION")
    if rescued_samples:
        print("Samples:")
        for s in rescued_samples:
            print(s)
    
    # Final count
    total_resolved = db.scalar(
        select(func.count(PredictionLocation.id))
        .join(ModelPrediction, ModelPrediction.id == PredictionLocation.prediction_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    )
    print(f"\nTotal RESOLVED locations now: {total_resolved}")
