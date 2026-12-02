# Beauty Catalog HD Cover Updater (Vercel + Local)

Aplikasi web (FastAPI + Pure-HTTP Connectors + Client WASM Remove-BG + Google Drive Auto-Upload) untuk membantu tim **beautykendari.id** memperbarui foto sampul katalog agar seragam **1:1 (`1080×1080`) berlatar putih bersih** dan siap diunggah ulang ke sistem (`Informasi Penjualan` 19 kolom).

## Fitur Utama

1. **Import & Export Format Sistem (19 Kolom Persis)**:
   - Mendukung unggah `.xlsx` / `.csv` format `Admin > Produk > Update informasi penjualan` (`id`, `sku`, `nama`, `status`, `kategori`, `brand`, `deskripsi`, `kandungan`, `cara_pakai`, `foto_1_sampul`..`foto_10`) dan mempertahankan seluruh kolom non-foto tanpa berubah.
2. **Dual Engine Pencarian Packshot**:
   - **Mode Cloud API Cepat (Vercel-ready, tanpa Playwright):** menanyakan katalog resmi **Shopify** (`/products.json`, otomatis untuk Glad2Glow, COSRX, Skintific, The Originote, atau domain Shopify kustom), **Guardian Indonesia GraphQL**, **BeautyHaul**, **INCI Decoder**, dan opsional **Google Images API** (`SERPER_API_KEY` atau `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX`).
   - **Mode Playwright Lokal:** tetap tersedia saat dijalankan di laptop/server lokal untuk scraping DOM browser.
3. **Kurasi Visual + Tempel URL Manual + Hapus Background 1:1 di Browser**:
   - Bandingkan **Foto Lama vs Kandidat HD** per SKU, edit query / **Cari Ulang**, atau tempel URL gambar manual dari Google Images.
   - Saat klik **Proses 1:1 Putih + Upload Drive + Export Excel**, browser tim memproses gambar ke `1080×1080` RGB `#FFFFFF` (memakai AI WASM `@imgly/background-removal` untuk gambar yang belum berlatar putih), mengunggah otomatis ke folder publik **Google Drive**, mengganti `foto_1_sampul` dengan link `https://drive.google.com/uc?export=view&id=<FILE_ID>`, lalu langsung mengunduh `.xlsx` siap upload.
4. **Menu Terpisah `/konten` — Pengisi Deskripsi, Kandungan & Cara Pakai**:
   - Akses melalui tombol menu **Isi Deskripsi & Kandungan** (`/konten`) di navigasi atas.
   - Menarik teks & bahan resmi dari Shopify, Guardian, dan INCI Decoder (plus AI **9Router / OpenAI / Gemini** jika `AI_API_KEY` diisi, atau mesin sintesis Bahasa Indonesia otomatis tanpa API key).
   - Mempertahankan `foto_1_sampul..foto_10` serta isi kolom lama jika opsi **Hanya isi kolom yang masih kosong** aktif.
5. **Proteksi Akses Tim**:
   - Set environment variable `TEAM_ACCESS_PASSWORD` agar aplikasi meminta password tim sebelum digunakan (melindungi `/` dan `/konten` sekaligus).

---

## Panduan Deploy ke GitHub + Vercel (Untuk Delegasi Tim)

### 1. Push ke GitHub
```bash
git init
git add .
git commit -m "Deploy Beauty Catalog HD Cover Updater (Vercel + Google Drive)"
git branch -M main
git remote add origin https://github.com/<username-anda>/<nama-repo>.git
git push -u origin main
```

### 2. Siapkan Google Drive Refresh Token (Sekali Saja)
Agar server Vercel dapat membuat folder publik dan mengunggah hasil gambar 1:1 ke Google Drive Anda:
1. Buka **Google Cloud Console** -> buat OAuth 2.0 Client ID tipe **Desktop app** (atau Web app dengan Authorized redirect URI `http://localhost:8765/callback`), dan aktifkan **Google Drive API**.
2. Jalankan helper script di terminal lokal:
```bash
.venv/bin/python scripts/get_gdrive_token.py
```
3. Login dengan akun Google Drive yang ingin menampung aset foto, lalu salin nilai `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, dan `GOOGLE_REFRESH_TOKEN` yang dicetak di terminal.

### 3. Deploy ke Vercel
1. Login ke [vercel.com](https://vercel.com), klik **Add New -> Project**, lalu import repository GitHub tadi.
2. Pada bagian **Environment Variables**, isi:
   - `TEAM_ACCESS_PASSWORD` = password akses untuk tim Anda
   - `GOOGLE_CLIENT_ID` = dari langkah 2
   - `GOOGLE_CLIENT_SECRET` = dari langkah 2
   - `GOOGLE_REFRESH_TOKEN` = dari langkah 2
   - *(Opsional)* `GOOGLE_DRIVE_PARENT_FOLDER_ID` = ID folder induk di Google Drive agar folder batch tim tersusun di dalamnya
   - *(Opsional)* `SERPER_API_KEY` atau `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX` = fallback pencarian Google Images otomatis
   - *(Opsional untuk Menu `/konten`)* `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL` (untuk 9Router / OpenAI-compatible dengan URL publik; tanpa ini tetap berjalan otomatis)
3. Klik **Deploy**. Setelah selesai, bagikan URL Vercel + password tim ke staf Anda.

---

## Menjalankan Secara Lokal (Full Mode: Playwright + rembg Server-Side)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-local.txt
playwright install chromium
uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload
```

Buka `http://127.0.0.1:8000`.

## Menjalankan Pengujian

```bash
pytest -v
```
