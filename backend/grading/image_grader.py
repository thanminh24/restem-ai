"""Image-based worksheet grader using Gemini Vision.

Ported from the first frontend (`lesson/script.js`)
`callGeminiVision` (L430-460). The original FE prompt explicitly omits a
numeric score; this backend version adds score extraction so the schema field
that existed but was never populated is now filled.

The grader:
  1. Sends the worksheet image + a structured prompt to Gemini Vision.
  2. Parses a JSON envelope containing: score (0–100), feedback (str), and
     an optional HTML feedback block.
  3. Returns the score alongside the qualitative feedback.
"""
from __future__ import annotations

import base64
import logging
from io import BytesIO
from typing import Optional

logger = logging.getLogger(__name__)

# Prompt sent to Gemini Vision for worksheet grading.
# Structured to return a JSON envelope so we can reliably extract the numeric score.
_GRADING_PROMPT_TEMPLATE = """
Bạn là giáo viên đang chấm bài làm của học sinh theo đề tài: "{project_context}".

Hãy đánh giá bài làm trong ảnh và trả về JSON sau (KHÔNG thêm gì ngoài JSON):
{{
  "score": <số nguyên 0-100>,
  "feedback": "<nhận xét tổng quan ngắn gọn, bằng tiếng Việt>",
  "strengths": ["<điểm mạnh 1>", "<điểm mạnh 2>"],
  "improvements": ["<cần cải thiện 1>"],
  "html_feedback": "<div style='padding:16px;background:linear-gradient(135deg,#667eea,#764ba2);border-radius:12px;color:white'><h3 style='margin:0 0 12px'>🌟 [nhận xét tổng quan]</h3><div style='background:rgba(255,255,255,0.1);padding:12px;border-radius:8px;margin:8px 0'><h4 style='margin:0 0 8px'>✨ Điểm mạnh:</h4><p style='margin:0'>[nội dung]</p></div><div style='background:rgba(255,255,255,0.1);padding:12px;border-radius:8px;margin:8px 0'><h4 style='margin:0 0 8px'>💡 Gợi ý cải thiện:</h4><p style='margin:0'>[nội dung]</p></div><p style='margin:12px 0 0;font-size:17px;font-weight:bold'>🎯 [lời động viên]</p></div>"
}}

Điều chỉnh html_feedback theo nội dung thực tế của bài làm.
Chỉ trả về JSON, không giải thích thêm.
""".strip()


async def grade_image(
    image_bytes: bytes,
    lesson_project_id: str,
    project_context: str = "",
    mime_type: str = "image/jpeg",
) -> dict:
    """Grade a worksheet image using Gemini Vision.

    Args:
        image_bytes:        Raw bytes of the uploaded image.
        lesson_project_id:  FK to the lesson project (passed through to response).
        project_context:    Optional description of the assignment / worksheet topic.
        mime_type:          MIME type of the image (default: image/jpeg).

    Returns:
        {
            "lesson_project_id": "lp_abc",
            "score": 85,               # 0–100 numeric score (was never populated in FE)
            "feedback": "...",
            "strengths": [...],
            "improvements": [...],
            "html_feedback": "<div>...</div>",
            "annotated_image_base64": "<base64>",   # echoes input image (no annotation)
        }
    """
    from backend.shared.gemini_client import _robust_json_parse, get_gemini_client

    client = get_gemini_client()
    image_b64 = base64.b64encode(image_bytes).decode("utf-8")

    if not client.available:
        logger.warning("Gemini not available — returning fallback grading result.")
        return _fallback_result(lesson_project_id, image_b64)

    prompt = _GRADING_PROMPT_TEMPLATE.format(
        project_context=project_context or "bài tập thực hành"
    )

    try:
        pil_image = _bytes_to_pil(image_bytes)
    except Exception as exc:
        logger.error(f"Image decode error: {exc}")
        return _fallback_result(lesson_project_id, image_b64, error=str(exc))

    response_text = await client.generate(prompt, pil_image)
    if not response_text:
        logger.warning("Gemini returned empty response for image grading.")
        return _fallback_result(lesson_project_id, image_b64)

    parsed = _robust_json_parse(response_text)
    if not isinstance(parsed, dict):
        logger.warning(f"Could not parse Gemini grading response: {response_text[:200]}")
        return _fallback_result(lesson_project_id, image_b64)

    score = _clamp_score(parsed.get("score", 0))
    feedback = str(parsed.get("feedback", "Không có nhận xét."))
    strengths = parsed.get("strengths", [])
    improvements = parsed.get("improvements", [])
    html_feedback = str(parsed.get("html_feedback", ""))

    if not html_feedback:
        html_feedback = _build_fallback_html(feedback, strengths, improvements)

    logger.info(f"Image graded — project={lesson_project_id} score={score}")
    return {
        "lesson_project_id": lesson_project_id,
        "score": score,
        "feedback": feedback,
        "strengths": strengths,
        "improvements": improvements,
        "html_feedback": html_feedback,
        "annotated_image_base64": image_b64,
    }


# ------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------

def _bytes_to_pil(image_bytes: bytes):
    """Convert raw image bytes to a PIL Image for Gemini Vision."""
    from PIL import Image  # type: ignore[import]

    return Image.open(BytesIO(image_bytes))


def _clamp_score(raw: object) -> int:
    """Convert raw score value to clamped int 0–100."""
    try:
        return max(0, min(100, int(float(str(raw)))))
    except (TypeError, ValueError):
        return 0


def _build_fallback_html(feedback: str, strengths: list, improvements: list) -> str:
    strengths_html = "".join(f"<li>{s}</li>" for s in strengths) if strengths else "<li>—</li>"
    improvements_html = (
        "".join(f"<li>{s}</li>" for s in improvements) if improvements else "<li>—</li>"
    )
    return (
        f"<div style='padding:16px;background:linear-gradient(135deg,#667eea,#764ba2);"
        f"border-radius:12px;color:white'>"
        f"<h3 style='margin:0 0 12px'>🌟 Nhận xét bài làm</h3>"
        f"<p style='margin:0 0 12px'>{feedback}</p>"
        f"<div style='background:rgba(255,255,255,0.1);padding:12px;border-radius:8px;margin:8px 0'>"
        f"<h4 style='margin:0 0 8px'>✨ Điểm mạnh:</h4><ul style='margin:0;padding-left:20px'>"
        f"{strengths_html}</ul></div>"
        f"<div style='background:rgba(255,255,255,0.1);padding:12px;border-radius:8px;margin:8px 0'>"
        f"<h4 style='margin:0 0 8px'>💡 Gợi ý cải thiện:</h4><ul style='margin:0;padding-left:20px'>"
        f"{improvements_html}</ul></div></div>"
    )


def _fallback_result(
    lesson_project_id: str,
    image_b64: str,
    error: Optional[str] = None,
) -> dict:
    """Return a safe fallback when Gemini is unavailable."""
    feedback = error or "Không thể chấm bài tự động — vui lòng thử lại sau."
    return {
        "lesson_project_id": lesson_project_id,
        "score": 0,
        "feedback": feedback,
        "strengths": [],
        "improvements": [],
        "html_feedback": _build_fallback_html(feedback, [], []),
        "annotated_image_base64": image_b64,
    }
