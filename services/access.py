"""Akses bot: permintaan (/request) dan daftar user yang disetujui.

Dua berkas JSON di folder data/:
  - requests.json      : semua permintaan akses (key = user_id).
  - allowed_users.json : user yang sudah disetujui admin.
"""

import json
from datetime import datetime
from pathlib import Path

from config import ALLOWED_USERS_JSON, REQUESTS_JSON


def _read(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------- requests
def load_requests() -> dict:
    return _read(REQUESTS_JSON)


def get_request(user_id: int) -> dict | None:
    return load_requests().get(str(user_id))


def add_request(user) -> tuple[bool, dict]:
    """Simpan permintaan akses. Kembalikan (baru?, record)."""
    data = load_requests()
    key = str(user.id)
    existing = data.get(key)
    if existing and existing.get("status") == "pending":
        return False, existing
    record = {
        "user_id": user.id,
        "username": user.username,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "status": "pending",
        "requested_at": _now(),
        "decided_at": None,
    }
    data[key] = record
    _write(REQUESTS_JSON, data)
    return True, record


def set_status(user_id: int, status: str) -> dict | None:
    data = load_requests()
    key = str(user_id)
    record = data.get(key)
    if not record:
        return None
    record["status"] = status
    record["decided_at"] = _now()
    data[key] = record
    _write(REQUESTS_JSON, data)
    return record


def pending_requests() -> list[dict]:
    return [r for r in load_requests().values() if r.get("status") == "pending"]


def display_name(record: dict) -> str:
    name = " ".join(
        part for part in (record.get("first_name"), record.get("last_name")) if part
    ).strip()
    if not name:
        name = f"user {record.get('user_id')}"
    if record.get("username"):
        name += f" (@{record['username']})"
    return name


# ------------------------------------------------------------- allowed users
def load_allowed() -> dict:
    return _read(ALLOWED_USERS_JSON)


def allowed_ids() -> set[int]:
    ids: set[int] = set()
    for key in load_allowed():
        try:
            ids.add(int(key))
        except ValueError:
            continue
    return ids


def add_allowed(user_id: int, username: str | None = None) -> None:
    data = load_allowed()
    data[str(user_id)] = {"username": username, "approved_at": _now()}
    _write(ALLOWED_USERS_JSON, data)


def remove_allowed(user_id: int) -> None:
    data = load_allowed()
    if data.pop(str(user_id), None) is not None:
        _write(ALLOWED_USERS_JSON, data)
