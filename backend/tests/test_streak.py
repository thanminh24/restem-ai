"""TDD P3 (workstream A) — streak thuần logic, now THAM SỐ HÓA (spec p3 §Quyết định).

Hợp đồng:
- ``streak_days`` + ``streak_last_day`` (YYYY-MM-DD theo now HIỆU LỰC — đồng hồ ảo).
- Liên tiếp +1; cùng ngày giữ nguyên.
- Đứt đúng 1 ngày → tự động dùng "bảo lưu" nếu ``streak_freezes > 0`` (chuỗi tiếp tục);
  không có freeze → về 1.
- Freeze tặng 1/tuần (ISO week), tối đa 1.
- Đứt dài (quay lại sau ≥3 ngày) → chuỗi về 1 + cờ huy hiệu "Về đội hình" (kịch bản Hà).
- Chuỗi chạm 7 → cờ huy hiệu "Chuỗi 7 ngày".

``apply_login`` KHÔNG chạm DB, KHÔNG đọc đồng hồ hệ thống — mọi thứ từ tham số.
"""
from __future__ import annotations

from backend.learn import streak_service as S
from backend.learn.badges import BADGE_CHUOI_7_NGAY, BADGE_VE_DOI_HINH


def _profile(**kw):
    base = {
        "streak_days": 0,
        "streak_last_day": None,
        "streak_freezes": 0,
        "streak_freeze_week": None,
    }
    base.update(kw)
    return base


# Tuần ISO của 2026-07-20 (thứ Hai) là 2026-W30
D20 = "2026-07-20T08:00:00+00:00"
D21 = "2026-07-21T08:00:00+00:00"
D22 = "2026-07-22T08:00:00+00:00"
D23 = "2026-07-23T08:00:00+00:00"
WEEK_D20 = "2026-W30"


def test_lan_dau_tien_streak_1():
    out = S.apply_login(_profile(), D20)
    assert out.streak_days == 1
    assert out.streak_last_day == "2026-07-20"
    assert out.freeze_used is False
    assert out.new_badges == ()


def test_cung_ngay_khong_doi():
    p = _profile(streak_days=3, streak_last_day="2026-07-20",
                 streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, "2026-07-20T21:00:00+00:00")
    assert out.streak_days == 3
    assert out.streak_last_day == "2026-07-20"


def test_ngay_ke_tiep_cong_1():
    p = _profile(streak_days=3, streak_last_day="2026-07-20",
                 streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, D21)
    assert out.streak_days == 4
    assert out.streak_last_day == "2026-07-21"
    assert out.freeze_used is False


def test_dut_1_ngay_co_freeze_thi_bao_luu_chuoi():
    p = _profile(streak_days=21, streak_last_day="2026-07-20",
                 streak_freezes=1, streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, D22)  # bỏ qua 21, quay lại 22
    assert out.streak_days == 22, "Bảo lưu: chuỗi tiếp tục như không đứt"
    assert out.freeze_used is True
    assert out.streak_freezes == 0, "Freeze bị tiêu"
    assert BADGE_VE_DOI_HINH not in out.new_badges


def test_dut_1_ngay_khong_freeze_thi_ve_1():
    p = _profile(streak_days=5, streak_last_day="2026-07-20",
                 streak_freezes=0, streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, D22)
    assert out.streak_days == 1
    assert out.freeze_used is False


def test_dut_dai_ve_1_va_badge_ve_doi_hinh():
    # Vắng ≥3 ngày (học 20, quay lại 23) — kịch bản Hà quay lại đội hình
    p = _profile(streak_days=21, streak_last_day="2026-07-20",
                 streak_freezes=1, streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, D23)
    assert out.streak_days == 1, "Đứt dài: freeze KHÔNG cứu, chuỗi làm lại từ 1"
    assert out.freeze_used is False
    assert BADGE_VE_DOI_HINH in out.new_badges
    assert out.days_absent >= 3


def test_chuoi_cham_7_co_badge():
    p = _profile(streak_days=6, streak_last_day="2026-07-20",
                 streak_freeze_week=WEEK_D20)
    out = S.apply_login(p, D21)
    assert out.streak_days == 7
    assert BADGE_CHUOI_7_NGAY in out.new_badges


def test_freeze_tang_1_moi_tuan_toi_da_1():
    # Tuần mới → tặng 1 freeze; cùng tuần → không tặng thêm; trần 1.
    p = _profile(streak_days=2, streak_last_day="2026-07-19",
                 streak_freezes=0, streak_freeze_week="2026-W29")
    out = S.apply_login(p, D20)  # sang tuần W30
    assert out.streak_freezes == 1
    assert out.streak_freeze_week == WEEK_D20

    p2 = _profile(streak_days=3, streak_last_day="2026-07-20",
                  streak_freezes=1, streak_freeze_week=WEEK_D20)
    out2 = S.apply_login(p2, D21)  # vẫn W30
    assert out2.streak_freezes == 1, "Tối đa 1 — không cộng dồn"


def test_freeze_tuan_moi_duoc_dung_ngay_cho_lo_hong_1_ngay():
    # Freeze đã tiêu tuần trước, sang tuần mới hệ tự tặng lại và bảo lưu được
    p = _profile(streak_days=10, streak_last_day="2026-07-18",
                 streak_freezes=0, streak_freeze_week="2026-W29")
    out = S.apply_login(p, D20)  # bỏ qua 19/07, sang tuần W30
    assert out.freeze_used is True
    assert out.streak_days == 11
    assert out.streak_freezes == 0


def test_ho_so_ban_van_chay_khong_no():
    p = {"streak_days": "rác", "streak_last_day": 123,
         "streak_freezes": "x", "streak_freeze_week": 9}
    out = S.apply_login(p, D20)
    assert out.streak_days == 1
    assert out.streak_last_day == "2026-07-20"


def test_dong_ho_ao_doi_ngay_thi_streak_doi_theo():
    # Cùng một hồ sơ, now hiệu lực khác nhau (đồng hồ ảo tua) → kết quả khác nhau
    p = _profile(streak_days=3, streak_last_day="2026-07-20",
                 streak_freeze_week=WEEK_D20)
    same_day = S.apply_login(p, "2026-07-20T23:00:00+00:00")
    next_day = S.apply_login(p, D21)
    assert same_day.streak_days == 3
    assert next_day.streak_days == 4
