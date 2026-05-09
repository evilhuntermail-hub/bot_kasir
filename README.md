# 🧾 Bot Telegram Pencatat Harga Struk

Bot Telegram untuk mencatat dan memantau harga barang dari foto struk belanja.
Kirim foto → OCR otomatis → simpan ke database → deteksi naik/turun harga.

---

## ✨ Fitur

| Fitur | Perintah |
|---|---|
| Scan struk foto | Kirim foto langsung |
| Cek harga terakhir | `/cek indomie` |
| Riwayat harga | `/riwayat minyak goreng` |
| Daftar semua barang | `/daftar` |
| Panduan | `/bantuan` |

---

## 🗂 Struktur Project

```
struk-bot/
├── bot.py                 # Entry point — handler Telegram
├── src/
│   ├── config.py          # Load env variables
│   ├── parser.py          # OCR + regex parser struk
│   ├── database.py        # PostgreSQL handler
│   └── formatter.py       # Format pesan Telegram
├── tests/
│   └── test_parser.py     # Unit test parser
├── requirements.txt
├── render.yaml            # Konfigurasi deploy Render.com
├── .env.example
└── .gitignore
```

---

## ⚙️ Setup Lokal (Development)

### 1. Clone & Install dependencies

```bash
git clone https://github.com/USERNAME/struk-bot.git
cd struk-bot

python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Install Tesseract OCR

**Ubuntu/Debian:**
```bash
sudo apt-get install -y tesseract-ocr tesseract-ocr-ind
```

**macOS:**
```bash
brew install tesseract tesseract-lang
```

**Windows:**
Download installer dari: https://github.com/UB-Mannheim/tesseract/wiki
Tambahkan ke PATH, lalu install bahasa Indonesia dari file `.traineddata`.

### 3. Buat Bot Telegram

1. Buka [@BotFather](https://t.me/BotFather) di Telegram
2. Kirim `/newbot`
3. Ikuti instruksi → dapat **BOT_TOKEN**

### 4. Siapkan PostgreSQL lokal (opsional, bisa pakai Render)

```bash
# Buat database lokal
createdb strukbot

# Atau pakai DATABASE_URL dari Render.com langsung
```

### 5. Konfigurasi Environment

```bash
cp .env.example .env
# Edit .env dengan nilai asli
```

Isi `.env`:
```
BOT_TOKEN=1234567890:ABCdefGHIjklMNOpqrsTUVwxyz
DATABASE_URL=postgresql://user:password@localhost:5432/strukbot
```

### 6. Jalankan bot

```bash
python bot.py
```

### 7. Jalankan tests

```bash
pip install pytest
pytest tests/ -v
```

---

## 🚀 Deploy ke Render.com (Gratis)

### Step 1 — Push ke GitHub

```bash
git init
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/USERNAME/struk-bot.git
git push -u origin main
```

### Step 2 — Buat akun Render.com

Daftar di [render.com](https://render.com) (gratis, bisa login dengan GitHub).

### Step 3 — Deploy via Blueprint (render.yaml)

1. Di Render Dashboard → klik **"New"** → pilih **"Blueprint"**
2. Connect repository GitHub `struk-bot`
3. Render otomatis baca `render.yaml` dan buat:
   - **Background Worker** (bot Python)
   - **PostgreSQL database** (gratis)
4. Klik **"Apply"**

### Step 4 — Set BOT_TOKEN

1. Buka service `struk-bot` di Render
2. Tab **Environment**
3. Tambah variable:
   - Key: `BOT_TOKEN`
   - Value: *(token dari BotFather)*
4. Klik **Save Changes** → Render restart otomatis

### Step 5 — Verifikasi

- Di tab **Logs**, pastikan muncul: `Bot mulai polling...`
- Buka Telegram → cari bot kamu → kirim `/start`

---

## 📊 Skema Database

```sql
-- Struk belanja (header)
CREATE TABLE receipts (
    id           SERIAL PRIMARY KEY,
    user_id      BIGINT,
    store_name   TEXT,
    receipt_date TEXT,
    total_amount NUMERIC(12,2),
    scanned_at   TIMESTAMPTZ DEFAULT NOW()
);

-- Item unik per user
CREATE TABLE items (
    id               SERIAL PRIMARY KEY,
    user_id          BIGINT,
    name             TEXT,
    name_normalized  TEXT,      -- lowercase, untuk search
    last_price       NUMERIC(12,2),
    last_seen        TIMESTAMPTZ,
    store_name       TEXT,
    UNIQUE (user_id, name_normalized)
);

-- Riwayat harga setiap scan
CREATE TABLE price_history (
    id          SERIAL PRIMARY KEY,
    user_id     BIGINT,
    item_id     INTEGER REFERENCES items(id),
    receipt_id  INTEGER REFERENCES receipts(id),
    price       NUMERIC(12,2),
    qty         INTEGER DEFAULT 1,
    store_name  TEXT,
    recorded_at TIMESTAMPTZ DEFAULT NOW()
);
```

---

## 🔧 Tips Foto Struk Agar OCR Akurat

| ✅ Lakukan | ❌ Hindari |
|---|---|
| Cahaya terang & merata | Foto gelap/backlit |
| Foto tegak lurus dari atas | Foto miring |
| Struk rata, tidak terlipat | Struk kusut/sobek |
| Resolusi cukup (min. 1MP) | Foto blur/goyang |

---

## 🐞 Troubleshooting

**`tesseract: command not found`**
→ Install Tesseract dan pastikan ada di PATH

**`Error: BOT_TOKEN tidak ditemukan`**
→ Pastikan `.env` sudah diisi atau environment variable sudah di-set di Render

**`psycopg2.OperationalError`**
→ Cek DATABASE_URL, pastikan PostgreSQL berjalan dan bisa diakses

**OCR tidak terbaca / item kosong**
→ Coba foto dengan cahaya lebih terang, atau gunakan mode grayscale kamera

---

## 📝 Lisensi

MIT License — bebas digunakan dan dimodifikasi.
