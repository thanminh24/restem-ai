"""Firestore-backed progress persistence and rollup.

Fail-fast (SPEC P0): Firestore errors raise HTTP 503 — the client gets a clear
"try again" signal instead of a fake success. Backend is the single writer of
progress data (server-ghi invariant).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import HTTPException, status

from backend.reco.rule_engine import unlocked_lesson_ids

logger = logging.getLogger(__name__)

_PROGRESS_UNAVAILABLE_VI = (
    "Hệ thống chưa lưu/đọc được tiến độ học tập — em vui lòng thử lại sau ít phút."
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _service_unavailable(action: str, exc: Exception) -> HTTPException:
    logger.error("progress %s failed: %s", action, exc)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail=_PROGRESS_UNAVAILABLE_VI,
    )


async def find_existing_progress(
    user_id: str, curriculum_id: str, lecture_id: str
) -> Optional[dict[str, Any]]:
    def _query() -> Optional[dict[str, Any]]:
        docs = (
            _db()
            .collection("progress")
            .where("userId", "==", user_id)
            .where("curriculumId", "==", curriculum_id)
            .where("lectureId", "==", lecture_id)
            .limit(1)
            .stream()
        )
        for doc in docs:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            return data
        return None

    try:
        return await asyncio.to_thread(_query)
    except Exception as exc:
        raise _service_unavailable("lookup", exc) from exc


async def _authorize_progress_target(
    user_id: str, curriculum_id: str, lecture_id: str
) -> dict[str, Any]:
    """Validate course membership and prerequisite access before completion."""
    def _load() -> dict[str, Any]:
        db = _db()
        lesson_snap = db.collection("lessons").document(lecture_id).get()
        if not lesson_snap.exists:
            raise HTTPException(status_code=404, detail="Không tìm thấy bài học.")
        lesson = lesson_snap.to_dict() or {}
        if lesson.get("status") != "published":
            raise HTTPException(status_code=404, detail="Không tìm thấy bài học.")
        if lesson.get("course_id") != curriculum_id:
            raise HTTPException(status_code=400, detail="Bài học không thuộc khóa học này.")

        lessons = [
            {**(snap.to_dict() or {}), "id": snap.id}
            for snap in db.collection("lessons").where("status", "==", "published").stream()
        ]
        profile_snap = db.collection("learner_profiles").document(user_id).get()
        profile = (profile_snap.to_dict() or {}) if profile_snap.exists else {}
        if lecture_id not in unlocked_lesson_ids(profile, lessons):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Bài học này chưa được mở khóa.",
            )
        return profile

    try:
        return await asyncio.to_thread(_load)
    except HTTPException:
        raise
    except Exception as exc:
        raise _service_unavailable("authorize", exc) from exc


async def _persist_completed_lesson(
    user_id: str, lecture_id: str, profile: dict[str, Any]
) -> None:
    completed = [
        row for row in (profile.get("completed_lessons") or []) if isinstance(row, str)
    ]
    if lecture_id not in completed:
        completed.append(lecture_id)

    def _write() -> None:
        _db().collection("learner_profiles").document(user_id).set(
            {"completed_lessons": completed, "updated_at": _now_iso()}, merge=True
        )

    try:
        await asyncio.to_thread(_write)
    except Exception as exc:
        raise _service_unavailable("completion-profile", exc) from exc


async def create_progress(
    *,
    user_id: str,
    lecture_id: str,
    curriculum_id: str,
    quiz_score: Optional[float],
) -> dict[str, Any]:
    """Mark a lecture complete. Raises HTTP 503 when Firestore write fails."""
    profile = await _authorize_progress_target(user_id, curriculum_id, lecture_id)
    existing = await find_existing_progress(user_id, curriculum_id, lecture_id)
    if existing:
        await _persist_completed_lesson(user_id, lecture_id, profile)
        return {
            "progress_id": existing["id"],
            "lecture_id": lecture_id,
            "curriculum_id": curriculum_id,
            "completed_at": existing.get("completedAt") or _now_iso(),
            "already_complete": True,
        }

    progress_id = f"prog_{user_id[:8]}_{lecture_id}"
    completed_at = _now_iso()
    payload = {
        "userId": user_id,
        "lectureId": lecture_id,
        "curriculumId": curriculum_id,
        "completedAt": completed_at,
        "quizScore": quiz_score,
    }

    def _write() -> None:
        _db().collection("progress").document(progress_id).set(payload)

    try:
        await asyncio.to_thread(_write)
    except Exception as exc:
        raise _service_unavailable("write", exc) from exc

    # This profile field is the prerequisite authority. If this second write
    # fails the request is visibly unsuccessful; a retry finds idempotent
    # progress above and repairs the profile without duplicating progress.
    await _persist_completed_lesson(user_id, lecture_id, profile)

    return {
        "progress_id": progress_id,
        "lecture_id": lecture_id,
        "curriculum_id": curriculum_id,
        "completed_at": completed_at,
        "already_complete": False,
    }


async def get_progress_rollup(user_id: str, curriculum_id: str) -> dict[str, Any]:
    def _load() -> tuple[int, list[dict[str, Any]]]:
        # Writable completion contract is `lessons.course_id` (+ published
        # status) — the legacy `lectures.curriculumId` rows are a separate
        # pipeline artifact and must not be counted here or totals double up.
        lessons = list(
            _db()
            .collection("lessons")
            .where("course_id", "==", curriculum_id)
            .where("status", "==", "published")
            .stream()
        )
        total = len(lessons)

        progress_docs = list(
            _db()
            .collection("progress")
            .where("userId", "==", user_id)
            .where("curriculumId", "==", curriculum_id)
            .stream()
        )
        completed: list[dict[str, Any]] = []
        seen: set[str] = set()
        for doc in progress_docs:
            data = doc.to_dict() or {}
            lecture_id = data.get("lectureId")
            if not lecture_id or lecture_id in seen:
                continue
            seen.add(lecture_id)
            completed.append(
                {
                    "lecture_id": lecture_id,
                    "completed_at": data.get("completedAt") or "",
                    "quiz_score": data.get("quizScore"),
                }
            )
        return total, completed

    try:
        total_lectures, completed = await asyncio.to_thread(_load)
    except Exception as exc:
        raise _service_unavailable("rollup", exc) from exc

    completed_count = len(completed)
    pct = (
        round((completed_count / total_lectures) * 100, 1) if total_lectures else 0.0
    )
    return {
        "curriculum_id": curriculum_id,
        "total_lectures": total_lectures,
        "completed_lectures": completed_count,
        "completion_pct": pct,
        "completed": completed,
    }
