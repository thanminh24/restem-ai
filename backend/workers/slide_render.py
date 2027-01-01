"""Vẽ slide PNG 1280x720 bằng Pillow — nền gradient ReSTEM AI, chữ trắng wrap.

Font: DejaVu (có sẵn Linux tại /usr/share/fonts) — hỗ trợ đủ dấu tiếng Việt.
Thiếu font → RenderError (fail-fast, không render slide chữ vuông).
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from backend.workers.brand import (
    ACCENT_COLOR,
    TEXT_COLOR,
    GradientStop,
    gradient_color_at,
    load_gradient_stops,
)
from backend.workers.errors import RenderError

logger = logging.getLogger(__name__)

SLIDE_WIDTH = 1280
SLIDE_HEIGHT = 720
_MARGIN_X = 96
_TEXT_MAX_WIDTH = SLIDE_WIDTH - 2 * _MARGIN_X
_TEXT_MAX_HEIGHT = SLIDE_HEIGHT - 220  # chừa chỗ footer + lề trên
_FONT_SIZES = (56, 48, 40, 34, 28)
_FOOTER_FONT_SIZE = 24
# Vẽ gradient ở kích thước nhỏ rồi phóng to (bilinear) — mượt và nhanh
_GRADIENT_BASE = (320, 180)

_FONT_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/dejavu/DejaVuSans.ttf",
)


def _load_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    candidates = _FONT_BOLD_CANDIDATES if bold else _FONT_REGULAR_CANDIDATES
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    raise RenderError(
        "Không tìm thấy font DejaVu trong /usr/share/fonts — "
        "cần DejaVuSans(-Bold).ttf để vẽ chữ tiếng Việt trên slide."
    )


def _gradient_background(stops: tuple[GradientStop, ...]) -> Image.Image:
    """Nền gradient 135deg (trái-trên → phải-dưới) theo stop màu ReSTEM AI."""
    base_w, base_h = _GRADIENT_BASE
    base = Image.new("RGB", (base_w, base_h))
    pixels = base.load()
    denom = float(base_w - 1 + base_h - 1)
    for y in range(base_h):
        for x in range(base_w):
            pixels[x, y] = gradient_color_at((x + y) / denom, stops)
    return base.resize((SLIDE_WIDTH, SLIDE_HEIGHT), Image.BILINEAR)


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> list[str]:
    """Wrap theo từ sao cho mỗi dòng ≤ _TEXT_MAX_WIDTH px (đo bằng font thật)."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= _TEXT_MAX_WIDTH or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _fit_text(draw: ImageDraw.ImageDraw, text: str) -> tuple[ImageFont.FreeTypeFont, list[str], int]:
    """Chọn cỡ chữ lớn nhất mà toàn bộ đoạn vẫn lọt khung slide."""
    for size in _FONT_SIZES:
        font = _load_font(size, bold=True)
        lines = _wrap_text(draw, text, font)
        line_height = int(size * 1.35)
        if len(lines) * line_height <= _TEXT_MAX_HEIGHT:
            return font, lines, line_height
    # Cỡ nhỏ nhất vẫn tràn → cắt bớt dòng, thêm dấu "…" (nội dung dài bất thường)
    font = _load_font(_FONT_SIZES[-1], bold=True)
    lines = _wrap_text(draw, text, font)
    line_height = int(_FONT_SIZES[-1] * 1.35)
    max_lines = max(_TEXT_MAX_HEIGHT // line_height, 1)
    lines = lines[:max_lines]
    lines[-1] = lines[-1].rstrip(".,;: ") + "…"
    logger.warning("Nội dung slide quá dài, đã cắt còn %d dòng.", max_lines)
    return font, lines, line_height


def render_slide(
    text: str,
    index: int,
    total: int,
    out_path: Path | str,
    stops: tuple[GradientStop, ...] | None = None,
) -> Path:
    """Vẽ 1 slide PNG 1280x720: nền gradient ReSTEM AI + chữ trắng căn giữa.

    Trả về Path file PNG đã ghi; raise RenderError khi text rỗng/thiếu font.
    """
    if not text or not text.strip():
        raise RenderError(f"Slide {index + 1}/{total}: nội dung chữ rỗng.")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    image = _gradient_background(stops if stops is not None else load_gradient_stops())
    draw = ImageDraw.Draw(image)

    font, lines, line_height = _fit_text(draw, text.strip())
    block_height = len(lines) * line_height
    y = (SLIDE_HEIGHT - block_height) // 2
    for line in lines:
        line_width = draw.textlength(line, font=font)
        draw.text(((SLIDE_WIDTH - line_width) / 2, y), line, font=font, fill=TEXT_COLOR)
        y += line_height

    footer_font = _load_font(_FOOTER_FONT_SIZE, bold=False)
    draw.text((_MARGIN_X // 2, SLIDE_HEIGHT - 56), "ReSTEM AI", font=footer_font, fill=ACCENT_COLOR)
    page_label = f"{index + 1}/{total}"
    page_width = draw.textlength(page_label, font=footer_font)
    draw.text(
        (SLIDE_WIDTH - _MARGIN_X // 2 - page_width, SLIDE_HEIGHT - 56),
        page_label,
        font=footer_font,
        fill=ACCENT_COLOR,
    )

    image.save(out, format="PNG")
    return out
