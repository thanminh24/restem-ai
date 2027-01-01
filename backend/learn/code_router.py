"""Router luyện code P4 — 3 endpoint dưới ``/api/v1/learn/code`` (mount vào
learn router hiện có). Nền: P1 (content_items + answer_keys server-only), P2
(Elo per-skill + rule engine), P3 (XP idempotent, event append-only).

Bất biến thi hành tại đây (SPEC P4):
- ``GET /code/{item_id}`` KHÔNG bao giờ đọc ``answer_keys`` → không lộ test ẩn /
  ``solution_code``; chỉ trả ``starter_code`` + ``tests_public`` + hint đã mở.
- ``POST /code/submit`` server RE-RUN ``tests_all`` (kể cả test ẩn) — điểm client
  tự khai trong body bị BỎ QUA (schema không nhận). XP idempotent theo
  (uid, item, ngày) lấy MAX điểm; Elo per-skill từ skill của từng test.
- Sai lần 2+ cùng item → event ``code_struggle`` + engine P2 (giới hạn R1 chèn
  củng cố, vẫn tôn trọng R0 override + R11 fallback).
- ``POST /code/hint`` tầng 2 khóa tới khi có ≥1 lần nộp fail cùng item.

TÁI DÙNG (import, không copy): ``code_runner`` (chấm), ``xp_service`` (khóa
ledger), ``reco.learner_model`` (Elo), ``reco.service`` (đồng hồ + nạp ngữ cảnh
engine), ``reco.rule_engine``/``reco.logs`` (rẽ nhánh + log), ``learn.service
._restrict_rules`` (giới hạn rule như luồng quiz), ``assistant_lines``.
"""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.content import service as content_service
from backend.learn import assistant_lines
from backend.learn import code_runner
from backend.learn import constants as L
from backend.learn import service as learn_service
from backend.learn import streak_service, xp_service
from backend.learn.events import append_event
from backend.reco import constants as RC
from backend.reco import rule_engine
from backend.reco import service as reco_service
from backend.reco.learner_model import apply_observation
from backend.reco.logs import build_log_entry, write_log
from backend.shared import firestore_client
from backend.shared.auth import CurrentUser, require_role

logger = logging.getLogger(__name__)

code_router = APIRouter(tags=["learn-code"])

_student_only = require_role("student")

# ── Hằng số điểm code (SPEC P4 §Quyết định thiết kế) ─────────────────────────

XP_CODE_FULL = 25       # 100% tất cả test
XP_CODE_HALF = 10       # ≥ 50%
XP_CODE_EFFORT = 5      # < 50% (nỗ lực vẫn có điểm)
FULL_SCORE = 100
HALF_SCORE = 50
XP_REASON_CODE = "code_practice"
ATTEMPT_KIND = "code"

# Tham số hàng rào tài nguyên truyền vào code_runner — rỗng = dùng mặc định
# SPEC (CPU/AS/FSIZE/NPROC/timeout 5s). Test có thể monkeypatch để chạy nhanh.
CODE_RUN_KWARGS: dict[str, Any] = {}


# ── Schemas ──────────────────────────────────────────────────────────────────


class HintState(BaseModel):
    unlocked: bool
    text_vi: Optional[str] = None


class CodeItemResponse(BaseModel):
    item_id: str
    mode: str                 # "python" | "block"
    bridge: bool
    starter_code: str
    blockly_starter: Optional[Any] = None
    tests_public: list[dict[str, Any]]
    hint_1: HintState
    hint_2: HintState


class CodeSubmitRequest(BaseModel):
    """CHỈ item_id + source_code (+ kind/blockly_xml). Field lạ (score_pct/xp...)
    client gửi kèm bị pydantic BỎ QUA — điểm do server chấm."""

    item_id: str = Field(min_length=1)
    source_code: str = Field(default="")
    kind: str = Field(default="python")          # "python" | "blockly"
    blockly_xml: Optional[str] = None


class PerTest(BaseModel):
    idx: Any
    public: bool
    dung: bool
    thong_bao: str


class HiddenSummary(BaseModel):
    passed: int
    total: int


class CodeBranch(BaseModel):
    content_id: Optional[str] = None
    variant: Optional[str] = None
    reason_vi: str
    rule_fired: str


class HintUnlock(BaseModel):
    level_2: bool


class AssistantLine(BaseModel):
    text_vi: str
    sub_vi: str


class CodeSubmitResponse(BaseModel):
    item_id: str
    score_pct: int
    per_test: list[PerTest]              # CHỈ test public (test ẩn ẩn chi tiết)
    hidden: HiddenSummary                # test ẩn: chỉ đếm pass/total
    xp_delta: int
    xp_total: int
    level: int
    mastery_updated: bool
    branch: Optional[CodeBranch] = None
    hint_unlock: HintUnlock
    assistant_line: AssistantLine
    log_id: Optional[str] = None


class CodeHintRequest(BaseModel):
    item_id: str = Field(min_length=1)
    level: int = Field(ge=1, le=2)


class CodeHintResponse(BaseModel):
    item_id: str
    level: int
    text_vi: str


# ── Helpers ──────────────────────────────────────────────────────────────────


def _day_of(now: str) -> str:
    return streak_service.effective_day(now).isoformat()


def _require_visible(item: dict[str, Any], user: CurrentUser) -> None:
    """Học sinh chỉ thấy item đã published — bản nháp trả 404 (không lộ tồn tại)."""
    if item.get("type") not in ("exercise", "code"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Nội dung '{item.get('id')}' không phải bài luyện code",
        )
    if item.get("status") != "published" and user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy bài luyện: {item.get('id')}",
        )


def _code_attempts(db: Any, uid: str, item_id: str) -> list[dict[str, Any]]:
    out = []
    for snap in db.collection("attempts").where("student_uid", "==", uid).stream():
        row = snap.to_dict() or {}
        if row.get("item_id") == item_id and row.get("kind") == ATTEMPT_KIND:
            out.append(row)
    return out


def _has_failing_attempt(db: Any, uid: str, item_id: str) -> bool:
    return any(_as_int(a.get("score_pct")) < FULL_SCORE for a in _code_attempts(db, uid, item_id))


def _as_int(value: Any) -> int:
    try:
        if isinstance(value, bool):
            return 0
        return int(value)
    except (TypeError, ValueError):
        return 0


def _default_skill(item: dict[str, Any]) -> Optional[str]:
    skills = item.get("skill")
    if isinstance(skills, list):
        return next((s for s in skills if isinstance(s, str) and s), None)
    return None


def _difficulty(item: dict[str, Any]) -> str:
    variant = item.get("variant") if isinstance(item.get("variant"), dict) else {}
    diff = variant.get("difficulty")
    return diff if diff in RC.DIFFICULTY_RATING else "chuan"


def _xp_for_score(score_pct: int) -> int:
    if score_pct >= FULL_SCORE:
        return XP_CODE_FULL
    if score_pct >= HALF_SCORE:
        return XP_CODE_HALF
    return XP_CODE_EFFORT


def _score_band(score_pct: int) -> str:
    if score_pct >= FULL_SCORE:
        return L.BAND_HIGH
    if score_pct >= HALF_SCORE:
        return L.BAND_MID
    return L.BAND_LOW


def _most_failing_skill(results: list[dict[str, Any]], default: Optional[str]) -> Optional[str]:
    """Phân loại lỗi: skill có nhiều test fail nhất (SPEC P4)."""
    fails: Counter[str] = Counter()
    for r in results:
        skill = r.get("skill")
        if not r.get("passed") and isinstance(skill, str) and skill:
            fails[skill] += 1
    if fails:
        return fails.most_common(1)[0][0]
    return default


def _distinct_skills(results: list[dict[str, Any]], default: Optional[str]) -> list[str]:
    seen: list[str] = []
    for r in results:
        skill = r.get("skill")
        if isinstance(skill, str) and skill and skill not in seen:
            seen.append(skill)
    if not seen and isinstance(default, str) and default:
        seen.append(default)
    return seen


def _award_code_xp(db: Any, uid: str, item_id: str, score_pct: int, now: str) -> dict[str, Any]:
    """XP idempotent theo (uid, item, ngày) — lấy MAX điểm, cộng bù delta khi
    điểm (bậc XP) tăng, no-op khi không tăng. KHÔNG cộng chồng nộp lại."""
    day = _day_of(now)
    target = _xp_for_score(score_pct)
    key = xp_service.ledger_key(uid, XP_REASON_CODE, f"{item_id}__{day}")
    ledger_ref = db.collection("xp_ledger").document(key)
    snap = ledger_ref.get()
    totals = xp_service.get_totals(db, uid)

    if not snap.exists:
        ledger_ref.set({
            "student_uid": uid, "delta": target, "reason": XP_REASON_CODE,
            "ref": f"{item_id}__{day}", "at": now,
            "best_score": score_pct, "best_xp": target,
        })
        return _apply_xp_delta(db, uid, totals["xp_total"], target, now)

    prev = snap.to_dict() or {}
    prev_best_xp = xp_service.coerce_xp(prev.get("best_xp", prev.get("delta", 0)))
    if target <= prev_best_xp:
        return {"xp_delta": 0, "xp_total": totals["xp_total"], "level": totals["level"]}
    top_up = target - prev_best_xp
    ledger_ref.set({
        **prev, "delta": target, "best_xp": target,
        "best_score": max(_as_int(prev.get("best_score")), score_pct), "at": now,
    })
    return _apply_xp_delta(db, uid, totals["xp_total"], top_up, now)


def _apply_xp_delta(db: Any, uid: str, xp_total: int, delta: int, now: str) -> dict[str, Any]:
    new_total = xp_total + delta
    new_level = xp_service.level_for_xp(new_total)
    db.collection("learner_profiles").document(uid).set(
        {"xp_total": new_total, "level": new_level, "updated_at": now}, merge=True
    )
    return {"xp_delta": delta, "xp_total": new_total, "level": new_level}


def _run_struggle_engine(
    db: Any, uid: str, item: dict[str, Any], skill: Optional[str], now: str
) -> tuple[dict[str, Any], str]:
    """Emit event code_struggle + chạy engine giới hạn R1 (+R0/R11) → (branch, log_id)."""
    payload = {"content_id": item.get("id"), "skill": skill,
               "lesson_id": item.get("lesson_id")}
    append_event(db, student_uid=uid, event_type="code_struggle",
                 payload=payload, at=now, actor_uid=uid)
    trigger_event = {"student_uid": uid, "type": "code_struggle",
                     "payload": payload, "at": now}
    profile = reco_service.get_profile(db, uid)
    ctx = reco_service._load_ctx(
        db, uid, now, trigger_event=trigger_event,
        extra_inputs={"skill": skill}, profile=profile,
    )
    ctx["rules_config"] = learn_service._restrict_rules(ctx["rules_config"], {RC.RULE_R1})
    result = rule_engine.evaluate(ctx)
    entry = build_log_entry(
        student_id=uid, timestamp=now, trigger_event="code_struggle",
        inputs=result.inputs, rule_fired=result.rule_fired,
        content_id=result.content_id, variant=result.variant,
        reason_vi=result.reason_vi, teacher_override=result.teacher_override,
        content_gap=result.content_gap, flag=result.flag,
    )
    log_id = write_log(db, entry)
    branch = {"content_id": result.content_id, "variant": result.variant,
              "reason_vi": result.reason_vi, "rule_fired": result.rule_fired}
    return branch, log_id


# ── GET /code/{item_id} ──────────────────────────────────────────────────────


@code_router.get("/code/{item_id}", response_model=CodeItemResponse)
async def get_code_item(
    item_id: str,
    user: CurrentUser = Depends(_student_only),
) -> CodeItemResponse:
    """Đề bài: starter_code + tests_public + hint đã mở. TUYỆT ĐỐI không đọc
    answer_keys (không lộ test ẩn / solution_code)."""
    item = await content_service.get_item_or_404(item_id)
    _require_visible(item, user)
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    # Phòng thủ 2 lớp: strip mọi field 'giống đáp án' trước khi trả (bất biến P1).
    payload = content_service.strip_answer_fields(payload)

    hints = payload.get("hints")
    hints = [h for h in hints if isinstance(h, str)] if isinstance(hints, list) else []
    blockly_starter = payload.get("blockly_starter")
    mode = payload.get("mode") or ("block" if blockly_starter is not None else "python")

    db = firestore_client.get_db()
    unlocked_2 = _has_failing_attempt(db, user.uid, item_id)
    tests_public = payload.get("tests_public")
    tests_public = [t for t in tests_public if isinstance(t, dict)] \
        if isinstance(tests_public, list) else []

    return CodeItemResponse(
        item_id=item_id,
        mode=str(mode),
        bridge=bool(payload.get("bridge")),
        starter_code=str(payload.get("starter_code") or ""),
        blockly_starter=blockly_starter,
        tests_public=tests_public,
        hint_1=HintState(unlocked=True, text_vi=hints[0] if hints else None),
        hint_2=HintState(
            unlocked=unlocked_2,
            text_vi=hints[1] if (unlocked_2 and len(hints) > 1) else None,
        ),
    )


# ── POST /code/submit ────────────────────────────────────────────────────────


@code_router.post("/code/submit", response_model=CodeSubmitResponse)
async def submit_code(
    body: CodeSubmitRequest,
    user: CurrentUser = Depends(_student_only),
) -> CodeSubmitResponse:
    """Server RE-RUN tests_all → điểm thật + XP idempotent MAX + Elo per-skill +
    event; sai lần 2+ → code_struggle + engine R1 củng cố."""
    uid = user.uid
    db = firestore_client.get_db()
    now = reco_service.get_effective_now(db)

    item = await content_service.get_item_or_404(body.item_id)
    _require_visible(item, user)
    key = await content_service.get_answer_key(body.item_id)
    tests_all = (key or {}).get("tests_all") if isinstance(key, dict) else None
    if not isinstance(tests_all, list) or not tests_all:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Bài này chưa có bộ test trên hệ thống — báo đội nội dung kiểm tra",
        )

    # 1) RE-RUN cô lập (offload subprocess ra thread, không chặn event loop).
    report = await asyncio.to_thread(
        code_runner.run_tests, body.source_code, tests_all, **CODE_RUN_KWARGS
    )
    score_pct = report["score_pct"]
    results = report["results"]

    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    public_idx = {
        t.get("idx") for t in (payload.get("tests_public") or [])
        if isinstance(t, dict)
    }
    per_test: list[dict[str, Any]] = []
    hidden_pass = hidden_total = 0
    for r in results:
        if r.get("idx") in public_idx:
            per_test.append({"idx": r.get("idx"), "public": True,
                             "dung": bool(r["passed"]), "thong_bao": r["message"]})
        else:
            hidden_total += 1
            hidden_pass += 1 if r["passed"] else 0

    # 2) Elo per-skill (server là người ghi duy nhất) — mỗi test một quan sát.
    difficulty = _difficulty(item)
    default_skill = _default_skill(item)
    profile = reco_service.get_profile(db, uid)
    mastery_updated = False
    for r in results:
        skill = r.get("skill") or default_skill
        if not isinstance(skill, str) or not skill:
            continue
        profile = apply_observation(profile, skill, 1.0 if r["passed"] else 0.0,
                                    difficulty, now=now)
        mastery_updated = True
    profile["last_active_at"] = now
    profile["updated_at"] = now
    db.collection("learner_profiles").document(uid).set(profile, merge=True)

    # 3) attempts + event code_submit (append-only). Đếm fail TRƯỚC khi ghi.
    prior = _code_attempts(db, uid, body.item_id)
    prior_fails = sum(1 for a in prior if _as_int(a.get("score_pct")) < FULL_SCORE)
    is_first_try = len(prior) == 0
    is_fail = score_pct < FULL_SCORE
    is_block = body.kind in ("blockly", "block") or body.blockly_xml is not None

    db.collection("attempts").document().set({
        "student_uid": uid, "item_id": body.item_id, "kind": ATTEMPT_KIND,
        "score_pct": score_pct, "source_code": body.source_code,
        "blockly_xml": body.blockly_xml, "at": now,
    })
    append_event(
        db, student_uid=uid, event_type="code_submit",
        payload={
            "content_id": body.item_id, "lesson_id": item.get("lesson_id"),
            "skills": _distinct_skills(results, default_skill),
            "score": score_pct / 100.0, "score_pct": score_pct,
            "passed": not is_fail, "n_pass": report["passed"], "n_total": report["total"],
            "mode": "block" if is_block else "python", "first_try": is_first_try,
        },
        at=now, actor_uid=uid,
    )

    # 4) XP idempotent MAX theo (uid, item, ngày).
    xp = _award_code_xp(db, uid, body.item_id, score_pct, now)

    # 5) Sai lần 2+ cùng item → code_struggle + engine R1 củng cố.
    branch = None
    log_id = None
    if is_fail and prior_fails >= 1:
        skill = _most_failing_skill(results, default_skill)
        branch, log_id = _run_struggle_engine(db, uid, item, skill, now)

    hint_2_unlocked = is_fail or prior_fails >= 1
    assistant_line = assistant_lines.quiz_line(_score_band(score_pct))

    logger.info("Code %s của %s: %d%% (%d/%d) fail_truoc=%d struggle=%s",
                body.item_id, uid, score_pct, report["passed"], report["total"],
                prior_fails, bool(branch))
    return CodeSubmitResponse(
        item_id=body.item_id,
        score_pct=score_pct,
        per_test=[PerTest(**p) for p in per_test],
        hidden=HiddenSummary(passed=hidden_pass, total=hidden_total),
        xp_delta=xp["xp_delta"],
        xp_total=xp["xp_total"],
        level=xp["level"],
        mastery_updated=mastery_updated,
        branch=CodeBranch(**branch) if branch else None,
        hint_unlock=HintUnlock(level_2=hint_2_unlocked),
        assistant_line=AssistantLine(**assistant_line),
        log_id=log_id,
    )


# ── POST /code/hint ──────────────────────────────────────────────────────────


@code_router.post("/code/hint", response_model=CodeHintResponse)
async def code_hint(
    body: CodeHintRequest,
    user: CurrentUser = Depends(_student_only),
) -> CodeHintResponse:
    """Hint ladder 2 tầng: tầng 1 luôn mở; tầng 2 CHỈ mở sau ≥1 lần nộp fail
    cùng item (403 nếu chưa) — trả hint đã duyệt + event hint_used."""
    uid = user.uid
    db = firestore_client.get_db()
    item = await content_service.get_item_or_404(body.item_id)
    _require_visible(item, user)

    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    hints = payload.get("hints")
    hints = [h for h in hints if isinstance(h, str)] if isinstance(hints, list) else []
    if len(hints) < body.level:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Bài này chưa có gợi ý tầng {body.level}",
        )

    if body.level == 2 and not _has_failing_attempt(db, uid, body.item_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Gợi ý chi tiết mở sau khi em thử nộp bài một lần nhé — "
                   "cứ mạnh dạn thử trước đã!",
        )

    now = reco_service.get_effective_now(db)
    append_event(db, student_uid=uid, event_type="hint_used",
                 payload={"content_id": body.item_id, "level": body.level},
                 at=now, actor_uid=uid)
    return CodeHintResponse(item_id=body.item_id, level=body.level,
                            text_vi=hints[body.level - 1])
