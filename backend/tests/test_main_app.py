"""Test chốt khởi động DEMO_MODE + /health tối giản (vá bảo mật sau P1).

- ``ensure_demo_mode_safe``: DEMO_MODE=true + FIREBASE_SERVICE_ACCOUNT_JSON có
  giá trị → RuntimeError (fail-fast, không để demo auth chạm project thật).
- ``/health``: CHỈ trả ``status`` + ``version`` — không lộ demo_mode /
  gemini_model / firebase_project ra endpoint công khai.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import APP_VERSION, app, create_app, ensure_demo_mode_safe
from backend.shared.config import Settings, settings

client = TestClient(app)


def _fake_settings(monkeypatch, *, demo_mode: str, sa_json: str) -> Settings:
    """Settings giả dựng từ env giả — đúng đường parse thật của config.py."""
    monkeypatch.setenv("DEMO_MODE", demo_mode)
    monkeypatch.setenv("FIREBASE_SERVICE_ACCOUNT_JSON", sa_json)
    return Settings()


# ── ensure_demo_mode_safe ────────────────────────────────────────────────────


def test_demo_mode_with_service_account_raises(monkeypatch):
    cfg = _fake_settings(monkeypatch, demo_mode="true", sa_json='{"type": "service_account"}')
    with pytest.raises(RuntimeError, match="DEMO_MODE không được bật cùng service account"):
        ensure_demo_mode_safe(cfg)


def test_demo_mode_with_sa_path_raises(monkeypatch):
    cfg = _fake_settings(monkeypatch, demo_mode="1", sa_json="/secrets/sa.json")
    with pytest.raises(RuntimeError):
        ensure_demo_mode_safe(cfg)


def test_demo_mode_without_service_account_ok(monkeypatch):
    cfg = _fake_settings(monkeypatch, demo_mode="true", sa_json="")
    ensure_demo_mode_safe(cfg)  # không raise


def test_production_with_service_account_ok(monkeypatch):
    cfg = _fake_settings(monkeypatch, demo_mode="false", sa_json='{"type": "service_account"}')
    ensure_demo_mode_safe(cfg)  # không raise


def test_lifespan_startup_blocks_unsafe_combo(monkeypatch):
    """Khởi động app thật (lifespan) với combo nguy hiểm phải chết ngay."""
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "firebase_service_account_json", '{"type": "service_account"}')
    with pytest.raises(RuntimeError, match="DEMO_MODE"):
        with TestClient(app):
            pass  # startup phải raise trước khi nhận request


def test_app_lifespan_does_not_start_out_of_scope_video_worker(monkeypatch):
    """Starting the API must not spend Firestore reads polling render_jobs."""
    from backend.workers import video_render

    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(settings, "firebase_service_account_json", "")
    started = False

    async def unexpected_worker(*_args, **_kwargs):
        nonlocal started
        started = True

    monkeypatch.setattr(video_render, "worker_loop", unexpected_worker)
    isolated_app = create_app()

    with TestClient(isolated_app) as isolated_client:
        assert isolated_client.get("/health").status_code == 200

    assert started is False


# ── /health tối giản ─────────────────────────────────────────────────────────


def test_health_returns_only_status_and_version():
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body == {"status": "ok", "version": APP_VERSION}
    # Chốt: các field cấu hình nội bộ cũ KHÔNG được quay lại payload công khai
    for leaked in ("demo_mode", "gemini_model", "firebase_project", "detection_backend"):
        assert leaked not in body
