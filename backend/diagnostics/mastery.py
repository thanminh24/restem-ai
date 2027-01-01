"""Mastery scoring — fixed score-band → tier function.

Shared by diagnostic results and per-lecture quiz scoring.
Thresholds are config-driven: change BAND_THRESHOLDS in one place.

Score bands (0–100 integer scale):
  beginner:     0  – 49
  intermediate: 50 – 79
  advanced:     80 – 100
"""
from __future__ import annotations

# Inclusive lower bound for each band (ascending order matters for lookup).
BAND_THRESHOLDS: dict[str, int] = {
    "beginner": 0,
    "intermediate": 50,
    "advanced": 80,
}

_DIFFICULTY_MAP: dict[str, str] = {
    "beginner": "easy",
    "intermediate": "medium",
    "advanced": "hard",
}


def score_to_band(score: float) -> str:
    """Map a 0–100 score to a mastery band string."""
    if score >= BAND_THRESHOLDS["advanced"]:
        return "advanced"
    if score >= BAND_THRESHOLDS["intermediate"]:
        return "intermediate"
    return "beginner"


def band_to_difficulty(band: str) -> str:
    """Map a mastery band to a recommended difficulty level."""
    return _DIFFICULTY_MAP.get(band, "medium")


def evaluate(score: float) -> dict:
    """Return full mastery evaluation dict for a given 0–100 score.

    Returns:
        {
            "mastery_band": "intermediate",
            "band_thresholds": {"beginner": 0, "intermediate": 50, "advanced": 80},
            "recommended_difficulty": "medium",
        }
    """
    band = score_to_band(score)
    return {
        "mastery_band": band,
        "band_thresholds": BAND_THRESHOLDS,
        "recommended_difficulty": band_to_difficulty(band),
    }
