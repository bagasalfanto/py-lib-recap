"""Bot Telegram rekap nota ke Google Sheets.

Alur:
  1. Kirim satu foto nota kapan saja -> langsung diproses (OCR + matching).
  2. Bot menampilkan preview nota itu -> tekan ✅ Simpan / ❌ Batal.
  3. Bila beberapa foto dikirim sekaligus (album), tiap foto tetap ditampilkan
     satu per satu dengan jeda beberapa detik.
"""

import asyncio
import logging
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from telegram import BotCommand, BotCommandScopeChat, InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import (
    ALLOWED_USER_ID,
    PHOTOS_DIR,
    PREVIEW_DELAY_SECONDS,
    TELEGRAM_TOKEN,
    validate,
)
from models import MatchedItem, Receipt
from services import access, ocr, sheets
from services.matching import KategoriStore, match_receipts

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# ocr.parse_receipt sudah retry per model + fallback model, jadi cukup 1 percobaan di sini.
OCR_ATTEMPTS = 1
IMAGE_EXT = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
}

_store: KategoriStore | None = None
_queues: dict[str, asyncio.Queue] = {}
_workers: dict[str, asyncio.Task] = {}

HELP_TEXT = (
    "Perintah yang tersedia:\n"
    "/start \u2014 cara pakai\n"
    "/cancel \u2014 buang semua nota yang belum disimpan\n"
    "/alias NAMA = KODE \u2014 perbaiki singkatan produk\n"
    "/help \u2014 tampilkan bantuan ini\n\n"
    "Lalu kirim *foto nota* untuk mulai mencatat.\n"
    "Di preview, pilih *Simpan ke Rekap* (lengkap dengan kode produk) atau "
    "*Simpan ke Lib* (barang belanja saja)."
)

COMMANDS = [
    BotCommand("start", "Cara pakai"),
    BotCommand("help", "Bantuan & daftar perintah"),
    BotCommand("request", "Minta akses ke bot"),
]
USER_COMMANDS = [
    BotCommand("start", "Cara pakai"),
    BotCommand("help", "Bantuan & daftar perintah"),
    BotCommand("cancel", "Buang nota yang belum disimpan"),
    BotCommand("alias", "Perbaiki singkatan: /alias NAMA = KODE"),
]
OWNER_COMMANDS = USER_COMMANDS + [
    BotCommand("requests", "Lihat permintaan akses"),
]

NO_ACCESS_TEXT = (
    "Kamu belum punya akses ke bot ini.\n"
    "Ketik /request untuk mengajukan akses ke admin."
)


def get_store() -> KategoriStore:
    global _store
    if _store is None:
        _store = KategoriStore()
    return _store


def _is_owner(update: Update) -> bool:
    user = update.effective_user
    return user is not None and user.id == ALLOWED_USER_ID


def _authorized(update: Update) -> bool:
    user = update.effective_user
    if user is None:
        return False
    return user.id == ALLOWED_USER_ID or user.id in access.allowed_ids()


def _rupiah(value: float) -> str:
    return f"Rp {value:,.0f}".replace(",", ".")


# ------------------------------------------------------------- rendering
_MD_SPECIAL = re.compile(r"([_*`\[\]])")


def _md(text: object) -> str:
    """Escape teks dinamis agar aman bila disisipkan ke pesan Markdown."""
    return _MD_SPECIAL.sub(r"\\\1", "" if text is None else str(text))


def _md_code(text: object) -> str:
    """Isi code-span: buang backtick agar span tidak putus."""
    return ("" if text is None else str(text)).replace("`", "")


def _render_receipt(receipt: Receipt, items: list[MatchedItem]) -> str:
    total = sum(item.harga_satuan * item.qty for item in items)
    unknown = sum(1 for item in items if item.kode_produk is None)

    header = f"`{_md_code(receipt.tanggal)}`"
    if receipt.vendor:
        header += f" \u2022 {_md(receipt.vendor)}"

    lines = ["\U0001F4DD *Hasil scan nota*", header, ""]
    for item in items:
        kode = item.kode_produk or "\u26A0 UNKNOWN"
        note = f" ({_md(item.nama_nota)}"
        if item.matched_name and item.matched_name != item.nama_nota:
            note += (
                f" \u2192 {_md(item.matched_name)}"
                if item.kode_produk
                else f" \u2248 {_md(item.matched_name)}?"
            )
        note += ")"
        lines.append(
            f"`{_md_code(kode)}` | {item.qty:g} | {_md(item.uom_aktual)} | "
            f"{_rupiah(item.harga_satuan)}{note}"
        )

    lines.append("")
    lines.append(f"Total: *{_rupiah(total)}*")
    if unknown:
        lines.append(
            f"\n\u26A0 {unknown} baris UNKNOWN. Perbaiki dengan /alias NAMA = KODE."
        )
    lines.append(
        "\nPilih tujuan: *Rekap* (dengan kode produk) atau *Lib* (barang belanja saja)."
    )
    return "\n".join(lines)


def _keyboard(session_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "\u2705 Simpan ke Rekap", callback_data=f"save:{session_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    "\U0001F6D2 Simpan ke Lib", callback_data=f"lib:{session_id}"
                ),
                InlineKeyboardButton("\u274C Batal", callback_data=f"cancel:{session_id}"),
            ],
        ]
    )


# ------------------------------------------------------------- processing
def _delete_file(path: str) -> None:
    try:
        Path(path).unlink(missing_ok=True)
    except OSError:
        pass


def _cleanup_photos() -> int:
    """Hapus sisa foto di PHOTOS_DIR saat bot mulai. Kembalikan jumlah terhapus."""
    if not PHOTOS_DIR.exists():
        return 0
    removed = 0
    for item in PHOTOS_DIR.iterdir():
        if item.is_file():
            try:
                item.unlink()
                removed += 1
            except OSError:
                logger.warning("Gagal menghapus foto lama: %s", item, exc_info=True)
    return removed


async def _send_result(entry: dict, text: str, **kwargs) -> None:
    """Ganti pesan 'sedang diproses' jadi hasil; kalau gagal, kirim pesan baru."""
    status = entry.get("status")
    if status is not None:
        try:
            await status.edit_text(text, **kwargs)
            return
        except Exception:  # noqa: BLE001 - edit bisa gagal, jatuh ke kirim baru
            logger.debug("Gagal edit pesan status, kirim pesan baru", exc_info=True)
    await entry["context"].bot.send_message(entry["chat_id"], text, **kwargs)


async def _process_one(entry: dict) -> None:
    path = Path(entry["path"])
    mime = entry.get("mime", "image/jpeg")

    try:
        data = await asyncio.to_thread(path.read_bytes)
    except OSError as exc:
        _delete_file(str(path))
        await _send_result(entry, f"\u274C File tidak terbaca: {exc}")
        return

    receipt: Receipt | None = None
    last_error = ""
    for attempt in range(OCR_ATTEMPTS):
        try:
            receipt = await asyncio.to_thread(ocr.parse_receipt, data, mime)
            break
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc).splitlines()[0][:160]
            logger.warning("OCR gagal %s (coba %d): %s", path.name, attempt + 1, last_error)
            if attempt < OCR_ATTEMPTS - 1:
                await asyncio.sleep(1.5)

    if receipt is None:
        _delete_file(str(path))
        await _send_result(entry, f"\u274C Gagal OCR: {last_error}")
        return
    if not receipt.is_receipt:
        _delete_file(str(path))
        await _send_result(entry, "\u274C Foto ini sepertinya bukan nota.")
        return
    if not receipt.items:
        _delete_file(str(path))
        await _send_result(entry, "\u274C Tidak ada barang yang terbaca di nota.")
        return

    try:
        match_started = time.perf_counter()
        items = await asyncio.to_thread(match_receipts, [receipt], get_store())
        logger.info(
            "Matching %d item selesai %.1fs", len(items), time.perf_counter() - match_started
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("Matching gagal")
        await _send_result(entry, f"\u274C Gagal mencocokkan produk: {exc}")
        return

    context: ContextTypes.DEFAULT_TYPE = entry["context"]
    session_id = uuid.uuid4().hex[:10]
    sessions = context.user_data.setdefault("sessions", {})
    sessions[session_id] = {"receipt": receipt, "items": items, "photo": str(path)}

    await _send_result(
        entry,
        _render_receipt(receipt, items),
        parse_mode="Markdown",
        reply_markup=_keyboard(session_id),
    )


async def _process_loop(user_key: str, context: ContextTypes.DEFAULT_TYPE) -> None:
    queue = _queues[user_key]
    while True:
        entry = await queue.get()
        if entry is None:
            break
        try:
            await _process_one(entry)
        except Exception:  # noqa: BLE001
            logger.exception("Gagal memproses foto")
        if not queue.empty():
            await asyncio.sleep(PREVIEW_DELAY_SECONDS)


def _ensure_worker(user_key: str, context: ContextTypes.DEFAULT_TYPE) -> None:
    worker = _workers.get(user_key)
    if worker is not None and not worker.done():
        return
    _queues.setdefault(user_key, asyncio.Queue())
    _workers[user_key] = asyncio.create_task(_process_loop(user_key, context))


# ------------------------------------------------------------- commands
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await update.message.reply_text(
            "Halo! Bot ini privat.\n\n" + NO_ACCESS_TEXT
        )
        return
    await update.message.reply_text(
        "Halo! Cara pakai:\n"
        "1. Kirim *1 foto nota* \u2192 langsung diproses.\n"
        "2. Periksa preview, lalu pilih:\n"
        "   \u2705 *Simpan ke Rekap* \u2192 lengkap dengan kode produk.\n"
        "   \U0001F6D2 *Simpan ke Lib* \u2192 barang belanja saja, tanpa kode.\n"
        "   \u274C *Batal* \u2192 tidak disimpan.\n"
        "3. Boleh kirim beberapa foto sekaligus; tiap nota muncul bergantian.\n\n"
        + HELP_TEXT,
        parse_mode="Markdown",
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await update.message.reply_text(NO_ACCESS_TEXT)
        return
    await update.message.reply_text(HELP_TEXT, parse_mode="Markdown")


async def unknown_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message:
        return
    if not _authorized(update):
        await update.message.reply_text(NO_ACCESS_TEXT)
        return
    await update.message.reply_text(
        "Hanya perintah berikut yang bisa dipakai:\n\n" + HELP_TEXT,
        parse_mode="Markdown",
    )


async def request_access(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if user is None or not update.message:
        return
    if user.id == ALLOWED_USER_ID or user.id in access.allowed_ids():
        await update.message.reply_text("Kamu sudah punya akses. Tinggal kirim foto nota.")
        return

    created, record = access.add_request(user)
    if not created:
        await update.message.reply_text(
            "Permintaanmu masih menunggu konfirmasi admin. Sabar ya."
        )
        return

    await update.message.reply_text(
        "\u2705 Permintaan akses sudah dikirim ke admin. Tunggu konfirmasi ya."
    )

    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("\u2705 Terima", callback_data=f"req:approve:{user.id}"),
                InlineKeyboardButton("\u274C Tolak", callback_data=f"req:reject:{user.id}"),
            ]
        ]
    )
    try:
        await context.bot.send_message(
            ALLOWED_USER_ID,
            "\U0001F514 *Permintaan akses baru*\n"
            f"Nama: {_md(access.display_name(record))}\n"
            f"ID: `{user.id}`\n"
            f"Waktu: {_md(record['requested_at'])}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
    except Exception:  # noqa: BLE001
        logger.warning("Gagal mengirim notifikasi permintaan ke admin", exc_info=True)


async def requests_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _is_owner(update):
        return
    pending = access.pending_requests()
    if not pending:
        await update.message.reply_text("Tidak ada permintaan akses yang menunggu.")
        return
    for record in pending:
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "\u2705 Terima", callback_data=f"req:approve:{record['user_id']}"
                    ),
                    InlineKeyboardButton(
                        "\u274C Tolak", callback_data=f"req:reject:{record['user_id']}"
                    ),
                ]
            ]
        )
        await update.message.reply_text(
            f"\U0001F514 {_md(access.display_name(record))}\n"
            f"ID: `{record['user_id']}` \u2022 {_md(record['requested_at'])}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )


async def request_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if update.effective_user is None or update.effective_user.id != ALLOWED_USER_ID:
        await query.answer("Hanya admin yang bisa memutuskan.", show_alert=True)
        return
    await query.answer()

    parts = (query.data or "").split(":")
    if len(parts) != 3:
        return
    _, action, raw_id = parts
    try:
        user_id = int(raw_id)
    except ValueError:
        return

    record = access.get_request(user_id)
    name = access.display_name(record) if record else f"user {user_id}"

    if action == "approve":
        access.add_allowed(user_id, record.get("username") if record else None)
        access.set_status(user_id, "approved")
        try:
            await context.bot.set_my_commands(
                USER_COMMANDS, scope=BotCommandScopeChat(chat_id=user_id)
            )
        except Exception:  # noqa: BLE001
            logger.debug("Gagal set command scope untuk %s", user_id, exc_info=True)
        try:
            await context.bot.send_message(
                user_id,
                "\u2705 Akses kamu disetujui! Sekarang kirim foto nota untuk mulai.",
            )
        except Exception:  # noqa: BLE001
            logger.warning("Gagal memberi tahu user %s", user_id, exc_info=True)
        await query.edit_message_text(f"\u2705 Disetujui: {name}")
    elif action == "reject":
        access.set_status(user_id, "rejected")
        try:
            await context.bot.send_message(
                user_id, "\u274C Maaf, permintaan aksesmu ditolak admin."
            )
        except Exception:  # noqa: BLE001
            logger.warning("Gagal memberi tahu user %s", user_id, exc_info=True)
        await query.edit_message_text(f"\u274C Ditolak: {name}")


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await update.message.reply_text(NO_ACCESS_TEXT)
        return

    message = update.message
    if message.photo:
        tg_file = await message.photo[-1].get_file()
        mime = "image/jpeg"
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        tg_file = await message.document.get_file()
        mime = message.document.mime_type or "image/jpeg"
    else:
        return

    image_bytes = bytes(await tg_file.download_as_bytearray())
    ext = IMAGE_EXT.get(mime.lower(), ".jpg")
    photo_path = PHOTOS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:8]}{ext}"
    photo_path.write_bytes(image_bytes)

    status = await message.reply_text("\u23F3 Foto diterima. Sedang diproses...")

    user_key = str(update.effective_user.id)
    _ensure_worker(user_key, context)
    await _queues[user_key].put(
        {
            "path": str(photo_path),
            "mime": mime,
            "chat_id": message.chat_id,
            "context": context,
            "status": status,
        }
    )


async def handle_decision(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()

    if not _authorized(update):
        return

    action, _, session_id = (query.data or "").partition(":")
    sessions = context.user_data.get("sessions", {})
    session = sessions.get(session_id)
    if not session:
        await query.edit_message_text("Sesi ini sudah berakhir.")
        return

    sessions.pop(session_id, None)

    if action == "cancel":
        _delete_file(session["photo"])
        await query.edit_message_text("\u274C Dibatalkan. Foto dihapus.")
        return

    items: list[MatchedItem] = session["items"]
    to_lib = action == "lib"
    target = "Lib" if to_lib else "Rekap"
    await query.edit_message_text(f"\u23F3 Menyimpan ke sheet {target}...")
    try:
        save = sheets.append_lib if to_lib else sheets.append_matched
        count = await asyncio.to_thread(save, items)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Simpan gagal")
        sessions[session_id] = session
        await query.edit_message_text(
            f"\u274C Gagal menyimpan ke {target}: {exc}\n\nTekan tombol lagi atau kirim ulang."
        )
        return

    _delete_file(session["photo"])
    await query.edit_message_text(f"\u2705 Tersimpan {count} baris ke sheet {target}.")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await update.message.reply_text(NO_ACCESS_TEXT)
        return

    sessions = context.user_data.pop("sessions", {})
    for session in sessions.values():
        _delete_file(session["photo"])

    if update.message:
        await update.message.reply_text(
            f"\u274C Dibatalkan. {len(sessions)} nota tertunda dihapus."
        )


async def alias_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _authorized(update):
        await update.message.reply_text(NO_ACCESS_TEXT)
        return

    raw = " ".join(context.args or []).strip()
    parts = None
    for separator in ("=", "|"):
        if separator in raw:
            nama, kode = raw.split(separator, 1)
            parts = (nama.strip(), kode.strip())
            break
    if not parts or not parts[0] or not parts[1]:
        await update.message.reply_text("Format: /alias NAMA DI NOTA = KODE PRODUK")
        return

    nama, kode = parts
    if get_store().add_alias(nama, kode):
        await update.message.reply_text(f"\u2705 Alias disimpan: {nama} \u2192 {kode}")
    else:
        await update.message.reply_text(
            f"\u274C Kode `{_md_code(kode)}` tidak ada di master produk.",
            parse_mode="Markdown",
        )


async def _post_init(application: Application) -> None:
    await application.bot.set_my_commands(COMMANDS)
    await application.bot.set_my_commands(
        OWNER_COMMANDS, scope=BotCommandScopeChat(chat_id=ALLOWED_USER_ID)
    )
    for user_id in access.allowed_ids():
        try:
            await application.bot.set_my_commands(
                USER_COMMANDS, scope=BotCommandScopeChat(chat_id=user_id)
            )
        except Exception:  # noqa: BLE001
            logger.debug("Gagal set command scope untuk %s", user_id, exc_info=True)


def main() -> None:
    validate()
    removed = _cleanup_photos()
    if removed:
        logger.info("Membersihkan %d foto lama di %s", removed, PHOTOS_DIR)
    application = (
        Application.builder().token(TELEGRAM_TOKEN).post_init(_post_init).build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("request", request_access))
    application.add_handler(CommandHandler("requests", requests_cmd))
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_handler(CommandHandler("alias", alias_cmd))
    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, handle_photo)
    )
    application.add_handler(
        CallbackQueryHandler(handle_decision, pattern="^(save|lib|cancel):")
    )
    application.add_handler(
        CallbackQueryHandler(request_decision, pattern="^req:(approve|reject):")
    )
    # Fallback: teks biasa / perintah tak dikenal.
    application.add_handler(MessageHandler(filters.TEXT | filters.COMMAND, unknown_input))

    logger.info("Bot berjalan...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
