"""Lesson projects API — thư viện giáo án riêng của từng giáo viên.

  POST   /lesson-projects        — lưu giáo án mới
  GET    /lesson-projects        — giáo án của chính mình
  GET    /lesson-projects/{id}   — mở một giáo án
  PATCH  /lesson-projects/{id}   — cập nhật
  DELETE /lesson-projects/{id}   — xoá

Giáo án là tài sản riêng: mọi endpoint đều lọc theo uid trong token, không nhận
`author_id` từ body. Trước đây `frontend/lesson/app.js` ghi thẳng Firestore;
rules đã đóng collection này nên toàn bộ trang mất chức năng lưu — đây là phần
backend thay thế.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.shared.auth import CurrentUser, require_role

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/lesson-projects", tags=["lesson-projects"])

_COLLECTION = "lesson_projects"
_UNAVAILABLE_VI = "Hệ thống chưa lưu/đọc được giáo án — thầy/cô thử lại sau ít phút nhé."


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _unavailable(action: str, exc: Exception) -> HTTPException:
    logger.error("lesson_projects %s failed: %s", action, exc)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE_VI)


class LessonProjectUpsert(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    # Nội dung giáo án do trang soạn thảo dựng — backend không diễn giải, chỉ giữ.
    payload: dict[str, Any] = Field(default_factory=dict)


class LessonProjectOut(BaseModel):
    id: str
    title: str
    payload: dict[str, Any] = Field(default_factory=dict)
    author_id: str
    created_at: str
    updated_at: str


class LessonProjectListResponse(BaseModel):
    projects: list[LessonProjectOut] = Field(default_factory=list)


def _ra_dict(doc_id: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc_id,
        "title": data.get("title", ""),
        "payload": data.get("payload") or {},
        "author_id": data.get("author_id", ""),
        "created_at": data.get("created_at", ""),
        "updated_at": data.get("updated_at", ""),
    }


def _cua_minh_hoac_loi(doc, uid: str) -> dict[str, Any]:
    """404 khi không tồn tại, 404 (KHÔNG phải 403) khi của người khác.

    Trả 403 sẽ xác nhận "id này có thật, chỉ là không phải của anh" — đủ để dò ra
    danh sách id giáo án của người khác. 404 thì không lộ gì.
    """
    if not doc.exists:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Không tìm thấy giáo án này.")
    data = doc.to_dict() or {}
    if data.get("author_id") != uid:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Không tìm thấy giáo án này.")
    return data


@router.post("", response_model=LessonProjectOut, status_code=201)
async def tao(
    body: LessonProjectUpsert,
    user: CurrentUser = Depends(require_role("teacher")),
) -> LessonProjectOut:
    def _lam() -> dict[str, Any]:
        db = _db()
        ref = db.collection(_COLLECTION).document()
        now = _now_iso()
        data = {
            # author_id lấy từ token — body không có field này, nên không ai lưu
            # giáo án đứng tên người khác được.
            "author_id": user.uid,
            "title": body.title.strip(),
            "payload": body.payload,
            "created_at": now,
            "updated_at": now,
        }
        ref.set(data)
        return _ra_dict(ref.id, data)

    try:
        return LessonProjectOut(**await asyncio.to_thread(_lam))
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("create", exc) from exc


@router.get("", response_model=LessonProjectListResponse)
async def danh_sach(
    user: CurrentUser = Depends(require_role("teacher")),
) -> LessonProjectListResponse:
    def _lam() -> list[dict[str, Any]]:
        docs = _db().collection(_COLLECTION).where("author_id", "==", user.uid).stream()
        return [_ra_dict(d.id, d.to_dict() or {}) for d in docs]

    try:
        return LessonProjectListResponse(
            projects=[LessonProjectOut(**p) for p in await asyncio.to_thread(_lam)]
        )
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("list", exc) from exc


@router.get("/{project_id}", response_model=LessonProjectOut)
async def mot_giao_an(
    project_id: str,
    user: CurrentUser = Depends(require_role("teacher")),
) -> LessonProjectOut:
    def _lam() -> dict[str, Any]:
        doc = _db().collection(_COLLECTION).document(project_id).get()
        return _ra_dict(project_id, _cua_minh_hoac_loi(doc, user.uid))

    try:
        return LessonProjectOut(**await asyncio.to_thread(_lam))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("get", exc) from exc


@router.patch("/{project_id}", response_model=LessonProjectOut)
async def cap_nhat(
    project_id: str,
    body: LessonProjectUpsert,
    user: CurrentUser = Depends(require_role("teacher")),
) -> LessonProjectOut:
    def _lam() -> dict[str, Any]:
        ref = _db().collection(_COLLECTION).document(project_id)
        cu = _cua_minh_hoac_loi(ref.get(), user.uid)
        moi = {"title": body.title.strip(), "payload": body.payload, "updated_at": _now_iso()}
        ref.update(moi)
        return _ra_dict(project_id, {**cu, **moi})

    try:
        return LessonProjectOut(**await asyncio.to_thread(_lam))
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("update", exc) from exc


@router.delete("/{project_id}", response_model=None, status_code=204)
async def xoa(
    project_id: str,
    user: CurrentUser = Depends(require_role("teacher")),
) -> None:
    def _lam() -> None:
        ref = _db().collection(_COLLECTION).document(project_id)
        _cua_minh_hoac_loi(ref.get(), user.uid)
        ref.delete()

    try:
        await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("delete", exc) from exc
