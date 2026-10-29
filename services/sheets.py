"""Penulisan hasil rekap ke Google Sheets.

Dua mode (pilih salah satu lewat .env):
  1. APPS_SCRIPT_URL  -> Google Apps Script Web App (tanpa Google Cloud / service account).
  2. SHEET_ID         -> service account (gspread).
"""

import json

import requests

from config import (
    APPS_SCRIPT_SECRET,
    APPS_SCRIPT_URL,
    GOOGLE_SHARE_EMAIL,
    SERVICE_ACCOUNT_FILE,
    SHEET_HEADER,
    SHEET_HEADER_LIB,
    SHEET_ID,
    SHEET_NAME,
    SHEET_WORKSHEET,
    SHEET_WORKSHEET_LIB,
)
from models import MatchedItem

_worksheets: dict[str, object] = {}


def mode() -> str:
    if APPS_SCRIPT_URL:
        return "apps_script"
    return "service_account"


def _rows(items: list[MatchedItem]) -> list[list]:
    return [
        [
            item.tanggal,
            item.kode_produk or "",
            item.qty,
            item.uom_aktual,
            item.harga_satuan,
            item.nama_nota,
        ]
        for item in items
    ]


def _rows_lib(items: list[MatchedItem]) -> list[list]:
    return [
        [
            item.tanggal,
            item.nama_nota,
            item.qty,
            item.harga_satuan,
            round(item.qty * item.harga_satuan, 2),
        ]
        for item in items
    ]


def _append_apps_script(rows: list[list], tab: str) -> int:
    response = requests.post(
        APPS_SCRIPT_URL,
        json={"secret": APPS_SCRIPT_SECRET, "tab": tab, "rows": rows},
        timeout=30,
    )
    response.raise_for_status()
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Respons Apps Script tidak valid (HTTP {response.status_code}): "
            f"{response.text[:200]}"
        ) from exc
    if not data.get("ok"):
        error = data.get("error", "Apps Script menolak penulisan")
        if error == "unauthorized":
            raise RuntimeError(
                "secret ditolak Apps Script. Samakan APPS_SCRIPT_SECRET di .env "
                "dengan const SECRET di apps_script.gs, lalu deploy ulang."
            )
        if "number of columns" in error:
            raise RuntimeError(
                "Apps Script masih versi lama (belum mengenal tab Lib). "
                "Tempel apps_script.gs terbaru lalu deploy ulang."
            )
        raise RuntimeError(error)
    return int(data.get("count", len(rows)))


def _open_worksheet(title: str, header: list[str]):
    import gspread
    from gspread.utils import ValueInputOption

    gc = gspread.service_account(filename=str(SERVICE_ACCOUNT_FILE))
    if SHEET_ID:
        spreadsheet = gc.open_by_key(SHEET_ID)
    else:
        try:
            spreadsheet = gc.open(SHEET_NAME)
        except gspread.SpreadsheetNotFound:
            spreadsheet = gc.create(SHEET_NAME)
            if GOOGLE_SHARE_EMAIL:
                spreadsheet.share(GOOGLE_SHARE_EMAIL, perm_type="user", role="writer")
            print(f"Spreadsheet baru dibuat. SHEET_ID={spreadsheet.id}")
            print(f"Buka: {spreadsheet.url}")

    try:
        worksheet = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        worksheet = spreadsheet.add_worksheet(
            title=title, rows=1000, cols=len(header)
        )

    if not worksheet.row_values(1):
        worksheet.append_row(header, value_input_option=ValueInputOption.raw)

    return worksheet


def get_worksheet(title: str = SHEET_WORKSHEET, header: list[str] | None = None):
    if title not in _worksheets:
        _worksheets[title] = _open_worksheet(title, header or SHEET_HEADER)
    return _worksheets[title]


def append_matched(items: list[MatchedItem]) -> int:
    """Tulis semua baris (bisa dari beberapa nota) dalam satu panggilan."""
    rows = _rows(items)
    if not rows:
        return 0
    if mode() == "apps_script":
        return _append_apps_script(rows, SHEET_WORKSHEET)
    get_worksheet(SHEET_WORKSHEET, SHEET_HEADER).append_rows(
        rows, value_input_option="RAW"
    )
    return len(rows)


def append_lib(items: list[MatchedItem]) -> int:
    """Tulis barang belanja saja (tanpa kode produk/kategori) ke tab Lib."""
    rows = _rows_lib(items)
    if not rows:
        return 0
    if mode() == "apps_script":
        return _append_apps_script(rows, SHEET_WORKSHEET_LIB)
    get_worksheet(SHEET_WORKSHEET_LIB, SHEET_HEADER_LIB).append_rows(
        rows, value_input_option="RAW"
    )
    return len(rows)
