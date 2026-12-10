# SurabayaSambat 🏛️🤖

**SurabayaSambat** adalah platform *monitoring* dan analisis masalah kota Surabaya berbasis AI. Sistem ini mengumpulkan keluhan warga dari komentar media sosial, menganalisis urgensi dan kategorinya menggunakan model AI lokal (Ollama), dan menampilkannya dalam sebuah *dashboard* interaktif secara *real-time*.

## 🌟 Fitur Utama

- **Data Acquisition**: Mengumpulkan komentar dan keluhan warga dari platform media sosial secara terpusat.
- **AI Analysis**: Memanfaatkan *Local LLM* (Ollama) untuk menganalisis sentimen, mengelompokkan kategori masalah, tingkat urgensi, dan mengekstrak lokasi kejadian.
- **Geospatial Mapping**: Menampilkan sebaran masalah di peta interaktif menggunakan Leaflet.
- **Interactive Dashboard**: Menyajikan grafik analitik tren masalah harian, metrik kesehatan sistem, dan efisiensi penanganan.
- **Static Demo Mode**: Mendukung *deployment* statis tanpa *backend* (menggunakan *mock data*) untuk presentasi *pitching* ke investor.

## 🛠️ Tech Stack

- **Backend:** Python, FastAPI, SQLAlchemy, SQLite
- **AI Engine:** Ollama (Local LLM)
- **Frontend:** Vanilla JavaScript (SPA), HTML5, CSS3
- **Visualisasi:** Chart.js, Leaflet.js
- **Deployment Demo:** Vercel (Static)

---

## 🚀 Cara Menjalankan (Full Backend)

Untuk menjalankan versi penuh dengan fitur *scraping* dan analisis AI aktif, Anda memerlukan lingkungan Python dan Ollama.

### Prasyarat
- Python 3.10+
- [Ollama](https://ollama.ai/) terinstal dan berjalan.

### Instalasi & Menjalankan

1. Clone repositori ini:
   ```bash
   git clone https://github.com/Sulthonikamalm/Surabayasambat.git
   cd Surabayasambat
   ```
2. Buat *virtual environment* dan instal *dependencies*:
   ```bash
   python -m venv venv
   source venv/bin/activate  # Di Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. Jalankan aplikasi:
   ```bash
   python run.py
   ```
4. Buka browser dan akses `http://localhost:8000`.

---

## Demo interaktif (lokal dan Vercel)

Jalankan `py -3.11 run_demo.py` dari direktori proyek untuk memakai simulasi Vercel secara lokal pada `http://127.0.0.1:8001`. Demo menyimpan data di `data/demo-local.db` dan membuat dua akun lokal di `data/demo-local-credentials.json`. Gunakan akun `demo-admin` untuk Monitoring Data dan Analisis AI. Akun `demo-petugas` hanya dapat mengakses alur petugas.

Untuk presentasi, buka **Monitoring Data → Ambil Data Terbaru**, tunggu hingga selesai, lalu buka **Analisis AI → Mulai analisis**. Temuan yang sudah dianalisis muncul pada daftar dan peta. Tautan **Lihat contoh pelacakan** membuka skenario jalan berlubang, genangan, dan sampah tanpa login. Foto ilustrasi AI ditampilkan terpisah dari bukti lapangan terverifikasi.

## 🌐 Mode Demo Statis (arsip)

Aplikasi ini dilengkapi dengan versi Demo Statis yang cocok untuk presentasi tanpa perlu menyalakan server AI yang berat. Mode ini menggunakan data simulasi (ekspor dari *database* SQLite).

### Menjalankan Demo Secara Lokal
1. Masuk ke direktori demo:
   ```bash
   cd vercel-demo
   ```
2. Jalankan server lokal:
   ```bash
   npx serve .
   ```

### Update Data Demo
Jika Anda telah mengumpulkan data terbaru dari *backend* dan ingin memperbarui data untuk mode Demo, jalankan skrip ekspor:
```bash
python scripts/export_demo_data.py
```
Skrip ini akan mengambil cuplikan (*snapshot*) data terbaru dari SQLite dan menaruhnya ke dalam folder `vercel-demo/api/`.

---
*Dibangun untuk mewujudkan tata kelola kota Surabaya yang lebih responsif dan cerdas.*
