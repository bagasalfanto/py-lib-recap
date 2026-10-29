#!/usr/bin/env bash
# Kosongkan log bot setiap hari.
# Dipanggil oleh timer finance-telebot-logs.timer (systemd user).
#
# Catatan: service bot memakai StandardOutput/StandardError=append: sehingga
# file dibuka dengan mode O_APPEND. Karena itu mengosongkan file (truncate)
# aman dilakukan saat bot sedang berjalan — log baru otomatis ditulis di awal
# file lagi. JANGAN pakai `rm` karena bot akan tetap menulis ke inode lama
# yang sudah terhapus, sehingga log-nya "hilang" tanpa pernah kembali.

set -u

LOG_DIR="/home/bagas/telebot/finance-report/data"

for name in bot.out.log bot.err.log; do
    target="$LOG_DIR/$name"
    [ -e "$target" ] || continue
    : > "$target" || echo "Gagal mengosongkan $target" >&2
done
