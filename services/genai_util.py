"""Helper kecil untuk panggilan Gemini: config tanpa 'thinking' agar cepat."""

import logging

from google.genai import types

from config import GEMINI_THINKING_LEVEL

logger = logging.getLogger(__name__)

_thinking_ok = bool(GEMINI_THINKING_LEVEL)


def make_config(**kwargs) -> types.GenerateContentConfig:
    if _thinking_ok:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=GEMINI_THINKING_LEVEL)
    return types.GenerateContentConfig(**kwargs)


def thinking_rejected(exc: Exception) -> bool:
    """Bila model menolak thinking_level, matikan untuk panggilan berikutnya.

    Kembalikan True bila baru dimatikan (caller sebaiknya mengulang panggilan).
    """
    global _thinking_ok
    if _thinking_ok and "thinking" in str(exc).lower():
        _thinking_ok = False
        logger.warning("Model menolak thinking_level, dinonaktifkan: %s", str(exc).splitlines()[0][:120])
        return True
    return False
