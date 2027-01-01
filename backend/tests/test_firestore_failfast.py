"""Fail-fast tests cho curriculum_core/firestore_ops.py (SPEC P0).

Trước P0 các hàm nuốt lỗi (log + return None/[]) — nay mọi lỗi Firestore
phải raise tới caller, KHÔNG được giả vờ thành công.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.curriculum_core import firestore_ops


class _BrokenDoc:
    def set(self, data, merge=False):
        raise RuntimeError("simulated Firestore outage")

    def get(self):
        raise RuntimeError("simulated Firestore outage")


class _BrokenQuery:
    def where(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def stream(self):
        raise RuntimeError("simulated Firestore outage")


class _BrokenCollection(_BrokenQuery):
    def document(self, doc_id):
        return _BrokenDoc()


class _BrokenDb:
    def collection(self, name):
        return _BrokenCollection()


@pytest.fixture()
def broken_db(monkeypatch):
    monkeypatch.setattr(firestore_ops, "_db", lambda: _BrokenDb())


def test_save_curriculum_raises_on_write_failure(broken_db):
    with pytest.raises(RuntimeError, match="simulated Firestore outage"):
        asyncio.run(firestore_ops.save_curriculum("c1", {"status": "draft"}))


def test_save_lecture_raises_on_write_failure(broken_db):
    with pytest.raises(RuntimeError, match="simulated Firestore outage"):
        asyncio.run(firestore_ops.save_lecture("lec1", {"title": "Bài 1"}))


def test_get_curriculum_raises_on_read_failure(broken_db):
    """Đọc lỗi hạ tầng phải raise — KHÔNG trả None như 'không tìm thấy'."""
    with pytest.raises(RuntimeError, match="simulated Firestore outage"):
        asyncio.run(firestore_ops.get_curriculum("c1"))


def test_get_lectures_raises_on_query_failure(broken_db):
    with pytest.raises(RuntimeError, match="simulated Firestore outage"):
        asyncio.run(firestore_ops.get_lectures_for_curriculum("c1"))


def test_get_lecture_by_order_raises_on_query_failure(broken_db):
    with pytest.raises(RuntimeError, match="simulated Firestore outage"):
        asyncio.run(firestore_ops.get_lecture_by_order("c1", 1))


# ── Đường thành công vẫn hoạt động (không raise oan) ─────────────────────────


class _MissingDoc:
    exists = False

    def to_dict(self):
        return None


class _OkDoc:
    def __init__(self, store):
        self._store = store

    def set(self, data, merge=False):
        self._store.append(data)

    def get(self):
        return _MissingDoc()


class _OkCollection:
    def __init__(self, store):
        self._store = store

    def document(self, doc_id):
        return _OkDoc(self._store)

    def where(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def stream(self):
        return iter(())


class _OkDb:
    def __init__(self):
        self.writes = []

    def collection(self, name):
        return _OkCollection(self.writes)


def test_save_curriculum_success_writes(monkeypatch):
    db = _OkDb()
    monkeypatch.setattr(firestore_ops, "_db", lambda: db)
    asyncio.run(firestore_ops.save_curriculum("c1", {"status": "draft"}))
    assert db.writes == [{"status": "draft"}]


def test_get_curriculum_not_found_returns_none(monkeypatch):
    """None chỉ mang nghĩa 'không tìm thấy' — không phải lỗi bị nuốt."""
    db = _OkDb()
    monkeypatch.setattr(firestore_ops, "_db", lambda: db)
    assert asyncio.run(firestore_ops.get_curriculum("missing")) is None


# ── Credential loading fail-fast (missing SA path must not silent-ADC) ───────


def test_load_credentials_missing_path_raises():
    """Broken FIREBASE_SERVICE_ACCOUNT_JSON path must raise, not fall back to ADC."""
    from backend.shared.firestore_client import _load_credentials

    with pytest.raises(RuntimeError, match="neither valid JSON nor an existing file"):
        _load_credentials("/tmp/definitely-missing-restemai-sa.json")


def test_load_credentials_empty_returns_none():
    from backend.shared.firestore_client import _load_credentials

    assert _load_credentials("") is None
    assert _load_credentials("   ") is None


def test_load_credentials_invalid_json_raises():
    from backend.shared.firestore_client import _load_credentials

    with pytest.raises(RuntimeError, match="failed to parse"):
        _load_credentials("{not-json")


def test_strip_blank_emulator_hosts_removes_empty_keys(monkeypatch):
    """Empty FIRESTORE_EMULATOR_HOST must be popped — present+blank breaks gRPC."""
    import os

    from backend.shared.firestore_client import _strip_blank_emulator_hosts

    monkeypatch.setenv("FIRESTORE_EMULATOR_HOST", "")
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "   ")
    monkeypatch.setenv("FIREBASE_EMULATOR_HOST", "localhost:8080")
    _strip_blank_emulator_hosts()
    assert "FIRESTORE_EMULATOR_HOST" not in os.environ
    assert "FIREBASE_AUTH_EMULATOR_HOST" not in os.environ
    assert os.environ.get("FIREBASE_EMULATOR_HOST") == "localhost:8080"
