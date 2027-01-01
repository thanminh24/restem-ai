"""Ba huy hiệu P3 — server xét theo event, trao idempotent (spec P3 §Quyết định).

- ``ve_doi_hinh``   — quay lại sau vắng ≥3 ngày (kịch bản Hà / Tuấn T6).
- ``khong_bo_cuoc`` — hoàn thành bài củng cố 🟢 sau khi quiz <40% (kịch bản Minh M7).
- ``chuoi_7_ngay``  — chuỗi học chạm 7 ngày liên tiếp.

Trao huy hiệu = profile.badges[] (chỉ server ghi) + event ``badge_awarded``
+ XP ``badge`` (+15) idempotent với ref = badge_id (một lần duy nhất).
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from backend.learn import constants as L
from backend.learn import xp_service
from backend.learn.events import append_event

logger = logging.getLogger(__name__)

BADGE_VE_DOI_HINH = "ve_doi_hinh"
BADGE_KHONG_BO_CUOC = "khong_bo_cuoc"
BADGE_CHUOI_7_NGAY = "chuoi_7_ngay"

BADGES: dict[str, dict[str, str]] = {
    BADGE_VE_DOI_HINH: {
        "ten_vi": "Về đội hình",
        "mo_ta_vi": "Quay lại học sau mấy ngày vắng — chào mừng em trở lại!",
        "icon": "🛡️",
    },
    BADGE_KHONG_BO_CUOC: {
        "ten_vi": "Không bỏ cuộc",
        "mo_ta_vi": "Hoàn thành phần củng cố sau một quiz khó — bền bỉ thật đó!",
        "icon": "💪",
    },
    BADGE_CHUOI_7_NGAY: {
        "ten_vi": "Chuỗi 7 ngày",
        "mo_ta_vi": "Học 7 ngày liên tiếp không nghỉ — kỷ luật thép!",
        "icon": "🔥",
    },
}


def award_badge(
    db: Any, *, student_uid: str, badge_id: str, at: str
) -> Optional[dict[str, Any]]:
    """Trao huy hiệu idempotent — đã có trong profile.badges thì trả None.

    Returns:
        ``{id, ten_vi, icon, xp}`` khi trao mới; ``None`` khi đã có từ trước.

    Raises:
        ValueError: badge_id ngoài :data:`BADGES` (lỗi lập trình, không nuốt).
    """
    if badge_id not in BADGES:
        raise ValueError(
            f"badge_id {badge_id!r} không hợp lệ — phải thuộc {sorted(BADGES)}"
        )
    doc_ref = db.collection("learner_profiles").document(student_uid)
    snap = doc_ref.get()
    profile = (snap.to_dict() or {}) if snap.exists else {}
    badges = profile.get("badges")
    badges = [b for b in badges if isinstance(b, str)] if isinstance(badges, list) else []
    if badge_id in badges:
        return None

    doc_ref.set({"badges": [*badges, badge_id], "updated_at": at}, merge=True)
    xp = xp_service.award_xp(
        db, student_uid=student_uid, delta=L.XP_BADGE,
        reason="badge", ref=badge_id, at=at,
    )
    append_event(
        db, student_uid=student_uid, event_type="badge_awarded",
        payload={"badge_id": badge_id, "ten_vi": BADGES[badge_id]["ten_vi"]},
        at=at, actor_uid=student_uid,
    )
    meta = BADGES[badge_id]
    logger.info("Huy hiệu %s → %s (+%d XP)", badge_id, student_uid, xp["xp_delta"])
    return {"id": badge_id, "ten_vi": meta["ten_vi"], "icon": meta["icon"],
            "xp": xp["xp_delta"]}
