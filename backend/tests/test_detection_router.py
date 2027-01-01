"""Happy and adversarial API exercises for material detection."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.detection import router as detection_router
from backend.detection.schemas import DetectResponse, MaterialItem
from backend.main import app
from backend.shared.config import settings

client = TestClient(app)
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}


@pytest.fixture(autouse=True)
def _demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


def test_detect_returns_normalized_material_contract(monkeypatch):
    calls = []

    async def _detect(**kwargs):
        calls.append(kwargs)
        return DetectResponse(
            is_safe=True,
            safety_reason="ok",
            items=[MaterialItem(name="plastic_bottle", label="Chai nhựa", quantity=2)],
            detections=[],
            gemini_labels=[],
            annotated_image_base64="data:image/jpeg;base64,AA==",
        )

    monkeypatch.setattr(detection_router, "run_detection", _detect)
    response = client.post(
        "/api/v1/detect",
        files={"file": ("bottle.png", b"image-bytes", "image/png")},
        data={"run_safety_check": "true"},
        headers=STUDENT,
    )

    assert response.status_code == 200
    assert response.json()["items"][0]["quantity"] == 2
    assert calls[0]["filename"] == "bottle.png"
    assert calls[0]["run_safety_check"] is True


def test_detect_requires_authentication(monkeypatch):
    async def _must_not_run(**kwargs):
        raise AssertionError("unauthenticated upload reached detector")

    monkeypatch.setattr(detection_router, "run_detection", _must_not_run)
    response = client.post(
        "/api/v1/detect",
        files={"file": ("bottle.png", b"image-bytes", "image/png")},
    )
    assert response.status_code == 401


def test_detect_rejects_non_image_before_pipeline(monkeypatch):
    async def _must_not_run(**kwargs):
        raise AssertionError("invalid upload reached detector")

    monkeypatch.setattr(detection_router, "run_detection", _must_not_run)
    response = client.post(
        "/api/v1/detect",
        files={"file": ("notes.txt", b"not-an-image", "text/plain")},
        headers=STUDENT,
    )
    assert response.status_code == 400


@pytest.mark.parametrize(
    ("error", "expected_status"),
    [(ValueError("invalid image"), 400), (RuntimeError("model unavailable"), 503)],
)
def test_detect_maps_pipeline_failures(monkeypatch, error, expected_status):
    async def _fail(**kwargs):
        raise error

    monkeypatch.setattr(detection_router, "run_detection", _fail)
    response = client.post(
        "/api/v1/detect",
        files={"file": ("bottle.png", b"image-bytes", "image/png")},
        headers=STUDENT,
    )
    assert response.status_code == expected_status
