import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


TELEGRAM_TOKEN = _env("TELEGRAM_TOKEN")
GEMINI_API_KEY = _env("GEMINI_API_KEY")
ALLOWED_USER_ID = int(_env("ALLOWED_USER_ID", "0") or "0")


def validate() -> None:
    """Pastikan kredensial wajib terisi (dipanggil saat bot start)."""
    required = [
        ("TELEGRAM_TOKEN", TELEGRAM_TOKEN),
        ("ALLOWED_USER_ID", ALLOWED_USER_ID),
    ]
    if OCR_PROVIDER == "gemini":
        required.append(("GEMINI_API_KEY", GEMINI_API_KEY))
    elif OCR_PROVIDER == "openai":
        required.append(("OPENAI_API_KEY", OPENAI_API_KEY))
    else:
        raise RuntimeError("OCR_PROVIDER harus 'gemini' atau 'openai'.")

    missing = [name for name, value in required if not value]
    if missing:
        raise RuntimeError(
            "Environment variable belum diisi: "
            + ", ".join(missing)
            + ". Salin .env.example ke .env lalu isi nilainya."
        )

    if not APPS_SCRIPT_URL:
        if not SHEET_ID:
            raise RuntimeError(
                "Isi salah satu: APPS_SCRIPT_URL (mode Apps Script) atau SHEET_ID (mode service account)."
            )
        if not SERVICE_ACCOUNT_FILE.exists():
            raise RuntimeError(
                f"{SERVICE_ACCOUNT_FILE.name} tidak ditemukan. Pakai mode Apps Script "
                "(isi APPS_SCRIPT_URL) bila tidak ingin memakai service account."
            )

GEMINI_MODEL = _env("GEMINI_MODEL", "gemini-3.8-flash")
# Tingkat "thinking" Gemini 3: minimal = tercepat. Kosongkan untuk pakai default model.
GEMINI_THINKING_LEVEL = _env("GEMINI_THINKING_LEVEL", "minimal").lower()
# Sisi terpanjang gambar (px) sebelum dikirim ke AI. 0 = jangan resize.
OCR_MAX_IMAGE_SIDE = int(_env("OCR_MAX_IMAGE_SIDE", "1600") or "0")
# Jumlah panggilan AI paralel untuk memilih kandidat produk.
MATCH_AI_WORKERS = int(_env("MATCH_AI_WORKERS", "6") or "1")
GEMINI_FALLBACK_MODELS = [
    m.strip()
    for m in _env(
        "GEMINI_FALLBACK_MODELS",
        "gemini-3.7-flash,gemini-3.6-flash,gemini-flash-latest",
    ).split(",")
    if m.strip()
]

# Provider OCR: "gemini" atau "openai" (OpenAI-compatible: OpenAI/Groq/OpenRouter/...)
OCR_PROVIDER = _env("OCR_PROVIDER", "gemini").lower()
OPENAI_API_KEY = _env("OPENAI_API_KEY")
OPENAI_BASE_URL = _env("OPENAI_BASE_URL", "https://api.openai.com/v1")
OPENAI_MODEL = _env("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_FALLBACK_MODELS = [
    m.strip()
    for m in _env("OPENAI_FALLBACK_MODELS").split(",")
    if m.strip()
]

SHEET_ID = _env("SHEET_ID")
SHEET_NAME = _env("SHEET_NAME", "Rekap Nota")
SHEET_WORKSHEET = _env("SHEET_WORKSHEET", "Rekap")
# Tab kedua: barang belanja saja, tanpa kode produk/kategori.
SHEET_WORKSHEET_LIB = _env("SHEET_WORKSHEET_LIB", "Lib")
GOOGLE_SHARE_EMAIL = _env("GOOGLE_SHARE_EMAIL")

# Mode 1 (tanpa Google Cloud): URL Web App Apps Script + secret
APPS_SCRIPT_URL = _env("APPS_SCRIPT_URL")
APPS_SCRIPT_SECRET = _env("APPS_SCRIPT_SECRET")

KATEGORI_XLSX = BASE_DIR / "kategori.xlsx"
KATEGORI_JSON = BASE_DIR / "kategori.json"
KATEGORI_INDEX_JSON = BASE_DIR / "kategori_index.json"
ALIASES_JSON = BASE_DIR / "aliases.json"
SERVICE_ACCOUNT_FILE = BASE_DIR / "service_account.json"
DATA_DIR = BASE_DIR / "data"
PHOTOS_DIR = DATA_DIR / "photos"
REQUESTS_JSON = DATA_DIR / "requests.json"
ALLOWED_USERS_JSON = DATA_DIR / "allowed_users.json"

SHEET_HEADER = ["Tanggal", "Kode Produk", "Qty base", "UOM Aktual", "Price", "Nama Nota"]
SHEET_HEADER_LIB = ["Tanggal", "Nama Barang", "Qty", "Harga Satuan", "Total"]

UOM_ALLOWED = {"GR", "PACK", "PCS", "ML"}
UOM_FALLBACK = "none"

MATCH_ACCEPT_SCORE = 82
MATCH_SHORTLIST_SIZE = 10
# Skor minimum untuk menganggap satu token query mirip token master (tolak huruf nyasar).
MATCH_TOKEN_SCORE = 80
# Token pendek (<= 4 huruf) butuh skor lebih tinggi agar tidak salah cocok.
MATCH_SHORT_TOKEN_SCORE = 90
MATCH_SHORT_TOKEN_LEN = 4
# Porsi token produk yang harus tercocok supaya kandidat dianggap valid.
MATCH_MIN_COVERAGE = 0.5
# Bila dua kandidat teratas selisihnya di bawah ini (mis. nama sama beda kategori),
# serahkan pemilihan ke AI.
MATCH_AMBIGUITY_MARGIN = 3

# Jeda antar-preview saat beberapa foto masuk sekaligus (album), dalam detik.
PREVIEW_DELAY_SECONDS = 5

PHOTOS_DIR.mkdir(parents=True, exist_ok=True)
