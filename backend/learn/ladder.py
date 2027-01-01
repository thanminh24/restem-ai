"""Bậc thang nhận thức: nhận biết → thông hiểu → vận dụng → vận dụng cao.

Một bài học có nhiều item đánh giá, mỗi item gắn một bậc (``cognitive_level``).
Học sinh leo tuần tự: qua được bậc dưới mới mở bậc trên.

Vì sao gác tuần tự: bốn bậc là bốn KIỂU tư duy chồng lên nhau, không phải bốn
mức khó. Nhảy thẳng vào "vận dụng cao" khi chưa "thông hiểu" thì em không làm
được bài, và cái em học được là mình dốt — chứ không phải nội dung.

Module này CHỈ tính toán, thuần túy: nhận kết quả đã chấm, trả về bậc đang mở.
Không đọc Firestore, không chấm điểm — chấm vẫn là việc của
``/content/quiz/{item_id}/grade`` và ``/learn/code/submit``, nơi đáp án và test
ẩn nằm phía server. Nhờ thuần nên test được mọi hoán vị mà không cần emulator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from backend.content.schemas import COGNITIVE_LADDER

# Ngưỡng qua bậc, tính theo phần trăm điểm của item.
#
# 50% cho hai bậc dưới: nhận biết/thông hiểu là kiến thức nền, quá tay ở đây chỉ
# chặn em lại chứ không dạy thêm được gì. 70% cho hai bậc trên: vận dụng mà đúng
# nửa số câu thì thường là đoán trúng, mở tiếp là mở vào chỗ trống.
NGUONG_QUA_BAC: dict[str, int] = {
    "nhan_biet": 50,
    "thong_hieu": 50,
    "van_dung": 70,
    "van_dung_cao": 70,
}


def thu_hang(level: Optional[str]) -> int:
    """Vị trí của bậc trong thang; -1 nếu không phải bậc hợp lệ."""
    try:
        return COGNITIVE_LADDER.index(level)  # type: ignore[arg-type]
    except (ValueError, TypeError):
        return -1


@dataclass(frozen=True)
class KetQuaBac:
    """Điểm cao nhất học sinh đạt ở một bậc (phần trăm 0–100)."""

    level: str
    score_pct: int

    @property
    def da_qua(self) -> bool:
        return self.score_pct >= NGUONG_QUA_BAC.get(self.level, 50)


@dataclass(frozen=True)
class TrangThaiThang:
    """Ảnh chụp vị trí của học sinh trên thang."""

    bac_dang_mo: str                 # bậc cao nhất được phép làm bây giờ
    bac_da_qua: tuple[str, ...]      # các bậc đã đạt ngưỡng
    bac_ke_tiep: Optional[str]       # bậc mở ra sau khi qua bac_dang_mo; None = hết thang
    hoan_thanh: bool                 # đã qua trọn cả thang


def _diem_cao_nhat_theo_bac(ket_qua: Iterable[KetQuaBac]) -> dict[str, int]:
    """Gộp nhiều lần làm về điểm CAO NHẤT mỗi bậc.

    Lấy cao nhất chứ không lấy lần cuối: làm lại để hiểu thêm là việc nên khuyến
    khích, không nên bị phạt vì một lần nộp thử điểm thấp.
    """
    cao_nhat: dict[str, int] = {}
    for kq in ket_qua:
        if thu_hang(kq.level) < 0:
            continue  # bậc lạ (dữ liệu cũ/hỏng) — bỏ qua, không làm sập
        cao_nhat[kq.level] = max(cao_nhat.get(kq.level, 0), kq.score_pct)
    return cao_nhat


def tinh_trang_thai(ket_qua: Iterable[KetQuaBac]) -> TrangThaiThang:
    """Bậc đang mở, dựa trên kết quả đã chấm.

    Mở tuần tự và KHÔNG nhảy cóc: dừng ở bậc đầu tiên chưa qua. Nếu bậc dưới còn
    dang dở thì dù bậc trên có điểm cao cũng không tính là đã mở — điểm đó đến
    từ đường khác (giáo viên mở tay, dữ liệu cũ) chứ không phải leo lên.
    """
    cao_nhat = _diem_cao_nhat_theo_bac(ket_qua)

    da_qua: list[str] = []
    for level in COGNITIVE_LADDER:
        diem = cao_nhat.get(level)
        if diem is None or diem < NGUONG_QUA_BAC[level]:
            return TrangThaiThang(
                bac_dang_mo=level,
                bac_da_qua=tuple(da_qua),
                bac_ke_tiep=_bac_sau(level),
                hoan_thanh=False,
            )
        da_qua.append(level)

    cuoi = COGNITIVE_LADDER[-1]
    return TrangThaiThang(
        bac_dang_mo=cuoi,
        bac_da_qua=tuple(da_qua),
        bac_ke_tiep=None,
        hoan_thanh=True,
    )


def _bac_sau(level: str) -> Optional[str]:
    i = thu_hang(level)
    if i < 0 or i + 1 >= len(COGNITIVE_LADDER):
        return None
    return COGNITIVE_LADDER[i + 1]


def duoc_phep_lam(level: Optional[str], trang_thai: TrangThaiThang) -> bool:
    """Học sinh có được làm item ở bậc này chưa?

    Item KHÔNG gắn bậc (``None``) thì luôn cho làm: phần lớn nội dung cũ chưa
    gắn bậc, khoá chúng lại là khoá mất bài học vì một field còn thiếu.
    """
    if level is None:
        return True
    i = thu_hang(level)
    if i < 0:
        return True  # bậc lạ — không phải lý do để chặn học sinh
    return i <= thu_hang(trang_thai.bac_dang_mo)


def loc_item_duoc_phep(items: Iterable[dict], trang_thai: TrangThaiThang) -> list[dict]:
    """Bỏ khỏi danh sách những item thuộc bậc chưa mở."""
    return [it for it in items if duoc_phep_lam(it.get("cognitive_level"), trang_thai)]
