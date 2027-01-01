NHIỆM VỤ (bước ⑤c — script video ngắn):
Từ dàn ý + keywords dưới đây, viết KỊCH BẢN VIDEO tối đa 2 phút (≤ 280 từ đọc) cho học sinh
{{khoi_lop}}. Cấu trúc BẮT BUỘC:
- HOOK ≤ 10 giây: 1 câu hỏi/tình huống gợi tò mò.
- 3 Ý CHÍNH, mỗi ý ≤ 30 giây: bám 1 keyword + 1 ví dụ gần gũi với học sinh Việt Nam.
- CHỐT ≤ 15 giây: tóm 1 câu + lời rủ em làm quiz.
Mỗi phân đoạn ghi: lời đọc (văn nói tự nhiên, xưng "em/các em"), thời lượng ước tính (giây),
số thứ tự slide đi kèm (tham chiếu "so_thu_tu" của slide bước ⑤a nếu có).

DÀN Ý + KEYWORDS (JSON output bước ④, kèm slides ⑤a nếu đã có):
{{dan_y_keywords_json}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{
  "origin": "ai_draft", "tong_thoi_luong_giay": 110,
  "phan_doan": [ { "loai": "hook | y_chinh | chot", "loi_doc": "string",
                   "thoi_luong_giay": 10, "slide_so": 2 } ]
}
