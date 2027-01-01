"""Text-based auto-grader for quiz answers.

Compares a student's submitted answer against the correct answer key.
Answer keys never leave the backend — this module is the only place where
correct answers are read and compared (security boundary per Phase 10 spec).

Grading strategy:
  - MCQ: normalised exact match (trim + lowercase + strip punctuation).
  - short_answer: normalised exact match, with Gemini semantic fallback when
    normalised strings differ — returns credit if Gemini confirms semantic
    equivalence.
"""
from __future__ import annotations

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

# Partial credit granted when Gemini confirms semantic equivalence for short answers.
_SEMANTIC_CORRECT_SCORE = 100
_WRONG_SCORE = 0


def _normalize(text: str) -> str:
    """Strip, lowercase, remove punctuation for comparison."""
    text = text.strip().lower()
    text = re.sub(r"[^\w\s]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _mcq_is_correct(correct: str, submitted: str) -> bool:
    return _normalize(correct) == _normalize(submitted)


def _short_answer_quick_check(correct: str, submitted: str) -> Optional[bool]:
    """Return True/False on quick normalised match, None if ambiguous."""
    norm_correct = _normalize(correct)
    norm_submitted = _normalize(submitted)
    if norm_correct == norm_submitted:
        return True
    # Containment is not semantic equivalence: e.g. "learning" must not pass
    # against the answer "learn" merely because it contains that word.
    # Defer non-exact answers to Gemini, which can judge genuine partial answers.
    return None


async def _gemini_semantic_check(
    question_prompt: str,
    correct_answer: str,
    student_answer: str,
) -> tuple[bool, str]:
    """Ask Gemini whether the student answer is semantically correct.

    Returns (is_correct, feedback_text).
    Falls back to (False, fallback_feedback) if Gemini is unavailable.
    """
    from backend.shared.gemini_client import get_gemini_client

    client = get_gemini_client()
    if not client.available:
        # Conservative fallback: mark wrong when Gemini unavailable.
        return False, f"Đáp án đúng: {correct_answer}"

    prompt = (
        f"Câu hỏi: {question_prompt}\n"
        f"Đáp án đúng: {correct_answer}\n"
        f"Câu trả lời của học sinh: {student_answer}\n\n"
        "Hãy đánh giá câu trả lời của học sinh. "
        'Trả về JSON: {"is_correct": true|false, "feedback": "..."}. '
        "Chấp nhận câu trả lời nếu ý nghĩa tương đương, dù diễn đạt khác nhau."
    )

    response = await client.generate(prompt)
    if not response:
        return False, f"Đáp án đúng: {correct_answer}"

    from backend.shared.gemini_client import _robust_json_parse

    parsed = _robust_json_parse(response)
    if isinstance(parsed, dict):
        is_correct = bool(parsed.get("is_correct", False))
        feedback = str(parsed.get("feedback", ""))
        return is_correct, feedback

    # Couldn't parse → conservative: mark wrong.
    return False, f"Đáp án đúng: {correct_answer}"


async def grade_single(
    question_id: str,
    question_prompt: str,
    correct_answer: str,
    student_answer: str,
    question_type: str = "mcq",
) -> dict:
    """Grade one question. Returns per-question result dict.

    Returns:
        {
            "question_id": "q1",
            "is_correct": true,
            "score": 100,
            "feedback": "Đúng! ...",
        }
    """
    is_correct: bool
    feedback: str

    if question_type == "mcq":
        is_correct = _mcq_is_correct(correct_answer, student_answer)
        if is_correct:
            feedback = f"Đúng! Đáp án: {correct_answer}."
        else:
            feedback = f"Sai. Đáp án đúng là: {correct_answer}."
    else:
        # short_answer — try quick check first to avoid unnecessary Gemini calls.
        quick = _short_answer_quick_check(correct_answer, student_answer)
        if quick is True:
            is_correct = True
            feedback = f"Đúng! Đáp án: {correct_answer}."
        else:
            is_correct, feedback = await _gemini_semantic_check(
                question_prompt, correct_answer, student_answer
            )
            if not feedback:
                feedback = (
                    f"{'Đúng!' if is_correct else 'Sai.'} Đáp án đúng: {correct_answer}."
                )

    score = _SEMANTIC_CORRECT_SCORE if is_correct else _WRONG_SCORE
    return {
        "question_id": question_id,
        "is_correct": is_correct,
        "score": score,
        "feedback": feedback,
    }


async def grade_quiz(
    questions: list[dict],
    submitted_answers: list[dict],
) -> dict:
    """Grade a full quiz submission.

    Args:
        questions: list of question dicts with keys:
            id, prompt, type ("mcq"|"short_answer"), correct (answer key — never exposed).
        submitted_answers: list of {"question_id": ..., "selected_option": ...}.

    Returns:
        {
            "total_score": 72,          # 0–100 percentage
            "correct_count": 4,
            "total_questions": 5,
            "per_question": [...],      # one dict per submitted answer
        }
    """
    # Build lookup: question_id → question dict
    q_map = {q["id"]: q for q in questions}
    # Build lookup: question_id → submitted answer
    a_map = {a["question_id"]: a.get("selected_option", "") for a in submitted_answers}

    per_question = []
    correct_count = 0

    for q_id, q in q_map.items():
        student_ans = a_map.get(q_id, "")
        result = await grade_single(
            question_id=q_id,
            question_prompt=q.get("prompt", ""),
            correct_answer=str(q.get("correct", "")),
            student_answer=student_ans,
            question_type=q.get("type", "mcq"),
        )
        per_question.append(result)
        if result["is_correct"]:
            correct_count += 1

    total = len(q_map)
    total_score = round((correct_count / total) * 100) if total > 0 else 0

    return {
        "total_score": total_score,
        "correct_count": correct_count,
        "total_questions": total,
        "per_question": per_question,
    }
