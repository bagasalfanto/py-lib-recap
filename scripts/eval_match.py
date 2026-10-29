"""Uji cepat matching lokal (tanpa panggil Gemini).

Jalankan: python scripts/eval_match.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):  # pragma: no cover - console lama
    pass

from services.matching import KategoriStore  # noqa: E402

CASES = [
    ("IDM TISU DP", "802/TR -501"),
    ("SNLGHT JRK NPS", "501/JIS-116"),
    ("TISU DP", "802/TR -501"),
    ("DRIPPP CARAMEL", "503/DEL-002"),
    ("FRESH WORTEL", None),
    ("PAWIT MERAH", None),
    ("SUNLIGHT JERUK NIPIS", "501/JIS-116"),
    ("CABE RAWIT MERAH 1 kg", "501/CAH-416"),
    ("BOMBAY", "501/BAY-071"),
    ("BOMBAY 1 KG", "501/BAY-071"),
    ("BAWANG BOMBAY", "501/BAY-071"),
    ("MENDOAN", "501/MAN-146"),
    ("TEPUNG MENDOAN", "501/TAN-203"),
]


def main() -> None:
    store = KategoriStore()
    ok = 0
    for nama, expected in CASES:
        row, score, candidates = store.choose_best(nama)
        chosen = row.kode_produk if row else None
        status = "\u2713" if (expected is None or chosen == expected) else "\u2717"
        if expected is None or chosen == expected:
            ok += 1
        top = ", ".join(f"{r.kode_produk}:{s:.0f}" for s, r in candidates[:3])
        print(f"[{status}] {nama!r:32} -> local={chosen} score={score:.1f} | top: {top}")
    print(f"\n{ok}/{len(CASES)} kasus sesuai harapan (yang local=None akan dipilih AI).")


if __name__ == "__main__":
    main()
