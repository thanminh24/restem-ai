"""Service P2 — nạp ngữ cảnh từ Firestore, chạy engine, ghi event/log/profile.

Ranh giới trách nhiệm:
- ``rule_engine``/``learner_model`` thuần logic, KHÔNG chạm DB/đồng hồ.
- Service này là NƠI DUY NHẤT của reco đọc/ghi Firestore; timestamp lấy từ
  ``get_effective_now`` (shared/timeutil + đồng hồ ảo ``demo_state/clock`` của
  Demo Panel — hợp đồng với injector workstream C: ``fixed_now_iso`` hoặc
  ``offset_seconds``).
- rules_config nạp: DEFAULT nội bộ → ``db/seed/rules_config.json`` (C seed từ
  bảng refs) → collection ``rules_config`` trong DB (đè theo từng ruleId).
- Query viết trong giới hạn DemoFirestore: collection/document/set/update/get/
  where==/stream — sort/limit làm phía Python.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from backend.reco import constants as C
from backend.reco import rule_engine
from backend.reco.learner_model import apply_observation, coerce_mastery
from backend.reco.logs import build_log_entry, write_log
from backend.reco.rule_engine import RuleResult
from backend.shared.timeutil import now_iso, plus_hours

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
RULES_CONFIG_SEED_PATH = _REPO_ROOT / "db" / "seed" / "rules_config.json"

_RECENT_LOGS_FOR_ENGINE = 10


# ── Đồng hồ hiệu dụng (thật + đồng hồ ảo demo) ───────────────────────────────


def get_effective_now(db: Any) -> str:
    """now ISO — tôn trọng đồng hồ ảo ``demo_state/clock`` nếu có.

    Hợp đồng với Demo Panel/injector (C): doc ``demo_state/clock`` với
    ``fixed_now_iso`` (ISO string, thắng tuyệt đối), ``offset_seconds``
    (cộng vào giờ thật) hoặc ``offset_days`` (đơn vị của
    ``backend.admin.demo.set_virtual_clock`` — sửa tích hợp P2: injector C
    ghi ``offset_days``, engine A phải đọc được).
    """
    base = now_iso()
    snap = db.collection("demo_state").document("clock").get()
    if not snap.exists:
        return base
    data = snap.to_dict() or {}
    fixed = data.get("fixed_now_iso")
    if isinstance(fixed, str) and _parse_ok(fixed):
        return fixed
    offset = data.get("offset_seconds")
    if isinstance(offset, (int, float)) and not isinstance(offset, bool):
        return plus_hours(base, float(offset) / 3600.0)
    offset_days = data.get("offset_days")
    if isinstance(offset_days, (int, float)) and not isinstance(offset_days, bool):
        return plus_hours(base, float(offset_days) * 24.0)
    return base


def _parse_ok(iso: str) -> bool:
    try:
        datetime.fromisoformat(iso)
        return True
    except ValueError:
        return False


def _is_after(at: Any, now: str) -> bool:
    """True khi ``at`` là timestamp hợp lệ và SAU ``now`` (naive coi như UTC)."""
    if not isinstance(at, str) or not at:
        return False
    try:
        at_dt = datetime.fromisoformat(at)
        now_dt = datetime.fromisoformat(now)
    except ValueError:
        return False
    if at_dt.tzinfo is None:
        at_dt = at_dt.replace(tzinfo=timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    return at_dt > now_dt


# ── Nạp dữ liệu ──────────────────────────────────────────────────────────────


def load_rules_config(db: Any) -> dict[str, dict]:
    """DEFAULT nội bộ → seed file (nếu có) → DB (nếu có) — đè theo ruleId."""
    provided: dict[str, dict] = {}
    if RULES_CONFIG_SEED_PATH.is_file():
        try:
            raw = json.loads(RULES_CONFIG_SEED_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                provided.update({k: v for k, v in raw.items() if isinstance(v, dict)})
        except (OSError, ValueError) as exc:
            logger.warning("Không đọc được %s (%s) — dùng DEFAULT_RULES_CONFIG",
                           RULES_CONFIG_SEED_PATH, exc)
    for snap in db.collection("rules_config").stream():
        data = snap.to_dict()
        if isinstance(data, dict):
            provided[snap.id] = data
    return rule_engine.merged_rules_config(provided)


def _docs(db: Any, collection: str, field: str, value: Any) -> list[dict[str, Any]]:
    out = []
    for snap in db.collection(collection).where(field, "==", value).stream():
        data = snap.to_dict() or {}
        out.append({**data, "id": snap.id})
    return out


def get_profile(db: Any, student_uid: str) -> dict[str, Any]:
    snap = db.collection("learner_profiles").document(student_uid).get()
    return (snap.to_dict() or {}) if snap.exists else {}


def list_logs(db: Any, student_uid: str, limit: int = 20) -> list[dict[str, Any]]:
    """Log đề xuất mới nhất trước — sort Python (DemoFirestore không orderBy)."""
    rows = _docs(db, "recommendation_logs", "student_id", student_uid)
    rows.sort(key=lambda r: str(r.get("timestamp", "")), reverse=True)
    return rows[: max(1, int(limit))]


def _load_ctx(
    db: Any,
    student_uid: str,
    now: str,
    *,
    trigger_event: Optional[dict[str, Any]] = None,
    extra_inputs: Optional[dict[str, Any]] = None,
    profile: Optional[dict[str, Any]] = None,
    events: Optional[list[dict[str, Any]]] = None,
    course_id: Optional[str] = None,
) -> dict[str, Any]:
    published_items = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection("content_items").where("status", "==", "published").stream()
    ]
    lessons = [
        {**(s.to_dict() or {}), "id": s.id}
        for s in db.collection("lessons").where("status", "==", "published").stream()
    ]
    # Scope candidates to the requested course (learn/today?course_id=) so
    # rules R0-R12 never see — and can never recommend — another course's
    # content; the rule logic itself stays untouched, it just gets a smaller
    # candidate pool.
    if course_id:
        published_items = [c for c in published_items if c.get("course_id") == course_id]
        lessons = [l for l in lessons if l.get("course_id") == course_id]
    if events is None:
        events = _docs(db, "events", "student_uid", student_uid)
    # Đồng hồ ảo demo (D9): sự kiện SAU ``now`` hiệu lực chưa xảy ra — injector
    # bơm cả chuỗi persona quanh mốc now rồi "tua" đồng hồ đi qua từng bước;
    # engine chỉ được thấy những gì đã diễn ra tại thời điểm đó.
    events = [e for e in events if not _is_after(e.get("at"), now)]
    return {
        "profile": profile if profile is not None else get_profile(db, student_uid),
        "events": events,
        "now": now,
        "content_bank": published_items,
        "lessons": lessons,
        "overrides": _docs(db, "teacher_overrides", "student_uid", student_uid),
        "rules_config": load_rules_config(db),
        "recent_logs": list_logs(db, student_uid, limit=_RECENT_LOGS_FOR_ENGINE),
        "trigger_event": trigger_event,
        "extra_inputs": extra_inputs or {},
    }


# ── GET /next ────────────────────────────────────────────────────────────────


def _result_payload(
    student_uid: str,
    result: RuleResult,
    log_id: Optional[str],
    *,
    placement_done: Optional[bool] = None,
) -> dict[str, Any]:
    content = result.content if isinstance(result.content, dict) else {}
    title = content.get("title_vi") or content.get("title")
    return {
        "student_uid": student_uid,
        "rule_fired": result.rule_fired,
        "content_id": result.content_id,
        "lesson_id": content.get("lesson_id") if isinstance(content.get("lesson_id"), str) else None,
        "variant": result.variant,
        "reason_vi": result.reason_vi,
        "content_gap": result.content_gap,
        "flag": result.flag,
        "skill": result.skill,
        "title_vi": title if isinstance(title, str) else None,
        "placement_done": placement_done,
        "log_id": log_id,
    }


def _latest_scored_inputs(events: list[dict[str, Any]]) -> dict[str, Any]:
    """inputs quiz_score/avg_time_per_q từ sự kiện CÓ ĐIỂM gần nhất (≤ now).

    GET /next không có trigger event — snapshot §5.4 vẫn nên mang điểm quiz
    gần nhất (mẫu refs §4: quiz_score "1/4", avg_time_per_q "210s").
    """
    rows = sorted(events, key=lambda e: str(e.get("at", "")))
    for ev in reversed(rows):
        payload = ev.get("payload")
        quiz_score = rule_engine._fmt_quiz_score(payload)
        avg_time = rule_engine._fmt_avg_time(payload)
        if quiz_score is None and avg_time is None:
            continue
        out: dict[str, Any] = {}
        if quiz_score is not None:
            out["quiz_score"] = quiz_score
        if avg_time is not None:
            out["avg_time_per_q"] = avg_time
        return out
    return {}


def get_next(
    db: Any, student_uid: str, *, now: Optional[str] = None, course_id: Optional[str] = None
) -> dict[str, Any]:
    """Chạy engine trên profile + events → đề xuất + LUÔN ghi log §5.4."""
    now = now or get_effective_now(db)
    ctx = _load_ctx(db, student_uid, now, course_id=course_id)
    ctx["extra_inputs"] = _latest_scored_inputs(ctx["events"])
    result = rule_engine.evaluate(ctx)
    entry = build_log_entry(
        student_id=student_uid,
        timestamp=now,
        trigger_event="get_next",
        inputs=result.inputs,
        rule_fired=result.rule_fired,
        content_id=result.content_id,
        variant=result.variant,
        reason_vi=result.reason_vi,
        teacher_override=result.teacher_override,
        content_gap=result.content_gap,
        flag=result.flag,
    )
    log_id = write_log(db, entry)
    profile = ctx.get("profile") or {}
    placement_done = profile.get("placement_done")
    return _result_payload(
        student_uid, result, log_id,
        placement_done=placement_done if isinstance(placement_done, bool) else None,
    )


# ── POST /events ─────────────────────────────────────────────────────────────


def _observations(event_type: str, payload: dict[str, Any]) -> list[tuple[str, float, str]]:
    """Trích (skill, score, difficulty) từ payload — chỉ với event mang điểm."""
    if event_type not in C.ELO_EVENT_TYPES:
        return []
    default_diff = payload.get("difficulty")
    if default_diff not in C.DIFFICULTY_RATING:
        default_diff = "chuan"
    out: list[tuple[str, float, str]] = []
    questions = payload.get("questions")
    if isinstance(questions, list) and questions:
        for q in questions:
            if not isinstance(q, dict):
                continue
            skill = q.get("skill") or payload.get("skill")
            score = rule_engine._question_score(q)
            if isinstance(skill, str) and score is not None:
                diff = q.get("difficulty")
                out.append((skill, score,
                            diff if diff in C.DIFFICULTY_RATING else default_diff))
        return out
    score = rule_engine.event_score(payload)
    if score is None:
        return []
    skills = payload.get("skills") if isinstance(payload.get("skills"), list) else None
    if not skills:
        skills = [payload.get("skill")]
    for skill in skills:
        if isinstance(skill, str) and skill:
            out.append((skill, score, default_diff))
    return out


def _update_streak(profile: dict[str, Any], at_iso: str) -> dict[str, Any]:
    """Chuỗi ngày học: cùng ngày giữ nguyên, hôm kế tiếp +1, đứt quãng về 1."""
    out = dict(profile)
    prev = out.get("last_active_at")
    try:
        prev_day: Optional[date] = datetime.fromisoformat(str(prev)).date()
    except (TypeError, ValueError):
        prev_day = None
    try:
        cur_day = datetime.fromisoformat(at_iso).date()
    except ValueError:
        cur_day = datetime.now(timezone.utc).date()
    streak = out.get("streak_days")
    streak = int(streak) if isinstance(streak, (int, float)) and streak > 0 else 0
    if prev_day is None or streak == 0:
        out["streak_days"] = max(streak, 1)
    elif cur_day == prev_day:
        out["streak_days"] = streak
    elif (cur_day - prev_day).days == 1:
        out["streak_days"] = streak + 1
    else:
        out["streak_days"] = 1
    out["last_active_at"] = at_iso
    return out


def record_event(
    db: Any,
    *,
    student_uid: str,
    event_type: str,
    payload: Optional[dict[str, Any]] = None,
    at: Optional[str] = None,
    actor_uid: str = "",
    run_engine: bool = True,
) -> dict[str, Any]:
    """Ghi event append-only + cập nhật learner_profile (Elo, server-ghi) +
    chạy engine; rule ≠ R11 → ghi recommendation_log.

    ``run_engine=False`` cho luồng đã tự ghi log riêng (create_override ghi
    log R0 tường minh — tránh log đúp).

    Raises:
        ValueError: payload chứa khóa cấm (mastery/xp/...) hoặc ``at`` không
            phải ISO hợp lệ — router trả 422, KHÔNG nuốt lỗi.
    """
    payload = dict(payload or {})
    forbidden = sorted(C.FORBIDDEN_PAYLOAD_KEYS & set(payload))
    if forbidden:
        raise ValueError(
            f"payload không được chứa {forbidden} — mastery/XP chỉ server tính (SPEC P2)"
        )
    if at is not None and not _parse_ok(at):
        raise ValueError(f"'at' phải là ISO timestamp hợp lệ, nhận {at!r}")
    now = at or get_effective_now(db)

    # 1) Elo per-skill + hoạt động — server là nơi DUY NHẤT ghi profile
    profile = get_profile(db, student_uid)
    mastery_before: Optional[float] = None
    mastery_after: Optional[float] = None
    primary_skill: Optional[str] = None
    for skill, score, difficulty in _observations(event_type, payload):
        if primary_skill is None:
            primary_skill = skill
            mastery_map = profile.get("mastery")
            mastery_before = coerce_mastery(
                mastery_map.get(skill)) if isinstance(mastery_map, dict) else 0.0
        profile = apply_observation(profile, skill, score, difficulty, now=now)
    if primary_skill is not None:
        mastery_after = coerce_mastery(profile["mastery"].get(primary_skill))
    if event_type != "teacher_override":
        profile = _update_streak(profile, now)
    profile["updated_at"] = now
    db.collection("learner_profiles").document(student_uid).set(profile, merge=True)

    # 2) events append-only — timestamp ISO thống nhất
    event_doc = {
        "student_uid": student_uid,
        "type": event_type,
        "payload": payload,
        "at": now,
        "recorded_by": actor_uid,
    }
    event_ref = db.collection("events").document()
    event_ref.set(event_doc)

    # 3) engine với trigger = event vừa ghi (events nạp lại đã gồm event mới)
    if not run_engine:
        return {"event_id": event_ref.id, "at": now, "rule_fired": None,
                "content_id": None, "variant": None, "reason_vi": None,
                "content_gap": None, "flag": None, "log_id": None}
    extra_inputs: dict[str, Any] = {}
    if mastery_before is not None:
        extra_inputs["mastery_before"] = round(mastery_before, 4)
        extra_inputs["mastery_after"] = round(mastery_after or 0.0, 4)
    quiz_score = rule_engine._fmt_quiz_score(payload)
    if quiz_score is not None:
        extra_inputs["quiz_score"] = quiz_score
    avg_time = rule_engine._fmt_avg_time(payload)
    if avg_time is not None:
        extra_inputs["avg_time_per_q"] = avg_time
    ctx = _load_ctx(db, student_uid, now, trigger_event=event_doc,
                    extra_inputs=extra_inputs, profile=profile)
    result = rule_engine.evaluate(ctx)

    log_id: Optional[str] = None
    if result.rule_fired != C.RULE_R11:
        entry = build_log_entry(
            student_id=student_uid,
            timestamp=now,
            trigger_event=event_type,
            inputs=result.inputs,
            rule_fired=result.rule_fired,
            content_id=result.content_id,
            variant=result.variant,
            reason_vi=result.reason_vi,
            teacher_override=result.teacher_override,
            content_gap=result.content_gap,
            flag=result.flag,
        )
        log_id = write_log(db, entry)

    return {
        "event_id": event_ref.id,
        "at": now,
        "rule_fired": result.rule_fired if log_id else None,
        "content_id": result.content_id if log_id else None,
        "variant": result.variant if log_id else None,
        "reason_vi": result.reason_vi if log_id else None,
        "content_gap": result.content_gap if log_id else None,
        "flag": result.flag if log_id else None,
        "log_id": log_id,
    }


# ── POST /override ───────────────────────────────────────────────────────────


def create_override(
    db: Any,
    *,
    student_uid: str,
    teacher_uid: str,
    content_id: str,
    reason_vi: str = "",
    now: Optional[str] = None,
) -> dict[str, Any]:
    """Teacher override 7 ngày (params R0) + event + log R0 (deliverable D1).

    Raises:
        ValueError: content không tồn tại hoặc chưa published — bất biến I2,
            override cũng không được trỏ bài chưa duyệt tới học sinh.
    """
    now = now or get_effective_now(db)
    item_snap = db.collection("content_items").document(content_id).get()
    item = item_snap.to_dict() if item_snap.exists else None
    if not item or item.get("status") != "published":
        raise ValueError(
            f"content '{content_id}' không tồn tại hoặc chưa published — "
            "chỉ override được bài đã duyệt (bất biến I2)"
        )

    config = load_rules_config(db)
    r0_cfg = config[C.RULE_R0]
    days = r0_cfg.get("params", {}).get("days", 7)
    until = plus_hours(now, 24 * float(days))

    override_doc = {
        "student_uid": student_uid,
        "teacher_uid": teacher_uid,
        "content_id": content_id,
        "until": until,
        "reason_vi": reason_vi,
        "at": now,
    }
    override_ref = db.collection("teacher_overrides").document()
    override_ref.set(override_doc)

    record_event(
        db, student_uid=student_uid, event_type="teacher_override",
        payload={"content_id": content_id, "until": until, "teacher_uid": teacher_uid},
        at=now, actor_uid=teacher_uid, run_engine=False,  # log R0 ghi tường minh dưới
    )

    variant_map = item.get("variant") if isinstance(item.get("variant"), dict) else {}
    variant = C.VARIANT_LABELS.get(variant_map.get("difficulty"),
                                   variant_map.get("difficulty"))
    ten_bai = item.get("title_vi") or item.get("title") or content_id
    reason = (r0_cfg.get("reason_vi_template") or "").format_map(
        rule_engine._SafeDict({
            "until": until, "teacher_uid": teacher_uid, "ten_bai": ten_bai,
        }))
    entry = build_log_entry(
        student_id=student_uid,
        timestamp=now,
        trigger_event="teacher_override",
        inputs={"skill": None, "mastery_before": None, "mastery_after": None,
                "quiz_score": None, "avg_time_per_q": None,
                "teacher_reason_vi": reason_vi},
        rule_fired=C.RULE_R0,
        content_id=content_id,
        variant=variant,
        reason_vi=reason,
        teacher_override={"teacher_uid": teacher_uid, "content_id": content_id,
                          "until": until, "reason_vi": reason_vi},
        content_gap=False,
    )
    log_id = write_log(db, entry)
    return {
        "override_id": override_ref.id,
        "student_uid": student_uid,
        "content_id": content_id,
        "until": until,
        "log_id": log_id,
    }
