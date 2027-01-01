"""Contract tests /api/v1/learn/quiz/* — rẽ nhánh ≥80/40–79/<40 (spec P3, WS A).

Phủ: /quiz/next chọn biến thể theo hồ sơ + KHÔNG đáp án + 403/404, /quiz/submit
chấm server (tái dùng P1), Elo per-skill server-ghi, XP theo band idempotent,
MỖI nhánh 1 bản ghi recommendation_logs (QUIZ_NEXT/QUIZ_STD/engine — mock engine
cho band thấp), huy hiệu "Không bỏ cuộc", body có score/xp bị bỏ qua.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.learn import constants as L
from backend.learn import service as learn_service
from backend.main import app
from backend.reco import constants as RC
from backend.reco.rule_engine import RuleResult
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
STUDENT3 = {"Authorization": "Bearer demo:hs3:hs3@example.com:student"}
STUDENT_MOI = {"Authorization": "Bearer demo:hs_moi:hsmoi@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}

_QUIZ_PAYLOAD = {
    "questions": [
        {"idx": i, "cau_hoi": f"Câu {i + 1}?", "lua_chon": ["A", "B", "C", "D"],
         "concept_tag": "vong_lap"}
        for i in range(4)
    ]
}
_ANSWER_KEY = {
    "questions": [
        {"idx": i, "correct": 1, "explain_vi": f"Đáp án B cho câu {i + 1} em nhé"}
        for i in range(4)
    ]
}
ALL_RIGHT = [1, 1, 1, 1]   # 4/4 = 100% → band cao
HALF = [1, 1, 0, 0]        # 2/4 = 50%  → band khá
ALL_WRONG = [0, 0, 0, 0]   # 0/4 = 0%   → band cần củng cố


def _quiz(lesson_id: str, diff: str, status: str = "published") -> dict:
    return {
        "lesson_id": lesson_id, "course_id": "c1", "type": "quiz",
        "variant": {"difficulty": diff, "grade_voice": "6"},
        "skill": ["vong_lap"], "est_minutes": 5, "status": status,
        "origin": "ai_draft", "payload": _QUIZ_PAYLOAD, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    }


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    # les_a mở (không prerequisite); les_b mở — đích QUIZ_NEXT; les_khoa đóng
    store.collection("lessons").document("les_a").set({
        "course_id": "c1", "title_vi": "Vòng lặp", "order": 10, "kind": "lesson",
        "concept_tags": ["vong_lap"], "prerequisites": [], "est_minutes": 30,
        "status": "published", "created_at": now_iso(),
    })
    store.collection("lessons").document("les_b").set({
        "course_id": "c1", "title_vi": "Hàm", "order": 20, "kind": "lesson",
        "concept_tags": ["ham"], "prerequisites": [], "est_minutes": 30,
        "status": "published", "created_at": now_iso(),
    })
    store.collection("lessons").document("les_khoa").set({
        "course_id": "c1", "title_vi": "Nâng cao", "order": 30, "kind": "lesson",
        "concept_tags": ["nang_cao"], "prerequisites": ["les_b"],
        "est_minutes": 30, "status": "published", "created_at": now_iso(),
    })
    # 3 biến thể quiz les_a + đáp án server-side (answer_keys — P1)
    for item_id, diff in (("qz_cc", "cung_co"), ("qz_ch", "chuan"),
                          ("qz_tt", "thu_thach")):
        store.collection("content_items").document(item_id).set(_quiz("les_a", diff))
        store.collection("answer_keys").document(item_id).set(_ANSWER_KEY)
    store.collection("content_items").document("qz_draft").set(
        _quiz("les_a", "chuan", status="draft"))
    store.collection("answer_keys").document("qz_draft").set(_ANSWER_KEY)
    store.collection("content_items").document("qz_khoa").set(_quiz("les_khoa", "chuan"))
    store.collection("answer_keys").document("qz_khoa").set(_ANSWER_KEY)
    # Bài luyện 🟡 cùng skill (đích QUIZ_STD) + video les_b (đích QUIZ_NEXT)
    store.collection("content_items").document("ex_ch").set({
        "lesson_id": "les_a", "course_id": "c1", "type": "exercise",
        "variant": {"difficulty": "chuan", "grade_voice": "6"},
        "skill": ["vong_lap"], "est_minutes": 6, "status": "published",
        "origin": "ai_draft", "payload": {}, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    store.collection("content_items").document("vid_b").set({
        "lesson_id": "les_b", "course_id": "c1", "type": "video",
        "variant": {"difficulty": "chuan", "grade_voice": "6"},
        "skill": ["ham"], "est_minutes": 7, "status": "published",
        "origin": "ai_draft", "payload": {}, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    })
    # Hồ sơ: hs1 trung bình → 🟡; hs2 thấp → 🟢; hs3 vững → 🔴
    for uid, mastery in (("hs1", 0.5), ("hs2", 0.2), ("hs3", 0.9)):
        store.collection("learner_profiles").document(uid).set({
            "mastery": {"vong_lap": mastery}, "n_obs": {"vong_lap": 8},
            "pref_format": "video", "streak_days": 1, "grade": 6,
            "placement_done": True, "completed_lessons": [],
            "last_active_at": now_iso(), "updated_at": now_iso(),
        })
    return store


def _logs_of(store, uid):
    return [s.to_dict() for s in
            store.collection("recommendation_logs")
            .where("student_id", "==", uid).stream()]


def _submit(answers, headers=STUDENT, item_id="qz_ch", **extra):
    return client.post("/api/v1/learn/quiz/submit",
                       json={"item_id": item_id, "answers": answers, **extra},
                       headers=headers)


# ── GET /quiz/next ───────────────────────────────────────────────────────────


def test_quiz_next_khong_token_401(db):
    assert client.get("/api/v1/learn/quiz/next",
                      params={"lesson_id": "les_a"}).status_code == 401


def test_quiz_next_teacher_403(db):
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_a"}, headers=TEACHER)
    assert res.status_code == 403


def test_quiz_next_chon_bien_the_theo_ho_so(db):
    # hs1 mastery 0.5 → 🟡 chuẩn; hs2 0.2 → 🟢 củng cố; hs3 0.9 → 🔴 thử thách
    for headers, expected in ((STUDENT, "qz_ch"), (STUDENT2, "qz_cc"),
                              (STUDENT3, "qz_tt")):
        res = client.get("/api/v1/learn/quiz/next",
                         params={"lesson_id": "les_a"}, headers=headers)
        assert res.status_code == 200
        assert res.json()["item_id"] == expected


def test_quiz_next_thieu_du_lieu_ra_bien_the_chuan(db):
    # hs_moi chưa có hồ sơ → không đoán mò, giao 🟡 chuẩn (refs §1)
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_a"}, headers=STUDENT_MOI)
    assert res.status_code == 200
    assert res.json()["item_id"] == "qz_ch"


def test_quiz_next_khong_bao_gio_lo_dap_an(db):
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_a"}, headers=STUDENT)
    assert res.status_code == 200
    assert "correct" not in res.text, "JSON quiz KHÔNG được chứa đáp án"
    assert "dap_an" not in res.text
    body = res.json()
    assert len(body["payload"]["questions"]) == 4
    assert body["payload"]["questions"][0]["lua_chon"] == ["A", "B", "C", "D"]


def test_quiz_next_lesson_khong_ton_tai_404(db):
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_ma"}, headers=STUDENT)
    assert res.status_code == 404


def test_quiz_next_lesson_chua_mo_khoa_403(db):
    # les_khoa cần mastery "ham" ≥ 0.6 — hs1 chưa có → đóng an toàn
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_khoa"}, headers=STUDENT)
    assert res.status_code == 403


def test_quiz_next_lesson_khong_co_quiz_404(db):
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_b"}, headers=STUDENT)
    assert res.status_code == 404


def test_quiz_next_uu_tien_phien_ban_chua_lam_hom_nay(db):
    _submit(HALF, item_id="qz_ch")
    res = client.get("/api/v1/learn/quiz/next",
                     params={"lesson_id": "les_a"}, headers=STUDENT)
    assert res.status_code == 200
    assert res.json()["item_id"] != "qz_ch", "Đã làm hôm nay → chọn phiên bản khác"


# ── POST /quiz/submit — 3 band rẽ nhánh, mỗi nhánh 1 log ─────────────────────


def test_submit_dung_het_band_cao_quiz_next(db):
    res = _submit(ALL_RIGHT)
    assert res.status_code == 200
    body = res.json()
    assert body["score_pct"] == 100
    assert all(q["dung"] for q in body["per_question"])
    assert body["per_question"][0]["explain_vi"].startswith("Đáp án B")
    assert body["branch"] == L.BRANCH_NEXT
    assert body["next"]["rule_fired"] == RC.RULE_QUIZ_NEXT
    assert body["next"]["content_id"] == "vid_b", "≥80% → bài kế trong DAG (les_b)"
    assert body["next"]["reason_vi"]
    assert body["xp_delta"] == L.XP_QUIZ_BY_BAND[L.BAND_HIGH]
    assert "Trợ lý ReSTEM AI" not in body["assistant_line"]["sub_vi"]  # sub là dòng cô/thầy
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1, "MỖI lần rẽ nhánh đúng 1 bản ghi recommendation_logs"
    assert logs[0]["rule_fired"] == RC.RULE_QUIZ_NEXT
    assert logs[0]["trigger_event"] == "quiz_result"
    assert logs[0]["inputs"]["quiz_score"] == "4/4"
    assert logs[0]["reason_vi"]


def test_submit_2_tren_4_band_kha_quiz_std(db):
    res = _submit(HALF)
    body = res.json()
    assert body["score_pct"] == 50
    assert body["branch"] == L.BRANCH_STD
    assert body["next"]["rule_fired"] == RC.RULE_QUIZ_STD
    assert body["next"]["content_id"] == "ex_ch", "40–79% → bài luyện 🟡 cùng skill"
    assert body["xp_delta"] == L.XP_QUIZ_BY_BAND[L.BAND_MID]
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1
    assert logs[0]["rule_fired"] == RC.RULE_QUIZ_STD
    assert logs[0]["inputs"]["quiz_score"] == "2/4"


def test_submit_sai_het_band_thap_goi_engine_va_ghi_log(db):
    res = _submit(ALL_WRONG)
    body = res.json()
    assert body["score_pct"] == 0
    assert body["branch"] == L.BRANCH_REM
    assert body["xp_delta"] == L.XP_QUIZ_BY_BAND[L.BAND_LOW], "Nỗ lực vẫn có điểm"
    # <40% KHÔNG đi QUIZ_NEXT/QUIZ_STD — engine P2 đầy đủ quyết định
    assert body["next"]["rule_fired"] not in (RC.RULE_QUIZ_NEXT, RC.RULE_QUIZ_STD)
    assert body["next"]["reason_vi"]
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1
    assert logs[0]["rule_fired"] == body["next"]["rule_fired"]
    assert logs[0]["trigger_event"] == "quiz_result"
    assert logs[0]["inputs"]["quiz_score"] == "0/4"


def test_submit_band_thap_mock_engine_tra_r1_cung_co(db, monkeypatch):
    """Band thấp đi qua engine P2 (mock): kết quả engine phải ra response + log."""
    fake = RuleResult(
        rule_fired=RC.RULE_R1, reason_vi="Mình ôn lại nền tảng nhé",
        content_id="qz_cc", variant="🟢 củng cố", skill="vong_lap",
        inputs={"skill": "vong_lap", "quiz_score": "0/4"},
    )
    monkeypatch.setattr(learn_service.rule_engine, "evaluate", lambda ctx: fake)
    body = _submit(ALL_WRONG).json()
    assert body["branch"] == L.BRANCH_REM
    assert body["next"]["rule_fired"] == RC.RULE_R1
    assert body["next"]["content_id"] == "qz_cc"
    assert body["next"]["variant"] == "🟢 củng cố"
    logs = _logs_of(db, "hs1")
    assert len(logs) == 1
    assert logs[0]["rule_fired"] == RC.RULE_R1


def test_submit_lai_cung_ngay_khong_cong_xp_doi_nhung_van_log(db):
    first = _submit(ALL_RIGHT).json()
    second = _submit(ALL_RIGHT).json()
    assert second["xp_delta"] == 0, "Nộp lại cùng (em, bài, ngày) → XP no-op"
    assert second["xp_total"] == first["xp_total"]
    assert second["score_pct"] == 100, "Vẫn chấm và trả kết quả bình thường"
    assert len(_logs_of(db, "hs1")) == 2, "Mỗi lần rẽ nhánh vẫn 1 log riêng"


def test_submit_cap_nhat_elo_per_skill_server_ghi(db):
    before = db.collection("learner_profiles").document("hs1").get().to_dict()
    _submit(ALL_RIGHT)
    after = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert after["n_obs"]["vong_lap"] == before["n_obs"]["vong_lap"] + 4
    assert after["mastery"]["vong_lap"] > before["mastery"]["vong_lap"]
    assert 0.0 <= after["mastery"]["vong_lap"] <= 1.0


def test_submit_ghi_attempts_va_event_quiz_result(db):
    _submit(HALF)
    attempts = [s.to_dict() for s in
                db.collection("attempts").where("student_uid", "==", "hs1").stream()]
    assert len(attempts) == 1
    att = attempts[0]
    assert att["item_id"] == "qz_ch"
    assert att["kind"] == "quiz"
    assert att["score_pct"] == 50
    assert att["answers"] == HALF
    events = [s.to_dict() for s in
              db.collection("events").where("student_uid", "==", "hs1").stream()]
    quiz_events = [e for e in events if e.get("type") == "quiz_result"]
    assert len(quiz_events) == 1
    assert quiz_events[0]["payload"]["n_correct"] == 2
    assert quiz_events[0]["payload"]["n_total"] == 4


def test_submit_body_score_xp_bi_bo_qua(db):
    body = _submit(ALL_WRONG, score_pct=100, xp=9999, mastery=1.0).json()
    assert body["score_pct"] == 0, "Điểm do server chấm — body client bị bỏ qua"
    assert body["xp_delta"] == L.XP_QUIZ_BY_BAND[L.BAND_LOW]


def test_submit_answers_rong_422(db):
    res = client.post("/api/v1/learn/quiz/submit",
                      json={"item_id": "qz_ch", "answers": []}, headers=STUDENT)
    assert res.status_code == 422


def test_submit_lesson_chua_mo_khoa_403(db):
    """Gác khóa phải chặn ở cả submit, không chỉ ở quiz/next.

    item_id do client gửi lên, nên nếu chỉ gác ở next thì em nào biết id quiz
    của bài chưa mở vẫn nộp được và ăn Elo/XP cho phần chưa học tới.
    """
    res = _submit(ALL_RIGHT, item_id="qz_khoa")
    assert res.status_code == 403


def test_submit_teacher_403(db):
    assert _submit(ALL_RIGHT, headers=TEACHER).status_code == 403


def test_submit_quiz_draft_hoc_sinh_404(db):
    assert _submit(ALL_RIGHT, item_id="qz_draft").status_code == 404


def test_submit_item_khong_ton_tai_404(db):
    assert _submit(ALL_RIGHT, item_id="qz_ma").status_code == 404


# ── Huy hiệu "Không bỏ cuộc" — hoàn thành vòng củng cố sau lần <40% ──────────


def test_badge_khong_bo_cuoc_sau_khi_vuot_vong_cung_co(db):
    low = _submit(ALL_WRONG).json()
    assert low["badge_awarded"] is None, "Chưa hoàn thành củng cố thì chưa trao"
    good = _submit(ALL_RIGHT).json()
    badge = good["badge_awarded"]
    assert badge and badge["id"] == "khong_bo_cuoc"
    assert badge["xp"] == L.XP_BADGE
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert "khong_bo_cuoc" in profile["badges"]


def test_badge_khong_bo_cuoc_khong_trao_khi_truoc_do_khong_phai_band_thap(db):
    _submit(HALF)
    body = _submit(ALL_RIGHT).json()
    assert body["badge_awarded"] is None, "Nhánh trước là QUIZ_STD → không phải vòng củng cố"
