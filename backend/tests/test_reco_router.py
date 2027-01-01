"""Contract tests router /api/v1/reco — DEMO_MODE + DemoFirestore (SPEC P2).

Phủ: đăng ký route (kể cả mount placement của B), phân quyền từng endpoint,
GET /next ghi recommendation_logs ĐỦ field schema §5.4, POST /events
append-only + Elo server-ghi + KHÔNG nhận mastery/xp từ body, GET /logs,
POST /override 7 ngày + log R0, đồng hồ ảo demo_state/clock.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.main import app
from backend.reco import constants as C
from backend.reco.logs import REQUIRED_LOG_FIELDS
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso, plus_hours

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
ADMIN = {"Authorization": "Bearer demo:qt1:admin@example.com:admin"}
CONTENT = {"Authorization": "Bearer demo:ct1:content1@example.com:content"}


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    store.collection("lessons").document("les_a").set({
        "course_id": "c1", "title_vi": "Vòng lặp", "order": 10, "kind": "lesson",
        "concept_tags": ["vong_lap"], "prerequisites": [], "est_minutes": 30,
        "status": "published", "created_at": now_iso(),
    })
    for item_id, typ, diff in (
        ("it_video_vl_ch", "video", "chuan"),
        ("it_ex_vl_cc", "exercise", "cung_co"),
        ("it_ex_vl_ch", "exercise", "chuan"),
    ):
        store.collection("content_items").document(item_id).set({
            "lesson_id": "les_a", "course_id": "c1", "type": typ,
            "variant": {"difficulty": diff, "grade_voice": "6"},
            "skill": ["vong_lap"], "est_minutes": 8, "status": "published",
            "origin": "ai_draft", "payload": {}, "created_by": "ct1",
            "created_at": now_iso(), "updated_at": now_iso(),
        })
    store.collection("content_items").document("it_nhap").set({
        "lesson_id": "les_a", "type": "exercise",
        "variant": {"difficulty": "chuan"}, "skill": ["vong_lap"],
        "est_minutes": 8, "status": "draft", "payload": {},
        "created_by": "ct1", "created_at": now_iso(), "updated_at": now_iso(),
    })
    store.collection("learner_profiles").document("hs1").set({
        "mastery": {"vong_lap": 0.5}, "n_obs": {"vong_lap": 8},
        "pref_format": "video", "streak_days": 2, "grade": 6,
        "last_active_at": now_iso(), "placement_done": True,
        "completed_lessons": [], "updated_at": now_iso(),
    })
    return store


def _logs_of(store, uid):
    return [s.to_dict() for s in
            store.collection("recommendation_logs").where("student_id", "==", uid).stream()]


def _events_of(store, uid):
    return [s.to_dict() for s in
            store.collection("events").where("student_uid", "==", uid).stream()]


# ── Đăng ký route ────────────────────────────────────────────────────────────


def test_reco_routes_registered():
    paths = {getattr(r, "path", "") for r in app.routes}
    for p in ("/api/v1/reco/next", "/api/v1/reco/events",
              "/api/v1/reco/logs", "/api/v1/reco/override"):
        assert p in paths, f"Thiếu route {p}"


def test_placement_router_duoc_mount_theo_hop_dong():
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/reco/placement/questions" in paths
    assert "/api/v1/reco/placement/submit" in paths


# ── GET /next — phân quyền + log đủ field §5.4 ───────────────────────────────


def test_next_khong_token_401(db):
    assert client.get("/api/v1/reco/next").status_code == 401


def test_next_student_tu_xem_minh_va_ghi_log_du_schema(db):
    res = client.get("/api/v1/reco/next", headers=STUDENT)
    assert res.status_code == 200
    body = res.json()
    assert body["rule_fired"]
    assert body["reason_vi"]
    assert body["log_id"]
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1
    log = logs[0]
    for field in REQUIRED_LOG_FIELDS:
        assert field in log, f"Log thiếu field schema §5.4: {field}"
    assert set(log["recommendation"].keys()) >= {"content_id", "variant"}
    assert log["trigger_event"] == "get_next"
    assert isinstance(log["inputs"], dict)
    assert log["teacher_override"] is None
    assert log["content_gap"] in (True, False)


def test_next_student_khong_duoc_xem_ban_khac(db):
    res = client.get("/api/v1/reco/next", params={"student_uid": "hs2"}, headers=STUDENT)
    assert res.status_code == 403


def test_next_teacher_xem_duoc_moi_em(db):
    res = client.get("/api/v1/reco/next", params={"student_uid": "hs1"}, headers=TEACHER)
    assert res.status_code == 200
    assert res.json()["student_uid"] == "hs1"


def test_next_teacher_thieu_student_uid_422(db):
    assert client.get("/api/v1/reco/next", headers=TEACHER).status_code == 422


def test_next_vai_content_403(db):
    res = client.get("/api/v1/reco/next", params={"student_uid": "hs1"}, headers=CONTENT)
    assert res.status_code == 403


def test_next_ho_so_trong_fallback_r11_khong_loi(db):
    res = client.get("/api/v1/reco/next", headers=STUDENT2)  # hs2 chưa có hồ sơ
    assert res.status_code == 200
    body = res.json()
    assert body["rule_fired"] == C.RULE_R11
    assert body["content_id"] != "it_nhap"  # không bao giờ lộ draft


# ── POST /events ─────────────────────────────────────────────────────────────


def test_events_student_ghi_login_cua_minh(db):
    res = client.post("/api/v1/reco/events", headers=STUDENT,
                      json={"student_uid": "hs1", "type": "login", "payload": {}})
    assert res.status_code == 201
    events = _events_of(db, "hs1")
    assert len(events) == 1
    assert events[0]["type"] == "login"
    assert events[0]["at"]  # timestamp ISO server ghi


def test_events_student_khong_duoc_ghi_cho_ban_khac(db):
    res = client.post("/api/v1/reco/events", headers=STUDENT,
                      json={"student_uid": "hs2", "type": "login", "payload": {}})
    assert res.status_code == 403


def test_events_student_khong_duoc_tu_ghi_quiz_result(db):
    # điểm quiz do server chấm (P1) — client không tự ghi kết quả
    res = client.post("/api/v1/reco/events", headers=STUDENT,
                      json={"student_uid": "hs1", "type": "quiz_result",
                            "payload": {"skill": "vong_lap", "score": 1.0}})
    assert res.status_code == 403


def test_events_body_khong_nhan_mastery_xp(db):
    for key in ("mastery", "xp", "n_obs"):
        res = client.post("/api/v1/reco/events", headers=ADMIN,
                          json={"student_uid": "hs1", "type": "quiz_result",
                                "payload": {key: 0.99, "skill": "vong_lap"}})
        assert res.status_code == 422, f"payload chứa '{key}' phải bị từ chối"


def test_events_admin_quiz_result_cap_nhat_elo_server_ghi(db):
    before = db.collection("learner_profiles").document("hs1").get().to_dict()
    res = client.post("/api/v1/reco/events", headers=ADMIN, json={
        "student_uid": "hs1", "type": "quiz_result",
        "payload": {"skill": "vong_lap", "difficulty": "chuan",
                    "questions": [{"correct": True}, {"correct": False},
                                  {"correct": False}, {"correct": False}],
                    "n_correct": 1, "n_total": 4, "avg_time_per_q_sec": 210},
    })
    assert res.status_code == 201
    after = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert after["n_obs"]["vong_lap"] == before["n_obs"]["vong_lap"] + 4
    assert after["mastery"]["vong_lap"] != before["mastery"]["vong_lap"]
    assert 0.0 <= after["mastery"]["vong_lap"] <= 1.0


def test_events_append_only_hai_lan_hai_ban_ghi(db):
    for _ in range(2):
        client.post("/api/v1/reco/events", headers=STUDENT,
                    json={"student_uid": "hs1", "type": "login", "payload": {}})
    assert len(_events_of(db, "hs1")) == 2


def test_events_kich_hoat_rule_thi_ghi_log(db):
    # hạ mastery xuống thấp với n_obs đủ → quiz kém phải ra log R1
    db.collection("learner_profiles").document("hs1").update(
        {"mastery": {"vong_lap": 0.3}, "n_obs": {"vong_lap": 8}})
    res = client.post("/api/v1/reco/events", headers=ADMIN, json={
        "student_uid": "hs1", "type": "quiz_result",
        "payload": {"skill": "vong_lap", "difficulty": "chuan",
                    "questions": [{"correct": False}, {"correct": False}],
                    "n_correct": 0, "n_total": 2},
    })
    assert res.status_code == 201
    assert res.json()["rule_fired"] == C.RULE_R1
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1
    assert logs[0]["rule_fired"] == C.RULE_R1
    assert logs[0]["trigger_event"] == "quiz_result"


# ── GET /logs ────────────────────────────────────────────────────────────────


def test_logs_student_xem_cua_minh_teacher_xem_moi_em(db):
    client.get("/api/v1/reco/next", headers=STUDENT)
    client.get("/api/v1/reco/next", headers=STUDENT)
    res = client.get("/api/v1/reco/logs", headers=STUDENT)
    assert res.status_code == 200
    assert len(res.json()["logs"]) == 2
    res_t = client.get("/api/v1/reco/logs", params={"student_uid": "hs1", "limit": 1},
                       headers=TEACHER)
    assert res_t.status_code == 200
    assert len(res_t.json()["logs"]) == 1


def test_logs_student_khong_xem_ban_khac(db):
    res = client.get("/api/v1/reco/logs", params={"student_uid": "hs2"}, headers=STUDENT)
    assert res.status_code == 403


# ── POST /override ───────────────────────────────────────────────────────────


def test_override_teacher_tao_7_ngay_log_r0_va_next_ton_trong(db):
    res = client.post("/api/v1/reco/override", headers=TEACHER, json={
        "student_uid": "hs1", "content_id": "it_ex_vl_cc",
        "reason_vi": "Cô muốn em luyện lại phần này",
    })
    assert res.status_code == 201
    body = res.json()
    overrides = [s.to_dict() for s in
                 db.collection("teacher_overrides").where("student_uid", "==", "hs1").stream()]
    assert len(overrides) == 1
    ov = overrides[0]
    assert ov["teacher_uid"] == "gv1"
    assert ov["until"] == plus_hours(ov["at"], 24 * 7)  # đúng 7 ngày
    # log R0 được ghi ngay khi override
    logs = _logs_of(db, "hs1")
    assert any(lg["rule_fired"] == C.RULE_R0 for lg in logs)
    r0_log = next(lg for lg in logs if lg["rule_fired"] == C.RULE_R0)
    assert r0_log["teacher_override"] is not None
    for field in REQUIRED_LOG_FIELDS:
        assert field in r0_log
    # GET /next sau đó phải tôn trọng override
    res_next = client.get("/api/v1/reco/next", headers=STUDENT)
    assert res_next.json()["rule_fired"] == C.RULE_R0
    assert res_next.json()["content_id"] == "it_ex_vl_cc"
    assert body["until"] == ov["until"]


def test_override_student_403(db):
    res = client.post("/api/v1/reco/override", headers=STUDENT,
                      json={"student_uid": "hs1", "content_id": "it_ex_vl_cc"})
    assert res.status_code == 403


def test_override_content_chua_published_400(db):
    res = client.post("/api/v1/reco/override", headers=TEACHER,
                      json={"student_uid": "hs1", "content_id": "it_nhap"})
    assert res.status_code == 400


def test_override_content_khong_ton_tai_400(db):
    res = client.post("/api/v1/reco/override", headers=TEACHER,
                      json={"student_uid": "hs1", "content_id": "khong_co"})
    assert res.status_code == 400


# ── Đồng hồ ảo demo_state/clock (hợp đồng với injector của C) ────────────────


def test_dong_ho_ao_fixed_now_duoc_ton_trong(db):
    fixed = "2026-08-01T09:00:00+00:00"
    db.collection("demo_state").document("clock").set({"fixed_now_iso": fixed})
    client.get("/api/v1/reco/next", headers=STUDENT)
    logs = _logs_of(db, "hs1")
    assert logs[0]["timestamp"] == fixed


def test_dong_ho_ao_offset_days_cua_injector_duoc_ton_trong(db):
    """Sửa tích hợp P2: set_virtual_clock (C) ghi offset_days — engine phải đọc."""
    db.collection("demo_state").document("clock").set({"offset_days": 3.0,
                                                       "set_at": now_iso()})
    client.get("/api/v1/reco/next", headers=STUDENT)
    log_ts = _logs_of(db, "hs1")[0]["timestamp"]
    # timestamp log ≈ now + 3 ngày (dung sai vài giây cho thời gian chạy test)
    from datetime import datetime
    delta = (datetime.fromisoformat(log_ts) - datetime.fromisoformat(now_iso()))
    assert abs(delta.total_seconds() - 3 * 86400) < 30


def test_su_kien_sau_dong_ho_ao_khong_duoc_xet(db):
    """Injector bơm cả chuỗi persona quanh now — sự kiện TƯƠNG LAI so với đồng
    hồ ảo chưa xảy ra, không được kích rule (đi bộ đồng hồ qua kịch bản)."""
    base = now_iso()
    # 2 lần sai liên tiếp Ở TƯƠNG LAI (+2h) — nếu không lọc sẽ kích R2
    for offset_h in (2.0, 2.1):
        db.collection("events").document().set({
            "student_uid": "hs1", "type": "exercise_result",
            "payload": {"skill": "vong_lap", "correct": False},
            "at": plus_hours(base, offset_h),
        })
    res = client.get("/api/v1/reco/next", headers=STUDENT)
    assert res.json()["rule_fired"] != C.RULE_R2
    # tua đồng hồ ảo qua thời điểm 2 sự kiện → giờ mới được xét → R2
    db.collection("demo_state").document("clock").set(
        {"fixed_now_iso": plus_hours(base, 2.5)})
    res2 = client.get("/api/v1/reco/next", headers=STUDENT)
    assert res2.json()["rule_fired"] == C.RULE_R2


def test_next_tra_title_vi_va_placement_done_cho_frontend(db):
    """Hợp đồng reco-dto (workstream D): thẻ đề xuất cần title_vi + cờ placement."""
    db.collection("content_items").document("it_video_vl_ch").update(
        {"title_vi": "Video vòng lặp chuẩn"})
    res = client.get("/api/v1/reco/next", headers=STUDENT)
    body = res.json()
    assert "title_vi" in body
    assert body["placement_done"] is True  # hồ sơ hs1 đã placement_done


# ── rules_config trong DB đè lên mặc định (admin chỉnh không cần deploy) ─────


def test_rules_config_tu_db_de_len_mac_dinh(db):
    # admin tắt R1 qua collection rules_config → quiz kém KHÔNG ra log R1 nữa
    db.collection("rules_config").document(C.RULE_R1).set({"enabled": False})
    db.collection("learner_profiles").document("hs1").update(
        {"mastery": {"vong_lap": 0.3}, "n_obs": {"vong_lap": 8}})
    res = client.post("/api/v1/reco/events", headers=ADMIN, json={
        "student_uid": "hs1", "type": "quiz_result",
        "payload": {"skill": "vong_lap", "difficulty": "chuan",
                    "questions": [{"correct": False}, {"correct": False}],
                    "n_correct": 0, "n_total": 2},
    })
    assert res.status_code == 201
    assert res.json()["rule_fired"] != C.RULE_R1
    assert all(lg["rule_fired"] != C.RULE_R1 for lg in _logs_of(db, "hs1"))
