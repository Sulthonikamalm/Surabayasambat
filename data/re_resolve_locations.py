"""Re-resolve ALL prediction locations using the updated gazetteer + normalization.

Runs purely locally (no Nominatim calls needed for gazetteer hits).
"""
import asyncio
import sys
import os

# Make sure the project root is on the path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import ModelPrediction, PredictionLocation
from app.modules.geospatial.service import GeospatialService


DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "surabayasambat_unified.db",
)

async def main():
    engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
    settings = Settings()

    with Session(engine) as db:
        # Get ALL complaints that have location mentions
        complaints = db.scalars(
            select(ModelPrediction).where(
                ModelPrediction.is_complaint == True,
                ModelPrediction.location_mentions_json.isnot(None),
                ModelPrediction.location_mentions_json != "[]",
                ModelPrediction.location_mentions_json != "null",
            )
        ).all()

        print(f"Found {len(complaints)} complaints with location mentions to re-resolve")

        geo = GeospatialService(
            db=db,
            settings=settings,
            external_enabled=False,  # Local gazetteer only - FREE
        )

        resolved = 0
        not_found = 0
        no_mention = 0
        other = 0

        for i, pred in enumerate(complaints):
            result = await geo.resolve_prediction(pred)
            if result:
                if result.status == "RESOLVED":
                    resolved += 1
                elif result.status == "NOT_FOUND":
                    not_found += 1
                elif result.status == "NO_MENTION":
                    no_mention += 1
                else:
                    other += 1

            if (i + 1) % 25 == 0 or (i + 1) == len(complaints):
                print(f"  Progress: {i+1}/{len(complaints)} | RESOLVED: {resolved} | NOT_FOUND: {not_found} | NO_MENTION: {no_mention} | other: {other}")

        print(f"\n=== FINAL RESULTS ===")
        print(f"  RESOLVED: {resolved}")
        print(f"  NOT_FOUND: {not_found}")
        print(f"  NO_MENTION: {no_mention}")
        print(f"  Other: {other}")
        print(f"\nDone! Database updated in-place.")


if __name__ == "__main__":
    asyncio.run(main())
