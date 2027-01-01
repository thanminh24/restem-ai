"""Fixtures chung cho backend/tests.

Rate limit middleware (shared/ratelimit.py) giữ bucket in-process trên app
module-level ``backend.main.app`` — reset trước MỖI test để test này không
"ăn" quota của test kia (cách ly, không flaky theo thứ tự chạy).
"""
from __future__ import annotations

import pytest

from backend.shared import ratelimit


@pytest.fixture(autouse=True)
def _reset_rate_limit_buckets():
    ratelimit.reset_rate_limit_state()
    yield
    ratelimit.reset_rate_limit_state()
