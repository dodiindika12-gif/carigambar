# Beauty Catalog HD Cover & Content Updater (`beautykendari.id`)

Aplikasi web internal berbasis **FastAPI** untuk tim **beautykendari.id** dalam menyiapkan katalog siap unggah ke sistem (`Admin > Produk > Update informasi penjualan`, format baku 19 kolom `.xlsx`), mencakup dua menu utama:

1. **Menu 1 (`/`) - Foto Katalog 1:1 (`1080×1080`)**: mencari packshot HD resmi multi-sumber, kurasi per SKU, hapus background otomatis di browser (WASM) atau server (`rembg`), konversi ke kanvas `1080×1080` RGB `#FFFFFF`, upload ke folder publik Google Drive, lalu ekspor `.xlsx`.
2. **Menu 2 (`/konten`) - Isi Deskripsi, Kandungan & Cara Pakai**: menarik data produk dan daftar bahan aktif (INCI) dari sumber resmi, menyusun teks Bahasa Indonesia terstruktur (via AI **9Router / OpenAI / Gemini** atau generator rule-based tanpa API key), lalu ekspor `.xlsx` tanpa menyentuh kolom foto.

---

## Daftar Isi

- [1. Arsitektur & Struktur Proyek](#1-arsitektur--struktur-proyek)
- [2. Teknik Pencarian & Validasi Akurasi Produk](#2-teknik-pencarian--validasi-akurasi-produk)
- [3. Cara Sistem Bekerja (Alur End-to-End)](#3-cara-sistem-bekerja-alur-end-to-end)
- [4. Keamanan & Autentikasi Tim](#4-keamanan--autentikasi-tim)
- [5. Cara Install & Menjalankan Secara Lokal](#5-cara-install--menjalankan-secara-lokal)
- [6. Setup Google Drive OAuth2 (Sekali Saja)](#6-setup-google-drive-oauth2-sekali-saja)
- [7. Deploy ke GitHub & Vercel](#7-deploy-ke-github--vercel)
- [8. Daftar Environment Variables](#8-daftar-environment-variables)
- [9. Ringkasan Endpoint API (Untuk Pengembangan Lanjutan)](#9-ringkasan-endpoint-api-untuk-pengembangan-lanjutan)
- [10. Pengujian (Testing)](#10-pengujian-testing)

---

## 1. Arsitektur & Struktur Proyek

Aplikasi dirancang dengan arsitektur **Dual-Runtime** agar kode yang sama dapat berjalan di **Vercel Serverless** (tanpa browser headless dan tanpa dependensi C/ML berat) maupun di **Mesin Lokal/VPS** (dengan Playwright + `rembg` server-side).

```text
Scrapping/
├── api/
│   └── index.py                  # Entrypoint ASGI Vercel Serverless (expose FastAPI app)
├── backend/
│   ├── app.py                    # FastAPI app, middleware auth, router halaman & semua REST API
│   ├── auth.py                   # Autentikasi password tim via cookie HMAC-SHA256 (HttpOnly)
│   ├── config.py                 # Model Pydantic, preset sumber, deteksi runtime (Vercel/Playwright)
│   ├── catalog_io.py             # Parser .xlsx/.csv, alias 19 kolom sistem, template & sample data
│   ├── exporter.py               # Builder Excel .xlsx 19 kolom + sheet panduan & extra_sheets
│   ├── query_cleaner.py          # Smart Query Cleaner (normalisasi judul marketplace Indonesia)
│   ├── fast_search.py            # Pencarian Pure-HTTP cepat (Shopify, Guardian, BeautyHaul, INCI, Serper/CSE) + proteksi SSRF
│   ├── multi_scraper.py          # Engine Playwright lokal multi-sumber (Sociolla, Watsons, BeautyHaul, dll.)
│   ├── scraper.py                # Engine Playwright single-target untuk CLI (scrape.py)
│   ├── url_utils.py              # Normalisasi URL, srcset parser, deduplikasi CDN, dan packshot scorer
│   ├── image_tools.py            # Probe dimensi & white-BG via Pillow, rembg lokal, 1:1 1080px, ZIP manifest
│   ├── drive_client.py           # Klien Google Drive REST v3 via pure httpx (OAuth token cache + retry backoff)
│   ├── content_generator.py      # Ekstraktor teks resmi & generator deskripsi/kandungan/cara pakai (LLM & Zero-Key ID)
│   └── jobs.py                   # Job manager in-memory + SSE streaming untuk mode Playwright lokal
├── frontend/
│   ├── index.html                # UI Menu 1: Pencari & Kurasi Foto Katalog 1:1
│   ├── konten.html               # UI Menu 2: Pengisi Deskripsi, Kandungan & Cara Pakai
│   ├── app.js                    # Logika Menu 1, WASM remove-bg (@imgly/background-removal), Canvas 1080px, upload Drive
│   ├── konten.js                 # Logika Menu 2, cache per base_key varian, bulk generate & export Excel
│   └── styles.css                # Desain UI (Busana Leader Dashboard / glassmorphism)
├── data/
│   └── sources_config.json       # Konfigurasi default prioritas sumber & selector CSS
├── scripts/
│   └── get_gdrive_token.py       # Script CLI OAuth lokal untuk memperoleh GOOGLE_REFRESH_TOKEN
├── tests/                        # Unit & integration tests (pytest)
├── scrape.py                     # CLI standalone untuk scraping Playwright
├── requirements.txt              # Dependensi ringan untuk Vercel Serverless (Pure Python/HTTP)
├── requirements-local.txt        # Dependensi penuh lokal (+ uvicorn, playwright, rembg, onnxruntime, pytest)
├── vercel.json                   # Routing Vercel (/static/* -> frontend/, sisanya -> api/index.py, maxDuration 60s)
└── .env.example                  # Template environment variables
```

---

## 2. Teknik Pencarian & Validasi Akurasi Produk

Kualitas hasil katalog bergantung pada 4 lapisan penyaringan sebelum kandidat gambar atau teks ditampilkan ke user:

### 2.1 Smart Query Cleaner (`backend/query_cleaner.py`)
Judul produk dari marketplace Indonesia sering penuh kata promosi dan opsi ukuran campur aduk. Fungsi `clean_product_query(brand, product_name, variant)` membersihkan judul dengan langkah berurutan:
1. **Hapus kurung & emoji**: menghapus teks di `[...]`, `(...)`, `【...】`, `{...}`, serta blok Unicode emoji.
2. **Hapus frasa noise (`NOISE_PHRASES`)**: membuang kata seperti `ready stock`, `100% original`, `ori`, `bpom`, `termurah`, `terlaris`, `best seller`, `free gift`, `promo`, `diskon`, `grosir`, `COD`, `resmi`, `official store`, `kemasan baru`, `tahan lama`, `halal`.
3. **Pemisahan segmen `-` / `|`**: memisahkan nama inti produk dan segmen terakhir (varian/shade/ukuran).
4. **Deduplikasi brand & ekspansi**: menghapus nama brand berulang di awal kalimat termasuk aliasnya (`OMG` / `oh my glam`, `Y.O.U` / `you beauty`, `MAKE OVER` / `makeover`, dll.).
5. **Pembersihan segmen inti**: memotong alternatif setelah `/` (kecuali rasio seperti `SPF 50+/PA+++`), menghapus rentang shade (`Shade 1-15`), menghapus angka berat/durasi (`3.5g`, `16 Jam`) agar query fokus, dan membuang filler umum (`pembersih wajah`, `cuci muka`, `skincare`, `kosmetik`).
6. **Smart Title Case & Normalisasi**: menyeragamkan ejaan (`bengkuang` -> `Bengkoang`), mempertahankan akronim (`SPF`, `PA+++`, `AHA`, `BHA`, `PHA`, `OMG`, `BPOM`), satuan huruf kecil (`ml`, `gr`, `oz`), dan multiplier (`5X`).

Contoh transformasi:
```text
Input : brand="OVALE", product_name="OVALE Facial Lotion - Pembersih Wajah 200ml / 100ml / Bengkoang - BENGKUANG,200ml"
Output: "Ovale Facial Lotion Bengkoang 200ml"
```

### 2.2 Dual Engine Pencarian Packshot

#### A. Mode Cloud API Cepat (`backend/fast_search.py` -> `search_single_sku_fast`)
Digunakan di Vercel dan secara default saat memilih Mode Cloud API Cepat (<5 detik per SKU, tanpa browser headless):
1. **Prioritas #1 - Shopify Official Storefront (`/products.json`)**:
   - Otomatis mengenali brand Shopify (`KNOWN_SHOPIFY_STORES`: `glad2glow`/`g2g`, `cosrx`, `skintific`, `theoriginote`/`originote`) atau domain override dari input UI (`shopify_domain`).
   - Mengambil hingga 4 halaman x 250 produk (`limit=250`) dan menyimpannya di cache memori selama 15 menit (`SHOPIFY_CACHE_TTL_SECONDS = 900`) untuk menghemat request dalam satu batch.
   - Mencocokkan produk + varian (`variants`) beserta `featured_image`. Jika mode `priority_fallback` aktif dan sudah ditemukan gambar HD (`>= min_hd_px`), pencarian langsung selesai tanpa memanggil sumber lain.
2. **Prioritas #2 - Pencarian Paralel Guardian Indonesia + BeautyHaul**:
   - **Guardian Indonesia**: memanggil endpoint GraphQL `https://guardianindonesia.co.id/graphql` dengan `GUARDIAN_GRAPHQL_QUERY` (mengambil `image`, `media_gallery`, dan `variants`).
   - **BeautyHaul**: mengambil halaman `https://www.beautyhaul.com/search?q={query}` dan mengekstrak URL gambar produk resolusi tinggi.
3. **Fallback (< 2 kandidat mentah) - INCI Decoder & Google Images API**:
   - **INCI Decoder**: mencari `/products/...` dan mengambil gambar dari `incidecoder-content.storage.googleapis.com` dengan prioritas `@2x`.
   - **Google Images API (opsional)**: jika diset `SERPER_API_KEY` (`google.serper.dev/images`) atau `GOOGLE_CSE_API_KEY` + `GOOGLE_CSE_CX` (`googleapis.com/customsearch/v1`), hasil tetap disaring terhadap domain marketplace/sosmed non-packshot (`BAD_IMAGE_HOST_KEYWORDS`: `shopee`, `tokopedia`, `lazada`, `bukalapak`, `blibli`, `tiktokcdn`, `fbcdn`, `pinterest`).

#### B. Mode Playwright Lokal (`backend/multi_scraper.py` -> `MultiSourceCatalogScraper`)
Hanya tersedia bila `playwright` terpasang di environment lokal (dinonaktifkan otomatis di Vercel). Membuka Chromium headless untuk melakukan pencarian DOM pada sumber di `data/sources_config.json` (Shopify, Guardian, BeautyHaul, Sociolla, Watsons Indonesia, atau situs kustom), mengklik opsi shade/varian jika ada, lalu mengekstrak `srcset`, `data-zoom-image`, `data-large_image`, dan galeri produk.

### 2.3 Validasi Kemiripan Produk & Anti Salah Kategori (`is_confident_product_match`)
Untuk mencegah kesalahan umum di mana **brand dan ukuran sama tetapi jenis produk berbeda** (contoh nyata: SKU `WARDAH Roll On For Her/Him 60 ml` cocok secara token dengan `Wardah Lightening Face Mist 60 ml`), sistem menerapkan fungsi `is_confident_product_match(brand, product_name, candidate_title, kategori)` di `backend/fast_search.py` (dipakai di pencarian foto **dan** pencarian teks Menu 2):
1. **Pengecekan Kelompok Bentuk Produk (`PRODUCT_FORM_GROUPS`)**:
   - Memetakan kata kunci kategori/bentuk seperti `deodorant` (`roll on`, `deodorant`, `antiperspirant`), `face_mist` (`face mist`, `setting spray`), `body_mist`, `cushion`, `sunscreen`, `cleanser`, `micellar`, `toner`, `lip`, `acne_patch`, `eye_lash`, `shampoo`, `scrub`, `powder`.
   - Jika produk target dan kandidat sama-sama terdeteksi memiliki kelompok bentuk namun irisannya kosong (mis. `deodorant` vs `face_mist`), kandidat **langsung ditolak** (`False, 0.0`).
2. **Irisan Token Inti Non-Brand**:
   - Mengeluarkan token brand (termasuk alias `g2g`/`glad2glow`), satuan/kata umum (`NON_DISTINCTIVE_TOKENS`: `ml`, `gr`, `for`, `her`, `him`, `full`, `refill`, `original`, `bpom`, dll.), dan angka murni.
   - Kandidat wajib berbagi minimal 1 token inti khas, dan jika nama produk memiliki >= 2 token inti, minimal rasio kecocokan `core_ratio >= 0.45` atau berbagi >= 2 token inti.
3. **Skor Varian & Penalti Refill (`_text_similarity_score`)**:
   - Memberi bonus `+0.25` per sinyal varian yang cocok (volume `ml`/`gr`, kode shade 2 digit `01`..`09`, kata kunci `refill`, `full`, `mini`, `matte`, `glow`, `cushion`, dll.).
   - Memberi penalti `-0.45` jika query meminta `refill` tetapi kandidat bukan `refill` (dan `-0.35` sebaliknya).

### 2.4 Deteksi Kualitas Gambar, Anti-Ikon, & Sistem Scoring (`backend/url_utils.py`, `backend/image_tools.py`)
Setiap kandidat URL (maksimal 10 kandidat setelah deduplikasi URL CDN lewat `_canonical_dedup_key`) di-probe secara paralel (`asyncio.Semaphore(5)`) oleh `probe_remote_image_info` (batas stream 4 MB) lalu dinilai:
1. **Filter URL Awal (`is_relevant_product_image`)**: menolak `data:`, `blob:`, `.svg`, `.ico`, serta kata kunci non-produk di URL (`IGNORED_KEYWORDS`: `logo`, `favicon`, `sprite`, `payment`, `qris`, `halal`, `bpom`, `icon-`, `banner-promo`, dll.).
2. **Deteksi Ikon Garis Datar (`is_flat_icon_graphic`)**: untuk gambar <= `550px`, memeriksa keragaman warna (resize `64×64`, kuantisasi 24-level). Jika jumlah warna unik <= 4 atau >= 45% putih dengan <= 2 hue jenuh, dianggap ikon UI dan dibuang. Gambar dengan `max_dim < 180px` juga dibuang.
3. **Deteksi Background Putih (`is_white_background`)**: menghitung rata-rata RGB di 4 sudut gambar (patch 4% sisi, maks 12px). Jika rata-rata `R, G, B >= 240`, kandidat ditandai berlatar putih bersih.
4. **Rumus Skor Kandidat (`score_packshot_candidate`)**:
   - **Resolusi (`min_dim`)**: `>= 1000px` (+120), `>= 800px` (+105), `>= 700px` (+90), `>= 500px` (+70), `>= 300px` (+30), lainnya (+5).
   - **Latar Putih**: `+80` jika putih dan `max_dim >= 800px`, atau `+35` jika putih lebih kecil.
   - **Rasio Aspek (`width / height`)**: persegi `0.85..1.18` (+30), `0.65..1.45` (+15), di luar itu (-20).
   - **Petunjuk URL**: `+12` jika mengandung `packshot`, `front`, `main`, `primary`, `zoom`, `large`, `original`, `1080`, `1200`; `-15` jika `swatch`, `texture`, `lifestyle`, `model`, `banner`, `promo`, `thumb`.
   - **Bonus Sumber Resmi**: `+35` tambahan untuk `shopify_official`, dikurangi posisi urutan (`min(index, 10) * 2.5`).
   - Kandidat diurutkan berdasarkan `(is_hd, score)` menurun.

---

## 3. Cara Sistem Bekerja (Alur End-to-End)

### 3.1 Import & Kontrak Excel 19 Kolom (`catalog_io.py` & `exporter.py`)
- Sistem menerima `.xlsx` atau `.csv` dari menu `Admin > Produk > Update informasi penjualan`.
- Kolom baku yang selalu dihasilkan saat ekspor:
  `id`, `sku`, `nama`, `status`, `kategori`, `brand`, `deskripsi`, `kandungan`, `cara_pakai`, `foto_1_sampul`, `foto_2` .. `foto_10`.
- Parser mengenali berbagai alias header (`COLUMN_ALIASES`) serta menyimpan sheet lain selain sheet utama di `extra_sheets` (mis. sheet `Kategori`, `Brand`, `Panduan`) agar ikut dikembalikan saat ekspor.
- **Perlindungan Data Lama**:
  - Jika sebuah SKU berstatus `not_found` atau dilewati pada Menu 1, `exporter.py` tetap mempertahankan daftar `existing_photos` asli sehingga gambar lama di toko tidak ikut terhapus.
  - Pada Menu 2 (`/konten`), checkbox **Hanya isi kolom yang masih kosong** mencegah tim menimpa teks yang sudah terisi manual.

### 3.2 Alur Menu 1 (`/`): Pencarian Foto, Remove-BG Browser, Google Drive, & Ekspor
1. **Upload Katalog -> Smart Query Cleaner**: browser mengirim file ke `POST /api/catalog/upload`. Backend mengembalikan daftar SKU beserta `auto_query`.
2. **Batch Search per SKU (Client-Orchestrated)**:
   - Di mode Cloud API Cepat, `frontend/app.js` mengelola antrean batch dengan **concurrency 1..4** (termasuk Pause/Resume/Cancel) dan memanggil `POST /api/sku/search` satu per satu agar setiap request cepat (<5-10 detik) dan tidak menabrak limit timeout Vercel (`maxDuration: 60s`).
3. **Kurasi & Tempel URL Manual**:
   - Staf dapat membandingkan **Foto Lama vs Kandidat HD**, mengganti query lalu **Cari Ulang**, atau menempel URL gambar manual.
4. **Konversi 1:1 `1080×1080` Putih di Browser + Upload Google Drive**:
   - Ketika staf klik **Proses 1:1 Putih + Upload Drive + Export Excel**:
     1. Browser memanggil `POST /api/drive/init-folder` untuk membuat folder publik (`role: reader`, `type: anyone`).
     2. Untuk tiap SKU yang siap, browser mengambil gambar sumber lewat `GET /api/image-proxy?url=...` (mengatasi CORS CDN eksternal secara aman).
     3. Di browser (`processImageBlobToSquare1080`), sistem memeriksa 4 sudut kanvas (`areImageCornersWhite`, threshold `248`). Jika belum putih dan toggle **Auto-Remove BG** aktif, browser memuat modul WASM `@imgly/background-removal@1.5.5` untuk menghapus latar belakang, lalu memotong bounding box objek opak (`alpha > 15`).
     4. Produk digambar ulang terpusat pada kanvas **1080×1080 px `#FFFFFF`** (area maksimal `930px` untuk hasil cutout agar margin seragam, atau `970px` untuk gambar yang sudah berlatar putih) dengan `imageSmoothingQuality = "high"`, lalu diekspor sebagai JPEG (`quality = 0.93`).
     5. File dikirim ke `POST /api/drive/upload-image` (jeda 350ms antar request agar ramah rate-limit Google API), lalu server mengunggah via `drive_client.py` (cache access token OAuth2 + retry exponential backoff pada HTTP `401/403/429/5xx`).
     6. `foto_1_sampul` SKU diganti dengan URL langsung `https://drive.google.com/uc?export=view&id=<FILE_ID>`.
     7. Terakhir, `POST /api/export-catalog` menghasilkan file `.xlsx` 19 kolom siap unggah ke admin toko.
   - *(Opsional Lokal)*: jika berjalan di laptop lokal tanpa Drive, tombol **Download ZIP Gambar** memanggil `POST /api/export-zip` yang memakai `Pillow` + `rembg` (`silueta` model) di sisi server dan menyertakan `manifest.csv`.

### 3.3 Alur Menu 2 (`/konten`): Pengisian Deskripsi, Kandungan & Cara Pakai
1. **Pengelompokan Varian Sejenis (`build_base_product_key`)**:
   - SKU dengan formula sama namun berbeda shade/ukuran (mis. `Cushion 01 Buttercream` dan `Cushion 02 Praline`, atau `30ml` dan `50ml`) dinormalisasi menjadi kunci kanonik `<brand>|<nama_inti>`.
   - Jika opsi **Samakan varian produk sejenis** aktif, setelah 1 varian selesai digenerate oleh server, varian sejenis berikutnya otomatis menyalin hasil tersebut dari cache browser (`state.baseCache`) tanpa mengulang panggilan API. Staf juga dapat menekan tombol **Samakan Varian Sejenis** di kartu mana saja setelah mengedit manual.
2. **Lookup Pengetahuan Produk (`lookup_product_knowledge`)**:
   - Memanggil paralel 3 sumber: Shopify `body_html` -> HTML-to-text, Guardian GraphQL `short_description` & `description`, serta halaman produk INCI Decoder (ekstrak tautan `/ingredients/...` hingga 25 bahan + `#product-details-content`).
   - Seluruh sumber divalidasi dengan `is_confident_product_match(..., kategori=kategori)` sebelum masuk konteks.
3. **Generasi Teks Bahasa Indonesia (`generate_product_copy`)**:
   - **Jalur LLM (opsional, jika toggle AI aktif dan key tersedia)**: mengirim prompt terstruktur + referensi sumber ke endpoint OpenAI-compatible / **9Router** (`AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`, fallback otomatis bila server tidak mendukung `response_format: json_object`), atau ke **Google Gemini API** (`GEMINI_API_KEY`, `GEMINI_MODEL`). Output dipaksa berbentuk JSON dengan 3 key (`deskripsi`, `kandungan`, `cara_pakai`).
   - **Jalur Smart ID Zero-Key (otomatis jika AI tidak dikonfigurasi, gagal, atau toggle AI dimatikan)**:
     - **Deskripsi (`_infer_description`)**: mengekstrak kalimat Bahasa Indonesia dari sumber resmi jika tersedia, atau merangkai deskripsi bersih dari jenis produk (`_infer_product_type_label`) + sinyal manfaat (`BENEFIT_SIGNAL_PHRASES`).
     - **Kandungan (`_infer_hero_ingredients_from_text`)**: mencocokkan nama produk, teks sumber, dan daftar INCI terhadap kamus `KNOWN_INGREDIENT_ROLES` (40+ hero ingredients seperti Niacinamide, Ceramide, Centella, SymWhite 377, Tranexamic Acid, UV Filter Complex, dll.) dalam format bullet `• Nama Bahan: Fungsi`, dengan fallback berbasis kategori bila daftar INCI kosong.
     - **Cara Pakai (`_infer_usage`)**: mengekstrak bagian "Cara Pakai / Cara Penggunaan" berbahasa Indonesia dari sumber, atau memilih panduan langkah bernomor (`1. ... 2. ... 3. ...`) yang spesifik sesuai jenis produk dari `CATEGORY_USAGE_GUIDES`.

---

## 4. Keamanan & Autentikasi Tim

1. **Autentikasi Password Tim (`backend/auth.py`)**:
   - Jika `TEAM_ACCESS_PASSWORD` diisi, middleware `team_auth_middleware` di `backend/app.py` memblokir semua endpoint `/api/*` (kecuali `/api/health`, `/api/auth/status`, `/api/auth/login`, `/api/auth/logout`) dengan HTTP `401` sampai pengguna login.
   - Login menyetel cookie `bk_team_session` (`HttpOnly`, `SameSite=Lax`, `Secure` saat HTTPS, masa berlaku 7 hari) yang ditandatangani dengan HMAC-SHA256 (`AUTH_SECRET` atau turunan SHA-256 dari `TEAM_ACCESS_PASSWORD`).
   - Jika `TEAM_ACCESS_PASSWORD` kosong, mode terbuka aktif secara otomatis (cocok untuk development lokal).
2. **Mitigasi SSRF pada Image Proxy & Drive Upload (`validate_public_http_url`)**:
   - Hanya mengizinkan skema `http://` atau `https://`.
   - Menolak `localhost`, `127.0.0.1`, `::1`, domain `.local`, serta IP/hasil resolusi DNS yang mengarah ke jaringan privat, loopback, link-local, atau reserved.
   - Membatasi ukuran unduhan `/api/image-proxy` maksimal `15 MB` dan memverifikasi payload benar-benar file gambar yang valid lewat Pillow.

---

## 5. Cara Install & Menjalankan Secara Lokal

### Prasyarat
- **Python 3.10+** (direkomendasikan 3.11 atau 3.12; proyek ini juga telah diuji pada Python 3.14).
- **Git**.

### Opsi A: Install Mode Ringan / Cloud Dev (Cepat, Tanpa Browser Scraping Lokal)
Cocok jika tim Anda hanya mengembangkan API, UI frontend, Menu `/konten`, atau menguji alur yang sama persis dengan environment Vercel:

```bash
git clone <url-repo-github-anda>
cd Scrapping

python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements.txt
pip install uvicorn pytest pytest-asyncio
```

### Opsi B: Install Mode Lokal Penuh (Playwright + `rembg` Server-Side + CLI)
Gunakan opsi ini jika Anda ingin menjalankan **Mode Playwright Lokal** (scraping DOM Sociolla/Watsons/dll.), fitur ZIP dengan `rembg` di sisi server, atau CLI `scrape.py`:

```bash
git clone <url-repo-github-anda>
cd Scrapping

python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1

pip install -r requirements-local.txt
playwright install chromium
```

### Konfigurasi `.env` Lokal & Menjalankan Server
1. Salin template environment variables:
   ```bash
   cp .env.example .env
   ```
2. Edit `.env` sesuai kebutuhan (untuk dev lokal cepat tanpa login, kosongkan `TEAM_ACCESS_PASSWORD` dan muat variabel ke shell jika diperlukan, atau export di terminal).
3. Jalankan server FastAPI:
   ```bash
   # Memuat .env (opsional di bash) lalu jalankan uvicorn
   set -a && [ -f .env ] && source .env && set +a
   uvicorn backend.app:app --host 127.0.0.1 --port 8000 --reload
   ```
4. Buka di browser:
   - **Menu 1 (Foto Katalog 1:1)**: `http://127.0.0.1:8000/`
   - **Menu 2 (Isi Deskripsi & Kandungan)**: `http://127.0.0.1:8000/konten`
   - **Cek status runtime & integrasi**: `http://127.0.0.1:8000/api/health`
   - **Swagger / OpenAPI Docs**: `http://127.0.0.1:8000/docs`

### Menjalankan CLI Standalone (Opsional, Mode Lokal)
```bash
python scrape.py --preset shopify --url https://www.glad2glow.com/ --max-products 10 --verbose
```

---

## 6. Setup Google Drive OAuth2 (Sekali Saja)

Agar server dapat membuat folder batch publik dan mengunggah hasil gambar `1080×1080` ke Google Drive:
1. Buka **Google Cloud Console** -> pilih/buat project -> **APIs & Services > Library** -> aktifkan **Google Drive API**.
2. Buka **Google Auth Platform / OAuth consent screen**:
   - Pilih **External** (atau Internal jika Workspace) -> tambahkan akun Google pengelola aset ke **Test users** (jika status aplikasi masih Testing).
   - Tambahkan scope `https://www.googleapis.com/auth/drive.file`.
3. Buka **Credentials > Create Credentials > OAuth client ID**:
   - Pilih **Web application** dengan Authorized redirect URI `http://localhost:8765/callback` (atau Desktop app jika mengizinkan redirect localhost).
4. Jalankan helper script di terminal lokal:
   ```bash
   python scripts/get_gdrive_token.py
   ```
5. Masukkan `GOOGLE_CLIENT_ID` dan `GOOGLE_CLIENT_SECRET`, login lewat browser yang terbuka, lalu salin output `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, dan `GOOGLE_REFRESH_TOKEN`.
6. *(Opsional)* Buat folder induk di Google Drive (mis. `Katalog BeautyKendari`), buka di browser, lalu salin ID folder dari URL (`https://drive.google.com/drive/folders/<ID_FOLDER>`) untuk diisi ke `GOOGLE_DRIVE_PARENT_FOLDER_ID`.

---

## 7. Deploy ke GitHub & Vercel

Proyek sudah memiliki `vercel.json` dan `api/index.py` siap pakai (`maxDuration: 60` detik, menyertakan `frontend/**` dan `data/**`).

### Langkah 1: Push ke GitHub
```bash
git add .
git commit -m "Update katalog beautykendari"
git push origin main
```

### Langkah 2: Import & Konfigurasi di Vercel
1. Login ke [vercel.com](https://vercel.com) -> **Add New > Project** -> import repository GitHub.
2. Vercel otomatis membaca `requirements.txt` dan `vercel.json`.
3. Buka **Settings > Environment Variables**, tambahkan variabel yang diperlukan (lihat Bagian 8).
4. Klik **Deploy**. Setiap `git push` ke branch `main` berikutnya akan memicu auto-redeploy ke URL produksi dalam ~1 menit.

> **Catatan Vercel Serverless**:
> - Jangan menambahkan `playwright`, `rembg`, atau `onnxruntime` ke `requirements.txt` (khusus `requirements-local.txt`), karena ukuran bundle Vercel Serverless dibatasi dan pemrosesan remove-BG sudah berjalan di browser tim melalui WASM.
> - Filesystem Vercel bersifat read-only kecuali `/tmp`. File sample/export sementara dan modifikasi `sources_config.json` runtime otomatis diarahkan ke `/tmp` saat variabel env `VERCEL` terdeteksi (`backend/config.py`, `backend/jobs.py`).

---

## 8. Daftar Environment Variables

| Variabel | Wajib? | Fungsi & Keterangan |
| --- | --- | --- |
| `TEAM_ACCESS_PASSWORD` | Disarankan | Password login tim untuk melindungi akses UI & `/api/*`. Kosongkan jika ingin tanpa login. |
| `AUTH_SECRET` | Opsional | Kunci rahasia HMAC cookie sesi. Jika kosong, diturunkan otomatis dari `TEAM_ACCESS_PASSWORD`. |
| `GOOGLE_CLIENT_ID` | Wajib (untuk Drive) | OAuth2 Client ID dari Google Cloud Console. |
| `GOOGLE_CLIENT_SECRET` | Wajib (untuk Drive) | OAuth2 Client Secret dari Google Cloud Console. |
| `GOOGLE_REFRESH_TOKEN` | Wajib (untuk Drive) | Refresh token hasil `scripts/get_gdrive_token.py` (scope `drive.file`). |
| `GOOGLE_DRIVE_PARENT_FOLDER_ID` | Opsional | ID folder induk Google Drive agar folder batch tim tersusun di dalamnya. |
| `SERPER_API_KEY` | Opsional | API Key Serper.dev untuk fallback pencarian Google Images (`POST /api/sku/search`). |
| `GOOGLE_CSE_API_KEY` | Opsional | Alternatif Serper: Google Custom Search API Key (harus berpasangan dengan `GOOGLE_CSE_CX`). |
| `GOOGLE_CSE_CX` | Opsional | Search Engine ID untuk Google Custom Search API. |
| `AI_API_KEY` | Opsional (Menu 2) | API key untuk 9Router atau provider OpenAI-compatible (juga menerima `OPENAI_API_KEY`). |
| `AI_BASE_URL` | Opsional (Menu 2) | Base URL endpoint OpenAI-compatible, mis. `https://domain-9router-anda/v1` (harus bisa diakses publik jika di Vercel; default `https://api.openai.com/v1`). |
| `AI_MODEL` | Opsional (Menu 2) | Nama model LLM untuk `AI_BASE_URL` (default `gpt-4o-mini`). |
| `GEMINI_API_KEY` | Opsional (Menu 2) | Alternatif jika `AI_API_KEY` kosong: memakai Google Gemini REST API. |
| `GEMINI_MODEL` | Opsional (Menu 2) | Nama model Gemini (default `gemini-2.5-flash`). |
| `REMBG_MODEL` | Opsional (Lokal) | Nama model `rembg` untuk ZIP server-side lokal (default `silueta`). |

---

## 9. Ringkasan Endpoint API (Untuk Pengembangan Lanjutan)

| Method & Path | Auth | Deskripsi |
| --- | --- | --- |
| `GET /` & `GET /konten` | Publik (UI) | Menyajikan `frontend/index.html` dan `frontend/konten.html` |
| `GET /api/health` | Publik | Status runtime (`vercel_runtime`, `playwright_available`, `rembg_available`, `drive_status`, `ai`, `auth_required`) |
| `GET /api/auth/status`, `POST /api/auth/login`, `POST /api/auth/logout` | Publik | Cek sesi, login password tim, dan hapus cookie |
| `POST /api/catalog/upload` | Tim | Upload `.xlsx` / `.csv` -> kembalikan `items`, `auto_query`, `sheet_name`, `extra_sheets` |
| `GET /api/catalog/sample` & `GET /api/catalog/template` | Tim | Data sample JSON & unduh template `.xlsx` 19 kolom |
| `POST /api/query/clean` | Tim | Bersihkan batch judul produk via `clean_product_query` |
| `POST /api/sku/search` | Tim | Pencarian foto Pure-HTTP 1 SKU (dipanggil paralel oleh frontend di Vercel/Cloud Mode) |
| `GET /api/image-proxy?url=...` | Tim | Proxy gambar anti-SSRF untuk pratinjau & canvas WASM browser |
| `GET /api/drive/status`, `POST /api/drive/init-folder`, `POST /api/drive/upload-image` | Tim | Cek status, buat folder publik, dan upload JPG `1080×1080` ke Google Drive |
| `POST /api/content/generate` | Tim | Lookup sumber resmi + generasi `deskripsi`, `kandungan`, `cara_pakai` + `base_key` |
| `POST /api/export-catalog` | Tim | Ekspor `items` + `extra_sheets` ke `.xlsx` format baku 19 kolom |
| `POST /api/export-zip` | Tim | *(Lokal/Full)* Unduh bundel gambar terpilih (opsional 1:1 & `rembg`) + `manifest.csv` |
| `GET/PUT /api/sources`, `POST /api/sources/reset` | Tim | Kelola konfigurasi sumber website |
| `POST /api/catalog-jobs` & `/api/catalog-jobs/{id}/*` | Tim | *(Lokal Playwright)* Manajemen job scraping DOM + SSE streaming |

---

## 10. Pengujian (Testing)

Pastikan `pytest` dan `pytest-asyncio` sudah terpasang (termasuk di `requirements-local.txt`), lalu jalankan:

```bash
# Jalankan seluruh test suite
pytest -v

# Jalankan test spesifik mode Vercel/serverless & validasi akurasi produk
pytest tests/test_vercel_serverless.py -v

# Jalankan test query cleaner, URL scoring & exporter
pytest tests/test_exporter.py tests/test_url_utils.py -v
```
