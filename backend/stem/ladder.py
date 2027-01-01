"""Bậc thang nhận thức cho tuyến STEM — đọc từ chứng cứ đã có, không chấm thêm.

Cùng thang với tuyến code (``backend/learn/ladder.py``), nhưng bằng chứng khác:
tuyến code lấy điểm quiz/bài code, tuyến STEM lấy từ chính đường làm sản phẩm
mà học sinh đã đi.

    nhận biết    — nhận ra vật liệu: đếm vật liệu đã xác nhận ở bước detect
    thông hiểu   — nối được vật liệu với khái niệm bài học: dự án chọn có
                   `matched_tags` giao với concept_tags của bài (không content_gap)
    vận dụng     — làm ra sản phẩm thật: bài nộp `/stem/submissions` được duyệt
    vận dụng cao — chuyển được sang bối cảnh mới: GV chấm tay ở bước duyệt

Vì sao ba bậc đầu suy ra từ dữ liệu sẵn có mà không thêm bài kiểm tra: học sinh
đã LÀM những việc đó rồi. Bắt làm thêm một bài trắc nghiệm để "chứng minh" thứ
vừa làm bằng tay là đo lại cùng một năng lực bằng công cụ kém hơn.

Vì sao bậc vận dụng cao do GIÁO VIÊN chấm: nó hỏi học sinh áp dụng sang tình
huống chưa gặp, câu trả lời là văn xuôi mở. Chấm tự động thứ đó bằng so khớp từ
khoá sẽ thưởng cho em nào đoán trúng từ, chứ không thưởng cho em hiểu bài — và
tuyến STEM vốn đã human-in-the-loop ở khâu duyệt, nên chấm tay không thêm gánh
nặng quy trình nào.

Thuần tính toán: nhận chứng cứ, trả bậc. Không đọc Firestore.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from backend.learn.ladder import KetQuaBac, TrangThaiThang, tinh_trang_thai

# Số vật liệu tối thiểu để tính là "nhận biết được vật liệu".
#
# Hằng số cố định, không cấu hình theo từng bài: hai vật liệu là ngưỡng thấp
# nhất còn có nghĩa (một cái thì chưa gọi là nhận ra một bộ). Khi nào có bài
# thật cần ngưỡng khác thì hãy cho cấu hình — thêm tham số lúc chưa có ai cần
# chỉ tạo thêm chỗ để sai.
NGUONG_VAT_LIEU_NB = 2

# Điểm quy ước cho một bậc đã có chứng cứ. Thang STEM là đạt/chưa-đạt chứ không
# phải thang điểm, nên chỉ cần một giá trị vượt ngưỡng của learn.ladder.
_DAT = 100
_CHUA_DAT = 0


@dataclass
class ChungCuStem:
    """Những gì hệ thống đã biết về đường làm sản phẩm của một học sinh."""

    # Bước detect: các vật liệu đã xác nhận (key vật liệu).
    vat_lieu_xac_nhan: list[str] = field(default_factory=list)
    # Bước chọn dự án: tag khái niệm giao giữa dự án và bài học.
    matched_tags: list[str] = field(default_factory=list)
    # match_projects báo không tìm được dự án hợp bài.
    content_gap: bool = False
    # Bài nộp đã được giáo viên duyệt.
    bai_nop_da_duyet: bool = False
    # Giáo viên đã chấm đạt câu hỏi bối cảnh mới.
    vdc_pass: Optional[bool] = None


def _ket_qua_tu_chung_cu(cc: ChungCuStem) -> list[KetQuaBac]:
    """Chứng cứ STEM -> kết quả từng bậc, để dùng chung bộ gác với tuyến code."""
    nb_dat = len(set(cc.vat_lieu_xac_nhan)) >= NGUONG_VAT_LIEU_NB
    th_dat = bool(cc.matched_tags) and not cc.content_gap
    vd_dat = bool(cc.bai_nop_da_duyet)
    vdc_dat = cc.vdc_pass is True

    return [
        KetQuaBac("nhan_biet", _DAT if nb_dat else _CHUA_DAT),
        KetQuaBac("thong_hieu", _DAT if th_dat else _CHUA_DAT),
        KetQuaBac("van_dung", _DAT if vd_dat else _CHUA_DAT),
        KetQuaBac("van_dung_cao", _DAT if vdc_dat else _CHUA_DAT),
    ]


def trang_thai_stem(cc: ChungCuStem) -> TrangThaiThang:
    """Vị trí của học sinh trên thang STEM.

    Dùng lại đúng bộ gác của tuyến code, nên quy tắc không-nhảy-cóc là một, và
    hai tuyến không thể lệch luật theo thời gian.
    """
    return tinh_trang_thai(_ket_qua_tu_chung_cu(cc))


def chung_cu_tu_firestore(
    *,
    submission: Optional[dict[str, Any]] = None,
    match_payload: Optional[dict[str, Any]] = None,
) -> ChungCuStem:
    """Gom chứng cứ từ doc bài nộp + payload match sẵn có.

    Tách khỏi ``trang_thai_stem`` để phần suy luận vẫn thuần và test được;
    hàm này chỉ là lớp dịch hình dạng dữ liệu.
    """
    sub = submission or {}
    match = match_payload or {}
    return ChungCuStem(
        vat_lieu_xac_nhan=[
            m.get("key", "") if isinstance(m, dict) else str(m)
            for m in (match.get("materials") or sub.get("materials") or [])
        ],
        matched_tags=list(match.get("matched_tags") or sub.get("matched_tags") or []),
        content_gap=bool(match.get("content_gap", False)),
        bai_nop_da_duyet=sub.get("status") == "approved",
        vdc_pass=sub.get("vdc_pass"),
    )


def cau_hoi_boi_canh_moi(project_title_vi: str) -> str:
    """Câu hỏi bậc vận dụng cao, gắn với chính dự án em vừa làm.

    Cố ý hỏi CHUYỂN sang chỗ khác chứ không hỏi lại cách làm: nhắc lại các bước
    là bậc thông hiểu, còn bậc này hỏi em có mang được nguyên lý sang tình huống
    chưa gặp hay không.
    """
    ten = project_title_vi.strip() or "sản phẩm em vừa làm"
    return (
        f"Em vừa hoàn thành {ten}. Nếu phải làm lại nó ở một nơi KHÔNG có vật "
        "liệu chính em đã dùng, em sẽ thay bằng gì và vì sao thứ đó vẫn hoạt "
        "động được? Nêu rõ nguyên lý em dựa vào."
    )
