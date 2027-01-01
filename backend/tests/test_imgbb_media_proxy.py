"""Contract tests for the authenticated ImgBB upload proxy."""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.shared.auth import CurrentUser, get_current_user
from backend.workers import media_router

app = FastAPI()
app.include_router(media_router.router, prefix="/api/v1")
client = TestClient(app)


class _ImgBBStub:
    available = True

    def __init__(self, url: str | None = "https://i.ibb.co/example/image.jpg") -> None:
        self.url = url
        self.calls: list[tuple[bytes, str]] = []

    async def upload(self, image_bytes: bytes, filename: str) -> str | None:
        self.calls.append((image_bytes, filename))
        return self.url


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def _authenticated_user() -> None:
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        uid="student-1", email="student@example.test", role="student"
    )


def test_imgbb_proxy_requires_authentication():
    response = client.post(
        "/api/v1/media/imgbb-upload",
        files={"image": ("photo.png", b"png-data", "image/png")},
    )
    assert response.status_code == 401


def test_imgbb_proxy_uploads_valid_image_without_exposing_key(monkeypatch):
    stub = _ImgBBStub()
    monkeypatch.setattr(media_router, "get_imgbb_client", lambda: stub)
    _authenticated_user()

    response = client.post(
        "/api/v1/media/imgbb-upload",
        files={"image": ("photo.png", b"png-data", "image/png")},
    )

    assert response.status_code == 200
    assert response.json() == {"url": "https://i.ibb.co/example/image.jpg"}
    assert stub.calls == [(b"png-data", "photo.png")]


def test_imgbb_proxy_rejects_invalid_image_before_provider_call(monkeypatch):
    stub = _ImgBBStub()
    monkeypatch.setattr(media_router, "get_imgbb_client", lambda: stub)
    _authenticated_user()

    response = client.post(
        "/api/v1/media/imgbb-upload",
        files={"image": ("notes.txt", b"not-an-image", "text/plain")},
    )

    assert response.status_code == 400
    assert stub.calls == []


def test_imgbb_proxy_returns_gateway_error_when_provider_fails(monkeypatch):
    stub = _ImgBBStub(url=None)
    monkeypatch.setattr(media_router, "get_imgbb_client", lambda: stub)
    _authenticated_user()

    response = client.post(
        "/api/v1/media/imgbb-upload",
        files={"image": ("photo.png", b"png-data", "image/png")},
    )

    assert response.status_code == 502
