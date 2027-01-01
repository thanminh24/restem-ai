"""Service STEM P5 — detect (xóa tmp), chấm dự án, nộp bài (blur→XP→khen→vision).

Ranh giới: đây là NƠI DUY NHẤT của stem đọc/ghi Firestore + đụng file ảnh.
Bất biến §10b: ảnh detect xóa trong ``finally``; ảnh sản phẩm BLUR MẶT trước khi
lưu/gửi Gemini; chỉ ảnh đã blur mới rời máy chủ. Server-ghi: status/XP/log chỉ
backend ghi; ``events`` append-only; timestamp ISO thống nhất (đồng hồ hiệu lực).
"""
from __future__ import annotations

import logging
import os
import random
import uuid
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.detection.schemas import DetectResponse
from backend.detection.service import run_detection
from backend.learn import xp_service
from backend.learn.events import append_event
from backend.reco.logs import build_log_entry, write_log
from backend.reco.service import get_effective_now
from backend.stem import constants as K
from backend.stem import faces, projects
from backend.stem.paths import safe_basename, stem_media_dir, stem_tmp_dir
from backend.stem.vision import generate_vision_feedback

logger = logging.getLogger(__name__)

_SUBMISSIONS = "stem_submissions"
_FEED = "feed_posts"
_PROFILES = "learner_profiles"


# ── Helpers ──────────────────────────────────────────────────────────────────


def _day(now: str) -> str:
    """YYYY-MM-DD từ timestamp ISO (đủ cho khóa idempotent theo ngày)."""
    return now[:10]


def photo_url(filename: str) -> str:
    """Đường dẫn API phục vụ ảnh sản phẩm (đã blur) — qua media router."""
    return f"/api/v1/media/stem/{filename}"


def _ext_of(filename: str) -> str:
    ext = os.path.splitext(filename or "")[1].lower()
    return ext if ext in (".jpg", ".jpeg", ".png", ".webp") else ".jpg"


def _display_name(db: Any, student_uid: str) -> str:
    snap = db.collection(_PROFILES).document(student_uid).get()
    data = (snap.to_dict() or {}) if snap.exists else {}
    name = data.get("display_name")
    return name if isinstance(name, str) and name.strip() else student_uid


def _project_title(db: Any, project_id: str) -> Optional[str]:
    project = projects.get_project(db, project_id)
    if not project:
        return None
    title = project.get("title_vi") or project.get("title")
    return title if isinstance(title, str) else None


# ── POST /detect (xóa file tmp) ──────────────────────────────────────────────


async def run_detect_with_cleanup(
    *, image_bytes: bytes, filename: str, content_type: str, run_safety_check: bool
) -> DetectResponse:
    """Chạy pipeline detect trên FILE tmp rồi XÓA trong finally (bất biến §10b).

    Ảnh detect chỉ sống trong tmp trong lúc xử lý; xử lý xong (kể cả khi lỗi)
    file bị xóa — không lưu lại ảnh có thể chứa mặt trẻ.
    """
    tmp_dir = stem_tmp_dir()
    tmp_path = tmp_dir / f"detect_{uuid.uuid4().hex}{_ext_of(filename)}"
    tmp_path.write_bytes(image_bytes)
    try:
        return await run_detection(
            image_bytes=image_bytes,
            filename=filename,
            content_type=content_type,
            run_safety_check=run_safety_check,
        )
    finally:
        try:
            os.remove(tmp_path)
        except OSError as exc:  # pragma: no cover - xóa lỗi hiếm; log RÕ, không nuốt
            logger.warning("Không xóa được ảnh detect tmp %s: %s", tmp_path, exc)


# ── POST /projects/match ─────────────────────────────────────────────────────


def match_projects(
    db: Any, *, student_uid: str, materials: list[dict[str, Any]], lesson_id: str
) -> dict[str, Any]:
    """Chấm 50/30/20 + CHẶN theo concept_tags bài đang học; LUÔN ghi log §5.4."""
    now = get_effective_now(db)
    counts = projects.build_counts(materials)
    profile = db.collection(_PROFILES).document(student_uid).get()
    profile = (profile.to_dict() or {}) if profile.exists else {}
    lesson_tags = projects.lesson_concept_tags(db, lesson_id)
    bank = projects.load_projects(db)
    results, content_gap = projects.match_projects(bank, lesson_tags, counts, profile)

    top = results[0] if results else None
    top_id = top["project"].get("id") if top else None
    top_title = (top["project"].get("title_vi") if top else None) or ""
    if content_gap:
        reason_vi = (
            "Chưa có dự án STEM nào khớp đúng kỹ năng của bài đang học, hệ thống "
            "tạm gợi ý theo vật liệu em có (khoảng trống nội dung — đã báo đội biên soạn)."
        )
    elif top:
        reason_vi = (
            f"Dự án '{top_title}' hợp với vật liệu em có và gắn với kỹ năng của "
            "bài đang học, nên hệ thống ưu tiên gợi ý để em làm dự án cuối bài."
        )
    else:
        reason_vi = "Chưa nhận đủ vật liệu để gợi ý dự án — em thử chụp/thêm vật liệu nhé."

    entry = build_log_entry(
        student_id=student_uid,
        timestamp=now,
        trigger_event="stem_project_match",
        inputs={
            "materials": counts,
            "lesson_id": lesson_id,
            "lesson_tags": lesson_tags,
            "n_candidates": len(results),
        },
        rule_fired=K.RULE_STEM_MATCH,
        content_id=top_id,
        variant=None,
        reason_vi=reason_vi,
        content_gap=content_gap,
    )
    log_id = write_log(db, entry)

    return {
        "lesson_id": lesson_id,
        "lesson_tags": lesson_tags,
        "content_gap": content_gap,
        "results": results,
        "log_id": log_id,
    }


# ── POST /submissions ────────────────────────────────────────────────────────


def _pick_praise(db: Any) -> str:
    """Lời khen mẫu published chọn ngẫu nhiên; fallback hằng số nếu chưa seed."""
    pool: list[str] = []
    try:
        rows = (
            db.collection("content_items")
            .where("type", "==", "praise_template")
            .where("status", "==", "published")
            .stream()
        )
    except Exception as exc:  # pragma: no cover
        logger.debug("Đọc praise_template lỗi (%s) — dùng fallback.", exc)
        rows = []
    for snap in rows:
        data = snap.to_dict() or {}
        ctx = data.get("context")
        if ctx not in (None, "", "stem"):
            continue
        payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        text = payload.get("text_vi") or data.get("text_vi")
        if isinstance(text, str) and text.strip():
            pool.append(text.strip())
    if not pool:
        pool = list(K.DEFAULT_PRAISE_VI)
    return random.choice(pool)


async def create_submission(
    db: Any,
    *,
    student_uid: str,
    project_id: str,
    lesson_id: str,
    image_bytes: bytes,
    filename: str,
    schedule_vision,
) -> dict[str, Any]:
    """Nộp sản phẩm: BLUR MẶT → lưu MEDIA_DIR/stem → XP +15 idempotent → khen NGAY.

    Nhận xét Gemini Vision (ảnh đã blur) chạy nền qua ``schedule_vision`` —
    submission ở ``pending_review`` tới khi GV duyệt.
    """
    now = get_effective_now(db)
    submission_id = f"stem_{uuid.uuid4().hex[:12]}"
    ext = _ext_of(filename)
    out_name = f"{submission_id}{ext}"
    out_path = stem_media_dir() / out_name

    # 1) BLUR MẶT TRƯỚC KHI LƯU (ảnh gốc chỉ tồn tại trong tmp, xóa ngay sau).
    tmp_path = stem_tmp_dir() / f"upload_{submission_id}{ext}"
    tmp_path.write_bytes(image_bytes)
    try:
        faces.blur_faces(str(tmp_path), str(out_path))
    finally:
        try:
            os.remove(tmp_path)
        except OSError as exc:  # pragma: no cover
            logger.warning("Không xóa được ảnh gốc tmp %s: %s", tmp_path, exc)

    # 2) XP +15 idempotent theo (uid, project, ngày hiệu lực) — nộp lại không đôi.
    day = _day(now)
    xp = xp_service.award_xp(
        db, student_uid=student_uid, delta=K.STEM_XP_DELTA,
        reason=K.STEM_XP_REASON, ref=f"stem_{project_id}__{day}", at=now,
    )

    # 3) Lời khen mẫu đã duyệt NGAY.
    praise_vi = _pick_praise(db)

    # 4) Ghi submission pending_review (server-ghi status; chỉ GV đọc vision).
    db.collection(_SUBMISSIONS).document(submission_id).set({
        "student_uid": student_uid,
        "lesson_id": lesson_id,
        "project_id": project_id,
        "photo_path": out_name,
        "praise_vi": praise_vi,
        "vision_feedback_vi": "",
        "feedback_vi": "",
        "status": K.STATUS_PENDING,
        "teacher_uid": None,
        "decided_at": None,
        "at": now,
    })

    # 5) Event stem_done append-only (kích hoạt R9 engine P2 — bài lý thuyết kế).
    append_event(
        db, student_uid=student_uid, event_type=K.EVENT_STEM_DONE,
        payload={"project_id": project_id, "lesson_id": lesson_id,
                 "submission_id": submission_id},
        at=now, actor_uid=student_uid,
    )

    # 6) Nền: Gemini Vision trên ảnh ĐÃ blur → cập nhật vision_feedback_vi.
    title = _project_title(db, project_id) or ""
    schedule_vision(run_vision_for_submission, submission_id, title, str(out_path))

    totals = xp_service.get_totals(db, student_uid)
    return {
        "submission_id": submission_id,
        "praise_vi": praise_vi,
        "xp_delta": xp["xp_delta"],
        "xp_total": totals["xp_total"],
        "level": totals["level"],
        "status": K.STATUS_PENDING,
        "photo_url": photo_url(out_name),
    }


async def run_vision_for_submission(
    submission_id: str, project_title: str, image_path: str
) -> None:
    """Task nền: gọi Gemini Vision (ảnh đã blur) → ghi vision_feedback_vi.

    Không đổi ``status`` (vẫn pending_review tới khi GV duyệt). Lỗi/không key →
    ghi rỗng + log RÕ (không nuốt), submission vẫn chờ duyệt bình thường.
    """
    from backend.shared import firestore_client

    db = firestore_client.get_db()
    feedback = await generate_vision_feedback(image_path, project_title=project_title)
    db.collection(_SUBMISSIONS).document(submission_id).update({
        "vision_feedback_vi": feedback or "",
        "vision_status": "done" if feedback else "skipped",
    })


# ── GET /submissions/mine (student — strip vision khi pending) ────────────────


def list_mine(db: Any, student_uid: str) -> dict[str, Any]:
    rows = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection(_SUBMISSIONS)
        .where("student_uid", "==", student_uid).stream()
    ]
    rows.sort(key=lambda r: str(r.get("at", "")), reverse=True)
    out: list[dict[str, Any]] = []
    for r in rows:
        approved = r.get("status") == K.STATUS_APPROVED
        # Chỉ trả nhận xét khi ĐÃ duyệt — pending thì em KHÔNG thấy vision.
        feedback = r.get("feedback_vi") or "" if approved else None
        out.append({
            "id": r["id"],
            "project_id": r.get("project_id", ""),
            "project_title_vi": _project_title(db, r.get("project_id", "")),
            "lesson_id": r.get("lesson_id", ""),
            "photo_url": photo_url(str(r.get("photo_path", ""))),
            "praise_vi": r.get("praise_vi", ""),
            "status": r.get("status", K.STATUS_PENDING),
            "feedback_vi": feedback if feedback else None,
            "at": str(r.get("at", "")),
        })
    return {"submissions": out}


# ── GET /submissions/pending (teacher/admin — CÓ vision) ─────────────────────


def list_pending(db: Any) -> dict[str, Any]:
    rows = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection(_SUBMISSIONS)
        .where("status", "==", K.STATUS_PENDING).stream()
    ]
    rows.sort(key=lambda r: str(r.get("at", "")))
    out = [
        {
            "id": r["id"],
            "student_uid": r.get("student_uid", ""),
            "project_id": r.get("project_id", ""),
            "project_title_vi": _project_title(db, r.get("project_id", "")),
            "lesson_id": r.get("lesson_id", ""),
            "photo_url": photo_url(str(r.get("photo_path", ""))),
            "praise_vi": r.get("praise_vi", ""),
            "vision_feedback_vi": r.get("vision_feedback_vi", "") or "",
            "status": r.get("status", K.STATUS_PENDING),
            "at": str(r.get("at", "")),
        }
        for r in rows
    ]
    return {"submissions": out}


# ── POST /submissions/{id}/decision (teacher/admin) ──────────────────────────


def decide(
    db: Any, *, submission_id: str, teacher_uid: str, action: str,
    feedback_vi_sua: Optional[str],
    vdc_pass: Optional[bool] = None,
    vdc_feedback_vi_sua: Optional[str] = None,
) -> dict[str, Any]:
    """GV duyệt 1 chạm: approve → approved + lên feed lớp + em thấy nhận xét.

    Duyệt lại một bài đã duyệt chỉ cập nhật nhận xét trên bài feed cũ.
    """
    if action != "approve":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Hiện chỉ hỗ trợ action='approve' cho quyết định bài STEM.",
        )
    snap = db.collection(_SUBMISSIONS).document(submission_id).get()
    if not snap.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy bài nộp: {submission_id}",
        )
    sub = snap.to_dict() or {}
    now = get_effective_now(db)
    da_duyet = sub.get("status") == K.STATUS_APPROVED
    decided_at = sub.get("decided_at") if da_duyet else now

    # Nhận xét cuối = bản GV sửa (nếu có) hoặc nhận xét Gemini đang chờ.
    final_feedback = (
        feedback_vi_sua.strip() if isinstance(feedback_vi_sua, str) and feedback_vi_sua.strip()
        else (sub.get("feedback_vi") or sub.get("vision_feedback_vi") or "")
    )
    cap_nhat = {
        "status": K.STATUS_APPROVED,
        "teacher_uid": teacher_uid,
        "decided_at": decided_at,
        "feedback_vi": final_feedback,
    }
    # Bậc "vận dụng cao" chỉ ghi khi GV thực sự chấm. Bỏ trống nghĩa là chưa
    # chấm — ghi False vào đó sẽ biến "chưa xem" thành "đã trượt".
    if vdc_pass is not None:
        cap_nhat["vdc_pass"] = bool(vdc_pass)
        cap_nhat["vdc_decided_at"] = now
        if isinstance(vdc_feedback_vi_sua, str) and vdc_feedback_vi_sua.strip():
            cap_nhat["vdc_feedback_vi"] = vdc_feedback_vi_sua.strip()
    db.collection(_SUBMISSIONS).document(submission_id).update(cap_nhat)

    student_uid = sub.get("student_uid", "")
    project_id = sub.get("project_id", "")
    feed_post_id = f"stem_{submission_id}"
    db.collection(_FEED).document(feed_post_id).set({
        "student_uid": student_uid,
        "ten_hien_thi": _display_name(db, student_uid),
        "project_id": project_id,
        "project_title_vi": _project_title(db, project_id) or "",
        "photo_path": sub.get("photo_path", ""),
        "feedback_vi": final_feedback,
        "submission_id": submission_id,
        "at": decided_at,
    })

    if not da_duyet:
        append_event(
            db, student_uid=student_uid, event_type="stem_approved",
            payload={"submission_id": submission_id, "project_id": project_id,
                     "feed_post_id": feed_post_id},
            at=now, actor_uid=teacher_uid,
        )

    return {
        "submission_id": submission_id,
        "status": K.STATUS_APPROVED,
        "feedback_vi": final_feedback,
        "feed_post_id": feed_post_id,
        "vdc_pass": bool(vdc_pass) if vdc_pass is not None else None,
    }


# ── GET /feed (mọi vai đăng nhập) ────────────────────────────────────────────


def feed(db: Any) -> dict[str, Any]:
    rows = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection(_FEED).stream()
    ]
    rows.sort(key=lambda r: str(r.get("at", "")), reverse=True)
    posts = [
        {
            "id": r["id"],
            "student_uid": r.get("student_uid", ""),
            "ten_hien_thi": r.get("ten_hien_thi", "") or r.get("student_uid", ""),
            "project_title_vi": r.get("project_title_vi", "") or "",
            "photo_url": photo_url(str(r.get("photo_path", ""))),
            "feedback_vi": r.get("feedback_vi", "") or "",
            "at": str(r.get("at", "")),
        }
        for r in rows
    ]
    return {"posts": posts}


# ── Media: kiểm quyền xem ảnh sản phẩm (chính chủ / teacher / admin) ──────────


def find_submission_by_photo(db: Any, filename: str) -> Optional[dict[str, Any]]:
    """Tra bài nộp theo tên file ảnh (để media router kiểm chính chủ)."""
    base = safe_basename(filename)
    for s in db.collection(_SUBMISSIONS).where("photo_path", "==", base).stream():
        return {**(s.to_dict() or {}), "id": s.id}
    return None
