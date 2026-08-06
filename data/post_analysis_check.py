"""Post-analysis automatic consistency check and rescue.

This module provides a function that can be called after any analysis batch
to ensure no data is lost. It:
1. Rescues hidden complaints (selected_as_candidate=False but is_complaint=True)
   for signals that have NO other selected prediction
2. Runs deep text scan on new complaints without resolved locations
3. Logs a summary

Can be imported and called from the scheduler, or run standalone.
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session

from app.database.models import ModelPrediction, PredictionLocation, RawSignal

logger = logging.getLogger(__name__)


def _load_alias_index(project_root: str | None = None) -> list[tuple[str, dict]]:
    """Build sorted alias index from gazetteer."""
    if project_root is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(project_root, "config", "surabaya_gazetteer.yaml")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        gaz = yaml.safe_load(f)
    index = []
    for place in gaz.get("places", []):
        names = [place.get("name", ""), *(place.get("aliases") or [])]
        for name in names:
            if name and len(name) >= 4:
                index.append((name.lower(), place))
    index.sort(key=lambda x: len(x[0]), reverse=True)
    return index


def post_analysis_check(db: Session, project_root: str | None = None) -> dict:
    """Run after analysis batch to rescue any lost data.
    
    Returns a summary dict with counts of actions taken.
    """
    results = {
        "rescued_complaints": 0,
        "locations_resolved": 0,
        "total_complaints": 0,
        "total_resolved": 0,
    }

    # === STEP 1: Rescue hidden complaints ===
    # Find signals that have NO selected_as_candidate prediction at all
    signals_with_selected = set(db.scalars(
        select(ModelPrediction.signal_id)
        .where(ModelPrediction.selected_as_candidate.is_(True))
    ).all())

    hidden_complaints = db.execute(
        select(ModelPrediction)
        .where(
            ModelPrediction.selected_as_candidate.is_(False),
            ModelPrediction.is_complaint.is_(True),
        )
        .order_by(ModelPrediction.signal_id, ModelPrediction.id.desc())
    ).scalars().all()

    promoted_signals = set()
    for pred in hidden_complaints:
        if pred.signal_id in signals_with_selected:
            continue
        if pred.signal_id in promoted_signals:
            continue
        pred.selected_as_candidate = True
        promoted_signals.add(pred.signal_id)
        results["rescued_complaints"] += 1

    if results["rescued_complaints"] > 0:
        db.flush()
        logger.info("Rescued %d hidden complaints", results["rescued_complaints"])

    if project_root is None:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    
    # === STEP 2: Deep text scan for unresolved locations ===
    unresolved = db.execute(
        select(ModelPrediction, RawSignal, PredictionLocation)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .outerjoin(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    ).all()

    # Instantiate service to use its improved matching logic
    from app.modules.geospatial.service import GeospatialService
    
    from pathlib import Path
    _proj_root = Path(project_root)
    class DummySettings:
        project_root = _proj_root
        external_geocoding_enabled = False
        
    geo_service = GeospatialService(db, DummySettings(), external_enabled=False)

    for pred, sig, loc in unresolved:
            if loc and loc.status == "RESOLVED":
                continue
            
            best_match = geo_service._find_location_in_raw_text(sig.raw_text or "")
            if best_match is None:
                continue

            alias_text, entry = best_match
            match_type = {"street": "street", "area": "area", "landmark": "landmark"}.get(
                entry.get("type", "area"), "area"
            )

            if loc is None:
                loc = PredictionLocation(
                    prediction_id=pred.id,
                    raw_location_text=alias_text,
                    normalized_location_text=alias_text.lower(),
                    status="RESOLVED",
                    display_name=f"{entry['name']}, Kota Surabaya",
                    latitude=float(entry["latitude"]),
                    longitude=float(entry["longitude"]),
                    confidence=0.80,
                    provider="deep_text_scan",
                    match_type=match_type,
                    administrative_boundary="Kota Surabaya",
                )
                db.add(loc)
            else:
                loc.raw_location_text = alias_text
                loc.normalized_location_text = alias_text.lower()
                loc.status = "RESOLVED"
                loc.display_name = f"{entry['name']}, Kota Surabaya"
                loc.latitude = float(entry["latitude"])
                loc.longitude = float(entry["longitude"])
                loc.confidence = 0.80
                loc.provider = "deep_text_scan"
                loc.match_type = match_type
                loc.administrative_boundary = "Kota Surabaya"
            
            results["locations_resolved"] += 1

    if results["locations_resolved"] > 0:
        logger.info("Deep text scan resolved %d locations", results["locations_resolved"])

    db.commit()

    # === STEP 3: Final counts ===
    results["total_complaints"] = db.scalar(
        select(func.count(ModelPrediction.id))
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
        )
    ) or 0
    results["total_resolved"] = db.scalar(
        select(func.count(PredictionLocation.id))
        .join(ModelPrediction, ModelPrediction.id == PredictionLocation.prediction_id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    ) or 0

    logger.info(
        "Post-analysis check: %d complaints, %d resolved locations, "
        "%d rescued, %d new locations",
        results["total_complaints"],
        results["total_resolved"],
        results["rescued_complaints"],
        results["locations_resolved"],
    )
    return results


# === Standalone mode ===
if __name__ == "__main__":
    DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
    engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    
    with Session(engine) as db:
        result = post_analysis_check(db)
        print(f"\n=== POST-ANALYSIS CHECK RESULTS ===")
        print(f"  Rescued complaints:    {result['rescued_complaints']}")
        print(f"  Locations resolved:    {result['locations_resolved']}")
        print(f"  Total complaints:      {result['total_complaints']}")
        print(f"  Total resolved locs:   {result['total_resolved']}")
        print(f"  Coverage: {round(result['total_resolved']/result['total_complaints']*100, 1) if result['total_complaints'] else 0}%")
