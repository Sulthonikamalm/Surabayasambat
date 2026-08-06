# Deep audit klasifikasi dan peta — 18 Juli 2026

## Kesimpulan

Angka `Layanan administrasi 112` bukan keluaran Sahabat-AI terbaru. Seluruh 112 baris berasal dari model legacy (`78 legacy-rule_based`, `34 legacy-ollama`) yang dahulu memakai kategori layanan publik sebagai default. Saat kartu Administrasi dipilih, backend lama menghitung distribusi dari subset yang sudah difilter sehingga kartu lain tampak `0`. Tanpa filter kategori, 205 indikasi legacy/current yang terpilih terbagi menjadi Administrasi 112, Jalan 65, Drainase 19, Sampah 8, dan Lainnya 1.

Dashboard lama juga menyebut setiap komentar sebagai satu “masalah”, padahal 205 komentar tersebut hanya berasal dari 34 post. Angka yang bertanggung jawab adalah **indikasi berbasis komentar** dan **jumlah post sumber**, bukan jumlah kejadian unik sampai clustering insiden tersedia.

## Funnel lokasi sebelum hardening

- 205 indikasi keluhan terpilih.
- 140 komentar tidak memiliki location mention.
- 33 mention tidak ditemukan.
- 17 hanya cukup untuk wilayah umum (`AREA_ONLY`).
- 15 record berstatus `RESOLVED`, tetapi hanya 9 koordinat unik.
- Seluruh 15 marker berasal dari hasil legacy; tidak ada marker Sahabat-AI terbaru.

Clustering Leaflet menggabungkan titik berdekatan, sehingga jumlah simbol yang terlihat memang lebih sedikit daripada jumlah record. Sebagian marker lama juga memakai titik tengah jalan yang bukan posisi kerusakan sebenarnya.

## Perbaikan yang diterapkan

1. Dashboard AI terkini dipisahkan dari hasil legacy, fallback, dan prompt terdahulu.
2. Kartu kategori menjadi faceted filter: kategori saudara tetap menunjukkan jumlah yang benar dan filter aktif terlihat jelas.
3. Prompt v3 memeriksa negasi, konteks yang hilang, Bahasa Jawa Surabaya, precedence kategori, dan contoh negatif kontras.
4. Guardrail deterministik menolak frasa seperti `ga macet`, komentar kosong, reaksi tanpa konteks, dan lokasi yang tidak ada secara literal.
5. Verifier kedua hanya dipanggil untuk draft berisiko/lemah; hasil tanpa bukti boleh abstain.
6. Geocoder tidak lagi memakai substring longgar. Kandidat dengan selisih skor kecil ditandai ambigu.
7. Jalan tanpa nomor/landmark ditandai `APPROXIMATE_STREET`, bukan marker presisi.
8. `NO_MENTION`, `NOT_FOUND`, `GEOCODER_ERROR`, `EXTERNAL_DISABLED`, `AMBIGUOUS`, dan `AREA_ONLY` disimpan terpisah dan bebas koordinat.
9. UI menampilkan jumlah record berlokasi, koordinat unik, data tanpa lokasi, rentang tanggal dataset, dan provenance AI.
10. Grafik aktivitas analisis memakai waktu inference, bukan menduplikasi tanggal komentar.

## Batas ilmiah

Structured output yang valid bukan bukti bahwa labelnya benar. Feedback manusia saat audit ini baru satu baris dan belum ada gold set multi-annotator, sehingga sistem tidak boleh mengklaim accuracy, precision, recall, atau F1. Rancangan evaluasi jurnal minimal memerlukan:

- pedoman anotasi taxonomy v2 dan dua annotator independen;
- adjudikasi disagreement serta Cohen's kappa/Krippendorff's alpha;
- split berdasarkan waktu dan akun untuk mengurangi leakage;
- precision, recall, macro-F1, dan confusion matrix per kategori;
- hallucination/unsupported-evidence rate;
- coverage–risk curve untuk selective abstention;
- precision dan coverage lokasi pada level exact point, street/area, dan not found;
- pelaporan terpisah untuk legacy, fallback, dan AI terkini.

Metode draft–verification mengikuti gagasan [Chain-of-Verification](https://aclanthology.org/2024.findings-acl.212/), sedangkan keputusan untuk tidak memaksa label lemah mengikuti [selective prediction/abstention](https://aclanthology.org/2021.acl-long.84/). Keduanya adalah dasar desain, bukan pengganti evaluasi empiris pada data SurabayaSambat.
