"""Đồng hồ duy nhất của backend — timestamp ISO string UTC thống nhất (SPEC P1).

Mọi module khác KHÔNG gọi ``datetime.now`` trực tiếp; luôn dùng :func:`now_iso`.
Chuẩn bị cho đồng hồ ảo D9 (Demo Panel): khi cần "tua" thời gian, chỉ một nơi
này đổi hành vi.

Ghi chú phối hợp P1: workstream A tạo file này; B/C/D nếu cần trước thì tự viết
bản giống hệt (hàm ``now_iso`` + ``plus_hours``) rồi hợp nhất về đây.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def now_iso() -> str:
    """Thời điểm hiện tại — ISO 8601 UTC, ví dụ ``2026-07-18T09:30:00.123456+00:00``."""
    return datetime.now(timezone.utc).isoformat()


def plus_hours(iso: str, hours: float) -> str:
    """Cộng ``hours`` giờ vào một timestamp ISO — dùng cho deadline 72h Review Queue."""
    base = datetime.fromisoformat(iso)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return (base + timedelta(hours=hours)).isoformat()


def seconds_between(start_iso: str, end_iso: str) -> float:
    """Khoảng cách giây giữa 2 timestamp ISO (đồng hồ D2 — thời gian từng bước)."""
    start = datetime.fromisoformat(start_iso)
    end = datetime.fromisoformat(end_iso)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    return (end - start).total_seconds()
