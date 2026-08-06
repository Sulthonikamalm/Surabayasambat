import sqlite3, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

conn = sqlite3.connect(r'c:\Documents\KULIAH\SEMESTER 6\PROJECT\Website Dashboard Utama\surabayasambat_unified\data\surabayasambat_unified.db')
c = conn.cursor()

print("=== LOCATION STATUS BREAKDOWN ===")
c.execute('SELECT status, COUNT(*) FROM prediction_locations GROUP BY status')
for r in c.fetchall():
    print(f"  {r[0]}: {r[1]}")

print("\n=== APPROXIMATE_STREET (has coords but old status) ===")
c.execute("SELECT raw_location_text, latitude, longitude FROM prediction_locations WHERE status='APPROXIMATE_STREET'")
for r in c.fetchall():
    print(f"  {r[0]} -> ({r[1]}, {r[2]})")

print("\n=== AREA_ONLY (has coords but old status) ===")
c.execute("SELECT raw_location_text, latitude, longitude FROM prediction_locations WHERE status='AREA_ONLY'")
for r in c.fetchall():
    print(f"  {r[0]} -> ({r[1]}, {r[2]})")

print("\n=== RESOLVED ===")
c.execute("SELECT raw_location_text, latitude, longitude FROM prediction_locations WHERE status='RESOLVED'")
for r in c.fetchall():
    print(f"  {r[0]} -> ({r[1]}, {r[2]})")

print("\n=== AMBIGUOUS ===")
c.execute("SELECT raw_location_text, normalized_location_text FROM prediction_locations WHERE status='AMBIGUOUS'")
for r in c.fetchall():
    print(f"  raw: {r[0]}  |  norm: {r[1]}")

print("\n=== Complaints with location_mentions but NO prediction_location ===")
c.execute("""
    SELECT mp.id, mp.location_mentions_json
    FROM model_predictions mp
    LEFT JOIN prediction_locations pl ON pl.prediction_id = mp.id
    WHERE mp.is_complaint = 1
      AND mp.location_mentions_json IS NOT NULL
      AND mp.location_mentions_json != '[]'
      AND pl.id IS NULL
    LIMIT 15
""")
for r in c.fetchall():
    print(f"  pred_id={r[0]}: {r[1][:200]}")

print("\n=== Total complaints with location mentions ===")
c.execute("""
    SELECT COUNT(*) FROM model_predictions
    WHERE is_complaint = 1
      AND location_mentions_json IS NOT NULL
      AND location_mentions_json != '[]'
      AND location_mentions_json != 'null'
""")
print(f"  {c.fetchone()[0]}")

print("\n=== Total complaints WITHOUT location mentions ===")
c.execute("""
    SELECT COUNT(*) FROM model_predictions
    WHERE is_complaint = 1
      AND (location_mentions_json IS NULL OR location_mentions_json = '[]' OR location_mentions_json = 'null')
""")
print(f"  {c.fetchone()[0]}")
