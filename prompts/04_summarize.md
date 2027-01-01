NHIỆM VỤ (bước ④ — summarize giáo án thành nguyên liệu sản xuất):
Từ GIÁO ÁN ĐÃ DUYỆT dưới đây, hãy tạo:
1. Dàn ý 3–6 mục — mỗi mục 1 câu đơn giản, đúng trình độ học sinh {{khoi_lop}}.
2. 5–10 keywords — mỗi keyword gồm: từ khóa, giải thích 1 câu cho học sinh, và ĐÚNG MỘT
   concept_tag chọn từ DANH SÁCH TAG CHO PHÉP bên dưới. KHÔNG bịa tag mới; nếu không có tag
   phù hợp thì dùng "khac" và ghi đề xuất tag mới vào "tag_de_xuat".

DANH SÁCH TAG CHO PHÉP: {{concept_tags}}

GIÁO ÁN ĐÃ DUYỆT (JSON):
{{giao_an_json}}

SCHEMA OUTPUT (trả về DUY NHẤT một object JSON đúng schema này):
{
  "origin": "ai_draft",
  "dan_y": ["string"],
  "keywords": [ { "tu_khoa": "string", "giai_thich": "string",
                  "concept_tag": "string", "tag_de_xuat": null } ]
}
