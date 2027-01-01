"""Curriculum queue + teacher outline-edit (HITL) tests.

Covers the two behaviours the demo depends on:
  1. Jobs run strictly one at a time, so N teachers hitting generate together
     cannot fan out N*4 concurrent Gemini calls and burn the key pool.
  2. The teacher can edit the AI outline draft, and lecture generation then
     runs off the *edited* outline rather than the original.
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.curriculum_core import queue as queue_mod
from backend.curriculum_core import pipeline as pipeline_mod
from backend.curriculum_core.firestore_ops import get_curriculum, save_curriculum
from backend.curriculum_core.queue import (
    JOB_OUTLINE,
    CurriculumJob,
    CurriculumQueue,
)
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore

client = TestClient(app)

TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
TEACHER2 = {"Authorization": "Bearer demo:gv2:gv2@example.com:teacher"}
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    queue_mod.reset_queue()
    yield store
    queue_mod.reset_queue()


def _job(curriculum_id: str) -> CurriculumJob:
    return CurriculumJob(
        kind=JOB_OUTLINE,
        curriculum_id=curriculum_id,
        spec={"lecture_count": 2},
        provider=object(),
        author_id="gv1",
    )


# ── Sequencing ─────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_jobs_run_one_at_a_time(db):
    """Two jobs enqueued together must not overlap in execution."""
    concurrent = 0
    peak = 0
    order: list[str] = []

    async def runner(job):
        nonlocal concurrent, peak
        concurrent += 1
        peak = max(peak, concurrent)
        await asyncio.sleep(0.05)   # window where overlap would show up
        order.append(job.curriculum_id)
        concurrent -= 1

    q = CurriculumQueue()
    q.start(runner)
    await q.enqueue(_job("c1"))
    await q.enqueue(_job("c2"))
    await q.enqueue(_job("c3"))

    for _ in range(100):
        if len(order) == 3:
            break
        await asyncio.sleep(0.01)
    await q.stop()

    assert peak == 1, f"jobs overlapped (peak concurrency {peak})"
    assert order == ["c1", "c2", "c3"], "queue did not preserve FIFO order"


@pytest.mark.asyncio
async def test_failing_job_does_not_kill_worker(db):
    """A job that raises must be marked failed and the queue must keep draining."""
    done: list[str] = []

    async def runner(job):
        if job.curriculum_id == "bad":
            raise RuntimeError("gemini exploded")
        done.append(job.curriculum_id)

    await save_curriculum("bad", {"status": "queued"})

    q = CurriculumQueue()
    q.start(runner)
    await q.enqueue(_job("bad"))
    await q.enqueue(_job("good"))

    for _ in range(100):
        if done:
            break
        await asyncio.sleep(0.01)
    await q.stop()

    assert done == ["good"], "worker died on the failing job"
    doc = await get_curriculum("bad")
    assert doc["status"] == "failed"
    assert "gemini exploded" in doc.get("error", "")


@pytest.mark.asyncio
async def test_enqueue_marks_status_queued_with_position(db):
    async def runner(job):
        await asyncio.sleep(0.2)

    q = CurriculumQueue()
    q.start(runner)
    await q.enqueue(_job("first"))
    await q.enqueue(_job("second"))

    doc = await get_curriculum("second")
    assert doc["status"] == "queued"
    assert doc["queuePosition"] == 2
    await q.stop()


# ── HITL: teacher edits the draft outline ─────────────────────────────────

def _seed_draft(db, curriculum_id="cur1", author="gv1", status="draft"):
    db.collection("curricula").document(curriculum_id).set({
        "authorId": author,
        "track": "stem",
        "subject": "Vật lý 10",
        "status": status,
        "lectureCount": 2,
        "outline": [
            {"order": 1, "title": "AI draft 1", "objectives": ["a"]},
            {"order": 2, "title": "AI draft 2", "objectives": ["b"]},
        ],
    })
    return curriculum_id


@pytest.mark.asyncio
async def test_partial_lecture_generation_is_failed_not_approved(db, monkeypatch):
    """One missing promised lecture must keep the curriculum out of approved."""
    cid = _seed_draft(db, status="approved")

    async def fake_generate(_cid, entry, _spec, _provider, _author, *, lecture_id=None):
        if entry["order"] == 2:
            raise RuntimeError("provider exhausted")
        db.collection("lectures").document("lecture-1").set({
            "curriculumId": cid, "order": 1, "content": "Nội dung hợp lệ",
        })
        return "lecture-1"

    monkeypatch.setattr(pipeline_mod, "_generate_single_lecture", fake_generate)

    await pipeline_mod.generate_all_lectures(cid, {}, object(), "gv1")

    stored = db.collection("curricula").document(cid).get().to_dict()
    assert stored["status"] == "failed"
    assert stored["lecturesGenerated"] == 1
    assert stored["failedLectureOrders"] == [2]
    assert "1/2" in stored["error"]


def test_teacher_can_edit_draft_outline(db):
    cid = _seed_draft(db)
    resp = client.patch(
        f"/api/v1/curriculum/{cid}/outline",
        headers=TEACHER,
        json={"outline": [
            {"order": 1, "title": "Giáo viên sửa", "objectives": ["x", "y"]},
            {"order": 2, "title": "Bài mới", "objectives": []},
            {"order": 3, "title": "Bài thêm", "objectives": ["z"]},
        ]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["lecture_count"] == 3
    assert body["outline"][0]["title"] == "Giáo viên sửa"

    stored = db.collection("curricula").document(cid).get().to_dict()
    assert stored["outline"][0]["title"] == "Giáo viên sửa"
    assert stored["lectureCount"] == 3


def test_outline_edit_renumbers_orders_sequentially(db):
    """Deleting a middle entry must not leave an order gap."""
    cid = _seed_draft(db)
    resp = client.patch(
        f"/api/v1/curriculum/{cid}/outline",
        headers=TEACHER,
        json={"outline": [
            {"order": 1, "title": "A", "objectives": []},
            {"order": 7, "title": "B", "objectives": []},
        ]},
    )
    assert resp.status_code == 200
    assert [e["order"] for e in resp.json()["outline"]] == [1, 2]


def test_outline_edit_blocked_once_generating(db):
    """Lectures are generated from the outline — it must freeze once running."""
    cid = _seed_draft(db, status="generating")
    resp = client.patch(
        f"/api/v1/curriculum/{cid}/outline",
        headers=TEACHER,
        json={"outline": [{"order": 1, "title": "late edit", "objectives": []}]},
    )
    assert resp.status_code == 409
    assert "draft" in resp.json()["detail"]


def test_outline_edit_denied_for_other_teacher(db):
    cid = _seed_draft(db, author="gv1")
    resp = client.patch(
        f"/api/v1/curriculum/{cid}/outline",
        headers=TEACHER2,
        json={"outline": [{"order": 1, "title": "hijack", "objectives": []}]},
    )
    assert resp.status_code == 403


def test_outline_edit_rejects_empty_outline(db):
    cid = _seed_draft(db)
    resp = client.patch(
        f"/api/v1/curriculum/{cid}/outline", headers=TEACHER, json={"outline": []}
    )
    assert resp.status_code == 422


# ── Approval gate ─────────────────────────────────────────────────────────

def test_double_approve_rejected(db):
    """Approve fires lecture generation — a double-click must not run it twice."""
    cid = _seed_draft(db, status="draft")
    first = client.patch(f"/api/v1/curriculum/{cid}/status", headers=TEACHER,
                         json={"status": "approved"})
    second = client.patch(f"/api/v1/curriculum/{cid}/status", headers=TEACHER,
                          json={"status": "approved"})
    assert first.status_code == 200
    assert second.status_code == 409, "second approve must not re-enqueue generation"


def test_approve_blocked_while_outline_still_generating(db):
    """Approving before the outline exists would generate zero lectures."""
    cid = _seed_draft(db, status="queued")
    resp = client.patch(f"/api/v1/curriculum/{cid}/status", headers=TEACHER,
                        json={"status": "approved"})
    assert resp.status_code == 409


def test_failed_curriculum_exposes_reason(db):
    """'failed' with no reason gives the teacher nothing to act on."""
    db.collection("curricula").document("c9").set({
        "authorId": "gv1", "track": "stem", "subject": "X", "status": "failed",
        "error": "Gemini không phản hồi", "outline": [], "lectureCount": 0,
    })
    body = client.get("/api/v1/curriculum/c9", headers=TEACHER).json()
    assert body["error"] == "Gemini không phản hồi"


def test_queued_curriculum_exposes_position(db):
    db.collection("curricula").document("c8").set({
        "authorId": "gv1", "track": "stem", "subject": "X", "status": "queued",
        "queuePosition": 3, "outline": [], "lectureCount": 0,
    })
    body = client.get("/api/v1/curriculum/c8", headers=TEACHER).json()
    assert body["queue_position"] == 3


def test_quiz_correct_index_zero_survives_normalisation(db):
    """correct_index 0 is option A, not a missing answer."""
    from backend.curriculum_core.pipeline import _normalise_quiz
    out = _normalise_quiz([
        {"id": "q1", "prompt": "?", "options": ["A", "B"], "correct_index": 0},
    ])
    assert out[0]["correct"] == "0", "option A was discarded as falsy"


# ── Track wrapper endpoints ───────────────────────────────────────────────
# These wrap the core generate handler by calling it directly, so a signature
# change in the core breaks them without any test in the core suite noticing.

@pytest.mark.parametrize("path", [
    "/api/v1/curriculum/stem/generate",
    "/api/v1/curriculum/code/generate",
])
def test_track_wrapper_generate_still_works(db, monkeypatch, path):
    monkeypatch.setattr(
        queue_mod.CurriculumQueue, "enqueue",
        lambda self, job: asyncio.sleep(0, result=1),
    )
    resp = client.post(path, headers=TEACHER, json={
        "subject": "Vật lý 10", "lecture_count": 2, "difficulty": "medium"})
    assert resp.status_code == 202, resp.text
    assert resp.json()["status"] == "queued"


@pytest.mark.parametrize("path", [
    "/api/v1/curriculum/generate",
    "/api/v1/curriculum/stem/generate",
    "/api/v1/curriculum/code/generate",
])
def test_student_cannot_trigger_curriculum_generation(db, path):
    resp = client.post(path, headers=STUDENT, json={
        "track": "stem", "subject": "Vật lý", "lecture_count": 1,
        "difficulty": "easy",
    })
    assert resp.status_code == 403


# ── Regenerate guards ─────────────────────────────────────────────────────

def test_regenerate_blocked_before_lectures_exist(db):
    """Regen on a draft would return a lecture_id that never gets created."""
    cid = _seed_draft(db, status="draft")
    resp = client.post(
        f"/api/v1/curriculum/{cid}/regenerate/1", headers=TEACHER, json={})
    assert resp.status_code == 409


def test_regenerate_unknown_order_404(db):
    cid = _seed_draft(db, status="approved")
    resp = client.post(
        f"/api/v1/curriculum/{cid}/regenerate/99", headers=TEACHER, json={})
    assert resp.status_code == 404


def test_regenerate_retry_clears_old_error_and_detail_exposes_new_error(db, monkeypatch):
    cid = _seed_draft(db, status="approved")
    db.collection("curricula").document(cid).set({"lastError": "old failure"}, merge=True)
    db.collection("lectures").document("lec1").set({
        "curriculumId": cid, "order": 1, "title": "Bài 1", "content": "x",
    })
    monkeypatch.setattr(
        queue_mod.CurriculumQueue, "enqueue",
        lambda self, job: asyncio.sleep(0, result=1),
    )

    resp = client.post(
        f"/api/v1/curriculum/{cid}/regenerate/1", headers=TEACHER, json={})
    assert resp.status_code == 202, resp.text
    assert db.collection("curricula").document(cid).get().to_dict()["lastError"] is None

    db.collection("curricula").document(cid).set({"lastError": "fresh failure"}, merge=True)
    detail = client.get(f"/api/v1/curriculum/{cid}", headers=TEACHER)
    assert detail.status_code == 200
    assert detail.json()["last_error"] == "fresh failure"


@pytest.mark.asyncio
async def test_regenerate_failure_does_not_fail_whole_curriculum(db):
    """A failed single-lecture regen must not reopen outline editing."""
    await save_curriculum("cur1", {"status": "approved"})

    async def runner(job):
        raise RuntimeError("regen boom")

    q = CurriculumQueue()
    q.start(runner)
    await q.enqueue(CurriculumJob(
        kind=queue_mod.JOB_REGENERATE, curriculum_id="cur1",
        spec={}, provider=object(), author_id="gv1", lecture_order=1))

    for _ in range(100):
        doc = await get_curriculum("cur1")
        if doc.get("lastError"):
            break
        await asyncio.sleep(0.01)
    await q.stop()

    assert doc["status"] == "approved", "regen failure clobbered curriculum status"
    assert "regen boom" in doc["lastError"]


class _GenerationGuardProvider:
    """Small prompt provider for failure-before-write regression tests."""

    def build_lecture_prompt(self, *_): return "lecture"
    def build_slide_prompt(self, *_): return "slides"
    def build_exercise_prompt(self, *_): return "exercises"
    def build_quiz_prompt(self, *_): return "quiz"
    def build_script_prompt(self, *_): return "script"
    def build_script_summary_prompt(self, *_): return "summary"
    def build_infographic_prompt(self, *_): return "infographic"


@pytest.mark.asyncio
async def test_regeneration_never_overwrites_lecture_when_body_is_unavailable(monkeypatch):
    """An exhausted Gemini pool must fail before touching the saved lecture."""
    from backend.curriculum_core import pipeline

    async def unavailable(_prompt):
        return None

    async def unexpected_save(*_args, **_kwargs):
        raise AssertionError("empty generation attempted to overwrite a lecture")

    monkeypatch.setattr(pipeline, "_gemini", unavailable)
    monkeypatch.setattr(pipeline, "save_lecture", unexpected_save)

    with pytest.raises(RuntimeError, match="không phản hồi nội dung"):
        await pipeline._generate_single_lecture(
            "cur1", {"order": 1, "title": "Bài cũ"}, {},
            _GenerationGuardProvider(), "gv1", lecture_id="lec1",
        )


@pytest.mark.asyncio
async def test_regeneration_never_overwrites_lecture_with_partial_outputs(monkeypatch):
    """A body without the promised structured quiz is not a successful regen."""
    from backend.curriculum_core import pipeline

    responses = {
        "lecture": "<p>Nội dung mới</p>",
        "slides": '[{"title":"Slide","body":"Nội dung"}]',
        "exercises": '[{"prompt":"Câu hỏi","answer_key":"Đáp án"}]',
        "quiz": None,
        "script": "Kịch bản",
        "summary": "Tóm tắt",
        "infographic": "Infographic",
    }

    async def generate(prompt):
        return responses[prompt]

    async def unexpected_save(*_args, **_kwargs):
        raise AssertionError("partial generation attempted to overwrite a lecture")

    monkeypatch.setattr(pipeline, "_gemini", generate)
    monkeypatch.setattr(pipeline, "save_lecture", unexpected_save)

    with pytest.raises(RuntimeError, match="quiz"):
        await pipeline._generate_single_lecture(
            "cur1", {"order": 1, "title": "Bài cũ"}, {},
            _GenerationGuardProvider(), "gv1", lecture_id="lec1",
        )


def test_outline_edit_unknown_curriculum_404(db):
    resp = client.patch(
        "/api/v1/curriculum/nope/outline",
        headers=TEACHER,
        json={"outline": [{"order": 1, "title": "x", "objectives": []}]},
    )
    assert resp.status_code == 404
