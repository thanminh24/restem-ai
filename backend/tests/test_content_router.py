"""Contract tests router Content Factory — DEMO_MODE + DemoFirestore (SPEC P1).

Phủ: phân quyền từng endpoint, state machine qua API, người duyệt ≠ người nộp
(kể cả admin), strip payload theo vai, checklist 5 mục, quy tắc 72h, unpublish.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso, plus_hours

client = TestClient(app)

CONTENT1 = {"Authorization": "Bearer demo:ct1:content1@example.com:content"}
REVIEWER1 = {"Authorization": "Bearer demo:rv1:reviewer1@example.com:reviewer"}
ADMIN = {"Authorization": "Bearer demo:qt1:admin@example.com:admin"}
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}

LESSON_ID = "les_vong_lap"


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    store.collection("lessons").document(LESSON_ID).set(
        {"course_id": "c1", "title_vi": "Vòng lặp", "concept_tags": ["vong_lap"],
         "status": "published", "created_at": now_iso()}
    )
    return store


def _seed_item(
    store,
    item_id: str,
    *,
    status: str = "draft",
    item_type: str = "quiz",
    created_by: str = "ct1",
    payload: dict | None = None,
) -> str:
    store.collection("content_items").document(item_id).set(
        {
            "lesson_id": LESSON_ID,
            "course_id": "c1",
            "type": item_type,
            "variant": {"difficulty": "chuan", "grade_voice": "6"},
            "skill": ["vong_lap"],
            "grade": "6",
            "curriculum_ref": "",
            "est_minutes": 10,
            "status": status,
            "origin": "ai_draft",
            "payload": payload
            or {
                "questions": [
                    {"idx": 0, "cau_hoi": "Câu 1?", "lua_chon": ["A", "B", "C", "D"],
                     "concept_tag": "vong_lap",
                     "distractor_tags": {"1": "nham", "2": "nham", "3": "nham"}}
                ]
            },
            "pipeline_timestamps": {"b5_generated_at": now_iso()},
            "created_by": created_by,
            "created_at": now_iso(),
            "updated_at": now_iso(),
        }
    )
    return item_id


PIPELINE_BODY = {
    "requirements": {
        "grade": "6",
        "subject": "Tin học",
        "muc_tieu_vi": "Hiểu vòng lặp",
        "duration_min": 45,
        "lesson_id": LESSON_ID,
    }
}


# ── Đăng ký route + auth ─────────────────────────────────────────────────────


def test_content_routes_registered():
    paths = {getattr(r, "path", "") for r in app.routes}
    for p in (
        "/api/v1/content/pipeline",
        "/api/v1/content/pipeline/{run_id}",
        "/api/v1/content/pipeline/{run_id}/advance",
        "/api/v1/content/courses",
        "/api/v1/content/items",
        "/api/v1/content/items/{item_id}",
        "/api/v1/content/items/{item_id}/unpublish",
        "/api/v1/content/review/submit",
        "/api/v1/content/review/queue",
        "/api/v1/content/review/{queue_id}/decision",
        "/api/v1/content/quiz/{item_id}/grade",
    ):
        assert p in paths, f"Thiếu route {p}"


def test_course_catalog_only_returns_published_courses(db):
    db.collection("courses").document("published-course").set({
        "title_vi": "Khóa đã duyệt", "mo_ta_vi": "Có thể học", "grade_min": 6,
        "grade_max": 9, "order": 2, "status": "published", "created_at": now_iso(),
    })
    db.collection("courses").document("draft-course").set({
        "title_vi": "Khóa nháp", "status": "draft", "created_at": now_iso(),
    })

    res = client.get("/api/v1/content/courses", headers=STUDENT)

    assert res.status_code == 200
    assert [course["id"] for course in res.json()["courses"]] == ["published-course"]


def test_pipeline_requires_auth(db):
    assert client.post("/api/v1/content/pipeline", json=PIPELINE_BODY).status_code == 401


# ── GET /lessons — node DAG, student/teacher chỉ thấy published ──────────────

# Đúng shape client parse (frontend/web/src/lib/content-dto.ts parseLesson)
LESSON_SCHEMA_KEYS = {
    "id", "course_id", "title_vi", "stage", "order", "kind",
    "concept_tags", "prerequisites", "est_minutes", "status",
}


def _seed_lesson(store, lesson_id: str, *, status: str = "published", order: int = 10) -> None:
    store.collection("lessons").document(lesson_id).set(
        {"course_id": "c1", "title_vi": f"Bài {lesson_id}", "stage": "A",
         "order": order, "kind": "lesson", "concept_tags": ["vong_lap"],
         "prerequisites": [], "est_minutes": 15, "status": status,
         "created_at": now_iso()}
    )


def test_lessons_requires_auth(db):
    assert client.get("/api/v1/content/lessons").status_code == 401


def test_lessons_student_teacher_see_only_published(db):
    _seed_lesson(db, "les_pub", status="published", order=20)
    _seed_lesson(db, "les_draft", status="draft", order=30)

    for headers in (STUDENT, TEACHER):
        res = client.get("/api/v1/content/lessons", headers=headers)
        assert res.status_code == 200
        ids = {l["id"] for l in res.json()["lessons"]}
        assert "les_draft" not in ids
        assert {"les_pub", LESSON_ID} <= ids  # LESSON_ID seed sẵn trong fixture db


def test_lessons_staff_see_all_statuses(db):
    _seed_lesson(db, "les_pub", status="published")
    _seed_lesson(db, "les_draft", status="draft")
    for headers in (CONTENT1, REVIEWER1, ADMIN):
        res = client.get("/api/v1/content/lessons", headers=headers)
        ids = {l["id"] for l in res.json()["lessons"]}
        assert {"les_pub", "les_draft"} <= ids


def test_lessons_response_matches_client_schema(db):
    """Shape phải khớp parser fail-closed của client: bọc {lessons: [...]},
    mỗi lesson đủ field schema, id/title_vi không rỗng."""
    res = client.get("/api/v1/content/lessons", headers=STUDENT)
    assert res.status_code == 200
    body = res.json()
    assert set(body.keys()) == {"lessons"}
    assert body["lessons"], "Fixture db seed sẵn 1 lesson published"
    for lesson in body["lessons"]:
        assert set(lesson.keys()) == LESSON_SCHEMA_KEYS
        assert lesson["id"]
        assert lesson["title_vi"]
        assert isinstance(lesson["concept_tags"], list)
        assert isinstance(lesson["prerequisites"], list)


def test_lessons_sorted_and_filtered_by_course(db):
    _seed_lesson(db, "les_b", order=30)
    _seed_lesson(db, "les_a", order=5)
    db.collection("lessons").document("les_khac_khoa").set(
        {"course_id": "c2", "title_vi": "Khóa khác", "stage": "A", "order": 1,
         "kind": "lesson", "concept_tags": [], "prerequisites": [],
         "est_minutes": 10, "status": "published"}
    )

    res = client.get("/api/v1/content/lessons?course_id=c1", headers=STUDENT)
    lessons = res.json()["lessons"]
    assert all(l["course_id"] == "c1" for l in lessons)
    assert {"les_a", "les_b", LESSON_ID} == {l["id"] for l in lessons}
    # Sắp theo order tăng dần (order thiếu → coi như 0, giống endpoint)
    orders = [l["order"] or 0 for l in lessons]
    assert orders == sorted(orders)


@pytest.mark.parametrize("headers", [STUDENT, TEACHER, REVIEWER1])
def test_pipeline_create_forbidden_roles(db, headers):
    res = client.post("/api/v1/content/pipeline", json=PIPELINE_BODY, headers=headers)
    assert res.status_code == 403


def test_pipeline_create_as_content(db):
    res = client.post("/api/v1/content/pipeline", json=PIPELINE_BODY, headers=CONTENT1)
    assert res.status_code == 201
    body = res.json()
    assert body["current_step"] == 1
    assert body["steps"]["s1"]["status"] == "done"

    # GET run — reviewer đọc được (nguồn đồng hồ D2), student thì không
    run_id = body["id"]
    assert client.get(f"/api/v1/content/pipeline/{run_id}", headers=REVIEWER1).status_code == 200
    assert client.get(f"/api/v1/content/pipeline/{run_id}", headers=STUDENT).status_code == 403
    listed = client.get("/api/v1/content/pipeline", headers=CONTENT1)
    assert listed.status_code == 200
    assert len(listed.json()["runs"]) == 1


# ── GET /items — strip payload theo vai ──────────────────────────────────────


def test_items_student_sees_only_published_and_stripped(db):
    _seed_item(db, "it_pub", status="published")
    _seed_item(db, "it_draft", status="draft")

    res = client.get("/api/v1/content/items", headers=STUDENT)
    assert res.status_code == 200
    items = res.json()["items"]
    assert [i["id"] for i in items] == ["it_pub"]
    # distractor_tags lộ đáp án gián tiếp — phải bị strip với học sinh
    assert "distractor_tags" not in str(items[0]["payload"])

    # Học sinh cố xin status=draft vẫn chỉ nhận published
    res2 = client.get("/api/v1/content/items?status=draft", headers=STUDENT)
    assert [i["id"] for i in res2.json()["items"]] == ["it_pub"]


def test_items_teacher_also_stripped(db):
    _seed_item(db, "it_pub", status="published")
    res = client.get("/api/v1/content/items", headers=TEACHER)
    assert "distractor_tags" not in str(res.json()["items"][0]["payload"])


def test_items_staff_sees_all_statuses_with_full_payload(db):
    _seed_item(db, "it_pub", status="published")
    _seed_item(db, "it_draft", status="draft")
    res = client.get("/api/v1/content/items", headers=CONTENT1)
    items = res.json()["items"]
    assert {i["id"] for i in items} == {"it_pub", "it_draft"}
    assert "distractor_tags" in str(items[0]["payload"])

    only_draft = client.get("/api/v1/content/items?status=draft", headers=REVIEWER1)
    assert [i["id"] for i in only_draft.json()["items"]] == ["it_draft"]


# ── PATCH /items ─────────────────────────────────────────────────────────────


def test_patch_item_draft_ok(db):
    _seed_item(db, "it1", status="draft")
    res = client.patch(
        "/api/v1/content/items/it1",
        json={"payload": {"questions": [{"idx": 0, "cau_hoi": "Sửa lại?", "lua_chon": ["A", "B"]}]}},
        headers=CONTENT1,
    )
    assert res.status_code == 200
    saved = db.collection("content_items").document("it1").get().to_dict()
    assert saved["payload"]["questions"][0]["cau_hoi"] == "Sửa lại?"


def test_patch_item_non_draft_409(db):
    _seed_item(db, "it1", status="in_review")
    res = client.patch(
        "/api/v1/content/items/it1", json={"est_minutes": 20}, headers=CONTENT1
    )
    assert res.status_code == 409


def test_patch_item_payload_with_answer_field_422(db):
    _seed_item(db, "it1", status="draft")
    res = client.patch(
        "/api/v1/content/items/it1",
        json={"payload": {"questions": [{"idx": 0, "dap_an_dung": 2}]}},
        headers=CONTENT1,
    )
    assert res.status_code == 422


def test_patch_item_forbidden_for_student(db):
    _seed_item(db, "it1", status="draft")
    res = client.patch(
        "/api/v1/content/items/it1", json={"est_minutes": 20}, headers=STUDENT
    )
    assert res.status_code == 403


# ── Review submit ⑦ ─────────────────────────────────────────────────────────


def test_review_submit_moves_items_to_in_review(db):
    _seed_item(db, "it1", status="draft")
    _seed_item(db, "it2", status="draft")
    res = client.post(
        "/api/v1/content/review/submit",
        json={"item_ids": ["it1", "it2"]},
        headers=CONTENT1,
    )
    assert res.status_code == 201
    entry = res.json()
    assert entry["status"] == "pending"
    assert entry["submitted_by"] == "ct1"
    assert entry["deadline_at"] == plus_hours(entry["submitted_at"], 72)

    for item_id in ("it1", "it2"):
        saved = db.collection("content_items").document(item_id).get().to_dict()
        assert saved["status"] == "in_review"
        assert saved["pipeline_timestamps"]["b7_submitted_at"]


def test_review_submit_non_draft_409(db):
    _seed_item(db, "it1", status="published")
    res = client.post(
        "/api/v1/content/review/submit", json={"item_ids": ["it1"]}, headers=CONTENT1
    )
    assert res.status_code == 409


def test_review_submit_forbidden_for_student(db):
    _seed_item(db, "it1", status="draft")
    res = client.post(
        "/api/v1/content/review/submit", json={"item_ids": ["it1"]}, headers=STUDENT
    )
    assert res.status_code == 403


# ── Review queue + quyết định ⑧ ─────────────────────────────────────────────

FULL_CHECKLIST = {
    "dung_kien_thuc": True,
    "phu_hop_tuoi": True,
    "tieng_viet_tu_nhien": True,
    "dung_dinh_dang": True,
    "an_toan": True,
}


def _submit(db, item_ids, headers=CONTENT1):
    for item_id in item_ids:
        _seed_item(db, item_id, status="draft")
    res = client.post(
        "/api/v1/content/review/submit", json={"item_ids": item_ids}, headers=headers
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_review_queue_reviewer_only_with_overdue_flag(db):
    _submit(db, ["it1"])
    # Mục quá hạn: deadline trong quá khứ
    db.collection("review_queue").document("q_old").set(
        {"item_ids": ["itx"], "lesson_id": LESSON_ID, "submitted_by": "ct1",
         "submitted_at": "2026-07-10T00:00:00+00:00", "status": "pending",
         "deadline_at": "2026-07-13T00:00:00+00:00"}
    )
    assert client.get("/api/v1/content/review/queue", headers=CONTENT1).status_code == 403
    res = client.get("/api/v1/content/review/queue", headers=REVIEWER1)
    assert res.status_code == 200
    overdue = [e for e in res.json()["queue"] if e["qua_han"]]
    assert len(res.json()["queue"]) == 2
    assert len(overdue) == 1


def test_review_approve_publishes_items_with_b8(db):
    queue_id = _submit(db, ["it1"])
    res = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={"decision": "approve", "checklist": FULL_CHECKLIST, "reason_vi": ""},
        headers=REVIEWER1,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "approved"
    saved = db.collection("content_items").document("it1").get().to_dict()
    assert saved["status"] == "published"
    assert saved["pipeline_timestamps"]["b8_published_at"]

    # Quyết định lần 2 → 409
    res2 = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={"decision": "approve", "checklist": FULL_CHECKLIST, "reason_vi": ""},
        headers=REVIEWER1,
    )
    assert res2.status_code == 409


def test_review_approve_requires_full_checklist(db):
    queue_id = _submit(db, ["it1"])
    res = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={
            "decision": "approve",
            "checklist": {**FULL_CHECKLIST, "an_toan": False},
            "reason_vi": "",
        },
        headers=REVIEWER1,
    )
    assert res.status_code == 422
    saved = db.collection("content_items").document("it1").get().to_dict()
    assert saved["status"] == "in_review"  # không đổi


def test_review_returned_requires_reason_and_returns_items_to_draft(db):
    queue_id = _submit(db, ["it1"])
    no_reason = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={"decision": "returned", "checklist": FULL_CHECKLIST, "reason_vi": "  "},
        headers=REVIEWER1,
    )
    assert no_reason.status_code == 422

    res = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={
            "decision": "returned",
            "checklist": {**FULL_CHECKLIST, "tieng_viet_tu_nhien": False},
            "reason_vi": "Giọng dịch máy, nhờ đội sửa lại phần mở bài",
        },
        headers=REVIEWER1,
    )
    assert res.status_code == 200
    assert res.json()["status"] == "returned"
    assert res.json()["decision_reason_vi"].startswith("Giọng dịch máy")
    saved = db.collection("content_items").document("it1").get().to_dict()
    assert saved["status"] == "draft"


def test_reviewer_cannot_review_own_submission_even_admin(db):
    """Người duyệt ≠ người nộp — admin nộp rồi tự duyệt phải bị 403."""
    for item_id in ("it_admin",):
        _seed_item(db, item_id, status="draft", created_by="qt1")
    res = client.post(
        "/api/v1/content/review/submit", json={"item_ids": ["it_admin"]}, headers=ADMIN
    )
    queue_id = res.json()["id"]
    decide = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={"decision": "approve", "checklist": FULL_CHECKLIST, "reason_vi": ""},
        headers=ADMIN,
    )
    assert decide.status_code == 403
    # Reviewer khác duyệt được bình thường
    ok = client.post(
        f"/api/v1/content/review/{queue_id}/decision",
        json={"decision": "approve", "checklist": FULL_CHECKLIST, "reason_vi": ""},
        headers=REVIEWER1,
    )
    assert ok.status_code == 200


def test_review_decision_unknown_queue_404(db):
    res = client.post(
        "/api/v1/content/review/khong_ton_tai/decision",
        json={"decision": "approve", "checklist": FULL_CHECKLIST, "reason_vi": ""},
        headers=REVIEWER1,
    )
    assert res.status_code == 404


# ── Unpublish (gỡ khẩn) ─────────────────────────────────────────────────────


def test_unpublish_admin_only(db):
    _seed_item(db, "it1", status="published")
    forbidden = client.post(
        "/api/v1/content/items/it1/unpublish",
        json={"reason_vi": "Sai kiến thức"},
        headers=CONTENT1,
    )
    assert forbidden.status_code == 403

    res = client.post(
        "/api/v1/content/items/it1/unpublish",
        json={"reason_vi": "Sai kiến thức"},
        headers=ADMIN,
    )
    assert res.status_code == 200
    saved = db.collection("content_items").document("it1").get().to_dict()
    assert saved["status"] == "draft"
    # Audit ghi vào review_queue
    audits = [d.to_dict() for d in db.collection("review_queue").stream()]
    assert any(a["status"] == "returned" and "Sai kiến thức" in a["decision_reason_vi"] for a in audits)


def test_unpublish_draft_item_409(db):
    _seed_item(db, "it1", status="draft")
    res = client.post("/api/v1/content/items/it1/unpublish", json={}, headers=ADMIN)
    assert res.status_code == 409
