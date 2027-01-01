"""Pipeline Content Factory ①–⑥ (SPEC P1 — bảng bước ② GA → ⑥ VAR).

- ① ``create_run``: nhận requirements, ghi ``pipeline_runs`` với s1 done.
- ``advance_run``: chạy bước kế tiếp — ② nháp giáo án → ③ xác nhận sửa tay →
  ④ summarize + keywords→skill → ⑤ song song slide/quiz/script
  (``asyncio.gather`` 3 lời gọi Gemini) + ⑤c′ ``enqueue_render`` →
  ⑥ biến thể 🟢🔴 từ bản chuẩn 🟡.
- ⑦⑧ đi qua router ``/review/submit`` + ``/review/{id}/decision`` (không qua advance).

Mỗi bước ghi ``steps.sN {status, started_at, finished_at, detail}`` (đồng hồ
D2) + ``pipeline_timestamps`` lên items. Lỗi parse/validate → step ``error`` +
HTTP 502 kèm văn bản thô (creator sửa tay / bấm "Tạo lại") — KHÔNG nuốt lỗi,
KHÔNG bao giờ đẩy nội dung hỏng vào Bank. Đáp án quiz/exercise TÁCH vào
``answer_keys`` ngay lúc ghi.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.content import llm_cache
from backend.content import service
from backend.content.parse import (
    ContentValidationError,
    ParseError,
    ScriptTooLong,
    parse_json_5_layers,
    validate_bien_the,
    validate_giao_an,
    validate_quiz,
    validate_script,
    validate_slides,
    validate_summarize,
)
from backend.content.prompts import build_prompt, build_reask_prompt
from backend.content.schemas import (
    CONCEPT_TAG_WHITELIST,
    AdvanceRequest,
    PipelineRequirements,
)
from backend.shared.auth import CurrentUser
from backend.shared.timeutil import now_iso
from backend.workers import video_render

logger = logging.getLogger(__name__)

MAX_STEP_VIA_ADVANCE = 6  # ⑦⑧ đi qua Review Queue, không qua advance

_RAW_TEXT_PREVIEW_CHARS = 4000

# Bước N → field pipeline_timestamps trên item (đồng hồ D2).
_TS_FIELD_BY_STEP = {
    1: "b1_requirements_at",
    2: "b2_giao_an_at",
    3: "b3_reviewed_at",
    4: "b4_summarize_at",
    5: "b5_generated_at",
    6: "b6_variants_at",
}


def _step_key(n: int) -> str:
    return f"s{n}"


def _pending_steps() -> dict[str, dict[str, Any]]:
    return {
        _step_key(n): {"status": "pending", "started_at": None, "finished_at": None, "detail": ""}
        for n in range(1, 9)
    }


def _khung_cong_van(grade: str) -> str:
    """Tiểu học (1–5) → 2345; THCS/THPT → 5512 (refs prompts §2)."""
    digits = "".join(ch for ch in str(grade) if ch.isdigit())
    if digits and int(digits) <= 5:
        return "2345"
    return "5512"


# ─────────────────────────────────────────────────────────────────────────────
# ① Tạo run
# ─────────────────────────────────────────────────────────────────────────────


async def create_run(requirements: PipelineRequirements, created_by: str) -> dict[str, Any]:
    lesson = await service.get_doc("lessons", requirements.lesson_id)
    if lesson is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy bài học đích: {requirements.lesson_id}",
        )

    ts = now_iso()
    steps = _pending_steps()
    steps["s1"] = {
        "status": "done",
        "started_at": ts,
        "finished_at": ts,
        "detail": "Requirements đã nhận từ creator",
    }
    run = {
        "lesson_id": requirements.lesson_id,
        "requirements": requirements.model_dump(),
        "current_step": 1,
        "steps": steps,
        "item_ids": [],
        "created_by": created_by,
        "created_at": ts,
    }
    run_id = await service.add_doc("pipeline_runs", run)
    return {**run, "id": run_id}


async def get_run_or_404(run_id: str) -> dict[str, Any]:
    run = await service.get_doc("pipeline_runs", run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy pipeline run: {run_id}",
        )
    return run


async def list_runs() -> list[dict[str, Any]]:
    runs = await service.query_docs("pipeline_runs")
    return sorted(runs, key=lambda r: r.get("created_at", ""), reverse=True)


# ─────────────────────────────────────────────────────────────────────────────
# Advance — chạy bước kế tiếp
# ─────────────────────────────────────────────────────────────────────────────


async def advance_run(
    run_id: str, actor: CurrentUser, body: Optional[AdvanceRequest] = None
) -> dict[str, Any]:
    run = await get_run_or_404(run_id)
    next_step = int(run.get("current_step", 1)) + 1
    if next_step > MAX_STEP_VIA_ADVANCE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Pipeline đã xong bước ⑥ — bước ⑦ nộp duyệt dùng POST /review/submit",
        )

    await _mark_step(run, next_step, "running", detail="")

    try:
        if next_step == 2:
            detail = await _step2_giao_an(run)
        elif next_step == 3:
            detail = await _step3_confirm(run, body)
        elif next_step == 4:
            detail = await _step4_summarize(run)
        elif next_step == 5:
            detail = await _step5_parallel(run, actor)
        else:  # next_step == 6
            detail = await _step6_variants(run, actor)
    except HTTPException as exc:
        await _mark_step(run, next_step, "error", detail=str(exc.detail))
        raise
    except ParseError as exc:
        raw_preview = exc.raw_text[:_RAW_TEXT_PREVIEW_CHARS]
        await _mark_step(
            run, next_step, "error",
            detail=f"Parse hỏng sau 5 tầng. Văn bản thô:\n{raw_preview}",
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={
                "message": "AI trả về nội dung không đọc được — em bấm 'Tạo lại' hoặc sửa tay.",
                "raw_text": raw_preview,
            },
        ) from exc
    except ContentValidationError as exc:
        await _mark_step(run, next_step, "error", detail=str(exc))
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"message": f"Nội dung AI không đạt kiểm tra: {exc}", "raw_text": ""},
        ) from exc

    run["current_step"] = next_step
    await _mark_step(run, next_step, "done", detail=detail)
    return run


async def _mark_step(run: dict[str, Any], n: int, step_status: str, detail: str) -> None:
    """Cập nhật steps.sN trên object run + ghi cả doc (đồng hồ D2)."""
    key = _step_key(n)
    steps = dict(run.get("steps") or _pending_steps())
    step = dict(steps.get(key) or {})
    ts = now_iso()
    if step_status == "running":
        step.update({"status": "running", "started_at": ts, "finished_at": None, "detail": detail})
    else:
        step.update({"status": step_status, "finished_at": ts})
        if detail:
            step["detail"] = detail
    steps[key] = step
    run["steps"] = steps
    await service.set_doc("pipeline_runs", run["id"], run)


# ─────────────────────────────────────────────────────────────────────────────
# Từng bước
# ─────────────────────────────────────────────────────────────────────────────


async def _reask(raw_text: str) -> Optional[str]:
    """Tầng 5 parse — gọi lại Gemini 'chỉ trả JSON'."""
    return await llm_cache.generate_with_cache(build_reask_prompt(raw_text))


async def _call_and_parse(
    prompt: str,
    validator,
    *,
    wrap_list_key: Optional[str] = None,
) -> tuple[dict[str, Any], list[str]]:
    """Gọi Gemini (cache) → 5 tầng parse → validator. Hỏng thì xoá cache để 'Tạo lại' thật."""
    response = await llm_cache.generate_with_cache(prompt)
    try:
        parsed = await parse_json_5_layers(response, reask=_reask, wrap_list_key=wrap_list_key)
        data, warnings = validator(parsed.data)
    except (ParseError, ContentValidationError):
        await llm_cache.invalidate_prompt(prompt)
        raise
    if parsed.layer > 1:
        warnings = [*warnings, f"Parse phải dùng tầng {parsed.layer}"]
    return data, warnings


def _req(run: dict[str, Any]) -> PipelineRequirements:
    return PipelineRequirements(**run["requirements"])


async def _step2_giao_an(run: dict[str, Any]) -> str:
    req = _req(run)
    prompt = build_prompt(
        "02_giao_an",
        khoi_lop=req.grade,
        mon=req.subject,
        muc_tieu=req.muc_tieu_vi,
        thoi_luong=f"{req.duration_min} phút",
        docs_text=req.docs_text or "(không có)",
        khung_cong_van=_khung_cong_van(req.grade),
    )
    data, warnings = await _call_and_parse(prompt, validate_giao_an)
    run["giao_an"] = data
    return "; ".join(["Nháp giáo án đã sinh (origin=ai_draft)", *warnings])


async def _step3_confirm(run: dict[str, Any], body: Optional[AdvanceRequest]) -> str:
    if not run.get("giao_an"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chưa có nháp giáo án (bước ② chưa xong) — không thể xác nhận ③",
        )
    if body is not None and body.giao_an is not None:
        if not isinstance(body.giao_an, dict) or not body.giao_an.get("tien_trinh"):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Giáo án sửa tay không hợp lệ — cần trường tien_trinh",
            )
        run["giao_an"] = body.giao_an
        return "Creator đã sửa và duyệt giáo án (③)"
    return "Creator xác nhận giáo án đạt (③)"


async def _step4_summarize(run: dict[str, Any]) -> str:
    req = _req(run)
    import json

    prompt = build_prompt(
        "04_summarize",
        khoi_lop=req.grade,
        mon=req.subject,
        concept_tags=", ".join(CONCEPT_TAG_WHITELIST),
        giao_an_json=json.dumps(run["giao_an"], ensure_ascii=False),
    )
    data, warnings = await _call_and_parse(
        prompt, lambda d: validate_summarize(d, CONCEPT_TAG_WHITELIST)
    )
    run["dan_y_keywords"] = data
    n_kw = len(data.get("keywords", []))
    return "; ".join([f"Dàn ý + {n_kw} keywords đã sinh", *warnings])


def _item_timestamps(run: dict[str, Any], upto_step: int) -> dict[str, Optional[str]]:
    steps = run.get("steps") or {}
    out: dict[str, Optional[str]] = {}
    for n, field in _TS_FIELD_BY_STEP.items():
        if n < upto_step:
            out[field] = (steps.get(_step_key(n)) or {}).get("finished_at")
        elif n == upto_step:
            out[field] = now_iso()
        else:
            out[field] = None
    out["b7_submitted_at"] = None
    out["b8_published_at"] = None
    return out


def _base_item(
    run: dict[str, Any],
    *,
    item_type: str,
    payload: dict[str, Any],
    skills: list[str],
    actor_uid: str,
    difficulty: str = "chuan",
    est_minutes: int = 10,
    step: int = 5,
) -> dict[str, Any]:
    req = _req(run)
    ts = now_iso()
    return {
        "lesson_id": run["lesson_id"],
        "course_id": run.get("course_id", ""),
        "type": item_type,
        "variant": {"difficulty": difficulty, "grade_voice": req.grade},
        "skill": skills,
        "grade": req.grade,
        "curriculum_ref": "",
        "est_minutes": est_minutes,
        "status": "draft",
        "origin": "ai_draft",
        "payload": payload,
        "pipeline_timestamps": _item_timestamps(run, step),
        "run_id": run["id"],
        "created_by": actor_uid,
        "created_at": ts,
        "updated_at": ts,
    }


def _skills_from_keywords(run: dict[str, Any]) -> list[str]:
    keywords = (run.get("dan_y_keywords") or {}).get("keywords", [])
    seen: list[str] = []
    for kw in keywords:
        tag = kw.get("concept_tag")
        if tag and tag != "khac" and tag not in seen:
            seen.append(tag)
    return seen


def _split_quiz(questions: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Separate quiz questions into a student payload and a server-only answer key."""
    public, key = [], []
    for idx, question in enumerate(questions):
        public.append(
            {
                "idx": idx,
                "cau_hoi": question["cau_hoi"],
                "lua_chon": question["lua_chon"],
                "concept_tag": question.get("concept_tag", ""),
                "distractor_tags": question.get("distractor_tags", {}),
            }
        )
        key.append(
            {
                "idx": idx,
                "correct": question["dap_an_dung"],
                "explain_vi": question.get("giai_thich", ""),
            }
        )
    return {"questions": public}, {"questions": key}


def _split_worksheet(sheet: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Separate a worksheet into the student copy and its answer key.

    Written questions are numbered after the multiple-choice ones. Their key
    holds marking hints instead of a correct option.
    """
    choices, written, key = [], [], []
    for idx, question in enumerate(sheet.get("trac_nghiem", [])):
        choices.append(
            {
                "idx": idx,
                "cau_hoi": question.get("cau_hoi", ""),
                "lua_chon": question.get("lua_chon", []),
                "concept_tag": question.get("concept_tag", ""),
            }
        )
        key.append({"idx": idx, "correct": question.get("dap_an_dung"), "explain_vi": ""})
    for idx, question in enumerate(sheet.get("tu_luan", []), start=len(choices)):
        written.append(
            {
                "idx": idx,
                "de_bai": question.get("de_bai", ""),
                "concept_tag": question.get("concept_tag", ""),
            }
        )
        hints = " • ".join(question.get("goi_y_cham", []))
        key.append({"idx": idx, "correct": None, "explain_vi": hints})
    return {"trac_nghiem": choices, "tu_luan": written}, {"questions": key}


async def _step5_parallel(run: dict[str, Any], actor: CurrentUser) -> str:
    req = _req(run)
    if not run.get("dan_y_keywords"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chưa có dàn ý + keywords (bước ④ chưa xong)",
        )
    import json

    dan_y_json = json.dumps(run["dan_y_keywords"], ensure_ascii=False)
    common = {"khoi_lop": req.grade, "mon": req.subject}

    slide_prompt = build_prompt("05a_slide", dan_y_keywords_json=dan_y_json, **common)
    quiz_prompt = build_prompt(
        "05b_quiz",
        dan_y_keywords_json=dan_y_json,
        so_cau=req.so_cau_quiz,
        so_trac_nghiem=req.so_trac_nghiem,
        so_tu_luan=req.so_tu_luan,
        **common,
    )
    script_prompt = build_prompt("05c_script_video", dan_y_keywords_json=dan_y_json, **common)

    # ⑤ PAR — 3 nhánh song song, đúng spec: asyncio.gather 3 lời gọi Gemini
    slide_task = _call_and_parse(
        slide_prompt, lambda d: validate_slides(d, CONCEPT_TAG_WHITELIST), wrap_list_key="slides"
    )
    quiz_task = _call_and_parse(
        quiz_prompt,
        lambda d: validate_quiz(d, CONCEPT_TAG_WHITELIST, expected_quiz_count=req.so_cau_quiz),
    )
    script_task = _call_script_with_retry(script_prompt)
    (slides, w_a), (quiz, w_b), (script, w_c) = await asyncio.gather(
        slide_task, quiz_task, script_task
    )

    skills = _skills_from_keywords(run)
    item_ids: list[str] = []

    # ⑤a — slide item (không có đáp án nào để tách)
    slide_item = _base_item(
        run,
        item_type="slide",
        payload={"ten_bai": slides.get("ten_bai", ""), "slides": slides["slides"]},
        skills=skills,
        actor_uid=actor.uid,
        est_minutes=10,
    )
    item_ids.append(await service.create_item_with_answer_key(slide_item, None))

    # ⑤b — quiz item: câu hỏi vào payload, đáp án + giải thích TÁCH vào answer_keys
    quiz_payload, quiz_key = _split_quiz(quiz["quiz"])
    quiz_item = _base_item(
        run,
        item_type="quiz",
        payload=quiz_payload,
        skills=skills,
        actor_uid=actor.uid,
        est_minutes=10,
    )
    item_ids.append(await service.create_item_with_answer_key(quiz_item, quiz_key))

    # ⑤b — phiếu bài tập (exercise): 2 bản HS/GV từ MỘT bộ JSON — bản HS không đáp án
    sheet_payload, sheet_key = _split_worksheet(quiz.get("phieu_bai_tap") or {})
    if sheet_key["questions"]:
        exercise_item = _base_item(
            run,
            item_type="exercise",
            payload=sheet_payload,
            skills=skills,
            actor_uid=actor.uid,
            est_minutes=15,
        )
        item_ids.append(await service.create_item_with_answer_key(exercise_item, sheet_key))

    # ⑤c — video item (script) + ⑤c′ enqueue render job (hợp đồng worker B)
    video_item = _base_item(
        run,
        item_type="video",
        payload={"script": script, "video_path": "", "duration_s": 0},
        skills=skills,
        actor_uid=actor.uid,
        est_minutes=2,
    )
    video_item_id = await service.create_item_with_answer_key(video_item, None)
    item_ids.append(video_item_id)

    script_vi = " ".join(
        str(seg.get("loi_doc", "")) for seg in script.get("phan_doan", [])
    ).strip()
    slide_texts = [
        " — ".join([s.get("tieu_de", ""), *s.get("gach_dau_dong", [])])
        for s in slides["slides"]
    ]
    await video_render.enqueue_render(video_item_id, script_vi, slide_texts)

    run["item_ids"] = [*run.get("item_ids", []), *item_ids]
    warnings = [*w_a, *w_b, *w_c]
    return "; ".join(
        [f"⑤ xong: {len(item_ids)} items (slide/quiz/exercise/video) + render job", *warnings]
    )


async def _call_script_with_retry(script_prompt: str) -> tuple[dict[str, Any], list[str]]:
    """⑤c — script quá 280 từ → gọi lại 1 lần với chỉ thị 'rút còn N từ' (refs §1.4)."""
    try:
        return await _call_and_parse(script_prompt, validate_script)
    except ScriptTooLong as exc:
        await llm_cache.invalidate_prompt(script_prompt)
        retry_prompt = (
            f"{script_prompt}\n\nCHÚ Ý: kịch bản trước dài {exc.word_count} từ. "
            f"BẮT BUỘC rút còn tối đa {exc.max_words} từ đọc, giữ nguyên cấu trúc hook/3 ý chính/chốt."
        )
        data, warnings = await _call_and_parse(retry_prompt, validate_script)
        return data, [*warnings, f"Script lần 1 dài {exc.word_count} từ — đã gọi lại rút gọn"]


async def _step6_variants(run: dict[str, Any], actor: CurrentUser) -> str:
    req = _req(run)
    if not run.get("item_ids"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Chưa có items từ bước ⑤ — không thể sinh biến thể ⑥",
        )
    import json

    # Nguồn: items quiz/exercise bản chuẩn 🟡 của run
    sources: list[dict[str, Any]] = []
    for item_id in run["item_ids"]:
        item = await service.get_doc("content_items", item_id)
        if (
            item
            and item.get("type") in ("quiz", "exercise")
            and (item.get("variant") or {}).get("difficulty") == "chuan"
        ):
            sources.append(item)
    if not sources:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Run không có quiz/exercise bản chuẩn để sinh biến thể",
        )

    async def _variants_for(source: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
        key = await service.get_answer_key(source["id"]) or {"questions": []}
        bai_goc = {
            "goc_id": source["id"],
            "type": source["type"],
            "payload": source.get("payload", {}),
            "dap_an": key.get("questions", []),  # server-side — được phép đưa vào prompt
        }
        prompt = build_prompt(
            "06_bien_the",
            khoi_lop=req.grade,
            mon=req.subject,
            bai_goc_json=json.dumps(bai_goc, ensure_ascii=False),
        )
        data, warnings = await _call_and_parse(
            prompt, lambda d: validate_bien_the(d, CONCEPT_TAG_WHITELIST)
        )
        return source, {"data": data, "warnings": warnings}

    results = await asyncio.gather(*(_variants_for(s) for s in sources))

    new_ids: list[str] = []
    all_warnings: list[str] = []
    for source, result in results:
        data = result["data"]
        all_warnings.extend(result["warnings"])
        for bt in data["bien_the"]:
            payload = {
                "goc_id": source["id"],
                "de_bai": bt["de_bai"],
                "goi_y": bt.get("goi_y", []),
                "concept_tag": bt.get("concept_tag", data.get("concept_tag", "")),
            }
            item = _base_item(
                run,
                item_type=source["type"],
                payload=payload,
                skills=source.get("skill", []),
                actor_uid=actor.uid,
                difficulty=bt["difficulty"],
                est_minutes=10,
                step=6,
            )
            answer_key = {
                "questions": [{"idx": 0, "correct": bt.get("dap_an"), "explain_vi": ""}]
            }
            new_ids.append(await service.create_item_with_answer_key(item, answer_key))

    # Ghi b6 lên các item ⑤ của run (đồng hồ D2)
    b6_ts = now_iso()
    for item_id in run["item_ids"]:
        await service.update_doc(
            "content_items",
            item_id,
            {"pipeline_timestamps": {
                **(((await service.get_doc("content_items", item_id)) or {}).get("pipeline_timestamps") or {}),
                "b6_variants_at": b6_ts,
            }},
        )

    run["item_ids"] = [*run["item_ids"], *new_ids]
    return "; ".join(
        [f"⑥ xong: {len(new_ids)} biến thể 🟢🔴 từ {len(sources)} bản chuẩn 🟡", *all_warnings]
    )
