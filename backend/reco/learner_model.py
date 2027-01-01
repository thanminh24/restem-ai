"""Learner model — Elo per-skill thuần logic (SPEC P2, TDD).

Công thức chốt (quyết định orchestrator, spec P2):
    m' = clamp01(m + K·(score − E))
    E  = 1/(1 + 10^((d − m·10)/4)),  d ∈ {cung_co: 3.5, chuan: 5.5, thu_thach: 7.5}
    K  = 0.15 khi n_obs < 10, 0.08 sau đó; score ∈ [0, 1]

Hệ quả định tính đúng refs §3: đúng câu khó tăng nhiều, đúng câu dễ tăng ít,
sai câu dễ giảm nhiều, sai câu khó giảm ít (tự nhiên theo E).

Module này KHÔNG đọc đồng hồ, KHÔNG chạm DB — mọi side effect ở service.
"""
from __future__ import annotations

import copy
from typing import Any, Mapping

from backend.reco.constants import (
    DIFFICULTY_RATING,
    ELO_K_EARLY,
    ELO_K_LATE,
    ELO_K_SWITCH_N_OBS,
    ELO_SCALE,
    MASTERY_RATING_SCALE,
    THRESH_PASS,
    THRESH_STRONG,
    THRESH_WEAK,
)


def clamp01(x: float) -> float:
    """Kẹp giá trị vào [0, 1]."""
    return max(0.0, min(1.0, x))


def coerce_mastery(value: Any) -> float:
    """Ép giá trị mastery bất kỳ (kể cả dữ liệu bẩn) về float trong [0, 1]."""
    try:
        return clamp01(float(value))
    except (TypeError, ValueError):
        return 0.0


def coerce_n_obs(value: Any) -> int:
    """Ép n_obs bẩn về int ≥ 0."""
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def expected_score(mastery: float, difficulty: str) -> float:
    """E = 1/(1+10^((d − m·10)/4)) — xác suất kỳ vọng làm đúng biến thể ``difficulty``."""
    if difficulty not in DIFFICULTY_RATING:
        raise ValueError(
            f"difficulty '{difficulty}' không hợp lệ — phải thuộc {sorted(DIFFICULTY_RATING)}"
        )
    d = DIFFICULTY_RATING[difficulty]
    exponent = (d - coerce_mastery(mastery) * MASTERY_RATING_SCALE) / ELO_SCALE
    return 1.0 / (1.0 + 10.0**exponent)


def k_factor(n_obs: int) -> float:
    """K = 0.15 khi n_obs < 10, sau đó 0.08 (bước cập nhật nhỏ dần khi đã đo đủ)."""
    return ELO_K_EARLY if coerce_n_obs(n_obs) < ELO_K_SWITCH_N_OBS else ELO_K_LATE


def update_mastery(mastery: float, n_obs: int, score: float, difficulty: str) -> float:
    """Một bước Elo: m' = clamp01(m + K·(score − E)). ``score`` ∈ [0, 1]."""
    score_f = float(score)
    if not 0.0 <= score_f <= 1.0:
        raise ValueError(f"score phải trong [0, 1], nhận {score!r}")
    m = coerce_mastery(mastery)
    e = expected_score(m, difficulty)
    return clamp01(m + k_factor(n_obs) * (score_f - e))


def apply_observation(
    profile: Mapping[str, Any],
    skill: str,
    score: float,
    difficulty: str = "chuan",
    now: str = "",
) -> dict[str, Any]:
    """Áp một quan sát vào hồ sơ — trả BẢN SAO mới, không đột biến bản gốc.

    Dữ liệu bẩn trong hồ sơ (mastery/n_obs sai kiểu) được ép an toàn về 0
    thay vì nổ exception (bất biến P2: hồ sơ bẩn vẫn chạy).
    """
    out: dict[str, Any] = copy.deepcopy(dict(profile))
    mastery_map = out.get("mastery")
    if not isinstance(mastery_map, dict):
        mastery_map = {}
    n_obs_map = out.get("n_obs")
    if not isinstance(n_obs_map, dict):
        n_obs_map = {}

    m = coerce_mastery(mastery_map.get(skill, 0.0))
    n = coerce_n_obs(n_obs_map.get(skill, 0))
    mastery_map = {**mastery_map, skill: update_mastery(m, n, score, difficulty)}
    n_obs_map = {**n_obs_map, skill: n + 1}

    out["mastery"] = mastery_map
    out["n_obs"] = n_obs_map
    if now:
        out["updated_at"] = now
    return out


def mastery_band(m: float) -> str:
    """Dải trạng thái theo ngưỡng 0.4/0.6/0.85 (refs §3)."""
    value = coerce_mastery(m)
    if value < THRESH_WEAK:
        return "can_cung_co"
    if value < THRESH_PASS:
        return "chua_dat"
    if value < THRESH_STRONG:
        return "dat"
    return "vung"
