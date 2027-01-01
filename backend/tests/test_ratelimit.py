"""Test rate limit token-bucket (shared/ratelimit.py) — unit + integration.

Unit: TokenBucket thuần với đồng hồ tiêm vào (không sleep).
Integration: TestClient trên backend.main.app với ngưỡng nhỏ (monkeypatch
settings — Settings là singleton đã cache nên chỉnh trực tiếp thay vì env).
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.shared import ratelimit
from backend.shared.config import settings
from backend.shared.ratelimit import TokenBucket, _uid_from_token, check_rate_limit

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
CONTENT1 = {"Authorization": "Bearer demo:ct1:content1@example.com:content"}


@pytest.fixture()
def demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


# ── Unit: TokenBucket ────────────────────────────────────────────────────────


def test_bucket_allows_up_to_capacity_then_denies():
    bucket = TokenBucket(capacity=3, refill_per_second=3 / 60.0, now=0.0)
    for _ in range(3):
        allowed, _ = bucket.try_acquire(0.0)
        assert allowed is True
    allowed, retry_after = bucket.try_acquire(0.0)
    assert allowed is False
    assert retry_after > 0


def test_bucket_refills_over_time():
    bucket = TokenBucket(capacity=2, refill_per_second=1.0, now=0.0)  # 60/phút
    assert bucket.try_acquire(0.0)[0] is True
    assert bucket.try_acquire(0.0)[0] is True
    assert bucket.try_acquire(0.0)[0] is False
    # Sau 1 giây refill đúng 1 token
    allowed, _ = bucket.try_acquire(1.0)
    assert allowed is True
    assert bucket.try_acquire(1.0)[0] is False


def test_bucket_never_exceeds_capacity():
    bucket = TokenBucket(capacity=2, refill_per_second=1.0, now=0.0)
    # Đợi rất lâu — vẫn chỉ tối đa 2 token (không dồn vô hạn)
    for i in range(2):
        assert bucket.try_acquire(1000.0)[0] is True
    assert bucket.try_acquire(1000.0)[0] is False


def test_bucket_retry_after_matches_refill_rate():
    bucket = TokenBucket(capacity=1, refill_per_second=0.5, now=0.0)
    assert bucket.try_acquire(0.0)[0] is True
    allowed, retry_after = bucket.try_acquire(0.0)
    assert allowed is False
    assert retry_after == pytest.approx(2.0)  # 1 token / 0.5 token/s


def test_bucket_invalid_params_raise():
    with pytest.raises(ValueError):
        TokenBucket(capacity=0, refill_per_second=1.0, now=0.0)
    with pytest.raises(ValueError):
        TokenBucket(capacity=5, refill_per_second=0.0, now=0.0)


# ── Unit: rút uid từ token ───────────────────────────────────────────────────


def test_uid_from_demo_token():
    assert _uid_from_token("demo:hs1:hs1@example.com:student") == "hs1"


def test_uid_from_malformed_demo_token_none():
    assert _uid_from_token("demo:hs1") is None
    assert _uid_from_token("demo::a@b.c:student") is None


def _fake_jwt(payload: dict) -> str:
    seg = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJSUzI1NiJ9.{seg}.fake-signature"


def test_uid_from_jwt_payload_user_id():
    assert _uid_from_token(_fake_jwt({"user_id": "fb-uid-1"})) == "fb-uid-1"


def test_uid_from_jwt_payload_sub_fallback():
    assert _uid_from_token(_fake_jwt({"sub": "fb-uid-2"})) == "fb-uid-2"


def test_uid_from_garbage_token_none():
    assert _uid_from_token("garbage") is None
    assert _uid_from_token("a.khong-phai-base64!!.c") is None


# ── Unit: check_rate_limit theo scope/path ───────────────────────────────────


def test_check_rate_limit_health_and_options_exempt(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 1)
    for _ in range(5):
        assert check_rate_limit("GET", "/health", "uid:hs1") is None
        assert check_rate_limit("OPTIONS", "/api/v1/content/items", "uid:hs1") is None


def test_check_rate_limit_llm_scope_only_for_post(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 100)
    monkeypatch.setattr(settings, "rate_limit_llm_per_minute", 2)
    # POST vào path generate → ngưỡng LLM (2/phút)
    assert check_rate_limit("POST", "/api/v1/content/pipeline", "uid:ct1", now=0.0) is None
    assert check_rate_limit("POST", "/api/v1/content/pipeline", "uid:ct1", now=0.0) is None
    assert check_rate_limit("POST", "/api/v1/content/pipeline", "uid:ct1", now=0.0) is not None
    # GET cùng prefix (poll trạng thái D2) → ngưỡng mặc định, KHÔNG bị chặn
    assert check_rate_limit("GET", "/api/v1/content/pipeline/r1", "uid:ct1", now=0.0) is None


def test_check_rate_limit_disabled_when_nonpositive(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 0)
    for _ in range(50):
        assert check_rate_limit("GET", "/api/v1/content/items", "uid:hs1") is None


# ── Integration: TestClient vượt ngưỡng → 429 + Retry-After ─────────────────


def test_over_limit_returns_429_with_retry_after(demo_mode, monkeypatch):
    # GET /admin/users với vai student → 403 tại tầng auth (không chạm DB) —
    # đủ để đếm quota mà không phụ thuộc Firestore.
    monkeypatch.setattr(settings, "rate_limit_per_minute", 3)
    ratelimit.reset_rate_limit_state()

    for _ in range(3):
        res = client.get("/api/v1/admin/users", headers=STUDENT)
        assert res.status_code == 403
    res = client.get("/api/v1/admin/users", headers=STUDENT)
    assert res.status_code == 429
    assert int(res.headers["Retry-After"]) >= 1
    assert "thử lại" in res.json()["detail"]


def test_llm_path_uses_llm_limit(demo_mode, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 100)
    monkeypatch.setattr(settings, "rate_limit_llm_per_minute", 2)
    ratelimit.reset_rate_limit_state()

    for _ in range(2):
        res = client.post("/api/v1/content/pipeline", json={}, headers=STUDENT)
        assert res.status_code != 429  # 403 (sai vai) nhưng vẫn tính quota
    res = client.post("/api/v1/content/pipeline", json={}, headers=STUDENT)
    assert res.status_code == 429
    assert "Retry-After" in res.headers


def test_health_exempt_from_rate_limit(monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 1)
    ratelimit.reset_rate_limit_state()
    for _ in range(10):
        assert client.get("/health").status_code == 200


def test_buckets_isolated_per_uid(demo_mode, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_per_minute", 2)
    ratelimit.reset_rate_limit_state()

    for _ in range(2):
        assert client.get("/api/v1/admin/users", headers=STUDENT).status_code == 403
    assert client.get("/api/v1/admin/users", headers=STUDENT).status_code == 429
    # uid khác vẫn còn quota riêng
    assert client.get("/api/v1/admin/users", headers=STUDENT2).status_code == 403


def test_backend_container_trusts_nginx_forwarding_headers():
    """Guest buckets must use visitor IP, not nginx's shared Docker address."""
    root = Path(__file__).parents[2]
    dockerfile = (root / "backend" / "Dockerfile").read_text()
    assert '"--proxy-headers"' in dockerfile
    assert '"--forwarded-allow-ips", "*"' in dockerfile
