"""Contract tests /api/v1/learn — /today, /unit-done, /login-ping (spec P3, WS A).

Phủ: đăng ký 6 route, phân quyền, "Hôm nay của em" đủ field, unit-done 403 khi
item chưa published/lesson chưa mở, XP idempotent theo ngày, quiz_due ≥5 unit,
login-ping streak/freeze/badge theo ĐỒNG HỒ ẢO demo_state/clock (D9), body có
score/xp bị bỏ qua.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.learn import constants as L
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
CONTENT = {"Authorization": "Bearer demo:ct1:ct1@example.com:content"}


def _item(lesson_id: str, typ: str, diff: str, est: int = 4) -> dict:
    return {
        "lesson_id": lesson_id, "course_id": "c1", "type": typ,
        "variant": {"difficulty": diff, "grade_voice": "6"},
        "skill": ["vong_lap"], "est_minutes": est, "status": "published",
        "origin": "ai_draft", "payload": {}, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    }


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
    store.collection("lessons").document("les_b").set({
        "course_id": "c1", "title_vi": "Hàm", "order": 20, "kind": "lesson",
        "concept_tags": ["ham"], "prerequisites": ["les_a"], "est_minutes": 30,
        "status": "published", "created_at": now_iso(),
    })
    for i in range(1, 6):
        store.collection("content_items").document(f"it_v{i}").set(
            _item("les_a", "video", "chuan")
        )
    store.collection("content_items").document("it_draft").set(
        {**_item("les_a", "video", "chuan"), "status": "draft"}
    )
    store.collection("content_items").document("it_b_video").set(
        _item("les_b", "video", "chuan")
    )
    # 🟢 củng cố — dùng cho kiểm tra huy hiệu "Không bỏ cuộc" đường unit-done
    store.collection("content_items").document("it_cc").set(
        _item("les_a", "exercise", "cung_co")
    )
    return store


def _set_clock(store, offset_days: float) -> None:
    store.collection("demo_state").document("clock").set(
        {"offset_days": offset_days, "set_at": now_iso()}
    )


def _events_of(store, uid, typ=None):
    rows = [s.to_dict() for s in
            store.collection("events").where("student_uid", "==", uid).stream()]
    return [r for r in rows if typ is None or r.get("type") == typ]


# ── Đăng ký route ────────────────────────────────────────────────────────────


def test_learn_routes_du_6_endpoint():
    paths = {getattr(r, "path", "") for r in app.routes}
    for p in ("/api/v1/learn/today", "/api/v1/learn/unit-done",
              "/api/v1/learn/quiz/next", "/api/v1/learn/quiz/submit",
              "/api/v1/learn/login-ping", "/api/v1/learn/leaderboard"):
        assert p in paths, f"Thiếu route {p}"


# ── GET /today ───────────────────────────────────────────────────────────────


def test_today_khong_token_401(db):
    assert client.get("/api/v1/learn/today").status_code == 401


def test_today_vai_content_403(db):
    res = client.get("/api/v1/learn/today",
                     params={"student_uid": "hs1"}, headers=CONTENT)
    assert res.status_code == 403


def test_today_student_khong_xem_ban_khac(db):
    res = client.get("/api/v1/learn/today",
                     params={"student_uid": "hs2"}, headers=STUDENT)
    assert res.status_code == 403


def test_today_teacher_thieu_student_uid_422(db):
    assert client.get("/api/v1/learn/today", headers=TEACHER).status_code == 422


def test_today_du_field_hop_dong(db):
    res = client.get("/api/v1/learn/today", headers=STUDENT)
    assert res.status_code == 200
    body = res.json()
    assert body["student_uid"] == "hs1"
    assert "Trợ lý ReSTEM AI" in body["assistant_line"]["text_vi"]
    assert "Cô/thầy" in body["assistant_line"]["sub_vi"]
    assert body["next"]["rule_fired"]
    assert body["next"]["reason_vi"]
    assert body["next"]["lesson_id"] == "les_a"
    assert body["progress_today"] == {"units": 0, "minutes": 0}
    assert body["xp_total"] == 0
    assert body["level"] == 1
    assert body["streak_days"] == 0
    assert body["badges"] == []
    assert body["quiz_due"] is False


def test_today_recommendation_is_scoped_to_requested_course(db):
    db.collection("lessons").document("other-first").set({
        "course_id": "other-course", "title_vi": "Sai khóa", "order": 0,
        "kind": "lesson", "concept_tags": [], "prerequisites": [],
        "est_minutes": 5, "status": "published", "created_at": now_iso(),
    })
    db.collection("content_items").document("other-item").set({
        **_item("other-first", "video", "chuan"),
        "course_id": "other-course", "title_vi": "Nội dung sai khóa",
    })

    res = client.get("/api/v1/learn/today?course_id=c1", headers=STUDENT)

    assert res.status_code == 200
    assert res.json()["next"]["lesson_id"] == "les_a"
    assert res.json()["next"]["content_id"] != "other-item"


def test_today_teacher_xem_duoc_mot_em(db):
    res = client.get("/api/v1/learn/today",
                     params={"student_uid": "hs1"}, headers=TEACHER)
    assert res.status_code == 200
    assert res.json()["student_uid"] == "hs1"


# ── POST /unit-done ──────────────────────────────────────────────────────────


def test_unit_done_teacher_khong_duoc_403(db):
    res = client.post("/api/v1/learn/unit-done",
                      json={"item_id": "it_v1"}, headers=TEACHER)
    assert res.status_code == 403


def test_unit_done_item_khong_ton_tai_404(db):
    res = client.post("/api/v1/learn/unit-done",
                      json={"item_id": "it_ma"}, headers=STUDENT)
    assert res.status_code == 404


def test_unit_done_item_chua_published_403(db):
    res = client.post("/api/v1/learn/unit-done",
                      json={"item_id": "it_draft"}, headers=STUDENT)
    assert res.status_code == 403


def test_unit_done_lesson_chua_mo_khoa_403(db):
    # les_b cần mastery vong_lap ≥ 0.6 — hs1 chưa có hồ sơ → chưa mở
    res = client.post("/api/v1/learn/unit-done",
                      json={"item_id": "it_b_video"}, headers=STUDENT)
    assert res.status_code == 403


def test_unit_done_cong_xp_va_idempotent_theo_ngay(db):
    res1 = client.post("/api/v1/learn/unit-done",
                       json={"item_id": "it_v1"}, headers=STUDENT)
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["xp_delta"] == L.XP_UNIT_DONE
    assert body1["xp_total"] == L.XP_UNIT_DONE
    assert body1["progress_today"]["units"] == 1
    assert body1["progress_today"]["minutes"] == 4
    assert "text_vi" in body1["assistant_line"]

    # Nộp lại CÙNG unit trong ngày → không cộng đôi, units không tăng
    res2 = client.post("/api/v1/learn/unit-done",
                       json={"item_id": "it_v1"}, headers=STUDENT)
    body2 = res2.json()
    assert body2["xp_delta"] == 0
    assert body2["xp_total"] == L.XP_UNIT_DONE
    assert body2["progress_today"]["units"] == 1

    ledger = [s.id for s in db.collection("xp_ledger").stream()]
    assert len([k for k in ledger if "lesson_unit_done" in k]) == 1


def test_unit_done_body_score_xp_bi_bo_qua(db):
    res = client.post(
        "/api/v1/learn/unit-done",
        json={"item_id": "it_v1", "score": 100, "xp": 9999, "mastery": 1.0},
        headers=STUDENT,
    )
    assert res.status_code == 200
    assert res.json()["xp_delta"] == L.XP_UNIT_DONE, "Mọi số server tính"
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert profile["xp_total"] == L.XP_UNIT_DONE


def test_unit_done_5_bai_du_quiz_due_va_xp_25(db):
    for i in range(1, 6):
        res = client.post("/api/v1/learn/unit-done",
                          json={"item_id": f"it_v{i}"}, headers=STUDENT)
        assert res.status_code == 200
    body = res.json()
    assert body["xp_total"] == 5 * L.XP_UNIT_DONE
    assert body["progress_today"]["units"] == 5
    assert body["quiz_due"] is True

    today = client.get("/api/v1/learn/today", headers=STUDENT).json()
    assert today["quiz_due"] is True
    assert today["progress_today"]["units"] == 5
    assert len(_events_of(db, "hs1", "unit_done")) == 5


# ── POST /login-ping + đồng hồ ảo ────────────────────────────────────────────


def test_login_ping_xp_ngay_idempotent_va_streak_1(db):
    res1 = client.post("/api/v1/learn/login-ping", headers=STUDENT)
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["streak_days"] == 1
    assert body1["xp_delta"] == L.XP_LOGIN_DAILY

    res2 = client.post("/api/v1/learn/login-ping", headers=STUDENT)
    body2 = res2.json()
    assert body2["xp_delta"] == 0, "Cùng ngày hiệu lực → không cộng thêm"
    assert body2["streak_days"] == 1
    assert len(_events_of(db, "hs1", "login")) == 2, "events vẫn append-only"


def test_dong_ho_ao_tua_1_ngay_streak_tang_va_xp_ngay_moi(db):
    client.post("/api/v1/learn/login-ping", headers=STUDENT)
    _set_clock(db, 1.0)  # Demo Panel tua +1 ngày
    res = client.post("/api/v1/learn/login-ping", headers=STUDENT)
    body = res.json()
    assert body["streak_days"] == 2, "Đồng hồ ảo phải ảnh hưởng streak"
    assert body["xp_delta"] == L.XP_LOGIN_DAILY, "Ngày hiệu lực mới → XP ngày mới"


def test_dong_ho_ao_dut_1_ngay_freeze_bao_luu(db):
    client.post("/api/v1/learn/login-ping", headers=STUDENT)  # tặng freeze tuần
    _set_clock(db, 2.0)  # bỏ qua đúng 1 ngày
    body = client.post("/api/v1/learn/login-ping", headers=STUDENT).json()
    assert body["freeze_used"] is True
    assert body["streak_days"] == 2, "Bảo lưu: chuỗi tiếp tục"
    assert body["streak_freezes"] == 0


def test_vang_3_ngay_badge_ve_doi_hinh_va_engine_r6(db):
    client.post("/api/v1/learn/login-ping", headers=STUDENT)
    _set_clock(db, 3.0)  # +3 ngày không học (kịch bản xác minh cuối phase)
    body = client.post("/api/v1/learn/login-ping", headers=STUDENT).json()
    assert body["streak_days"] == 1, "Đứt dài → làm lại từ 1"
    badge = body["badge_awarded"]
    assert badge and badge["id"] == "ve_doi_hinh"
    assert badge["xp"] == L.XP_BADGE

    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert "ve_doi_hinh" in profile["badges"]
    assert len(_events_of(db, "hs1", "badge_awarded")) == 1

    # Trao lại lần 2 không được (idempotent)
    _set_clock(db, 7.0)
    body2 = client.post("/api/v1/learn/login-ping", headers=STUDENT).json()
    assert body2["badge_awarded"] is None

    # Engine P2 nhìn thấy quãng vắng → R6 nhiệm vụ 10 phút + cờ 🟠 (today)
    _set_clock(db, 3.0)
    today = client.get("/api/v1/learn/today", headers=STUDENT).json()
    assert today["next"]["rule_fired"] == "R6_vang_3_ngay"
    assert today["next"]["flag"] == "🟠"


def test_chuoi_7_ngay_lien_tiep_duoc_badge(db):
    body = client.post("/api/v1/learn/login-ping", headers=STUDENT).json()
    for day in range(1, 7):
        _set_clock(db, float(day))
        body = client.post("/api/v1/learn/login-ping", headers=STUDENT).json()
    assert body["streak_days"] == 7
    badge = body["badge_awarded"]
    assert badge and badge["id"] == "chuoi_7_ngay"


def test_thu_vien_cau_thoai_tro_ly_dung_hop_dong():
    """Spec P3: ≥12 câu soạn sẵn (KHÔNG LLM runtime), xưng "Trợ lý ReSTEM AI" gọi
    "em", KHÔNG nhãn tiêu cực, mọi câu kèm dòng phụ cô/thầy xem được."""
    from backend.learn import assistant_lines as al

    assert len(al.LINES) >= 12, "Thư viện phải có ≥12 câu thoại theo ngữ cảnh"
    for key in al.LINES:
        out = al.line(key, streak=3, units=4, ten_huy_hieu="Chuỗi 7 ngày")
        assert out["sub_vi"] == al.SUB_VI
        assert "Cô/thầy" in out["sub_vi"]
        for nhan_xau in ("yếu", "kém", "dốt", "tệ"):
            assert nhan_xau not in out["text_vi"], f"Câu {key} chứa nhãn tiêu cực"
    # Chào đúng buổi theo giờ của now HIỆU LỰC (đồng hồ ảo tua thì lời chào đổi)
    assert al.greeting("2026-07-20T07:00:00+00:00") == al.line("chao_sang")
    assert al.greeting("2026-07-20T12:00:00+00:00") == al.line("chao_trua")
    assert al.greeting("2026-07-20T15:00:00+00:00") == al.line("chao_chieu")
    assert al.greeting("2026-07-20T20:00:00+00:00") == al.line("chao_toi")
    # Band thấp: mời ôn nền tảng, không nhãn "yếu"
    assert "ôn lại nền tảng" in al.quiz_line("can_cung_co")["text_vi"]
    with pytest.raises(KeyError):
        al.line("khong_ton_tai")


def test_badge_khong_bo_cuoc_khi_hoan_thanh_unit_cung_co_sau_quiz_thap(db):
    # Giả lập nhánh <40% đã rẽ trước đó: log quiz_result band thấp (REM)
    db.collection("recommendation_logs").document("lg_rem").set({
        "student_id": "hs1", "timestamp": now_iso(),
        "trigger_event": "quiz_result",
        "inputs": {"skill": "vong_lap", "quiz_score": "1/4"},
        "rule_fired": "R1_mastery_thap",
        "recommendation": {"content_id": "it_cc", "variant": "🟢 củng cố"},
        "reason_vi": "…", "teacher_override": None, "content_gap": False,
    })
    res = client.post("/api/v1/learn/unit-done",
                      json={"item_id": "it_cc"}, headers=STUDENT)
    assert res.status_code == 200
    badge = res.json()["badge_awarded"]
    assert badge and badge["id"] == "khong_bo_cuoc"
