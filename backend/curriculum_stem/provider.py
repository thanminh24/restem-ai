"""STEM track TrackProvider implementation.

Adapts the single-lesson prompt structure from
the first frontend (`lesson/script.js`)
into the multi-stage, multi-lecture pipeline required by Phase 8.

Key adaptations from the FE script:
- Single lesson plan → multi-lecture outline (new stage)
- HTML lesson plan   → structured lecture body per entry (stage 2)
- Worksheet HTML     → JSON exercises + JSON quiz (stages 3–4, structured)
- Video script       → new stage (C8); summary and infographic chain off it (C9/C10)
- Slide generation   → delegates to `curriculum_stem.slides` helper (stage 3)

Language: Vietnamese (vi-VN) throughout, as in the original FE prompts.
"""
from __future__ import annotations

from backend.curriculum_core.providers_base import TrackProvider
from backend.curriculum_stem.slides import build_stem_slide_prompt


class StemProvider(TrackProvider):
    """STEM curriculum track — recycling/environmental-science focus."""

    @property
    def track_name(self) -> str:
        return "stem"

    # ── Stage 1: Outline ──────────────────────────────────────────────────

    def build_outline_prompt(self, spec: dict) -> str:
        subject = spec.get("subject", "")
        requirements = spec.get("requirements") or "Không có yêu cầu đặc biệt"
        count = spec.get("lecture_count", 5)
        difficulty = spec.get("difficulty", "medium")
        difficulty_vi = {"easy": "cơ bản", "medium": "trung bình", "hard": "nâng cao"}.get(difficulty, "trung bình")

        return f"""Bạn là chuyên gia thiết kế chương trình học STEM tái chế và môi trường.
Hãy tạo đề cương chi tiết cho chương trình học gồm {count} bài giảng về chủ đề: "{subject}".

Mức độ: {difficulty_vi}
Yêu cầu của giáo viên: {requirements}

Trả về JSON array gồm {count} object, mỗi object có đúng 3 trường:
- "order": số thứ tự bài (bắt đầu từ 1)
- "title": tên bài giảng (tiếng Việt, hấp dẫn, ≤15 từ)
- "objectives": mảng 2-4 mục tiêu học tập cụ thể (tiếng Việt)

Yêu cầu:
- Các bài giảng có tiến trình từ giới thiệu đến thực hành đến đánh giá
- Mỗi bài liên kết đến tái chế, bảo vệ môi trường hoặc STEM thực tiễn
- Mục tiêu viết theo chuẩn SMART (Cụ thể, Đo lường được, Khả thi, Thực tế, Có thời hạn)

Chỉ trả về JSON array, không thêm text nào khác.
"""

    # ── Stage 2: Lecture body ─────────────────────────────────────────────

    def build_lecture_prompt(self, outline_entry: dict, spec: dict) -> str:
        title = outline_entry.get("title", "Bài học STEM")
        objectives = outline_entry.get("objectives", [])
        objectives_text = "\n".join(f"- {o}" for o in objectives) if objectives else "- Chưa có mục tiêu"
        difficulty = spec.get("difficulty", "medium")
        difficulty_vi = {"easy": "cơ bản", "medium": "trung bình", "hard": "nâng cao"}.get(difficulty, "trung bình")
        subject = spec.get("subject", "")

        return f"""Bạn là giáo viên giỏi môn STEM tái chế/môi trường.
Soạn giáo án chi tiết cho bài giảng sau (mức độ {difficulty_vi}):

Chủ đề chương trình: {subject}
Tiêu đề bài: {title}

Mục tiêu bài học:
{objectives_text}

Yêu cầu định dạng HTML:
- Sử dụng <h3> cho đề mục chính (I. Mục tiêu, II. Chuẩn bị, III. Tiến trình, IV. Đánh giá)
- Sử dụng <ul>, <ol>, <p>, <table> khi cần
- KHÔNG dùng Markdown, KHÔNG dùng <html>/<body>
- Trình bày chuẩn giáo án THCS công văn 5512
- Tích hợp hoạt động thực hành tái chế/bảo vệ môi trường
- Sử dụng dấu nháy đơn (') trong thuộc tính HTML

Chỉ trả về nội dung HTML (không phải JSON), không thêm giải thích.
"""

    # ── Stage 3a: Slides ──────────────────────────────────────────────────

    def build_slide_prompt(self, lecture_content: str, outline_entry: dict) -> str:
        return build_stem_slide_prompt(lecture_content, outline_entry)

    # ── Stage 3b: Exercises ───────────────────────────────────────────────

    def build_exercise_prompt(self, lecture_content: str, outline_entry: dict) -> str:
        title = outline_entry.get("title", "Bài học STEM")
        return f"""Dựa trên nội dung bài giảng STEM về "{title}", hãy tạo 3 bài tập thực hành.

=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2000]}

Trả về JSON array gồm 3 object, mỗi object có đúng 3 trường:
- "prompt": đề bài/câu hỏi (tiếng Việt, rõ ràng, phù hợp thực hành)
- "answer_key": đáp án gợi ý hoặc từ khoá đánh giá
- "type": "short_answer" | "fill" | "mcq"

Ưu tiên các bài tập:
- Quan sát và thực hành tái chế thực tế
- Tính toán tác động môi trường đơn giản
- Thiết kế sản phẩm từ vật liệu tái chế

Chỉ trả về JSON array.
"""

    # ── Stage 3c: Quiz (FROZEN shape — Phase 6 and Phase 10 depend on this) ─

    def build_quiz_prompt(self, lecture_content: str, outline_entry: dict) -> str:
        title = outline_entry.get("title", "Bài học STEM")
        return f"""Dựa trên nội dung bài giảng STEM về "{title}", hãy tạo 5 câu hỏi trắc nghiệm kiểm tra kiến thức.

=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2000]}

Trả về JSON array gồm 5 object với đúng 6 trường (bắt buộc, KHÔNG thay đổi tên trường):
- "id": chuỗi định danh ("q1", "q2", ...)
- "prompt": câu hỏi (tiếng Việt)
- "type": "mcq" (tất cả câu đều là MCQ)
- "options": mảng 4 đáp án A, B, C, D (ví dụ: ["PET", "HDPE", "PVC", "PP"])
- "correct": đáp án đúng (chuỗi khớp chính xác với một phần tử trong options)
- "explanation": giải thích ngắn tại sao đáp án đúng (≤30 từ, có thể null)

QUAN TRỌNG:
- "correct" phải là một trong các giá trị trong "options"
- Không dùng chỉ số (0, 1, 2...) làm "correct" — dùng chính giá trị đáp án
- Câu hỏi phải kiểm tra được kiến thức từ nội dung bài giảng

Chỉ trả về JSON array.
"""

    # ── Stage 3d: Video script (C8) ───────────────────────────────────────

    def build_script_prompt(self, lecture_content: str, outline_entry: dict) -> str:
        title = outline_entry.get("title", "Bài học STEM")
        return f"""Bạn là biên kịch video giáo dục STEM tái chế.
Viết kịch bản video đầy đủ (5-8 phút) cho bài giảng "{title}".

=== NỘI DUNG BÀI GIẢNG ===
{lecture_content[:2500]}

Kịch bản cần:
- Mở đầu thu hút (câu hỏi hoặc tình huống thực tế, ≤1 phút)
- Phần nội dung chính giải thích rõ ràng từng khái niệm (3-5 phút)
- Hoạt động tương tác hoặc thí nghiệm đơn giản (1-2 phút)
- Kết thúc tóm tắt và kêu gọi hành động bảo vệ môi trường (≤1 phút)

Format: văn bản thuần tuý (plain text), có ghi chú [GIÁO VIÊN:], [HIỂN THỊ SLIDE:], [THỰC HÀNH:] khi cần.
Viết bằng tiếng Việt, ngôn ngữ gần gũi với học sinh THCS.
Trả về kịch bản hoàn chỉnh (plain text, không phải JSON).
"""

    # ── Stage 4: Script summary (C9) ─────────────────────────────────────

    def build_script_summary_prompt(self, script: str) -> str:
        return f"""Tóm tắt kịch bản video giáo dục sau đây thành đoạn ngắn gọn (150-200 từ).

=== KỊCH BẢN GỐC ===
{script[:4000]}

Yêu cầu:
- Giữ lại các điểm chính và thông điệp cốt lõi
- Ngôn ngữ súc tích, dễ đọc
- Phù hợp dùng làm mô tả video hoặc tóm tắt cho học sinh
- Viết bằng tiếng Việt

Chỉ trả về đoạn tóm tắt (plain text).
"""

    # ── Stage 5: Infographic script (C10, ≤2 min) ────────────────────────

    def build_infographic_prompt(self, script_summary: str) -> str:
        return f"""Từ tóm tắt kịch bản sau, hãy tạo kịch bản infographic ngắn (≤2 phút, khoảng 250-300 từ đọc).

=== TÓM TẮT ===
{script_summary}

Kịch bản infographic cần:
- Nêu 1 vấn đề/thống kê gây chú ý ngay đầu
- Trình bày 3-4 điểm chính bằng ngôn ngữ trực quan, ngắn gọn
- Mỗi điểm ≤2 câu, phù hợp hiển thị trên slide/card
- Kết thúc bằng lời kêu gọi hành động cụ thể
- Ghi chú [HÌNH ẢNH:] hoặc [BIỂU ĐỒ:] khi đề xuất minh hoạ

Viết bằng tiếng Việt (plain text).
"""


# ── Register provider at import time ─────────────────────────────────────
# Importing this module registers the STEM provider in the pipeline registry.
# curriculum_stem/router.py imports this module, so registration happens at
# app startup via main.py's `from backend.curriculum_stem.router import router`.

from backend.curriculum_core.pipeline import register_provider  # noqa: E402
register_provider(StemProvider())
