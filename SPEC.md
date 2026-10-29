# Spesifikasi Project: Bot Rekap Nota → Google Sheets

Dokumen ini menjelaskan seluruh aturan (kolom, kategori, sumber data, alur) yang
diimplementasikan di project ini. Bisa dipakai sebagai acuan untuk AI/developer lain.

## 1. Alur data (dari mana ke mana)

```
kategori.xlsx (master produk, 504 baris)
      │  build_kategori.py
      ├─────────────────────────────┐
      ▼                             ▼
kategori.json               kategori_index.json   ← index siap-pakai (per-kata + kerangka)
      (referensi)                    │
                              aliases.json  ──────┘  (singkatan/alias, auto-learn)
                                     │
Foto nota (Telegram)                 │
      │  kirim 1 foto (langsung diproses)
      ▼                              │
   OCR  ──match──────────────────────┘
      │
      ▼
   Preview nota + konfirmasi (✅ Rekap / 🛒 Lib / ❌)
      │  ✅ atau 🛒
      ▼
Google Sheets (tab "Rekap" atau tab "Lib")
```

Tab **Rekap** menyimpan hasil lengkap dengan kode produk. Tab **Lib** menyimpan
barang belanja saja (tanpa kode produk/kategori).

Sumber data:

1. `kategori.xlsx` — master produk.
2. Foto nota (dikirim ke bot Telegram) — isi transaksi.
3. `aliases.json` — peta singkatan/alias (diedit manual + dipelajari otomatis).
4. Google Sheet — hasil rekap.

## 2. Sumber A — Master produk (`kategori.xlsx`)

Kolom asli:

| Kolom | Isi | Contoh |
|---|---|---|
| No. | nomor urut | 1 |
| Kode Produk | ID unik produk | `503/DEL-002` |
| Kategori | grup produk | `COGS Drinks` |
| Nama Produk | nama standar | `DRIPP CARAMEL` |
| UOM | satuan beli + isi | `BOTOL @760ml` |
| QTY Per UOM | isi per satuan | `760` |
| Base UOM | satuan dasar | `ML` |
| Supplier | pemasok | `BIMA MART` |

Dikonversi oleh `build_kategori.py` (`python build_kategori.py`) menjadi:

- **`kategori.json`** — daftar produk: `kode_produk, nama_produk, kategori, uom,
  qty_per_uom, base_uom_aktual`.
- **`kategori_index.json`** — index siap-pakai supaya matching tidak menghitung
  ulang saat runtime:
  - `products` : sama seperti `kategori.json`.
  - `words`    : token → daftar kode produk yang memuatnya.
  - `skeletons`: kerangka konsonan → daftar kode produk (untuk singkatan).
- **`aliases.json`** — dibuat sekali bila belum ada (contoh terisi):
  ```json
  {
    "tokens":  { "IDM": "", "DP": "DAPUR", "SNLGHT": "SUNLIGHT", "JRK": "JERUK", "NPS": "NIPIS" },
    "phrases": { "IDM TISU DP": "802/TR -501" },
    "learned": {}
  }
  ```
  - `tokens`  : token → ekspansi (nilai kosong = buang token, mis. merk `IDM`).
  - `phrases` : frasa utuh → kode produk (langsung, paling dipercaya).
  - `learned` : hasil auto-learn dari pilihan AI / perintah `/alias`.

**Aturan mapping `base_uom_aktual`:** ambil `Base UOM`, jadikan huruf besar. Bila
isinya `GR/PACK/PCS/ML` → simpan apa adanya. **Selain itu (UNIT, BUAH, BULAN, KG,
kosong) → `none`.**

## 3. Sumber B — Foto nota (OCR)

Struktur yang diambil (keluaran Gemini/OpenAI):

```json
{
  "is_receipt": true,
  "tanggal": "YYYY-MM-DD",
  "vendor": "...",
  "items": [
    { "nama": "...", "qty": 2, "harga_satuan": 150000, "harga_total": 300000 }
  ]
}
```

Dua provider (`OCR_PROVIDER`):

- `gemini` (default) — vision AI, prompt di `services/ocr.py` `PROMPT`.
- `openai` — endpoint OpenAI-compatible (OpenAI/Groq/OpenRouter). Wajib model
  yang mendukung gambar (**vision**); Groq hanya bisa bila akunmu punya model vision.

Aturan OCR:

1. `is_receipt=false` bila gambar bukan nota → ditolak.
2. `harga_satuan` = harga per 1 satuan. Bila nota hanya memberi total baris →
   `harga_satuan = harga_total / qty`.
3. Harga = angka Rupiah tanpa pemisah ribuan (`150000`).
4. `qty` apa adanya dari nota, boleh desimal (`0.25` untuk 0,25 kg).
5. `tanggal` dinormalisasi ke `YYYY-MM-DD`. Bila tidak ada → tanggal hari ini.
6. Nama produk ditulis **persis seperti di nota** (tidak diterjemahkan).

## 4. Aturan matching nama → Kode Produk

Normalisasi: kapital, buang tanda baca, rapikan spasi, lalu tokenisasi. Kata
satuan/kemasan (KG, GR, PCS, PACK, ML, BOTOL, ROLL, …) dan angka murni dibuang
supaya tidak mengganggu pencocokan per-kata.

Kandidat dikumpulkan dari beberapa sumber (lihat `services/matching.py`):

1. **Alias frasa** — nama persis ada di `phrases`/`learned` → langsung pakai kodenya.
2. **Alias token** — singkatan di-expand (`SNLGHT`→`SUNLIGHT`, `JRK`→`JERUK`,
   `DP`→`DAPUR`; token dengan ekspansi kosong dibuang).
3. **Index kata** — token cocok persis di `words`.
4. **Kerangka konsonan** — cocokkan `skeletons` (mis. `SNLGHT`, `JRK`, `NPS`) untuk
   singkatan yang membuang huruf hidup.
5. **Fuzzy token** — token mirip (toleran ±1 huruf salah baca, mis. `PAWIT`~`RAWIT`)
   dan fuzzy kerangka; token pendek (≤ 4 huruf) butuh skor lebih tinggi.
6. **Fuzzy global** — bandingkan ke seluruh 504 nama sebagai jaring terakhir.

Skor kandidat dihitung **dua arah** lalu diambil yang terbesar:

- arah **produk**: berapa banyak kata nama produk yang ada di nota;
- arah **query**: berapa banyak kata di nota yang ada di nama produk.

Dengan begitu nama di nota yang **kurang lengkap** (nota `BOMBAY`, master
`BAWANG BOMBAY`) atau **berlebih** (`FRESH WORTEL`) tetap cocok. Pemetaan token
**1-ke-1** (satu kata produk hanya boleh memakai satu kata query) mencegah dua kata
produk berebut satu kata query.

Penerimaan **bertahap** (supaya kata tambahan tidak mengaburkan yang sudah persis):

1. **Persis** — token nota == token nama produk (setelah buang satuan) → terima.
2. **Penuh** — semua token produk ada di nota **dan** semua token nota ada di
   produk (boleh beda urutan/±1 huruf) → terima.
3. **Toleran** — baru di sini kelonggaran kata tambahan/kurang dipakai.

Contoh: nota `MENDOAN` ada master `MENDOAN` **dan** `TEPUNG MENDOAN`. Karena ada
yang persis, `MENDOAN` dipilih — tidak tertukar ke `TEPUNG MENDOAN`. Sebaliknya
nota `BOMBAY` (tak ada yang persis) baru fallback ke `BAWANG BOMBAY`.

- Skor ≥ `MATCH_ACCEPT_SCORE` **dan** salah satu coverage ≥ `MATCH_MIN_COVERAGE`
  **dan** selisih dengan kandidat kedua ≥ `MATCH_AMBIGUITY_MARGIN` → terima.
- Selain itu (termasuk nama sama beda kategori seperti `WORTEL`) → kirim
  **shortlist** ke AI **beserta kolom kategori** untuk dipilih.
- Pilihan AI dicatat ke `aliases.json` (`learned`) agar scan berikutnya langsung cocok.
- Masih gagal → tandai **`UNKNOWN`** (kode kosong, uom `none`), tetap tampil di
  preview dan bisa diperbaiki lewat `/alias NAMA = KODE`.

## 5. Aturan output — Google Sheet (tab `Rekap`)

Header: **`Tanggal | Kode Produk | Qty base | UOM Aktual | Price | Nama Nota`**
Format: **1 baris = 1 item**. Tanggal diambil **per nota**.

| Kolom | Definisi | Contoh |
|---|---|---|
| **Tanggal** | tanggal nota (`YYYY-MM-DD`) | `2026-10-14` |
| **Kode Produk** | hasil matching dari `kategori.xlsx` | `503/DEL-002` |
| **Qty base** | jumlah **apa adanya dari nota, TANPA konversi** | 2 botol→`2`, 0,25 kg→`0.25`, 3.000 gr→`3000` |
| **UOM Aktual** | `base_uom_aktual` dari kategori → `GR/PACK/PCS/ML/none` | `ML` |
| **Price** | **harga satuan** dari nota | `150000` |
| **Nama Nota** | nama produk **persis seperti di nota** (membantu revisi baris UNKNOWN) | `PAWIT MERAH` |

Contoh: nota `DRIPP CARAMEL 2 botol, Rp 300.000` →
`2026-10-14 | 503/DEL-002 | 2 | ML | 150000 | DRIPP CARAMEL`.

> Catatan: bila sheet sudah punya data lama (5 kolom), tambahkan header **Nama Nota**
> di kolom ke-6 manual, karena header otomatis hanya ditulis saat sheet masih kosong.

### 5b. Tab `Lib` — barang belanja saja

Header: **`Tanggal | Nama Barang | Qty | Harga Satuan | Total`**
Format: **1 baris = 1 item**, ditulis saat user menekan **🛒 Simpan ke Lib**.

| Kolom | Definisi | Contoh |
|---|---|---|
| **Tanggal** | tanggal nota (`YYYY-MM-DD`) | `2026-10-14` |
| **Nama Barang** | nama produk **persis seperti di nota** | `PAWIT MERAH` |
| **Qty** | jumlah apa adanya dari nota (tanpa konversi) | `2` |
| **Harga Satuan** | harga per satuan dari nota | `150000` |
| **Total** | `Qty × Harga Satuan` (dihitung bot) | `300000` |

Tab ini **tidak** memakai kode produk/kategori, jadi baris `UNKNOWN` pun tetap
bisa disimpan. Nama tab diatur lewat `.env` `SHEET_WORKSHEET_LIB` (default `Lib`).

> ⚠️ **Apps Script harus di-deploy ulang** (`apps_script.gs`) agar mengenali tab
> `Lib`. Sebelum di-deploy ulang, tombol Simpan ke Lib akan gagal (tidak menulis
> ke tab Rekap), karena payload `tab` belum dikenali versi lama.

## 6. Alur scan satu per satu & penyimpanan

- Setiap foto yang dikirim **langsung diproses** (OCR + matching) — tidak ada
  antrean dan tidak perlu `/scan`. Foto biasa maupun **gambar yang dikirim sebagai
  file/dokumen** (`image/*`) sama-sama diterima.
- Begitu foto diterima, bot langsung membalas **`⏳ Foto diterima. Sedang diproses...`**;
  pesan ini nanti **diganti** (edit) oleh preview nota atau pesan error, jadi user
  selalu lihat statusnya.
- Menu perintah tampil saat user mengetik `/` (didaftarkan lewat `setMyCommands`):
  `/start`, `/cancel`, `/alias`, `/help`. Teks biasa atau perintah tak dikenal akan
  dibalas daftar perintah yang tersedia.
- Bot mengirim **preview nota itu saja** (tanggal, vendor, daftar item, total) +
  tombol **✅ Simpan ke Rekap**, **🛒 Simpan ke Lib**, dan **❌ Batal**. Tiap nota
  dikonfirmasi terpisah.
- Bila beberapa foto masuk sekaligus (album), foto diproses berurutan dalam satu
  worker per-user dan preview muncul **satu per satu** dengan jeda
  `PREVIEW_DELAY_SECONDS` (default 5 detik). Jeda hanya berlaku bila masih ada foto
  berikutnya.
- Setiap foto dicoba OCR sampai `OCR_ATTEMPTS` kali. Bila gagal / bukan nota /
  tanpa barang, bot mengirim alasan singkat dan **file fotonya dihapus**.
- Tombol preview memakai **session id**, jadi beberapa preview yang belum
  diputuskan tidak saling bentrok. State sesi hanya di memori (tidak ditulis ke disk).
- **✅ Simpan ke Rekap** → tulis baris-baris nota itu ke tab `Rekap`, lalu foto dihapus.
- **🛒 Simpan ke Lib** → tulis barang belanja saja (tanpa kode produk) ke tab `Lib`,
  lalu foto dihapus.
- **❌ Batal** → foto dihapus, tidak ditulis.
- Saat bot mulai (startup), sisa file di `data/photos/` otomatis dihapus
  (`_cleanup_photos`) agar tidak menumpuk bila bot sempat mati mendadak.
- Perintah lain:
  - **`/cancel`** → buang semua preview yang belum disimpan (hapus file).
  - **`/alias NAMA = KODE`** → simpan pemetaan manual (masuk ke `learned`).
- Mode tulis: **Apps Script Web App** (default, tanpa Google Cloud) via
  `APPS_SCRIPT_URL`, atau **service account** via `SHEET_ID`.

## 7. Daftar kategori master (dari `kategori.xlsx`)

`COGS Food` (243), `COGS Drinks` (167), `STAFF COST` (22), `Cleaning Supplies` (15),
`Stationeries` (13), `COGS Condiments` (12), `Other Supplies` (9),
`TRANSPORTATION & FREIGHT` (4), `REPAIR & MAINTENANCE` (4), `Smallwares Supplies` (4),
`COGS Add On` (3), `UTILITIES` (2), `SUNDRISE` (2), `COGS Variance` (1),
`TELEPHONE` (1), `ADVERTISING & PROMOTION` (1), `BANK SETTLEMENT` (1).

## 8. Parameter yang bisa diubah

| Parameter | Lokasi | Nilai |
|---|---|---|
| Threshold terima kandidat | `config.py` `MATCH_ACCEPT_SCORE` | 82 |
| Threshold kemiripan token | `config.py` `MATCH_TOKEN_SCORE` | 80 |
| Threshold token pendek (≤4) | `config.py` `MATCH_SHORT_TOKEN_SCORE` | 90 |
| Coverage minimum | `config.py` `MATCH_MIN_COVERAGE` | 0.5 |
| Selisih ambiguitas (ke AI) | `config.py` `MATCH_AMBIGUITY_MARGIN` | 3 |
| Jumlah shortlist | `config.py` `MATCH_SHORTLIST_SIZE` | 10 |
| Jeda antar-preview (album) | `config.py` `PREVIEW_DELAY_SECONDS` | 5 |
| Percobaan OCR per foto | `bot.py` `OCR_ATTEMPTS` | 2 |
| Header sheet | `config.py` `SHEET_HEADER` | lihat §5 |
| Header sheet Lib | `config.py` `SHEET_HEADER_LIB` | lihat §5b |
| UOM valid | `config.py` `UOM_ALLOWED` | {GR, PACK, PCS, ML} |
| Prompt OCR | `services/ocr.py` `PROMPT` | — |
| Alias/singkatan | `aliases.json` | diedit manual + auto-learn |
| Provider OCR | `.env` `OCR_PROVIDER` | `gemini` / `openai` (Groq via `OPENAI_BASE_URL`) |
| Model AI | `.env` `GEMINI_MODEL` / `OPENAI_MODEL` | — |
| Nama tab sheet | `apps_script.gs` `SHEET_TAB` | `Rekap` |
| Nama tab sheet Lib | `apps_script.gs` `SHEET_TAB_LIB` / `.env` `SHEET_WORKSHEET_LIB` | `Lib` |

## 9. Uji cepat

```
python build_kategori.py           # bangun kategori.json + kategori_index.json
python scripts/eval_match.py       # uji matching lokal (tanpa AI)
```

## 10. Kontrol akses (`/request`)

Bot privat. Hanya **admin** (`ALLOWED_USER_ID`) dan user yang **disetujui** yang bisa
memakai fitur (OCR, simpan, alias). User lain hanya bisa meminta akses.

- **`/request`** (siapa saja) → menyimpan permintaan ke **`data/requests.json`**:
  ```json
  {
    "123456789": {
      "user_id": 123456789, "username": "budi", "first_name": "Budi",
      "last_name": "Santoso", "status": "pending",
      "requested_at": "2026-10-17T15:20:57", "decided_at": null
    }
  }
  ```
  Permintaan ganda tidak dibuat ulang. Admin mendapat notifikasi + tombol
  **✅ Terima / ❌ Tolak**.
- **Admin**:
  - `/requests` → daftar permintaan yang masih `pending` (masing-masing ada tombol).
  - Tombol Terima → user masuk **`data/allowed_users.json`**, status jadi `approved`,
    user diberi tahu, dan menu perintahnya diperbarui.
  - Tombol Tolak → status jadi `rejected`, user diberi tahu.
- `allowed_users.json`:
  ```json
  { "123456789": { "username": "budi", "approved_at": "2026-10-17T15:21:00" } }
  ```
- `_authorized()` = admin **atau** user_id ada di `allowed_users.json`.

| Parameter | Lokasi | Nilai |
|---|---|---|
| Daftar permintaan | `data/requests.json` | `status`: pending/approved/rejected |
| Daftar user disetujui | `data/allowed_users.json` | key = user_id |
| Kode service | `services/access.py` | — |
