# Ringkasan migrasi data

Tanggal verifikasi: 17 Juli 2026. Input berasal dari `baseline/legacy_data`, disalin dari dua aplikasi lama tanpa `.env`. Migrator membaca database WAL melalui salinan kerja sementara agar checkpoint SQLite tidak mengubah snapshot.

## Fresh run

| Entitas | Inserted | Existing/merged |
|---|---:|---:|
| Acquisition source | 5 | 0 |
| Post unik | 219 | 11 baris duplikat lintas-sumber digabung |
| Raw signal | 2.609 | 0 |
| Prediksi legacy | 470 | 0 |
| Complaint case terverifikasi | 0 | 0 |
| Rejected row | 0 | — |

Rerun kedua memasukkan 0 sumber, 0 post, 0 signal, dan 0 prediksi; target tetap 2.609 signal/470 prediksi/0 verified case. Semua checksum snapshot sebelum dan sesudah kedua run identik.

## Semantik mapping

- 2.609 row `raw_comments.csv` menjadi `RawSignal`; 19 teks kosong dipertahankan dengan flag provenance, bukan dihapus atau diisi nilai buatan.
- 470 row tabel legacy `complaints` menjadi prediksi kandidat dengan `model_version=legacy-unverified`, `prompt_version=legacy-unversioned`, `schema_valid=false`, dan wajib review.
- 203 label complaint lama tetap merupakan prediksi lama, bukan ground truth.
- Kategori dan prioritas lama dipetakan untuk keterbacaan, tetapi taxonomy asal tetap ditandai legacy.
- Tidak ada row legacy yang dibuat menjadi `ComplaintCase` karena belum ada validasi manusia yang dapat dibuktikan.

Artefak mesin berada di `data/migration/migration_result.json` dan `data/migration/rejected_rows.csv`. Detail audit awal dan checksum ada pada `baseline_report.md`; keputusan mapping lengkap ada pada `migration_plan.md`.
