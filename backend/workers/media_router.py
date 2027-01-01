"""Router phục vụ media đã render — GET /api/v1/media/videos/{item_id}.

Hợp đồng (specs/p1-content-factory/spec.md — workstream B "Serve file"):
mọi vai ĐÃ đăng nhập xem được video của item ``published``; bản nháp
(draft/in_review) chỉ content/reviewer/admin. Học sinh không bao giờ biết
sự tồn tại của bản nháp → trả 404 thay vì 403 (không lộ thông tin).

Ghi chú tích hợp P1: file này được tạo ở bước verify toàn phase — main.py
(workstream A) đã import ``backend.workers.media_router`` nhưng workstream B
chưa kịp tạo; đây là mảnh ghép còn thiếu, nằm đúng vùng B (`backend/workers/**`).
"""
from __future__ import annotations

import asyncio
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from backend.shared.auth import CurrentUser, get_current_user
from backend.shared.imgbb_client import get_imgbb_client

# Vai được xem bản chưa published (khớp _STAFF_ROLES của content router)
_STAFF_ROLES = frozenset({"content", "reviewer", "admin"})

_NOT_FOUND_VI = "Không tìm thấy video cho nội dung này."

router = APIRouter(prefix="/media", tags=["media"])

_IMGBB_ALLOWED_CONTENT_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif"}
)
_IMGBB_MAX_IMAGE_BYTES = 5 * 1024 * 1024


@router.post("/imgbb-upload")
async def upload_to_imgbb(
    image: UploadFile = File(..., description="JPEG, PNG, WebP, or GIF image to host"),
    _: CurrentUser = Depends(get_current_user),
) -> dict[str, str]:
    """Proxy an authenticated image upload to ImgBB without exposing its key."""
    if image.content_type not in _IMGBB_ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Chỉ hỗ trợ ảnh JPEG, PNG, WebP hoặc GIF.",
        )

    image_bytes = await image.read()
    if not image_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ảnh tải lên đang trống.",
        )
    if len(image_bytes) > _IMGBB_MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ảnh quá lớn; dung lượng tối đa là 5MB.",
        )

    client = get_imgbb_client()
    if not client.available:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dịch vụ tải ảnh chưa được cấu hình.",
        )

    hosted_url = await client.upload(image_bytes, image.filename or "upload.jpg")
    if not hosted_url:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Dịch vụ tải ảnh tạm thời không phản hồi; em thử lại sau nhé.",
        )
    return {"url": hosted_url}


async def _get_content_item(item_id: str) -> Optional[dict[str, Any]]:
    """Đọc content_items/{item_id} qua Admin SDK (thread pool — SDK sync)."""
    from backend.shared.firestore_client import get_db

    def _get() -> Optional[dict[str, Any]]:
        snap = get_db().collection("content_items").document(item_id).get()
        if not snap.exists:
            return None
        return snap.to_dict() or {}

    return await asyncio.to_thread(_get)


@router.get("/videos/{item_id}")
async def get_item_video(
    item_id: str,
    user: CurrentUser = Depends(get_current_user),
) -> FileResponse:
    """Trả file mp4 đã render của một content item (video nháp ⑤c′)."""
    item = await _get_content_item(item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_VI)

    if user.role not in _STAFF_ROLES and item.get("status") != "published":
        # Học sinh/giáo viên: bản nháp coi như không tồn tại (bất biến I2)
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND_VI)

    # Import lazily: the upload proxy does not require optional video-render
    # dependencies (edge-tts/ffmpeg) to be installed.
    from backend.workers.video_render import _media_videos_dir

    video_path = _media_videos_dir() / f"{item_id}.mp4"
    if not video_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Video chưa render xong — thử lại sau ít phút.",
        )

    return FileResponse(video_path, media_type="video/mp4", filename=f"{item_id}.mp4")


# Vai được xem ảnh sản phẩm STEM của bất kỳ em nào (GV/admin duyệt bài).
_STEM_STAFF_ROLES = frozenset({"teacher", "admin"})

_STEM_MEDIA_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

_STEM_NOT_FOUND_VI = "Không tìm thấy ảnh sản phẩm này."


@router.get("/stem/{filename}")
async def get_stem_media(
    filename: str,
    user: CurrentUser = Depends(get_current_user),
) -> FileResponse:
    """Ảnh sản phẩm STEM (đã blur mặt) — chính chủ / teacher / admin, và mọi vai
    đăng nhập với bài ĐÃ DUYỆT (đang trên feed lớp) — bất biến §10b.

    Bài còn ``pending_review`` chỉ chính chủ + teacher/admin thấy; bài đã duyệt
    (lên "Lớp mình") thì cả lớp xem được ảnh đã làm mờ mặt. Không đủ quyền / không
    tồn tại → 404 (không lộ thông tin).
    """
    import os

    from backend.stem import constants as stem_const
    from backend.stem import service as stem_service
    from backend.stem.paths import safe_basename, stem_media_dir

    try:
        base = safe_basename(filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    is_staff = user.role in _STEM_STAFF_ROLES
    if not is_staff:
        sub = await asyncio.to_thread(stem_service.find_submission_by_photo, _db_or_none(), base)
        is_owner = bool(sub) and sub.get("student_uid") == user.uid
        is_on_feed = bool(sub) and sub.get("status") == stem_const.STATUS_APPROVED
        if not (is_owner or is_on_feed):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_STEM_NOT_FOUND_VI)

    file_path = stem_media_dir() / base
    if not file_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_STEM_NOT_FOUND_VI)

    ext = os.path.splitext(base)[1].lower()
    return FileResponse(
        file_path, media_type=_STEM_MEDIA_TYPES.get(ext, "application/octet-stream"),
        filename=base,
    )


def _db_or_none() -> Any:
    """Firestore client cho kiểm quyền media (đọc stem_submissions)."""
    from backend.shared.firestore_client import get_db

    return get_db()
