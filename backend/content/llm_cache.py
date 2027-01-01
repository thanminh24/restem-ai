"""Cache content-hash cho mọi lời gọi Gemini bước ②–⑥ (SPEC P1 + CLAUDE.md).

Key = SHA-256(model + "\\x00" + prompt) → doc ``llm_cache/{key}`` (server-only,
client DENY toàn bộ theo rules delta P1). Hit thì KHÔNG gọi API.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from typing import Optional

from fastapi import HTTPException, status

from backend.shared.timeutil import now_iso

logger = logging.getLogger(__name__)

_COLLECTION = "llm_cache"

_GEMINI_UNAVAILABLE_VI = (
    "Hệ thống AI đang bận hoặc chưa cấu hình khóa — thầy/cô thử lại sau ít phút."
)


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def cache_key(model: str, prompt: str) -> str:
    """SHA-256 content-hash của (model, prompt) — key doc Firestore."""
    digest = hashlib.sha256()
    digest.update(model.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(prompt.encode("utf-8"))
    return digest.hexdigest()


async def get_cached(model: str, prompt: str) -> Optional[str]:
    """Đọc cache — trả None khi miss. Lỗi đọc cache chỉ log warning (cache là tối ưu,
    không phải nguồn sự thật), KHÔNG chặn pipeline."""
    key = cache_key(model, prompt)

    def _read() -> Optional[str]:
        snap = _db().collection(_COLLECTION).document(key).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        response = data.get("response")
        return response if isinstance(response, str) and response else None

    try:
        return await asyncio.to_thread(_read)
    except Exception as exc:
        logger.warning("llm_cache đọc lỗi (bỏ qua cache, gọi API): %s", exc)
        return None


async def set_cached(model: str, prompt: str, response: str) -> None:
    """Ghi cache. Lỗi ghi chỉ log warning — response vẫn dùng được."""
    key = cache_key(model, prompt)
    doc = {
        "model": model,
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        "response": response,
        "created_at": now_iso(),
    }

    def _write() -> None:
        _db().collection(_COLLECTION).document(key).set(doc)

    try:
        await asyncio.to_thread(_write)
    except Exception as exc:
        logger.warning("llm_cache ghi lỗi (bỏ qua): %s", exc)


async def delete_cached(model: str, prompt: str) -> None:
    """Xoá cache entry — gọi khi response parse/validate hỏng để 'Tạo lại' thật."""
    key = cache_key(model, prompt)

    def _delete() -> None:
        _db().collection(_COLLECTION).document(key).delete()

    try:
        await asyncio.to_thread(_delete)
    except Exception as exc:
        logger.warning("llm_cache xoá lỗi (bỏ qua): %s", exc)


async def invalidate_prompt(prompt: str) -> None:
    """Xoá cache theo prompt với model hiện hành (tiện cho pipeline)."""
    from backend.shared.config import settings

    await delete_cached(settings.gemini_model_name, prompt)


async def generate_with_cache(prompt: str) -> str:
    """Gọi Gemini qua pool xoay key + cache content-hash.

    Raises:
        HTTPException 503: Gemini không sẵn sàng hoặc pool key cạn — KHÔNG nuốt lỗi.
    """
    from backend.shared.config import settings
    from backend.shared.gemini_client import get_gemini_client

    model = settings.gemini_model_name
    cached = await get_cached(model, prompt)
    if cached is not None:
        logger.info("llm_cache HIT (model=%s, key=%s…)", model, cache_key(model, prompt)[:12])
        return cached

    client = get_gemini_client()
    if not client.available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_GEMINI_UNAVAILABLE_VI
        )

    response = await client.generate(prompt)
    if not response:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_GEMINI_UNAVAILABLE_VI
        )

    await set_cached(model, prompt, response)
    return response
