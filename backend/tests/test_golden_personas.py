"""Golden personas — 4 chuỗi sự kiện Minh/Lan/Tuấn/Hà (specs/refs/rules-r0-r12.md §6).

Chạy engine TỪNG BƯỚC qua tầng service với ``now`` lấy từ chính sự kiện (D9 —
đồng hồ do caller cấp), trên DAG lessons thật của khóa pilot
``db/seed/course_nhap_mon_lap_trinh.json``. Assert chuỗi ``rule_fired`` +
``reason_vi`` chứa cụm từ mong đợi.

Ghi chú thiết kế (spec P2 §Quyết định): nhánh quiz 40–79% ghi log mã riêng
``QUIZ_STD`` — bước M7 của Minh (3/4 đúng) chính là nhánh "quay về chuẩn 🟡".
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from backend.reco import constants as C
from backend.reco import service
from backend.shared.demo_firestore import DemoFirestore

REPO_ROOT = Path(__file__).resolve().parents[2]
COURSE_SEED = REPO_ROOT / "db" / "seed" / "course_nhap_mon_lap_trinh.json"

T0 = datetime.fromisoformat("2026-07-14T19:30:00+07:00")

# Cụm bài "vòng lặp" của DAG thật — dùng để assert "không nhảy cóc sang hàm"
VONG_LAP_LESSONS = {"blockly-loops", "blockly-loops-practice"}


def _t(**kw) -> str:
    return (T0 + timedelta(**kw)).isoformat()


def _item(item_id, lesson, typ, diff, skills, *, est=8, payload=None):
    return {"lesson_id": lesson, "type": typ, "variant": {"difficulty": diff},
            "skill": list(skills), "est_minutes": est, "status": "published",
            "payload": payload or {}, "origin": "ai_draft",
            "created_by": "ct1", "created_at": _t(days=-30), "updated_at": _t(days=-30)}


ITEMS = {
    "video_su_kien_chuan_01": _item("video_su_kien_chuan_01", "blockly-basics",
                                    "video", "chuan", ["su_kien_block"], est=5),
    "ct_vonglap_video_chuan_01": _item("ct_vonglap_video_chuan_01", "blockly-loops",
                                       "video", "chuan", ["vong_lap"], est=6),
    "bt_vonglap_chuan_01": _item("bt_vonglap_chuan_01", "blockly-loops",
                                 "exercise", "chuan", ["vong_lap"]),
    "quiz_vonglap_chuan_01": _item("quiz_vonglap_chuan_01", "blockly-loops",
                                   "quiz", "chuan", ["vong_lap"], est=5),
    "bt_vonglap_cungco_03": _item("bt_vonglap_cungco_03", "blockly-loops-practice",
                                  "exercise", "cung_co", ["vong_lap"]),
    "video_vonglap_xephang_01": _item("video_vonglap_xephang_01", "blockly-loops-practice",
                                      "video", "cung_co", ["vong_lap"], est=2),
    "quiz_vonglap_cungco_01": _item("quiz_vonglap_cungco_01", "blockly-loops-practice",
                                    "quiz", "cung_co", ["vong_lap"], est=4),
    "bt_hoavan_thuthach_01": _item("bt_hoavan_thuthach_01", "blockly-loops",
                                   "exercise", "thu_thach", ["vong_lap_long"], est=15),
    "bt_caunoi_block_python_01": _item("bt_caunoi_block_python_01", "blockly-loops",
                                       "exercise", "chuan", ["vong_lap"],
                                       payload={"cau_noi": True}),
}


@pytest.fixture()
def db():
    store = DemoFirestore(seed={})
    course = json.loads(COURSE_SEED.read_text(encoding="utf-8"))
    for lesson in course["lessons"]:
        store.collection("lessons").document(lesson["id"]).set(lesson)
    for item_id, item in ITEMS.items():
        store.collection("content_items").document(item_id).set(item)
    return store


def _set_profile(store, uid, profile):
    store.collection("learner_profiles").document(uid).set(profile)


def _rule_chain(store, uid):
    logs = service.list_logs(store, uid, limit=50)
    return [lg["rule_fired"] for lg in reversed(logs)]  # cũ → mới


# ── 6.1 Minh — lớp 6, yếu vòng lặp (kịch bản I1) ─────────────────────────────


def test_minh_chuoi_r1_r2_quay_chuan(db):
    _set_profile(db, "minh", {
        "mastery": {"bien_so": 0.7, "dieu_kien": 0.6, "vong_lap": 0.35,
                    "su_kien_block": 0.7, "thuat_toan": 0.7},
        "n_obs": {"bien_so": 5, "dieu_kien": 5, "vong_lap": 5,
                  "su_kien_block": 5, "thuat_toan": 5},
        "pace_sec_per_unit": 75, "streak_days": 3, "pref_format": "video",
        "grade": 6, "goal_vi": "làm game", "placement_done": True,
        "last_active_at": _t(days=-1),
        "completed_lessons": ["ct-thinking", "blockly-basics"],
        "updated_at": _t(days=-1),
    })

    # M1 — 19h30 đăng nhập, "Hôm nay của em": đúng MỘT bài 🟡 cụm vòng lặp
    m1 = service.get_next(db, "minh", now=_t())
    assert m1["rule_fired"] == C.RULE_R11
    assert m1["variant"] == "🟡 chuẩn"
    assert ITEMS[m1["content_id"]]["lesson_id"] in VONG_LAP_LESSONS

    # M2–M3 — xem video (không sinh log đề xuất)
    for minute in (5, 10):
        service.record_event(db, student_uid="minh", event_type="video_progress",
                             payload={"completion": 1.0}, at=_t(minutes=minute),
                             actor_uid="minh")

    # M4 — quiz 4 câu: 1/4 đúng, 210s/câu → ⚙️ R1 đề xuất bt_vonglap_cungco_03 🟢
    m4 = service.record_event(db, student_uid="minh", event_type="quiz_result",
                              payload={
                                  "skill": "vong_lap", "difficulty": "chuan",
                                  "content_id": "quiz_vonglap_chuan_01",
                                  "questions": [{"correct": True}, {"correct": False},
                                                {"correct": False}, {"correct": False}],
                                  "n_correct": 1, "n_total": 4,
                                  "avg_time_per_q_sec": 210,
                                  "standard_time_per_q_sec": 90,
                              }, at=_t(minutes=15), actor_uid="server")
    assert m4["rule_fired"] == C.RULE_R1
    assert m4["content_id"] == "bt_vonglap_cungco_03"
    assert m4["variant"] == "🟢 củng cố"
    assert "vòng lặp" in m4["reason_vi"]
    log_r1 = service.list_logs(db, "minh", limit=1)[0]
    assert log_r1["inputs"]["quiz_score"] == "1/4"
    assert log_r1["inputs"]["avg_time_per_q"] == "210s"
    assert log_r1["inputs"]["mastery_before"] == pytest.approx(0.35, abs=1e-6)
    assert log_r1["inputs"]["mastery_after"] < 0.4

    # M6 — sai lần 1 (gợi ý tầng 1 phía client, không log mới)
    m6a = service.record_event(db, student_uid="minh", event_type="exercise_result",
                               payload={"skill": "vong_lap", "correct": False,
                                        "difficulty": "cung_co",
                                        "content_id": "bt_vonglap_cungco_03"},
                               at=_t(minutes=35), actor_uid="server")
    assert m6a["rule_fired"] is None  # R1 không lặp lại trong buổi → không log

    # M6 — sai lần 2 → ⚙️ R2: video giảng lại BẰNG CÁCH KHÁC (không thêm bài tập)
    m6b = service.record_event(db, student_uid="minh", event_type="exercise_result",
                               payload={"skill": "vong_lap", "correct": False,
                                        "difficulty": "cung_co",
                                        "content_id": "bt_vonglap_cungco_03"},
                               at=_t(minutes=40), actor_uid="server")
    assert m6b["rule_fired"] == C.RULE_R2
    assert m6b["content_id"] == "video_vonglap_xephang_01"

    # M7 — làm phiên bản khác cùng skill, đúng 3/4 → nhánh STD quay về 🟡
    m7 = service.record_event(db, student_uid="minh", event_type="quiz_result",
                              payload={
                                  "skill": "vong_lap", "difficulty": "chuan",
                                  "content_id": "quiz_vonglap_cungco_01",
                                  "questions": [{"correct": True}, {"correct": True},
                                                {"correct": False}, {"correct": True}],
                                  "n_correct": 3, "n_total": 4,
                                  "avg_time_per_q_sec": 95,
                                  "standard_time_per_q_sec": 90,
                              }, at=_t(minutes=50), actor_uid="server")
    assert m7["rule_fired"] == C.RULE_QUIZ_STD
    assert m7["variant"] == "🟡 chuẩn"

    # Mastery phục hồi nhưng CHƯA chạm 0.6
    profile = db.collection("learner_profiles").document("minh").get().to_dict()
    assert 0.4 <= profile["mastery"]["vong_lap"] < 0.6

    # M8 — quay về lộ trình chuẩn 🟡, KHÔNG nhảy cóc sang hàm (mastery < 0.6)
    m8 = service.get_next(db, "minh", now=_t(minutes=55))
    assert m8["rule_fired"] == C.RULE_R11
    assert m8["variant"] == "🟡 chuẩn"
    assert ITEMS[m8["content_id"]]["lesson_id"] in VONG_LAP_LESSONS

    assert _rule_chain(db, "minh") == [
        C.RULE_R11, C.RULE_R1, C.RULE_R2, C.RULE_QUIZ_STD, C.RULE_R11,
    ]


# ── 6.2 Lan — lớp 7, học nhanh & dễ chán ─────────────────────────────────────


def test_lan_chuoi_r3_hoc_vuot_roi_r10_cau_noi(db):
    _set_profile(db, "lan", {
        "mastery": {"vong_lap": 0.9, "vong_lap_long": 0.88, "dieu_kien": 0.9,
                    "bien_so": 0.92, "su_kien_block": 0.9, "thuat_toan": 0.9},
        "n_obs": {"vong_lap": 12, "vong_lap_long": 12, "dieu_kien": 12,
                  "bien_so": 12, "su_kien_block": 12, "thuat_toan": 12},
        "pace_sec_per_unit": 37, "streak_days": 10, "pref_format": "slide",
        "grade": 7, "placement_done": True, "last_active_at": _t(hours=-20),
        "completed_lessons": ["ct-thinking", "blockly-basics"],
        "updated_at": _t(hours=-20),
    })

    # Quiz 4/4 đúng, 38s/câu (nhanh gấp đôi chuẩn) → ⚙️ R3 học vượt 🔴
    l1 = service.record_event(db, student_uid="lan", event_type="quiz_result",
                              payload={
                                  "skill": "vong_lap_long", "difficulty": "thu_thach",
                                  "questions": [{"correct": True}] * 4,
                                  "n_correct": 4, "n_total": 4,
                                  "avg_time_per_q_sec": 38,
                                  "standard_time_per_q_sec": 76,
                              }, at=_t(minutes=5), actor_uid="server")
    assert l1["rule_fired"] == C.RULE_R3
    assert l1["content_id"] == "bt_hoavan_thuthach_01"
    assert l1["variant"] == "🔴 thử thách"
    assert "thử thách" in l1["reason_vi"]

    # Block code thành thạo: 3 bài liền đúng ngay lần đầu → ⚙️ R10 bài cầu nối
    results = []
    for minute in (10, 14, 18):
        results.append(service.record_event(
            db, student_uid="lan", event_type="code_submit",
            payload={"mode": "block", "passed": True, "first_try": True,
                     "skill": "dieu_kien", "score": 1.0},
            at=_t(minutes=minute), actor_uid="server"))
    assert results[0]["rule_fired"] is None
    assert results[1]["rule_fired"] is None
    assert results[2]["rule_fired"] == C.RULE_R10
    assert results[2]["content_id"] == "bt_caunoi_block_python_01"
    assert "Python" in results[2]["reason_vi"]

    assert _rule_chain(db, "lan") == [C.RULE_R3, C.RULE_R10]


# ── 6.3 Tuấn — vào trễ 4 tuần, mô-đun đuổi kịp ───────────────────────────────


def _tuan_profile(mastery_bien_so, mastery_dieu_kien):
    return {
        "mastery": {"bien_so": mastery_bien_so, "dieu_kien": mastery_dieu_kien,
                    "thuat_toan": 0.65},
        "n_obs": {"bien_so": 5, "dieu_kien": 0, "thuat_toan": 5},
        "catchup_started_at": _t(days=-15),
        "catchup_skills": ["bien_so", "dieu_kien"],
        "streak_days": 12, "pref_format": "video", "grade": 8,
        "placement_done": True, "last_active_at": _t(days=-1),
        "completed_lessons": ["ct-thinking"], "updated_at": _t(days=-1),
    }


def test_tuan_qua_2_tuan_chua_dat_r7b_may_dung(db):
    # T6': sau 2 tuần mastery nền < 0.6 (dieu_kien "trống") → ⚙️ R7b cờ 🔴
    _set_profile(db, "tuan", _tuan_profile(0.3, 0.0))
    r = service.get_next(db, "tuan", now=_t())
    assert r["rule_fired"] == C.RULE_R7B
    assert r["flag"] == C.FLAG_DO
    assert r["content_id"] is None  # máy dừng — GV trao đổi trực tiếp
    assert "cô/thầy" in r["reason_vi"] or "trao đổi" in r["reason_vi"]
    # log vẫn ĐỦ field §5.4 kể cả khi không có content
    log = service.list_logs(db, "tuan", limit=1)[0]
    assert log["recommendation"]["content_id"] is None
    assert log["rule_fired"] == C.RULE_R7B


def test_tuan_dat_nen_sau_2_tuan_nhap_lai_lo_trinh_chuan(db):
    # T6: mastery nền ≥ 0.6 → về đội hình, lộ trình chuẩn bình thường
    _set_profile(db, "tuan2", _tuan_profile(0.65, 0.7))
    r = service.get_next(db, "tuan2", now=_t())
    assert r["rule_fired"] == C.RULE_R11
    assert r["content_id"] is not None


# ── 6.4 Hà — chăm nhưng sắp bỏ cuộc (chống dropout) ──────────────────────────


def test_ha_chuoi_r6_roi_r7(db):
    _set_profile(db, "ha", {
        "mastery": {"vong_lap": 0.65, "dieu_kien": 0.7, "thuat_toan": 0.7,
                    "su_kien_block": 0.65},
        "n_obs": {"vong_lap": 12, "dieu_kien": 10, "thuat_toan": 10,
                  "su_kien_block": 10},
        "streak_days": 21, "pref_format": "video", "grade": 6,
        "placement_done": True, "last_active_at": _t(days=-3),
        "completed_lessons": ["ct-thinking", "blockly-basics"],
        "updated_at": _t(days=-3),
    })
    # tuần 4: 2 bài bỏ ngang rồi vắng 3 ngày
    for hours in (73, 72):
        db.collection("events").document().set({
            "student_uid": "ha", "type": "lesson_abandon",
            "payload": {"lesson_id": "blockly-loops"}, "at": _t(hours=-hours),
        })

    # H1–H2: quay lại sau 3 ngày vắng → ⚙️ R6 nhiệm vụ 10 phút + bảo lưu streak
    h1 = service.get_next(db, "ha", now=_t())
    assert h1["rule_fired"] == C.RULE_R6
    assert h1["flag"] == C.FLAG_CAM
    assert h1["content_id"] is not None
    assert h1["variant"] == "🟢 củng cố"  # KHÔNG giao bài khó
    assert "10 phút" in h1["reason_vi"]
    assert "21" in h1["reason_vi"]  # chuỗi 21 ngày vẫn được bảo lưu

    # H6: KHÔNG quay lại trong 4 ngày nữa (tổng 7 ngày) → ⚙️ R7 cờ 🔴 máy dừng
    h6 = service.get_next(db, "ha", now=_t(days=4))
    assert h6["rule_fired"] == C.RULE_R7
    assert h6["flag"] == C.FLAG_DO
    assert h6["content_id"] is None

    assert _rule_chain(db, "ha") == [C.RULE_R6, C.RULE_R7]
