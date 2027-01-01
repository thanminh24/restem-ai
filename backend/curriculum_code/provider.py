"""Code-track TrackProvider implementation — Python curriculum prompts.

This module:
  1. Implements every method of Phase 8's `TrackProvider` interface with
     Python/programming-specific prompts grounded against the W3Schools corpus.
  2. Self-registers into the pipeline registry at module import time (same
     pattern as curriculum_stem/provider.py).

Grounding flow for each prompt stage:
  1. knowledge_base.lookup(topic_description) → list[GroundingSnippet]
  2. snippets formatted as a context block → injected into the Gemini prompt
  3. PromptResult(prompt=<prompt>, context=<context>) returned

Language: Vietnamese (vi-VN) instruction layer, Python code examples in English
(same as W3Schools format), consistent with the platform's STEM track.

Difficulty-to-topic mapping is defined in knowledge_base.PYTHON_TOPIC_SEQUENCE
and is the canonical ordering handed to Phase 6's tier-display component.
"""
from __future__ import annotations

import logging

from backend.curriculum_core.providers_base import PromptResult, TrackProvider
from backend.curriculum_code import knowledge_base as kb
from backend.curriculum_code.slides import build_code_slide_prompt

logger = logging.getLogger(__name__)

# ── Difficulty → Python topic label mapping ───────────────────────────────────

_DIFFICULTY_VI = {
    "easy":   "cơ bản (beginner)",
    "medium": "trung bình (intermediate)",
    "hard":   "nâng cao (advanced)",
}

_DIFFICULTY_TOPIC_HINT = {
    "easy": (
        "các chủ đề cơ bản: biến, kiểu dữ liệu, chuỗi, toán tử, "
        "câu lệnh điều kiện if-else"
    ),
    "medium": (
        "các chủ đề trung cấp: vòng lặp while/for, danh sách, "
        "từ điển, tập hợp, hàm"
    ),
    "hard": (
        "các chủ đề nâng cao: lớp và OOP, module, xử lý ngoại lệ, "
        "file I/O, list comprehension, iterator, lambda"
    ),
}


# ── Grounding helper ──────────────────────────────────────────────────────────

def _ground(query: str, difficulty: str | None = None, top_n: int = 2) -> tuple[str, str]:
    """Return (grounding_block, context_str) for a query.

    grounding_block: ready-to-embed text section for the Gemini prompt.
    context_str:     same content, stored in PromptResult.context for tracing.
    """
    snippets = kb.lookup(query, top_n=top_n, difficulty_filter=difficulty)
    if not snippets:
        return "", ""
    blocks = [s.as_prompt_block(max_examples=2) for s in snippets]
    grounding = "\n\n---\n\n".join(blocks)
    return grounding, grounding


class CodeProvider(TrackProvider):
    """Python/Code curriculum track — W3Schools-grounded prompt builder."""

    @property
    def track_name(self) -> str:
        return "code"

    # ── Stage 1: Outline ──────────────────────────────────────────────────

    def build_outline_prompt(self, spec: dict) -> PromptResult:
        subject = spec.get("subject", "")
        requirements = spec.get("requirements") or "Không có yêu cầu đặc biệt"
        count = spec.get("lecture_count", 5)
        difficulty = spec.get("difficulty", "medium")
        difficulty_vi = _DIFFICULTY_VI.get(difficulty, "trung bình")
        topic_hint = _DIFFICULTY_TOPIC_HINT.get(difficulty, "")

        grounding, ctx = _ground(subject or f"python {difficulty}", difficulty)

        grounding_section = ""
        if grounding:
            grounding_section = f"""
=== TÀI LIỆU THAM KHẢO (W3Schools Python) ===
{grounding}

"""

        prompt = f"""Bạn là chuyên gia thiết kế chương trình học lập trình Python.
Hãy tạo đề cương chi tiết cho chương trình học gồm {count} bài giảng về chủ đề: "{subject}".

Mức độ: {difficulty_vi}
Yêu cầu của giáo viên: {requirements}
Gợi ý chủ đề theo mức độ: {topic_hint}
{grounding_section}
Trả về JSON array gồm {count} object, mỗi object có đúng 3 trường:
- "order": số thứ tự bài (bắt đầu từ 1)
- "title": tên bài giảng (tiếng Việt, hấp dẫn, ≤15 từ)
- "objectives": mảng 2-4 mục tiêu học tập cụ thể (tiếng Việt)

Yêu cầu:
- Các bài giảng có tiến trình từ khái niệm cơ bản → thực hành → ứng dụng
- Mỗi bài phải dạy được một khái niệm Python cụ thể, rõ ràng
- Sắp xếp theo thứ tự học tự nhiên: khái niệm dễ trước, khó sau
- Mục tiêu viết theo chuẩn SMART, bao gồm kỹ năng viết code Python thực tế

Chỉ trả về JSON array, không thêm text nào khác.
"""
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 2: Lecture body ─────────────────────────────────────────────

    def build_lecture_prompt(self, outline_entry: dict, spec: dict) -> PromptResult:
        title = outline_entry.get("title", "Bài học Python")
        objectives = outline_entry.get("objectives", [])
        objectives_text = "\n".join(f"- {o}" for o in objectives) if objectives else "- Chưa có mục tiêu"
        difficulty = spec.get("difficulty", "medium")
        difficulty_vi = _DIFFICULTY_VI.get(difficulty, "trung bình")
        subject = spec.get("subject", "")

        grounding, ctx = _ground(f"{title} {subject}", difficulty)

        grounding_section = ""
        if grounding:
            grounding_section = f"""
=== TÀI LIỆU THAM KHẢO PYTHON (W3Schools) ===
{grounding}

Hãy đảm bảo nội dung bài giảng phản ánh chính xác cú pháp và khái niệm Python được mô tả trong tài liệu trên.

"""

        prompt = f"""Bạn là giáo viên lập trình Python giàu kinh nghiệm.
Soạn giáo án chi tiết cho bài giảng sau (mức độ {difficulty_vi}):

Chủ đề chương trình: {subject}
Tiêu đề bài: {title}

Mục tiêu bài học:
{objectives_text}
{grounding_section}
Yêu cầu định dạng HTML:
- Sử dụng <h3> cho đề mục chính (I. Mục tiêu, II. Lý thuyết, III. Ví dụ code, IV. Thực hành, V. Đánh giá)
- Sử dụng <ul>, <ol>, <p>, <pre><code class="python">...</code></pre> cho code Python
- KHÔNG dùng Markdown, KHÔNG dùng <html>/<body>
- Trình bày giáo án rõ ràng, có thể dùng trực tiếp trên lớp
- Mỗi ví dụ code phải kèm giải thích từng dòng bằng tiếng Việt
- Bao gồm ít nhất 2 ví dụ code có thể chạy được (syntactically correct Python 3)
- Tích hợp bài tập tự luận/trắc nghiệm ngắn cuối bài

Chỉ trả về nội dung HTML (không phải JSON), không thêm giải thích.
"""
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 3a: Slides ──────────────────────────────────────────────────

    def build_slide_prompt(self, lecture_content: str, outline_entry: dict) -> PromptResult:
        title = outline_entry.get("title", "Bài học Python")
        grounding, ctx = _ground(title, top_n=1)
        prompt = build_code_slide_prompt(lecture_content, outline_entry, grounding_block=grounding)
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 3b: Exercises ───────────────────────────────────────────────

    def build_exercise_prompt(self, lecture_content: str, outline_entry: dict) -> PromptResult:
        title = outline_entry.get("title", "Bài học Python")
        grounding, ctx = _ground(title, top_n=1)

        grounding_section = ""
        if grounding:
            grounding_section = f"""
=== TÀI LIỆU THAM KHẢO PYTHON ===
{grounding}

"""

        prompt = f"""Dựa trên nội dung bài giảng Python về "{title}", hãy tạo 3 bài tập thực hành lập trình.
{grounding_section}
=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2000]}

Trả về JSON array gồm 3 object, mỗi object có đúng 3 trường:
- "prompt": đề bài (tiếng Việt, rõ ràng, có thể bao gồm đoạn code khung nếu cần)
- "answer_key": đáp án/giải pháp gợi ý bằng Python code (syntactically correct Python 3)
- "type": "coding" | "short_answer" | "fill"

Ưu tiên:
- Bài tập "coding": viết hàm/đoạn code hoàn chỉnh thực hiện yêu cầu cụ thể
- Bài tập "fill": điền vào chỗ trống trong đoạn code có sẵn
- Bài tập "short_answer": giải thích khái niệm hoặc phân tích kết quả code

Chỉ trả về JSON array.
"""
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 3c: Quiz (FROZEN shape — Phase 6 and Phase 10 depend on this) ─

    def build_quiz_prompt(self, lecture_content: str, outline_entry: dict) -> PromptResult:
        title = outline_entry.get("title", "Bài học Python")
        grounding, ctx = _ground(title, top_n=1)

        grounding_section = ""
        if grounding:
            grounding_section = f"""
=== TÀI LIỆU THAM KHẢO PYTHON ===
{grounding}

"""

        prompt = f"""Dựa trên nội dung bài giảng Python về "{title}", hãy tạo 5 câu hỏi trắc nghiệm kiểm tra kiến thức.
{grounding_section}
=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2000]}

Trả về JSON array gồm 5 object với đúng 6 trường (bắt buộc, KHÔNG thay đổi tên trường):
- "id": chuỗi định danh ("q1", "q2", ...)
- "prompt": câu hỏi hoặc đoạn code cần phân tích (tiếng Việt hoặc Python code)
- "type": "mcq" (tất cả câu đều là MCQ)
- "options": mảng 4 đáp án A, B, C, D (chuỗi chính xác, ví dụ: ["True", "False", "None", "Error"])
- "correct": đáp án đúng (chuỗi khớp chính xác với một phần tử trong options)
- "explanation": giải thích ngắn tại sao đáp án đúng (≤40 từ, có thể null)

QUAN TRỌNG:
- "correct" phải là một trong các giá trị trong "options"
- Câu hỏi nên kiểm tra: cú pháp Python, kết quả thực thi, lỗi thường gặp, best practices
- Ít nhất 2 câu hỏi phải có đoạn code Python trong phần "prompt"

Chỉ trả về JSON array.
"""
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 3d: Video script (C8) ───────────────────────────────────────

    def build_script_prompt(self, lecture_content: str, outline_entry: dict) -> PromptResult:
        title = outline_entry.get("title", "Bài học Python")
        grounding, ctx = _ground(title, top_n=1)

        grounding_section = ""
        if grounding:
            grounding_section = f"""
=== TÀI LIỆU THAM KHẢO PYTHON ===
{grounding}

"""

        prompt = f"""Bạn là biên kịch video giáo dục lập trình Python.
Viết kịch bản video đầy đủ (5-8 phút) cho bài giảng "{title}".
{grounding_section}
=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2500]}

Kịch bản cần:
- Mở đầu thu hút: đặt vấn đề thực tế mà Python giải quyết được (≤1 phút)
- Phần lý thuyết: giải thích khái niệm rõ ràng kèm demo code trực tiếp (3-5 phút)
- Demo code trực tiếp: chạy ví dụ trong Python, giải thích từng bước
- Bài tập thử nghiệm: học viên tự làm theo (1-2 phút)
- Kết thúc: tóm tắt điểm chính, preview bài tiếp theo (≤1 phút)

Format: văn bản thuần tuý (plain text), ghi chú:
- [GIÁO VIÊN:] — lời thoại của giảng viên
- [DEMO CODE:] — đoạn code cần gõ/chạy
- [HIỂN THỊ SLIDE:] — chuyển slide
- [THỰC HÀNH:] — học viên tự làm

Viết bằng tiếng Việt, ngôn ngữ gần gũi, phù hợp học viên mới học Python.
Trả về kịch bản hoàn chỉnh (plain text, không phải JSON).
"""
        return PromptResult(prompt=prompt, context=ctx)

    # ── Stage 4: Script summary (C9) ─────────────────────────────────────

    def build_script_summary_prompt(self, script: str) -> PromptResult:
        prompt = f"""Tóm tắt kịch bản video giảng dạy Python sau đây thành đoạn ngắn gọn (150-200 từ).

=== KỊCH BẢN GỐC ===
{script[:4000]}

Yêu cầu:
- Giữ lại các điểm chính về khái niệm Python và cú pháp quan trọng
- Đề cập đến ít nhất 1-2 ví dụ code tiêu biểu từ bài
- Ngôn ngữ súc tích, phù hợp dùng làm mô tả video hoặc tóm tắt cho học viên
- Viết bằng tiếng Việt

Chỉ trả về đoạn tóm tắt (plain text).
"""
        return PromptResult(prompt=prompt, context="")

    # ── Stage 5: Infographic script (C10, ≤2 min) ────────────────────────

    def build_infographic_prompt(self, script_summary: str) -> PromptResult:
        prompt = f"""Từ tóm tắt kịch bản Python sau, hãy tạo kịch bản infographic ngắn (≤2 phút, khoảng 250-300 từ đọc).

=== TÓM TẮT ===
{script_summary}

Kịch bản infographic cần:
- Nêu 1 câu hỏi/tình huống thực tế mà Python giải quyết ngay đầu
- Trình bày 3-4 điểm chính về cú pháp/khái niệm bằng ngôn ngữ ngắn gọn
- Mỗi điểm ≤2 câu, kèm ví dụ code ngắn nếu phù hợp
- Kết thúc bằng lời khuyến khích thực hành code ngay

Ghi chú:
- [HÌNH ẢNH:] khi đề xuất ảnh minh hoạ
- [CODE BLOCK:] khi hiển thị đoạn code Python
- [ICON:] khi đề xuất icon

Viết bằng tiếng Việt (plain text).
"""
        return PromptResult(prompt=prompt, context="")


# ── Register provider at import time ─────────────────────────────────────────
# Importing this module registers the Code provider in the pipeline registry.
# curriculum_code/router.py imports this module, so registration happens at
# app startup via main.py's `from backend.curriculum_code.router import router`.

from backend.curriculum_core.pipeline import register_provider  # noqa: E402
register_provider(CodeProvider())
