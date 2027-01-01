from __future__ import annotations

import pytest

import backend.shared.firestore_client as fsc
from backend.curriculum_core.pipeline import (
    _normalise_quiz,
    _project_lecture_to_learning,
    _split_choice_questions,
)
from backend.reco.rule_engine import unlocked_lesson_ids
from backend.shared.demo_firestore import DemoFirestore


@pytest.mark.asyncio
async def test_generated_quiz_is_published_and_answer_key_is_server_only(monkeypatch):
    db = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", db)

    await _project_lecture_to_learning(
        curriculum_id="cur1",
        lecture_id="lec1",
        outline_entry={"order": 1, "title": "Biến Python"},
        spec={"subject": "Python cơ bản", "requirements": "THCS"},
        author_id="gv1",
        lecture_text="<p>Nội dung</p>",
        exercises=[{"prompt": "Khai báo x", "answer_key": "x = 1"}],
        quiz=[{
            "prompt": "Kiểu của 1?", "type": "mcq",
            "options": ["int", "str"], "correct": "int",
            "explanation": "1 là số nguyên",
        }],
        now="2026-07-19T00:00:00+00:00",
    )

    item_id = "quiz_lec1_chuan_01"
    item = db.collection("content_items").document(item_id).get().to_dict()
    key = db.collection("answer_keys").document(item_id).get().to_dict()
    lesson = db.collection("lessons").document("lec1").get().to_dict()

    assert item["status"] == "published"
    assert item["lesson_id"] == "lec1"
    assert "correct" not in str(item["payload"])
    assert key["questions"][0]["correct"] == 0
    assert lesson["status"] == "published"


@pytest.mark.asyncio
async def test_projection_only_publishes_machine_gradable_mcq(monkeypatch):
    db = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", db)

    await _project_lecture_to_learning(
        curriculum_id="cur1", lecture_id="lec1",
        outline_entry={"order": 1, "title": "Bài hỗn hợp"},
        spec={"subject": "Python"}, author_id="gv1",
        lecture_text="<p>Nội dung</p>", exercises=[],
        quiz=[
            {"prompt": "MCQ", "type": "mcq", "options": ["A", "B"], "correct": "B"},
            {"prompt": "Điền", "type": "fill", "options": ["x", "y"], "correct": "x"},
            {"prompt": "Tự luận", "type": "essay", "correct": "rubric"},
            {"prompt": "Sai index", "type": "mcq", "options": ["A", "B"], "correct": 9},
        ], now="2026-07-19T00:00:00+00:00",
    )

    item_id = "quiz_lec1_chuan_01"
    item = db.collection("content_items").document(item_id).get().to_dict()
    key = db.collection("answer_keys").document(item_id).get().to_dict()
    assert [q["cau_hoi"] for q in item["payload"]["questions"]] == ["MCQ"]
    assert key["questions"] == [{"idx": 0, "correct": 1, "explain_vi": ""}]


@pytest.mark.asyncio
async def test_generated_lecture_chain_is_locked_until_previous_completion(monkeypatch):
    db = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", db)
    db.collection("lectures").document("lec1").set({
        "curriculumId": "cur1", "order": 1, "content": "<p>One</p>",
    })
    await _project_lecture_to_learning(
        curriculum_id="cur1", lecture_id="lec2",
        outline_entry={"order": 2, "title": "Bài 2"}, spec={"subject": "Python"},
        author_id="gv1", lecture_text="<p>Two</p>", exercises=[], quiz=[],
        now="2026-07-19T00:00:00+00:00",
    )
    lessons = [
        {**(snap.to_dict() or {}), "id": snap.id}
        for snap in db.collection("lessons").stream()
    ]
    # Add the already-projected first lesson, matching the real sequential pipeline.
    lessons.append({"id": "lec1", "status": "published", "concept_tags": [],
                    "prerequisites": []})
    assert "lec2" not in unlocked_lesson_ids({}, lessons)
    assert "lec2" in unlocked_lesson_ids({"completed_lessons": ["lec1"]}, lessons)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ({"options": ["A", "B"], "correct_index": 0}, 0),
        ({"options": ["A", "B"], "correct_index": 1}, 1),
        ({"options": ["A", "B"], "correct": 1}, 1),
        ({"options": ["A", "B"], "correct": "B"}, 1),
        ({"options": ["1", "2", "3"], "correct_index": 1}, 1),
        ({"options": ["1", "2", "3"], "correct": 2}, 1),
        ({"options": [1, 2, 3], "correct": 2}, 1),
    ],
)
def test_answer_given_as_a_number_keeps_the_question(question, expected):
    """A position or a numeric value both lead to the right option."""
    public, key = _split_choice_questions(_normalise_quiz([{"prompt": "?", **question}]))
    assert len(public) == 1
    assert key[0]["correct"] == expected


@pytest.mark.parametrize("correct", [5, "-1", "khác", ""])
def test_answer_outside_the_options_drops_the_question(correct):
    """A question without a valid answer cannot be graded."""
    quiz = _normalise_quiz([{"prompt": "?", "options": ["A", "B"], "correct": correct}])
    assert _split_choice_questions(quiz) == ([], [])
