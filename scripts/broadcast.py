"""Kirim pesan pengumuman ke semua user bot (owner + user yang disetujui).

Pemakaian:
    .venv/bin/python scripts/broadcast.py "pesan yang mau dikirim"
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from telegram import Bot  # noqa: E402
from telegram.error import TelegramError  # noqa: E402

from config import ALLOWED_USER_ID, TELEGRAM_TOKEN  # noqa: E402
from services import access  # noqa: E402


def recipients() -> list[int]:
    ids = set(access.allowed_ids())
    if ALLOWED_USER_ID:
        ids.add(ALLOWED_USER_ID)
    return sorted(ids)


async def main(text: str) -> int:
    bot = Bot(token=TELEGRAM_TOKEN)
    targets = recipients()
    if not targets:
        print("Tidak ada user penerima.")
        return 1

    failed = 0
    async with bot:
        for user_id in targets:
            try:
                await bot.send_message(user_id, text)
                print(f"OK    {user_id}")
            except TelegramError as exc:
                failed += 1
                print(f"GAGAL {user_id}: {exc}")

    print(f"\nSelesai: {len(targets) - failed}/{len(targets)} terkirim.")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    message = " ".join(sys.argv[1:]).strip()
    if not message:
        print('Pemakaian: .venv/bin/python scripts/broadcast.py "pesan"')
        raise SystemExit(1)
    raise SystemExit(asyncio.run(main(message)))
