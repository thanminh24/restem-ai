"""TrackProvider — frozen interface every curriculum track must implement.

This is the load-bearing design contract of Phase 8.  Both `curriculum_stem/`
and `curriculum_code/` (Phase 9) implement this class independently, in their
own top-level folders.  The pipeline never imports a concrete provider directly;
it resolves the provider via the registry in `pipeline.py`.

Rules for extending:
- Adding a new method here requires sign-off from both engine owner and all
  registered track owners (stem, code).
- Method signatures are frozen once Phase 9 begins building against them.
- Return type is `str | PromptResult`; callers must unwrap via `_prompt_str()`.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass(frozen=True)
class PromptResult:
    """Prompt string plus optional retrieval context for grounded generations.

    Phase 9 (Code track) populates `context` with W3Schools KB snippets before
    calling Gemini.  STEM track always leaves context empty.
    """
    prompt: str
    context: str = field(default="")


def _prompt_str(value: "str | PromptResult") -> str:
    """Extract the raw prompt string from either a str or PromptResult."""
    if isinstance(value, PromptResult):
        return value.prompt
    return value


class TrackProvider(ABC):
    """Abstract base for all curriculum-track prompt builders.

    One method per pipeline stage.  Each returns a prompt (or PromptResult)
    that the pipeline passes verbatim to `gemini_client.generate()`.

    Stage ordering:
      1. build_outline_prompt        → structured outline JSON
      2. build_lecture_prompt        → HTML lecture body
      3. [parallel fan-out]
         build_slide_prompt          → JSON slide deck
         build_exercise_prompt       → JSON exercises
         build_quiz_prompt           → JSON quiz (FROZEN SHAPE — see Phase 6/10)
         build_script_prompt         → plain text video script
      4. build_script_summary_prompt → condensed summary (C9)
      5. build_infographic_prompt    → ≤2-min infographic script (C10)
    """

    @property
    @abstractmethod
    def track_name(self) -> str:
        """Identifier: 'stem' or 'code'.  Must match the registry key."""

    # ── Stage 1: Outline ──────────────────────────────────────────────────

    @abstractmethod
    def build_outline_prompt(self, spec: dict) -> "str | PromptResult":
        """Prompt that produces a multi-lecture curriculum outline.

        spec keys: subject (str), requirements (str|None), lecture_count (int),
                   difficulty ('easy'|'medium'|'hard').

        Expected Gemini output — JSON array:
            [{"order": 1, "title": "...", "objectives": ["...", "..."]}, ...]
        """

    # ── Stage 2: Lecture body ─────────────────────────────────────────────

    @abstractmethod
    def build_lecture_prompt(self, outline_entry: dict, spec: dict) -> "str | PromptResult":
        """Prompt that produces the HTML body of one lecture.

        outline_entry keys: order (int), title (str), objectives (list[str]).
        Expected Gemini output — HTML string (no <html>/<body> wrapper).
        """

    # ── Stage 3 fan-out ───────────────────────────────────────────────────

    @abstractmethod
    def build_slide_prompt(self, lecture_content: str, outline_entry: dict) -> "str | PromptResult":
        """Prompt that converts lecture HTML into a slide deck.

        Expected Gemini output — JSON array:
            [{"title": "...", "body": "...", "notes": "..."}, ...]
        """

    @abstractmethod
    def build_exercise_prompt(self, lecture_content: str, outline_entry: dict) -> "str | PromptResult":
        """Prompt that generates exercises for a lecture.

        Expected Gemini output — JSON array:
            [{"prompt": "...", "answer_key": "...", "type": "short_answer"}, ...]
        """

    @abstractmethod
    def build_quiz_prompt(self, lecture_content: str, outline_entry: dict) -> "str | PromptResult":
        """Prompt that generates a machine-gradable quiz.

        Output shape is FROZEN with Phase 6 (quiz-taker UI) and Phase 10 (grading):
            [{"id": "q1", "prompt": "...", "type": "mcq",
              "options": ["A", "B", "C", "D"], "correct": "A",
              "explanation": "..."}]

        Do NOT change the field names without coordinating Phase 6 and Phase 10.
        """

    @abstractmethod
    def build_script_prompt(self, lecture_content: str, outline_entry: dict) -> "str | PromptResult":
        """Prompt that generates a full video script for the lecture (C8)."""

    # ── Stages 4–5: Script chain ──────────────────────────────────────────

    @abstractmethod
    def build_script_summary_prompt(self, script: str) -> "str | PromptResult":
        """Prompt that condenses the full video script (C9)."""

    @abstractmethod
    def build_infographic_prompt(self, script_summary: str) -> "str | PromptResult":
        """Prompt that creates a ≤2-minute infographic script from the summary (C10)."""
