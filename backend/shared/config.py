"""Centralised settings loaded once from environment variables.

All secrets live exclusively in environment variables — never in source code.
Downstream modules import `settings` from here; do not call os.getenv elsewhere.

Gemini / ImgBB key rotation:
  Prefer comma-separated pools:
    GEMINI_API_KEYS=key1,key2,key3
    IMGBB_API_KEYS=key1,key2
  Single-key fallbacks still work:
    GEMINI_API_KEY=key1
    IMGBB_API_KEY=key1
  If both forms are set, keys are merged (deduped, order preserved) so an old
  single-key env keeps working alongside a new pool.
"""
import os
from functools import lru_cache
from typing import Literal


# Load a repo-root `.env` for local development so any entrypoint (uvicorn,
# pytest, scripts) sees the same values. No-op in production, where env vars are
# injected directly. Guarded so a missing python-dotenv never breaks boot.
try:  # pragma: no cover - trivial import guard
    from dotenv import load_dotenv

    load_dotenv()
except Exception:
    pass


def _parse_key_pool(*raw_values: str) -> list[str]:
    """Merge comma-separated / single key env values into an ordered unique list."""
    seen: set[str] = set()
    out: list[str] = []
    for raw in raw_values:
        if not raw:
            continue
        for part in raw.replace("\n", ",").split(","):
            key = part.strip()
            if not key or key in seen:
                continue
            seen.add(key)
            out.append(key)
    return out


class Settings:
    # Google Gemini — ordered key pool for rotation (see gemini_client.py)
    gemini_api_keys: list[str]
    # Back-compat alias: first key in the pool (empty string when pool empty)
    gemini_api_key: str = ""
    # Default must stay a model new API keys can actually reach — gemma-3-* is
    # no longer served to keys created after 07/2026 (see .env.example).
    gemini_model_name: str = "gemini-3.1-flash-lite"

    # ImgBB — ordered key pool (backend proxy / future uploads)
    imgbb_api_keys: list[str]
    imgbb_api_key: str = ""

    # Firebase / Firestore
    firebase_project_id: str = "your-project-id"
    # Path to a service-account JSON file, OR the JSON content as a string.
    # Leave empty to use Application Default Credentials (e.g. on GCP / Cloud Run).
    firebase_service_account_json: str = ""
    # When True, the Firestore client points at the local emulator instead of production.
    # (Legacy flag — emulator is auto-detected from FIRESTORE_EMULATOR_HOST /
    # FIREBASE_AUTH_EMULATOR_HOST; see `use_emulator` below.)
    firebase_use_emulator: bool = False
    firebase_emulator_host: str = "localhost:8080"
    # Emulator hosts as exported by `firebase emulators:start` (empty = not set).
    firestore_emulator_host: str = ""
    firebase_auth_emulator_host: str = ""
    # Derived: any emulator env present → Admin SDK initialises WITHOUT credentials.
    use_emulator: bool = False
    # Local demo: in-memory Firestore + demo Bearer tokens (no cloud credentials).
    demo_mode: bool = False

    # Detection backend: "local" (YOLO, Phase 7) or "hosted" (Hugging Face Space)
    detection_backend: Literal["local", "hosted"] = "local"
    # URL of the hosted detection service (only used when detection_backend == "hosted")
    detection_hosted_url: str = ""

    # CORS — comma-separated list of allowed origins for the frontend dev server
    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000", "http://127.0.0.1:5500"]

    # Gemini retry / circuit-breaker parameters (match defaults in gemini_client.py)
    gemini_max_retries: int = 3
    gemini_retry_delay: float = 1.0

    # Rate limit (shared/ratelimit.py): request/phút cho mỗi uid (hoặc IP khi
    # chưa parse được Authorization). Ngưỡng LLM áp cho POST vào các path
    # generate/detect đắt tài nguyên. <=0 → tắt tầng tương ứng.
    rate_limit_per_minute: int = 120
    rate_limit_llm_per_minute: int = 10

    # Thư mục media đã render (video mp4...) — workers đọc qua settings,
    # KHÔNG os.getenv trực tiếp (env MEDIA_DIR, mặc định ./media)
    media_dir: str = "./media"

    def __init__(self) -> None:
        self.gemini_api_keys = _parse_key_pool(
            os.getenv("GEMINI_API_KEYS", ""),
            os.getenv("GEMINI_API_KEY", ""),
        )
        self.gemini_api_key = self.gemini_api_keys[0] if self.gemini_api_keys else ""
        self.gemini_model_name = (
            os.getenv("GEMINI_MODEL_NAME", "").strip() or "gemini-3.1-flash-lite"
        )

        self.imgbb_api_keys = _parse_key_pool(
            os.getenv("IMGBB_API_KEYS", ""),
            os.getenv("IMGBB_API_KEY", ""),
        )
        self.imgbb_api_key = self.imgbb_api_keys[0] if self.imgbb_api_keys else ""

        self.firebase_project_id = os.getenv("FIREBASE_PROJECT_ID", "your-project-id").strip()
        self.firebase_service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON", "").strip()
        self.firebase_use_emulator = os.getenv("FIREBASE_USE_EMULATOR", "false").lower() == "true"
        self.firebase_emulator_host = os.getenv("FIREBASE_EMULATOR_HOST", "localhost:8080").strip()
        self.firestore_emulator_host = os.getenv("FIRESTORE_EMULATOR_HOST", "").strip()
        self.firebase_auth_emulator_host = os.getenv("FIREBASE_AUTH_EMULATOR_HOST", "").strip()
        self.use_emulator = bool(
            self.firestore_emulator_host
            or self.firebase_auth_emulator_host
            or self.firebase_use_emulator
        )
        self.demo_mode = os.getenv("DEMO_MODE", "false").lower() in ("1", "true", "yes")

        raw_backend = os.getenv("DETECTION_BACKEND", "local").strip().lower()
        self.detection_backend = raw_backend if raw_backend in ("local", "hosted") else "local"  # type: ignore[assignment]
        self.detection_hosted_url = os.getenv("DETECTION_HOSTED_URL", "").strip()

        raw_origins = os.getenv("CORS_ORIGINS", "")
        if raw_origins.strip():
            self.cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
        else:
            # Always allow the documented static frontend ports in local/demo use.
            for origin in (
                "http://localhost:5500",
                "http://127.0.0.1:5500",
                "http://localhost:5173",
                "http://localhost:3000",
            ):
                if origin not in self.cors_origins:
                    self.cors_origins.append(origin)

        self.gemini_max_retries = int(os.getenv("GEMINI_MAX_RETRIES", "3"))
        self.gemini_retry_delay = float(os.getenv("GEMINI_RETRY_DELAY", "1.0"))

        self.rate_limit_per_minute = int(os.getenv("RATE_LIMIT_PER_MINUTE", "120"))
        self.rate_limit_llm_per_minute = int(os.getenv("RATE_LIMIT_LLM_PER_MINUTE", "10"))

        self.media_dir = os.getenv("MEDIA_DIR", "./media").strip() or "./media"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the singleton Settings instance (cached after first call)."""
    return Settings()


# Module-level convenience alias — import `settings` directly in most modules.
settings = get_settings()
