NHIỆM VỤ (bước ⑤a — slide từ keywords):
Từ dàn ý + keywords dưới đây, tạo bộ slide bài giảng cho học sinh {{khoi_lop}}:
- Mỗi keyword → 1–2 slide; thêm 1 slide MỞ ĐẦU (tên bài + 1 câu hỏi gợi tò mò) và
  1 slide TÓM TẮT cuối bài.
- Mỗi slide: tiêu đề ≤ 10 từ; TỐI ĐA 4 gạch đầu dòng, mỗi gạch ≤ 15 từ;
  1 gợi ý hình minh họa (mô tả tiếng Việt); ghi chú lời giảng 2–3 câu cho GV.
- Ví dụ lấy từ đời sống học sinh Việt Nam.

DÀN Ý + KEYWORDS (JSON output bước ④):
{{dan_y_keywords_json}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{
  "origin": "ai_draft", "ten_bai": "string",
  "slides": [ { "so_thu_tu": 1, "tieu_de": "string", "gach_dau_dong": ["string"],
                "goi_y_hinh": "string", "loi_giang": "string", "concept_tag": "string" } ]
}
