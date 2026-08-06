# Alur pengguna mitra

## Prinsip

SurabayaSambat mengurangi pekerjaan manual mitra. Mitra mengelola account sumber, memilih apakah AI aktif, lalu membaca hasil dalam satu aplikasi. Tidak ada role simulasi, assignment, petugas lapangan, atau workflow penanganan panjang.

```text
buka satu aplikasi
→ kelola daftar akun sumber
→ pilih AI aktif/tidak aktif
→ Ambil Data Terbaru
→ pantau proses
→ lihat grafik, peta, masalah urgent, dan bukti komentar
```

AI mengklasifikasikan isi komentar, bukan menyatakan fakta lapangan. Dashboard menjawab pertanyaan analitis: masalah apa yang meningkat, mana yang mendesak, lokasi mana yang cukup pasti, dan komentar apa yang mendasarinya.

## Alur A — mengambil data dengan AI aktif

1. Mitra membuka **Monitoring Data**.
2. Mitra memastikan account sumber sudah terdaftar.
3. Mitra mengaktifkan **Analisis AI**.
4. Mitra menekan **Ambil Data Terbaru**.
5. Sistem melakukan discovery post, relevance scoring, queue, scraping komentar, dan deduplikasi.
6. Komentar baru disimpan dengan status analisis `PENDING`.
7. Scheduler memproses batch melalui Sahabat-AI.
8. Kategori, urgensi, ringkasan, evidence, dan teks lokasi disimpan sebagai prediksi.
9. Modul geospatial mencari kandidat lokasi dan hanya menyimpan koordinat yang cukup pasti.
10. Dashboard, grafik, peta, daftar urgent, dan tabel diperbarui.

## Alur B — mengambil data dengan AI tidak aktif

1. Mitra menonaktifkan **Analisis AI**.
2. Mitra menekan **Ambil Data Terbaru**.
3. Discovery, scraping, deduplikasi, dan penyimpanan berjalan normal.
4. Komentar baru disimpan sebagai `NOT_REQUESTED`; model tidak dipanggil.
5. Riwayat, jumlah post/komentar, penggunaan API, dan biaya tetap diperbarui.

Menonaktifkan AI tidak mematikan aplikasi, acquisition coordinator, atau pengaturan monitoring otomatis.

## Alur C — menganalisis data lama secara eksplisit

1. Mitra memastikan AI aktif dan Ollama tersambung.
2. Mitra menekan **Analisis Data Sekarang**.
3. Sistem memilih batch aman dari data `NOT_REQUESTED` yang eligible.
4. Sistem menandainya `PENDING`, lalu memprosesnya satu per satu dengan progress tersimpan.
5. UI menampilkan jumlah diminta, diproses, berhasil, gagal, dan fallback.
6. Setelah selesai, dashboard analisis di-refresh.

Mengaktifkan toggle saja tidak boleh mengirim seluruh data lama. Baseline historis juga tidak ikut batch kecuali diminta eksplisit melalui opsi API `include_baseline`.

## Alur D — membaca analisis

1. Mitra membuka **Analisis Masalah**.
2. Mitra memilih periode Hari Ini, 7 Hari, 30 Hari, atau tanggal khusus.
3. Mitra dapat mempersempit kategori, urgensi, atau kata kunci.
4. Satu perubahan filter memperbarui kartu, seluruh grafik, peta, daftar urgent, dan tabel.
5. Mitra memilih mode marker atau heatmap.
6. Mitra membuka marker/baris untuk membaca komentar pendukung dan ringkasan AI.

Pagination hanya memengaruhi halaman tabel; hitungan agregat tetap dihitung dari seluruh hasil filter, bukan hanya baris pada halaman tersebut.

## Aturan lokasi

Tanggung jawab dipisahkan dengan jelas:

- Sahabat-AI: mengekstraksi nama jalan/lokasi, wilayah, landmark, dan potongan teks yang menyebutnya.
- Modul geospatial: normalisasi, pencarian gazetteer, Nominatim opsional, validasi Surabaya, ranking kandidat, confidence, dan koordinat.
- Frontend: menggambar hanya lokasi presisi yang valid.

Jika hasil berupa area luas, di luar Surabaya, confidence rendah, tidak ditemukan, atau geocoder gagal, record tetap tersimpan tanpa marker presisi. Tidak ada koordinat pusat kota sebagai fallback.

## Aturan konsistensi data

- Hash komentar mencegah duplikasi saat sumber diambil ulang.
- Satu signal dihitung sekali menggunakan kandidat prediksi terpilih terbaru.
- Filter analisis memakai dataset kanonik yang sama untuk kartu, Chart.js, Leaflet, urgent list, dan tabel.
- Instance Chart.js lama dihancurkan sebelum render ulang.
- Kegagalan Ollama tidak membatalkan scraping.
- Kegagalan geocoder tidak menghasilkan koordinat buatan.
- Status AI dan pengaturan monitoring bertahan setelah refresh/restart.
