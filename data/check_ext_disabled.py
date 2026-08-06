import sqlite3, sys, io, json
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

conn = sqlite3.connect(r'c:\Documents\KULIAH\SEMESTER 6\PROJECT\Website Dashboard Utama\surabayasambat_unified\data\surabayasambat_unified.db')
c = conn.cursor()

print("=== EXTERNAL_DISABLED - raw location texts ===")
c.execute("""
    SELECT pl.raw_location_text, pl.normalized_location_text, mp.location_mentions_json
    FROM prediction_locations pl
    JOIN model_predictions mp ON mp.id = pl.prediction_id
    WHERE pl.status = 'EXTERNAL_DISABLED'
    ORDER BY pl.raw_location_text
""")
seen = set()
for r in c.fetchall():
    raw = r[0] or "(None)"
    norm = r[1] or "(None)"
    key = norm
    if key not in seen:
        seen.add(key)
        # Try to parse mentions to show the actual text AI extracted
        try:
            mentions = json.loads(r[2] or "[]")
            mention_text = mentions[0].get("text", "") if mentions else ""
        except:
            mention_text = ""
        print(f"  norm: {norm}  |  raw: {raw}  |  mention: {mention_text[:80]}")

print(f"\n  Total unique: {len(seen)}")
