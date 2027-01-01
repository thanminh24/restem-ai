"""Màu thương hiệu ReSTEM AI cho slide video — đọc từ `frontend/web/src/styles/tokens.css`.

Nguồn chân lý màu là tokens.css (rule design system); worker chỉ ĐỌC để slide
PNG khớp brand (--grad-hero). Nếu file thiếu/đổi format ngoài dự kiến thì dùng
DEFAULT_GRADIENT_STOPS (chụp từ tokens.css 18/07/2026) + log cảnh báo — màu là
thẩm mỹ, không được làm gãy pipeline render.
"""
from __future__ import annotations

import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
TOKENS_CSS_PATH = _REPO_ROOT / "frontend" / "web" / "src" / "styles" / "tokens.css"

RGB = tuple[int, int, int]
GradientStop = tuple[float, RGB]

# --grad-hero: linear-gradient(135deg, #065f46 0%, #047857 40%, #4f46e5 100%)
DEFAULT_GRADIENT_STOPS: tuple[GradientStop, ...] = (
    (0.0, (0x06, 0x5F, 0x46)),
    (0.4, (0x04, 0x78, 0x57)),
    (1.0, (0x4F, 0x46, 0xE5)),
)

# --c-text-on / --c-primary-200 (chữ trắng + accent footer)
TEXT_COLOR: RGB = (0xFF, 0xFF, 0xFF)
ACCENT_COLOR: RGB = (0xA7, 0xF3, 0xD0)

_HEX_STOP_RE = re.compile(r"(#[0-9a-fA-F]{6})(?:\s+(\d+(?:\.\d+)?)%)?")


def _hex_to_rgb(value: str) -> RGB:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def load_gradient_stops(css_path: Path | None = None) -> tuple[GradientStop, ...]:
    """Trả về các stop (vị trí 0..1, RGB) của --grad-hero từ tokens.css.

    Fallback DEFAULT_GRADIENT_STOPS (kèm log cảnh báo) khi file thiếu hoặc
    không parse được — không bao giờ raise vì lý do màu sắc.
    """
    path = css_path if css_path is not None else TOKENS_CSS_PATH
    try:
        css = path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning(
            "Không đọc được tokens.css (%s: %s) — dùng màu gradient ReSTEM AI mặc định.",
            path, exc,
        )
        return DEFAULT_GRADIENT_STOPS

    match = re.search(r"--grad-hero:\s*linear-gradient\(([^)]*)\)", css)
    if not match:
        logger.warning(
            "tokens.css không có --grad-hero — dùng màu gradient ReSTEM AI mặc định."
        )
        return DEFAULT_GRADIENT_STOPS

    raw_stops = _HEX_STOP_RE.findall(match.group(1))
    if len(raw_stops) < 2:
        logger.warning(
            "--grad-hero không đủ 2 stop màu hex — dùng màu gradient ReSTEM AI mặc định."
        )
        return DEFAULT_GRADIENT_STOPS

    stops: list[GradientStop] = []
    for i, (hex_color, percent) in enumerate(raw_stops):
        if percent:
            position = float(percent) / 100.0
        else:  # thiếu % → rải đều 0..1 theo thứ tự
            position = i / (len(raw_stops) - 1)
        stops.append((position, _hex_to_rgb(hex_color)))

    stops.sort(key=lambda s: s[0])
    return tuple(stops)


def gradient_color_at(t: float, stops: tuple[GradientStop, ...]) -> RGB:
    """Nội suy tuyến tính màu tại vị trí t ∈ [0, 1] trên dải stops."""
    t = min(max(t, 0.0), 1.0)
    if t <= stops[0][0]:
        return stops[0][1]
    for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
        if t <= p1:
            span = (p1 - p0) or 1.0
            f = (t - p0) / span
            return tuple(round(a + (b - a) * f) for a, b in zip(c0, c1))  # type: ignore[return-value]
    return stops[-1][1]
