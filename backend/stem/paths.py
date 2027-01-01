"""Đường dẫn lưu trữ STEM — ảnh sản phẩm (đã blur) + ảnh detect tạm.

Bất biến §10b trẻ em:
- ``stem_media_dir()`` = MEDIA_DIR/stem/ — CHỈ chứa ảnh ĐÃ làm mờ mặt (lưu lâu dài).
- ``stem_tmp_dir()`` = MEDIA_DIR/stem/_tmp/ — ảnh detect tạm, XÓA ngay sau xử lý.

MEDIA_DIR đọc qua ``settings.media_dir`` (không os.getenv trực tiếp — P1).
"""
from __future__ import annotations

import os
from pathlib import Path

from backend.shared.config import settings


def stem_media_dir() -> Path:
    """Thư mục lưu ảnh sản phẩm đã blur (tạo nếu chưa có)."""
    d = Path(settings.media_dir) / "stem"
    d.mkdir(parents=True, exist_ok=True)
    return d


def stem_tmp_dir() -> Path:
    """Thư mục ảnh detect tạm — xử lý xong xóa file (tạo nếu chưa có)."""
    d = Path(settings.media_dir) / "stem" / "_tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def safe_basename(filename: str) -> str:
    """Chỉ giữ tên file (chống path traversal) — nổ ValueError nếu rỗng/độc hại."""
    base = os.path.basename(filename or "")
    if not base or base in (".", "..") or "/" in base or "\\" in base:
        raise ValueError(f"Tên file không hợp lệ: {filename!r}")
    return base
