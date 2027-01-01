"""TDD — máy trạng thái content_items (SPEC P1).

Bảng chuyển tiếp hợp lệ (quyết định thiết kế P1):
  draft → in_review      (content, admin — nộp Review Queue ⑦)
  in_review → published  (reviewer, admin — duyệt ⑧)
  in_review → draft      (reviewer, admin — trả lại)
  published → draft      (admin — gỡ khẩn)
Mọi chuyển khác → InvalidTransition. Sai vai → TransitionForbidden.
`transition` là NƠI DUY NHẤT đổi status — trả về bản sao mới (immutability).
"""
from __future__ import annotations

import pytest

from backend.content.state_machine import (
    DRAFT,
    IN_REVIEW,
    PUBLISHED,
    InvalidTransition,
    TransitionForbidden,
    transition,
)


def _item(status: str) -> dict:
    return {"id": "it1", "status": status, "payload": {"x": 1}}


# ── Chuyển tiếp hợp lệ ────────────────────────────────────────────────────────


@pytest.mark.parametrize("role", ["content", "admin"])
def test_draft_to_in_review_allowed(role):
    out = transition(_item(DRAFT), IN_REVIEW, role)
    assert out["status"] == IN_REVIEW


@pytest.mark.parametrize("role", ["reviewer", "admin"])
def test_in_review_to_published_allowed(role):
    out = transition(_item(IN_REVIEW), PUBLISHED, role)
    assert out["status"] == PUBLISHED


@pytest.mark.parametrize("role", ["reviewer", "admin"])
def test_in_review_back_to_draft_allowed(role):
    out = transition(_item(IN_REVIEW), DRAFT, role)
    assert out["status"] == DRAFT


def test_published_to_draft_admin_only():
    out = transition(_item(PUBLISHED), DRAFT, "admin")
    assert out["status"] == DRAFT


def test_transition_sets_updated_at_iso():
    out = transition(_item(DRAFT), IN_REVIEW, "content")
    assert "updated_at" in out
    # ISO string có thể parse lại được
    from datetime import datetime

    datetime.fromisoformat(out["updated_at"])


def test_transition_returns_new_dict_no_mutation():
    original = _item(DRAFT)
    out = transition(original, IN_REVIEW, "content")
    assert original["status"] == DRAFT  # bản gốc KHÔNG bị sửa
    assert out is not original


# ── Chuyển tiếp KHÔNG hợp lệ → InvalidTransition ─────────────────────────────


@pytest.mark.parametrize(
    "src,dst",
    [
        (DRAFT, PUBLISHED),      # bỏ qua review — bất biến I2
        (PUBLISHED, IN_REVIEW),
        (DRAFT, DRAFT),
        (IN_REVIEW, IN_REVIEW),
        (PUBLISHED, PUBLISHED),
    ],
)
def test_invalid_pairs_raise(src, dst):
    with pytest.raises(InvalidTransition):
        transition(_item(src), dst, "admin")


def test_unknown_target_status_raises():
    with pytest.raises(InvalidTransition):
        transition(_item(DRAFT), "approved", "admin")


def test_unknown_current_status_raises():
    with pytest.raises(InvalidTransition):
        transition(_item("archived"), IN_REVIEW, "admin")


def test_missing_status_raises():
    with pytest.raises(InvalidTransition):
        transition({"id": "x"}, IN_REVIEW, "admin")


# ── Sai vai → TransitionForbidden ────────────────────────────────────────────


@pytest.mark.parametrize("role", ["student", "teacher", "reviewer"])
def test_submit_forbidden_for_wrong_roles(role):
    with pytest.raises(TransitionForbidden):
        transition(_item(DRAFT), IN_REVIEW, role)


@pytest.mark.parametrize("role", ["student", "teacher", "content"])
def test_approve_forbidden_for_wrong_roles(role):
    with pytest.raises(TransitionForbidden):
        transition(_item(IN_REVIEW), PUBLISHED, role)


@pytest.mark.parametrize("role", ["student", "teacher", "content"])
def test_return_forbidden_for_wrong_roles(role):
    with pytest.raises(TransitionForbidden):
        transition(_item(IN_REVIEW), DRAFT, role)


@pytest.mark.parametrize("role", ["student", "teacher", "content", "reviewer"])
def test_unpublish_forbidden_for_non_admin(role):
    with pytest.raises(TransitionForbidden):
        transition(_item(PUBLISHED), DRAFT, role)
