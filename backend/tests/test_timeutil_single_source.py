"""Khớp nối sau P1: MỘT đồng hồ duy nhất — backend/shared/timeutil.py.

- Bản fallback ``backend/workers/timeutil.py`` đã xóa (không còn import được).
- ``video_render`` và ``db/seed/emulator_seed.py`` phải dùng đúng hàm chuẩn.
"""
from __future__ import annotations

import importlib
import importlib.util
from pathlib import Path

import pytest

from backend.shared import timeutil

_REPO_ROOT = Path(__file__).resolve().parents[2]


def test_workers_timeutil_module_removed():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("backend.workers.timeutil")


def test_video_render_uses_shared_now_iso():
    from backend.workers import video_render

    assert video_render.now_iso is timeutil.now_iso


def test_emulator_seed_uses_shared_now_iso():
    """Seed chạy standalone (db/ không phải package) — nạp theo đường file."""
    seed_path = _REPO_ROOT / "db" / "seed" / "emulator_seed.py"
    spec = importlib.util.spec_from_file_location("emulator_seed_under_test", seed_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.now_iso is timeutil.now_iso
