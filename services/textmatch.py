"""Helper normalisasi teks untuk pencocokan nama produk.

Dipakai bersama oleh build_kategori.py (saat membangun index) dan
services/matching.py (saat mencocokkan). Berisi:
  - normalize : rapikan string (kapital, buang tanda baca, rapikan spasi)
  - tokenize  : pecah jadi daftar kata
  - skeleton  : kerangka konsonan (buang huruf hidup) untuk menangani
                singkatan seperti SUNLIGHT -> SNLGHT, JERUK -> JRK.
"""

import re

VOWELS = set("AEIOU")

# Kata satuan/kemasan & angka murni diabaikan saat matching supaya tidak
# mengganggu pencocokan per-kata (mis. "BOMBAY 1 KG" tetap cocok ke BAWANG BOMBAY).
STOPWORDS = {
    "KG", "GR", "G", "GRAM", "PCS", "PC", "PACK", "PAK", "ML", "L", "LITER",
    "BOTOL", "BTL", "UNIT", "BUAH", "ROLL", "RLL", "JRIGEN", "JERIGEN", "JRG",
    "DUS", "BOX", "SACHET", "SCT", "BKS", "BUNGKUS", "TOPLES", "CTN", "KARTON",
}


def normalize(name: str) -> str:
    name = name.upper()
    name = re.sub(r"[^A-Z0-9\s]", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def tokenize(name: str) -> list[str]:
    normalized = normalize(name)
    return normalized.split() if normalized else []


def match_tokens(name: str) -> list[str]:
    """Token untuk matching: buang kata satuan & angka murni."""
    return [
        token
        for token in tokenize(name)
        if token not in STOPWORDS and not token.isdigit()
    ]


def skeleton(token: str) -> str:
    """Kerangka konsonan: huruf pertama dipertahankan, sisanya buang vokal."""
    if not token:
        return ""
    head = token[0]
    tail = "".join(ch for ch in token[1:] if ch not in VOWELS)
    return head + tail
