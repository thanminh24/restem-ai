"""Tạo/đọc hồ sơ ``users/{uid}`` — backend là NGƯỜI GHI DUY NHẤT.

Vì sao có module này: ``db/firestore.rules`` DENY mọi write của client vào
``users``, nên trang đăng nhập không còn tự ``setDoc`` hồ sơ được nữa (và cũng
không nên: XP với vai trò mà client tự ghi thì sửa được bằng DevTools). Đăng ký
giờ là: Firebase xác thực xong -> client gọi ``POST /users/me`` kèm ID token ->
backend dựng hồ sơ bằng Admin SDK.

Dùng chung cho CẢ hai cách đăng nhập (Google và email/mật khẩu): Firebase phát
cùng một loại ID token, backend không cần biết người dùng đăng nhập kiểu gì.

Fail-fast như các service khác: lỗi Firestore trả 503 chứ không giả vờ thành công.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.users.schemas import (
    COLLECTION_THEO_HANH_DONG,
    HANH_DONG_PHAI_LA_TAC_GIA,
    SELF_SELECTABLE_ROLES,
    XP_THEO_HANH_DONG,
)

logger = logging.getLogger(__name__)

_USERS_UNAVAILABLE_VI = (
    "Hệ thống chưa tạo/đọc được hồ sơ của em — em vui lòng thử lại sau ít phút."
)

# XP khởi điểm. Client KHÔNG được gửi XP: mọi điểm cộng đi qua xp_ledger do
# backend ghi, nên hồ sơ mới luôn bắt đầu từ 0.
_XP_BAN_DAU = 0
_VAI_MAC_DINH = "student"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _firebase_auth():
    """Lấy Firebase Auth sau khi bảo đảm default app đã được khởi tạo."""
    try:
        from firebase_admin import auth as firebase_auth  # type: ignore[import]

        from backend.shared.firestore_client import ensure_firebase_app

        ensure_firebase_app()
        return firebase_auth
    except (ImportError, RuntimeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Dịch vụ xác thực chưa sẵn sàng, em vui lòng thử lại sau ít phút.",
        ) from exc


def _service_unavailable(action: str, exc: Exception) -> HTTPException:
    logger.error("users %s failed: %s", action, exc)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=_USERS_UNAVAILABLE_VI,
    )


def _sach_vai(role: Optional[str]) -> str:
    """Vai hợp lệ cho hồ sơ. Giá trị lạ -> 'student' (vai thấp nhất)."""
    return role if role in SELF_SELECTABLE_ROLES else _VAI_MAC_DINH


def _thoi_diem_ra_chuoi(gia_tri: Any) -> Optional[str]:
    """Đưa mốc thời gian về chuỗi ISO, dù nó được ghi kiểu nào.

    `createdAt` trong Firestore có thể là chuỗi ISO (backend tự ghi) HOẶC là
    timestamp gốc của Firestore khi doc được tạo bằng SERVER_TIMESTAMP — seed
    (`db/seed/*.py`) ghi kiểu này. UserProfileResponse.created_at khai báo `str`,
    nên trả thẳng object DatetimeWithNanoseconds sẽ ném ValidationError và cả
    endpoint /users/me hoá 500 — nghĩa là mọi tài khoản seed không đăng nhập
    được vào trang Cộng đồng. Ép kiểu ở một chỗ để không phụ thuộc bên ghi.
    """
    if gia_tri is None:
        return None
    if isinstance(gia_tri, str):
        return gia_tri
    # DatetimeWithNanoseconds kế thừa datetime -> có isoformat().
    iso = getattr(gia_tri, "isoformat", None)
    return iso() if callable(iso) else str(gia_tri)


def _ho_so_ra_dict(uid: str, data: dict[str, Any], created: bool) -> dict[str, Any]:
    return {
        "uid": uid,
        "email": data.get("email"),
        "display_name": data.get("display_name") or data.get("displayName"),
        "photo_url": data.get("photo_url") or data.get("photoURL"),
        "phone": data.get("phone"),
        "role": _sach_vai(data.get("role")),
        "xp": int(data.get("xp") or 0),
        "created_at": (
            _thoi_diem_ra_chuoi(data.get("created_at"))
            or _thoi_diem_ra_chuoi(data.get("createdAt"))
            or _now_iso()
        ),
        "created": created,
    }


async def upsert_own_profile(
    *,
    uid: str,
    email: Optional[str],
    display_name: Optional[str],
    photo_url: Optional[str],
    phone: Optional[str],
    role: Optional[str],
) -> dict[str, Any]:
    """Tạo hồ sơ nếu chưa có; đã có thì TRẢ NGUYÊN, không ghi đè.

    Idempotent có chủ đích: trang đăng nhập gọi hàm này ở MỌI lần đăng nhập chứ
    không chỉ lần đăng ký đầu. Nếu ghi đè, mỗi lần đăng nhập sẽ đạp XP về 0 và
    reset vai — nên nhánh "đã tồn tại" phải là đọc-rồi-trả, tuyệt đối không ghi.
    """

    def _lam() -> dict[str, Any]:
        ref = _db().collection("users").document(uid)
        snap = ref.get()
        if snap.exists:
            existing = snap.to_dict() or {}
            stored_role = existing.get("role")
            # Claim assignment is a second remote write. If it failed after
            # the profile was created, a retry must repair that partial state
            # without resetting profile data. Never derive the repair from the
            # request body: only the already-persisted self-selectable role is
            # eligible.
            if stored_role in SELF_SELECTABLE_ROLES:
                _firebase_auth().set_custom_user_claims(uid, {"role": stored_role})
            return _ho_so_ra_dict(uid, existing, created=False)

        ho_so = {
            # uid/email lấy từ token đã verify — KHÔNG nhận từ body, nếu không
            # người dùng có thể khai email của người khác.
            "uid": uid,
            "email": email,
            "display_name": (display_name or "").strip() or None,
            "photo_url": (photo_url or "").strip() or None,
            "phone": (phone or "").strip() or None,
            "role": _sach_vai(role),
            "xp": _XP_BAN_DAU,
            "created_at": _now_iso(),
        }
        ref.set(ho_so)

        # Demo scope: người mới có thể tự chọn vai student/teacher. Claim là
        # nguồn quyền mà token và backend cùng đọc; field Firestore chỉ là hồ
        # sơ hiển thị. Chỉ cấp những vai người dùng được phép tự chọn, không
        # biến dữ liệu lạ thành claim mặc định.
        if role in SELF_SELECTABLE_ROLES:
            _firebase_auth().set_custom_user_claims(uid, {"role": role})

        return _ho_so_ra_dict(uid, ho_so, created=True)

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 — bọc lại thành 503 có thông điệp
        raise _service_unavailable("upsert_own_profile", exc) from exc


async def get_own_profile(uid: str) -> Optional[dict[str, Any]]:
    """Hồ sơ của chính người gọi, None nếu chưa đăng ký."""

    def _lam() -> Optional[dict[str, Any]]:
        snap = _db().collection("users").document(uid).get()
        if not snap.exists:
            return None
        return _ho_so_ra_dict(uid, snap.to_dict() or {}, created=False)

    try:
        return await asyncio.to_thread(_lam)
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable("get_own_profile", exc) from exc


async def update_own_profile(
    *, uid: str, display_name: Optional[str], photo_url: Optional[str],
    cover_photo_url: Optional[str],
) -> dict[str, Any]:
    """Sửa tên/ảnh của chính mình. Chỉ ghi field thực sự được gửi lên."""

    def _lam() -> dict[str, Any]:
        ref = _db().collection("users").document(uid)
        snap = ref.get()
        if not snap.exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Chưa có hồ sơ cho tài khoản này.",
            )
        cap_nhat: dict[str, Any] = {}
        if display_name is not None:
            cap_nhat["display_name"] = display_name.strip() or None
        if photo_url is not None:
            cap_nhat["photo_url"] = photo_url.strip() or None
        if cover_photo_url is not None:
            cap_nhat["cover_photo_url"] = cover_photo_url.strip() or None
        if cap_nhat:
            ref.update(cap_nhat)
        return _ho_so_ra_dict(uid, {**(snap.to_dict() or {}), **cap_nhat}, created=False)

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable("update_own_profile", exc) from exc


async def award_xp(*, uid: str, action: str, ref: str) -> dict[str, Any]:
    """Cộng XP cho một việc ĐÃ XẢY RA THẬT. Server quyết điểm, client chỉ trỏ tới việc.

    Hai chốt chặn, thiếu cái nào cũng thành máy in XP:

    1. `ref` phải trỏ tới doc có thật, và với việc "tôi vừa đăng" thì doc đó
       phải đứng tên người gọi. Không kiểm thì gọi lặp với ref ngẫu nhiên là
       cộng điểm vô hạn — mỗi lần một khoá mới nên chống-trùng không bắt được.
    2. Kiểm-rồi-ghi chạy trong TRANSACTION. Tách rời thì hai request song song
       cùng thấy "chưa có bút toán" rồi cùng cộng, thành cộng đôi.
    """
    diem = XP_THEO_HANH_DONG.get(action)
    if diem is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Hành động không được thưởng XP: {action!r}",
        )

    def _lam() -> dict[str, Any]:
        db = _db()

        # (1) Việc được khai có thật không?
        ten_collection = COLLECTION_THEO_HANH_DONG[action]
        doc = db.collection(ten_collection).document(ref).get()
        if not doc.exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy {ten_collection}/{ref} để thưởng XP.",
            )
        if action in HANH_DONG_PHAI_LA_TAC_GIA:
            if (doc.to_dict() or {}).get("author_id") != uid:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Chỉ được nhận XP cho bài của chính mình.",
                )

        khoa = f"{uid}__{action}__{ref}"
        so_cai = db.collection("xp_ledger").document(khoa)
        user_ref = db.collection("users").document(uid)

        # (2) Kiểm + ghi trong một giao dịch.
        def _ghi(tx) -> dict[str, Any]:
            da_co = so_cai.get(transaction=tx).exists
            snap = user_ref.get(transaction=tx)
            hien_tai = int((snap.to_dict() or {}).get("xp") or 0)
            if da_co:
                return {"xp_delta": 0, "xp_total": hien_tai, "da_cong_truoc_do": True}
            tx.set(so_cai, {
                "student_uid": uid, "reason": action, "ref": ref,
                "delta": diem, "at": _now_iso(),
            })
            tx.set(user_ref, {"xp": hien_tai + diem}, merge=True)
            return {"xp_delta": diem, "xp_total": hien_tai + diem, "da_cong_truoc_do": False}

        from backend.shared.firestore_client import chay_giao_dich

        return chay_giao_dich(db, _ghi)

    try:
        return await asyncio.to_thread(_lam)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _service_unavailable("award_xp", exc) from exc
