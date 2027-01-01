"""Code-track slide generation helpers.

Utility functions used by CodeProvider.build_slide_prompt() to produce
structured slide deck prompts for Python/programming content.

A Code-track slide deck follows this pattern:
  Slide 1 — Title / Learning Objective
  Slide 2 — Concept Overview (what it is, why it matters)
  Slides 3–N — Concept details + code examples
  Slide N-1 — Live coding exercise / challenge
  Slide N — Summary, key takeaways, and "what's next"

Each slide is returned as JSON:
  {"title": "...", "body": "...", "notes": "..."}
where `body` is a brief HTML fragment with inline <code> for Python snippets.
"""
from __future__ import annotations

# Default slide count for a Code-track lecture deck
DEFAULT_SLIDE_COUNT = 8

# Vietnamese + English labels for slide roles
_SLIDE_ROLES = [
    "Tiêu đề & Mục tiêu học tập",         # 1 — Title / Objectives
    "Tổng quan khái niệm",                 # 2 — Concept overview
    "Cú pháp & Cách dùng cơ bản",         # 3 — Basic syntax & usage
    "Ví dụ mã nguồn 1",                    # 4 — Code example 1
    "Ví dụ mã nguồn 2 / Biến thể",        # 5 — Code example 2 / Variant
    "Bài tập thực hành (Live Coding)",     # 6 — Hands-on exercise
    "Lỗi thường gặp & Cách tránh",        # 7 — Common mistakes
    "Tóm tắt & Bước tiếp theo",           # 8 — Summary & next steps
]


def slide_structure_hint(slide_count: int = DEFAULT_SLIDE_COUNT) -> str:
    """Return a Vietnamese slide-structure hint for embedding in the prompt."""
    roles = _SLIDE_ROLES[:slide_count]
    lines = [f"  Slide {i + 1}: {role}" for i, role in enumerate(roles)]
    return "\n".join(lines)


def build_code_slide_prompt(
    lecture_content: str,
    outline_entry: dict,
    grounding_block: str = "",
    slide_count: int = DEFAULT_SLIDE_COUNT,
) -> str:
    """Construct the Gemini prompt for Code-track slide deck generation.

    Args:
        lecture_content:  HTML body of the lecture (output of lecture stage).
        outline_entry:    {order, title, objectives} dict from the outline.
        grounding_block:  Optional W3Schools corpus context.
        slide_count:      Number of slides to generate (default 8).

    Returns:
        Prompt string for gemini_client.generate().
    """
    title = outline_entry.get("title", "Bài học Python")
    objectives = outline_entry.get("objectives", [])
    objectives_text = "; ".join(objectives) if objectives else "Chưa có mục tiêu cụ thể"
    structure = slide_structure_hint(slide_count)

    grounding_section = ""
    if grounding_block:
        grounding_section = f"""
=== TÀI LIỆU THAM KHẢO PYTHON (W3Schools) ===
{grounding_block}
"""

    return f"""Bạn là chuyên gia thiết kế bài giảng lập trình Python.
Dựa trên nội dung bài giảng sau, hãy tạo một bộ slide giảng dạy gồm {slide_count} slide.

=== TIÊU ĐỀ BÀI GIẢNG ===
{title}

=== MỤC TIÊU ===
{objectives_text}
{grounding_section}
=== NỘI DUNG BÀI GIẢNG (HTML) ===
{lecture_content[:3000]}

=== CẤU TRÚC SLIDE GỢI Ý ===
{structure}

=== YÊU CẦU ĐẦU RA ===
Trả về JSON array gồm {slide_count} object, mỗi object có đúng 3 trường:
- "title": tiêu đề slide (ngắn gọn, ≤10 từ)
- "body": nội dung slide HTML (bullets, bảng nhỏ, <code>...</code> cho Python code; KHÔNG dùng <html>/<body>; ≤80 từ)
- "notes": ghi chú cho giáo viên/diễn giả (tiếng Việt, ≤50 từ, có thể null)

Lưu ý quan trọng:
- Dùng <code>...</code> để hiển thị mã Python inline
- Mỗi ví dụ code cần có chú thích tiếng Việt ngắn
- Slide thực hành phải có yêu cầu rõ ràng, có thể làm được ngay

Chỉ trả về JSON array, không thêm text giải thích.
Ví dụ:
[
  {{"title": "...", "body": "<p>...</p><code>x = 5</code>", "notes": "..."}},
  ...
]
"""
