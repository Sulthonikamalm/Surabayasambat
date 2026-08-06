# Alignment dengan Paper 1

Judul kerja: **Human-in-the-Loop Civic Complaint Intelligence Framework for Municipal Triage**.

Kontribusi yang dikunci adalah transformasi *signal-to-case* yang dapat diaudit, bukan scraper Instagram dan bukan klaim chatbot otomatis. Instagram digunakan sebagai studi kasus sumber sinyal publik yang bias secara demografis dan platform; hasilnya tidak boleh digeneralisasi sebagai representasi warga Surabaya.

## Unit analisis

| Tahap | Entitas | Status epistemik |
|---|---|---|
| Observasi | RawSignal | teks/provenance yang dikumpulkan |
| Inferensi | ModelPrediction | kandidat AI/rule yang bisa salah |
| Keputusan | HumanReview | label/koreksi reviewer |
| Operasional | ComplaintCase | hanya complaint yang dikonfirmasi manusia |
| Tindak lanjut | CaseEvent | audit perubahan workflow |

## Desain evaluasi yang didukung

Export `/api/evaluation/annotations.csv` memuat provenance, versi model/prompt/taxonomy, prediksi, evidence, fallback, latency, status review, dan label manusia. Ini mendukung evaluasi complaint detection, macro-F1 category/urgency, evidence validity, location exact/partial match, routing accuracy, fallback rate, latency, review correction rate, dan ambiguity rate.

Gold set harus dibuat oleh minimal dua annotator dengan pedoman eksplisit dan adjudikasi. Pisahkan split waktu/sumber untuk menghindari leakage. Laporkan distribusi kelas dan confidence interval; jangan menghitung prediksi legacy sebagai gold label. Sampai gold set tersedia, semua metrik akurasi berstatus **[UNVERIFIED]**.

## Threats to validity

Selection bias platform, duplicate campaign posts, temporal drift, language/dialect variation, ambiguous jurisdiction, model quantization, geocoder error, reviewer inconsistency, dan routing policy drift harus dibahas. Sistem menyimpan version/provenance dan memaksa review untuk membuat ancaman tersebut terukur, bukan menghapusnya.
