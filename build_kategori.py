"""Konversi kategori.xlsx -> kategori.json + kategori_index.json.

kategori.json      : daftar produk (dipakai manusia / referensi).
kategori_index.json: index siap-pakai (per-kata + kerangka konsonan) supaya
                     matching tidak perlu membangun index saat runtime.

Jalankan: python build_kategori.py
"""

import json
from datetime import datetime

from openpyxl import load_workbook

from config import (
    ALIASES_JSON,
    KATEGORI_INDEX_JSON,
    KATEGORI_JSON,
    KATEGORI_XLSX,
    UOM_ALLOWED,
    UOM_FALLBACK,
)
from services.textmatch import match_tokens, skeleton

SEED_ALIASES = {
    "tokens": {
        "IDM": "",
        "DP": "DAPUR",
        "SNLGHT": "SUNLIGHT",
        "JRK": "JERUK",
        "NPS": "NIPIS",
    },
    "phrases": {
        "IDM TISU DP": "802/TR -501",
    },
    "learned": {},
}


def _normalize_base_uom(value: str) -> str:
    token = (value or "").strip().upper()
    return token if token in UOM_ALLOWED else UOM_FALLBACK


def build() -> list[dict]:
    wb = load_workbook(KATEGORI_XLSX, read_only=True, data_only=True)
    ws = wb.active

    rows = ws.iter_rows(values_only=True)
    header = [str(c).strip() if c is not None else "" for c in next(rows)]

    idx = {name: i for i, name in enumerate(header)}
    try:
        i_kode = idx["Kode Produk"]
        i_kategori = idx["Kategori"]
        i_nama = idx["Nama Produk"]
        i_uom = idx["UOM"]
        i_qty = idx["QTY Per UOM"]
        i_base = idx["Base UOM"]
    except KeyError as exc:  # pragma: no cover - guard against file layout change
        raise RuntimeError(f"Kolom '{exc.args[0]}' tidak ditemukan di {KATEGORI_XLSX}") from exc

    def cell(row, i):
        value = row[i] if i < len(row) else None
        return "" if value is None else str(value).strip()

    result: list[dict] = []
    for row in rows:
        kode = cell(row, i_kode)
        nama = cell(row, i_nama)
        if not kode or not nama:
            continue
        result.append(
            {
                "kode_produk": kode,
                "nama_produk": nama,
                "kategori": cell(row, i_kategori),
                "uom": cell(row, i_uom),
                "qty_per_uom": cell(row, i_qty),
                "base_uom_aktual": _normalize_base_uom(cell(row, i_base)),
            }
        )

    wb.close()
    return result


def _build_index(products: list[dict]) -> dict:
    words: dict[str, list[str]] = {}
    skeletons: dict[str, list[str]] = {}

    def add(mapping: dict[str, list[str]], key: str, kode: str) -> None:
        if not key:
            return
        bucket = mapping.setdefault(key, [])
        if kode not in bucket:
            bucket.append(kode)

    for product in products:
        kode = product["kode_produk"]
        for token in match_tokens(product["nama_produk"]):
            add(words, token, kode)
            add(skeletons, skeleton(token), kode)

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "products": products,
        "words": words,
        "skeletons": skeletons,
    }


def _seed_aliases() -> bool:
    if ALIASES_JSON.exists():
        return False
    ALIASES_JSON.write_text(
        json.dumps(SEED_ALIASES, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return True


def main() -> None:
    products = build()
    KATEGORI_JSON.write_text(
        json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    index = _build_index(products)
    KATEGORI_INDEX_JSON.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    seeded = _seed_aliases()
    print(f"{len(products)} produk ditulis ke {KATEGORI_JSON}")
    print(
        f"Index: {len(index['words'])} kata, {len(index['skeletons'])} kerangka "
        f"-> {KATEGORI_INDEX_JSON}"
    )
    if seeded:
        print(f"Alias contoh dibuat di {ALIASES_JSON}")


if __name__ == "__main__":
    main()
