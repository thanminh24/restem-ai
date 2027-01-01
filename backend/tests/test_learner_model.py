"""TDD learner_model — Elo per-skill đúng công thức SPEC P2 (quyết định orchestrator).

Công thức chốt (specs/p2-personalization/spec.md):
    m' = clamp01(m + K·(score − E))
    E  = 1/(1 + 10^((d − m·10)/4)),  d ∈ {cung_co: 3.5, chuan: 5.5, thu_thach: 7.5}
    K  = 0.15 khi n_obs < 10, 0.08 sau đó; score ∈ [0, 1]
Định tính bắt buộc (refs §3): đúng câu khó ↑ nhiều, đúng câu dễ ↑ ít,
sai câu dễ ↓ nhiều, sai câu khó ↓ ít. Ngưỡng 0.4/0.6/0.85, gate n ≥ 6.
"""
from __future__ import annotations

import pytest

from backend.reco import constants
from backend.reco.learner_model import (
    apply_observation,
    clamp01,
    expected_score,
    k_factor,
    mastery_band,
    update_mastery,
)

# ── Hằng số hợp đồng ─────────────────────────────────────────────────────────


def test_nguong_trang_thai_dung_spec():
    assert constants.THRESH_WEAK == 0.4
    assert constants.THRESH_PASS == 0.6
    assert constants.THRESH_STRONG == 0.85
    assert constants.MIN_OBS_BIG_RULES == 6


def test_hang_so_elo_dung_spec():
    assert constants.ELO_K_EARLY == 0.15
    assert constants.ELO_K_LATE == 0.08
    assert constants.ELO_K_SWITCH_N_OBS == 10
    assert constants.DIFFICULTY_RATING == {"cung_co": 3.5, "chuan": 5.5, "thu_thach": 7.5}


# ── expected_score ───────────────────────────────────────────────────────────


def test_expected_score_can_bang_khi_m10_bang_d():
    # m×10 == d → E = 0.5 chính xác
    assert expected_score(0.55, "chuan") == pytest.approx(0.5)
    assert expected_score(0.35, "cung_co") == pytest.approx(0.5)
    assert expected_score(0.75, "thu_thach") == pytest.approx(0.5)


def test_expected_score_gia_tri_dinh_luong():
    # m=0.5 vs thử thách: E = 1/(1+10^((7.5−5)/4)) = 1/(1+10^0.625)
    assert expected_score(0.5, "thu_thach") == pytest.approx(0.191682, rel=1e-4)
    # m=0.5 vs củng cố: E = 1/(1+10^((3.5−5)/4)) = 1/(1+10^−0.375)
    assert expected_score(0.5, "cung_co") == pytest.approx(0.703383, rel=1e-4)


def test_expected_score_kho_hon_thi_ky_vong_thap_hon():
    e_easy = expected_score(0.5, "cung_co")
    e_std = expected_score(0.5, "chuan")
    e_hard = expected_score(0.5, "thu_thach")
    assert e_easy > e_std > e_hard


def test_expected_score_difficulty_la_sai_nem_loi():
    with pytest.raises(ValueError):
        expected_score(0.5, "sieu_kho")


# ── k_factor ─────────────────────────────────────────────────────────────────


def test_k_factor_chuyen_muc_tai_10_quan_sat():
    assert k_factor(0) == 0.15
    assert k_factor(9) == 0.15
    assert k_factor(10) == 0.08
    assert k_factor(100) == 0.08


# ── update_mastery — định lượng ──────────────────────────────────────────────


def test_dung_cau_kho_tang_dung_cong_thuc():
    # m=0.5, n=0, đúng thử thách: 0.5 + 0.15·(1 − 0.191682) = 0.621248
    assert update_mastery(0.5, 0, 1.0, "thu_thach") == pytest.approx(0.621248, rel=1e-4)


def test_sai_cau_de_giam_dung_cong_thuc():
    # m=0.5, n=0, sai củng cố: 0.5 + 0.15·(0 − 0.703383) = 0.394493
    assert update_mastery(0.5, 0, 0.0, "cung_co") == pytest.approx(0.394493, rel=1e-4)


def test_dinh_tinh_dung_kho_tang_nhieu_hon_dung_de():
    gain_hard = update_mastery(0.5, 0, 1.0, "thu_thach") - 0.5
    gain_easy = update_mastery(0.5, 0, 1.0, "cung_co") - 0.5
    assert gain_hard > gain_easy > 0


def test_dinh_tinh_sai_de_giam_nhieu_hon_sai_kho():
    loss_easy = 0.5 - update_mastery(0.5, 0, 0.0, "cung_co")
    loss_hard = 0.5 - update_mastery(0.5, 0, 0.0, "thu_thach")
    assert loss_easy > loss_hard > 0


def test_k_giam_sau_10_quan_sat_thi_buoc_cap_nhat_nho_hon():
    delta_early = update_mastery(0.5, 9, 1.0, "chuan") - 0.5
    delta_late = update_mastery(0.5, 10, 1.0, "chuan") - 0.5
    assert delta_late == pytest.approx(delta_early * 0.08 / 0.15, rel=1e-6)


def test_clamp_khong_vuot_0_1():
    assert clamp01(1.7) == 1.0
    assert clamp01(-0.3) == 0.0
    assert update_mastery(0.99, 0, 1.0, "cung_co") <= 1.0
    assert update_mastery(0.01, 0, 0.0, "chuan") >= 0.0


def test_score_ngoai_0_1_nem_loi():
    with pytest.raises(ValueError):
        update_mastery(0.5, 0, 1.5, "chuan")
    with pytest.raises(ValueError):
        update_mastery(0.5, 0, -0.1, "chuan")


# ── apply_observation — bất biến, tăng n_obs ─────────────────────────────────


def test_apply_observation_tra_ban_sao_khong_dot_bien():
    profile = {"mastery": {"vong_lap": 0.5}, "n_obs": {"vong_lap": 3}}
    out = apply_observation(profile, "vong_lap", 1.0, "thu_thach", now="2026-07-18T10:00:00+00:00")
    # bản gốc không đổi (immutability — rules common/coding-style)
    assert profile["mastery"]["vong_lap"] == 0.5
    assert profile["n_obs"]["vong_lap"] == 3
    # bản mới cập nhật đúng
    assert out["mastery"]["vong_lap"] == pytest.approx(0.621248, rel=1e-4)
    assert out["n_obs"]["vong_lap"] == 4
    assert out["updated_at"] == "2026-07-18T10:00:00+00:00"


def test_apply_observation_skill_moi_khoi_tao_tu_0():
    out = apply_observation({}, "ham", 1.0, "chuan", now="2026-07-18T10:00:00+00:00")
    assert out["n_obs"]["ham"] == 1
    # m=0: E = 1/(1+10^(5.5/4)) ≈ 0.04136 → tăng ≈ 0.15·0.9586
    assert out["mastery"]["ham"] == pytest.approx(0.143795, rel=1e-3)


def test_apply_observation_du_lieu_ban_khong_gay_exception():
    profile = {"mastery": {"vong_lap": "abc"}, "n_obs": {"vong_lap": None}}
    out = apply_observation(profile, "vong_lap", 1.0, "chuan", now="2026-07-18T10:00:00+00:00")
    assert 0.0 <= out["mastery"]["vong_lap"] <= 1.0
    assert out["n_obs"]["vong_lap"] == 1


# ── mastery_band ─────────────────────────────────────────────────────────────


def test_mastery_band_theo_nguong():
    assert mastery_band(0.39) == "can_cung_co"
    assert mastery_band(0.4) == "chua_dat"
    assert mastery_band(0.6) == "dat"
    assert mastery_band(0.85) == "vung"
    assert mastery_band(1.0) == "vung"
