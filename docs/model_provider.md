# Provider Sahabat-AI dan structured output

Provider primer memakai endpoint OpenAI-compatible Ollama lokal (`http://127.0.0.1:11434/v1`) dengan konfigurasi default:

- model ID: `csalab/sahabatai1:llama3_instruct_Q4_K_M`
- quantization: `Q4_K_M`
- model version runtime: `local-ollama`
- prompt: `complaint-extraction-v3`
- taxonomy: `taxonomy-v2`

Periksa instalasi dengan:

```powershell
ollama list
ollama pull csalab/sahabatai1:llama3_instruct_Q4_K_M
python scripts\runtime_preflight.py
```

## Kontrak output

Ollama menerima JSON Schema Pydantic lengkap dengan enum kategori/urgensi dan `extra=forbid`. Keluhan harus mempunyai classification, category, urgency, summary, evidence span, dan informasi lokasi tekstual bila disebutkan.

Setelah ekstraksi, backend memeriksa kutipan secara literal, menangani negasi/hipotesis, menghapus lokasi yang tidak ada di komentar, mengalibrasi kategori/urgensi terhadap petunjuk sumber, mengganti ringkasan yang tidak didukung, dan menjalankan verifier kedua hanya untuk hasil berisiko atau lemah. Bila bukti tidak cukup, sistem abstain atau meminta pemeriksaan—bukan memaksa label. Prompt v3 juga memuat contoh kontras Indonesia–Jawa Surabaya dan aturan precedence agar kata lokasi seperti "jalan" tidak mengalahkan masalah utama seperti sampah, banjir, atau parkir liar.

Pipeline ini memakai pola draft–verification yang sejalan dengan Chain-of-Verification, tetapi implementasi lokal tidak boleh disebut terbukti lebih akurat sebelum diuji pada gold set. `schema_valid` hanya berarti struktur JSON valid; label grounding, provenance prompt, fallback, hasil lama, dan feedback manusia tetap ditampilkan terpisah.

Evidence dan location mention harus benar-benar berasal dari teks komentar. AI hanya mengeluarkan:

- nama lokasi/jalan;
- wilayah atau landmark;
- potongan komentar yang menyebut lokasi;
- kategori, urgensi, ringkasan, dan evidence masalah.

AI tidak boleh menghasilkan latitude/longitude. Modul geospatial secara terpisah melakukan normalisasi, pencarian kandidat, validasi Surabaya, ranking, confidence, dan penyimpanan koordinat. Nama jalan tanpa nomor/landmark hanya dinilai `APPROXIMATE_STREET` dan tidak digambar sebagai titik presisi. Kegagalan, ambiguitas, wilayah umum, dan geocoder nonaktif selalu disimpan tanpa koordinat.

## Kontrol runtime

`SystemState.ai_enabled` adalah switch persisten:

- aktif: signal baru disimpan sebagai `PENDING`;
- tidak aktif: signal baru disimpan sebagai `NOT_REQUESTED`;
- mengaktifkan switch tidak mempromosikan seluruh data lama;
- `POST /api/system/analyze-pending` mempromosikan batch lama secara eksplisit dan mencatat `AnalysisRun`.

Scheduler selalu memeriksa status AI sebelum inference. Data acquisition tidak bergantung pada keberhasilan provider.

## Failure behavior

- Koneksi/timeout: retry terbatas lalu failure attempt dicatat.
- JSON/schema/taxonomy/evidence invalid: output primer ditolak, respons mentah tetap diaudit, dan jalur fallback dapat dipakai.
- Hanya kegagalan koneksi, timeout, atau runtime yang membuka circuit; kesalahan schema/grounding tidak membuat komentar berikutnya diam-diam melewati Sahabat-AI.
- Fallback rule-based selalu ditandai sebagai fallback, berstatus `REVIEW_REQUIRED`, dan tidak dipromosikan sebagai kandidat tepercaya.
- Jika semua provider gagal, signal berstatus gagal/tertunda sesuai orchestrator; teks sumber tetap aman.
- Kegagalan AI tidak menggagalkan scraping dan tidak membuat kategori/lokasi palsu.

## Bukti runtime lokal

Pada 18 Juli 2026, model dengan ID persis di atas tersedia melalui Ollama dan dua inference aktual—bukan mock—lulus tanpa fallback. Kasus positif mendeteksi kategori jalan/transportasi, urgensi tinggi, kutipan bukti, dan lokasi literal `Jalan Ngagel` dalam sekitar 55,0 detik. Kasus kontras `pikire lewat kunu cek ga macet` ditolak sebagai bukan keluhan dalam sekitar 9,9 detik. Angka ini adalah smoke run pada mesin lokal, bukan benchmark atau jaminan kualitas/latency.

Kualitas model belum diukur terhadap gold set multi-annotator. Hasil dashboard harus dibaca sebagai **indikasi berbasis komentar**, bukan jumlah kejadian unik, fakta kondisi lapangan, atau representasi seluruh warga Surabaya. Sebelum menulis klaim jurnal, siapkan anotasi independen minimal dua penilai, adjudikasi, split waktu/sumber, macro-F1 per kategori, confusion matrix, hallucination rate, evidence exactness, serta kurva coverage–risk untuk abstention.
