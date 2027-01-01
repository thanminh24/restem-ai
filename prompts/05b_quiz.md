NHIỆM VỤ (bước ⑤b — quiz + phiếu bài tập 2 bản HS/GV):
Từ dàn ý + keywords dưới đây, tạo cho học sinh {{khoi_lop}}, môn {{mon}}:
1. QUIZ tương tác: {{so_cau}} câu trắc nghiệm 4 lựa chọn. Mỗi câu đúng 1 concept_tag
   (lấy từ keywords), giải thích đáp án thân thiện xưng "em". MỖI PHƯƠNG ÁN SAI phải là một
   lỗi hiểu nhầm THẬT của học sinh, gắn "distractor_tag" mô tả lỗi đó
   (vd: "nham_bien_dem", "sai_dieu_kien_dung", "quen_khoi_tao").
2. PHIẾU BÀI TẬP: {{so_trac_nghiem}} câu trắc nghiệm + {{so_tu_luan}} câu tự luận —
   MỘT bộ JSON dùng chung để render 2 bản HS/GV (đáp án/biểu điểm chỉ ở bản GV).
   Công thức toán (nếu có) đặt trong \( ... \) cho MathJax.
3. Câu tự luận kèm "goi_y_cham": 2–3 ý giáo viên cần thấy trong bài làm.

DÀN Ý + KEYWORDS (JSON output bước ④):
{{dan_y_keywords_json}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{ "origin": "ai_draft",
  "quiz": [ { "cau_hoi": "string", "lua_chon": ["A","B","C","D"], "dap_an_dung": 0,
              "giai_thich": "string", "concept_tag": "string",
              "distractor_tags": { "0": "string|null", "1": "string|null", "3": "string|null" } } ],
  "phieu_bai_tap": {
    "trac_nghiem": [ { "cau_hoi": "string", "lua_chon": ["string"], "dap_an_dung": 0, "concept_tag": "string" } ],
    "tu_luan": [ { "de_bai": "string", "goi_y_cham": ["string"], "concept_tag": "string" } ] } }
