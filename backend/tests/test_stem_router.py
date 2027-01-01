"""Contract tests router /api/v1/stem — DEMO_MODE + DemoFirestore (spec P5).

Phủ: đăng ký route + phân quyền; projects/match 50/30/20 + content_gap + log;
detect xóa ảnh tmp; nộp bài blur→XP idempotent→khen NGAY→vision nền; student
KHÔNG thấy vision khi pending; teacher thấy pending; approve→feed+em thấy;
media/stem chính chủ/teacher/admin.
"""
from __future__ import annotations

import io

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import backend.shared.firestore_client as fsc
from backend.detection.schemas import DetectResponse
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso
from backend.stem import faces
from backend.stem import service as stem_service
from backend.stem.paths import stem_media_dir, stem_tmp_dir

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
ADMIN = {"Authorization": "Bearer demo:qt1:admin@example.com:admin"}


def _png_bytes(color=(120, 180, 90), size=100) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (size, size), color).save(buf, "PNG")
    return buf.getvalue()


async def _fake_vision(image_path, *, project_title=""):
    return "NHAN_XET_TEST"


@pytest.fixture()
def db(monkeypatch, tmp_path):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    # Gemini Vision (nền) → nhận xét cố định để kiểm luồng chờ duyệt.
    monkeypatch.setattr(stem_service, "generate_vision_feedback", _fake_vision)

    store.collection("lessons").document("les_vl").set({
        "course_id": "c1", "title_vi": "Vòng lặp", "order": 10, "kind": "lesson",
        "concept_tags": ["vong_lap", "dieu_kien"], "prerequisites": [],
        "status": "published", "created_at": now_iso(),
    })
    store.collection("lessons").document("les_gap").set({
        "course_id": "c1", "title_vi": "Chuỗi ký tự", "order": 20, "kind": "lesson",
        "concept_tags": ["chuoi_ky_tu"], "prerequisites": [],
        "status": "published", "created_at": now_iso(),
    })
    store.collection("learner_profiles").document("hs1").set({
        "display_name": "Bé An", "grade": 8, "xp_total": 0,
        "updated_at": now_iso(),
    })
    store.collection("content_items").document("praise1").set({
        "type": "praise_template", "status": "published", "context": "stem",
        "payload": {"text_vi": "KHEN_TEST"},
    })
    return store


def _submit(headers=STUDENT, project_id="den-ngu-chai", lesson_id="les_vl", color=(10, 20, 30)):
    return client.post(
        "/api/v1/stem/submissions",
        files={"file": ("p.png", _png_bytes(color), "image/png")},
        data={"project_id": project_id, "lesson_id": lesson_id},
        headers=headers,
    )


# ── Đăng ký route ────────────────────────────────────────────────────────────


def test_stem_routes_registered():
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/api/v1/stem/detect" in paths
    assert "/api/v1/stem/projects/match" in paths
    assert "/api/v1/stem/projects/{project_id}" in paths
    assert "/api/v1/stem/submissions" in paths
    assert "/api/v1/stem/submissions/mine" in paths
    assert "/api/v1/stem/submissions/pending" in paths
    assert "/api/v1/stem/feed" in paths
    assert "/api/v1/media/stem/{filename}" in paths


# ── projects/match ───────────────────────────────────────────────────────────


def test_projects_match_on_topic(db):
    r = client.post(
        "/api/v1/stem/projects/match",
        json={"materials": [{"key": "plastic_bottle", "count": 1}], "lesson_id": "les_vl"},
        headers=STUDENT,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content_gap"] is False
    assert body["lesson_tags"] == ["vong_lap", "dieu_kien"]
    assert body["results"], "phải có dự án khớp tag bài học"
    assert all(row["matched_tags"] for row in body["results"])
    # log ghi vào recommendation_logs
    logs = [s.to_dict() for s in
            db.collection("recommendation_logs").where("student_id", "==", "hs1").stream()]
    assert len(logs) == 1
    assert logs[0]["content_gap"] is False
    assert logs[0]["reason_vi"]


def test_projects_match_content_gap_logs_flag(db):
    r = client.post(
        "/api/v1/stem/projects/match",
        json={"materials": [{"key": "plastic_bottle", "count": 1}], "lesson_id": "les_gap"},
        headers=STUDENT,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["content_gap"] is True
    assert body["results"], "fallback vẫn hiện dự án theo điểm"
    logs = [s.to_dict() for s in
            db.collection("recommendation_logs").where("student_id", "==", "hs1").stream()]
    assert logs[0]["content_gap"] is True


def test_projects_match_requires_auth(db):
    r = client.post(
        "/api/v1/stem/projects/match",
        json={"materials": [], "lesson_id": "les_vl"},
    )
    assert r.status_code == 401


# ── projects/{id} ────────────────────────────────────────────────────────────


def test_get_project_detail(db):
    r = client.get("/api/v1/stem/projects/den-ngu-chai", headers=STUDENT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["project"]["id"] == "den-ngu-chai"
    assert body["project"]["steps"], "phải có hướng dẫn từng bước"
    assert isinstance(body["safety_warnings"], list)


def test_get_project_detail_unknown_404(db):
    r = client.get("/api/v1/stem/projects/khong-co", headers=STUDENT)
    assert r.status_code == 404


# ── detect xóa ảnh tmp ───────────────────────────────────────────────────────


def test_detect_cleans_tmp_file(db, monkeypatch):
    async def _fake_detect(**kwargs):
        return DetectResponse(
            is_safe=True, safety_reason="ok", detections=[], gemini_labels=[],
            annotated_image_base64=None,
        )

    monkeypatch.setattr(stem_service, "run_detection", _fake_detect)
    r = client.post(
        "/api/v1/stem/detect",
        files={"file": ("d.png", _png_bytes(), "image/png")},
        headers=STUDENT,
    )
    assert r.status_code == 200, r.text
    # Ảnh detect tmp đã bị xóa — thư mục tmp không còn file rác.
    leftovers = [p for p in stem_tmp_dir().iterdir() if p.is_file()]
    assert leftovers == []


# ── Nộp bài: blur → XP → khen NGAY → vision nền chờ duyệt ─────────────────────


def test_submission_flow_end_to_end(db):
    r = _submit()
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["praise_vi"] == "KHEN_TEST"      # lời khen mẫu published NGAY
    assert body["xp_delta"] == 15
    assert body["status"] == "pending_review"
    sub_id = body["submission_id"]

    # Student xem bài của mình: KHÔNG thấy nhận xét khi còn pending.
    mine = client.get("/api/v1/stem/submissions/mine", headers=STUDENT).json()
    assert len(mine["submissions"]) == 1
    assert mine["submissions"][0]["status"] == "pending_review"
    assert mine["submissions"][0]["feedback_vi"] is None

    # Teacher xem pending: CÓ nhận xét Gemini (chạy nền) để duyệt/sửa.
    pending = client.get("/api/v1/stem/submissions/pending", headers=TEACHER).json()
    assert len(pending["submissions"]) == 1
    assert pending["submissions"][0]["vision_feedback_vi"] == "NHAN_XET_TEST"

    # Student KHÔNG được xem hàng chờ.
    assert client.get("/api/v1/stem/submissions/pending", headers=STUDENT).status_code == 403

    # Teacher duyệt 1 chạm → approved + lên feed.
    dec = client.post(
        f"/api/v1/stem/submissions/{sub_id}/decision",
        json={"action": "approve"}, headers=TEACHER,
    )
    assert dec.status_code == 200, dec.text
    assert dec.json()["status"] == "approved"
    assert dec.json()["feed_post_id"]

    # Em NAY thấy nhận xét đã duyệt.
    mine2 = client.get("/api/v1/stem/submissions/mine", headers=STUDENT).json()
    assert mine2["submissions"][0]["status"] == "approved"
    assert mine2["submissions"][0]["feedback_vi"] == "NHAN_XET_TEST"

    # Feed lớp có bài (mọi vai đăng nhập xem được).
    feed = client.get("/api/v1/stem/feed", headers=STUDENT2).json()
    assert len(feed["posts"]) == 1
    assert feed["posts"][0]["ten_hien_thi"] == "Bé An"
    assert feed["posts"][0]["feedback_vi"] == "NHAN_XET_TEST"


def test_submission_requires_student(db):
    r = _submit(headers=TEACHER)
    assert r.status_code == 403


def test_submission_xp_idempotent_same_day(db):
    first = _submit()
    assert first.json()["xp_delta"] == 15
    second = _submit()
    assert second.status_code == 200
    # Nộp lại cùng project cùng ngày → KHÔNG cộng XP đôi.
    assert second.json()["xp_delta"] == 0
    assert second.json()["xp_total"] == first.json()["xp_total"]


def test_submission_blurs_face_before_save(db, monkeypatch):
    # Ảnh có "mặt" (mock bbox) → file lưu PHẢI đã blur vùng đó.
    bbox = (10, 10, 50, 50)
    monkeypatch.setattr(faces, "_detect_faces", lambda gray: [bbox])
    upload = _png_bytes(color=(200, 30, 30), size=100)
    # thêm nhiễu để blur đổi pixel rõ rệt
    rng = np.random.default_rng(7)
    noise_img = rng.integers(0, 256, size=(100, 100, 3), dtype=np.uint8)
    ok, enc = cv2.imencode(".png", noise_img)
    upload = enc.tobytes()

    r = client.post(
        "/api/v1/stem/submissions",
        files={"file": ("p.png", upload, "image/png")},
        data={"project_id": "den-ngu-chai", "lesson_id": "les_vl"},
        headers=STUDENT,
    )
    assert r.status_code == 200, r.text
    filename = r.json()["photo_url"].rsplit("/", 1)[-1]
    saved = cv2.imread(str(stem_media_dir() / filename))
    x, y, w, h = bbox
    orig = cv2.imdecode(np.frombuffer(upload, np.uint8), cv2.IMREAD_COLOR)
    assert not np.array_equal(orig[y:y + h, x:x + w], saved[y:y + h, x:x + w])


# ── decision phân quyền + sửa nhận xét ───────────────────────────────────────


def test_decision_requires_teacher(db):
    sub_id = _submit().json()["submission_id"]
    r = client.post(
        f"/api/v1/stem/submissions/{sub_id}/decision",
        json={"action": "approve"}, headers=STUDENT,
    )
    assert r.status_code == 403


def test_decision_teacher_edit_feedback(db):
    sub_id = _submit().json()["submission_id"]
    r = client.post(
        f"/api/v1/stem/submissions/{sub_id}/decision",
        json={"action": "approve", "feedback_vi_sua": "Cô sửa: sản phẩm rất đẹp!"},
        headers=ADMIN,
    )
    assert r.status_code == 200, r.text
    assert r.json()["feedback_vi"] == "Cô sửa: sản phẩm rất đẹp!"
    feed = client.get("/api/v1/stem/feed", headers=TEACHER).json()
    assert feed["posts"][0]["feedback_vi"] == "Cô sửa: sản phẩm rất đẹp!"


def test_approving_twice_keeps_one_post(db):
    """Duyệt lại: cập nhật nhận xét, không thêm bài lên feed."""
    sub_id = _submit().json()["submission_id"]
    url = f"/api/v1/stem/submissions/{sub_id}/decision"
    first = client.post(
        url, json={"action": "approve", "feedback_vi_sua": "Cô sửa"}, headers=TEACHER
    ).json()
    again = client.post(url, json={"action": "approve"}, headers=TEACHER).json()
    assert again["feed_post_id"] == first["feed_post_id"]
    assert again["feedback_vi"] == "Cô sửa"
    posts = client.get("/api/v1/stem/feed", headers=TEACHER).json()["posts"]
    assert len(posts) == 1
    assert posts[0]["feedback_vi"] == "Cô sửa"


def test_decision_unknown_submission_404(db):
    r = client.post(
        "/api/v1/stem/submissions/khong-co/decision",
        json={"action": "approve"}, headers=TEACHER,
    )
    assert r.status_code == 404


# ── media/stem chính chủ / teacher / admin ───────────────────────────────────


def test_media_stem_access_control(db):
    sub = _submit().json()
    filename = sub["photo_url"].rsplit("/", 1)[-1]

    # Bài còn pending: chính chủ + teacher/admin thấy; bạn cùng lớp → 404.
    assert client.get(f"/api/v1/media/stem/{filename}", headers=STUDENT).status_code == 200
    assert client.get(f"/api/v1/media/stem/{filename}", headers=STUDENT2).status_code == 404
    assert client.get(f"/api/v1/media/stem/{filename}", headers=TEACHER).status_code == 200
    assert client.get(f"/api/v1/media/stem/{filename}", headers=ADMIN).status_code == 200

    # Sau khi GV duyệt → lên feed lớp → cả lớp xem được ảnh đã blur.
    client.post(
        f"/api/v1/stem/submissions/{sub['submission_id']}/decision",
        json={"action": "approve"}, headers=TEACHER,
    )
    assert client.get(f"/api/v1/media/stem/{filename}", headers=STUDENT2).status_code == 200


def test_media_stem_path_traversal_rejected(db):
    r = client.get("/api/v1/media/stem/..%2f..%2fetc%2fpasswd", headers=TEACHER)
    assert r.status_code in (400, 404)
