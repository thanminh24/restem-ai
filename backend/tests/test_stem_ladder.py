"""Bậc thang STEM — suy từ chứng cứ đã có, bậc cuối do giáo viên chấm."""
from __future__ import annotations


from backend.stem.ladder import (
    NGUONG_VAT_LIEU_NB,
    ChungCuStem,
    cau_hoi_boi_canh_moi,
    chung_cu_tu_firestore,
    trang_thai_stem,
)

NB, TH, VD, VDC = "nhan_biet", "thong_hieu", "van_dung", "van_dung_cao"


def test_chua_lam_gi_thi_dung_o_bac_dau():
    tt = trang_thai_stem(ChungCuStem())
    assert tt.bac_dang_mo == NB
    assert tt.bac_da_qua == ()


def test_nhan_biet_can_du_so_vat_lieu():
    it = ChungCuStem(vat_lieu_xac_nhan=["chai_nhua"])
    assert trang_thai_stem(it).bac_dang_mo == NB, "một vật liệu chưa gọi là nhận ra một bộ"

    du = ChungCuStem(vat_lieu_xac_nhan=["chai_nhua", "ong_hut"])
    assert trang_thai_stem(du).bac_da_qua == (NB,)


def test_vat_lieu_trung_khong_duoc_tinh_hai_lan():
    """Chụp hai lần cùng một cái chai không phải là nhận ra hai vật liệu."""
    cc = ChungCuStem(vat_lieu_xac_nhan=["chai_nhua"] * 5)
    assert trang_thai_stem(cc).bac_dang_mo == NB


def test_thong_hieu_can_tag_giao_nhau():
    cc = ChungCuStem(
        vat_lieu_xac_nhan=["chai_nhua", "ong_hut"],
        matched_tags=["vong_lap"],
    )
    assert trang_thai_stem(cc).bac_da_qua == (NB, TH)


def test_content_gap_thi_khong_qua_thong_hieu():
    """Không tìm được dự án hợp bài thì em chưa nối được vật liệu với khái niệm."""
    cc = ChungCuStem(
        vat_lieu_xac_nhan=["chai_nhua", "ong_hut"],
        matched_tags=["vong_lap"],
        content_gap=True,
    )
    assert trang_thai_stem(cc).bac_dang_mo == TH


def test_van_dung_can_bai_nop_duoc_duyet():
    cc = ChungCuStem(
        vat_lieu_xac_nhan=["a", "b"], matched_tags=["vong_lap"],
        bai_nop_da_duyet=True,
    )
    assert trang_thai_stem(cc).bac_da_qua == (NB, TH, VD)
    assert trang_thai_stem(cc).bac_dang_mo == VDC


def test_bai_nop_chua_duyet_thi_chua_qua_van_dung():
    cc = ChungCuStem(
        vat_lieu_xac_nhan=["a", "b"], matched_tags=["vong_lap"],
        bai_nop_da_duyet=False,
    )
    assert trang_thai_stem(cc).bac_dang_mo == VD


def test_giao_vien_cham_dat_thi_len_bac_cuoi():
    cc = ChungCuStem(
        vat_lieu_xac_nhan=["a", "b"], matched_tags=["vong_lap"],
        bai_nop_da_duyet=True, vdc_pass=True,
    )
    assert trang_thai_stem(cc).hoan_thanh is True


def test_chua_cham_khac_voi_cham_truot():
    """`None` là chưa xem tới, không phải đã trượt — nhưng cả hai đều chưa qua."""
    chua_cham = ChungCuStem(
        vat_lieu_xac_nhan=["a", "b"], matched_tags=["x"],
        bai_nop_da_duyet=True, vdc_pass=None,
    )
    cham_truot = ChungCuStem(
        vat_lieu_xac_nhan=["a", "b"], matched_tags=["x"],
        bai_nop_da_duyet=True, vdc_pass=False,
    )
    assert trang_thai_stem(chua_cham).hoan_thanh is False
    assert trang_thai_stem(cham_truot).hoan_thanh is False


def test_khong_nhay_coc_du_da_nop_bai():
    """Nộp bài được duyệt nhưng chưa qua bậc dưới thì vẫn không nhảy cóc."""
    cc = ChungCuStem(vat_lieu_xac_nhan=[], bai_nop_da_duyet=True, vdc_pass=True)
    tt = trang_thai_stem(cc)
    assert tt.bac_dang_mo == NB
    assert tt.hoan_thanh is False


def test_doc_chung_cu_tu_firestore():
    cc = chung_cu_tu_firestore(
        submission={"status": "approved", "vdc_pass": True},
        match_payload={
            "materials": [{"key": "chai_nhua"}, {"key": "ong_hut"}],
            "matched_tags": ["vong_lap"],
            "content_gap": False,
        },
    )
    assert cc.bai_nop_da_duyet is True
    assert cc.vat_lieu_xac_nhan == ["chai_nhua", "ong_hut"]
    assert trang_thai_stem(cc).hoan_thanh is True


def test_doc_chung_cu_thieu_du_lieu_khong_no():
    cc = chung_cu_tu_firestore(submission=None, match_payload=None)
    assert trang_thai_stem(cc).bac_dang_mo == NB


def test_cau_hoi_vdc_hoi_chuyen_boi_canh():
    q = cau_hoi_boi_canh_moi("Đèn học từ chai nhựa")
    assert "Đèn học từ chai nhựa" in q
    assert "nguyên lý" in q.lower()


def test_cau_hoi_vdc_khong_ten_du_an_van_dung_duoc():
    assert cau_hoi_boi_canh_moi("   ").strip()


def test_nguong_vat_lieu_la_hang_so_cong_khai():
    """Ngưỡng phải đọc được từ ngoài để test/tài liệu bám theo, không hardcode rải rác."""
    assert NGUONG_VAT_LIEU_NB >= 2
