"""Single Firebase Admin SDK initialisation — emulator-aware.

All backend modules import `get_db()` (Firestore) or `ensure_firebase_app()`
(Auth APIs) from here — never initialise firebase_admin themselves, as calling
`firebase_admin.initialize_app()` twice raises an error.

Emulator support (specs/p0-nen — local-first):
    When `FIRESTORE_EMULATOR_HOST` and/or `FIREBASE_AUTH_EMULATOR_HOST` are set
    (as `firebase emulators:start` does), the Admin SDK is initialised WITHOUT
    credentials; project id comes from `FIREBASE_PROJECT_ID` (default
    `restem-local`). Legacy `FIREBASE_USE_EMULATOR=true` +
    `FIREBASE_EMULATOR_HOST` still work and are mapped to the same behaviour.

Errors are never swallowed here: initialisation problems raise so the caller
sees a clear failure instead of silently writing to the wrong project.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_db: Optional[object] = None  # google.cloud.firestore.Client

# Env keys that, when present (even as ""), force the Google client onto the
# emulator channel. Blank values produce `dns:///` and break production calls.
_EMULATOR_HOST_ENV_KEYS = (
    "FIRESTORE_EMULATOR_HOST",
    "FIREBASE_AUTH_EMULATOR_HOST",
    "FIREBASE_EMULATOR_HOST",
)


def _strip_blank_emulator_hosts() -> None:
    """Remove blank emulator host env vars so real Firestore can resolve.

    Docker Compose / dotenv often inject ``KEY=`` (empty). ``os.getenv`` then
    returns ``""``, our ``use_emulator`` flag stays false, but google-cloud
    firestore still sees the key in ``os.environ`` and targets an empty URI.
    """
    for key in _EMULATOR_HOST_ENV_KEYS:
        if key in os.environ and not str(os.environ.get(key) or "").strip():
            os.environ.pop(key, None)


def _emulator_credentials() -> object:
    """Credential ẩn danh cho emulator (sửa tích hợp P1 — cùng cách với
    ``db/seed/emulator_seed.py:EmulatorCredentials``).

    firebase_admin không có credential → dùng ApplicationDefault, và
    ``firestore.client()`` gọi ``google.auth.default()`` (ADC) KỂ CẢ khi
    FIRESTORE_EMULATOR_HOST đã set → DefaultCredentialsError trên máy dev
    (google-cloud-firestore chỉ tự dùng AnonymousCredentials khi credentials
    is None — firebase_admin luôn truyền credential của app). Trả
    AnonymousCredentials để client nối thẳng emulator, không cần ADC.
    """
    import google.auth.credentials  # type: ignore[import]
    from firebase_admin import credentials  # type: ignore[import]

    class _AnonymousEmulatorCredentials(credentials.Base):
        def get_credential(self) -> object:
            return google.auth.credentials.AnonymousCredentials()

    return _AnonymousEmulatorCredentials()


def _load_credentials(sa_json: str) -> Optional[object]:
    """Build a Certificate credential from env value (JSON string or file path).

    Fail-fast when the env value is set but unusable. Silent ADC fallback here
    previously masked missing bind-mounts / trashed Downloads paths, so Docker
    looked "healthy" while every Firestore call failed against the wrong project.
    """
    sa_json = (sa_json or "").strip()
    if not sa_json:
        return None

    from firebase_admin import credentials  # type: ignore[import]

    if sa_json.startswith("{"):
        try:
            payload = json.loads(sa_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                "FIREBASE_SERVICE_ACCOUNT_JSON looks like JSON but failed to parse"
            ) from exc
        return credentials.Certificate(payload)
    if os.path.isfile(sa_json):
        return credentials.Certificate(sa_json)
    raise RuntimeError(
        "FIREBASE_SERVICE_ACCOUNT_JSON is set but is neither valid JSON nor an "
        f"existing file path: {sa_json!r}. Fix the path (or clear the env var to "
        "use Application Default Credentials / the emulator)."
    )


def ensure_firebase_app() -> object:
    """Initialise (once) and return the default firebase_admin App.

    Emulator mode → no credentials, projectId from settings.
    Production → service-account JSON or Application Default Credentials.

    Raises RuntimeError when firebase-admin is not installed; propagates any
    initialisation error (fail-fast, no silent fallback).
    """
    try:
        import firebase_admin  # type: ignore[import]
    except ImportError as exc:
        raise RuntimeError(
            "firebase-admin package not installed — run: pip install firebase-admin"
        ) from exc

    if firebase_admin._apps:  # type: ignore[attr-defined]
        return firebase_admin.get_app()

    from backend.shared.config import settings

    # Always scrub blank emulator hosts before any Admin/Firestore client init.
    # Safe when emulator hosts are intentionally set to non-empty values.
    _strip_blank_emulator_hosts()

    if settings.use_emulator:
        # Legacy flag without explicit host env → export it so the Firestore
        # client (which reads FIRESTORE_EMULATOR_HOST) targets the emulator.
        if settings.firebase_use_emulator and not os.getenv("FIRESTORE_EMULATOR_HOST"):
            os.environ["FIRESTORE_EMULATOR_HOST"] = settings.firebase_emulator_host
        logger.info(
            "🔧 Firebase emulator mode — firestore=%s auth=%s project=%s (no credentials)",
            os.getenv("FIRESTORE_EMULATOR_HOST", ""),
            os.getenv("FIREBASE_AUTH_EMULATOR_HOST", ""),
            settings.firebase_project_id,
        )
        return firebase_admin.initialize_app(
            credential=_emulator_credentials(),
            options={"projectId": settings.firebase_project_id},
        )

    cred = _load_credentials(settings.firebase_service_account_json)
    if cred:
        return firebase_admin.initialize_app(
            cred, {"projectId": settings.firebase_project_id}
        )
    # Application Default Credentials (e.g. Cloud Run, gcloud auth)
    return firebase_admin.initialize_app(
        options={"projectId": settings.firebase_project_id}
    )


def get_db() -> object:
    """Return (or lazily initialise) the Firestore client.

    When DEMO_MODE=true, returns an in-memory DemoFirestore seeded from
    frontend/demo/demo-data.json (no cloud credentials required).

    Raises on initialisation failure — callers must not receive a half-broken
    client (fail-fast per SPEC P0).
    """
    global _db
    if _db is not None:
        return _db

    from backend.shared.config import settings

    if settings.demo_mode:
        from backend.shared.demo_firestore import get_demo_db

        _db = get_demo_db()
        logger.info("✅ DemoFirestore initialised (DEMO_MODE=true, in-memory seed)")
        return _db

    ensure_firebase_app()

    from firebase_admin import firestore  # type: ignore[import]

    _db = firestore.client()
    logger.info(
        "✅ Firestore client initialised (project: %s%s)",
        settings.firebase_project_id,
        ", emulator" if settings.use_emulator else "",
    )
    return _db


def chay_giao_dich(db, fn):
    """Chạy `fn(tx)` trong giao dịch, dùng được với cả Firestore thật lẫn demo.

    `@firestore.transactional` của Admin SDK đòi đúng kiểu Transaction thật, nên
    ở DEMO_MODE nó nổ. Kho demo là in-memory một tiến trình và đã có lock, nên
    chạy thẳng `fn` với transaction giả là tương đương về mặt hành vi.

    Tách ra đây để hai chỗ dùng (cấp mã lớp, cộng XP) không phải mỗi nơi tự đoán
    đang chạy ở chế độ nào.
    """
    tx = db.transaction()

    # Nhận diện theo KIỂU THẬT, không theo tên lớp: tên lớp thì bản demo, bản
    # fake trong test và bản thật đều phải cùng đoán đúng một chuỗi, và ai thêm
    # một bản giả mới là im lặng rơi vào nhánh sai.
    try:
        from google.cloud.firestore_v1.transaction import Transaction as _RealTx
    except Exception:  # noqa: BLE001 — không có SDK thật thì chắc chắn là demo
        return fn(tx)

    if not isinstance(tx, _RealTx):
        return fn(tx)

    from firebase_admin import firestore

    return firestore.transactional(fn)(tx)
