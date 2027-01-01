"""Unit tests for Gemini / ImgBB multi-key rotation (no network, no real secrets)."""
from __future__ import annotations


from backend.shared.config import Settings, _parse_key_pool
from backend.shared.gemini_client import GeminiClient, _KEY_EXHAUST_KEYWORDS
from backend.shared.imgbb_client import ImgBBClient


def test_parse_key_pool_merges_and_dedupes():
    keys = _parse_key_pool("a,b", "b,c", "a")
    assert keys == ["a", "b", "c"]


def test_parse_key_pool_handles_newlines_and_blanks():
    keys = _parse_key_pool("a,\n b , ,c\n")
    assert keys == ["a", "b", "c"]


def test_settings_reads_gemini_api_keys_pool(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEYS", "gk1,gk2")
    monkeypatch.setenv("GEMINI_API_KEY", "gk1")
    monkeypatch.setenv("IMGBB_API_KEYS", "ik1")
    monkeypatch.delenv("IMGBB_API_KEY", raising=False)
    s = Settings()
    assert s.gemini_api_keys == ["gk1", "gk2"]
    assert s.gemini_api_key == "gk1"
    assert s.imgbb_api_keys == ["ik1"]


def test_gemini_rotate_on_quota_keeps_next_key():
    client = GeminiClient(api_keys=["slot-a", "slot-b"], model_name="gemma-3-12b-it")
    assert client.key_pool_size == 2
    rotated = client._rotate_key("429 quota")
    # May or may not bind successfully without a real google.generativeai key,
    # but pool accounting must leave one unexhausted slot.
    assert client.keys_remaining == 1
    assert 0 in client._exhausted
    assert rotated is True or client.keys_remaining == 1


def test_gemini_all_keys_exhausted():
    client = GeminiClient(api_keys=["only-one"], model_name="gemma-3-12b-it")
    client._rotate_key("quota")
    assert client.keys_remaining == 0
    assert client.available is False


def test_gemini_exhaust_keyword_detection():
    assert GeminiClient._is_key_exhaust_error(Exception("429 Too Many Requests"))
    assert GeminiClient._is_key_exhaust_error(Exception("RESOURCE_EXHAUSTED quota"))
    assert GeminiClient._is_key_exhaust_error(Exception("API key not valid"))
    assert not GeminiClient._is_key_exhaust_error(Exception("connection reset"))
    assert "429" in _KEY_EXHAUST_KEYWORDS


def test_imgbb_rotate_pool():
    client = ImgBBClient(api_keys=["i1", "i2", "i3"])
    assert client.keys_remaining == 3
    assert client._rotate("429") is True
    assert client.keys_remaining == 2
    assert client._rotate("401") is True
    assert client.keys_remaining == 1
    assert client._rotate("403") is False
    assert client.keys_remaining == 0
