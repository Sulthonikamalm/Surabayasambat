import urllib.request, json

data = json.loads(urllib.request.urlopen(
    'http://127.0.0.1:8000/api/analytics/dashboard?period=all&quality=all&page=1&per_page=5'
).read())

m = data['metrics']
print("=== DASHBOARD METRICS (setelah deep scan) ===")
print(f"  Total masalah:        {m['total_problems']}")
print(f"  Lokasi ter-resolve:   {m['located']}")
print(f"  Lokasi unik:          {m['unique_locations']}")
print(f"  Cakupan lokasi:       {m['location_coverage_percent']}%")
print(f"  Komentar dianalisis:  {m['analyzed_comments']}")
print(f"  Mendesak:             {m['urgent']}")
print(f"  Map points:           {len(data['map_points'])}")
print()
print("=== KATEGORI ===")
for c in data['category_distribution']:
    print(f"  {c['label']}: {c['count']}")
print()
print("=== LOKASI FUNNEL ===")
lf = data['location_funnel']
for k, v in lf.items():
    print(f"  {k}: {v}")
