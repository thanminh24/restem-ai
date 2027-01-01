"""Curriculum core API router — tracks-agnostic orchestration endpoints.

Matches API_CONTRACT.md (Phase 8 section).

Endpoints:
  POST   /curriculum/generate                            → generate outline (async)
  GET    /curriculum/{id}                                → read curriculum
  PATCH  /curriculum/{id}/status                         → approve/reject (owner or admin)
  POST   /curriculum/{id}/regenerate/{lecture_order}     → single-lecture regen (C13)
  GET    /curriculum/{id}/lectures                       → list lectures

Approval-gate state machine (Phase 8 requirement):
  draft      — outline generated, awaiting review
  approved   — owner/admin approved → triggers lecture generation in background
  rejected   — blocked by admin
  generating — background task running
  failed     — Gemini unavailable or generation error
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

from backend.shared.auth import CurrentUser, require_role
from backend.curriculum_core.firestore_ops import (
    get_curriculum,
    get_lectures_for_curriculum,
    save_curriculum,
)
from backend.curriculum_core.pipeline import (
    get_provider,  # re-exported so stem/code can import from one place
)
from backend.curriculum_core.queue import (
    JOB_LECTURES,
    JOB_OUTLINE,
    JOB_REGENERATE,
    CurriculumJob,
    get_queue,
)
from backend.curriculum_core.schemas import (
    CurriculumOut,
    GenerateRequest,
    GenerateResponse,
    LectureOut,
    LecturesListResponse,
    OutlineEntry,
    OutlinePatchRequest,
    OutlinePatchResponse,
    RegenerateRequest,
    RegenerateResponse,
    StatusPatchRequest,
    StatusPatchResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/curriculum", tags=["curriculum"])
_curriculum_author = require_role("teacher", "admin")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _doc_to_curriculum_out(doc: dict) -> CurriculumOut:
    outline_raw = doc.get("outline") or []
    outline = [OutlineEntry(**e) for e in outline_raw if isinstance(e, dict)]
    return CurriculumOut(
        curriculum_id=doc.get("id", ""),
        track=doc.get("track", ""),
        subject=doc.get("subject", ""),
        status=doc.get("status", ""),
        outline=outline,
        lecture_count=doc.get("lectureCount", len(outline)),
        author_id=doc.get("authorId", ""),
        error=doc.get("error") if doc.get("status") == "failed" else None,
        last_error=doc.get("lastError"),
        queue_position=(
            doc.get("queuePosition") if doc.get("status") == "queued" else None
        ),
        created_at=doc.get("createdAt"),
        updated_at=doc.get("updatedAt"),
    )


def _doc_to_lecture_out(doc: dict) -> LectureOut:
    from backend.curriculum_core.schemas import Exercise, QuizQuestion, SlideItem

    def _exercises(raw):
        if not isinstance(raw, list):
            return []
        return [Exercise(**e) for e in raw if isinstance(e, dict)]

    def _quiz(raw):
        if not isinstance(raw, list):
            return []
        items = []
        for q in raw:
            if isinstance(q, dict):
                try:
                    items.append(QuizQuestion(**q))
                except Exception:
                    pass
        return items

    def _slides(raw):
        if not isinstance(raw, list):
            return None
        return [SlideItem(**s) for s in raw if isinstance(s, dict)]

    return LectureOut(
        lecture_id=doc.get("id", ""),
        curriculum_id=doc.get("curriculumId", ""),
        order=doc.get("order", 0),
        title=doc.get("title", ""),
        content=doc.get("content", ""),
        exercises=_exercises(doc.get("exercises")),
        quiz=_quiz(doc.get("quiz")),
        video_script=doc.get("videoScript"),
        script_summary=doc.get("scriptSummary"),
        infographic_script=doc.get("infographicScript"),
        slides=_slides(doc.get("slides")),
        created_at=doc.get("createdAt"),
        updated_at=doc.get("updatedAt"),
    )


# ── POST /curriculum/generate ─────────────────────────────────────────────

@router.post("/generate", response_model=GenerateResponse, status_code=202)
async def generate_curriculum(
    body: GenerateRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> GenerateResponse:
    """Start curriculum outline generation (async).

    Creates the Firestore document immediately (status='queued') and hands the
    job to the sequential worker.  When complete the status transitions to
    'draft', signalling the outline is ready for the teacher to edit.
    """
    try:
        provider = get_provider(body.track)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    curriculum_id = str(uuid.uuid4())
    now = _now_iso()
    spec = {
        "track": body.track,
        "subject": body.subject,
        "requirements": body.requirements,
        "lecture_count": body.lecture_count,
        "difficulty": body.difficulty,
    }

    # Persist skeleton immediately so GET returns a valid doc before BG completes
    await save_curriculum(curriculum_id, {
        "authorId": user.uid,
        "title": body.subject,
        "track": body.track,
        "subject": body.subject,
        "requirements": body.requirements,
        "difficulty": body.difficulty,
        "lectureCount": body.lecture_count,
        "status": "queued",
        "outline": [],
        "createdAt": now,
        "updatedAt": now,
    })

    position = await get_queue().enqueue(CurriculumJob(
        kind=JOB_OUTLINE,
        curriculum_id=curriculum_id,
        spec=spec,
        provider=provider,
        author_id=user.uid,
    ))

    # Rough ETA so the UI can show something honest while jobs ahead drain.
    return GenerateResponse(
        curriculum_id=curriculum_id,
        status="queued",
        estimated_seconds=15 * position,
    )


# ── GET /curriculum/{curriculum_id} ──────────────────────────────────────

@router.get("/{curriculum_id}", response_model=CurriculumOut)
async def get_curriculum_detail(
    curriculum_id: str,
    user: CurrentUser = Depends(_curriculum_author),
) -> CurriculumOut:
    doc = await get_curriculum(curriculum_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Curriculum not found")
    if doc.get("authorId") != user.uid and not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")
    return _doc_to_curriculum_out(doc)


# ── PATCH /curriculum/{curriculum_id}/outline ─────────────────────────────

@router.patch("/{curriculum_id}/outline", response_model=OutlinePatchResponse)
async def update_curriculum_outline(
    curriculum_id: str,
    body: OutlinePatchRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> OutlinePatchResponse:
    """Replace the AI-drafted outline with the teacher's edited version.

    This is the human step of the loop: the model drafts, the teacher reworks
    titles/objectives/ordering, and only then does approval trigger the
    expensive per-lecture generation off the *edited* outline.

    Only editable while the curriculum is still a draft — once lectures are
    being generated the outline is what they were generated from, so letting it
    drift would leave lectures that no longer match their own outline.
    """
    doc = await get_curriculum(curriculum_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Curriculum not found")

    if doc.get("authorId") != user.uid and not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    current_status = doc.get("status", "")
    if current_status not in ("draft", "failed"):
        raise HTTPException(
            status_code=409,
            detail=(
                f"Outline is only editable while status is 'draft' "
                f"(current: '{current_status}')"
            ),
        )

    # Renumber sequentially so deleting a middle entry can't leave a gap that
    # regenerate/{order} would later fail to resolve.
    outline = [
        {"order": i + 1, "title": e.title, "objectives": e.objectives}
        for i, e in enumerate(body.outline)
    ]

    await save_curriculum(curriculum_id, {
        "outline": outline,
        "lectureCount": len(outline),
        "outlineEditedBy": user.uid,
        "outlineEditedAt": _now_iso(),
        "updatedAt": _now_iso(),
    })

    return OutlinePatchResponse(
        curriculum_id=curriculum_id,
        outline=[OutlineEntry(**e) for e in outline],
        lecture_count=len(outline),
    )


# ── PATCH /curriculum/{curriculum_id}/status ──────────────────────────────

@router.patch("/{curriculum_id}/status", response_model=StatusPatchResponse)
async def update_curriculum_status(
    curriculum_id: str,
    body: StatusPatchRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> StatusPatchResponse:
    """Approve or reject a curriculum.

    Owner can approve their own draft curriculum (approval gate → triggers lecture
    generation).  Admin can approve or reject anything.  Rejected curricula lock
    further edits.

    When status → 'approved': background task starts per-lecture generation.
    """
    doc = await get_curriculum(curriculum_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Curriculum not found")

    is_owner = doc.get("authorId") == user.uid
    if not is_owner and not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    # Non-admins can only approve their own draft; admins can do anything
    if not user.is_admin and body.status not in ("approved",):
        raise HTTPException(status_code=403, detail="Only admin can reject or set pending")

    current_status = doc.get("status", "")

    # Approval is the trigger for lecture generation, so it must fire exactly
    # once. Without this guard a double-clicked Approve button enqueues the job
    # twice and every lecture is generated twice under a fresh uuid, leaving the
    # teacher with two of each lecture.
    if body.status == "approved" and current_status != "draft":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Curriculum cannot be approved from status '{current_status}' "
                f"(expected 'draft')"
            ),
        )

    await save_curriculum(curriculum_id, {
        "status": body.status,
        "updatedAt": _now_iso(),
    })

    # Trigger lecture generation when outline is approved
    if body.status == "approved":
        track = doc.get("track", "")
        try:
            provider = get_provider(track)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

        spec = {
            "track": track,
            "subject": doc.get("subject", ""),
            "requirements": doc.get("requirements"),
            "lecture_count": doc.get("lectureCount", 5),
            "difficulty": doc.get("difficulty", "medium"),
        }
        # Runs off whatever outline is in Firestore now — i.e. the teacher's
        # edited version if they patched it.
        await get_queue().enqueue(CurriculumJob(
            kind=JOB_LECTURES,
            curriculum_id=curriculum_id,
            spec=spec,
            provider=provider,
            author_id=doc.get("authorId", user.uid),
        ))

    return StatusPatchResponse(curriculum_id=curriculum_id, status=body.status)


# ── POST /curriculum/{curriculum_id}/regenerate/{lecture_order} ───────────

@router.post("/{curriculum_id}/regenerate/{lecture_order}", response_model=RegenerateResponse, status_code=202)
async def regenerate_one_lecture(
    curriculum_id: str,
    lecture_order: int,
    body: RegenerateRequest,
    user: CurrentUser = Depends(_curriculum_author),
) -> RegenerateResponse:
    """Regenerate a single lecture without re-running the full pipeline (C13).

    Only runs the fan-out stages (lecture body → slides/exercises/quiz/script).
    Preserves all other lectures intact.
    """
    doc = await get_curriculum(curriculum_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Curriculum not found")
    if doc.get("authorId") != user.uid and not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    track = doc.get("track", "")
    try:
        provider = get_provider(track)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    spec = {
        "track": track,
        "subject": doc.get("subject", ""),
        "requirements": doc.get("requirements"),
        "lecture_count": doc.get("lectureCount", 5),
        "difficulty": doc.get("difficulty", "medium"),
    }

    # Regeneration replaces an existing lecture, so one must already exist.
    # Guarding here keeps the returned lecture_id truthful: minting a fresh uuid
    # for a not-yet-generated lecture would hand the client an id that never
    # matches the doc the pipeline goes on to create.
    current_status = doc.get("status", "")
    if current_status != "approved":
        raise HTTPException(
            status_code=409,
            detail=(
                f"Lectures can only be regenerated once generation has finished "
                f"(current status: '{current_status}')"
            ),
        )

    from backend.curriculum_core.firestore_ops import get_lecture_by_order
    existing = await get_lecture_by_order(curriculum_id, lecture_order)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"No lecture at order {lecture_order} to regenerate",
        )
    lecture_id = existing["id"]

    # Clear a previous regeneration error before accepting a retry. The queue
    # writes a fresh ``lastError`` if this job fails.
    await save_curriculum(curriculum_id, {
        "lastError": None,
        "updatedAt": _now_iso(),
    })

    await get_queue().enqueue(CurriculumJob(
        kind=JOB_REGENERATE,
        curriculum_id=curriculum_id,
        spec=spec,
        provider=provider,
        author_id=user.uid,
        lecture_order=lecture_order,
    ))

    return RegenerateResponse(lecture_id=lecture_id, status="queued")


# ── GET /curriculum/{curriculum_id}/lectures ─────────────────────────────

@router.get("/{curriculum_id}/lectures", response_model=LecturesListResponse)
async def list_lectures(
    curriculum_id: str,
    user: CurrentUser = Depends(_curriculum_author),
) -> LecturesListResponse:
    doc = await get_curriculum(curriculum_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Curriculum not found")
    if doc.get("authorId") != user.uid and not user.is_admin:
        raise HTTPException(status_code=403, detail="Access denied")

    raw_lectures = await get_lectures_for_curriculum(curriculum_id)
    lectures = [_doc_to_lecture_out(lec) for lec in raw_lectures]
    return LecturesListResponse(lectures=lectures)
