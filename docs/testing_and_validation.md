# Pengujian dan validasi

## Hasil aktual 18 Juli 2026

| Pemeriksaan | Hasil |
|---|---|
| Legacy monitoring acceptance | 63/63 lulus pada runtime copy; memakai fake scraper, tanpa biaya Apify |
| Unified automated suite | 58/58 lulus (`python -m pytest -q`) |
| Fresh/idempotent migration | 2.609 raw signal, 470 prediksi legacy, 0 verified case; rerun tidak menggandakan data |
| Runtime preflight | Python, database/migrasi, Ollama/model, dan konfigurasi Apify diperiksa |
| Sahabat-AI aktual | Dua inference kontras lulus dengan model primer tanpa fallback: keluhan jalan + lokasi literal `Jalan Ngagel` (55,0 detik), dan `ga macet` ditolak sebagai bukan keluhan (9,9 detik) |
| Geospatial aktual | Gazetteer lokal dan Nominatim menghasilkan kandidat di Surabaya; hasil tidak pasti tidak diberi koordinat fallback |
| AI state/batch | Persistensi toggle, batch manual, progress, dan pemilihan `NOT_REQUESTED` diuji |
| Acquisition contract | Source CRUD, discovery mock, deduplikasi dua run, AI OFF/ON, usage, biaya, dan error path diuji |
| Analytics contract | Filter, hitungan tanpa double-count, detail, map point valid, dan pagination diuji |

Suite juga mempertahankan beberapa test kontrak lifecycle lama untuk memastikan kompatibilitas backend tidak rusak. Kontrak tersebut bukan navigasi atau workflow UI mitra saat ini.

## Checklist acceptance runtime

Gunakan database QA/salinan untuk pengujian yang dapat mengubah data. Jangan menekan acquisition live tanpa token, kuota, dan izin yang jelas.

1. `run_surabayasambat.bat` menyelesaikan preflight dan membuka satu aplikasi.
2. **Monitoring Data** memuat sumber, status AI, usage, history, post, komentar, dan settings tanpa 404.
3. **Ambil Data Terbaru** menampilkan tahap dan progress; stop menghentikan run secara aman.
4. AI OFF menyimpan komentar baru sebagai `NOT_REQUESTED` tanpa memanggil provider.
5. AI ON menyimpan komentar baru sebagai `PENDING` dan scheduler menganalisisnya.
6. **Analisis Data Sekarang** memproses batch data lama dan menampilkan berhasil/gagal/fallback.
7. Refresh tidak mengubah status AI atau monitoring settings.
8. **Analisis Masalah** menampilkan kartu, enam grafik Chart.js, peta Leaflet, urgent list, tabel, pagination, dan detail evidence.
9. Hari Ini/7 Hari/30 Hari/tanggal khusus, kategori, urgency, dan search memperbarui seluruh komponen dari filter yang sama.
10. Marker hanya berasal dari koordinat `RESOLVED`; `APPROXIMATE_STREET`, `AREA_ONLY`, `AMBIGUOUS`, dan kegagalan geocoder tidak dipaksakan menjadi titik. Cluster/legend membedakan urgency dan heatmap hanya memakai titik AI terkini yang dapat diaudit.
11. Console browser bersih dari error dan backend tidak menghasilkan traceback.
12. Ollama dimatikan saat acquisition mock/live berjalan: scraping harus tetap menyimpan data.
13. Geocoder dibuat gagal: record harus tetap tanpa koordinat dan tidak muncul sebagai marker pusat kota.

## Perintah reproduksi

```powershell
python -m compileall -q app scripts run.py
python -m pytest -q
python scripts\migrate_old_data.py
python scripts\migrate_old_data.py
python scripts\runtime_preflight.py
```

Untuk smoke inference primer, pastikan `ollama list` menampilkan `csalab/sahabatai1:llama3_instruct_Q4_K_M`. Inference model lokal dapat memerlukan waktu puluhan detik hingga menit pada CPU; jangan menyimpulkan hang hanya karena request tidak selesai seketika.

## Batas validasi

- Belum ada gold annotation multi-reviewer; precision/recall/F1 dan inter-annotator agreement tidak boleh diklaim.
- Instagram/account publik adalah sumber studi kasus dan tidak merepresentasikan seluruh warga Surabaya.
- Apify live scrape belum divalidasi pada sesi ini karena token aktif tidak dikonfigurasi dan request dapat memakai kuota/biaya. Adapter, mock, deduplikasi, serta error path telah diuji.
- PostgreSQL, multi-worker, deployment publik, autentikasi production, load test, dan kebijakan retensi organisasi belum divalidasi.
- Satu smoke inference bukan benchmark latency atau kualitas model.
- Angka kategori legacy tidak boleh dicampur dengan KPI AI terkini. Kartu kategori memakai faceted count agar filter aktif tidak membuat semua kartu saudara tampak nol.

Simpan screenshot browser, log server, dan payload diagnosis tanpa token/data rahasia untuk setiap acceptance run aktual. Jangan mengganti hasil yang belum diuji dengan klaim “lulus”.
