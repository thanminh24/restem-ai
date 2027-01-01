"""Focused tests for progress mark-complete + rollup schemas."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.progress.schemas import ProgressCreateRequest, ProgressRollupResponse
from backend.progress import service as progress_service
from backend.shared.demo_firestore import DemoFirestore


client = TestClient(app)


def test_progress_routes_registered():
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/progress" in paths
    assert "/api/v1/progress/{curriculum_id}" in paths


def test_progress_create_requires_auth():
    res = client.post(
        "/api/v1/progress",
        json={"lecture_id": "lec_1", "curriculum_id": "curr_1", "quiz_score": 90},
    )
    assert res.status_code in (401, 422)


def test_progress_create_schema():
    body = ProgressCreateRequest(lecture_id="lec_1", curriculum_id="curr_1", quiz_score=88)
    assert body.quiz_score == 88


def test_progress_rollup_shape():
    model = ProgressRollupResponse(
        curriculum_id="curr_1",
        total_lectures=5,
        completed_lectures=2,
        completion_pct=40.0,
        completed=[],
    )
    assert model.completion_pct == 40.0


def test_progress_rollup_counts_published_lessons_not_legacy_lectures(monkeypatch):
    """The writable completion contract is lessons.course_id, so totals must match it."""
    import asyncio

    db = DemoFirestore(seed={})
    monkeypatch.setattr(progress_service, "_db", lambda: db)
    for lesson_id, status in (("lesson-1", "published"), ("lesson-2", "published"),
                              ("lesson-draft", "draft")):
        db.collection("lessons").document(lesson_id).set({
            "course_id": "course-1", "status": status,
        })
    # A legacy pipeline row must not be double-counted.
    db.collection("lectures").document("legacy-1").set({
        "curriculumId": "course-1",
    })
    db.collection("progress").document("progress-1").set({
        "userId": "u1", "curriculumId": "course-1", "lectureId": "lesson-1",
        "completedAt": "2026-07-19T00:00:00+00:00", "quizScore": 80,
    })

    result = asyncio.run(progress_service.get_progress_rollup("u1", "course-1"))

    assert result["total_lectures"] == 2
    assert result["completed_lectures"] == 1
    assert result["completion_pct"] == 50.0


async def _fake_create(**kwargs):
    return {
        "progress_id": "prog_test",
        "lecture_id": kwargs["lecture_id"],
        "curriculum_id": kwargs["curriculum_id"],
        "completed_at": "2026-07-17T00:00:00+00:00",
        "already_complete": False,
    }


async def _fake_rollup(user_id, curriculum_id):
    return {
        "curriculum_id": curriculum_id,
        "total_lectures": 4,
        "completed_lectures": 1,
        "completion_pct": 25.0,
        "completed": [
            {
                "lecture_id": "lec_1",
                "completed_at": "2026-07-17T00:00:00+00:00",
                "quiz_score": 90,
            }
        ],
    }


def test_progress_endpoints_with_injected_auth(monkeypatch):
    from backend.shared.auth import CurrentUser, get_current_user

    async def _user():
        # Interface mới (P0): CurrentUser mang `role`, is_admin là property dẫn xuất.
        return CurrentUser(uid="u1", email="u1@example.com", role="student")

    app.dependency_overrides[get_current_user] = _user
    monkeypatch.setattr(progress_service, "create_progress", _fake_create)
    monkeypatch.setattr(progress_service, "get_progress_rollup", _fake_rollup)

    # Patch where router imported the symbols
    import backend.progress.router as router_mod

    monkeypatch.setattr(router_mod, "create_progress", _fake_create)
    monkeypatch.setattr(router_mod, "get_progress_rollup", _fake_rollup)

    try:
        post = client.post(
            "/api/v1/progress",
            json={"lecture_id": "lec_1", "curriculum_id": "curr_1", "quiz_score": 90},
            headers={"Authorization": "Bearer fake"},
        )
        assert post.status_code == 201
        assert post.json()["progress_id"] == "prog_test"

        get = client.get(
            "/api/v1/progress/curr_1",
            headers={"Authorization": "Bearer fake"},
        )
        assert get.status_code == 200
        body = get.json()
        assert body["completed_lectures"] == 1
        assert body["completion_pct"] == 25.0
    finally:
        app.dependency_overrides.clear()


# ── Fail-fast (P0): lỗi ghi Firestore → HTTP 503, KHÔNG còn persisted:false ──


class _EmptyQuery:
    """Query giả — luôn trả 0 document (lookup thành công, không trùng)."""

    def where(self, *args, **kwargs):
        return self

    def limit(self, n):
        return self

    def stream(self):
        return iter(())


class _BrokenDoc:
    def set(self, data, merge=False):
        raise RuntimeError("simulated Firestore outage")


class _WriteBrokenCollection(_EmptyQuery):
    def document(self, doc_id):
        return _BrokenDoc()


class _WriteBrokenDb:
    """DB giả: đọc/query OK nhưng mọi write nổ — mô phỏng mất kết nối khi ghi."""

    def collection(self, name):
        return _WriteBrokenCollection()


def test_create_progress_write_failure_raises_503(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    monkeypatch.setattr(progress_service, "_db", lambda: _WriteBrokenDb())

    async def _authorized(*args, **kwargs):
        return {}

    monkeypatch.setattr(progress_service, "_authorize_progress_target", _authorized)

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            progress_service.create_progress(
                user_id="u1",
                lecture_id="lec_1",
                curriculum_id="curr_1",
                quiz_score=90,
            )
        )
    assert excinfo.value.status_code == 503


def test_rollup_read_failure_raises_503(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    def _broken_db():
        raise RuntimeError("simulated Firestore outage")

    monkeypatch.setattr(progress_service, "_db", _broken_db)

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(progress_service.get_progress_rollup("u1", "curr_1"))
    assert excinfo.value.status_code == 503


class _OkDoc:
    def __init__(self, store):
        self._store = store

    def set(self, data, merge=False):
        self._store.append(data)


class _OkCollection(_EmptyQuery):
    def __init__(self, store):
        self._store = store

    def document(self, doc_id):
        return _OkDoc(self._store)


class _OkDb:
    def __init__(self):
        self.writes = []

    def collection(self, name):
        return _OkCollection(self.writes)


def test_create_progress_success_has_no_persisted_field(monkeypatch):
    """Mô hình `persisted` đã bị xóa — thành công là ghi thật, không cần cờ."""
    import asyncio

    db = _OkDb()
    monkeypatch.setattr(progress_service, "_db", lambda: db)

    async def _authorized(*args, **kwargs):
        return {}

    async def _persisted(*args, **kwargs):
        return None

    monkeypatch.setattr(progress_service, "_authorize_progress_target", _authorized)
    monkeypatch.setattr(progress_service, "_persist_completed_lesson", _persisted)

    result = asyncio.run(
        progress_service.create_progress(
            user_id="u1", lecture_id="lec_1", curriculum_id="curr_1", quiz_score=88
        )
    )
    assert "persisted" not in result
    assert result["already_complete"] is False
    assert len(db.writes) == 1
    assert db.writes[0]["quizScore"] == 88


def test_progress_rejects_locked_lesson_and_grants_completion_from_valid_target(monkeypatch):
    import asyncio
    from fastapi import HTTPException

    db = DemoFirestore(seed={})
    monkeypatch.setattr(progress_service, "_db", lambda: db)
    db.collection("lessons").document("lesson-1").set({
        "course_id": "course-1", "status": "published", "concept_tags": [],
        "prerequisites": [],
    })
    db.collection("lessons").document("lesson-2").set({
        "course_id": "course-1", "status": "published", "concept_tags": [],
        "prerequisites": ["lesson-1"],
    })

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(progress_service.create_progress(
            user_id="u1", lecture_id="lesson-2", curriculum_id="course-1",
            quiz_score=None,
        ))
    assert excinfo.value.status_code == 409

    asyncio.run(progress_service.create_progress(
        user_id="u1", lecture_id="lesson-1", curriculum_id="course-1", quiz_score=None,
    ))
    profile = db.collection("learner_profiles").document("u1").get().to_dict()
    assert profile["completed_lessons"] == ["lesson-1"]

    asyncio.run(progress_service.create_progress(
        user_id="u1", lecture_id="lesson-2", curriculum_id="course-1", quiz_score=None,
    ))
    profile = db.collection("learner_profiles").document("u1").get().to_dict()
    assert profile["completed_lessons"] == ["lesson-1", "lesson-2"]


def test_progress_retry_repairs_profile_after_partial_write(monkeypatch):
    import asyncio
    from fastapi import HTTPException

    db = DemoFirestore(seed={})
    monkeypatch.setattr(progress_service, "_db", lambda: db)
    db.collection("lessons").document("lesson-1").set({
        "course_id": "course-1", "status": "published", "concept_tags": [],
        "prerequisites": [],
    })
    persist = progress_service._persist_completed_lesson
    calls = 0

    async def flaky_persist(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise HTTPException(status_code=503, detail="profile unavailable")
        return await persist(*args, **kwargs)

    monkeypatch.setattr(progress_service, "_persist_completed_lesson", flaky_persist)
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(progress_service.create_progress(
            user_id="u1", lecture_id="lesson-1", curriculum_id="course-1",
            quiz_score=None,
        ))
    assert excinfo.value.status_code == 503
    assert len(list(db.collection("progress").stream())) == 1

    repaired = asyncio.run(progress_service.create_progress(
        user_id="u1", lecture_id="lesson-1", curriculum_id="course-1", quiz_score=None,
    ))
    assert repaired["already_complete"] is True
    profile = db.collection("learner_profiles").document("u1").get().to_dict()
    assert profile["completed_lessons"] == ["lesson-1"]
