# Arsitektur runtime terpadu

## Batas sistem

SurabayaSambat berjalan sebagai satu modular monolith FastAPI: satu proses, satu lifecycle, satu konfigurasi, satu database SQLAlchemy, satu acquisition coordinator, dan satu analysis scheduler. Frontend HTML/CSS/JavaScript disajikan oleh aplikasi yang sama; tidak ada framework frontend atau service tambahan.

```mermaid
flowchart LR
    A["Daftar akun sumber"] --> B["Discovery post"]
    B --> C["Relevance + queue"]
    C --> D["Scraping komentar"]
    D --> E["Deduplikasi + RawSignal"]
    E --> F{"AI aktif?"}
    F -->|"tidak"| G["NOT_REQUESTED"]
    F -->|"ya"| H["PENDING"]
    G -->|"Analisis Data Sekarang"| H
    H --> I["Sahabat-AI + JSON Schema ketat"]
    I --> V["Grounding + kalibrasi + selective verifier"]
    V --> Q{"Bukti cukup?"}
    Q -->|"ya"| J["ModelPrediction tepercaya"]
    Q -->|"tidak"| R["Review / abstain / fallback audit"]
    J --> K["Ekstraksi teks lokasi"]
    K --> L["Geospatial: kandidat + validasi Surabaya"]
    L --> M["Analytics kanonik"]
    M --> N["Chart.js + Leaflet + tabel + detail"]
```

## Modul aktif

- `app/modules/acquisition/` — sumber, discovery, relevance, queue, scraping, deduplikasi, progress, stop, riwayat, penggunaan, biaya, dan monitoring otomatis.
- `app/modules/signals/` — bukti komentar asli, provenance, hash, serta status analisis.
- `app/modules/intelligence/` — provider Sahabat-AI, constrained schema, evidence grounding, kalibrasi kategori/urgensi, selective verifier, abstention, circuit breaker, fallback, prediksi, dan scheduler.
- `app/modules/system/` — status AI persisten, batch **Analisis Data Sekarang**, pusat audit komentar, dan feedback mitra.
- `app/modules/geospatial/` — normalisasi teks lokasi, gazetteer, Nominatim opsional, validasi wilayah, ranking, confidence, dan penyimpanan hasil.
- `app/modules/analytics/` — dataset kanonik yang menyuplai kartu, distribusi, tren, peta, urgent list, tabel, dan detail.
- `app/web/` — tiga tampilan: Analisis Masalah, Monitoring Data, dan Analisis AI.

## Invariant data

1. `RawSignal` mempertahankan teks sumber, hash deduplikasi, waktu, account, post, serta provenance.
2. AI menghasilkan `ModelPrediction`; prediksi tidak mengubah teks sumber dan tidak dianggap verifikasi kondisi lapangan.
3. Data baru menjadi `PENDING` hanya saat AI aktif. Saat AI tidak aktif, data tetap `NOT_REQUESTED`.
4. Data lama tidak otomatis dipromosikan; batch manual adalah tindakan eksplisit dan terukur.
5. Sahabat-AI tidak menghasilkan latitude/longitude. Koordinat hanya berasal dari modul geospatial.
6. Hanya `PredictionLocation.status == RESOLVED` yang presisi dan valid dapat masuk `map_points`.
7. Analytics memilih satu prediksi kandidat terbaru per signal agar tidak terjadi double-count.
8. Database adalah source of truth runtime; CSV legacy hanya menjadi input migrasi/audit.
9. Hanya hasil primer schema-valid yang dipromosikan sebagai kandidat tepercaya; fallback disimpan untuk audit dengan status `REVIEW_REQUIRED`.
10. Kegagalan schema/grounding adalah masalah mutu keluaran dan tidak membuka circuit infrastruktur; hanya timeout/koneksi/runtime yang memengaruhi circuit.

## Failure containment

Acquisition dan intelligence dipisahkan pada batas transaksi. Jika Ollama gagal, komentar yang berhasil diambil tetap tersimpan. Jika geocoder gagal, prediksi tetap tersedia tanpa koordinat. Jika satu post atau komentar gagal, run mencatat kegagalan dan melanjutkan item lain bila aman.

Scheduler hanya mengklaim batch kecil dan coordinator membatasi satu run aktif. Startup memulihkan run analisis yang terputus agar signal tidak tertinggal pada status `RUNNING` tanpa pemilik.

Provider mempunyai semaphore inferensi, retry terbatas, timeout, dan circuit `CLOSED → OPEN → HALF_OPEN`. Semua jalur mencatat status; sistem tidak mengisi koordinat atau masalah palsu untuk membuat dashboard tampak lengkap.

## Source of truth dan migrasi

Alembic mengelola skema SQLite. Konfigurasi `DATABASE_URL` dapat diarahkan ke backend SQLAlchemy lain, tetapi runtime yang diuji adalah SQLite lokal satu proses. Baseline legacy tetap read-only; migrator idempoten mengisi database target dan mempertahankan provenance.

Endpoint dashboard kanonik adalah `GET /api/analytics/dashboard`. Endpoint kompatibilitas lama tetap dapat tersedia untuk klien lama, tetapi frontend baru mengambil kartu, grafik, peta, urgent list, dan tabel dari kontrak kanonik tersebut.
