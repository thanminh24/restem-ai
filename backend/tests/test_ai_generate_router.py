"""Adversarial contract tests for the server-side Gemini text proxy."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.shared.config import settings
from backend.shared import gemini_client

client = TestClient(app)

TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}


class _GeminiStub:
    def __init__(self, result: str | None) -> None:
        self.result = result
        self.prompts: list[str] = []

    async def generate(self, prompt: str) -> str | None:
        self.prompts.append(prompt)
        return self.result


@pytest.fixture(autouse=True)
def _demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


def test_teacher_generates_text_through_server_proxy(monkeypatch):
    stub = _GeminiStub("Giáo án đã sinh")
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda: stub)

    response = client.post(
        "/api/v1/ai/generate",
        json={"prompt": "Soạn bài vòng lặp", "muc_dich": "lesson-plan"},
        headers=TEACHER,
    )

    assert response.status_code == 200
    assert response.json() == {"text": "Giáo án đã sinh"}
    assert stub.prompts == ["Soạn bài vòng lặp"]


def test_student_cannot_spend_gemini_quota(monkeypatch):
    stub = _GeminiStub("must not be returned")
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda: stub)

    response = client.post(
        "/api/v1/ai/generate", json={"prompt": "Tốn quota"}, headers=STUDENT
    )

    assert response.status_code == 403
    assert stub.prompts == []


@pytest.mark.parametrize("prompt", ["", "x" * 8001])
def test_generate_rejects_empty_or_oversized_prompt(prompt):
    response = client.post(
        "/api/v1/ai/generate", json={"prompt": prompt}, headers=TEACHER
    )
    assert response.status_code == 422


def test_generate_reports_provider_unavailability(monkeypatch):
    stub = _GeminiStub(None)
    monkeypatch.setattr(gemini_client, "get_gemini_client", lambda: stub)

    response = client.post(
        "/api/v1/ai/generate", json={"prompt": "Soạn bài"}, headers=TEACHER
    )

    assert response.status_code == 503
    assert stub.prompts == ["Soạn bài"]
