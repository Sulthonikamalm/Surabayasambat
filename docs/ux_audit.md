# Audit UX SurabayaSambat Unified

Tanggal audit: 17 Juli 2026  
Ruang lingkup: dashboard yang berjalan di `http://127.0.0.1:8000` sebelum refactor  
Metode: inspeksi kode, pengujian browser tanpa mengubah data, tangkapan layar desktop 1366×768 dan mobile 390×844, pemeriksaan fokus keyboard, target sentuh, dan overflow.

## Ringkasan eksekutif

Antarmuka saat ini sudah dapat membaca data nyata, menjaga sumber asli, dan memisahkan tiga area teknis. Namun, mental model produknya masih mengikuti pipeline data dan model, bukan pekerjaan mitra pemerintah. Akibatnya operator harus memahami istilah seperti prediction, schema, fallback, provider, dan koordinat sebelum dapat memutuskan tindakan operasional.

Masalah paling kritis adalah penyatuan review meja dan verifikasi lapangan dalam satu formulir. Keputusan “terima sebagai keluhan” langsung membentuk kasus, sementara tidak ada tahap penugasan, tugas lapangan, hasil verifikasi, atau jejak penanganan yang terbaca manusia. Pada mobile, halaman awal memiliki overflow horizontal dan kontrol formulir penting berada di bawah tinggi minimum 44 px.

## Bukti layar

- [Halaman awal desktop](./ux_audit_assets/01-acquisition-desktop-before.png)
- [Antrean review desktop](./ux_audit_assets/02-human-review-desktop-before.png)
- [Detail review desktop](./ux_audit_assets/03-human-review-detail-desktop-before.png)
- [Kasus terverifikasi desktop](./ux_audit_assets/04-verified-cases-desktop-before.png)
- [Halaman awal mobile](./ux_audit_assets/05-acquisition-mobile-before.png)
- [Antrean review mobile](./ux_audit_assets/06-human-review-mobile-before.png)

## Temuan prioritas

### P0 — Review meja dan verifikasi lapangan tercampur

**Bukti.** Detail antrean meminta reviewer memilih keputusan final, kategori, urgensi, ringkasan, unit, latitude, dan longitude dalam satu formulir. Tidak ada tindakan untuk meneruskan temuan, menugaskan petugas, memulai tugas, atau merekam hasil lapangan. Lihat [detail review desktop](./ux_audit_assets/03-human-review-detail-desktop-before.png).

**Dampak.** Sistem dapat menyatakan kasus terverifikasi tanpa pemeriksaan lapangan. Tanggung jawab operator dan petugas lapangan tidak dapat dibedakan, sehingga jejak keputusan sulit dipertanggungjawabkan.

**Perbaikan.** Pisahkan `DeskReview`, `FieldVerification`, dan `OperationalHandling`. Tindakan utama operator adalah “Kirim untuk pengecekan”. Kasus baru dibentuk setelah hasil lapangan `CONFIRMED`, kecuali jalur administratif yang eksplisit dapat diverifikasi dari meja.

### P0 — Tidak ada alur penugasan dan penanganan

**Bukti.** Navigasi hanya berisi Acquisition & Health, Human Review, dan Verified Cases. Halaman kasus kosong hanya menyediakan ekspor. Lihat [kasus terverifikasi](./ux_audit_assets/04-verified-cases-desktop-before.png).

**Dampak.** Mitra tidak dapat mengetahui siapa yang bertanggung jawab, kapan tenggatnya, apakah tugas sudah diterima, atau progres penanganan saat ini.

**Perbaikan.** Tambahkan dialog penugasan, ruang tugas lapangan yang mobile-first, status penanganan berbahasa Indonesia, serta timeline yang menyebut aktor, tindakan, waktu, dan alasan.

### P1 — Arsitektur informasi mengikuti mesin, bukan pekerjaan pengguna

**Bukti.** Halaman pertama menonjolkan ingestion database, source registry, prediction count, fallback count, dan status provider. Lihat [halaman awal desktop](./ux_audit_assets/01-acquisition-desktop-before.png).

**Dampak.** Operator harus menerjemahkan kondisi teknis menjadi pertanyaan operasional: temuan mana yang perlu dibaca, mana yang menunggu lapangan, dan apa yang terlambat.

**Perbaikan.** Navigasi mitra menjadi Beranda, Temuan Masuk, Peta Masalah, Tindak Lanjut, dan Riwayat. Pindahkan sumber data, kesehatan sistem, model AI, log, ekspor penelitian, dan pengaturan ke ruang Admin & Riset.

### P1 — Istilah internal bocor ke layar mitra

**Bukti.** Kartu antrean menampilkan “Prediksi #461”, `invalid`, `legacy-rule_based`, `schema=false`, dan `fallback=true`. Header menampilkan status API, database, scheduler, provider, dan circuit breaker. Lihat [antrean review desktop](./ux_audit_assets/02-human-review-desktop-before.png).

**Dampak.** Informasi penting seperti isi masalah, lokasi, urgensi, dan tindakan berikutnya kalah oleh metadata teknis. Istilah ini juga meningkatkan risiko salah tafsir oleh pengguna nonteknis.

**Perbaikan.** Gunakan “Temuan”, ringkasan masalah, lokasi, urgensi, usia temuan, dan status kerja. Metadata teknis tetap tersedia hanya di ruang Admin & Riset.

### P1 — Dashboard tidak membantu prioritisasi kerja

**Bukti.** Lima kartu metrik memiliki bobot visual sama dan hanya menampilkan volume data mentah. Tidak ada pekerjaan terlambat, tugas aktif, prioritas hari ini, distribusi lokasi, atau aktivitas terakhir. Lihat [halaman awal desktop](./ux_audit_assets/01-acquisition-desktop-before.png).

**Dampak.** Pengguna tidak mendapat jawaban cepat atas “apa yang harus saya kerjakan sekarang?”.

**Perbaikan.** Batasi menjadi maksimal empat ringkasan operasional, tampilkan sampai lima prioritas, ringkasan peta, dan aktivitas terbaru.

### P1 — Mobile tidak aman untuk pekerjaan lapangan

**Bukti.** Pada viewport 390×844, halaman awal memiliki `scrollWidth 387` pada `clientWidth 375`, tab harus digeser horizontal, dan muncul scrollbar bawah. Tombol aksi memiliki tinggi 35 px; input dan select pada form review berkisar 37–39 px. Lihat [halaman awal mobile](./ux_audit_assets/05-acquisition-mobile-before.png) dan [antrean mobile](./ux_audit_assets/06-human-review-mobile-before.png).

**Dampak.** Pengguna mudah salah menekan kontrol, konten terpotong, dan tugas lapangan sulit dilakukan dengan satu tangan.

**Perbaikan.** Gunakan navigasi mobile yang tidak meluber, target sentuh minimal 44×44 px, form satu kolom, action bar yang tetap terbaca, serta input lokasi berbasis perangkat/pencarian/pin—bukan koordinat manual.

### P1 — Status dan riwayat tidak dapat dipahami sebagai cerita kerja

**Bukti.** Antarmuka tidak memiliki timeline. Detail teknis hanya tersedia melalui event mentah di API, sementara halaman kasus kosong tidak menjelaskan tahapan yang akan dilalui.

**Dampak.** Supervisor tidak dapat mengaudit siapa melakukan apa, kapan, dan mengapa tanpa membaca struktur teknis.

**Perbaikan.** Tampilkan timeline dengan bahasa alami dan status: Belum ditugaskan, Diteruskan ke unit, Diterima unit, Sedang ditangani, Selesai, dan Ditutup.

### P2 — Identitas reviewer dapat diketik bebas

**Bukti.** Form detail berisi `Reviewer ID` yang dapat diedit dan bernilai `reviewer-local`.

**Dampak.** Atribusi keputusan tidak dapat dipercaya sebagai audit trail.

**Perbaikan.** Ambil identitas dari sesi/autentikasi. Bila autentikasi belum tersedia, gunakan konteks pengguna development yang terisolasi, jelas diberi label, dan tidak aktif pada production.

### P2 — Progressive disclosure belum diterapkan

**Bukti.** Seluruh koreksi kategori, urgensi, ringkasan, lokasi, unit, dan koordinat selalu terlihat, bahkan sebelum operator memilih tindakan.

**Dampak.** Beban kognitif tinggi dan pengguna terdorong mengisi data yang belum perlu.

**Perbaikan.** Tampilkan isi temuan dan tindakan utama terlebih dahulu. Buka koreksi hanya bila operator memilih “Perbaiki hasil AI”, dan minta detail penugasan dalam dialog terpisah.

### P2 — Bahasa visual terlalu dekoratif untuk ruang kerja pemerintah

**Bukti.** Header tinggi dengan latar hijau besar, heading serif, aksen emas, bayangan kartu, dan badge teknis mendominasi viewport. Pada mobile, bagian header mengambil ruang sebelum pekerjaan pertama terlihat.

**Dampak.** Kepadatan informasi kerja menurun dan antarmuka terasa seperti landing page, bukan alat operasional harian.

**Perbaikan.** Gunakan header ringkas, satu keluarga sans-serif, palet sipil yang tenang, batas halus, sedikit bayangan, dan hierarki berbasis tipografi serta spacing.

## Temuan aksesibilitas

- Fokus keyboard terlihat pada tab aktif, tetapi urutan tab perlu diverifikasi kembali setelah struktur navigasi diubah.
- Banyak kontrol interaktif di bawah tinggi 44 px, terutama tombol dan field mobile.
- Navigasi tab meluber secara horizontal pada mobile dan membuat orientasi halaman sulit.
- Status tidak boleh hanya mengandalkan warna; label teks perlu dipertahankan.
- Form memerlukan pesan kesalahan yang terhubung ke field, ringkasan error, dan pencegahan submit ganda.
- Tampilan perlu diuji ulang pada zoom 200%, viewport 360×800, 390×844, 768×1024, 1366×768, dan 1440×900.

## Hal yang sudah baik dan perlu dipertahankan

- Data asli ditampilkan berdampingan dengan hasil analisis sehingga keputusan dapat ditelusuri.
- Teks antarmuka dibangun dengan `textContent`, bukan menyisipkan HTML mentah; ini menjadi dasar yang baik untuk pencegahan XSS.
- Fokus keyboard memiliki indikator visual.
- Empty state kasus menjelaskan bahwa belum ada hasil review, walau tindak lanjutnya perlu dibuat lebih operasional.
- Antarmuka sudah membaca database terpadu dan tidak bergantung pada CSV sebagai message bus.

## Urutan perbaikan yang direkomendasikan

1. Kunci model workflow, hak akses, aturan pembentukan kasus, dan kontrak API presentasi.
2. Bangun endpoint temuan, desk review, penugasan, tugas lapangan, kasus, dan timeline.
3. Refactor arsitektur informasi serta copy mitra; isolasi fungsi teknis di Admin & Riset.
4. Implementasikan dashboard operasional dan alur operator dari temuan ke penugasan.
5. Implementasikan pengalaman petugas lapangan mobile-first dan hasil verifikasi.
6. Implementasikan tindak lanjut kasus, riwayat, serta status kerja berbahasa Indonesia.
7. Uji API, aturan domain, keamanan, refresh state, keyboard, error/loading, dan lima ukuran viewport wajib.

## Batas audit

Audit ini tidak mengirim keputusan, tidak membuat kasus, dan tidak mengubah data. Pemeriksaan browser hanya melakukan navigasi, memilih satu kartu untuk melihat detail, mengukur layout, dan menguji fokus keyboard.

## Validasi sesudah refactor

Implementasi diuji kembali pada database QA terisolasi. Alur jalan berlubang berhasil melewati desk review, penugasan, mulai tugas, hasil lapangan terkonfirmasi, pembentukan kasus, dan penerusan kasus ke unit.

- [Beranda sesudah refactor](./ux_audit_assets/07-home-desktop-after.png)
- [Daftar temuan](./ux_audit_assets/08-findings-list-desktop-after.png)
- [Detail temuan](./ux_audit_assets/09-finding-detail-desktop-after.png)
- [Dialog penugasan](./ux_audit_assets/10-assignment-dialog-desktop-after.png)
- [Daftar tugas lapangan](./ux_audit_assets/11-field-tasks-desktop-after.png)
- [Hasil lapangan terkonfirmasi](./ux_audit_assets/12-field-result-confirmed-desktop-after.png)
- [Tugas lapangan mobile 390×844](./ux_audit_assets/13-field-task-mobile-390-after.png)
- [Tindak lanjut supervisor](./ux_audit_assets/14-followup-supervisor-after.png)
- [Ruang Admin & Riset](./ux_audit_assets/15-admin-research-after.png)
- [Beranda mobile 360×800](./ux_audit_assets/16-home-360-after.png)
- [Detail tablet 768×1024](./ux_audit_assets/17-finding-768-after.png)

Pada lima viewport wajib, `scrollWidth` sama dengan `clientWidth` dan kontrol terlihat memiliki tinggi minimum 44 px. Metadata provider, fallback, schema, dan raw JSON tidak muncul pada endpoint maupun layar partner.
