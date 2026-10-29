# Bot Rekap Nota → Google Sheets

Bot Telegram privat untuk membaca foto nota/struk belanja dengan AI vision (OCR),
mencocokkan nama barang ke master produk, lalu menyimpannya ke Google Sheets.

- **Rekap** — hasil lengkap: tanggal, kode produk, qty, UOM, harga, nama nota.
- **Lib** — daftar belanja sederhana tanpa kode produk/kategori.
- **Akses privat** — hanya admin dan user yang disetujui; user lain bisa `/request`.
- **Auto-learn alias** — koreksi singkatan produk tersimpan di `aliases.json`.

Spesifikasi lengkap ada di [SPEC.md](SPEC.md).

## Persyaratan

- Python **3.10+**
- Token bot Telegram dari [@BotFather](https://t.me/BotFather)
- API key **Gemini** (default) atau endpoint OpenAI-compatible yang mendukung vision
- Google Sheet tujuan (mode Apps Script **atau** service account)

## Setup

### 1. Clone & virtual environment

```powershell
git clone https://github.com/USERNAME/finance-report.git
cd finance-report
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Linux/macOS:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Konfigurasi `.env`

```powershell
Copy-Item .env.example .env
```

Isi variabel wajib:

| Variabel | Keterangan |
|---|---|
| `TELEGRAM_TOKEN` | Token bot dari BotFather |
| `ALLOWED_USER_ID` | Telegram user ID admin (owner) |
| `GEMINI_API_KEY` | API key Gemini (bila `OCR_PROVIDER=gemini`) |
| `APPS_SCRIPT_URL` + `APPS_SCRIPT_SECRET` | Mode Google Sheets via Apps Script |
| `SHEET_ID` | Alternatif: mode service account |

Variabel opsional (model AI, nama tab, provider OCR, dsb.) dijelaskan di
`.env.example` dan [SPEC.md §8](SPEC.md).

> Jangan pernah commit `.env`, `service_account.json`, atau isi `data/`.
> Semuanya sudah masuk `.gitignore`.

### 3a. Hubungkan Google Sheets — mode Apps Script (disarankan)

Tanpa Google Cloud/service account.

1. Buka Google Sheet tujuan → **Extensions → Apps Script**.
2. Hapus isi `Code.gs`, tempel seluruh isi [`apps_script.gs`](apps_script.gs).
3. Ganti `const SECRET = "GANTI_DENGAN_SECRET_RAHASIA";` dengan kata rahasia pilihanmu.
4. **Deploy → New deployment → Web app**
   - Execute as: **Me**
   - Who has access: **Anyone**
5. Salin **Web app URL**, lalu isi `.env`:
   - `APPS_SCRIPT_URL` = URL tersebut
   - `APPS_SCRIPT_SECRET` = secret yang sama dengan langkah 3
6. Buka URL di browser; bila muncul `{"ok":true}` berarti berhasil.

### 3b. Hubungkan Google Sheets — mode service account

1. Buat service account di Google Cloud, aktifkan **Google Sheets API**.
2. Unduh JSON key dan simpan sebagai `service_account.json` di root project.
3. Bagikan Google Sheet ke email service account (role **Editor**).
4. Isi `SHEET_ID` di `.env` dengan ID spreadsheet
   (`https://docs.google.com/spreadsheets/d/<SHEET_ID>/edit`).

### 4. Siapkan master produk

```bash
python build_kategori.py
```

Perintah ini membaca `kategori.xlsx` dan menghasilkan `kategori.json` serta
`kategori_index.json`. Jalankan ulang setiap kali master produk berubah.

### 5. Jalankan bot

```bash
python bot.py
```

## Cara pakai

1. Kirim satu foto nota (atau gambar sebagai file/dokumen) ke bot.
2. Bot menampilkan preview: tanggal, vendor, item, total.
3. Pilih:
   - **✅ Simpan ke Rekap** — tulis lengkap dengan kode produk.
   - **🛒 Simpan ke Lib** — tulis daftar belanja saja.
   - **❌ Batal** — hapus foto, tidak menyimpan.
4. Beberapa foto sekaligus (album) diproses berurutan, preview muncul satu per satu.

Perintah: `/start`, `/help`, `/cancel`, `/alias NAMA = KODE`, `/request`,
`/requests` (admin).

## Struktur project

```
bot.py                  Entry point & handler Telegram
config.py               Semua konfigurasi + pembacaan .env
models.py               Model data (Receipt, MatchedItem, ...)
build_kategori.py       kategori.xlsx -> kategori.json + index
apps_script.gs          Web App Google Apps Script (penulis sheet)
services/
  ocr.py                OCR nota via Gemini / OpenAI-compatible
  matching.py           Pencocokan nama nota -> kode produk
  textmatch.py          Normalisasi & tokenisasi teks
  sheets.py             Tulis ke Google Sheets (2 mode)
  access.py             Permintaan akses & daftar user
scripts/
  eval_match.py         Uji matching lokal tanpa AI
  broadcast.py          Kirim pengumuman ke semua user
  rotate_logs.sh        Kosongkan log harian (systemd timer)
data/                   Runtime: foto sementara, request, allowed users (di-ignore)
```

## Uji cepat

```bash
python build_kategori.py       # bangun ulang index
python scripts/eval_match.py   # uji matching lokal (tanpa memanggil AI)
```

## Data & keamanan

- `kategori.xlsx` berisi master produk beserta kolom **Supplier**. Pastikan kamu
  berhak mempublikasikannya sebelum push ke repo publik. Bila ragu, hapus kolom
  Supplier atau jadikan repo **private**.
- `data/requests.json` dan `data/allowed_users.json` berisi ID/username Telegram
  asli dan tidak ikut ter-commit.
- Foto nota hanya disimpan sementara di `data/photos/` dan dihapus setelah
  disimpan/dibatalkan, juga saat bot start.
- Rotasi token/API key bila pernah tidak sengaja ter-commit.

## Lisensi

Dirilis di bawah [MIT License](LICENSE). Copyright (c) 2026 Bagas.
