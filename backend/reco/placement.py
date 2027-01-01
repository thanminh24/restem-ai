"""Placement — bài định vị đầu vào (P2 workstream B, specs/p2-personalization/spec.md).

Thiết kế (specs/refs/rules-r0-r12.md §3 "Placement"):
- Adaptive THÔ server-side: mỗi grade đo 3–4 skill tiên quyết, mỗi skill một
  thang 2–3 câu [chuẩn 🟡 → khó 🔴 / dễ 🟢]. Em bắt đầu ở câu chuẩn của khối
  lớp; khi CHẤM, server đi đúng đường leo/xuống: đúng chuẩn → xét câu khó,
  sai chuẩn → xét câu dễ; câu ngoài đường đi không tính điểm.
- "Em chưa học phần này" (khong_biet): không trừ điểm, đánh dấu skill trống,
  init mastery thấp (0.1) với n_obs = 0.
- Chấm SERVER-SIDE từ collection ``answer_keys`` (mẫu P1) — client không bao
  giờ cầm đáp án; GET đề tuyệt đối không chứa field đáp án.
- Kết quả init ``learner_profiles``: mastery + n_obs per-skill, placement_done,
  grade, updated_at; ghi event ``placement_done`` append-only vào ``events``.
  Nộp lại = làm lại từ đầu (ghi đè mastery/n_obs các skill placement).

Nguồn đề: ``db/seed/placement_bank.json`` — port từ
``the first frontend (programming-thcs.js)``
(PROGRAMMING_THCS_PLACEMENT), skill map sang concept_tag chuẩn P1
(sequence→thuat_toan, loops→vong_lap, logic→dieu_kien, data→bien_so,
debug→go_loi). File seed chứa CẢ câu + đáp án; loader ``seed_placement_bank``
tách: câu → ``placement_bank``, đáp án → ``answer_keys``.

Mọi hàm nhận ``now: str`` (ISO) từ caller — không tự đọc đồng hồ (D9).
"""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

BANK_SEED_PATH = Path(__file__).resolve().parents[2] / "db" / "seed" / "placement_bank.json"

# ── hằng số placement (riêng vùng B — constants.py là vùng A) ────────────────

# Skill tiên quyết đo theo khối lớp (refs §3: "chỉ đo 3–4 skill tiên quyết")
PLACEMENT_SKILLS_BY_GRADE: dict[int, tuple[str, ...]] = {
    6: ("thuat_toan", "vong_lap", "dieu_kien", "bien_so"),
    7: ("thuat_toan", "vong_lap", "dieu_kien", "bien_so"),
    8: ("vong_lap", "dieu_kien", "bien_so", "go_loi"),
    9: ("vong_lap", "dieu_kien", "bien_so", "go_loi"),
}

DIFF_DE = 1
DIFF_CHUAN = 2
DIFF_KHO = 3
# Thứ tự ra đề trong từng skill: bắt đầu câu 🟡 chuẩn của khối lớp (refs §3)
LADDER_ORDER: tuple[int, ...] = (DIFF_CHUAN, DIFF_KHO, DIFF_DE)

# Mastery khởi tạo theo đường đi adaptive (khớp hồ sơ persona refs §6:
# Minh placement bien_so 0.7 · dieu_kien 0.6 · vong_lap 0.35)
INIT_MASTERY_VUNG = 0.7  # đúng chuẩn + đúng khó
INIT_MASTERY_DAT = 0.6  # đúng chuẩn, sai/dừng ở câu khó
INIT_MASTERY_YEU = 0.35  # sai chuẩn, đúng câu dễ
INIT_MASTERY_HONG = 0.2  # sai chuẩn, sai câu dễ
INIT_MASTERY_KHONG_BIET = 0.1  # "Em chưa học phần này" / bỏ trống skill

EST_MINUTES_PER_QUESTION = 1  # ~12 câu → 12 phút (khung 10–15 phút refs §3)

# Ngưỡng trạng thái (refs §3: 0.4 / 0.6 / 0.85)
_NGUONG_CUNG_CO = 0.4
_NGUONG_DAT = 0.6
_NGUONG_VUNG = 0.85

INTRO_VI = "Bài test tư duy lập trình — đo cách em suy nghĩ theo bước, không cần biết trước cú pháp."
KHONG_BIET_VI = "Em chưa học phần này"

_UNAVAILABLE_VI = "Hệ thống dữ liệu đang gián đoạn — em thử lại sau ít phút nhé."

# Field public của một câu hỏi trả cho client — KHÔNG BAO GIỜ chứa đáp án
_QUESTION_PUBLIC_FIELDS: tuple[str, ...] = ("id", "skill", "difficulty", "prompt_vi", "options_vi")
# Field 'giống đáp án' — cấm xuất hiện trong doc câu hỏi (phòng thủ nhiều lớp)
_ANSWER_LIKE_FIELDS = frozenset(
    {"correct", "correct_answer", "answer", "answerIndex", "answer_index",
     "dap_an", "dap_an_dung", "explain_vi", "giai_thich", "answer_key"}
)


# ═════════════════════════════════════════════════════════════════════════════
# Bank file — load / validate / seed (tách câu ↔ đáp án, mẫu answer_keys P1)
# ═════════════════════════════════════════════════════════════════════════════


def load_bank_file(path: Optional[Path] = None) -> dict[str, Any]:
    """Đọc db/seed/placement_bank.json — raise nếu file thiếu/hỏng (fail fast)."""
    bank_path = path or BANK_SEED_PATH
    with open(bank_path, encoding="utf-8") as f:
        return json.load(f)


def validate_bank(data: dict[str, Any]) -> None:
    """Kiểm tra bank trước khi seed — KHÔNG nuốt lỗi.

    Quy tắc: id duy nhất; skill/difficulty hợp lệ; ≥2 lựa chọn; mỗi câu có
    đúng 1 answer_key với ``correct`` trong phạm vi options và ``explain_vi``
    không rỗng; câu hỏi không mang field đáp án; mỗi skill của mọi grade band
    có câu CHUẨN (bậc bắt đầu của adaptive).
    """
    questions = data.get("questions") or []
    keys = data.get("answer_keys") or {}
    if not questions:
        raise ValueError("placement_bank.json không có câu hỏi nào")

    known_skills = {s for band in PLACEMENT_SKILLS_BY_GRADE.values() for s in band}
    seen_ids: set[str] = set()
    for q in questions:
        qid = q.get("id")
        if not qid or qid in seen_ids:
            raise ValueError(f"Câu hỏi thiếu id hoặc id trùng: {qid!r}")
        seen_ids.add(qid)
        if q.get("skill") not in known_skills:
            raise ValueError(f"Câu {qid}: skill {q.get('skill')!r} ngoài bộ skill placement")
        if q.get("difficulty") not in (DIFF_DE, DIFF_CHUAN, DIFF_KHO):
            raise ValueError(f"Câu {qid}: difficulty {q.get('difficulty')!r} ngoài (1|2|3)")
        options = q.get("options_vi") or []
        if len(options) < 2:
            raise ValueError(f"Câu {qid}: cần ít nhất 2 lựa chọn")
        if not str(q.get("prompt_vi", "")).strip():
            raise ValueError(f"Câu {qid}: prompt_vi rỗng")
        leaked = set(q) & _ANSWER_LIKE_FIELDS
        if leaked:
            raise ValueError(f"Câu {qid}: mang field đáp án {sorted(leaked)} — phải nằm ở answer_keys")

        key = keys.get(qid)
        if not key or not key.get("questions"):
            raise ValueError(f"Câu {qid}: thiếu answer_key")
        entry = key["questions"][0]
        correct = entry.get("correct")
        if not isinstance(correct, int) or not 0 <= correct < len(options):
            raise ValueError(f"Câu {qid}: correct {correct!r} ngoài phạm vi 0..{len(options) - 1}")
        if not str(entry.get("explain_vi", "")).strip():
            raise ValueError(f"Câu {qid}: thiếu explain_vi")

    orphan_keys = set(keys) - seen_ids
    if orphan_keys:
        raise ValueError(f"answer_keys thừa cho câu không tồn tại: {sorted(orphan_keys)}")

    # Mỗi grade band: mọi skill phải có câu CHUẨN để adaptive bắt đầu được
    for grade, skills in PLACEMENT_SKILLS_BY_GRADE.items():
        for skill in skills:
            has_chuan = any(
                q["skill"] == skill and q["difficulty"] == DIFF_CHUAN for q in questions
            )
            if not has_chuan:
                raise ValueError(f"Grade {grade}: skill {skill} không có câu chuẩn (difficulty 2)")


def seed_placement_bank(db: Any, data: Optional[dict[str, Any]] = None) -> dict[str, int]:
    """Loader tách 2 phần (mẫu answer_keys P1): câu → ``placement_bank``,
    đáp án → ``answer_keys``. Doc id = id câu → idempotent (ghi đè tại chỗ).
    """
    bank = data if data is not None else load_bank_file()
    validate_bank(bank)

    for q in bank["questions"]:
        public = {f: q[f] for f in _QUESTION_PUBLIC_FIELDS}
        doc = {k: v for k, v in public.items() if k != "id"}
        db.collection("placement_bank").document(q["id"]).set(doc)
        db.collection("answer_keys").document(q["id"]).set(bank["answer_keys"][q["id"]])

    n = len(bank["questions"])
    logger.info("Seed placement_bank: %d câu + %d answer_keys", n, n)
    return {"questions": n, "answer_keys": n}


# ═════════════════════════════════════════════════════════════════════════════
# Logic thuần — chọn đề theo grade + chấm adaptive thô (TDD)
# ═════════════════════════════════════════════════════════════════════════════


def skills_for_grade(grade: int) -> tuple[str, ...]:
    """3–4 skill tiên quyết của khối lớp — ValueError nếu grade ngoài 6..9."""
    skills = PLACEMENT_SKILLS_BY_GRADE.get(grade)
    if skills is None:
        raise ValueError(f"Khối lớp {grade} ngoài phạm vi placement (6–9)")
    return skills


def _ladder_for_skill(questions: list[dict[str, Any]], skill: str) -> list[dict[str, Any]]:
    """Thang câu 1 skill theo LADDER_ORDER (chuẩn → khó → dễ), mỗi bậc 1 câu.

    Nhiều câu cùng bậc → chọn theo id nhỏ nhất (định danh, idempotent).
    Thiếu bậc CHUẨN → ValueError (adaptive không có điểm bắt đầu).
    """
    ladder: list[dict[str, Any]] = []
    for diff in LADDER_ORDER:
        rung = sorted(
            (q for q in questions if q["skill"] == skill and q["difficulty"] == diff),
            key=lambda q: q["id"],
        )
        if rung:
            ladder.append(rung[0])
        elif diff == DIFF_CHUAN:
            raise ValueError(f"Skill {skill}: bank không có câu chuẩn (difficulty 2)")
    return ladder


def build_paper(questions: list[dict[str, Any]], grade: int) -> dict[str, Any]:
    """Dựng đề cho khối lớp: mỗi skill 2–3 câu thứ tự [chuẩn, khó, dễ]."""
    skills = skills_for_grade(grade)
    paper_questions: list[dict[str, Any]] = []
    for skill in skills:
        paper_questions.extend(_ladder_for_skill(questions, skill))
    return {
        "grade": grade,
        "skills": list(skills),
        "questions": [
            {f: q[f] for f in _QUESTION_PUBLIC_FIELDS} for q in paper_questions
        ],
        "est_minutes": len(paper_questions) * EST_MINUTES_PER_QUESTION,
    }


def _is_correct(question: dict[str, Any], answer: dict[str, Any], correct_idx: int) -> bool:
    """Đối chiếu 1 câu — answer_index ngoài phạm vi tính là SAI, không exception."""
    idx = answer.get("answer_index")
    if not isinstance(idx, int):
        return False
    if not 0 <= idx < len(question.get("options_vi") or []):
        return False
    return idx == correct_idx


def _observed(answer: Optional[dict[str, Any]]) -> bool:
    """Câu có được trả lời thật không (khong_biet/bỏ trống = không quan sát)."""
    return answer is not None and not answer.get("khong_biet")


def _mastery_from_path(first_correct: bool, second: Optional[bool]) -> float:
    if first_correct:
        return INIT_MASTERY_VUNG if second else INIT_MASTERY_DAT
    return INIT_MASTERY_YEU if second else INIT_MASTERY_HONG


def trang_thai_mastery(mastery: float, khong_biet: bool) -> str:
    """Nhãn trạng thái theo ngưỡng refs §3 (0.4 / 0.6 / 0.85)."""
    if khong_biet:
        return "chua_hoc"
    if mastery < _NGUONG_CUNG_CO:
        return "can_cung_co"
    if mastery < _NGUONG_DAT:
        return "gan_dat"
    if mastery < _NGUONG_VUNG:
        return "dat"
    return "vung"


def score_placement(
    questions: list[dict[str, Any]],
    correct_by_qid: dict[str, int],
    answers_by_qid: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Chấm adaptive thô per-skill trên đường đi chuẩn → khó/dễ.

    Args:
        questions: các câu của đề (mỗi câu có id/skill/difficulty/options_vi).
        correct_by_qid: đáp án đúng server-side (index) theo id câu.
        answers_by_qid: bài làm — id câu → {"answer_index": int|None,
            "khong_biet": bool}; câu không có trong dict = bỏ trống.

    Returns:
        skill → {mastery, n_obs, khong_biet, trang_thai, duong_di}.

    Raises:
        KeyError: câu trên đường đi không có trong correct_by_qid (bank hỏng —
            không nuốt lỗi; validate_bank/seed chặn từ trước).
    """
    results: dict[str, dict[str, Any]] = {}
    skills_in_order: list[str] = []
    by_skill: dict[str, dict[int, dict[str, Any]]] = {}
    for q in questions:
        if q["skill"] not in by_skill:
            skills_in_order.append(q["skill"])
        by_skill.setdefault(q["skill"], {})[q["difficulty"]] = q

    for skill in skills_in_order:
        rungs = by_skill[skill]
        chuan = rungs.get(DIFF_CHUAN)
        if chuan is None:
            raise ValueError(f"Skill {skill}: đề không có câu chuẩn để chấm")

        first_answer = answers_by_qid.get(chuan["id"])
        if not _observed(first_answer):
            # "Em chưa học phần này" / bỏ trống: không trừ điểm, skill trống
            results[skill] = {
                "mastery": INIT_MASTERY_KHONG_BIET,
                "n_obs": 0,
                "khong_biet": True,
                "trang_thai": trang_thai_mastery(INIT_MASTERY_KHONG_BIET, True),
                "duong_di": [],
            }
            continue

        assert first_answer is not None  # _observed đã đảm bảo
        first_correct = _is_correct(chuan, first_answer, correct_by_qid[chuan["id"]])
        duong_di = [chuan["id"]]
        n_obs = 1

        # leo lên câu khó khi đúng, xuống câu dễ khi sai
        next_rung = rungs.get(DIFF_KHO) if first_correct else rungs.get(DIFF_DE)
        second: Optional[bool] = None
        if next_rung is not None:
            second_answer = answers_by_qid.get(next_rung["id"])
            if _observed(second_answer):
                assert second_answer is not None
                second = _is_correct(next_rung, second_answer, correct_by_qid[next_rung["id"]])
                duong_di.append(next_rung["id"])
                n_obs += 1

        mastery = _mastery_from_path(first_correct, second)
        results[skill] = {
            "mastery": mastery,
            "n_obs": n_obs,
            "khong_biet": False,
            "trang_thai": trang_thai_mastery(mastery, False),
            "duong_di": duong_di,
        }
    return results


def xep_loai_tong(results: dict[str, dict[str, Any]]) -> str:
    """Xếp loại chung (refs §3): hong_nen | dung_chuan | vung_nen."""
    values = list(results.values())
    if any(r["khong_biet"] or r["mastery"] < _NGUONG_CUNG_CO for r in values):
        return "hong_nen"
    if all(r["mastery"] >= INIT_MASTERY_VUNG for r in values):
        return "vung_nen"
    return "dung_chuan"


_MESSAGE_VI_BY_XEP_LOAI = {
    "vung_nen": (
        "Nền tảng của em rất vững! Em sẽ bắt đầu từ giữa khóa, "
        "bài đầu chỉ cần ôn nhanh 5 phút thôi."
    ),
    "dung_chuan": (
        "Em đã sẵn sàng học từ bài đầu tiên của lộ trình chuẩn. Cố lên nhé!"
    ),
    "hong_nen": (
        "Mình sẽ cùng ôn lại vài phần nền tảng trước khi vào bài mới — "
        "em cứ học theo lộ trình dành riêng cho em nhé."
    ),
}


# ═════════════════════════════════════════════════════════════════════════════
# Service — truy cập Firestore (server là người ghi duy nhất)
# ═════════════════════════════════════════════════════════════════════════════


def _db() -> Any:
    from backend.shared.firestore_client import get_db

    return get_db()


async def _run(action: str, fn):  # noqa: ANN001 — mẫu content/service.py
    try:
        return await asyncio.to_thread(fn)
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("placement %s failed: %s", action, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE_VI
        ) from exc


def _read_bank_questions(db: Any) -> list[dict[str, Any]]:
    """Đọc toàn bộ câu placement từ collection (KHÔNG chạm answer_keys).

    Collection trống → tự seed từ file (loader idempotent) rồi đọc lại —
    demo/emulator chạy được ngay không cần bước seed tay.
    """
    def _read() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for snap in db.collection("placement_bank").stream():
            doc = snap.to_dict() or {}
            doc["id"] = snap.id
            out.append(doc)
        return out

    questions = _read()
    if not questions:
        seed_placement_bank(db)
        questions = _read()
    return questions


def _read_correct_answers(db: Any, qids: list[str]) -> dict[str, int]:
    """Đáp án server-side từ ``answer_keys`` — thiếu key là lỗi hệ thống (503)."""
    correct: dict[str, int] = {}
    missing: list[str] = []
    for qid in qids:
        snap = db.collection("answer_keys").document(qid).get()
        data = snap.to_dict() if snap.exists else None
        entries = (data or {}).get("questions") or []
        if not entries or not isinstance(entries[0].get("correct"), int):
            missing.append(qid)
            continue
        correct[qid] = entries[0]["correct"]
    if missing:
        # Bank hỏng — báo lỗi rõ, không chấm sai lệch (không nuốt lỗi)
        raise RuntimeError(f"answer_keys thiếu/hỏng cho câu placement: {missing}")
    return correct


async def get_questions(grade: int) -> dict[str, Any]:
    """Đề placement cho khối lớp — KHÔNG kèm đáp án (bất biến P1)."""
    def _build() -> dict[str, Any]:
        db = _db()
        questions = _read_bank_questions(db)
        try:
            paper = build_paper(questions, grade)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc
        paper["intro_vi"] = INTRO_VI
        paper["khong_biet_vi"] = KHONG_BIET_VI
        return paper

    return await _run("get_questions", _build)


def _validate_submitted_ids(
    answers: list[dict[str, Any]], paper_qids: set[str]
) -> dict[str, dict[str, Any]]:
    """List câu trả lời → dict theo id; trùng id hoặc id ngoài đề → 400."""
    answers_by_qid: dict[str, dict[str, Any]] = {}
    for answer in answers:
        qid = answer["question_id"]
        if qid in answers_by_qid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Câu {qid} bị nộp trùng 2 lần — em tải lại trang rồi nộp lại nhé",
            )
        if qid not in paper_qids:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Câu {qid} không thuộc đề placement của khối lớp này",
            )
        answers_by_qid[qid] = answer
    return answers_by_qid


async def submit_placement(
    uid: str, grade: int, answers: list[dict[str, Any]], now: str
) -> dict[str, Any]:
    """Chấm server-side + init learner_profile + event (idempotent: ghi đè).

    Args:
        uid: học sinh nộp bài (từ token — client không tự xưng uid).
        grade: khối lớp 6–9 (router đã validate).
        answers: [{question_id, answer_index|None, khong_biet}].
        now: timestamp ISO từ ``shared/timeutil.now_iso`` ở tầng router (D9).
    """
    def _grade_and_write() -> dict[str, Any]:
        db = _db()
        questions = _read_bank_questions(db)
        try:
            paper = build_paper(questions, grade)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

        paper_questions = paper["questions"]
        answers_by_qid = _validate_submitted_ids(
            answers, {q["id"] for q in paper_questions}
        )
        correct_by_qid = _read_correct_answers(db, [q["id"] for q in paper_questions])
        results = score_placement(paper_questions, correct_by_qid, answers_by_qid)
        xep_loai = xep_loai_tong(results)
        khong_biet_skills = sorted(s for s, r in results.items() if r["khong_biet"])

        # learner_profiles — ghi đè mastery/n_obs các skill placement, GIỮ
        # nguyên field khác. Đọc-gộp-ghi cả doc (tránh lệch merge nông/sâu
        # giữa DemoFirestore và Firestore thật).
        profile_ref = db.collection("learner_profiles").document(uid)
        existing = profile_ref.get().to_dict() or {}
        mastery = dict(existing.get("mastery") or {})
        n_obs = dict(existing.get("n_obs") or {})
        for skill, r in results.items():
            mastery[skill] = r["mastery"]
            n_obs[skill] = r["n_obs"]
        profile_ref.set(
            {
                **existing,
                "mastery": mastery,
                "n_obs": n_obs,
                "grade": grade,
                "placement_done": True,
                "placement_xep_loai": xep_loai,
                "placement_message_vi": _MESSAGE_VI_BY_XEP_LOAI[xep_loai],
                "updated_at": now,
            }
        )

        # events append-only — server ghi, timestamp ISO thống nhất
        db.collection("events").document().set(
            {
                "student_uid": uid,
                "type": "placement_done",
                "payload": {
                    "grade": grade,
                    "xep_loai": xep_loai,
                    "mastery": {s: r["mastery"] for s, r in results.items()},
                    "khong_biet": khong_biet_skills,
                    "n_questions": sum(r["n_obs"] for r in results.values()),
                },
                "at": now,
            }
        )

        return {
            "placement_done": True,
            "grade": grade,
            "xep_loai": xep_loai,
            "skills": {
                s: {
                    "mastery": r["mastery"],
                    "n_obs": r["n_obs"],
                    "khong_biet": r["khong_biet"],
                    "trang_thai": r["trang_thai"],
                }
                for s, r in results.items()
            },
            "khong_biet": khong_biet_skills,
            "message_vi": _MESSAGE_VI_BY_XEP_LOAI[xep_loai],
        }

    return await _run("submit", _grade_and_write)


async def get_placement_result(uid: str) -> dict[str, Any]:
    """Return the persisted placement summary for the authenticated learner.

    The profile is the durable source of truth.  The two display fields added
    after the first placement rollout have a safe fallback for older profiles.
    """
    def _read() -> dict[str, Any]:
        profile = _db().collection("learner_profiles").document(uid).get().to_dict() or {}
        if not profile.get("placement_done"):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Em chưa hoàn thành bài kiểm tra đầu vào.",
            )

        xep_loai = str(profile.get("placement_xep_loai") or "dung_chuan")
        return {
            "placement_done": True,
            "grade": profile.get("grade"),
            "xep_loai": xep_loai,
            "message_vi": str(
                profile.get("placement_message_vi") or _MESSAGE_VI_BY_XEP_LOAI[xep_loai]
            ),
            "skills": {
                skill: {
                    "mastery": mastery,
                    "n_obs": (profile.get("n_obs") or {}).get(skill, 0),
                }
                for skill, mastery in (profile.get("mastery") or {}).items()
            },
        }

    return await _run("get_result", _read)
