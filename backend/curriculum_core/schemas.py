"""Pydantic schemas for the curriculum generation pipeline.

These shapes are shared across curriculum_core, curriculum_stem, and Phase 9's
curriculum_code.  The quiz shape (QuizQuestion) is frozen with Phase 6 and Phase 10.

Freeze policy: any field removal or rename in QuizQuestion or Exercise is a
breaking change that requires coordination with Phase 6 (quiz-taker UI) and
Phase 10 (grading engine).  Adding new optional fields is always safe.
"""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field


# ── Sub-document shapes ────────────────────────────────────────────────────

class OutlineEntry(BaseModel):
    """One lecture slot in the curriculum outline."""
    order: int
    title: str
    objectives: list[str] = Field(default_factory=list)


class QuizQuestion(BaseModel):
    """Machine-gradable quiz question — FROZEN with Phase 6 and Phase 10.

    type values:
      mcq   — options list provided, correct is the option string
      fill  — correct is the expected fill-in string
      essay — correct is a rubric/keyword string; graded by LLM (Phase 10)
    """
    id: str
    prompt: str
    type: Literal["mcq", "essay", "fill"] = "mcq"
    options: Optional[list[str]] = None      # non-null only for mcq
    correct: str                              # answer text or selected option
    explanation: Optional[str] = None


class Exercise(BaseModel):
    prompt: str
    answer_key: str
    type: str = "short_answer"   # "short_answer" | "fill" | "mcq"


class SlideItem(BaseModel):
    title: str
    body: str
    notes: Optional[str] = None


# ── Response documents ─────────────────────────────────────────────────────

class LectureOut(BaseModel):
    lecture_id: str
    curriculum_id: str
    order: int
    title: str
    content: str                             # HTML lecture body
    exercises: list[Exercise] = Field(default_factory=list)
    quiz: list[QuizQuestion] = Field(default_factory=list)
    video_script: Optional[str] = None
    script_summary: Optional[str] = None
    infographic_script: Optional[str] = None
    slides: Optional[list[SlideItem]] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class CurriculumOut(BaseModel):
    curriculum_id: str
    track: str
    subject: str
    status: str
    outline: list[OutlineEntry] = Field(default_factory=list)
    lecture_count: int
    author_id: str
    # Populated when status == "failed" — without it the teacher sees a failed
    # curriculum with no indication of what went wrong or whether to retry.
    error: Optional[str] = None
    # A single-lecture regeneration does not fail the whole curriculum, but
    # its error still has to reach the polling client.
    last_error: Optional[str] = None
    # Queue position while status == "queued", so the UI can say "2 ahead of you"
    # instead of spinning with no explanation.
    queue_position: Optional[int] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


# ── Request bodies ─────────────────────────────────────────────────────────

class GenerateRequest(BaseModel):
    track: Literal["stem", "code"]
    subject: str = Field(..., min_length=1)
    requirements: Optional[str] = None
    lecture_count: int = Field(default=5, ge=1, le=20)
    difficulty: Literal["easy", "medium", "hard"] = "medium"


class StatusPatchRequest(BaseModel):
    status: Literal["pending", "approved", "rejected"]


class OutlinePatchRequest(BaseModel):
    """Teacher's edited outline, replacing the AI draft wholesale.

    Full replacement rather than per-entry patching: the teacher edits the list
    as a unit in the UI (reorder, retitle, drop a lecture), and a whole-list PUT
    avoids index-drift bugs when entries are removed.
    """
    outline: list[OutlineEntry] = Field(..., min_length=1)


class RegenerateRequest(BaseModel):
    reason: Optional[str] = None


# ── Response envelopes ─────────────────────────────────────────────────────

class GenerateResponse(BaseModel):
    curriculum_id: str
    status: str
    estimated_seconds: int = 30


class OutlinePatchResponse(BaseModel):
    curriculum_id: str
    outline: list[OutlineEntry]
    lecture_count: int


class StatusPatchResponse(BaseModel):
    curriculum_id: str
    status: str


class RegenerateResponse(BaseModel):
    lecture_id: str
    status: str


class LecturesListResponse(BaseModel):
    lectures: list[LectureOut]
