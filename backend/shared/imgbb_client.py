"""ImgBB upload helper with multi-key rotation.

Mirrors the Gemini pool pattern:
  IMGBB_API_KEYS=key1,key2   (preferred)
  IMGBB_API_KEY=key1         (single-key fallback)

On HTTP 4xx auth / rate-limit responses the client rotates to the next key.
Community/admin still call ImgBB client-side today; this module is the
server-side path for the planned proxy and any backend uploads.
"""
from __future__ import annotations

import logging
from typing import Optional, Sequence

import httpx

logger = logging.getLogger(__name__)

_EXHAUST_STATUS = {401, 403, 429}


class ImgBBClient:
    """Simple ImgBB uploader with ordered key failover."""

    def __init__(self, api_keys: Optional[Sequence[str]] = None, api_key: str = "") -> None:
        keys: list[str] = []
        seen: set[str] = set()
        for k in list(api_keys or []) + ([api_key] if api_key else []):
            k = (k or "").strip()
            if k and k not in seen:
                seen.add(k)
                keys.append(k)
        self._api_keys = keys
        self._key_index = 0
        self._exhausted: set[int] = set()

        if not self._api_keys:
            logger.warning("⚠️ No ImgBB API keys configured (IMGBB_API_KEYS / IMGBB_API_KEY).")

    @property
    def available(self) -> bool:
        return bool(self._api_keys) and self.keys_remaining > 0

    @property
    def keys_remaining(self) -> int:
        return max(0, len(self._api_keys) - len(self._exhausted))

    def _current_key(self) -> Optional[str]:
        if self._key_index >= len(self._api_keys):
            return None
        if self._key_index in self._exhausted:
            return None
        return self._api_keys[self._key_index]

    def _rotate(self, reason: str) -> bool:
        self._exhausted.add(self._key_index)
        logger.warning(
            "🔄 Rotating ImgBB API key (slot %d/%d: %s)",
            self._key_index + 1,
            len(self._api_keys),
            reason,
        )
        for idx in range(len(self._api_keys)):
            if idx not in self._exhausted:
                self._key_index = idx
                return True
        logger.error("❌ All ImgBB API keys exhausted.")
        return False

    async def upload(self, file_bytes: bytes, filename: str = "upload.jpg") -> Optional[str]:
        """Upload image bytes; return the hosted URL or None on failure."""
        if not self._api_keys:
            return None

        attempts = max(1, len(self._api_keys))
        for _ in range(attempts):
            key = self._current_key()
            if not key:
                if not self._rotate("no active key"):
                    return None
                continue

            url = f"https://api.imgbb.com/1/upload?key={key}"
            try:
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.post(
                        url,
                        files={"image": (filename, file_bytes)},
                    )
                if resp.status_code in _EXHAUST_STATUS:
                    if not self._rotate(f"HTTP {resp.status_code}"):
                        return None
                    continue
                if resp.status_code >= 400:
                    logger.warning("ImgBB upload failed: HTTP %s", resp.status_code)
                    if not self._rotate(f"HTTP {resp.status_code}"):
                        return None
                    continue

                data = resp.json()
                hosted = (data.get("data") or {}).get("url")
                if hosted:
                    return str(hosted)
                logger.warning("ImgBB response missing data.url")
                return None
            except Exception as exc:
                logger.warning("ImgBB upload error: %s", exc)
                if not self._rotate(str(exc)[:80]):
                    return None
        return None


_imgbb: Optional[ImgBBClient] = None


def get_imgbb_client() -> ImgBBClient:
    global _imgbb
    if _imgbb is None:
        from backend.shared.config import settings

        _imgbb = ImgBBClient(api_keys=settings.imgbb_api_keys)
    return _imgbb


def reset_imgbb_client() -> None:
    global _imgbb
    _imgbb = None
