"""Curriculum generation DAG — outline → approval gate → per-lecture fan-out.

Architecture:
  generate_outline()       Stage 1: Gemini outline → Firestore, status="draft"
  generate_all_lectures()  Stage 2: For each entry, asyncio.gather fan-out for
                           slides/exercises/quiz/script; lectures run sequentially
                           to stay within Gemini rate limits.
  regenerate_lecture()     Re-runs one lecture's fan-out without touching others.

Provider selection is done at call site (router passes the correct provider).
This module does NOT import any concrete provider — only TrackProvider ABC.

TrackProvider registry allows Phase 9 to add code track without editing core:
  from backend.curriculum_core.pipeline import register_provider
  register_provider(CodeProvider())
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from backend.curriculum_core.providers_base import TrackProvider, _prompt_str
from backend.curriculum_core.firestore_ops import (
    get_curriculum,
    get_lecture_by_order,
    save_curriculum,
    save_lecture,
)

logger = logging.getLogger(__name__)

# ── Provider registry ──────────────────────────────────────────────────────

_PROVIDER_REGISTRY: dict[str, TrackProvider] = {}


def register_provider(provider: TrackProvider) -> None:
    """Register a TrackProvider.  Call once at module import time per track."""
    _PROVIDER_REGISTRY[provider.track_name] = provider
    logger.info(f"✅ TrackProvider registered: {provider.track_name}")


def get_provider(track: str) -> TrackProvider:
    if track not in _PROVIDER_REGISTRY:
        available = list(_PROVIDER_REGISTRY)
        raise ValueError(
            f"No provider for track '{track}'. Registered: {available}"
        )
    return _PROVIDER_REGISTRY[track]


# ── Helpers ────────────────────────────────────────────────────────────────

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _gemini(prompt: str) -> Optional[str]:
    from backend.shared.gemini_client import get_gemini_client
    client = get_gemini_client()
    return await client.generate(prompt)


def _parse_json_list(text: Optional[str]) -> list:
    """Extract a JSON list from Gemini output using multiple fallback strategies."""
    if not text:
        return []
    # Fenced code block
    for pattern in [
        r"```(?:json)?\s*([\s\S]*?)```",
        r"(\[[\s\S]*?\])",
    ]:
        m = re.search(pattern, text, re.DOTALL)
        if m:
            try:
                result = json.loads(m.group(1))
                if isinstance(result, list):
                    return result
            except json.JSONDecodeError:
                continue
    # Direct parse
    try:
        result = json.loads(text)
        return result if isinstance(result, list) else []
    except json.JSONDecodeError:
        return []


def _text_if_ambiguous(position: Any, options: Any) -> Any:
    """Turn a position into the option's text when an option reads like a number.

    With options "1", "2", "3", a stored "1" would later be read as the first
    option's text instead of the second position.
    """
    if not isinstance(options, list) or not str(position).isdecimal():
        return position
    index = int(position)
    if index < len(options) and str(position) in [str(option) for option in options]:
        return options[index]
    return position


def _normalise_quiz(raw: list) -> list[dict]:
    """Coerce Gemini quiz output into the frozen Phase-6/10 quiz shape."""
    result: list[dict] = []
    for i, q in enumerate(raw):
        if not isinstance(q, dict):
            continue
        options = q.get("options") or q.get("choices")
        # `is not None` rather than truthiness: correct_index 0 (option A) is a
        # valid answer that `or` would discard, silently leaving the question
        # with no correct answer for the grader.
        key = next(
            (k for k in ("correct", "correct_index", "answer") if q.get(k) is not None),
            None,
        )
        correct = "" if key is None else q[key]
        if key == "correct_index":
            correct = _text_if_ambiguous(correct, options)
        result.append({
            "id": str(q.get("id", f"q{i + 1}")),
            "prompt": str(q.get("prompt") or q.get("question", "")),
            "type": q.get("type", "mcq"),
            "options": options if isinstance(options, list) else None,
            "correct": str(correct),
            "explanation": q.get("explanation"),
        })
    return result


# ── Stage 1: Outline ──────────────────────────────────────────────────────

async def generate_outline(
    curriculum_id: str,
    spec: dict,
    provider: TrackProvider,
    author_id: str,
) -> None:
    """Generate curriculum outline via Gemini and persist to Firestore.

    Sets status='draft' on success, 'failed' if Gemini is unavailable.
    """
    prompt = _prompt_str(provider.build_outline_prompt(spec))
    text = await _gemini(prompt)

    if text is None:
        logger.warning(f"Outline generation skipped (Gemini unavailable): {curriculum_id}")
        await save_curriculum(curriculum_id, {"status": "failed", "updatedAt": _now_iso()})
        return

    raw = _parse_json_list(text)
    max_lectures = spec.get("lecture_count", 5)

    outline: list[dict] = []
    for i, entry in enumerate(raw[:max_lectures]):
        if not isinstance(entry, dict):
            continue
        outline.append({
            "order": entry.get("order", i + 1),
            "title": entry.get("title", f"Bài {i + 1}"),
            "objectives": entry.get("objectives", []) if isinstance(entry.get("objectives"), list) else [],
        })

    await save_curriculum(curriculum_id, {
        "status": "draft",
        "outline": outline,
        "lectureCount": len(outline),
        "updatedAt": _now_iso(),
    })
    logger.info(f"Outline ready: {curriculum_id} ({len(outline)} entries)")


# ── Stage 2: Per-lecture fan-out ──────────────────────────────────────────

async def _generate_single_lecture(
    curriculum_id: str,
    outline_entry: dict,
    spec: dict,
    provider: TrackProvider,
    author_id: str,
    lecture_id: Optional[str] = None,
) -> str:
    """Run all fan-out stages for one lecture and persist to Firestore."""
    if lecture_id is None:
        lecture_id = str(uuid.uuid4())

    # Stage: Lecture body (HTML).  Never overwrite an existing lecture with an
    # empty response: a depleted key pool returns ``None`` and regeneration
    # must fail visibly while preserving the teacher's last good version.
    lecture_text = await _gemini(_prompt_str(provider.build_lecture_prompt(outline_entry, spec)))
    if not lecture_text or not lecture_text.strip():
        raise RuntimeError("Gemini không phản hồi nội dung bài giảng.")

    # Stage: Parallel fan-out — slides, exercises, quiz, script
    slide_p   = _prompt_str(provider.build_slide_prompt(lecture_text, outline_entry))
    ex_p      = _prompt_str(provider.build_exercise_prompt(lecture_text, outline_entry))
    quiz_p    = _prompt_str(provider.build_quiz_prompt(lecture_text, outline_entry))
    script_p  = _prompt_str(provider.build_script_prompt(lecture_text, outline_entry))

    slides_t, ex_t, quiz_t, script_t = await asyncio.gather(
        _gemini(slide_p),
        _gemini(ex_p),
        _gemini(quiz_p),
        _gemini(script_p),
    )

    # Stage: Script summary → infographic (sequential; each depends on previous)
    summary_t: Optional[str] = None
    infographic_t: Optional[str] = None
    if script_t:
        summary_t = await _gemini(_prompt_str(provider.build_script_summary_prompt(script_t)))
    if summary_t:
        infographic_t = await _gemini(_prompt_str(provider.build_infographic_prompt(summary_t)))

    # Parse fan-out results
    slides_raw = _parse_json_list(slides_t)
    slides_list: Optional[list[dict]] = (
        [{"title": s.get("title", ""), "body": s.get("body", ""), "notes": s.get("notes")}
         for s in slides_raw if isinstance(s, dict)]
        if slides_raw else None
    )

    exercises_raw = _parse_json_list(ex_t)
    exercises_list = [
        {"prompt": e.get("prompt", ""), "answer_key": e.get("answer_key", ""), "type": e.get("type", "short_answer")}
        for e in exercises_raw if isinstance(e, dict)
    ]

    quiz_list = _normalise_quiz(_parse_json_list(quiz_t))

    # A structured curriculum is only successful when every advertised output
    # exists.  Saving a body with empty exercises/quizzes after quota exhaustion
    # looks successful in the UI and can also replace a complete lecture during
    # regeneration.  Fail before any write so the queue exposes ``lastError``
    # and the previous lecture remains intact.
    missing_outputs = [
        name for name, value in (
            ("slides", slides_list),
            ("exercises", exercises_list),
            ("quiz", quiz_list),
            ("video_script", script_t),
            ("script_summary", summary_t),
            ("infographic_script", infographic_t),
        ) if not value
    ]
    if missing_outputs:
        raise RuntimeError(
            "Gemini trả thiếu đầu ra có cấu trúc: " + ", ".join(missing_outputs)
        )

    now = _now_iso()
    await save_lecture(lecture_id, {
        "curriculumId": curriculum_id,
        "authorId": author_id,
        "order": outline_entry.get("order", 0),
        "title": outline_entry.get("title", ""),
        "content": lecture_text,
        "exercises": exercises_list,
        "quiz": quiz_list,
        "videoScript": script_t,
        "scriptSummary": summary_t,
        "infographicScript": infographic_t,
        "slides": slides_list,
        "createdAt": now,
        "updatedAt": now,
    })
    await _project_lecture_to_learning(
        curriculum_id=curriculum_id,
        lecture_id=lecture_id,
        outline_entry=outline_entry,
        spec=spec,
        author_id=author_id,
        lecture_text=lecture_text,
        exercises=exercises_list,
        quiz=quiz_list,
        now=now,
    )
    logger.info(f"Lecture persisted: {lecture_id} (order={outline_entry.get('order')})")
    return lecture_id


def _answer_position(correct: Any, options: list) -> Optional[int]:
    """Find the right option from its text or its position, None if neither fits."""
    text = str(correct)
    texts = [str(option) for option in options]
    if text in texts:
        return texts.index(text)
    if text.isdecimal() and int(text) < len(options):
        return int(text)
    return None


def _split_choice_questions(quiz: list[dict]) -> tuple[list[dict], list[dict]]:
    """Separate usable multiple-choice questions from their answers.

    Questions of another type, with fewer than two options, or without a valid
    answer are left out.
    """
    public_questions: list[dict] = []
    answer_questions: list[dict] = []
    for question in quiz:
        if question.get("type", "mcq") != "mcq":
            continue
        options = question.get("options") or []
        if not isinstance(options, list) or len(options) < 2:
            continue
        correct = _answer_position(question.get("correct"), options)
        if correct is None:
            continue
        idx = len(public_questions)
        public_questions.append({
            "idx": idx,
            "cau_hoi": question.get("prompt", ""),
            "lua_chon": options,
            "type": question.get("type", "mcq"),
        })
        answer_questions.append({
            "idx": idx,
            "correct": correct,
            "explain_vi": question.get("explanation") or "",
        })
    return public_questions, answer_questions


async def _project_lecture_to_learning(
    *, curriculum_id: str, lecture_id: str, outline_entry: dict, spec: dict,
    author_id: str, lecture_text: str, exercises: list[dict], quiz: list[dict], now: str,
) -> None:
    """Publish generated lecture/quiz into the canonical learn/content model.

    Teacher approval is the human review gate for this pipeline. Answer material
    is split into the server-only ``answer_keys`` collection before any learner
    can fetch the content item.
    """
    from backend.content import service as content_service

    order = int(outline_entry.get("order") or 0)
    previous = await get_lecture_by_order(curriculum_id, order - 1) if order > 1 else None
    await content_service.set_doc("courses", curriculum_id, {
        "title_vi": spec.get("subject") or "Chương trình do giáo viên tạo",
        "mo_ta_vi": spec.get("requirements") or "",
        "grade_min": 6,
        "grade_max": 9,
        "order": 0,
        "status": "published",
        "created_at": now,
    })
    await content_service.set_doc("lessons", lecture_id, {
        "course_id": curriculum_id,
        "title_vi": outline_entry.get("title") or "Bài học",
        "stage": "generated",
        "order": order,
        "kind": "lesson",
        "concept_tags": [],
        "prerequisites": [previous["id"]] if previous else [],
        "est_minutes": 30,
        "status": "published",
        "created_at": now,
    })
    await content_service.set_doc("content_items", f"lecture_{lecture_id}", {
        "lesson_id": lecture_id,
        "course_id": curriculum_id,
        "title_vi": outline_entry.get("title") or "Bài giảng",
        "type": "slide",
        "variant": {"difficulty": "chuan", "grade_voice": "THCS"},
        "skill": [],
        "curriculum_ref": curriculum_id,
        "est_minutes": 25,
        "status": "published",
        "origin": "ai_draft",
        "payload": {"html": lecture_text, "exercises": [
            {"prompt": row.get("prompt", ""), "type": row.get("type", "short_answer")}
            for row in exercises
        ]},
        "created_by": author_id,
        "created_at": now,
        "updated_at": now,
    })
    public_questions, answer_questions = _split_choice_questions(quiz)
    if not public_questions:
        return
    quiz_item_id = f"quiz_{lecture_id}_chuan_01"
    await content_service.set_doc("content_items", quiz_item_id, {
        "lesson_id": lecture_id,
        "course_id": curriculum_id,
        "title_vi": f"Kiểm tra: {outline_entry.get('title') or 'Bài học'}",
        "type": "quiz",
        "variant": {"difficulty": "chuan", "grade_voice": "THCS"},
        "skill": [],
        "curriculum_ref": curriculum_id,
        "est_minutes": max(3, len(public_questions)),
        "cognitive_level": "nhan_biet",
        "status": "published",
        "origin": "ai_draft",
        "payload": {"questions": public_questions},
        "created_by": author_id,
        "created_at": now,
        "updated_at": now,
    })
    await content_service.set_doc("answer_keys", quiz_item_id, {"questions": answer_questions})


async def generate_all_lectures(
    curriculum_id: str,
    spec: dict,
    provider: TrackProvider,
    author_id: str,
) -> None:
    """Generate all lectures for an approved curriculum.

    Lectures run sequentially to stay within Gemini rate limits;
    within each lecture the four fan-out stages run in parallel via asyncio.gather.
    Sets curriculum status 'generating' while running, 'approved' on completion.
    """
    curr = await get_curriculum(curriculum_id)
    if not curr:
        logger.error(f"Cannot generate lectures: curriculum {curriculum_id} not found.")
        return

    outline = curr.get("outline", [])
    if not outline:
        logger.warning(f"No outline entries for curriculum {curriculum_id}; skipping lecture gen.")
        return

    await save_curriculum(curriculum_id, {"status": "generating", "updatedAt": _now_iso()})

    produced = 0
    failed_orders: list[int] = []
    for entry in outline:
        order = int(entry.get("order") or 0)
        try:
            # Reuse the existing lecture doc for this order if one is already
            # there, so a re-run overwrites rather than creating a duplicate
            # lecture under a new uuid (same idempotency rule regenerate uses).
            existing = await get_lecture_by_order(curriculum_id, entry.get("order", 0))
            lecture_id = await _generate_single_lecture(
                curriculum_id, entry, spec, provider, author_id,
                lecture_id=existing["id"] if existing else None,
            )
            lecture = await get_lecture_by_order(curriculum_id, entry.get("order", 0))
            if lecture and (lecture.get("content") or "").strip():
                produced += 1
            else:
                failed_orders.append(order)
                logger.warning(
                    f"Lecture {lecture_id} persisted with empty body "
                    f"(order={entry.get('order')}) — Gemini returned nothing."
                )
        except Exception as exc:
            failed_orders.append(order)
            logger.error(f"Lecture gen failed (order={entry.get('order')}): {exc}")

    # Approval means every outline entry has a usable lecture. A partial result
    # is still a failed generation job: otherwise the teacher sees a green
    # curriculum while one or more promised lessons are absent.
    expected = len(outline)
    if produced != expected:
        error = (
            "Không sinh được nội dung bài giảng nào (Gemini không phản hồi)."
            if produced == 0
            else f"Chỉ sinh được {produced}/{expected} bài giảng. Vui lòng thử lại."
        )
        await save_curriculum(curriculum_id, {
            "status": "failed",
            "error": error,
            "lecturesGenerated": produced,
            "failedLectureOrders": failed_orders,
            "updatedAt": _now_iso(),
        })
        logger.error(
            f"Lecture generation incomplete for {curriculum_id} "
            f"({produced}/{expected}) — marked failed."
        )
        return

    await save_curriculum(curriculum_id, {
        "status": "approved",
        "lecturesGenerated": produced,
        "failedLectureOrders": [],
        "error": None,
        "updatedAt": _now_iso(),
    })
    logger.info(f"All lectures complete: {curriculum_id} ({produced}/{len(outline)})")


# ── Queue job dispatch ────────────────────────────────────────────────────

async def run_job(job) -> None:
    """Execute one queued job. Called by the queue worker, one job at a time.

    Kept here rather than in queue.py so the queue stays free of pipeline
    imports — queue.py owns scheduling, this owns what a job means.
    """
    from backend.curriculum_core.queue import (
        JOB_LECTURES,
        JOB_OUTLINE,
        JOB_REGENERATE,
    )

    if job.kind == JOB_OUTLINE:
        await generate_outline(
            job.curriculum_id, job.spec, job.provider, job.author_id
        )
    elif job.kind == JOB_LECTURES:
        await generate_all_lectures(
            job.curriculum_id, job.spec, job.provider, job.author_id
        )
    elif job.kind == JOB_REGENERATE:
        await regenerate_lecture(
            job.curriculum_id,
            job.lecture_order,
            job.spec,
            job.provider,
            job.author_id,
        )
    else:
        raise ValueError(f"Unknown job kind: {job.kind}")


# ── Stage: Single-lecture regeneration (C13) ─────────────────────────────

async def regenerate_lecture(
    curriculum_id: str,
    lecture_order: int,
    spec: dict,
    provider: TrackProvider,
    author_id: str,
) -> str:
    """Re-run fan-out for one lecture without touching others.

    Looks up the existing lecture doc (to preserve its ID) then overwrites.
    Returns the lecture_id.
    """
    curr = await get_curriculum(curriculum_id)
    if not curr:
        raise ValueError(f"Curriculum {curriculum_id} not found")

    outline = curr.get("outline", [])
    target = next((e for e in outline if e.get("order") == lecture_order), None)
    if not target:
        raise ValueError(
            f"Lecture order {lecture_order} not in curriculum {curriculum_id}"
        )

    existing = await get_lecture_by_order(curriculum_id, lecture_order)
    lecture_id = existing["id"] if existing else None

    return await _generate_single_lecture(
        curriculum_id, target, spec, provider, author_id, lecture_id=lecture_id
    )
