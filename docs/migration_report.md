# Laporan Discovery dan Audit Migrasi

Tanggal audit: 17 Juli 2026  
Ruang lingkup: `surabayasambat_demo_monitoring/` dan `Website Dashboard Utama/`  
Status: Fase 0 (read-only discovery) selesai sebelum kode lama diubah.

## 1. Current architecture

Sistem lama terdiri dari dua aplikasi yang dijalankan terpisah.

1. `surabayasambat_demo_monitoring` adalah aplikasi Flask 3 + Flask-SocketIO. Aplikasi melakukan discovery post Instagram/Facebook melalui Apify, memberi relevance score, mengantrekan post, mengambil komentar, melakukan deduplikasi SHA-256, memberi tag baseline, lalu menulis CSV/JSON.
2. `Website Dashboard Utama` adalah aplikasi FastAPI + SQLAlchemy + APScheduler. Aplikasi membaca `raw_comments.csv` dari sibling folder, memanggil LLM lokal atau rule-based fallback, melakukan geocoding Nominatim, lalu menyimpan seluruh lifecycle ke tabel `complaints` dan menyajikan dashboard analitik.

Kedua aplikasi bukan dua domain independen. Kontrak runtime di antara keduanya adalah sibling path dan CSV. Dashboard utama tidak dapat melakukan ingestion tanpa layout direktori tertentu.

## 2. Entry points

| Entry point | Cara jalan | Peran |
| --- | --- | --- |
| `surabayasambat_demo_monitoring/backend/app.py` | `python backend/app.py` | Flask/Socket.IO server port 5000, registrasi routes, scheduler thread |
| `surabayasambat_demo_monitoring/tests/acceptance_stage4.py` | `python tests/acceptance_stage4.py` | 63 acceptance checks dengan FakeScraper |
| `surabayasambat_demo_monitoring/tests/verify_tokens.py` | `python tests/verify_tokens.py` | verifikasi token Apify aktual; menggunakan jaringan |
| `Website Dashboard Utama/app.py` | `uvicorn app:app` | FastAPI port 8000, static dashboard, APScheduler, initial sync |
| `Website Dashboard Utama/run_dashboard.bat` | double-click | membuka browser dan menjalankan Uvicorn |
| `Website Dashboard Utama/database/db.py` | `python database/db.py` | initializer sqlite3 lama; skemanya sudah tidak sama dengan ORM aktif |
| `surabayasambat_demo_monitoring/backend/_deprecated/monitor.py` | tidak diregistrasikan | state machine collector satu-post lama; bukan entry point aktif |

## 3. Runtime flow

### Monitoring/collector

`app.py` memuat `.env` dan `settings.yaml`, membangun `ApifyScraper`, mendaftarkan blueprint, lalu langsung membuat scheduler daemon thread. Trigger manual atau scheduler menjalankan:

`run_unified_scrape -> run_post_discovery -> relevance scoring -> tracking -> post_queue -> process_pending_queue -> raw_comments.csv`.

Progress dikirim melalui event Socket.IO: `log`, `scrape_started`, `queue_ready`, `new_post`, `queue_item_done`, `scrape_complete`, `status_change`, `system_toggle`, `source_added`, dan `source_deleted`.

### Dashboard/NLP

Startup FastAPI membuat tabel dengan `Base.metadata.create_all`, memulai APScheduler, dan membuat task initial sync tanpa menyimpan handle task. Sync menjalankan:

`raw_comments.csv -> pandas chunks -> process_batch_async -> Ollama/rule-based -> Nominatim -> Complaint -> dashboard API`.

## 4. Data flow dan kontrak CSV

| File | Record aktual | Fungsi | Kunci/relasi |
| --- | ---: | --- | --- |
| `source_registry.csv` | 5 | daftar sumber aktif | `source_id`, `source_account` |
| `raw_instagram_posts.csv` | 230 | post mentah + relevance + raw Apify JSON | `post_id_hash`; 11 duplicate rows lintas sumber |
| `post_queue.csv` | 203 | audit antrean pengambilan komentar | `queue_id`, `post_id_hash`; seluruhnya completed |
| `raw_comments.csv` | 2609 | komentar mentah terdeduplikasi | `comment_id_hash` unik; relasi ke `post_id_hash` dan `queue_id` |
| `api_usage_log.json` | JSON list | call, status, token index, estimasi biaya | tidak punya schema formal |
| `scrape_history.json` | JSON list | sesi billable untuk rate-limit | tidak punya schema formal |

Catatan integritas:

- `raw_comments.csv` berisi 2579 baseline dan 30 non-baseline; 19 record mempunyai teks kosong tetapi tetap mempunyai hash/provenance.
- Semua 2609 hash komentar unik dan seluruh timestamp komentar/scrape dapat diparse sebagai ISO 8601.
- `raw_instagram_posts.csv` mempunyai 219 hash unik dari 230 record. Sebelas grup duplikat semuanya muncul lintas sumber, bukan duplikasi sumber yang sama.
- Penghitungan lama `sum(1 for line)-1` menghasilkan 2741 karena teks/JSON dapat mengandung newline. Parser CSV menghasilkan 2609 record yang benar.

## 5. Database schema aktual

### `complaints_v2.db` (database yang dikonfigurasi aktif)

- `complaints`: 470 row; mencampur raw identity/text, output NLP, koordinat, operational status, resolution, dan processing metadata.
- `sync_status`: 1 row; `total_raw=2741`, `total_processed=470`, `total_complaints=203`, `is_running=true`.
- `scraping_sessions`: 0 row.
- Tidak ada foreign key karena seluruh lifecycle berada di satu tabel.
- Unique index hanya melindungi `comment_id_hash`.
- Distribusi engine: Ollama 110, rule-based 359, skip 1.
- Seluruh 470 row berstatus `Menunggu` dan baseline.
- 90 row mempunyai lokasi hasil ekstraksi, tetapi hanya 33 mempunyai lat/lon.

### `complaints.db` (legacy)

- `complaints`: 5 row dengan skema lama tanpa operational status dan koordinat.
- `sync_status`: 1 row dengan `last_error` terisi dan data count tidak konsisten dengan isi tabel.
- `scraping_sessions`: 0 row.

File `database/db.py` mendefinisikan skema sqlite3 ketiga yang tidak sama dengan ORM aktif. Ia tidak dipakai oleh FastAPI.

## 6. Dependency map

```text
Flask routes
  -> injected global dependencies in _deps
  -> scrape/scheduler/source/data services
  -> ApifyScraper + pandas CSV persistence

FastAPI routes
  -> ComplaintService
  -> ComplaintRepository
  -> SQLAlchemy Complaint

FastAPI startup/sync endpoints
  -> data_sync
  -> sibling raw_comments.csv
  -> nlp.pipeline
      -> hardcoded OpenAI-compatible Ollama client
      -> nlp.rule_based fallback
  -> geocoding
  -> SQLAlchemy Complaint
```

Dependency antarfolder yang harus dihapus berada di `Website Dashboard Utama/config.py`: `_BASE / "surabayasambat_demo_monitoring" / "data"`.

## 7. Routes dan behavior frontend

Monitoring menyediakan `GET /api/status`, `/usage`, `/dashboard-init`, `/sources`, `/posts`, `/queue`, `/comments`, `/download`; `POST /api/scrape`, `/stop-scrape`, `/toggle-system`, `/reset`, `/sources`; dan `DELETE /api/sources/{source_id}`.

Dashboard menyediakan `GET /api/stats`, `/urgent-complaints`, `/categories`, `/timeline`, `/map-data`, `/all-complaints`, `/export-csv`, `/sync-status`; `POST /api/sync-now`; dan `PATCH /api/{complaint_id}/status`.

Fungsi valid UI yang perlu dipertahankan adalah acquisition controls, progress/usage/source views, comment/post tables, analytic counters, category/timeline charts, urgent list, map, filters, CSV export, dan operational status update.

## 8. Shared and duplicate responsibilities

Shared responsibilities:

- Konfigurasi dan path data.
- Scheduler dan status background processing.
- Status/health reporting.
- Deduplikasi dan incremental processing.
- CSV export/read.

Duplicate/overlapping responsibilities:

- Collector menganggap CSV sebagai persistence utama; dashboard kembali melakukan deduplikasi ke SQLite.
- Collector memberi relevance label pada post; NLP memberi complaint label pada komentar, tetapi tidak ada domain boundary eksplisit.
- Kedua aplikasi memiliki scheduler sendiri dan dapat aktif bersamaan.
- Dua dashboard menampilkan status yang berasal dari state berbeda sehingga tidak mempunyai satu source of truth.

## 9. Valid behavior to preserve

- Multi-token round-robin dan failover untuk HTTP 402/403.
- Hanya call Apify sukses yang dihitung billable/rate-limit.
- Relevance score transparan dengan reason breakdown.
- Skip post low relevance dan zero-comment ketika dikonfigurasi.
- Deferred `comment_count_last_seen`: count baru baru di-commit setelah scrape komentar sukses.
- Queue item kembali pending ketika semua token habis.
- SHA-256 idempotency untuk post/komentar.
- Baseline tagging berdasarkan `comment_created_at < discovered_at`.
- CSV retry ketika file terkunci dan backup fallback.
- Dashboard analytics, map, filter, export, dan status handling yang sudah berfungsi.
- Rule-based degraded mode ketika local model tidak tersedia.

## 10. Silent bugs and runtime defects

1. **Physical-line count treated as CSV records.** `data_sync.py` menghitung newline, bukan CSV rows; embedded newline membuat progress salah (2741 vs 2609).
2. **Stale running state.** Database aktif mempunyai `sync_status.is_running=true` walaupun tidak ada proses dashboard lama aktif. Crash/shutdown tidak memulihkan flag.
3. **Partial ingestion.** Hanya 470 dari 2609 komentar berada di database aktif. Penyebab penghentian proses terakhir belum terbukti. `[UNVERIFIED]`
4. **Post duplicate persistence.** `save_raw_instagram_posts` tidak menghapus hash yang sama dalam hasil discovery lintas sumber; terdapat 11 extra rows.
5. **AI output coerced into false truth.** Category kosong dipaksa `Layanan Publik` dan priority kosong dipaksa `Rendah`.
6. **One-failure session circuit.** Satu kegagalan membuat `_ollama_available=false` sampai restart, tanpa OPEN/HALF_OPEN recovery.
7. **Prediction equals truth.** NLP output langsung menjadi `Complaint`; tidak ada prediction history, review, evidence, atau provenance version.
8. **Frontend status endpoint mismatch.** Frontend memanggil `/api/complaints/{id}/status`, backend mendefinisikan `/api/{id}/status`.
9. **Unvalidated state-changing endpoints.** Reset/scrape/source/status endpoints tidak memakai authentication/authorization.
10. **Scheduler duplication risk.** Flask scheduler dimulai saat module import dan FastAPI scheduler bersifat process-local; reload/multiple workers dapat membuat job ganda.
11. **Blocking async path.** Pandas, SQLAlchemy sync session, and CSV I/O berjalan langsung pada event loop. Geocoding serial menunggu 1.1 detik per lokasi.
12. **Untracked startup task.** Initial sync dibuat dengan `asyncio.create_task` tanpa handle/cancellation saat shutdown.
13. **Geocoding is not verification.** Batas koordinat terlalu luas (sebagian Jawa Timur), response provider/match/admin boundary tidak disimpan.
14. **Potential stored XSS.** Dashboard utama memasukkan comment/source/location/API messages ke `innerHTML` tanpa escaping konsisten.
15. **Configuration drift.** README dashboard masih menyebut Gemini/Grok, `.env.example` masih berisi key cloud, sedangkan runtime memakai Ollama/Qwen hardcoded.
16. **Relative database path.** `DATABASE_PATH` bergantung pada current working directory dan dapat membuat database lain ketika startup dijalankan dari lokasi berbeda.
17. **Legacy schema drift.** `database/db.py`, `complaints.db`, dan ORM aktif mendefinisikan variasi skema yang berbeda tanpa migration tool.

## 11. Security and privacy risks

- `.env` aktual berisi lima variabel token Apify. Nilai tidak ditampilkan dalam audit. Karena file rahasia hadir di paket kerja/ZIP, semua token aktif harus dirotasi.
- Repository monitoring meng-ignore `.env`, tetapi riwayat mempunyai dua commit yang mengandung string contoh `apify_api_`; nilai aktual tidak diekspos oleh audit. `[UNVERIFIED: perlu audit secret-scanner penuh sebelum publikasi]`
- Flask secret key hardcoded dan kedua server mengizinkan origin apa pun.
- Raw comments, username, dan post URLs disimpan/ditampilkan tanpa anonymization policy.
- Tidak ada authentication atau RBAC.
- Reset data dapat dipanggil tanpa auth dan langsung menghapus CSV.
- Exception/log dapat mencatat raw model response atau external error body.

## 12. Sahabat-AI local discovery

- Runtime: Ollama 0.32.1, endpoint `http://127.0.0.1:11434` dan OpenAI-compatible `/v1`.
- Model lokal: `csalab/sahabatai1:llama3_instruct_Q4_K_M`.
- Quantization: Q4_K_M; artefak disk sekitar 4.9 GB; runtime melaporkan loaded size sekitar 5.6 GB dan context 4096.
- Inferensi sintetis OpenAI-compatible berhasil, JSON dapat diparse, finish reason `stop`.
- Warm synthetic latency terukur 2951 ms. Pengukuran ini bukan benchmark kualitas atau peak memory.
- Tidak ada model baru yang diunduh.

## 13. Migration risks

- Hash lama harus dipertahankan walaupun canonical normalization baru berbeda.
- 19 komentar kosong harus tetap tercatat/provenance-preserved dan ditandai untuk review, bukan dibuang diam-diam.
- Eleven duplicate post rows perlu collapse deterministik tanpa menghilangkan hubungan sumber.
- Legacy DB berisi hanya subset dan prediction lama tidak mempunyai prompt/model/taxonomy version; provenance tersebut harus ditandai `[UNVERIFIED]`.
- UTC-aware datetimes menjadi naive ketika disimpan oleh SQLite/SQLAlchemy lama.
- Memulai aplikasi lama dapat memutasi database melalui initial sync; runtime baseline harus memakai copy.
- API contract lama perlu compatibility routes selama transisi frontend.

## 14. Test coverage

- Monitoring mempunyai satu script acceptance dengan 63 checks/FakeScraper dan satu token verification script jaringan.
- Tidak ada pytest suite atau tests untuk FastAPI dashboard.
- Tidak ada unit test NLP schema/evidence, circuit breaker, database migration, review transition, geocoder boundary, XSS, auth, scheduler lifecycle, atau end-to-end signal-to-case.
- Klaim 63/63 pada README perlu diverifikasi ulang pada baseline snapshot.

## 15. Unverified assumptions

- `[UNVERIFIED]` Penyebab tepat sync lama berhenti pada 470 row.
- `[UNVERIFIED]` Seluruh 11 duplicate post lintas sumber berasal dari collaborative/reposted Instagram items, bukan perubahan URL upstream.
- `[UNVERIFIED]` Kualitas Sahabat-AI pada bahasa Jawa/campur kode; inferensi discovery hanya membuktikan integrasi teknis.
- `[UNVERIFIED]` Ketepatan seluruh koordinat lama; tidak ada ground truth lokasi.
- `[UNVERIFIED]` Token dalam `.env` masih aktif; audit sengaja tidak memanggil verification endpoint untuk menghindari eksposur/side effect.
- `[UNVERIFIED]` Novelty paper sampai literature review terhadap penelitian terdekat selesai.

