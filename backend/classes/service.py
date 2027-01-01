"""Lớp học — backend là người ghi duy nhất.

Vì sao không để client ghi thẳng như trước: mã lớp phải DUY NHẤT. Sinh mã rồi
kiểm "đã ai dùng chưa" ở client thì hai giáo viên bấm cùng lúc sẽ nhận cùng một
mã, và học sinh gõ mã đó vào lớp nhầm. Chỉ transaction phía server mới chốt được
chuyện đó. Máy trạng thái xin-vào/duyệt cũng vậy: viết bằng rules thì không diễn
đạt nổi, viết ở server thì test được.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, status

from backend.classes.schemas import CLASS_CODE_ALPHABET, CLASS_CODE_LENGTH
from backend.shared.firestore_client import chay_giao_dich

logger = logging.getLogger(__name__)

_CLASSES = "classes"
_CODES = "classCodes"

_UNAVAILABLE_VI = "Hệ thống chưa xử lý được lớp học — thầy/cô thử lại sau ít phút nhé."

# Số lần thử sinh mã trước khi chịu thua. Không gian mã là 32^6 ≈ 1 tỉ, nên đụng
# liên tiếp 8 lần gần như chắc chắn là hỏng ở chỗ khác chứ không phải xui.
_MAX_CODE_ATTEMPTS = 8


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _unavailable(action: str, exc: Exception) -> HTTPException:
    logger.error("classes %s failed: %s", action, exc)
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE_VI)


def _sinh_ma() -> str:
    """Mã lớp ngẫu nhiên. Dùng `secrets` chứ không `random`.

    Mã lớp là thứ quyết định ai vào được lớp nào; mã đoán được nghĩa là người lạ
    tự xin vào lớp người khác.
    """
    return "".join(secrets.choice(CLASS_CODE_ALPHABET) for _ in range(CLASS_CODE_LENGTH))


def _lop_ra_dict(doc_id: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc_id,
        "name": data.get("name", ""),
        "code": data.get("code", ""),
        "owner_id": data.get("owner_id") or data.get("ownerId", ""),
        "owner_name": data.get("owner_name") or data.get("ownerName", "") or "",
        "created_at": data.get("created_at") or data.get("createdAt") or "",
    }


def _doc_lop_hoac_404(db, class_id: str) -> dict[str, Any]:
    snap = db.collection(_CLASSES).document(class_id).get()
    if not snap.exists:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Không tìm thấy lớp học này.")
    return snap.to_dict() or {}


def _phai_la_chu_lop(db, class_id: str, uid: str) -> dict[str, Any]:
    data = _doc_lop_hoac_404(db, class_id)
    if (data.get("owner_id") or data.get("ownerId")) != uid:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Chỉ giáo viên chủ lớp mới làm được việc này."
        )
    return data


async def create_class(*, owner_uid: str, owner_name: str, name: str) -> dict[str, Any]:
    """Tạo lớp + cấp mã duy nhất.

    Mã được "đặt chỗ" bằng transaction: chỉ request nào tạo được doc
    ``classCodes/{code}`` mới giữ mã đó. Hai người bấm cùng lúc thì một người
    thua và thử mã khác, thay vì cả hai cùng nghĩ mình sở hữu mã.
    """

    def _lam() -> dict[str, Any]:
        db = _db()
        class_ref = db.collection(_CLASSES).document()

        for _ in range(_MAX_CODE_ATTEMPTS):
            code = _sinh_ma()
            code_ref = db.collection(_CODES).document(code)

            def _dat_cho(tx) -> bool:
                if code_ref.get(transaction=tx).exists:
                    return False
                tx.set(code_ref, {"class_id": class_ref.id, "owner_id": owner_uid})
                return True

            if chay_giao_dich(db, _dat_cho):
                du_lieu = {
                    "owner_id": owner_uid,
                    "owner_name": owner_name or "",
                    "name": name.strip(),
                    "code": code,
                    "created_at": _now_iso(),
                }
                class_ref.set(du_lieu)
                return _lop_ra_dict(class_ref.id, du_lieu)

        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Chưa cấp được mã lớp mới — thầy/cô thử lại giúp nhé.",
        )

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("create_class", exc) from exc


async def list_teacher_classes(owner_uid: str) -> list[dict[str, Any]]:
    def _lam() -> list[dict[str, Any]]:
        db = _db()
        docs = db.collection(_CLASSES).where("owner_id", "==", owner_uid).stream()
        return [_lop_ra_dict(d.id, d.to_dict() or {}) for d in docs]

    try:
        return await asyncio.to_thread(_lam)
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("list_teacher_classes", exc) from exc


async def list_members(*, class_id: str, uid: str) -> list[dict[str, Any]]:
    """Danh sách thành viên — chủ lớp hoặc chính thành viên trong lớp mới xem được."""

    def _lam() -> list[dict[str, Any]]:
        db = _db()
        lop = _doc_lop_hoac_404(db, class_id)
        la_chu = (lop.get("owner_id") or lop.get("ownerId")) == uid
        la_thanh_vien = (
            db.collection(_CLASSES).document(class_id).collection("members").document(uid).get().exists
        )
        if not (la_chu or la_thanh_vien):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail="Chỉ người trong lớp mới xem được danh sách."
            )
        docs = db.collection(_CLASSES).document(class_id).collection("members").stream()
        return [
            {
                "uid": d.id,
                "display_name": (d.to_dict() or {}).get("display_name", ""),
                "class_id": class_id,
                "class_name": lop.get("name", ""),
                "joined_at": (d.to_dict() or {}).get("joined_at", ""),
            }
            for d in docs
        ]

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("list_members", exc) from exc


async def list_requests(*, class_id: str, uid: str) -> list[dict[str, Any]]:
    """Hàng chờ duyệt — chỉ chủ lớp."""

    def _lam() -> list[dict[str, Any]]:
        db = _db()
        _phai_la_chu_lop(db, class_id, uid)
        docs = db.collection(_CLASSES).document(class_id).collection("requests").stream()
        ra = []
        for d in docs:
            data = d.to_dict() or {}
            if data.get("status") == "rejected":
                continue
            ra.append({
                "student_uid": d.id,
                "student_name": data.get("student_name", ""),
                "class_id": class_id,
                "status": data.get("status", "pending"),
                "created_at": data.get("created_at", ""),
            })
        return ra

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("list_requests", exc) from exc


async def request_join(*, student_uid: str, student_name: str, code: str) -> dict[str, Any]:
    """Học sinh xin vào lớp bằng mã. Xin lại không tạo bản ghi thứ hai."""

    def _lam() -> dict[str, Any]:
        db = _db()
        key = code.strip().upper()
        code_snap = db.collection(_CODES).document(key).get()
        if not code_snap.exists:
            return {"ok": False, "message": "Không tìm thấy lớp với mã này.", "class_id": None}

        class_id = (code_snap.to_dict() or {}).get("class_id") or (code_snap.to_dict() or {}).get("classId")
        lop = _doc_lop_hoac_404(db, class_id)

        if (lop.get("owner_id") or lop.get("ownerId")) == student_uid:
            return {"ok": False, "message": "Thầy/cô là chủ lớp này rồi.", "class_id": class_id}

        lop_ref = db.collection(_CLASSES).document(class_id)
        if lop_ref.collection("members").document(student_uid).get().exists:
            return {"ok": False, "message": "Em đã ở trong lớp này rồi.", "class_id": class_id}

        lop_ref.collection("requests").document(student_uid).set({
            "student_uid": student_uid,
            "student_name": student_name or "",
            "class_id": class_id,
            "status": "pending",
            "created_at": _now_iso(),
        })
        return {
            "ok": True,
            "message": "Đã gửi yêu cầu vào lớp. Chờ giáo viên duyệt nhé!",
            "class_id": class_id,
        }

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("request_join", exc) from exc


async def approve_request(*, class_id: str, teacher_uid: str, student_uid: str) -> dict[str, Any]:
    def _lam() -> dict[str, Any]:
        db = _db()
        lop = _phai_la_chu_lop(db, class_id, teacher_uid)
        lop_ref = db.collection(_CLASSES).document(class_id)
        req = lop_ref.collection("requests").document(student_uid).get()
        if not req.exists:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail="Không tìm thấy yêu cầu vào lớp này."
            )
        lop_ref.collection("members").document(student_uid).set({
            "uid": student_uid,
            "display_name": (req.to_dict() or {}).get("student_name", ""),
            "class_id": class_id,
            "class_name": lop.get("name", ""),
            "joined_at": _now_iso(),
        })
        lop_ref.collection("requests").document(student_uid).delete()
        return {"ok": True, "message": "Đã duyệt học sinh vào lớp.", "class_id": class_id}

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("approve_request", exc) from exc


async def reject_request(*, class_id: str, teacher_uid: str, student_uid: str) -> dict[str, Any]:
    def _lam() -> dict[str, Any]:
        db = _db()
        _phai_la_chu_lop(db, class_id, teacher_uid)
        db.collection(_CLASSES).document(class_id).collection("requests").document(student_uid).delete()
        return {"ok": True, "message": "Đã từ chối yêu cầu.", "class_id": class_id}

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("reject_request", exc) from exc


async def remove_member(*, class_id: str, actor_uid: str, member_uid: str) -> dict[str, Any]:
    """Xoá thành viên. Chủ lớp xoá được ai cũng được; học sinh chỉ tự rời lớp."""

    def _lam() -> dict[str, Any]:
        db = _db()
        lop = _doc_lop_hoac_404(db, class_id)
        la_chu = (lop.get("owner_id") or lop.get("ownerId")) == actor_uid
        if not la_chu and actor_uid != member_uid:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail="Em chỉ có thể tự rời lớp của mình."
            )
        db.collection(_CLASSES).document(class_id).collection("members").document(member_uid).delete()
        return {
            "ok": True,
            "message": "Đã rời lớp." if actor_uid == member_uid else "Đã xoá học sinh khỏi lớp.",
            "class_id": class_id,
        }

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _unavailable("remove_member", exc) from exc


def _mot_dong_thanh_vien(uid: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        "uid": uid,
        "display_name": data.get("display_name", ""),
        "class_id": data.get("class_id", ""),
        "class_name": data.get("class_name", ""),
        "joined_at": data.get("joined_at", ""),
    }


async def list_student_classes(uid: str) -> list[dict[str, Any]]:
    """Các lớp mà học sinh `uid` đang tham gia.

    Hai đường, cùng kết quả:

    1. NHANH — `collection_group("members").where("uid","==",uid)`: một truy vấn
       duy nhất, nhưng Firestore đòi index COLLECTION_GROUP cho `members.uid`.
       Index đó phải bật bằng tay (đã ghi sẵn ở db/firestore.indexes.json).
    2. DỰ PHÒNG — khi thiếu index, Firestore trả FAILED_PRECONDITION. Vì doc
       thành viên luôn đặt id ĐÚNG BẰNG uid (xem `.document(student_uid)` lúc
       duyệt vào lớp), ta lấy thẳng `classes/{id}/members/{uid}` cho từng lớp
       bằng một lần `get_all` gộp — không cần index nào cả.

    Có nhánh 2 vì nếu không, thiếu một index là trang "Lớp học" của HỌC SINH
    trắng hoàn toàn (503) cho tới khi ai đó bấm deploy — trong khi phía giáo viên
    vẫn chạy, nên rất dễ tưởng là lỗi lặt vặt. Bật index xong thì nhánh 1 tự
    được dùng lại, không phải sửa gì thêm.
    """
    def _nhanh() -> list[dict[str, Any]]:
        db = _db()
        docs = db.collection_group("members").where("uid", "==", uid).stream()
        return [_mot_dong_thanh_vien(uid, d.to_dict() or {}) for d in docs]

    def _du_phong() -> list[dict[str, Any]]:
        db = _db()
        refs = [
            db.collection(_CLASSES).document(lop.id).collection("members").document(uid)
            for lop in db.collection(_CLASSES).stream()
        ]
        if not refs:
            return []
        return [
            _mot_dong_thanh_vien(uid, snap.to_dict() or {})
            for snap in db.get_all(refs)
            if snap.exists
        ]

    try:
        return await asyncio.to_thread(_nhanh)
    except Exception as exc:  # noqa: BLE001
        thieu_index = "FAILED_PRECONDITION" in str(exc) or "requires a COLLECTION_GROUP" in str(exc)
        if not thieu_index:
            raise _unavailable("list_student_classes", exc) from exc
        logger.warning(
            "list_student_classes: thiếu index COLLECTION_GROUP cho members.uid — "
            "dùng đường dự phòng (chậm hơn). Deploy db/firestore.indexes.json để bật lại đường nhanh."
        )
        try:
            return await asyncio.to_thread(_du_phong)
        except Exception as exc2:  # noqa: BLE001
            raise _unavailable("list_student_classes", exc2) from exc2
