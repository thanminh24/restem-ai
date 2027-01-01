NHIỆM VỤ (bước ② — nháp GIÁO ÁN):
Soạn NHÁP GIÁO ÁN cho bài học dưới đây theo khung công văn {{khung_cong_van}}.

- Khung 5512/BGDĐT-GDTrH (THCS/THPT): I. Mục tiêu (kiến thức, năng lực, phẩm chất);
  II. Thiết bị dạy học và học liệu; III. Tiến trình 4 hoạt động: 1. Mở đầu/xác định vấn đề,
  2. Hình thành kiến thức mới, 3. Luyện tập, 4. Vận dụng — mỗi hoạt động ghi rõ: mục tiêu,
  nội dung, sản phẩm, cách tổ chức thực hiện (GV làm gì – HS làm gì).
- Khung 2345/BGDĐT-GDTH (Tiểu học): I. Yêu cầu cần đạt; II. Đồ dùng dạy học;
  III. Hoạt động chủ yếu: 1. Khởi động, 2. Khám phá/Hình thành kiến thức,
  3. Luyện tập – thực hành, 4. Vận dụng – trải nghiệm; IV. Điều chỉnh sau bài dạy (để trống
  cho GV). Giọng ấm áp, hoạt động dạng trò chơi/vận động, mỗi hoạt động ≤ 10 phút.

THÔNG TIN BÀI HỌC:
- Khối lớp: {{khoi_lop}}
- Môn: {{mon}}
- Mục tiêu (yêu cầu cần đạt): {{muc_tieu}}
- Thời lượng: {{thoi_luong}}
- Tài liệu tham khảo (có thể rỗng): {{docs_text}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{
  "origin": "ai_draft", "khung_cong_van": "5512 | 2345",
  "ten_bai": "string", "khoi_lop": "string", "mon": "string", "thoi_luong": "string",
  "muc_tieu": { "kien_thuc": ["string"], "nang_luc": ["string"], "pham_chat": ["string"] },
  "thiet_bi_hoc_lieu": ["string"],
  "tien_trinh": [ { "ten_hoat_dong": "string", "muc_tieu": "string", "noi_dung": "string",
                    "san_pham": "string", "to_chuc_thuc_hien": "string", "thoi_gian_phut": 10 } ]
}
