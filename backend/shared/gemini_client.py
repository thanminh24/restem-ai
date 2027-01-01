"""Gemini API wrapper with multi-key rotation, retry, and circuit-breaker.

Builds on the retry and circuit-breaker behaviour of the earlier detection
server, extended with an ordered API-key pool:

  - Prefer env `GEMINI_API_KEYS=key1,key2,...` (comma-separated).
  - Fall back to single `GEMINI_API_KEY` for backward compatibility.
  - On quota / rate-limit / auth failures for the active key, rotate to the next
    unused key and keep generating so curriculum cooking can continue.
  - Only mark the client unavailable after every key in the pool is exhausted.

Usage:
    from backend.shared.gemini_client import get_gemini_client
    client = get_gemini_client()
    text = await client.generate(prompt="...")
    is_safe, reason = await client.check_safety(image=pil_img)
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Optional, Sequence

logger = logging.getLogger(__name__)

# Errors that mean "this key is done — try the next one".
_KEY_EXHAUST_KEYWORDS = (
    "quota",
    "rate limit",
    "rate_limit",
    "resource_exhausted",
    "429",
    "403",
    "401",
    "permission denied",
    "api key not valid",
    "invalid api key",
    "api_key_invalid",
    "unauthenticated",
    "leaked",
    "reported as leaked",
)


class GeminiClient:
    """Async Gemini client with ordered key rotation + per-key retry.

    Circuit-breaker is *per key*, not process-wide: exhausting one key rotates to
    the next. The client only becomes fully unavailable when the entire pool is
    marked exhausted (restart / new keys required).
    """

    def __init__(
        self,
        api_keys: Optional[Sequence[str]] = None,
        api_key: str = "",  # back-compat single-key kwarg
        model_name: str = "gemini-3.1-flash-lite",
        max_retries: int = 3,
        retry_delay: float = 1.0,
    ) -> None:
        self._model_name = model_name
        self._max_retries = max_retries
        self._retry_delay = retry_delay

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
        self._model: Any = None  # google.generativeai.GenerativeModel
        self._available = False

        if not self._api_keys:
            logger.warning(
                "⚠️ No Gemini API keys configured "
                "(set GEMINI_API_KEYS or GEMINI_API_KEY) — Gemini disabled."
            )
            return

        self._bind_current_key()
        logger.info(
            "✅ Gemini client ready (model=%s, key_pool=%d)",
            model_name,
            len(self._api_keys),
        )

    # ------------------------------------------------------------------
    # Key pool helpers
    # ------------------------------------------------------------------

    def _bind_current_key(self) -> bool:
        """Configure genai against the current key index. Returns True on success."""
        if self._key_index >= len(self._api_keys):
            self._available = False
            self._model = None
            return False

        key = self._api_keys[self._key_index]
        try:
            import google.generativeai as genai  # type: ignore[import]

            genai.configure(api_key=key)
            self._model = genai.GenerativeModel(self._model_name)
            self._available = True
            logger.info(
                "Gemini bound to key slot %d/%d",
                self._key_index + 1,
                len(self._api_keys),
            )
            return True
        except Exception as exc:
            logger.error("❌ Gemini init error on key slot %d: %s", self._key_index + 1, exc)
            self._exhausted.add(self._key_index)
            self._available = False
            self._model = None
            return False

    def _rotate_key(self, reason: str) -> bool:
        """Mark current key exhausted and bind the next unused key, if any."""
        self._exhausted.add(self._key_index)
        logger.warning(
            "🔄 Rotating Gemini API key (slot %d/%d exhausted: %s)",
            self._key_index + 1,
            len(self._api_keys),
            reason,
        )
        for idx in range(len(self._api_keys)):
            if idx in self._exhausted:
                continue
            self._key_index = idx
            if self._bind_current_key():
                return True
        self._available = False
        self._model = None
        logger.error("❌ All Gemini API keys exhausted — Gemini disabled for this session.")
        return False

    @staticmethod
    def _is_key_exhaust_error(exc: BaseException) -> bool:
        msg = str(exc).lower()
        return any(kw in msg for kw in _KEY_EXHAUST_KEYWORDS)

    @property
    def available(self) -> bool:
        return self._available and self._model is not None

    @property
    def key_pool_size(self) -> int:
        return len(self._api_keys)

    @property
    def keys_remaining(self) -> int:
        return max(0, len(self._api_keys) - len(self._exhausted))

    # ------------------------------------------------------------------
    # Core generation with per-key retry + cross-key rotation
    # ------------------------------------------------------------------

    async def generate(
        self,
        prompt: str,
        *extra_parts: Any,  # e.g. PIL.Image.Image for vision models
        max_retries: Optional[int] = None,
    ) -> Optional[str]:
        """Send a prompt (optionally with image parts) and return the response text.

        Returns None when Gemini is unavailable or every key in the pool is exhausted.
        """
        if not self._model or not self._available:
            return None

        retries = max_retries if max_retries is not None else self._max_retries
        parts: list[Any] = [prompt, *extra_parts]

        # Bound the outer loop so we never spin forever across a large key pool.
        max_key_attempts = max(1, len(self._api_keys))

        for _key_attempt in range(max_key_attempts):
            if not self._model or not self._available:
                return None

            for attempt in range(retries):
                try:
                    response = await asyncio.to_thread(
                        self._model.generate_content,
                        parts,
                    )
                    if response and response.text:
                        return response.text

                except Exception as exc:
                    if self._is_key_exhaust_error(exc):
                        # Rotate and restart the attempt loop on the new key.
                        if not self._rotate_key(str(exc)[:120]):
                            return None
                        break  # break inner retry → next key_attempt

                    logger.warning(
                        "Gemini API attempt %d/%d (key slot %d) failed: %s",
                        attempt + 1,
                        retries,
                        self._key_index + 1,
                        exc,
                    )
                    if attempt < retries - 1:
                        delay = self._retry_delay * (2 ** attempt)
                        await asyncio.sleep(delay)
                    else:
                        # Transient failures exhausted for this key — try next key.
                        if not self._rotate_key(f"retries exhausted: {str(exc)[:80]}"):
                            return None
                        break
            else:
                # Inner for completed without break → empty response, not an error.
                # Try next key rather than silently returning None when pool remains.
                if not self._rotate_key("empty response"):
                    return None
                continue

        return None

    # ------------------------------------------------------------------
    # Safety check
    # Ported from the earlier detection server
    # ------------------------------------------------------------------

    async def check_safety(self, image: Any) -> tuple[bool, str]:
        """Return (is_safe, reason) for a PIL Image.

        Defaults to (True, "Skipped") when Gemini is unavailable so the calling
        code can proceed — callers can choose to reject on "Skipped" if they need
        a hard guarantee.
        """
        if not self._model or not self._available:
            logger.info("Safety check skipped (Gemini not available)")
            return True, "Skipped"

        try:
            prompt = (
                "Analyze this image for dangerous or inappropriate items such as weapons, fire, "
                "toxic materials, drugs, or explicit content. "
                'Return ONLY a JSON object: {"is_safe": true/false, "reason": "explanation"}. '
                "If the image only contains recyclable waste, return is_safe: true."
            )

            response_text = await self.generate(prompt, image)

            if not response_text:
                return True, "Check failed"

            parsed = _robust_json_parse(response_text)
            if isinstance(parsed, dict):
                is_safe = bool(parsed.get("is_safe", True))
                reason = str(parsed.get("reason", ""))
                logger.info(f"Safety check: {'✅ Safe' if is_safe else '⚠️ Unsafe'} — {reason}")
                return is_safe, reason

            return True, "Invalid response format"

        except Exception as exc:
            logger.error(f"Safety check error: {exc}")
            return True, "Error during check"


# ------------------------------------------------------------------
# JSON parsing helper (shared across callers in shared/)
# Ported from the earlier detection server
# ------------------------------------------------------------------

def _robust_json_parse(text: str) -> Any:
    """Try several strategies to extract JSON from a Gemini response string."""
    # Direct parse
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    patterns = [
        r"```(?:json)?\s*([\s\S]*?)```",   # fenced code block
        r"(\{[\s\S]*\})",                   # bare object
        r"(\[[\s\S]*\])",                   # bare array
    ]
    for pattern in patterns:
        try:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                return json.loads(match.group(1))
        except (json.JSONDecodeError, AttributeError):
            continue

    return None


# ------------------------------------------------------------------
# Singleton factory — re-uses one client per process
# ------------------------------------------------------------------

_client: Optional[GeminiClient] = None


def get_gemini_client() -> GeminiClient:
    """Return (or lazily create) the process-level GeminiClient."""
    global _client
    if _client is None:
        from backend.shared.config import settings

        _client = GeminiClient(
            api_keys=settings.gemini_api_keys,
            model_name=settings.gemini_model_name,
            max_retries=settings.gemini_max_retries,
            retry_delay=settings.gemini_retry_delay,
        )
    return _client


def reset_gemini_client() -> None:
    """Drop the singleton (tests / hot-reload after env changes)."""
    global _client
    _client = None
