"""Rule engine R0–R12 + QUIZ_NEXT/QUIZ_STD — data-driven, thuần logic (SPEC P2).

Nguyên tắc thi hành (specs/refs/rules-r0-r12.md §1):
- Xét theo ``priority`` tăng dần từ rules_config, LẤY RULE KHỚP ĐẦU TIÊN.
- R0 (override giáo viên còn hạn) đứng đầu; R7b/R12 xét trước R11; R11 luôn
  là fallback cuối cùng — engine KHÔNG BAO GIỜ trả về "không có gì".
- Mỗi ruleId một evaluator cố định; MỌI ngưỡng/cửa sổ/bật-tắt/thứ tự đọc từ
  config (admin chỉnh không cần deploy).
- content_gap: biến thể rule cần chưa có trong Bank → dùng biến thể GẦN NHẤT
  hiện có + cờ ``content_gap`` để đội content ưu tiên sản xuất.
- Bất biến I2: CHỈ chọn content ``status == 'published'`` nằm trong lesson đã
  mở khóa (mọi prerequisite đạt mastery ≥ 0.6 trên các skill của prerequisite).
- Engine nhận ``now`` từ ctx (D9) — không đọc đồng hồ hệ thống, không chạm DB.
- Hồ sơ/sự kiện bẩn → ép kiểu an toàn; một evaluator lỗi được log cảnh báo và
  bỏ qua (không nuốt lặng, không sập cả máy đề xuất).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from backend.reco import constants as C
from backend.reco.learner_model import coerce_mastery, coerce_n_obs

logger = logging.getLogger(__name__)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
# payload đặc thù — chỉ chọn khi rule chủ đích yêu cầu (R9/R10), tránh lộ
# nhầm vào lựa chọn "bài chuẩn" thông thường
_SPECIAL_PAYLOAD_KEYS = ("cau_noi", "bridge", "stem_linked")


# ── Kết quả ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class RuleResult:
    """Kết quả một lần chạy engine — đủ dữ kiện để service ghi log §5.4."""

    rule_fired: str
    reason_vi: str
    content_id: Optional[str] = None
    variant: Optional[str] = None
    skill: Optional[str] = None
    content_gap: bool = False
    flag: Optional[str] = None
    inputs: dict[str, Any] = field(default_factory=dict)
    teacher_override: Optional[dict[str, Any]] = None
    content: Optional[dict[str, Any]] = None


class _SafeDict(dict):
    """format_map an toàn — biến thiếu trong template render thành chuỗi rỗng."""

    def __missing__(self, key: str) -> str:  # noqa: D105
        return ""


# ── Parse an toàn ────────────────────────────────────────────────────────────


def _parse_iso(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _as_float(value: Any) -> Optional[float]:
    try:
        if value is None or isinstance(value, bool):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _event_skills(payload: Any) -> list[str]:
    """Các skill mà một event chạm tới (payload.skill / .skills / .questions)."""
    if not isinstance(payload, dict):
        return []
    out: list[str] = []
    if isinstance(payload.get("skill"), str):
        out.append(payload["skill"])
    if isinstance(payload.get("skills"), list):
        out.extend(s for s in payload["skills"] if isinstance(s, str))
    if isinstance(payload.get("questions"), list):
        for q in payload["questions"]:
            if isinstance(q, dict) and isinstance(q.get("skill"), str):
                out.append(q["skill"])
    seen: set[str] = set()
    return [s for s in out if not (s in seen or seen.add(s))]


def _question_score(q: Any) -> Optional[float]:
    if not isinstance(q, dict):
        return None
    score = _as_float(q.get("score"))
    if score is not None:
        return max(0.0, min(1.0, score))
    if isinstance(q.get("correct"), bool):
        return 1.0 if q["correct"] else 0.0
    return None


def event_score(payload: Any) -> Optional[float]:
    """Điểm [0,1] của một event nếu suy ra được (n_correct/n_total → questions → score/correct/passed)."""
    if not isinstance(payload, dict):
        return None
    n_correct = _as_float(payload.get("n_correct"))
    n_total = _as_float(payload.get("n_total"))
    if n_correct is not None and n_total:
        return max(0.0, min(1.0, n_correct / n_total))
    questions = payload.get("questions")
    if isinstance(questions, list):
        scores = [s for s in (_question_score(q) for q in questions) if s is not None]
        if scores:
            return sum(scores) / len(scores)
    score = _as_float(payload.get("score"))
    if score is not None:
        return max(0.0, min(1.0, score))
    for key in ("correct", "passed"):
        if isinstance(payload.get(key), bool):
            return 1.0 if payload[key] else 0.0
    return None


def _fmt_quiz_score(payload: Any) -> Optional[str]:
    if not isinstance(payload, dict):
        return None
    n_correct, n_total = payload.get("n_correct"), payload.get("n_total")
    if isinstance(n_correct, (int, float)) and isinstance(n_total, (int, float)) and n_total:
        return f"{int(n_correct)}/{int(n_total)}"
    score = event_score(payload)
    return f"{round(score * 100)}%" if score is not None else None


def _fmt_avg_time(payload: Any) -> Optional[str]:
    avg = _as_float(payload.get("avg_time_per_q_sec")) if isinstance(payload, dict) else None
    return f"{round(avg)}s" if avg is not None else None


# ── Ngữ cảnh chuẩn hóa ───────────────────────────────────────────────────────


@dataclass
class _Ctx:
    profile: dict[str, Any]
    events: list[dict[str, Any]]  # tăng dần theo at
    now_dt: datetime
    now_iso: str
    bank: list[dict[str, Any]]  # published-only
    lessons: list[dict[str, Any]]
    unlocked: set[str]
    allowed_items: list[dict[str, Any]]  # published + lesson đã mở
    completed: set[str]
    overrides: list[dict[str, Any]]
    recent_logs: list[dict[str, Any]]
    trigger: Optional[dict[str, Any]]
    extra: dict[str, Any]

    def mastery(self, skill: str) -> float:
        m = self.profile.get("mastery")
        return coerce_mastery(m.get(skill)) if isinstance(m, dict) else 0.0

    def n_obs(self, skill: str) -> int:
        n = self.profile.get("n_obs")
        return coerce_n_obs(n.get(skill)) if isinstance(n, dict) else 0

    def mastery_skills(self) -> list[str]:
        m = self.profile.get("mastery")
        return [s for s in m if isinstance(s, str)] if isinstance(m, dict) else []

    def pref_types(self) -> list[str]:
        pref = self.profile.get("pref_format")
        if pref == "slide":
            return ["slide", "video", "exercise", "quiz", "project"]
        return ["video", "slide", "exercise", "quiz", "project"]


def _as_list_of_dicts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [v for v in value if isinstance(v, dict)]


def unlocked_lesson_ids(profile: Any, lessons: Any) -> set[str]:
    """Lesson đã mở: published + MỌI prerequisite đạt mastery ≥ 0.6 trên các
    skill (concept_tags) của prerequisite đó. Prerequisite không tồn tại /
    chưa published → coi như CHƯA thỏa (đóng an toàn)."""
    profile = profile if isinstance(profile, dict) else {}
    mastery = profile.get("mastery") if isinstance(profile.get("mastery"), dict) else {}
    completed = {
        lesson_id for lesson_id in (profile.get("completed_lessons") or [])
        if isinstance(lesson_id, str)
    }
    rows = _as_list_of_dicts(lessons)
    by_id = {l.get("id"): l for l in rows if l.get("status") == "published"}
    out: set[str] = set()
    for lesson in by_id.values():
        prereqs = lesson.get("prerequisites")
        prereqs = prereqs if isinstance(prereqs, list) else []
        ok = True
        for pid in prereqs:
            prereq = by_id.get(pid)
            if prereq is None:
                ok = False
                break
            if pid in completed:
                continue
            tags = prereq.get("concept_tags")
            tags = tags if isinstance(tags, list) else []
            # A prerequisite without measurable concept tags cannot prove
            # mastery. Keep it locked until the prerequisite itself is
            # completed; ``any([])`` must never unlock generated curricula.
            if not tags or any(
                coerce_mastery(mastery.get(t)) < C.THRESH_PASS for t in tags
            ):
                ok = False
                break
        if ok:
            out.add(lesson["id"])
    return out


def _completed_lesson_ids(profile: dict, events: list[dict]) -> set[str]:
    done: set[str] = set()
    raw = profile.get("completed_lessons")
    if isinstance(raw, list):
        done.update(x for x in raw if isinstance(x, str))
    for ev in events:
        if ev.get("type") == "lesson_done" and isinstance(ev.get("payload"), dict):
            lid = ev["payload"].get("lesson_id")
            if isinstance(lid, str):
                done.add(lid)
    return done


def _normalize_ctx(ctx: dict[str, Any]) -> _Ctx:
    profile = ctx.get("profile") if isinstance(ctx.get("profile"), dict) else {}
    events = _as_list_of_dicts(ctx.get("events"))
    events.sort(key=lambda e: _parse_iso(e.get("at")) or _EPOCH)
    now_iso = str(ctx.get("now") or "")
    now_dt = _parse_iso(now_iso)
    if now_dt is None:
        raise ValueError(f"ctx['now'] phải là ISO timestamp hợp lệ, nhận {now_iso!r}")
    bank = [i for i in _as_list_of_dicts(ctx.get("content_bank"))
            if i.get("status") == "published"]
    lessons = _as_list_of_dicts(ctx.get("lessons"))
    unlocked = unlocked_lesson_ids(profile, lessons)
    allowed = [i for i in bank if i.get("lesson_id") in unlocked]
    trigger = ctx.get("trigger_event")
    return _Ctx(
        profile=profile,
        events=events,
        now_dt=now_dt,
        now_iso=now_iso,
        bank=bank,
        lessons=lessons,
        unlocked=unlocked,
        allowed_items=allowed,
        completed=_completed_lesson_ids(profile, events),
        overrides=_as_list_of_dicts(ctx.get("overrides")),
        recent_logs=_as_list_of_dicts(ctx.get("recent_logs")),
        trigger=trigger if isinstance(trigger, dict) else None,
        extra=ctx.get("extra_inputs") if isinstance(ctx.get("extra_inputs"), dict) else {},
    )


# ── Chọn content (published-only, biến thể gần nhất + gap) ───────────────────


def _diff_distance(item: dict, desired: Optional[str]) -> int:
    if not desired:
        return 0
    variant = item.get("variant") if isinstance(item.get("variant"), dict) else {}
    have = variant.get("difficulty")
    if have not in C.DIFFICULTY_ORDER or desired not in C.DIFFICULTY_ORDER:
        return len(C.DIFFICULTY_ORDER)
    return abs(C.DIFFICULTY_ORDER.index(have) - C.DIFFICULTY_ORDER.index(desired))


def _is_special(item: dict) -> bool:
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    return any(payload.get(k) for k in _SPECIAL_PAYLOAD_KEYS)


def select_content(
    pool: list[dict[str, Any]],
    *,
    skill: Optional[str] = None,
    difficulty: Optional[str] = None,
    types: Optional[list[str]] = None,
    type_first: bool = False,
    prefer_short: bool = False,
    predicate: Optional[Callable[[dict], bool]] = None,
    exclude_ids: tuple[str, ...] = (),
    allow_special: bool = False,
) -> tuple[Optional[dict[str, Any]], bool]:
    """Chọn item khớp nhất trong ``pool`` (đã published + lesson mở).

    Trả ``(item | None, content_gap)`` — gap=True khi phải dùng biến thể/hình
    thức gần nhất thay vì đúng yêu cầu, hoặc không tìm được gì.
    """
    base = [i for i in pool if i.get("status") == "published"
            and i.get("id") not in exclude_ids]
    if predicate is not None:
        base = [i for i in base if predicate(i)]
    if skill is not None:
        base = [i for i in base if isinstance(i.get("skill"), list) and skill in i["skill"]]
    if not base:
        return None, True

    def type_rank(item: dict) -> int:
        if not types:
            return 0
        t = item.get("type")
        return types.index(t) if t in types else len(types)

    def sort_key(item: dict):
        dist = _diff_distance(item, difficulty)
        trank = type_rank(item)
        est = _as_float(item.get("est_minutes")) or 0.0 if prefer_short else 0.0
        special = 0 if allow_special else (1 if _is_special(item) else 0)
        main = (trank, dist) if type_first else (dist, trank)
        return (*main, special, est, str(item.get("id")))

    chosen = min(base, key=sort_key)
    gap = _diff_distance(chosen, difficulty) > 0
    if types and chosen.get("type") not in types:
        gap = True
    return chosen, gap


def _standard_next(
    n: _Ctx, *, extra_completed: frozenset[str] = frozenset(),
    types: Optional[list[str]] = None, type_first: bool = False,
) -> tuple[Optional[dict[str, Any]], bool]:
    """Bài kế tiếp của lộ trình chuẩn 🟡 — lesson mở khóa, chưa hoàn thành,
    theo thứ tự (order, id); trong lesson ưu tiên biến thể chuẩn."""
    completed = n.completed | extra_completed
    rows = [l for l in n.lessons if l.get("status") == "published"
            and l.get("id") in n.unlocked and l.get("id") not in completed]
    rows.sort(key=lambda l: (_as_float(l.get("order")) or 0.0, str(l.get("id"))))
    for lesson in rows:
        pool = [i for i in n.allowed_items if i.get("lesson_id") == lesson.get("id")]
        item, gap = select_content(
            pool, difficulty="chuan", types=types or n.pref_types(),
            type_first=type_first,
        )
        if item is not None:
            return item, gap
    return None, True


# ── Tín hiệu dùng chung ──────────────────────────────────────────────────────


def _absence_days(n: _Ctx, session_hours: float = 3.0) -> Optional[float]:
    """Số ngày vắng: khoảng cách từ ``now`` tới hoạt động gần nhất TRƯỚC buổi
    hiện tại (để rule vẫn thấy quãng vắng ngay khi em vừa quay lại)."""
    times: list[datetime] = []
    last_active = _parse_iso(n.profile.get("last_active_at"))
    if last_active:
        times.append(last_active)
    for ev in n.events:
        if ev.get("type") == "teacher_override":
            continue
        t = _parse_iso(ev.get("at"))
        if t:
            times.append(t)
    if not times:
        return None
    session_start = n.now_dt - timedelta(hours=session_hours)
    prior = [t for t in times if t < session_start]
    if not prior:
        return 0.0
    return (n.now_dt - max(prior)).total_seconds() / 86400.0


def _wrong_streak(n: _Ctx, skill: str, session_hours: float,
                  attempt_types: list[str]) -> int:
    """Chuỗi SAI liên tiếp gần nhất của ``skill`` trong buổi — một lần làm
    ĐÚNG bất kỳ (kể cả quiz) reset chuỗi; sai ở loại ngoài ``attempt_types``
    (vd quiz tổng) không cộng nhưng cũng không reset."""
    session_start = n.now_dt - timedelta(hours=session_hours)
    streak = 0
    for ev in reversed(n.events):
        t = _parse_iso(ev.get("at"))
        if t is None or t < session_start:
            break
        if skill not in _event_skills(ev.get("payload")):
            continue
        score = event_score(ev.get("payload"))
        if score is None:
            continue
        if score >= 0.5:
            break
        if ev.get("type") in attempt_types:
            streak += 1
    return streak


def _abandon_trailing_streak(n: _Ctx) -> int:
    streak = 0
    for ev in reversed(n.events):
        if ev.get("type") == "lesson_abandon":
            streak += 1
        elif ev.get("type") == "lesson_done":
            break
    return streak


def _abandons_in_window(n: _Ctx, window_days: float) -> int:
    start = n.now_dt - timedelta(days=window_days)
    count = 0
    for ev in n.events:
        if ev.get("type") != "lesson_abandon":
            continue
        t = _parse_iso(ev.get("at"))
        if t and t >= start:
            count += 1
    return count


def _trigger_in(n: _Ctx, cfg: dict) -> bool:
    types = cfg.get("params", {}).get("trigger_types")
    if not types:
        return True
    return n.trigger is not None and n.trigger.get("type") in types


def _trigger_skill(n: _Ctx) -> Optional[str]:
    if n.trigger is None:
        return None
    skills = _event_skills(n.trigger.get("payload"))
    return skills[0] if skills else None


def _speed_ratio(n: _Ctx, cfg: dict) -> Optional[float]:
    payload = n.trigger.get("payload") if n.trigger else None
    if isinstance(payload, dict):
        std = _as_float(payload.get("standard_time_per_q_sec"))
        avg = _as_float(payload.get("avg_time_per_q_sec"))
        if std and avg and avg > 0:
            return std / avg
    std_unit = _as_float(cfg.get("params", {}).get("standard_sec_per_unit"))
    pace = _as_float(n.profile.get("pace_sec_per_unit"))
    if std_unit and pace and pace > 0:
        return std_unit / pace
    return None


# ── Evaluators — mỗi ruleId một hàm, ngưỡng từ cfg["params"] ─────────────────
# Trả None (không khớp) hoặc dict: content/(content,gap)/skill/flag/vars/...


def _eval_r0(n: _Ctx, cfg: dict) -> Optional[dict]:
    active = []
    for ov in n.overrides:
        until = _parse_iso(ov.get("until"))
        if until and until > n.now_dt:
            active.append(ov)
    if not active:
        return None
    active.sort(key=lambda o: _parse_iso(o.get("at")) or _EPOCH)
    ov = active[-1]
    item = next((i for i in n.bank if i.get("id") == ov.get("content_id")), None)
    if item is None:
        logger.warning("R0: override trỏ content chưa published/không tồn tại (%s) — bỏ qua",
                       ov.get("content_id"))
        return None
    return {
        "content": item, "gap": False,
        "teacher_override": {
            "teacher_uid": ov.get("teacher_uid"),
            "content_id": ov.get("content_id"),
            "until": ov.get("until"),
            "reason_vi": ov.get("reason_vi", ""),
        },
        "vars": {"until": ov.get("until", ""), "teacher_uid": ov.get("teacher_uid", "")},
    }


def _eval_r7b(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    started = _parse_iso(n.profile.get("catchup_started_at"))
    # profiles_20.json (C) đặt tên trường là skill_gaps — nhận cả hai tên
    skills = n.profile.get("catchup_skills")
    if not isinstance(skills, list) or not skills:
        skills = n.profile.get("skill_gaps")
    if started is None or not isinstance(skills, list) or not skills:
        return None
    weeks = _as_float(params.get("weeks")) or 2.0
    if (n.now_dt - started).total_seconds() < weeks * 7 * 86400:
        return None
    mastery_min = _as_float(params.get("mastery_min")) or C.THRESH_PASS
    hong = [s for s in skills if isinstance(s, str) and n.mastery(s) < mastery_min]
    if not hong:
        return None
    return {
        "content": None, "gap": False, "flag": C.FLAG_DO,
        "skill": hong[0],
        "vars": {"weeks": int(weeks),
                 "skills_vi": ", ".join(C.SKILL_LABELS_VI.get(s, s) for s in hong)},
        "inputs": {"catchup_skills_hong": hong},
    }


def _eval_r7(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    days = _as_float(params.get("days")) or 7.0
    absence = _absence_days(n)
    abandons = _abandons_in_window(n, _as_float(params.get("window_days")) or 7.0)
    need_abandons = int(_as_float(params.get("abandon_count")) or 4)
    absent = absence is not None and absence >= days
    if not absent and abandons < need_abandons:
        return None
    return {
        "content": None, "gap": False, "flag": C.FLAG_DO,
        "vars": {"absent_days": int(absence or 0)},
        "inputs": {"absent_days": round(absence or 0, 2), "abandons_in_week": abandons},
    }


def _eval_r6(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    days = _as_float(params.get("days")) or 3.0
    absence = _absence_days(n)
    if absence is None or absence < days:
        return None
    strongest = max(n.mastery_skills(), key=n.mastery, default=None)
    item, gap = select_content(
        n.allowed_items, skill=None, difficulty="cung_co",
        types=["video", "quiz", "exercise", "slide"], prefer_short=True,
    )
    streak = coerce_n_obs(n.profile.get("streak_days"))
    return {
        "content": item, "gap": gap, "flag": C.FLAG_CAM, "skill": strongest,
        "vars": {"absent_days": int(absence), "streak_days": streak},
        "inputs": {"absent_days": round(absence, 2), "streak_days": streak},
    }


def _eval_r2(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    wrong_count = int(_as_float(params.get("wrong_count")) or 2)
    session_hours = _as_float(params.get("session_hours")) or 3.0
    attempt_types = params.get("attempt_types") or ["exercise_result", "code_submit"]
    candidates = []
    if _trigger_skill(n):
        candidates.append(_trigger_skill(n))
    session_start = n.now_dt - timedelta(hours=session_hours)
    for ev in n.events:
        t = _parse_iso(ev.get("at"))
        if t and t >= session_start:
            candidates.extend(_event_skills(ev.get("payload")))
    seen: set[str] = set()
    for skill in [s for s in candidates if not (s in seen or seen.add(s))]:
        streak = _wrong_streak(n, skill, session_hours, attempt_types)
        if streak >= wrong_count:
            exclude = ()
            if n.trigger and isinstance(n.trigger.get("payload"), dict):
                cid = n.trigger["payload"].get("content_id")
                exclude = (cid,) if isinstance(cid, str) else ()
            item, gap = select_content(
                n.allowed_items, skill=skill, difficulty="cung_co",
                types=["video"], type_first=True, exclude_ids=exclude,
            )
            return {"content": item, "gap": gap, "skill": skill,
                    "vars": {"wrong_count": streak},
                    "inputs": {"wrong_streak": streak}}
    return None


def _eval_r1(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    mastery_max = _as_float(params.get("mastery_max")) or C.THRESH_WEAK
    min_obs = int(_as_float(params.get("min_obs")) or C.MIN_OBS_BIG_RULES)
    dedup_hours = _as_float(params.get("dedup_session_hours")) or 3.0
    deduped: set[str] = set()
    dedup_start = n.now_dt - timedelta(hours=dedup_hours)
    for lg in n.recent_logs:
        if lg.get("rule_fired") != C.RULE_R1:
            continue
        t = _parse_iso(lg.get("timestamp"))
        inputs = lg.get("inputs") if isinstance(lg.get("inputs"), dict) else {}
        if t and t >= dedup_start and isinstance(inputs.get("skill"), str):
            deduped.add(inputs["skill"])
    candidates = [s for s in n.mastery_skills()
                  if n.mastery(s) < mastery_max and n.n_obs(s) >= min_obs
                  and s not in deduped]
    if not candidates:
        return None
    skill = _trigger_skill(n)
    if skill not in candidates:
        skill = min(candidates, key=n.mastery)
    item, gap = select_content(
        n.allowed_items, skill=skill, difficulty="cung_co",
        types=["exercise", "quiz", "video", "slide"],
    )
    return {"content": item, "gap": gap, "skill": skill,
            "inputs": {"n_obs": n.n_obs(skill)}}


def _eval_r3(n: _Ctx, cfg: dict) -> Optional[dict]:
    if not _trigger_in(n, cfg):
        return None
    params = cfg.get("params", {})
    mastery_min = _as_float(params.get("mastery_min")) or C.THRESH_STRONG
    min_obs = int(_as_float(params.get("min_obs")) or C.MIN_OBS_BIG_RULES)
    ratio_min = _as_float(params.get("speed_ratio_min")) or 1.3
    skill = _trigger_skill(n)
    if skill is None or n.mastery(skill) < mastery_min or n.n_obs(skill) < min_obs:
        return None
    ratio = _speed_ratio(n, cfg)
    if ratio is None or ratio <= ratio_min:
        return None
    item, gap = select_content(
        n.allowed_items, skill=skill, difficulty="thu_thach",
        types=["exercise", "quiz", "project", "video", "slide"],
    )
    return {"content": item, "gap": gap, "skill": skill,
            "inputs": {"speed_ratio": round(ratio, 2)}}


def _eval_r4(n: _Ctx, cfg: dict) -> Optional[dict]:
    if not _trigger_in(n, cfg) or n.trigger is None:
        return None
    params = cfg.get("params", {})
    payload = n.trigger.get("payload")
    if not isinstance(payload, dict):
        return None
    score = event_score(payload)
    if score is None or score < 1.0:
        return None  # phải đúng HẾT quiz
    avg = _as_float(payload.get("avg_time_per_q_sec"))
    std = _as_float(payload.get("standard_time_per_q_sec")) or _as_float(
        params.get("standard_sec_per_q")) or 90.0
    slow_factor = _as_float(params.get("slow_factor")) or 2.0
    if avg is None or avg <= slow_factor * std:
        return None
    skill = _trigger_skill(n)
    item, gap = select_content(
        n.allowed_items, skill=skill, difficulty="chuan",
        types=["exercise", "quiz", "video", "slide"],
    )
    return {"content": item, "gap": gap, "skill": skill,
            "inputs": {"avg_time_sec": avg, "standard_time_sec": std}}


def _eval_r5(n: _Ctx, cfg: dict) -> Optional[dict]:
    need = int(_as_float(cfg.get("params", {}).get("abandon_count")) or 2)
    streak = _abandon_trailing_streak(n)
    if streak < need:
        return None
    item, gap = select_content(
        n.allowed_items, types=["video"], type_first=True, prefer_short=True,
    )
    return {"content": item, "gap": gap,
            "vars": {"abandon_count": streak},
            "inputs": {"abandon_streak": streak}}


def _eval_r8(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    low = _as_float(params.get("low_completion")) or 0.5
    min_events = int(_as_float(params.get("min_events")) or 3)
    window_days = _as_float(params.get("window_days")) or 14.0
    start = n.now_dt - timedelta(days=window_days)
    stats: dict[str, list[float]] = {"video": [], "slide": []}
    for ev in n.events:
        fmt = {"video_progress": "video", "slide_progress": "slide"}.get(ev.get("type"))
        t = _parse_iso(ev.get("at"))
        completion = None
        if isinstance(ev.get("payload"), dict):
            completion = _as_float(ev["payload"].get("completion"))
        if fmt and t and t >= start and completion is not None:
            stats[fmt].append(completion)
    for weak, better in (("video", "slide"), ("slide", "video")):
        weak_vals, better_vals = stats[weak], stats[better]
        if len(weak_vals) < min_events or not better_vals:
            continue
        if sum(weak_vals) / len(weak_vals) < low <= sum(better_vals) / len(better_vals):
            item, gap = select_content(
                n.allowed_items, difficulty="chuan", types=[better], type_first=True,
            )
            return {"content": item, "gap": gap,
                    "vars": {"better_format_vi": better, "worse_format_vi": weak},
                    "inputs": {"pref_flip_to": better}}
    return None


def _eval_r9(n: _Ctx, cfg: dict) -> Optional[dict]:
    if not _trigger_in(n, cfg) or n.trigger is None:
        return None
    skill = _trigger_skill(n)
    item, _ = select_content(
        n.allowed_items, allow_special=True,
        predicate=lambda i: bool(isinstance(i.get("payload"), dict)
                                 and i["payload"].get("stem_linked")),
    )
    if item is not None:
        return {"content": item, "gap": False, "skill": skill}
    fallback, _ = _standard_next(n)
    return {"content": fallback, "gap": True, "skill": skill}


def _eval_r10(n: _Ctx, cfg: dict) -> Optional[dict]:
    if not _trigger_in(n, cfg):
        return None
    need = int(_as_float(cfg.get("params", {}).get("streak")) or 3)
    block_events = [
        ev for ev in n.events
        if ev.get("type") == "code_submit" and isinstance(ev.get("payload"), dict)
        and ev["payload"].get("mode") == "block"
    ]
    recent = block_events[-need:]
    if len(recent) < need:
        return None
    for ev in recent:
        payload = ev["payload"]
        if not payload.get("first_try") or (event_score(payload) or 0.0) < 1.0:
            return None
    skill = _trigger_skill(n)
    item, gap = select_content(
        n.allowed_items, allow_special=True,
        predicate=lambda i: bool(isinstance(i.get("payload"), dict)
                                 and (i["payload"].get("cau_noi") or i["payload"].get("bridge"))),
    )
    if item is None:
        item, gap = select_content(
            n.allowed_items, skill=skill, difficulty="chuan",
            types=["exercise", "quiz"],
        )
        gap = True
    return {"content": item, "gap": gap, "skill": skill, "vars": {"streak": need}}


def _eval_r12(n: _Ctx, cfg: dict) -> Optional[dict]:
    params = cfg.get("params", {})
    days = _as_float(params.get("days")) or 14.0
    mastery_min = _as_float(params.get("mastery_min")) or C.THRESH_PASS
    best_skill, best_idle = None, 0.0
    for skill in n.mastery_skills():
        if n.mastery(skill) < mastery_min:
            continue
        last = None
        for ev in n.events:
            if skill in _event_skills(ev.get("payload")):
                t = _parse_iso(ev.get("at"))
                if t and (last is None or t > last):
                    last = t
        if last is None:
            continue  # chưa từng có sự kiện luyện skill này — thiếu dữ liệu, bỏ qua
        idle = (n.now_dt - last).total_seconds() / 86400.0
        if idle >= days and idle > best_idle:
            best_skill, best_idle = skill, idle
    if best_skill is None:
        return None
    item, gap = select_content(
        n.allowed_items, skill=best_skill, difficulty="chuan",
        types=["quiz"], type_first=True,
    )
    return {"content": item, "gap": gap, "skill": best_skill,
            "vars": {"idle_days": int(best_idle)},
            "inputs": {"idle_days": round(best_idle, 1)}}


def _quiz_branch_score(n: _Ctx, cfg: dict) -> Optional[float]:
    if not _trigger_in(n, cfg) or n.trigger is None:
        return None
    return event_score(n.trigger.get("payload"))


def _eval_quiz_next(n: _Ctx, cfg: dict) -> Optional[dict]:
    score = _quiz_branch_score(n, cfg)
    score_min = _as_float(cfg.get("params", {}).get("score_min")) or 0.8
    if score is None or score < score_min:
        return None
    payload = n.trigger.get("payload") if n.trigger else {}
    lesson_id = payload.get("lesson_id") if isinstance(payload, dict) else None
    extra = frozenset({lesson_id}) if isinstance(lesson_id, str) else frozenset()
    item, gap = _standard_next(n, extra_completed=extra)
    return {"content": item, "gap": gap, "skill": _trigger_skill(n)}


def _eval_quiz_std(n: _Ctx, cfg: dict) -> Optional[dict]:
    score = _quiz_branch_score(n, cfg)
    params = cfg.get("params", {})
    score_min = _as_float(params.get("score_min")) or 0.4
    score_max = _as_float(params.get("score_max")) or 0.8
    if score is None or not score_min <= score < score_max:
        return None
    skill = _trigger_skill(n)
    item, gap = select_content(
        n.allowed_items, skill=skill, difficulty="chuan",
        types=["exercise", "quiz", "video", "slide"],
    )
    if item is None:
        item, gap = _standard_next(n)
    return {"content": item, "gap": gap, "skill": skill}


def _eval_r11(n: _Ctx, cfg: dict) -> Optional[dict]:
    item, gap = _standard_next(n)
    return {"content": item, "gap": gap}


_EVALUATORS: dict[str, Callable[[_Ctx, dict], Optional[dict]]] = {
    C.RULE_R0: _eval_r0,
    C.RULE_R7B: _eval_r7b,
    C.RULE_R7: _eval_r7,
    C.RULE_R6: _eval_r6,
    C.RULE_R2: _eval_r2,
    C.RULE_R1: _eval_r1,
    C.RULE_R3: _eval_r3,
    C.RULE_R4: _eval_r4,
    C.RULE_R5: _eval_r5,
    C.RULE_R8: _eval_r8,
    C.RULE_R9: _eval_r9,
    C.RULE_R10: _eval_r10,
    C.RULE_R12: _eval_r12,
    C.RULE_QUIZ_NEXT: _eval_quiz_next,
    C.RULE_QUIZ_STD: _eval_quiz_std,
    C.RULE_R11: _eval_r11,
}


# ── Hợp nhất config + finalize ───────────────────────────────────────────────


# Bí danh tên param theo từng rule: tên trong db/seed/rules_config.json (C,
# "nguyên văn bảng refs") → tên evaluator đọc (A). Sửa tích hợp P2: admin chỉnh
# ngưỡng qua rules_config bằng TÊN SEED cũng phải có hiệu lực thật
# (rule-as-config, không cần deploy). Chỉ áp khi tên engine chưa được cấp
# tường minh — tên engine luôn thắng.
_PARAM_ALIASES: dict[str, dict[str, str]] = {
    C.RULE_R0: {"override_window_days": "days"},
    C.RULE_R1: {"min_n_obs": "min_obs"},
    C.RULE_R2: {"wrong_same_skill_per_session": "wrong_count"},
    C.RULE_R3: {"min_n_obs": "min_obs"},
    C.RULE_R4: {"slow_ratio_min": "slow_factor"},
    C.RULE_R5: {"abandon_streak": "abandon_count"},
    C.RULE_R6: {"absent_days": "days"},
    C.RULE_R7: {"absent_days": "days", "abandons_per_week": "abandon_count"},
    C.RULE_R7B: {"catchup_weeks": "weeks", "mastery_max": "mastery_min"},
    C.RULE_R8: {"completion_max": "low_completion"},
    C.RULE_R10: {"first_try_correct_streak": "streak"},
    C.RULE_R12: {"idle_days": "days"},
}


def _apply_param_aliases(rule_id: str, params: dict, given_params: dict) -> dict:
    """Đổ giá trị từ tên seed sang tên engine khi tên engine KHÔNG được admin
    cấp tường minh trong config (default-only không tính là tường minh)."""
    aliases = _PARAM_ALIASES.get(rule_id, {})
    out = dict(params)
    for seed_name, engine_name in aliases.items():
        if seed_name in out and engine_name not in given_params:
            out[engine_name] = out[seed_name]
    # R9: seed khai báo trigger_event_type (string) — gộp vào trigger_types
    if rule_id == C.RULE_R9:
        extra = out.get("trigger_event_type")
        if isinstance(extra, str) and extra:
            types = out.get("trigger_types")
            types = list(types) if isinstance(types, list) else []
            if extra not in types:
                types.append(extra)
            out["trigger_types"] = types
    return out


def merged_rules_config(provided: Any) -> dict[str, dict]:
    """Phủ config được cấp LÊN mặc định nội bộ theo từng ruleId (params merge
    từng khóa) — engine luôn đủ config cho mọi evaluator, kể cả khi admin chỉ
    chỉnh một rule."""
    out: dict[str, dict] = {}
    provided = provided if isinstance(provided, dict) else {}
    for rule_id, default_cfg in C.DEFAULT_RULES_CONFIG.items():
        given = provided.get(rule_id)
        given = given if isinstance(given, dict) else {}
        given_params = given.get("params") if isinstance(given.get("params"), dict) else {}
        merged = {**default_cfg, **given}
        merged["params"] = _apply_param_aliases(
            rule_id, {**default_cfg.get("params", {}), **given_params}, given_params
        )
        out[rule_id] = merged
    return out


def _render_reason(cfg: dict, vars_map: dict[str, Any]) -> str:
    template = cfg.get("reason_vi_template") or ""
    try:
        return template.format_map(_SafeDict(vars_map))
    except Exception:  # template admin sửa hỏng — không được sập engine
        logger.warning("Template reason_vi hỏng: %r", template)
        return template


def _finalize(n: _Ctx, rule_id: str, cfg: dict, match: dict) -> RuleResult:
    item = match.get("content")
    skill = match.get("skill")
    if skill is None and isinstance(item, dict):
        skills = item.get("skill")
        if isinstance(skills, list) and skills:
            skill = skills[0]
    variant = None
    if isinstance(item, dict):
        variant_map = item.get("variant") if isinstance(item.get("variant"), dict) else {}
        variant = C.VARIANT_LABELS.get(variant_map.get("difficulty"),
                                       variant_map.get("difficulty"))
    trigger_payload = n.trigger.get("payload") if n.trigger else None
    current_m = round(n.mastery(skill), 4) if skill else None
    inputs: dict[str, Any] = {
        "skill": skill,
        "mastery_before": current_m,
        "mastery_after": current_m,
        "quiz_score": _fmt_quiz_score(trigger_payload),
        "avg_time_per_q": _fmt_avg_time(trigger_payload),
    }
    inputs.update(match.get("inputs") or {})
    inputs.update(n.extra)  # service (Elo trước/sau, điểm quiz thật) luôn thắng

    skill_vi = C.SKILL_LABELS_VI.get(skill, skill or "bài học")
    vars_map: dict[str, Any] = {
        # {skill} render trong câu tiếng Việt cho học sinh → dùng nhãn VI
        # (hợp đồng biến template của db/seed/rules_config.json _meta)
        "skill": skill_vi,
        "skill_vi": skill_vi,
        "quiz_score": inputs.get("quiz_score") or "",
        "avg_time_per_q": inputs.get("avg_time_per_q") or "",
        "streak_days": coerce_n_obs(n.profile.get("streak_days")),
        "mastery_before": _round2(inputs.get("mastery_before")),
        "mastery_after": _round2(inputs.get("mastery_after")),
        "ten_bai": _content_title(n, item),
        "mastery": _percent(inputs.get("mastery_after") or inputs.get("mastery_before")),
    }
    vars_map.update(match.get("vars") or {})
    # Bí danh biến seed (_meta rules_config.json) ← biến evaluator tương ứng
    for seed_var, engine_var in (
        ("so_lan_sai", "wrong_count"),
        ("so_ngay_vang", "absent_days"),
        ("toc_do", "speed_ratio"),
    ):
        if seed_var not in vars_map:
            vars_map[seed_var] = vars_map.get(engine_var, inputs.get(engine_var, ""))

    return RuleResult(
        rule_fired=rule_id,
        reason_vi=_render_reason(cfg, vars_map),
        content_id=item.get("id") if isinstance(item, dict) else None,
        variant=variant,
        skill=skill,
        content_gap=bool(match.get("gap", False)),
        flag=match.get("flag"),
        inputs=inputs,
        teacher_override=match.get("teacher_override"),
        content=item if isinstance(item, dict) else None,
    )


def _round2(value: Any) -> Any:
    f = _as_float(value)
    return round(f, 2) if f is not None else ""


def _percent(value: Any) -> Any:
    """0.35 → 35 (biến {mastery} dạng phần trăm trong template seed)."""
    f = _as_float(value)
    return round(f * 100) if f is not None else ""


def _content_title(n: _Ctx, item: Any) -> str:
    """{ten_bai}: tiêu đề item; thiếu → tiêu đề lesson chứa item; thiếu nữa → ''."""
    if not isinstance(item, dict):
        return ""
    title = item.get("title_vi") or item.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    lesson_id = item.get("lesson_id")
    for lesson in n.lessons:
        if lesson.get("id") == lesson_id:
            lesson_title = lesson.get("title_vi") or lesson.get("title")
            if isinstance(lesson_title, str) and lesson_title.strip():
                return lesson_title.strip()
            break
    return str(item.get("id") or "")


def evaluate(ctx: dict[str, Any]) -> RuleResult:
    """Chạy toàn bộ bảng rule theo priority tăng dần — LUÔN trả một RuleResult.

    Một evaluator lỗi (dữ liệu bẩn không lường trước) được log cảnh báo và bỏ
    qua để rule sau vẫn xét được; tệ nhất luôn còn R11 fallback.
    """
    n = _normalize_ctx(ctx)
    config = merged_rules_config(ctx.get("rules_config"))
    order = sorted(
        (rid for rid, cfg in config.items() if cfg.get("enabled", True)),
        key=lambda rid: _as_float(config[rid].get("priority")) or 0.0,
    )
    for rule_id in order:
        evaluator = _EVALUATORS.get(rule_id)
        if evaluator is None:
            continue
        try:
            match = evaluator(n, config[rule_id])
        except Exception:
            logger.exception("Evaluator %s lỗi — bỏ qua rule này", rule_id)
            continue
        if match is not None:
            # Quy tắc nền refs §1 (content_gap fallback): rule khớp nhưng Bank
            # không có nội dung nó cần trong lesson đã mở → dùng bài GẦN NHẤT
            # của lộ trình chuẩn + cờ content_gap (trừ rule "máy dừng" cờ 🔴
            # là chủ đích không giao bài). Cold start không làm hệ thống gãy.
            if match.get("content") is None and match.get("flag") != C.FLAG_DO:
                fallback, _ = _standard_next(n)
                if fallback is not None:
                    match = {**match, "content": fallback, "gap": True}
            return _finalize(n, rule_id, config[rule_id], match)
    # Phòng thủ tuyệt đối: R11 bị tắt/lỗi vẫn phải có fallback
    cfg_r11 = config.get(C.RULE_R11, C.DEFAULT_RULES_CONFIG[C.RULE_R11])
    return _finalize(n, C.RULE_R11, cfg_r11, _eval_r11(n, cfg_r11) or {})
