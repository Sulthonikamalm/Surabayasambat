# Kamus copy antarmuka

## Nama objek

| Istilah teknis | Copy mitra | Catatan |
|---|---|---|
| `AcquisitionSource` | Akun sumber | Account publik yang dipantau |
| `AcquisitionPost` | Post | Post hasil discovery |
| `RawSignal` | Komentar | Teks sumber yang disimpan |
| `ModelPrediction` | Hasil analisis / masalah | Analisis indikatif, bukan verifikasi lapangan |
| `PredictionLocation` | Lokasi hasil pencarian | Koordinat berasal dari geospatial, bukan AI |
| `IngestionRun` | Riwayat pengambilan data | Satu sesi acquisition |
| `AnalysisRun` | Progress analisis AI | Satu batch eksplisit/terjadwal |

## Status AI

| Kondisi | Copy |
|---|---|
| Aktif dan provider siap | **AI aktif — komentar baru akan dianalisis.** |
| Tidak aktif | **AI tidak aktif — data tetap dikumpulkan tanpa analisis.** |
| Provider tidak tersedia | **Sahabat-AI tidak tersambung — periksa Ollama.** |
| Batch belum berjalan | **Tekan Analisis Data Sekarang untuk memproses data lama secara eksplisit.** |
| Batch selesai | **Analisis selesai. Grafik, peta, dan daftar masalah diperbarui.** |
| Batch gagal | **Batch analisis selesai dengan kegagalan. Data pengambilan tetap aman.** |

## Status lokasi

| Status teknis | Copy mitra | Perilaku peta |
|---|---|---|
| `RESOLVED` | Lokasi ditemukan | Marker bila koordinat valid dan presisi |
| `AREA_ONLY` | Wilayah disebutkan, titik belum pasti | Tanpa marker presisi |
| `NOT_FOUND` | Lokasi belum ditemukan | Tanpa marker |
| `DISABLED` | Pencarian eksternal tidak aktif | Tanpa marker bila gazetteer lokal tidak menemukan titik |
| Geocoder gagal | Pencarian lokasi belum berhasil | Data tetap tersimpan, tanpa fallback |

Jangan memakai “lokasi terverifikasi” untuk hasil geocoder. Gunakan “lokasi ditemukan” atau “lokasi cukup pasti” karena sistem tidak melakukan verifikasi fisik.

## Urgensi

| Nilai API | Label UI |
|---|---|
| `critical` | Kritis |
| `high` | Tinggi |
| `medium` | Sedang |
| `low` | Rendah |
| null/invalid | Belum dinilai |

## Tindakan utama

| Konteks | Copy utama | Copy sekunder |
|---|---|---|
| Dashboard analisis | Ambil Data Terbaru | Atur filter; Marker; Heatmap; Buka detail |
| Acquisition idle | Ambil Data Terbaru | Monitoring Otomatis |
| Acquisition berjalan | Hentikan Proses | Lihat progress |
| AI | Analisis Data Sekarang | Analisis AI: Aktif / Tidak Aktif |
| Sumber | Tambah Akun Sumber | Hapus |
| Error read | Coba lagi | — |

## Loading, kosong, sukses, dan error

- **Loading dashboard:** “Memuat analisis masalah…”
- **Loading monitoring:** “Memuat status monitoring…”
- **Acquisition kosong:** “Belum ada post. Klik Ambil Data Terbaru untuk memulai discovery.”
- **Hasil filter kosong:** “Tidak ada masalah yang sesuai dengan filter.”
- **Peta kosong:** “Belum ada lokasi presisi untuk filter ini.”
- **Sukses acquisition:** “Pengambilan data selesai. Dashboard diperbarui.”
- **Sukses analisis:** “Analisis selesai. Grafik, peta, dan daftar masalah diperbarui.”
- **Error umum:** “Data belum dapat dimuat. Coba lagi.”
- **Apify belum siap:** “Token Apify belum dikonfigurasi. Data lama tetap dapat dibaca.”
- **Ollama belum siap:** “Sahabat-AI tidak tersambung — periksa Ollama.”

Pesan harus menjelaskan apakah data tetap aman. Jangan menampilkan stack trace, token, atau raw response model pada ruang mitra.

## Istilah yang tidak dipakai pada UI utama

`role simulation`, `operator`, `petugas lapangan`, `supervisor`, `assignment`, `desk review`, `field verification`, `workflow kasus`, `raw response`, `circuit breaker`, `prompt version`, dan ID internal tanpa label.

Metadata provider, fallback, latency, dan schema validity boleh tersedia di endpoint diagnosis, tetapi tidak boleh mengalihkan fokus dari komentar, kategori, urgensi, lokasi, peta, dan tren.
