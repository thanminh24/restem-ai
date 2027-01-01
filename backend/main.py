"""FastAPI application factory for the ReSTEM AI backend.

One process, one deployable, routers split by feature-domain folder.
Downstream phases add their domain implementation and register one router here.

Boot command (from repo root):
    uvicorn backend.main:app --reload --port 8000
"""
from __future__ import annotations

import contextlib
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.shared.config import Settings, settings
from backend.shared.ratelimit import RateLimitMiddleware

# Domain stub routers (filled by downstream phases — not deleted here)
from backend.admin.router import router as admin_router
from backend.detection.router import router as detection_router
from backend.curriculum_core.router import router as curriculum_router
from backend.curriculum_stem.router import router as curriculum_stem_router
from backend.curriculum_code.router import router as curriculum_code_router
from backend.diagnostics.router import router as diagnostics_router
from backend.grading.router import router as grading_router
from backend.progress.router import router as progress_router
from backend.users.router import router as users_router
from backend.ai.router import router as ai_router
from backend.classes.router import router as classes_router
from backend.lesson_projects.router import router as lesson_projects_router
from backend.content.router import router as content_router
from backend.reco.router import router as reco_router
from backend.learn.router import router as learn_router
from backend.stem.router import router as stem_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

APP_VERSION = "0.1.0"


def ensure_demo_mode_safe(cfg: Settings | None = None) -> None:
    """Chốt an toàn khởi động: DEMO_MODE không được bật cùng service account thật.

    DEMO_MODE dùng DemoFirestore in-memory + demo Bearer token (không verify chữ
    ký) — nếu process đồng thời cầm FIREBASE_SERVICE_ACCOUNT_JSON thật thì một
    nhánh code bất kỳ chạm Admin SDK sẽ ghi vào PROJECT PRODUCTION với xác thực
    demo. Fail-fast tại startup thay vì để rủi ro sống ngầm.

    Raises:
        RuntimeError: khi ``demo_mode=True`` và ``firebase_service_account_json``
            có giá trị không rỗng.
    """
    cfg = cfg if cfg is not None else settings
    if cfg.demo_mode and str(cfg.firebase_service_account_json or "").strip():
        raise RuntimeError(
            "DEMO_MODE không được bật cùng service account thật "
            "(FIREBASE_SERVICE_ACCOUNT_JSON) — tắt DEMO_MODE hoặc gỡ "
            "FIREBASE_SERVICE_ACCOUNT_JSON rồi khởi động lại."
        )


@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI):
    """Startup checks — chạy TRƯỚC khi app nhận request (worker P1 bọc thêm ngoài)."""
    ensure_demo_mode_safe(settings)

    # Model đang chạy thật — log ra để khỏi phải đoán biến env đã vào chưa.
    logger.info("🤖 Gemini model: %s", settings.gemini_model_name)

    # Worker sinh giáo trình: chạy tuần tự từng job để không đốt hết key pool
    # khi nhiều giáo viên bấm generate cùng lúc.
    from backend.curriculum_core.pipeline import run_job
    from backend.curriculum_core.queue import get_queue, reset_queue

    queue = get_queue()
    queue.start(run_job)
    try:
        yield
    finally:
        await queue.stop()
        # A stopped asyncio.Queue remains bound to its original event loop.
        # Recreate the process singleton for a later lifespan (test servers,
        # in-process reloaders) instead of reusing a dead loop-bound queue.
        reset_queue()


def create_app() -> FastAPI:
    """App factory — returns the configured FastAPI application."""
    app = FastAPI(
        title="ReSTEM AI Backend",
        description=(
            "Modular monolith backend for the ReSTEM AI platform. "
            "One FastAPI process; routers split by feature-domain folder."
        ),
        version=APP_VERSION,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=_lifespan,
    )

    # Rate limit token-bucket theo uid/IP (429 + Retry-After) — thêm TRƯỚC CORS
    # để CORSMiddleware là lớp ngoài cùng, gắn được header CORS lên cả 429.
    app.add_middleware(RateLimitMiddleware)

    # CORS — frontend dev server origins; production origins added via CORS_ORIGINS env var
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── Health check ────────────────────────────────────────────────────────
    @app.get("/health", tags=["infra"])
    async def health() -> dict:
        """Liveness probe — returns 200 when the app is running.

        Payload TỐI GIẢN có chủ đích: KHÔNG lộ cấu hình nội bộ (demo_mode,
        model, project id...) ra endpoint công khai không cần auth.
        """
        return {"status": "ok", "version": APP_VERSION}

    # ── Domain routers ───────────────────────────────────────────────────────
    # Each downstream phase fills its own router; registration stays here.
    app.include_router(admin_router, prefix="/api/v1")
    app.include_router(detection_router, prefix="/api/v1")
    app.include_router(curriculum_router, prefix="/api/v1")
    app.include_router(curriculum_stem_router, prefix="/api/v1")
    app.include_router(curriculum_code_router, prefix="/api/v1")
    app.include_router(diagnostics_router, prefix="/api/v1")
    app.include_router(grading_router, prefix="/api/v1")
    app.include_router(progress_router, prefix="/api/v1")
    # Hồ sơ người dùng: client không còn quyền ghi `users` (rules DENY), nên
    # bước đăng ký phải đi qua backend. Chung cho Google lẫn email/mật khẩu.
    app.include_router(users_router, prefix="/api/v1")
    # Proxy Gemini: gom lời gọi có API key về server để key không nằm trong
    # bundle của trình duyệt nữa (frontend/lesson/app.js trước đây gọi thẳng).
    app.include_router(ai_router, prefix="/api/v1")
    # Lớp học + giáo án: rules đóng client, backend là người ghi. Mã lớp cần
    # transaction để duy nhất; giáo án là tài sản riêng lọc theo uid trong token.
    app.include_router(classes_router, prefix="/api/v1")
    app.include_router(lesson_projects_router, prefix="/api/v1")
    app.include_router(content_router, prefix="/api/v1")

    # ── P2: engine cá nhân hóa (workstream A) + placement (workstream B) ─────
    app.include_router(reco_router, prefix="/api/v1")

    # ── P3: learning flow — Hôm nay của em + quiz rẽ nhánh + XP/streak ───────
    app.include_router(learn_router, prefix="/api/v1")

    # ── P5: STEM thực hành — YOLO detect + chấm dự án 50/30/20 + feed lớp ────
    app.include_router(stem_router, prefix="/api/v1")
    # Placement do workstream B sở hữu — mount theo hợp đồng dưới /reco;
    # import phòng thủ: B chưa xong thì log cảnh báo RÕ RÀNG, không nuốt lặng.
    try:
        from backend.reco.placement_router import router as placement_router
    except ImportError as exc:
        logger.warning(
            "⚠️ Placement router CHƯA sẵn sàng (backend.reco.placement_router: %s) "
            "— /api/v1/reco/placement/* tắt trong phiên này.",
            exc,
        )
    else:
        app.include_router(placement_router, prefix="/api/v1/reco")

    # Media upload/serving stays available, but the legacy video-render worker
    # is intentionally not installed. Video production is outside this
    # submission scope, and an always-on queue poll would consume Firestore
    # reads even when no render job exists.
    media_router = None
    try:
        from backend.workers.media_router import router as media_router  # type: ignore[no-redef]
    except ImportError:
        try:
            from backend.workers.video_render import media_router  # type: ignore[no-redef]
        except ImportError as exc:
            logger.warning(
                "⚠️ Media router CHƯA sẵn sàng (backend.workers: %s) — "
                "GET /api/v1/media/videos/{item_id} tắt trong phiên này.",
                exc,
            )
    if media_router is not None:
        app.include_router(media_router, prefix="/api/v1")

    logger.info("✅ ReSTEM AI backend app created — visit /docs for API reference.")
    return app


app = create_app()
