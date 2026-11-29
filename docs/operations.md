# Runbook operasi

## Startup satu aplikasi

Cara normal untuk mitra adalah menjalankan `run_surabayasambat.bat`. File ini memilih Python 3.11/3.12, memeriksa dependency, menjalankan migrasi database, mencoba menyalakan Ollama bila terpasang, memeriksa model Sahabat-AI, memeriksa konfigurasi Apify, menjalankan FastAPI, dan membuka browser.

Persiapan pertama kali:

```powershell
Copy-Item .env.example .env
python -m pip install -e ".[test]"
python scripts\migrate_old_data.py
ollama pull csalab/sahabatai1:llama3_instruct_Q4_K_M
```

Isi minimal satu token Apify aktif pada `APIFY_TOKEN_1` untuk pengambilan data baru. Token kedua dan ketiga bersifat cadangan. Jangan memakai kembali token legacy yang pernah tersimpan di ZIP/repository; rotasi token tersebut terlebih dahulu.

Untuk pengembang, startup setara adalah:

```powershell
python scripts\runtime_preflight.py
python run.py
```

Periksa:

- `http://127.0.0.1:8000/api/health`
- `http://127.0.0.1:8000/api/intelligence/health`
- `http://127.0.0.1:8000/api/acquisition/health`
- `http://127.0.0.1:8000/api/system/ai-status`

Hentikan server dengan `Ctrl+C`. Lifecycle aplikasi menghentikan scheduler akuisisi/analisis dan melepas koneksi database.

## Bila server langsung berhenti

Jika `python run.py` kembali ke prompt tanpa traceback, cek apakah port sudah dimiliki proses lain:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen
```

Hentikan hanya proses yang memang Anda jalankan. Alternatifnya ubah `APP_PORT` dan `CORS_ORIGINS` di `.env`, lalu buka port baru tersebut.

Jangan menjalankan beberapa worker dengan scheduler aktif terhadap database yang sama. Runtime ini ditujukan sebagai satu proses lokal dan tidak membutuhkan Redis, Kafka, atau microservice tambahan.

## Status komponen

Kegagalan satu komponen tidak boleh merusak data komponen lain:

- Apify belum dikonfigurasi: dashboard dan analisis data yang sudah ada tetap dapat dipakai, tetapi **Ambil Data Terbaru** akan gagal dengan pesan yang jelas.
- Ollama/model tidak tersambung: scraping tetap berjalan; komentar baru tersimpan, sementara proses AI dijeda atau memakai jalur kegagalan/fallback yang diaudit.
- Nominatim gagal: prediksi tetap tersimpan dengan lokasi `NOT_FOUND`/belum pasti dan tanpa koordinat palsu.
- Browser ditutup: server tetap berjalan sampai terminal ditutup atau `Ctrl+C` ditekan.

Status AI disimpan pada database. Mengubah toggle tidak mengantrekan seluruh data lama. Tombol **Analisis Data Sekarang** memulai batch eksplisit (default 10, maksimum 50 melalui API).

## Monitoring otomatis

Pengaturan `monitoring_enabled`, interval, jumlah post per sumber, dan komentar per post tersimpan di database melalui:

```text
GET /api/acquisition/monitoring-settings
PUT /api/acquisition/monitoring-settings
```

Satu coordinator melakukan discovery post, relevance scoring, antrean, scraping komentar, deduplikasi, dan penyimpanan. Tombol hentikan meminta proses aktif berhenti secara aman; hasil yang sudah committed tidak dibuang.

## Geocoding dan privasi

Dengan `EXTERNAL_GEOCODING_ENABLED=true`, teks lokasi yang diekstraksi dikirim ke Nominatim. Modul geospatial:

1. menormalisasi variasi `Jl.`, `Jln.`, `Jalan`, kecamatan, dan kelurahan;
2. mencari gazetteer lokal lebih dahulu;
3. membatasi dan memvalidasi kandidat Nominatim ke Surabaya;
4. menyimpan provider, confidence, status, dan kandidat terpilih;
5. hanya mengeluarkan koordinat untuk hasil presisi dengan confidence memadai.

Matikan external geocoding bila kebijakan organisasi tidak mengizinkan pengiriman potongan lokasi. Sistem tetap hidup, tetapi hanya kandidat gazetteer lokal yang tersedia.

## Secrets dan keamanan

- `.env` dan database runtime di-ignore; endpoint tidak mengembalikan nilai token.
- Jangan menaruh token pada screenshot, log pengujian, atau commit.
- Batasi demo lokal ke loopback. Gunakan reverse proxy HTTPS tepercaya untuk pilot internal.
- Sebelum deployment jaringan nyata, tetapkan lawful basis, retention, deletion policy, dan kontrol akses untuk komentar serta account publik.
- Frontend membangun teks pengguna melalui DOM aman; tetap jangan menganggap URL atau konten sumber sebagai tepercaya.

## Backup dan recovery

Baseline dan `baseline/runtime_copy/` adalah bukti historis dan tidak boleh diedit. Sebelum perubahan database besar, salin file database ke `data/backups/`. Migrasi Alembic dan `scripts/migrate_old_data.py` dirancang idempoten.

Jika database target harus dibangun ulang, gunakan file database target baru, jalankan migrasi, lalu migrator legacy. Periksa `data/migration/rejected_rows.csv` sebelum hasil dianggap lengkap. Jangan mengedit CSV/SQLite baseline untuk membuat hitungan tampak sesuai.

## Login staf

Pasang dependensi terbaru dengan `python -m pip install -e ".[test]"`.
Buat Superadmin pertama dengan `python -m app.auth_bootstrap admin`. Terminal
akan meminta kata sandi dua kali tanpa menampilkannya. Jalankan `python run.py`
dan buka `http://127.0.0.1:8000`. Masuk dengan nama pengguna atau alamat email
yang dipakai sebagai identitas akun. Dari **Kelola Akun**, buat akun Petugas dan
sampaikan kata sandi sementara melalui kanal privat. Petugas menggantinya saat
masuk pertama kali.

Untuk pilot internal, sajikan FastAPI di origin HTTPS yang sesuai dengan
`AUTH_ORIGIN`, dengan reverse proxy tepercaya dan database persisten. Aplikasi
lokal memakai origin loopback. Vercel memakai origin produksi HTTPS dan database PostgreSQL terpisah untuk
akun, sesi, dan penugasan. Dashboard Vercel membaca snapshot melalui API yang dilindungi.
Penyegaran data dan pekerjaan latar tetap dijalankan melalui FastAPI internal.

Superadmin dapat membuat penugasan klarifikasi atau cek lapangan dari tabel
**Analisis Masalah**. Petugas membuka **Tugas Saya** untuk membaca instruksi,
lokasi rujukan, sumber, dan tenggat dalam WIB. Penugasan lokal dan Vercel
tersimpan pada database masing-masing.

API staf menggunakan sesi login. Endpoint pemeriksaan hidup `/api/health`
tetap publik dengan metadata minimum untuk launcher. Dashboard kesehatan
internal dan endpoint diagnostik lainnya tersedia setelah Superadmin masuk.

Petugas mencatat progres, hambatan, dan hasil melalui **Tugas Saya**.
Superadmin membuka **Semua Penugasan** untuk membaca pembaruan dan menyaring
tugas menurut petugas, status, hambatan aktif, atau keterlambatan.

Superadmin meninjau bukti pengecekan sebelum menugaskan tindakan, lalu
menyetujui atau mengembalikan hasil tindakan. Foto lokal disimpan di
`data/private-assignments/`. Produksi memakai bucket privat Supabase melalui
Edge Function di `infra/supabase/assignment-evidence/`.

Saat menyiapkan ulang produksi, buat token acak 32 byte dalam format heksadesimal.
Simpan token sebagai secret `ASSIGNMENT_EVIDENCE_TOKEN` di Vercel dan isi
`ASSIGNMENT_EVIDENCE_URL` dengan URL fungsi Supabase. Saat mendeploy fungsi,
ganti penanda `__EVIDENCE_TOKEN_DIGEST__` dengan SHA-256 heksadesimal dari token.
Fungsi memeriksa token sendiri dan memakai kredensial bawaan Supabase di server.
Periksa koneksi database dan bucket dengan `/api/health?evidence=true`.

Dari **Kelola Akun Staf**, Superadmin dapat membuat akun Operator. Operator
membuka **Kasus terkait** di detail Analisis Masalah untuk menautkan komentar
dan mencatat nomor tiket. Superadmin meninjau tanda **Diduga muncul kembali**
dan dapat menugaskan cek ulang dari komentar baru.

Ekspor Analisis Masalah kini menyertakan waktu terbit komentar dan tipe lokasi.
Untuk snapshot produksi lama, `api/analytics_match_metadata.json` melengkapi
metadata yang dapat diverifikasi tanpa mengganti referensi temuan. Saat
menerbitkan snapshot baru, gunakan data ekspor tersebut dan pertahankan
referensi temuan yang sudah memiliki penugasan atau hubungan kasus.
