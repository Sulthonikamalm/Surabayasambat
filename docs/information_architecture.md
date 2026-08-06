# Arsitektur informasi

## Navigasi utama

SurabayaSambat memakai tiga tujuan tingkat atas agar mitra tidak perlu mempelajari role atau workflow internal:

1. **Analisis Masalah** — memahami apa, di mana, kapan, dan seberapa mendesak masalah yang terdeteksi.
2. **Monitoring Data** — mengelola sumber dan mengendalikan proses pengambilan data.
3. **Analisis AI** — mengaktifkan AI, memilih antrean, melihat progress, membandingkan komentar dengan hasil, dan memberi penilaian sederhana.

## Analisis Masalah

Urutan informasi mengikuti kebutuhan membaca dari ringkas ke bukti:

1. Judul, konteks, dan tindakan **Ambil Data Terbaru**.
2. Filter waktu: Semua, Hari Ini, 7 Hari, 30 Hari, dan tanggal khusus.
3. Kartu ringkasan masalah, urgent, dianalisis, dan lokasi ditemukan.
4. Distribusi kategori dan daftar masalah mendesak.
5. Peta besar Leaflet dengan marker cluster, heatmap, legend, dan popup.
6. Grafik Chart.js: tren, kategori, urgensi, wilayah, acquisition, dan analisis.
7. Filter kategori, urgensi, pencarian, tabel seluruh masalah, dan pagination.
8. Detail komentar, ringkasan AI, evidence, lokasi, sumber, dan waktu.

Semua komponen analisis memakai filter dan dataset kanonik yang sama. Pagination membatasi tabel, bukan total/agregat.

### Peta

Marker berbeda berdasarkan urgensi dan cluster mewarisi indikasi urgensi tertinggi di dalamnya. Toggle **Marker / Heatmap** hanya mengganti representasi titik yang sama. Popup memberi jalan singkat ke detail, bukan membuat data kedua.

Lokasi tanpa hasil presisi ditampilkan sebagai jumlah belum ditemukan, bukan marker dengan koordinat fallback.

## Monitoring Data

Urutan informasi mengikuti proses kerja:

1. Tombol **Ambil Data Terbaru** dan **Hentikan Proses**.
2. Progress acquisition dan ringkasan hasil.
3. Penggunaan API serta estimasi biaya.
4. Daftar account sumber dengan tambah/hapus.
5. Pengaturan monitoring otomatis.
6. Riwayat setiap run.
7. Tabel post dan komentar.

Pengaturan otomatis tersimpan di database. Refresh halaman hanya membaca ulang state dan tidak memulai pekerjaan baru.

## Analisis AI

1. Status sambungan dan toggle Sahabat-AI persisten.
2. Pilihan antrean: komentar baru, semua belum dianalisis termasuk arsip, hasil lama, fallback, atau gagal.
3. Pilihan ukuran putaran 10/25/50 dan penjelasan bahwa angka ini bukan total corpus.
4. Progress primer-valid, fallback, dan gagal yang tidak saling dihitung ganda.
5. Ringkasan total komentar, hasil tersedia, primer valid, dan belum dianalisis.
6. Filter komentar serta tampilan berdampingan komentar asli dan hasil.
7. Kutipan bukti, lokasi literal, label grounding, provenance hasil lama/fallback, dan feedback **Tepat / Meragukan**.

## Kontrak presentasi utama

```text
GET  /api/analytics/dashboard
GET  /api/analytics/problems/{prediction_id}

GET  /api/system/ai-status
PUT  /api/system/ai-status
POST /api/system/analyze-pending
GET  /api/system/analysis-progress
GET  /api/system/analysis-audit
PUT  /api/system/analysis-audit/{prediction_id}/feedback

GET  /api/acquisition/sources
POST /api/acquisition/sources
DELETE /api/acquisition/sources/{source_key}
POST /api/acquisition/fetch-latest
POST /api/acquisition/stop
GET  /api/acquisition/status
GET  /api/acquisition/runs
GET  /api/acquisition/posts
GET  /api/acquisition/comments
GET  /api/acquisition/usage
GET/PUT /api/acquisition/monitoring-settings
```

Metadata teknis yang membantu diagnosis boleh ditampilkan secara ringkas di Monitoring Data, tetapi token, raw model response, atau konfigurasi rahasia tidak boleh masuk UI.

## Responsive dan aksesibilitas

- Desktop: dashboard lapang dengan peta besar dan grid grafik.
- Tablet: grid bertumpuk tanpa mengubah urutan informasi.
- Mobile: satu kolom; tabel dapat memakai container scroll tanpa membuat seluruh halaman overflow.
- Semua kontrol dapat dipakai dengan keyboard, mempunyai label, state fokus, dan target sentuh memadai.
- Warna urgensi selalu didampingi label teks/legend; warna bukan satu-satunya pembeda.
- Loading, empty, success, dan error state harus menjelaskan tindakan berikutnya.
