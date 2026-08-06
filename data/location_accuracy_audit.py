"""
LOCATION ACCURACY AUDIT
Verify every resolved location's coordinates actually match the location name.
Cross-check: raw_text mention → matched alias → gazetteer name → coordinates.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import yaml
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app.database.models import ModelPrediction, PredictionLocation, RawSignal
from math import radians, sin, cos, sqrt, atan2

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "surabayasambat_unified.db")
GAZETTEER_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "surabaya_gazetteer.yaml")

# Haversine distance in km
def haversine(lat1, lon1, lat2, lon2):
    R = 6371
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat/2)**2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon/2)**2
    return R * 2 * atan2(sqrt(a), sqrt(1-a))

# Known Surabaya reference points for validation
KNOWN_LOCATIONS = {
    "Wonokromo": (-7.2975, 112.7388),
    "Tanjung Perak": (-7.2200, 112.7333),
    "Gubeng": (-7.2719, 112.7508),
    "Suramadu": (-7.1900, 112.7800),
    "Kenjeran": (-7.2300, 112.7900),
    "Rungkut": (-7.3233, 112.7700),
    "Wiyung": (-7.3167, 112.7000),
    "Lakarsantri": (-7.3167, 112.6500),
    "Benowo": (-7.2333, 112.6333),
    "Tegalsari": (-7.2750, 112.7350),
    "Sawahan": (-7.2667, 112.7250),
    "Dukuh Pakis": (-7.2917, 112.7167),
    "Gayungan": (-7.3250, 112.7333),
    "Sukolilo": (-7.2900, 112.7850),
    "Mulyorejo": (-7.2667, 112.7867),
}

with open(GAZETTEER_PATH, "r", encoding="utf-8") as f:
    gaz = yaml.safe_load(f)

# Build reverse lookup: name -> (lat, lon)
gaz_coords = {}
for place in gaz.get("places", []):
    gaz_coords[place["name"].lower()] = (place["latitude"], place["longitude"], place.get("type", "area"))
    for alias in place.get("aliases", []):
        gaz_coords[alias.lower()] = (place["latitude"], place["longitude"], place.get("type", "area"))

engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)

print("=" * 80)
print("LOCATION ACCURACY AUDIT")
print("=" * 80)

# Step 1: Validate gazetteer coordinates against known reference points
print("\n[1] GAZETTEER COORDINATE VALIDATION")
print("    Checking if gazetteer coordinates are near known reference points...\n")

suspicious_entries = []
for place in gaz.get("places", []):
    name = place["name"]
    lat = place["latitude"]
    lon = place["longitude"]
    
    # Find closest known reference point
    min_dist = float("inf")
    closest = ""
    for ref_name, (ref_lat, ref_lon) in KNOWN_LOCATIONS.items():
        dist = haversine(lat, lon, ref_lat, ref_lon)
        if dist < min_dist:
            min_dist = dist
            closest = ref_name
    
    # Check if the name contains the reference name (or vice versa) 
    # but coordinates are far from it
    for ref_name, (ref_lat, ref_lon) in KNOWN_LOCATIONS.items():
        ref_lower = ref_name.lower()
        name_lower = name.lower()
        if ref_lower in name_lower or name_lower in ref_lower:
            dist = haversine(lat, lon, ref_lat, ref_lon)
            if dist > 3.0:  # More than 3km from its namesake
                suspicious_entries.append(
                    f"  SUSPICIOUS: '{name}' ({lat}, {lon}) is {dist:.1f}km from {ref_name} ({ref_lat}, {ref_lon})"
                )

if suspicious_entries:
    print("  FOUND SUSPICIOUS COORDINATES:")
    for entry in suspicious_entries:
        print(entry)
else:
    print("  All gazetteer entries look geographically correct!")

# Step 2: Check every resolved location in the database
print(f"\n[2] RESOLVED LOCATION ACCURACY CHECK")
print("    Verifying each match: raw_text -> alias -> coordinates\n")

with Session(engine) as db:
    resolved = db.execute(
        select(ModelPrediction, RawSignal, PredictionLocation)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .join(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    ).all()

    total = len(resolved)
    correct = 0
    mismatches = []
    false_positives = []
    
    for pred, sig, loc in resolved:
        raw_text = (sig.raw_text or "").lower()
        matched_alias = (loc.raw_location_text or "").lower()
        display_name = loc.display_name or ""
        lat = loc.latitude
        lon = loc.longitude
        provider = loc.provider or ""
        
        # Check 1: Does the matched alias actually appear in raw_text?
        if matched_alias and matched_alias not in raw_text:
            false_positives.append({
                "pred_id": pred.id,
                "alias": matched_alias,
                "display": display_name,
                "text": (sig.raw_text or "")[:100],
                "issue": "Alias NOT found in raw_text!"
            })
            continue
        
        # Check 2: Are there MULTIPLE location names in the text?
        # The system should pick the MOST SPECIFIC one (longest alias)
        found_locations = []
        for alias, (a_lat, a_lon, a_type) in gaz_coords.items():
            if len(alias) >= 5 and alias in raw_text:
                dist = haversine(lat, lon, a_lat, a_lon) if lat and lon else 0
                found_locations.append((alias, a_lat, a_lon, dist))
        
        if len(found_locations) > 1:
            # Check if the selected location is the most specific
            far_alternatives = [
                (alias, dist) for alias, a_lat, a_lon, dist in found_locations
                if dist > 3.0 and alias != matched_alias
            ]
            if far_alternatives:
                # There's another location name in the text that's far from selected
                # This could mean wrong location was picked
                for alt_alias, alt_dist in far_alternatives:
                    if len(alt_alias) > len(matched_alias):
                        # A MORE specific (longer) alias was ignored!
                        mismatches.append({
                            "pred_id": pred.id,
                            "selected": matched_alias,
                            "selected_display": display_name,
                            "better_match": alt_alias,
                            "distance_km": alt_dist,
                            "text": (sig.raw_text or "")[:120],
                        })
        
        correct += 1

    print(f"  Total resolved: {total}")
    print(f"  Correct matches: {correct}")
    print(f"  False positives (alias not in text): {len(false_positives)}")
    print(f"  Potentially wrong location picked: {len(mismatches)}")
    
    if false_positives:
        print(f"\n  FALSE POSITIVES (alias NOT found in raw_text):")
        for fp in false_positives[:5]:
            print(f"    pred={fp['pred_id']} alias='{fp['alias']}' display='{fp['display']}'")
            print(f"      text: {fp['text']}...")
    
    if mismatches:
        print(f"\n  POTENTIALLY WRONG LOCATION PICKED:")
        for mm in mismatches[:10]:
            print(f"    pred={mm['pred_id']}: selected '{mm['selected']}' ({mm['selected_display']})")
            print(f"      But '{mm['better_match']}' is also in text ({mm['distance_km']:.1f}km away)")
            print(f"      text: {mm['text']}...")

# Step 3: Sample check - show 15 random resolved locations for manual verification
print(f"\n[3] SAMPLE VERIFICATION (15 random resolved locations)")
print("    Verify: does the pin location match what the comment says?\n")

import random
with Session(engine) as db:
    all_resolved = db.execute(
        select(ModelPrediction, RawSignal, PredictionLocation)
        .join(RawSignal, RawSignal.id == ModelPrediction.signal_id)
        .join(PredictionLocation, PredictionLocation.prediction_id == ModelPrediction.id)
        .where(
            ModelPrediction.selected_as_candidate.is_(True),
            ModelPrediction.is_complaint.is_(True),
            PredictionLocation.status == "RESOLVED",
        )
    ).all()
    
    samples = random.sample(all_resolved, min(15, len(all_resolved)))
    for i, (pred, sig, loc) in enumerate(samples, 1):
        print(f"  [{i:2d}] {loc.display_name}")
        print(f"       Koordinat: {loc.latitude}, {loc.longitude}")
        print(f"       Match: '{loc.raw_location_text}' (provider: {loc.provider})")
        text_snippet = (sig.raw_text or "")[:100].replace("\n", " ")
        print(f"       Komentar: {text_snippet}...")
        print()
