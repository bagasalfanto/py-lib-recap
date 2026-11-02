"""OCR nota via vision model.

Dua provider (atur lewat OCR_PROVIDER di .env):
  - "gemini" : Google Gemini (google-genai SDK).
  - "openai" : endpoint OpenAI-compatible (OpenAI, Groq, OpenRouter, dsb).
"""

import base64
import io
import logging
import time

import httpx

from config import (
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODELS,
    GEMINI_MODEL,
    OCR_MAX_IMAGE_SIDE,
    OCR_PROVIDER,
    OPENAI_API_KEY,
    OPENAI_BASE_URL,
    OPENAI_FALLBACK_MODELS,
    OPENAI_MODEL,
)
from models import Receipt
from services.genai_util import make_config, thinking_rejected

logger = logging.getLogger(__name__)

MAX_ATTEMPTS_PER_MODEL = 2
BACKOFF_SECONDS = (1.0, 3.0)

PROMPT = """Kamu adalah asisten yang membaca nota/struk belanja dari foto.

Kembalikan HANYA JSON valid (tanpa penjelasan) dengan bentuk:
{
  "is_receipt": true/false,
  "tanggal": "YYYY-MM-DD",
  "vendor": "nama toko atau null",
  "items": [
    {"nama": "nama produk", "qty": 2, "harga_satuan": 150000, "harga_total": 300000}
  ]
}

Aturan:
1. is_receipt=false bila gambar bukan nota/struk belanja.
2. harga_satuan adalah harga per satu satuan barang. bila nota hanya menampilkan harga
   total baris, hitung harga_satuan = harga_total / qty.
3. Semua harga dalam Rupiah sebagai angka tanpa titik/koma pemisah ribuan, contoh: 150000.
4. qty sesuai tertulis di nota (boleh desimal, contoh 0.25 untuk 0,25 kg).
5. tanggal dinormalisasi ke format YYYY-MM-DD. Bila tidak ada, gunakan tanggal hari ini.
6. Nama produk ditulis persis seperti di nota (jangan diterjemahkan).
7. Jangan mengarang barang yang tidak ada di nota.
"""


def _retryable(exc: Exception) -> bool:
    text = str(exc).upper()
    return any(
        token in text
        for token in (
            "503", "429", "500", "UNAVAILABLE", "OVERLOADED",
            "RESOURCE_EXHAUSTED", "TIMEOUT", "DEADLINE", "RATE LIMIT",
        )
    )


def _sleep(attempt: int) -> None:
    time.sleep(BACKOFF_SECONDS[min(attempt, len(BACKOFF_SECONDS) - 1)])


# ---------------------------------------------------------------- gemini
def _parse_gemini(image_bytes: bytes, mime_type: str) -> Receipt:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=GEMINI_API_KEY)
    contents = [PROMPT, types.Part.from_bytes(data=image_bytes, mime_type=mime_type)]

    models: list[str] = []
    for name in [GEMINI_MODEL, *GEMINI_FALLBACK_MODELS]:
        if name and name not in models:
            models.append(name)

    errors: list[str] = []
    for model in models:
        for attempt in range(MAX_ATTEMPTS_PER_MODEL):
            try:
                config = make_config(
                    temperature=0,
                    response_mime_type="application/json",
                    response_schema=Receipt,
                )
                response = client.models.generate_content(
                    model=model, contents=contents, config=config
                )
                parsed = response.parsed
                if isinstance(parsed, Receipt):
                    return parsed
                if parsed is not None:
                    return Receipt.model_validate(parsed)
                raise RuntimeError("Gemini tidak mengembalikan hasil terstruktur")
            except Exception as exc:  # noqa: BLE001
                label = str(exc).splitlines()[0][:160]
                errors.append(f"{model}: {label}")
                logger.debug("Gemini %s gagal (percobaan %d): %s", model, attempt + 1, label)
                if thinking_rejected(exc):
                    continue
                if _retryable(exc) and attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                    _sleep(attempt)
                    continue
                break
    raise RuntimeError("Semua model Gemini gagal. Detail: " + " | ".join(dict.fromkeys(errors[-4:])))


# ------------------------------------------------- openai-compatible
def _openai_chat(model: str, image_bytes: bytes, mime_type: str) -> Receipt:
    data_url = f"data:{mime_type};base64,{base64.b64encode(image_bytes).decode()}"
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": PROMPT},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Baca nota pada gambar ini dan kembalikan JSON."},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
        ],
    }
    headers = {
        "Authorization": f"Bearer {OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    response = httpx.post(
        f"{OPENAI_BASE_URL.rstrip('/')}/chat/completions",
        json=payload,
        headers=headers,
        timeout=90,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return Receipt.model_validate_json(content)


def _parse_openai(image_bytes: bytes, mime_type: str) -> Receipt:
    models: list[str] = []
    for name in [OPENAI_MODEL, *OPENAI_FALLBACK_MODELS]:
        if name and name not in models:
            models.append(name)

    errors: list[str] = []
    for model in models:
        for attempt in range(MAX_ATTEMPTS_PER_MODEL):
            try:
                return _openai_chat(model, image_bytes, mime_type)
            except Exception as exc:  # noqa: BLE001
                label = str(exc).splitlines()[0][:160]
                errors.append(f"{model}: {label}")
                logger.debug("Model %s gagal (percobaan %d): %s", model, attempt + 1, label)
                if _retryable(exc) and attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                    _sleep(attempt)
                    continue
                break
    raise RuntimeError(
        f"Semua model ({OPENAI_BASE_URL}) gagal. Detail: "
        + " | ".join(dict.fromkeys(errors[-4:]))
    )


def _shrink(image_bytes: bytes, mime_type: str) -> tuple[bytes, str]:
    """Kecilkan gambar besar (sisi terpanjang <= OCR_MAX_IMAGE_SIDE) agar upload & token hemat."""
    if not OCR_MAX_IMAGE_SIDE:
        return image_bytes, mime_type
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(image_bytes)) as img:
            if max(img.size) <= OCR_MAX_IMAGE_SIDE:
                return image_bytes, mime_type
            img = ImageOps.exif_transpose(img).convert("RGB")
            img.thumbnail((OCR_MAX_IMAGE_SIDE, OCR_MAX_IMAGE_SIDE), Image.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=88)
            return out.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001 - format tak didukung/Pillow tak ada: kirim asli
        logger.debug("Resize gambar dilewati", exc_info=True)
        return image_bytes, mime_type


def parse_receipt(image_bytes: bytes, mime_type: str) -> Receipt:
    started = time.perf_counter()
    image_bytes, mime_type = _shrink(image_bytes, mime_type)
    try:
        if OCR_PROVIDER == "openai":
            return _parse_openai(image_bytes, mime_type)
        return _parse_gemini(image_bytes, mime_type)
    finally:
        logger.info(
            "OCR selesai %.1fs (%d KB, %s)",
            time.perf_counter() - started, len(image_bytes) // 1024, OCR_PROVIDER,
        )
