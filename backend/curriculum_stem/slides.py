"""STEM-specific slide generation helpers.

Utility functions used by StemProvider.build_slide_prompt() to produce
structured slide deck prompts and to post-process slide output.

A STEM slide deck typically follows this pattern:
  Slide 1 — Title / hook (what problem are we solving?)
  Slide 2 — Objectives
  Slides 3–N — Content (concept, visual description, key points)
  Slide N-1 — Activity / hands-on prompt
  Slide N — Summary and takeaway

Each slide is returned as JSON:
  {"title": "...", "body": "...", "notes": "..."}
where `body` is a brief HTML/markdown fragment and `notes` contains speaker cues.
"""
from __future__ import annotations


# Default slide count for a STEM lecture deck (teacher can override)
DEFAULT_SLIDE_COUNT = 8

# Vietnamese labels for slide roles — used inside prompt templates
_SLIDE_ROLES = [
    "Tiêu đề / Mở đầu",         # 1 — Title / Hook
    "Mục tiêu bài học",           # 2 — Objectives
    "Khái niệm cốt lõi 1",       # 3 — Core concept
    "Khái niệm cốt lõi 2",       # 4 — Core concept
    "Ví dụ thực tiễn",            # 5 — Real-world example
    "Hoạt động thực hành",        # 6 — Hands-on activity
    "Kết nối môi trường",         # 7 — Environmental connection
    "Tóm tắt & Câu hỏi phản ánh", # 8 — Summary & reflection
]


def slide_structure_hint(slide_count: int = DEFAULT_SLIDE_COUNT) -> str:
    """Return a Vietnamese slide-structure hint for embedding in the prompt."""
    roles = _SLIDE_ROLES[:slide_count]
    lines = [f"  Slide {i + 1}: {role}" for i, role in enumerate(roles)]
    return "\n".join(lines)


def build_stem_slide_prompt(
    lecture_content: str,
    outline_entry: dict,
    slide_count: int = DEFAULT_SLIDE_COUNT,
) -> str:
    """Construct the full Gemini prompt for STEM slide deck generation.

    Args:
        lecture_content: HTML body of the lecture (output of lecture stage).
        outline_entry:   {order, title, objectives} dict from the outline.
        slide_count:     Number of slides to generate (default 8).

    Returns:
        A prompt string ready to pass to gemini_client.generate().
    """
    title = outline_entry.get("title", "Bài học STEM")
    objectives = outline_entry.get("objectives", [])
    objectives_text = "; ".join(objectives) if objectives else "Chưa có mục tiêu cụ thể"
    structure = slide_structure_hint(slide_count)

    return f"""Bạn là chuyên gia thiết kế bài giảng STEM tái chế/môi trường.
Dựa trên nội dung bài giảng sau, hãy tạo một bộ slide giảng dạy gồm {slide_count} slide.

=== TIÊU ĐỀ BÀI GIẢNG ===
{title}

=== MỤC TIÊU ===
{objectives_text}

=== NỘI DUNG BÀI GIẢNG (HTML) ===
{lecture_content[:3000]}

=== CẤU TRÚC SLIDE GỢI Ý ===
{structure}

=== YÊU CẦU ĐẦU RA ===
Trả về JSON array gồm {slide_count} object, mỗi object có đúng 3 trường:
- "title": tiêu đề slide (ngắn gọn, ≤10 từ)
- "body": nội dung slide (HTML ngắn: bullets, bảng nhỏ hoặc đoạn văn ≤80 từ; KHÔNG dùng thẻ <html>/<body>)
- "notes": ghi chú cho giáo viên/diễn giả (tiếng Việt, ≤50 từ, có thể null)

Chỉ trả về JSON array, không thêm text giải thích.
Ví dụ:
[
  {{"title": "...", "body": "<p>...</p>", "notes": "..."}},
  ...
]
"""
