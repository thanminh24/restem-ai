"""Nhận xét Gemini Vision — unit mock + 1 test @llm thật (skip nếu không key).

Bất biến §10b: chỉ ảnh ĐÃ blur mới gửi API ngoài — các test ở đây dùng ảnh mẫu
không có mặt (an toàn), kiểm hàng rào available + strip output.
"""
from __future__ import annotations


import pytest
from PIL import Image

from backend.stem import vision


def _write_png(path, color=(90, 160, 120), size=64):
    Image.new("RGB", (size, size), color).save(str(path), "PNG")
    return str(path)


class _FakeClient:
    def __init__(self, available=True, text="  Trợ lý ReSTEM AI khen sản phẩm của em!  "):
        self.available = available
        self._text = text

    async def generate(self, prompt, *parts):
        return self._text


@pytest.mark.asyncio
async def test_vision_returns_stripped_text(tmp_path, monkeypatch):
    img = _write_png(tmp_path / "prod.png")
    monkeypatch.setattr(vision, "get_gemini_client", lambda: _FakeClient())
    out = await vision.generate_vision_feedback(img, project_title="Đèn ngủ")
    assert out == "Trợ lý ReSTEM AI khen sản phẩm của em!"


@pytest.mark.asyncio
async def test_vision_none_when_gemini_unavailable(tmp_path, monkeypatch):
    img = _write_png(tmp_path / "prod.png")
    monkeypatch.setattr(vision, "get_gemini_client", lambda: _FakeClient(available=False))
    out = await vision.generate_vision_feedback(img)
    assert out is None


@pytest.mark.asyncio
async def test_vision_none_when_client_returns_empty(tmp_path, monkeypatch):
    img = _write_png(tmp_path / "prod.png")
    monkeypatch.setattr(vision, "get_gemini_client", lambda: _FakeClient(text=None))
    out = await vision.generate_vision_feedback(img)
    assert out is None


@pytest.mark.llm
@pytest.mark.asyncio
async def test_vision_real_gemini_small_image(tmp_path):
    """Gọi Gemini Vision THẬT trên 1 ảnh nhỏ — skip nếu chưa cấu hình key."""
    from backend.shared.gemini_client import get_gemini_client

    if not get_gemini_client().available:
        pytest.skip("Gemini chưa có key — bỏ qua test @llm")
    img = _write_png(tmp_path / "real.png", color=(40, 120, 200), size=96)
    out = await vision.generate_vision_feedback(img, project_title="Chậu cây mini từ lon nhôm")
    # Model thật có thể từ chối/trả rỗng — chấp nhận None hoặc chuỗi khác rỗng.
    assert out is None or (isinstance(out, str) and out.strip())
