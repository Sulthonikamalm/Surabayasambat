# Panduan pengguna mitra SurabayaSambat

## Membuka aplikasi

Klik dua kali `run_surabayasambat.bat`. Tunggu pemeriksaan selesai; browser akan membuka `http://127.0.0.1:8000` secara otomatis.

Pesan awal yang mungkin muncul:

- **Sahabat-AI siap** — Ollama dan model ditemukan.
- **Ollama tidak tersambung** — dashboard tetap dapat dibuka dan data tetap dapat dikumpulkan, tetapi analisis primer belum tersedia.
- **APIFY_TOKEN belum diisi** — data yang sudah ada tetap dapat dibaca, tetapi pengambilan data baru belum dapat dimulai.

Aplikasi mempunyai tiga tab: **Analisis Masalah**, **Monitoring Data**, dan **Analisis AI**. Tidak ada pemilihan peran atau penugasan petugas.

## Monitoring Data

### Mengelola akun sumber

1. Buka **Monitoring Data**.
2. Pada **Daftar Akun Sumber**, isi URL profil atau nama account publik.
3. Simpan sumber. Platform dan identitas sumber dinormalisasi oleh sistem.
4. Hapus sumber yang tidak lagi dipantau melalui tindakan hapus pada barisnya.

Menambah account tidak langsung mengirim request. Pengambilan dimulai saat tombol ditekan atau monitoring otomatis mencapai jadwal berikutnya.

### Mengambil data terbaru

Tekan **Ambil Data Terbaru**. Sistem menjalankan:

```text
daftar akun → discovery post → relevance scoring → antrean post
→ scraping komentar → deduplikasi → simpan → analisis bila AI aktif
```

Layar menampilkan tahap aktif, progress sumber/post/komentar, jumlah berhasil/gagal, dan status proses. Gunakan **Hentikan Proses** bila perlu; data yang sudah tersimpan tidak dihapus.

Setelah selesai, periksa:

- **Riwayat Pengambilan Data** untuk status, durasi, hasil, pemakaian API, dan estimasi biaya;
- tabel post untuk URL, sumber, relevansi, dan waktu;
- tabel komentar untuk isi, sumber, waktu, serta status analisis.

### Mengatur monitoring otomatis

Aktifkan **Monitoring Otomatis**, lalu tentukan interval, batas post per sumber, dan batas komentar per post. Pengaturan disimpan di database dan tetap ada setelah refresh/restart.

Hindari interval terlalu pendek karena setiap pemanggilan provider dapat memakai kuota dan menambah biaya.

## Menggunakan Sahabat-AI

Buka tab **Analisis AI**. Kontrol AI dan progress sengaja dipisahkan dari Monitoring Data agar pengambilan komentar tidak bercampur dengan pemeriksaan hasil model.

Toggle menampilkan satu dari dua status:

- **Analisis AI: Aktif** — komentar baru otomatis masuk antrean analisis.
- **Analisis AI: Tidak Aktif** — scraping tetap berjalan dan komentar tetap disimpan tanpa inference.

Status tersimpan setelah refresh. Mengaktifkan AI tidak otomatis menganalisis semua komentar lama.

Untuk menjalankan analisis:

1. pastikan Ollama dan model tersambung;
2. aktifkan AI;
3. pilih komentar baru, seluruh komentar belum dianalisis termasuk arsip, hasil lama, model cadangan, atau analisis gagal;
4. pilih 10, 25, atau 50 komentar per putaran lalu tekan tombol mulai;
5. lihat jumlah masuk antrean, selesai dibaca, berhasil, gagal, model cadangan, dan persentase progress;
6. bandingkan **Komentar asli** dengan hasil di kolom sebelahnya;
7. gunakan **Tandai tepat** atau **Tandai meragukan** untuk menyimpan penilaian mitra;
8. setelah selesai, buka **Analisis Masalah**.

Batch UI sengaja kecil agar aman untuk model lokal. Tombol dapat ditekan lagi untuk batch berikutnya. Kegagalan model tidak menghapus komentar dan tidak membuat scraping gagal.

Angka **10 dari 20** berarti satu putaran memproses 10 dari 20 komentar baru yang menunggu. Itu bukan berarti sistem hanya mempunyai 20 komentar. Ringkasan tab Analisis AI memisahkan total komentar, arsip belum dianalisis, hasil lama, fallback, dan hasil AI utama. “Hasil AI utama” berarti keluaran lolos pemeriksaan awal, bukan jaminan bahwa AI selalu benar; mitra tetap dapat membandingkannya dengan komentar asli.

Arti tanda mutu:

- **Dukungan bukti kuat** — kutipan yang dipakai ditemukan persis pada komentar;
- **Perlu dicek** — hasil lama, fallback, atau ada bagian yang belum kuat;
- **Dukungan bukti lemah** — ringkasan/kategori/bukti tidak cukup didukung, sehingga jangan dijadikan kesimpulan.

## Analisis Masalah

### Memakai filter

Pilih **Semua**, **Hari Ini**, **7 Hari**, **30 Hari**, atau rentang tanggal khusus. Filter kategori, urgensi, dan pencarian diterapkan pada satu dataset kanonik sehingga kartu, grafik, peta, masalah urgent, serta tabel berubah bersama-sama.

Kartu ringkasan menunjukkan jumlah masalah, urgent, komentar dianalisis, dan lokasi berhasil ditemukan. Grafik Chart.js memperlihatkan tren harian, distribusi kategori, urgensi, wilayah, aktivitas pengambilan data, dan aktivitas analisis.

### Membaca peta

Peta Leaflet menyediakan dua mode:

- **Marker** — titik dikelompokkan (cluster) dan dibedakan berdasarkan urgensi;
- **Heatmap** — menunjukkan kepadatan titik valid.

Klik marker untuk melihat kategori, lokasi, urgensi, ringkasan, waktu, dan bukti komentar; buka detail untuk konteks lengkap. Legend menjelaskan warna urgensi.

Hanya lokasi presisi berstatus `RESOLVED` dengan koordinat valid yang digambar. Lokasi tidak pasti tetap dihitung sebagai belum ditemukan dan tidak dipaksakan ke pusat Surabaya.

### Membaca tabel dan detail

Gunakan pagination untuk menjelajah seluruh masalah. Detail menampilkan:

- komentar asli dan account sumber;
- ringkasan Sahabat-AI;
- kategori dan urgensi;
- potongan komentar yang menjadi evidence;
- lokasi yang disebutkan dan hasil geocoding;
- waktu komentar dan tautan post bila tersedia.

Hasil AI adalah analisis indikatif dari komentar publik, bukan bukti bahwa keadaan fisik sudah diverifikasi.

## Bila terjadi masalah

- **Data belum dapat dimuat / Not Found** — pastikan hanya satu server yang aktif pada port yang dibuka, lalu refresh. Periksa `/api/health`.
- **Sahabat-AI tidak tersambung** — jalankan Ollama dan pastikan model tersedia melalui `ollama list`.
- **Pengambilan data gagal** — periksa token Apify, kuota, koneksi internet, dan detail run terakhir.
- **Marker lebih sedikit daripada masalah** — normal bila komentar tidak menyebut lokasi, kandidat di luar Surabaya, atau confidence belum cukup.
- **Grafik/peta belum berubah** — tunggu proses selesai; UI melakukan refresh setelah scraping atau analisis selesai.

Jika terminal menampilkan traceback, simpan bagian error tanpa token/API key dan laporkan bersama waktu kejadian serta tindakan terakhir.
