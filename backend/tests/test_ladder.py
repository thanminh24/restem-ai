"""Bậc thang nhận thức — mọi hoán vị mở/khoá.

Thuần tính toán nên test được hết mà không cần emulator. Trọng tâm: KHÔNG được
nhảy cóc, và dữ liệu thiếu/hỏng không được biến thành khoá cứng chặn học sinh.
"""
from __future__ import annotations

import pytest

from backend.content.schemas import COGNITIVE_LADDER
from backend.learn.ladder import (
    KetQuaBac,
    duoc_phep_lam,
    loc_item_duoc_phep,
    thu_hang,
    tinh_trang_thai,
)

NB, TH, VD, VDC = COGNITIVE_LADDER


def kq(**diem: int) -> list[KetQuaBac]:
    return [KetQuaBac(level=k, score_pct=v) for k, v in diem.items()]


def test_thang_dung_thu_tu():
    assert COGNITIVE_LADDER == ("nhan_biet", "thong_hieu", "van_dung", "van_dung_cao")
    assert thu_hang(NB) < thu_hang(TH) < thu_hang(VD) < thu_hang(VDC)


def test_nguoi_moi_mo_bac_thap_nhat():
    tt = tinh_trang_thai([])
    assert tt.bac_dang_mo == NB
    assert tt.bac_da_qua == ()
    assert tt.bac_ke_tiep == TH
    assert tt.hoan_thanh is False


def test_qua_nhan_biet_thi_mo_thong_hieu():
    tt = tinh_trang_thai(kq(nhan_biet=80))
    assert tt.bac_dang_mo == TH
    assert tt.bac_da_qua == (NB,)


def test_leo_het_thang():
    tt = tinh_trang_thai(kq(nhan_biet=100, thong_hieu=100, van_dung=100, van_dung_cao=100))
    assert tt.hoan_thanh is True
    assert tt.bac_dang_mo == VDC
    assert tt.bac_ke_tiep is None
    assert tt.bac_da_qua == COGNITIVE_LADDER


def test_khong_nhay_coc_khi_bac_duoi_con_do():
    """Điểm cao ở bậc trên KHÔNG mở đường khi bậc dưới chưa qua."""
    tt = tinh_trang_thai(kq(nhan_biet=20, van_dung_cao=100))
    assert tt.bac_dang_mo == NB, "vẫn phải đứng ở bậc chưa qua"
    assert tt.bac_da_qua == ()
    assert duoc_phep_lam(VDC, tt) is False


def test_dung_o_bac_dau_tien_chua_qua():
    tt = tinh_trang_thai(kq(nhan_biet=90, thong_hieu=90, van_dung=10))
    assert tt.bac_dang_mo == VD
    assert tt.bac_da_qua == (NB, TH)
    assert duoc_phep_lam(VDC, tt) is False
    assert duoc_phep_lam(VD, tt) is True


@pytest.mark.parametrize("diem,qua", [(49, False), (50, True), (99, True)])
def test_nguong_hai_bac_duoi_la_50(diem, qua):
    tt = tinh_trang_thai(kq(nhan_biet=diem))
    assert (tt.bac_dang_mo == TH) is qua


@pytest.mark.parametrize("diem,qua", [(50, False), (69, False), (70, True)])
def test_nguong_hai_bac_tren_la_70(diem, qua):
    """Vận dụng khắt khe hơn: đúng nửa số câu thường là đoán trúng."""
    tt = tinh_trang_thai(kq(nhan_biet=100, thong_hieu=100, van_dung=diem))
    assert (tt.bac_dang_mo == VDC) is qua


def test_lay_diem_cao_nhat_khong_lay_lan_cuoi():
    """Làm lại để hiểu thêm không được khiến em tụt bậc."""
    tt = tinh_trang_thai([
        KetQuaBac(NB, 90),   # lần đầu tốt
        KetQuaBac(NB, 10),   # nộp thử lại, điểm thấp
    ])
    assert tt.bac_dang_mo == TH, "điểm cao nhất mới là điểm tính"


def test_item_khong_gan_bac_luon_duoc_lam():
    """Nội dung cũ chưa gắn bậc — thiếu field không phải lý do khoá bài."""
    tt = tinh_trang_thai([])
    assert duoc_phep_lam(None, tt) is True


def test_bac_la_khong_lam_sap_va_khong_khoa():
    tt = tinh_trang_thai([KetQuaBac("bac_la_hoac", 100)])
    assert tt.bac_dang_mo == NB          # bậc lạ không tính là đã qua
    assert duoc_phep_lam("bac_la_hoac", tt) is True   # nhưng cũng không chặn


def test_loc_item_theo_bac_dang_mo():
    tt = tinh_trang_thai(kq(nhan_biet=80))   # đang mở tới thông hiểu
    items = [
        {"id": "a", "cognitive_level": NB},
        {"id": "b", "cognitive_level": TH},
        {"id": "c", "cognitive_level": VD},
        {"id": "d", "cognitive_level": VDC},
        {"id": "e"},                          # chưa gắn bậc
    ]
    duoc = {i["id"] for i in loc_item_duoc_phep(items, tt)}
    assert duoc == {"a", "b", "e"}


def test_moi_hoan_vi_deu_don_dieu():
    """Bất biến: đã qua bao nhiêu bậc thì bậc đang mở đúng bằng số đó."""
    for n in range(len(COGNITIVE_LADDER) + 1):
        diem = {lvl: 100 for lvl in COGNITIVE_LADDER[:n]}
        tt = tinh_trang_thai(kq(**diem))
        assert len(tt.bac_da_qua) == n
        mong_doi = COGNITIVE_LADDER[min(n, len(COGNITIVE_LADDER) - 1)]
        assert tt.bac_dang_mo == mong_doi
