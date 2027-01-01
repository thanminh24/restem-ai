"""Chấm quiz server-side (SPEC P1) — đáp án CHỈ đối chiếu từ answer_keys.

Phủ: POST /content/quiz/{item_id}/grade (đối chiếu server-side, vai, draft ẩn
với học sinh) + /grade/text đã BỎ correct_answer từ client (grading/router.py).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.grading.text_grader import _short_answer_quick_check
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
CONTENT1 = {"Authorization": "Bearer demo:ct1:content1@example.com:content"}

ITEM_ID = "quiz_vong_lap"


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    return store


def _seed_quiz(store, *, status: str = "published", with_key: bool = True, item_id: str = ITEM_ID):
    store.collection("content_items").document(item_id).set(
        {
            "lesson_id": "les_vong_lap",
            "type": "quiz",
            "variant": {"difficulty": "chuan", "grade_voice": "6"},
            "skill": ["vong_lap"],
            "grade": "6",
            "status": status,
            "origin": "ai_draft",
            "payload": {
                "questions": [
                    {"idx": 0, "cau_hoi": "Câu 1?", "lua_chon": ["A", "B", "C", "D"]},
                    {"idx": 1, "cau_hoi": "Câu 2?", "lua_chon": ["A", "B", "C", "D"]},
                ]
            },
            "created_by": "ct1",
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
    )
    if with_key:
        store.collection("answer_keys").document(item_id).set(
            {
                "questions": [
                    {"idx": 0, "correct": 1, "explain_vi": "Đáp án B vì vòng lặp lặp lại"},
                    {"idx": 1, "correct": 2, "explain_vi": "Đáp án C em nhé"},
                ]
            }
        )


def _grade(answers, headers=STUDENT, item_id=ITEM_ID):
    return client.post(
        f"/api/v1/content/quiz/{item_id}/grade", json={"answers": answers}, headers=headers
    )


# ── POST /content/quiz/{item_id}/grade ───────────────────────────────────────


def test_grade_requires_auth(db):
    _seed_quiz(db)
    res = client.post(f"/api/v1/content/quiz/{ITEM_ID}/grade", json={"answers": [1, 2]})
    assert res.status_code == 401


def test_grade_correct_answers_full_score(db):
    _seed_quiz(db)
    res = _grade([1, 2])
    assert res.status_code == 200
    body = res.json()
    assert body["score"] == 100
    assert [q["dung"] for q in body["per_question"]] == [True, True]
    assert body["per_question"][0]["explain_vi"].startswith("Đáp án B")


def test_grade_half_correct(db):
    _seed_quiz(db)
    res = _grade([1, 0])
    assert res.json()["score"] == 50
    assert [q["dung"] for q in res.json()["per_question"]] == [True, False]


def test_grade_accepts_letter_answers(db):
    """Học sinh gửi "B"/"C" — server normalize như đáp án số."""
    _seed_quiz(db)
    res = _grade(["B", "C"])
    assert res.json()["score"] == 100


def test_grade_missing_answer_counts_wrong(db):
    _seed_quiz(db)
    res = _grade([1])  # thiếu câu 2
    assert res.json()["score"] == 50


def test_empty_expected_answer_cannot_pass_with_empty_submission(db):
    _seed_quiz(db)
    db.collection("answer_keys").document(ITEM_ID).set({
        "questions": [{"idx": 0, "correct": "", "explain_vi": ""}]
    })
    res = _grade([""])
    assert res.status_code == 200
    assert res.json()["score"] == 0


def test_grade_response_never_contains_correct_index(db):
    """Response chấm chỉ có dung/explain — KHÔNG lộ index đáp án đúng."""
    _seed_quiz(db)
    body = _grade([0, 0]).json()
    for q in body["per_question"]:
        assert set(q.keys()) == {"idx", "dung", "explain_vi"}


def test_student_cannot_grade_draft_item_404(db):
    _seed_quiz(db, status="draft")
    assert _grade([1, 2]).status_code == 404


def test_staff_can_grade_draft_item(db):
    _seed_quiz(db, status="draft")
    assert _grade([1, 2], headers=CONTENT1).status_code == 200


def test_grade_unknown_item_404(db):
    assert _grade([1], item_id="khong_ton_tai").status_code == 404


def test_grade_item_without_key_409(db):
    _seed_quiz(db, with_key=False)
    assert _grade([1, 2]).status_code == 409


def test_grade_non_quiz_item_400(db):
    db.collection("content_items").document("slide1").set(
        {"type": "slide", "status": "published", "payload": {}, "lesson_id": "l",
         "created_by": "ct1", "created_at": now_iso(), "updated_at": now_iso()}
    )
    assert _grade([1], item_id="slide1").status_code == 400


# ── /grade/text — correct_answer đã bị BỎ khỏi contract (SPEC P1) ────────────


def test_grade_text_rejects_old_contract_without_item_id(db):
    """Body cũ (correct_answer, không item_id) → 422: server không nhận đáp án từ client."""
    res = client.post(
        "/api/v1/grade/text",
        json={
            "question_id": "q1",
            "question_prompt": "1+1?",
            "correct_answer": "2",
            "student_answer": "2",
            "type": "mcq",
        },
        headers=STUDENT,
    )
    assert res.status_code == 422


def test_grade_text_loads_answer_server_side(db):
    _seed_quiz(db)
    res = client.post(
        "/api/v1/grade/text",
        json={
            "item_id": ITEM_ID,
            "question_idx": 0,
            "question_prompt": "Câu 1?",
            "student_answer": "1",
            "type": "mcq",
        },
        headers=STUDENT,
    )
    assert res.status_code == 200
    body = res.json()
    assert body["is_correct"] is True
    assert body["score"] == 100


def test_grade_text_client_supplied_correct_answer_is_ignored(db):
    """Client cố gửi correct_answer đánh lừa — server vẫn chấm theo answer_keys."""
    _seed_quiz(db)
    res = client.post(
        "/api/v1/grade/text",
        json={
            "item_id": ITEM_ID,
            "question_idx": 0,
            "student_answer": "3",
            "correct_answer": "3",  # bị pydantic bỏ qua
            "type": "mcq",
        },
        headers=STUDENT,
    )
    assert res.status_code == 200
    assert res.json()["is_correct"] is False


def test_grade_text_unknown_item_404(db):
    res = client.post(
        "/api/v1/grade/text",
        json={"item_id": "khong_co", "question_idx": 0, "student_answer": "1"},
        headers=STUDENT,
    )
    assert res.status_code == 404


@pytest.mark.parametrize(
    ("correct", "submitted"),
    [
        ("learn programming", "learning"),
        ("learn", "learning"),  # bare containment passed before this regression fix
    ],
)
def test_short_answer_substring_is_deferred_to_semantic_check(correct, submitted):
    """Câu trả lời chứa chuỗi đáp án phải qua semantic check, không tự được điểm."""
    assert _short_answer_quick_check(correct, submitted) is None
