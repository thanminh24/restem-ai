"""Service Learning flow P3 — orchestration trên nền P1 (content) + P2 (reco).

TÁI DÙNG bằng import, KHÔNG copy logic (spec P3 workstream A):
- Chấm quiz: ``backend.content.router.grade_quiz`` (đối chiếu answer_keys
  server-side — client không bao giờ cầm đáp án).
- Elo per-skill: ``backend.reco.learner_model.apply_observation``.
- Đồng hồ hiệu lực (đồng hồ ảo Demo Panel): ``backend.reco.service
  .get_effective_now`` — streak/XP-ngày ĐI THEO đồng hồ ảo (D9).
- Chọn nội dung/mở khóa lesson: ``backend.reco.rule_engine``
  (``select_content``, ``unlocked_lesson_ids``, ``evaluate``).
- Ngữ cảnh engine: ``backend.reco.service._load_ctx`` (helper nội bộ P2 —
  dùng chung có chủ đích để không chép lại các query nạp ngữ cảnh).

Chống gian lận: MỌI số (score, XP, level, streak, mastery) server tính;
body client có score/xp bị BỎ QUA từ tầng schema router.

Ghi chú DemoFirestore: không có orderBy → leaderboard đọc hết + sort trong
service; bản Firestore thật thay bằng ``orderBy('xp_total', DESC).limit(10)``.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.content import service as content_service
from backend.content.router import grade_quiz as content_grade_quiz
from backend.content.schemas import QuizGradeRequest
from backend.learn import assistant_lines
from backend.learn import badges as badges_mod
from backend.learn import constants as L
from backend.learn import streak_service, xp_service
from backend.learn.badges import BADGE_KHONG_BO_CUOC
from backend.learn.events import append_event
from backend.reco import constants as RC
from backend.reco import rule_engine
from backend.reco import service as reco_service
from backend.reco.learner_model import apply_observation, coerce_mastery
from backend.reco.logs import build_log_entry, write_log
from backend.shared.auth import CurrentUser

logger = logging.getLogger(__name__)

_QUIZ_EVENT_TYPES = ("quiz_result", "quiz_submit")


# ── Helpers thời gian / truy vấn nhỏ ─────────────────────────────────────────


def _day_of(iso: str) -> str:
    """YYYY-MM-DD từ timestamp ISO (theo múi giờ ghi trong chuỗi)."""
    return streak_service.effective_day(iso).isoformat()


def _ts(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _student_events(db: Any, student_uid: str) -> list[dict[str, Any]]:
    return [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection("events").where("student_uid", "==", student_uid).stream()
    ]


def _published_lessons(db: Any) -> list[dict[str, Any]]:
    return [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection("lessons").where("status", "==", "published").stream()
    ]


def _touch_last_active(db: Any, student_uid: str, now: str) -> None:
    db.collection("learner_profiles").document(student_uid).set(
        {"last_active_at": now, "updated_at": now}, merge=True
    )


def _unit_stats(events: list[dict[str, Any]], now: str) -> dict[str, Any]:
    """Tiến độ hôm nay + quiz_due từ events (unit tính THEO item riêng biệt)."""
    today = _day_of(now)
    unit_events = [e for e in events if e.get("type") == "unit_done"]
    seen_today: dict[str, int] = {}
    for ev in unit_events:
        at = ev.get("at")
        if not isinstance(at, str):
            continue
        try:
            day = _day_of(at)
        except ValueError:
            continue
        if day != today:
            continue
        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        item_id = str(payload.get("item_id") or "")
        est = payload.get("est_minutes")
        est_int = int(est) if isinstance(est, (int, float)) and not isinstance(est, bool) else 0
        if item_id not in seen_today:
            seen_today[item_id] = est_int

    quiz_ats = [
        _ts(e.get("at")) for e in events if e.get("type") in _QUIZ_EVENT_TYPES
    ]
    quiz_ats = [t for t in quiz_ats if t is not None]
    last_quiz = max(quiz_ats) if quiz_ats else None
    since_quiz: set[str] = set()
    for ev in unit_events:
        t = _ts(ev.get("at"))
        if t is None or (last_quiz is not None and t <= last_quiz):
            continue
        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        item_id = str(payload.get("item_id") or "")
        if item_id:
            since_quiz.add(item_id)

    return {
        "units": len(seen_today),
        "minutes": sum(seen_today.values()),
        "units_since_quiz": len(since_quiz),
        "quiz_due": len(since_quiz) >= L.QUIZ_DUE_UNITS,
    }


# ── GET /today ───────────────────────────────────────────────────────────────


def get_today(
    db: Any, student_uid: str, *, now: Optional[str] = None, course_id: Optional[str] = None
) -> dict[str, Any]:
    """"Hôm nay của em" — gộp đề xuất P2 (một bài duy nhất) + tiến độ + XP/streak."""
    now = now or reco_service.get_effective_now(db)
    profile = reco_service.get_profile(db, student_uid)
    next_reco = reco_service.get_next(db, student_uid, now=now, course_id=course_id)
    stats = _unit_stats(_student_events(db, student_uid), now)

    xp_total = xp_service.coerce_xp(profile.get("xp_total"))
    streak_days = xp_service.coerce_xp(profile.get("streak_days"))
    badges = profile.get("badges")
    badges = [b for b in badges if isinstance(b, str)] if isinstance(badges, list) else []

    return {
        "student_uid": student_uid,
        "assistant_line": assistant_lines.greeting(now, streak_days),
        "next": next_reco,
        "progress_today": {"units": stats["units"], "minutes": stats["minutes"]},
        "xp_total": xp_total,
        "level": xp_service.level_for_xp(xp_total),
        "streak_days": streak_days,
        "badges": badges,
        "quiz_due": stats["quiz_due"],
    }


# ── POST /unit-done ──────────────────────────────────────────────────────────


def unit_done(db: Any, student_uid: str, item_id: str,
              *, now: Optional[str] = None) -> dict[str, Any]:
    """Hoàn thành 1 đơn vị: item PHẢI published + thuộc lesson đã mở (403 nếu
    không) — event append-only + XP idempotent theo (uid, item, ngày hiệu lực)."""
    now = now or reco_service.get_effective_now(db)
    snap = db.collection("content_items").document(item_id).get()
    if not snap.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy nội dung: {item_id}",
        )
    item = snap.to_dict() or {}
    if item.get("status") != "published":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nội dung này chưa được xuất bản — chỉ bài đã duyệt mới tính "
                   "vào tiến độ của em (bất biến I2)",
        )
    profile = reco_service.get_profile(db, student_uid)
    unlocked = rule_engine.unlocked_lesson_ids(profile, _published_lessons(db))
    if item.get("lesson_id") not in unlocked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Bài này thuộc phần em chưa mở khóa — mình học theo lộ trình nhé",
        )

    day = _day_of(now)
    xp = xp_service.award_xp(
        db, student_uid=student_uid, delta=L.XP_UNIT_DONE,
        reason="lesson_unit_done", ref=f"{item_id}__{day}", at=now,
    )
    est = item.get("est_minutes")
    append_event(
        db, student_uid=student_uid, event_type="unit_done",
        payload={
            "item_id": item_id,
            "lesson_id": item.get("lesson_id"),
            "type": item.get("type"),
            "est_minutes": est if isinstance(est, (int, float)) else 0,
        },
        at=now, actor_uid=student_uid,
    )
    _touch_last_active(db, student_uid, now)

    # Huy hiệu "Không bỏ cuộc": vừa hoàn thành một bài 🟢 củng cố mà nhánh
    # <40% trước đó đề xuất (kịch bản Minh M7 — đường unit thay vì quiz lại).
    badge = None
    variant = item.get("variant") if isinstance(item.get("variant"), dict) else {}
    if variant.get("difficulty") == "cung_co":
        badge = _maybe_award_khong_bo_cuoc(db, student_uid, now=now)

    stats = _unit_stats(_student_events(db, student_uid), now)
    return {
        "item_id": item_id,
        "xp_delta": xp["xp_delta"],
        "xp_total": xp["xp_total"],
        "level": xp["level"],
        "progress_today": {"units": stats["units"], "minutes": stats["minutes"]},
        "quiz_due": stats["quiz_due"],
        "badge_awarded": badge,
        "assistant_line": assistant_lines.unit_done_line(stats["units"]),
    }


# ── GET /quiz/next ───────────────────────────────────────────────────────────


def _desired_difficulty(profile: dict[str, Any], concept_tags: list[str]) -> str:
    """Biến thể quiz theo hồ sơ: yếu nhất <0.4 → 🟢; tất cả ≥0.85 → 🔴; thiếu
    dữ liệu → 🟡 (refs §1: không đoán mò)."""
    mastery = profile.get("mastery") if isinstance(profile.get("mastery"), dict) else {}
    observed = [coerce_mastery(mastery[t]) for t in concept_tags if t in mastery]
    if not observed:
        return "chuan"
    weakest = min(observed)
    if weakest < RC.THRESH_WEAK:
        return "cung_co"
    if weakest >= RC.THRESH_STRONG:
        return "thu_thach"
    return "chuan"


def _attempted_item_ids_today(db: Any, student_uid: str, now: str) -> set[str]:
    today = _day_of(now)
    out: set[str] = set()
    for s in db.collection("attempts").where("student_uid", "==", student_uid).stream():
        row = s.to_dict() or {}
        at = row.get("at")
        if not isinstance(at, str):
            continue
        try:
            if _day_of(at) == today and isinstance(row.get("item_id"), str):
                out.add(row["item_id"])
        except ValueError:
            continue
    return out


def quiz_next(db: Any, student_uid: str, lesson_id: str,
              *, now: Optional[str] = None) -> dict[str, Any]:
    """Chọn 1 quiz published đúng biến thể theo hồ sơ — JSON KHÔNG đáp án.

    Ưu tiên "phiên bản khác cùng skill" (loại quiz đã làm hôm nay nếu còn
    lựa chọn khác) — đúng nhánh RETRY của sơ đồ rẽ nhánh refs §5.
    """
    now = now or reco_service.get_effective_now(db)
    lesson_snap = db.collection("lessons").document(lesson_id).get()
    lesson = (lesson_snap.to_dict() or {}) if lesson_snap.exists else None
    if not lesson or lesson.get("status") != "published":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy bài học: {lesson_id}",
        )
    profile = reco_service.get_profile(db, student_uid)
    unlocked = rule_engine.unlocked_lesson_ids(profile, _published_lessons(db))
    if lesson_id not in unlocked:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Phần này em chưa mở khóa — hoàn thành phần trước đã nhé",
        )

    pool = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection("content_items")
        .where("lesson_id", "==", lesson_id).where("status", "==", "published")
        .where("type", "==", "quiz").stream()
    ]
    if not pool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Bài học này chưa có quiz — báo đội content bổ sung",
        )

    tags = lesson.get("concept_tags")
    tags = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
    desired = _desired_difficulty(profile, tags)

    attempted = _attempted_item_ids_today(db, student_uid, now)
    exclude = tuple(attempted) if any(i["id"] not in attempted for i in pool) else ()
    item, gap = rule_engine.select_content(
        pool, difficulty=desired, types=["quiz"], exclude_ids=exclude,
    )
    if item is None:  # pool khác rỗng nên nhánh này chỉ xảy ra khi dữ liệu hỏng
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Không chọn được quiz phù hợp — báo đội content kiểm tra",
        )
    variant = item.get("variant") if isinstance(item.get("variant"), dict) else {}
    return {
        "item_id": item["id"],
        "lesson_id": lesson_id,
        "variant": variant,
        "variant_label": RC.VARIANT_LABELS.get(
            variant.get("difficulty"), variant.get("difficulty")
        ),
        "est_minutes": item.get("est_minutes") or 0,
        # Phòng thủ 2 lớp: payload quiz vốn không chứa đáp án (bất biến P1),
        # strip thêm lần nữa trước khi trả cho học sinh.
        "payload": content_service.strip_answer_fields(item.get("payload") or {}),
        "content_gap": bool(gap),
    }


# ── POST /quiz/submit ────────────────────────────────────────────────────────


def _quiz_score_pct_from_log(entry: dict[str, Any]) -> Optional[float]:
    """% điểm từ inputs.quiz_score dạng "1/4" hoặc "25%" của một log."""
    inputs = entry.get("inputs") if isinstance(entry.get("inputs"), dict) else {}
    raw = inputs.get("quiz_score")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        if raw.endswith("%"):
            return float(raw[:-1])
        n, m = raw.split("/", 1)
        return float(n) / float(m) * 100.0 if float(m) else None
    except (ValueError, ZeroDivisionError):
        return None


def _maybe_award_khong_bo_cuoc(
    db: Any, student_uid: str, *, now: str, exclude_log_id: Optional[str] = None
) -> Optional[dict[str, Any]]:
    """Trao "Không bỏ cuộc" khi nhánh củng cố sau <40% vừa được hoàn thành.

    Điều kiện "đang có nhánh củng cố treo": log quiz gần nhất (trigger
    quiz_result/quiz_submit, bỏ qua log vừa ghi của lần nộp hiện tại) có band
    <40% — tức lần rẽ trước là REM. Sang QUIZ_NEXT/QUIZ_STD rồi thì thôi.
    """
    for entry in reco_service.list_logs(db, student_uid, limit=20):
        if exclude_log_id and entry.get("id") == exclude_log_id:
            continue
        if entry.get("trigger_event") not in _QUIZ_EVENT_TYPES:
            continue
        pct = _quiz_score_pct_from_log(entry)
        if pct is not None and pct < L.QUIZ_BAND_MID_PCT:
            return badges_mod.award_badge(
                db, student_uid=student_uid, badge_id=BADGE_KHONG_BO_CUOC, at=now
            )
        return None  # log quiz gần nhất không phải nhánh <40% → không treo
    return None


def _restrict_rules(config: dict[str, dict], keep: set[str]) -> dict[str, dict]:
    """Chỉ bật các rule trong ``keep`` (+ R0 tôn trọng override, R11 fallback)."""
    keep = keep | {RC.RULE_R0, RC.RULE_R11}
    return {rid: {**cfg, "enabled": rid in keep} for rid, cfg in config.items()}


async def _require_open_lesson(db: Any, student_uid: str, item_id: str) -> None:
    """Chặn quiz của bài chưa mở khóa TRƯỚC khi chấm.

    item_id đến thẳng từ client: chấm rồi mới gác thì chỉ cần biết id là cộng
    được Elo/XP cho phần chưa học tới.
    """
    item = await content_service.get_item_or_404(item_id)
    lesson_id = item.get("lesson_id")
    if not lesson_id:
        return
    profile = reco_service.get_profile(db, student_uid)
    if lesson_id not in rule_engine.unlocked_lesson_ids(profile, _published_lessons(db)):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Phần này em chưa mở khóa — hoàn thành phần trước đã nhé",
        )


def _quiz_difficulty(item: dict[str, Any]) -> str:
    """Độ khó của quiz; giá trị lạ hoặc thiếu thì coi là "chuan"."""
    variant = item.get("variant")
    difficulty = variant.get("difficulty") if isinstance(variant, dict) else None
    return difficulty if difficulty in RC.DIFFICULTY_RATING else "chuan"


def _skill_by_question(item: dict[str, Any]) -> tuple[dict[int, Any], Optional[str]]:
    """Kỹ năng của từng câu theo idx, và kỹ năng mặc định của cả quiz."""
    skills = item.get("skill")
    default = next((s for s in skills if isinstance(s, str)), None) if isinstance(skills, list) else None
    payload = item.get("payload")
    questions = payload.get("questions") if isinstance(payload, dict) else None
    by_idx = {
        q["idx"]: q.get("concept_tag")
        for q in questions or []
        if isinstance(q, dict) and isinstance(q.get("idx"), int)
    }
    return by_idx, default


def _update_mastery(
    db: Any, student_uid: str, item: dict[str, Any],
    per_question: list[dict[str, Any]], now: str,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, float]]:
    """Cập nhật Elo từng kỹ năng và lưu hồ sơ.

    Returns:
        Hồ sơ mới, các câu đã tính điểm kỹ năng, và mastery trước/sau của kỹ
        năng đầu tiên (rỗng khi quiz không gắn kỹ năng nào).
    """
    difficulty = _quiz_difficulty(item)
    skill_by_idx, default_skill = _skill_by_question(item)
    profile = reco_service.get_profile(db, student_uid)
    rows: list[dict[str, Any]] = []
    mastery: dict[str, float] = {}
    for row in per_question:
        skill = skill_by_idx.get(row["idx"]) or default_skill
        if not isinstance(skill, str) or not skill:
            continue
        if not rows:
            known = profile.get("mastery")
            before = coerce_mastery(known.get(skill)) if isinstance(known, dict) else 0.0
            mastery["mastery_before"] = round(before, 4)
        outcome = 1.0 if row["dung"] else 0.0
        profile = apply_observation(profile, skill, outcome, difficulty, now=now)
        rows.append({"idx": row["idx"], "skill": skill, "correct": bool(row["dung"]),
                     "difficulty": difficulty})
    if rows:
        after = coerce_mastery(profile["mastery"].get(rows[0]["skill"]))
        mastery["mastery_after"] = round(after or 0.0, 4)
    profile["last_active_at"] = now
    profile["updated_at"] = now
    db.collection("learner_profiles").document(student_uid).set(profile, merge=True)
    return profile, rows, mastery


def _record_attempt(
    db: Any, student_uid: str, attempt: dict[str, Any], event_payload: dict[str, Any], now: str,
) -> dict[str, Any]:
    """Ghi lượt làm bài và event quiz_result (append-only); trả về event đó."""
    db.collection("attempts").document().set(
        {"student_uid": student_uid, "kind": "quiz", "at": now, **attempt}
    )
    append_event(
        db, student_uid=student_uid, event_type="quiz_result",
        payload=event_payload, at=now, actor_uid=student_uid,
    )
    return {"student_uid": student_uid, "type": "quiz_result",
            "payload": event_payload, "at": now}


def _choose_branch(
    db: Any, profile: dict[str, Any], band: str,
    trigger_event: dict[str, Any], extra_inputs: dict[str, Any],
) -> tuple[Any, str]:
    """Chọn bước tiếp theo bằng bộ luật và ghi một bản ghi recommendation_logs.

    Band thấp chạy bộ luật đầy đủ; hai band trên chỉ xét luật của nhánh mình.
    """
    student_uid, now = trigger_event["student_uid"], trigger_event["at"]
    ctx = reco_service._load_ctx(
        db, student_uid, now,
        trigger_event=trigger_event, extra_inputs=extra_inputs, profile=profile,
    )
    only = {L.BAND_HIGH: RC.RULE_QUIZ_NEXT, L.BAND_MID: RC.RULE_QUIZ_STD}.get(band)
    if only:
        ctx["rules_config"] = _restrict_rules(ctx["rules_config"], {only})
    result = rule_engine.evaluate(ctx)
    log_id = write_log(db, build_log_entry(
        student_id=student_uid,
        timestamp=now,
        trigger_event="quiz_result",
        inputs=result.inputs,
        rule_fired=result.rule_fired,
        content_id=result.content_id,
        variant=result.variant,
        reason_vi=result.reason_vi,
        teacher_override=result.teacher_override,
        content_gap=result.content_gap,
        flag=result.flag,
    ))
    return result, log_id


def _reward_quiz(
    db: Any, student_uid: str, item_id: str, band: str, log: tuple[str, str],
) -> dict[str, Any]:
    """Cộng XP và xét huy hiệu "Không bỏ cuộc".

    XP idempotent theo (uid, item, ngày) — nộp lại không cộng đôi. ``log`` là
    (log_id, thời điểm) của nhánh vừa chọn.
    """
    log_id, now = log
    xp = xp_service.award_xp(
        db, student_uid=student_uid, delta=L.XP_QUIZ_BY_BAND[band],
        reason="quiz_pass", ref=f"{item_id}__{_day_of(now)}", at=now,
    )
    badge = None
    if band != L.BAND_LOW:
        badge = _maybe_award_khong_bo_cuoc(db, student_uid, now=now, exclude_log_id=log_id)
    return {"xp_delta": xp["xp_delta"], "xp_total": xp["xp_total"],
            "level": xp["level"], "badge_awarded": badge}


async def submit_quiz(
    db: Any, user: CurrentUser, item_id: str, answers: list[Any],
    *, now: Optional[str] = None,
) -> dict[str, Any]:
    """Chấm trên server, cập nhật kỹ năng, rồi rẽ nhánh theo điểm (≥80, 40–79, <40)."""
    now = now or reco_service.get_effective_now(db)
    await _require_open_lesson(db, user.uid, item_id)
    grade = await content_grade_quiz(item_id, QuizGradeRequest(answers=answers), user)
    score_pct = int(grade.score)
    per_question = [
        {"idx": q.idx, "dung": q.dung, "explain_vi": q.explain_vi} for q in grade.per_question
    ]
    item = await content_service.get_item_or_404(item_id)
    profile, rows, mastery = _update_mastery(db, user.uid, item, per_question, now)

    n_total, n_correct = len(per_question), sum(1 for r in per_question if r["dung"])
    event = _record_attempt(
        db, user.uid,
        {"item_id": item_id, "answers": list(answers), "score_pct": score_pct},
        {"content_id": item_id, "lesson_id": item.get("lesson_id"),
         "n_correct": n_correct, "n_total": n_total, "questions": rows},
        now,
    )
    band = L.quiz_band(score_pct)
    quiz_score = f"{n_correct}/{n_total}" if n_total else f"{score_pct}%"
    result, log_id = _choose_branch(db, profile, band, event, {"quiz_score": quiz_score, **mastery})
    reward = _reward_quiz(db, user.uid, item_id, band, (log_id, now))
    branch = {L.BAND_HIGH: L.BRANCH_NEXT, L.BAND_MID: L.BRANCH_STD, L.BAND_LOW: L.BRANCH_REM}[band]
    logger.info("Quiz %s của %s: %d%% → nhánh %s (rule %s, log %s)",
                item_id, user.uid, score_pct, branch, result.rule_fired, log_id)
    return {
        "item_id": item_id, "score_pct": score_pct, "per_question": per_question, "branch": branch,
        "next": {"content_id": result.content_id, "variant": result.variant,
                 "reason_vi": result.reason_vi, "rule_fired": result.rule_fired},
        "assistant_line": assistant_lines.quiz_line(band), "log_id": log_id, **reward,
    }


# ── POST /login-ping ─────────────────────────────────────────────────────────


def login_ping(db: Any, student_uid: str, *, now: Optional[str] = None) -> dict[str, Any]:
    """Điểm danh: XP ngày idempotent + streak/freeze/badge theo now HIỆU LỰC."""
    now = now or reco_service.get_effective_now(db)
    profile = reco_service.get_profile(db, student_uid)
    outcome = streak_service.apply_login(profile, now)
    db.collection("learner_profiles").document(student_uid).set(
        {**outcome.profile_updates(), "last_active_at": now, "updated_at": now},
        merge=True,
    )
    day = _day_of(now)
    xp = xp_service.award_xp(
        db, student_uid=student_uid, delta=L.XP_LOGIN_DAILY,
        reason="login_daily", ref=day, at=now,
    )
    append_event(
        db, student_uid=student_uid, event_type="login",
        payload={"day": day, "streak_days": outcome.streak_days,
                 "freeze_used": outcome.freeze_used},
        at=now, actor_uid=student_uid,
    )

    badge_awarded = None
    for badge_id in outcome.new_badges:
        awarded = badges_mod.award_badge(
            db, student_uid=student_uid, badge_id=badge_id, at=now
        )
        if awarded and badge_awarded is None:
            badge_awarded = awarded

    comeback = outcome.days_absent >= L.STREAK_COMEBACK_DAYS
    if badge_awarded:
        line = assistant_lines.badge_line(badge_awarded["ten_vi"])
    else:
        line = assistant_lines.login_line(
            outcome.streak_days, comeback=comeback, freeze_used=outcome.freeze_used
        )
    totals = xp_service.get_totals(db, student_uid)
    return {
        "streak_days": outcome.streak_days,
        "streak_freezes": outcome.streak_freezes,
        "freeze_used": outcome.freeze_used,
        "xp_delta": xp["xp_delta"],
        "xp_total": totals["xp_total"],
        "level": totals["level"],
        "badge_awarded": badge_awarded,
        "assistant_line": line,
    }


# ── GET /leaderboard ─────────────────────────────────────────────────────────


def leaderboard(db: Any, *, me_uid: Optional[str],
                top_n: int = L.LEADERBOARD_TOP_N) -> dict[str, Any]:
    """BXH XP-nỗ-lực: top N + hạng của em — CHỈ xp/level/streak, KHÔNG BAO GIỜ
    điểm quiz hay mastery (ma trận "ai thấy gì" refs §7).

    Sort trong service vì DemoFirestore không có orderBy; bản Firestore thật
    dùng ``orderBy('xp_total', DESC).limit(top_n)`` + đếm hạng phía server.
    """
    rows: list[dict[str, Any]] = []
    for snap in db.collection("learner_profiles").stream():
        data = snap.to_dict() or {}
        xp_total = xp_service.coerce_xp(data.get("xp_total"))
        name = data.get("display_name")
        if not isinstance(name, str) or not name.strip():
            # Identity/profile data belongs to users; learner_profiles only
            # stores learning state. Resolve the safe public name server-side
            # so the normal registration flow does not expose an opaque uid.
            user_snap = db.collection("users").document(snap.id).get()
            user_data = (user_snap.to_dict() or {}) if user_snap.exists else {}
            name = user_data.get("display_name") or user_data.get("displayName")
        rows.append({
            "student_uid": snap.id,
            "ten_hien_thi": name.strip() if isinstance(name, str) and name.strip() else snap.id,
            "xp_total": xp_total,
            "level": xp_service.level_for_xp(xp_total),
            "streak_days": xp_service.coerce_xp(data.get("streak_days")),
        })
    rows.sort(key=lambda r: (-r["xp_total"], r["student_uid"]))

    me = None
    if me_uid:
        for rank, row in enumerate(rows, start=1):
            if row["student_uid"] == me_uid:
                me = {**row, "rank": rank}
                break
    return {"top": rows[:max(1, int(top_n))], "me": me}
