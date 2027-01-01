"""Router /api/v1/stem — STEM thực hành P5 (spec P5 §API).

| Endpoint                          | Vai                       |
|-----------------------------------|---------------------------|
| POST /detect                      | mọi vai đăng nhập         |
| POST /projects/match              | mọi vai đăng nhập         |
| GET  /projects/{id}               | mọi vai đăng nhập         |
| POST /submissions                 | student                   |
| GET  /submissions/mine            | student                   |
| GET  /submissions/pending         | teacher/admin             |
| POST /submissions/{id}/decision   | teacher/admin             |
| GET  /feed                        | mọi vai đăng nhập         |

Bất biến §10b: /detect xóa ảnh tmp sau xử lý; /submissions blur mặt TRƯỚC khi
lưu/gửi Gemini. Server-ghi: XP/status/log chỉ backend ghi; client không cầm
answer key (STEM không có key). ``/media/stem/{filename}`` do media router phục vụ.
"""
from __future__ import annotations

import logging

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)

from backend.detection.schemas import DetectResponse
from backend.shared import firestore_client
from backend.shared.auth import CurrentUser, get_current_user, require_role
from backend.stem import schemas, service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/stem", tags=["stem"])

_student_only = require_role("student")
_teacher_only = require_role("teacher")

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp"}


def _validate_image(file: UploadFile) -> None:
    if file.content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Định dạng '{file.content_type}' chưa hỗ trợ — dùng JPEG/PNG/WebP.",
        )


# ── POST /detect (gọi lại detection + xóa ảnh tmp) ───────────────────────────


@router.post("/detect", response_model=DetectResponse,
             summary="Nhận diện vật liệu tái chế (ảnh tmp xóa sau xử lý)")
async def stem_detect(
    file: UploadFile = File(...),
    run_safety_check: bool = Form(True),
    user: CurrentUser = Depends(get_current_user),
) -> DetectResponse:
    _validate_image(file)
    try:
        image_bytes = await file.read()
    except Exception as exc:
        logger.error("Đọc ảnh detect lỗi: %s", exc)
        raise HTTPException(status_code=400, detail="Không đọc được ảnh tải lên")

    try:
        return await service.run_detect_with_cleanup(
            image_bytes=image_bytes,
            filename=file.filename or "upload.jpg",
            content_type=file.content_type or "image/jpeg",
            run_safety_check=run_safety_check,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.error("Detect runtime error: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Backend detect ngoài trả {exc.response.status_code}",
        ) from exc
    except httpx.RequestError as exc:
        logger.error("Detect connection error: %s", exc)
        raise HTTPException(status_code=503, detail="Backend detect ngoài không truy cập được")
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Lỗi detect không lường trước: %s", exc)
        raise HTTPException(status_code=500, detail="Lỗi máy chủ khi nhận diện")


# ── POST /projects/match ─────────────────────────────────────────────────────


@router.post("/projects/match", response_model=schemas.ProjectMatchResponse)
async def match_projects(
    body: schemas.ProjectMatchRequest,
    user: CurrentUser = Depends(get_current_user),
) -> schemas.ProjectMatchResponse:
    """Chấm dự án 50/30/20 + CHẶN theo concept_tags bài đang học (content_gap fallback)."""
    db = firestore_client.get_db()
    materials = [m.model_dump() for m in body.materials]
    result = service.match_projects(
        db, student_uid=user.uid, materials=materials, lesson_id=body.lesson_id
    )
    return schemas.ProjectMatchResponse(**result)


# ── GET /projects/{id} ───────────────────────────────────────────────────────


@router.get("/projects/{project_id}")
async def get_project_detail(
    project_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> dict:
    """Hướng dẫn từng bước + cảnh báo an toàn của một dự án."""
    from backend.stem import projects as projects_mod

    db = firestore_client.get_db()
    project = projects_mod.get_project(db, project_id)
    if not project:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy dự án: {project_id}",
        )
    return {
        "project": project,
        "safety_warnings": projects_mod.project_safety_warnings(project),
    }


# ── POST /submissions ────────────────────────────────────────────────────────


@router.post("/submissions", response_model=schemas.SubmissionCreateResponse)
async def create_submission(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    project_id: str = Form(...),
    lesson_id: str = Form(...),
    user: CurrentUser = Depends(_student_only),
) -> schemas.SubmissionCreateResponse:
    """Nộp ảnh sản phẩm: blur mặt → lưu → XP +15 → khen NGAY; vision chạy nền."""
    _validate_image(file)
    try:
        image_bytes = await file.read()
    except Exception as exc:
        logger.error("Đọc ảnh sản phẩm lỗi: %s", exc)
        raise HTTPException(status_code=400, detail="Không đọc được ảnh tải lên")
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Ảnh rỗng")

    result = await service.create_submission(
        db=firestore_client.get_db(),
        student_uid=user.uid,
        project_id=project_id,
        lesson_id=lesson_id,
        image_bytes=image_bytes,
        filename=file.filename or "product.jpg",
        schedule_vision=background_tasks.add_task,
    )
    return schemas.SubmissionCreateResponse(**result)


# ── GET /submissions/mine ────────────────────────────────────────────────────


@router.get("/submissions/mine", response_model=schemas.MineListResponse)
async def list_mine(
    user: CurrentUser = Depends(_student_only),
) -> schemas.MineListResponse:
    """Bài nộp của em — KHÔNG kèm nhận xét Gemini khi còn chờ duyệt."""
    db = firestore_client.get_db()
    return schemas.MineListResponse(**service.list_mine(db, user.uid))


# ── GET /submissions/pending ─────────────────────────────────────────────────


@router.get("/submissions/pending", response_model=schemas.PendingListResponse)
async def list_pending(
    user: CurrentUser = Depends(_teacher_only),
) -> schemas.PendingListResponse:
    """Bài chờ duyệt — CÓ nhận xét Gemini để GV sửa/duyệt (chỉ teacher/admin)."""
    db = firestore_client.get_db()
    return schemas.PendingListResponse(**service.list_pending(db))


# ── POST /submissions/{id}/decision ──────────────────────────────────────────


@router.post("/submissions/{submission_id}/decision",
             response_model=schemas.DecisionResponse)
async def decide_submission(
    submission_id: str,
    body: schemas.DecisionRequest,
    user: CurrentUser = Depends(_teacher_only),
) -> schemas.DecisionResponse:
    """GV duyệt 1 chạm → approved + lên feed lớp + em thấy nhận xét."""
    db = firestore_client.get_db()
    result = service.decide(
        db, submission_id=submission_id, teacher_uid=user.uid,
        action=body.action, feedback_vi_sua=body.feedback_vi_sua,
        vdc_pass=body.vdc_pass, vdc_feedback_vi_sua=body.vdc_feedback_vi_sua,
    )
    return schemas.DecisionResponse(**result)


# ── GET /feed ────────────────────────────────────────────────────────────────


@router.get("/feed", response_model=schemas.FeedResponse)
async def get_feed(
    user: CurrentUser = Depends(get_current_user),
) -> schemas.FeedResponse:
    """Feed 'Lớp mình' — bài STEM đã duyệt (mọi vai đăng nhập xem được)."""
    db = firestore_client.get_db()
    return schemas.FeedResponse(**service.feed(db))
