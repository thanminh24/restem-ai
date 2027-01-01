"""Rate limit token-bucket in-process (vá bảo mật sau P1).

Middleware ASGI chặn lạm dụng API theo từng người gọi:
  - Key = ``uid`` khi header Authorization parse được (demo token hoặc payload
    JWT — KHÔNG verify chữ ký ở đây, chỉ để gom nhóm; verify thật vẫn nằm ở
    ``shared/auth.py``); không parse được → fallback IP client.
  - Ngưỡng mặc định: ``settings.rate_limit_per_minute`` (120/phút).
  - Ngưỡng LLM/detect (đắt tài nguyên): ``settings.rate_limit_llm_per_minute``
    (10/phút) cho các request **POST** vào path bắt đầu bằng
    :data:`LLM_PATH_PREFIXES` (generate nội dung / detect ảnh). GET (poll trạng
    thái pipeline...) dùng ngưỡng mặc định.
  - ``/health`` miễn (liveness probe); OPTIONS miễn (CORS preflight).
  - Vượt ngưỡng → 429 kèm header ``Retry-After`` (giây) + message tiếng Việt.

In-process (1 uvicorn worker — đúng kiến trúc modular monolith hiện tại);
triển khai nhiều worker/máy thì thay bằng cửa hàng chia sẻ (Redis) sau.
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
import math
import threading
import time
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from backend.shared.config import settings

logger = logging.getLogger(__name__)

# Path bắt đầu bằng các prefix này VÀ method POST → ngưỡng LLM (sinh nội dung)
LLM_PATH_PREFIXES: tuple[str, ...] = (
    "/api/v1/detect",
    "/api/v1/content/pipeline",
    "/api/v1/curriculum",
    # Proxy Gemini: mỗi lời gọi đốt quota thật, phải cùng bậc giới hạn với các
    # đường LLM khác. Để ở bậc chung 120/phút thì một tài khoản giáo viên bị lộ
    # token có thể vét sạch quota của cả dự án.
    "/api/v1/ai",
)

# Miễn rate limit hoàn toàn (liveness probe)
EXEMPT_PATHS: tuple[str, ...] = ("/health",)

_RETRY_AFTER_MIN_SECONDS = 1
_SECONDS_PER_MINUTE = 60.0
# Chống phình bộ nhớ: quá ngưỡng thì dọn bucket không dùng > _PRUNE_IDLE_SECONDS
_PRUNE_THRESHOLD = 10_000
_PRUNE_IDLE_SECONDS = 120.0

_LIMIT_MESSAGE_VI = (
    "Em thao tác hơi nhanh — hệ thống tạm giới hạn để phục vụ mọi người. "
    "Em đợi một chút rồi thử lại nhé."
)


class TokenBucket:
    """Token bucket thuần (không I/O): capacity token, refill đều theo giây."""

    __slots__ = ("capacity", "refill_per_second", "tokens", "updated_at")

    def __init__(self, capacity: int, refill_per_second: float, now: float) -> None:
        if capacity <= 0:
            raise ValueError(f"capacity phải > 0, nhận {capacity}")
        if refill_per_second <= 0:
            raise ValueError(f"refill_per_second phải > 0, nhận {refill_per_second}")
        self.capacity = capacity
        self.refill_per_second = refill_per_second
        self.tokens = float(capacity)
        self.updated_at = now

    def try_acquire(self, now: float) -> tuple[bool, float]:
        """Thử lấy 1 token. Trả (allowed, retry_after_seconds)."""
        elapsed = max(0.0, now - self.updated_at)
        self.tokens = min(float(self.capacity), self.tokens + elapsed * self.refill_per_second)
        self.updated_at = now
        if self.tokens >= 1.0:
            self.tokens -= 1.0
            return True, 0.0
        retry_after = (1.0 - self.tokens) / self.refill_per_second
        return False, retry_after


# ── Registry in-process (module-level để test reset được) ────────────────────

_buckets: dict[tuple[str, str], TokenBucket] = {}
_lock = threading.Lock()


def reset_rate_limit_state() -> None:
    """Xóa toàn bộ bucket — dùng trong test để cách ly từng test case."""
    with _lock:
        _buckets.clear()


def _prune_locked(now: float) -> None:
    if len(_buckets) < _PRUNE_THRESHOLD:
        return
    stale = [k for k, b in _buckets.items() if now - b.updated_at > _PRUNE_IDLE_SECONDS]
    for key in stale:
        del _buckets[key]


def check_rate_limit(
    method: str, path: str, client_key: str, now: Optional[float] = None
) -> Optional[float]:
    """Kiểm tra 1 request. Trả None nếu cho qua, ngược lại retry_after (giây)."""
    if path in EXEMPT_PATHS or method == "OPTIONS":
        return None

    is_llm = method == "POST" and path.startswith(LLM_PATH_PREFIXES)
    scope = "llm" if is_llm else "default"
    limit = settings.rate_limit_llm_per_minute if is_llm else settings.rate_limit_per_minute
    if limit <= 0:  # cấu hình <=0 → tắt tầng này (an toàn khi vận hành sự cố)
        return None

    ts = now if now is not None else time.monotonic()
    with _lock:
        _prune_locked(ts)
        key = (scope, client_key)
        bucket = _buckets.get(key)
        if bucket is None or bucket.capacity != limit:
            bucket = TokenBucket(limit, limit / _SECONDS_PER_MINUTE, ts)
            _buckets[key] = bucket
        allowed, retry_after = bucket.try_acquire(ts)

    if allowed:
        return None
    return retry_after


# ── Rút uid từ Authorization (best-effort — KHÔNG verify chữ ký ở tầng này) ──


def _uid_from_token(token: str) -> Optional[str]:
    """demo:<uid>:<email>:<role> hoặc payload JWT (user_id/sub) → uid; hỏng → None."""
    if token.startswith("demo:"):
        parts = token.split(":")
        if len(parts) == 4 and parts[1]:
            return parts[1]
        return None

    segments = token.split(".")
    if len(segments) != 3:
        return None
    payload_b64 = segments[1] + "=" * (-len(segments[1]) % 4)
    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
    except (ValueError, binascii.Error):
        return None
    if not isinstance(payload, dict):
        return None
    uid = payload.get("user_id") or payload.get("sub") or payload.get("uid")
    if isinstance(uid, str) and uid:
        return uid
    return None


def client_key_for_request(request: Request) -> str:
    """Key gom nhóm: ``uid:<uid>`` khi Authorization parse được, ngược lại ``ip:<host>``."""
    authorization = request.headers.get("authorization") or ""
    if authorization.startswith("Bearer "):
        token = authorization.removeprefix("Bearer ").strip()
        uid = _uid_from_token(token) if token else None
        if uid:
            return f"uid:{uid}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Middleware 429 + Retry-After — đăng ký trong ``backend/main.py``."""

    async def dispatch(self, request: Request, call_next) -> Response:
        retry_after = check_rate_limit(
            request.method, request.url.path, client_key_for_request(request)
        )
        if retry_after is not None:
            seconds = max(_RETRY_AFTER_MIN_SECONDS, math.ceil(retry_after))
            logger.warning(
                "Rate limit 429: %s %s (key=%s, retry sau %ss)",
                request.method, request.url.path,
                client_key_for_request(request), seconds,
            )
            return JSONResponse(
                status_code=429,
                content={"detail": _LIMIT_MESSAGE_VI},
                headers={"Retry-After": str(seconds)},
            )
        return await call_next(request)
