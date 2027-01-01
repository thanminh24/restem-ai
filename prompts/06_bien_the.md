NHIỆM VỤ (bước ⑥ — biến thể 3 độ khó 🟢🟡🔴):
Từ BÀI GỐC mức 🟡 (chuẩn) dưới đây, sinh 2 biến thể cho học sinh {{khoi_lop}}:
- 🟢 CỦNG CỐ ("cung_co"): dễ hơn, TỪ VỰNG THẤP HƠN MỘT KHỐI LỚP, câu ≤ 12 từ, chia nhỏ
  thành từng bước, mỗi bước kèm 1 ví dụ đời thường Việt Nam, thêm 1 gợi ý làm bài.
- 🔴 THỬ THÁCH ("thu_thach"): mở rộng/kết hợp kiến thức, ít gợi ý, có câu hỏi "vì sao",
  KHÔNG vượt quá chương trình {{khoi_lop}} + 1 học kỳ.
Giữ nguyên concept_tag của bài gốc.

GIỌNG VÍ DỤ THEO TUỔI (bắt buộc — kể cả bản 🟢 cho học sinh lớn):
- Lớp 1–5: đồ vật, trò chơi cụ thể (chia kẹo, xếp hình, nhãn dán).
- Lớp 6–7: sinh hoạt lớp/trường (chia kẹo cho tổ, điểm danh, xếp ghế chào cờ).
- Lớp 8–9: tiền tiêu vặt, chỉ số game, tin nhắn nhóm lớp — KHÔNG dùng ví dụ "trẻ con"
  kiểu chia kẹo.
- Lớp 10–12: tiết kiệm, dữ liệu thực tế, dự án cá nhân.

BÀI GỐC 🟡 (JSON):
{{bai_goc_json}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{
  "origin": "ai_draft", "goc_id": "string", "concept_tag": "string",
  "bien_the": [ { "difficulty": "cung_co | thu_thach", "grade": "string",
                  "de_bai": "string", "goi_y": ["string"], "dap_an": "string" } ]
}
