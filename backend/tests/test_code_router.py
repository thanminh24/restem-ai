"""Contract tests /api/v1/learn/code/* — luyện code P4 (workstream A).

Phủ hợp đồng SPEC P4:
- GET /code/{item_id}: starter + tests_public + hint tầng 1; KHÔNG lộ test ẩn /
  solution_code (grep); tầng 2 khóa tới khi có nộp fail.
- POST /code/submit: server re-run tests_all (điểm client tự khai bị bỏ qua),
  XP idempotent MAX theo (uid, item, ngày), Elo per-skill server-ghi, event
  code_submit + attempts, sai lần 2+ → code_struggle + engine R1 củng cố,
  timeout while-True → điểm 0 không treo, blockly chấm source_code.
- POST /code/hint: tầng 2 trước fail 403, sau fail 200.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.learn import code_router
from backend.main import app
from backend.reco import constants as RC
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}

SOLUTION_MARKER = "GIAI_MAU_BI_MAT_KHONG_LO"

# cong(a,b): source đúng vs source đúng-một-nửa (sai khi a<0)
COS_ALL_RIGHT = "def cong(a, b):\n    return a + b\n"
COS_HALF = "def cong(a, b):\n    return a + b if a >= 0 else 999\n"


def _exercise(lesson_id, skill, difficulty="chuan", status="published", payload=None):
    return {
        "lesson_id": lesson_id, "course_id": "c1", "type": "exercise",
        "variant": {"difficulty": difficulty, "grade_voice": "6"},
        "skill": [skill], "est_minutes": 8, "status": status,
        "origin": "ai_draft", "payload": payload or {}, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    }


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    # Chấm nhanh trong test (timeout thật 5s chỉ dùng ở test while-True riêng).
    monkeypatch.setattr(code_router, "CODE_RUN_KWARGS", {})

    store.collection("lessons").document("les_a").set({
        "course_id": "c1", "title_vi": "Vòng lặp", "order": 10, "kind": "lesson",
        "concept_tags": ["vong_lap", "ham"], "prerequisites": [], "est_minutes": 30,
        "status": "published", "created_at": now_iso(),
    })

    # ── ex_sum: kind=function, 2 public + 2 hidden (skill ham) ───────────────
    store.collection("content_items").document("ex_sum").set(_exercise(
        "les_a", "ham", payload={
            "mode": "python",
            "starter_code": "def cong(a, b):\n    # em viết vào đây\n    pass\n",
            "tests_public": [
                {"idx": 0, "kind": "function", "call": "cong", "args": [1, 1],
                 "expected": 2, "mo_ta": "cong(1,1) = 2"},
                {"idx": 1, "kind": "function", "call": "cong", "args": [2, 3],
                 "expected": 5, "mo_ta": "cong(2,3) = 5"},
            ],
            "hints": ["Gợi ý tầng 1: dùng phép cộng a + b.",
                      "Gợi ý tầng 2: return a + b là xong nhé."],
        }))
    store.collection("answer_keys").document("ex_sum").set({
        "tests_all": [
            {"idx": 0, "kind": "function", "call": "cong", "args": [1, 1],
             "expected": 2, "skill": "ham"},
            {"idx": 1, "kind": "function", "call": "cong", "args": [2, 3],
             "expected": 5, "skill": "ham"},
            {"idx": 2, "kind": "function", "call": "cong", "args": [-1, 5],
             "expected": 4, "skill": "ham"},
            {"idx": 3, "kind": "function", "call": "cong", "args": [-2, 3],
             "expected": 1, "skill": "ham"},
        ],
        "solution_code": f"def cong(a, b):\n    return a + b  # {SOLUTION_MARKER}\n",
    })

    # ── ex_struggle: skill vong_lap, để test sai lần 2 → engine R1 củng cố ────
    store.collection("content_items").document("ex_struggle").set(_exercise(
        "les_a", "vong_lap", payload={
            "mode": "python",
            "starter_code": "def tong(n):\n    pass\n",
            "tests_public": [{"idx": 0, "kind": "function", "call": "tong",
                              "args": [3], "expected": 6, "mo_ta": "tong(3)=6"}],
            "hints": ["Gợi ý 1: cộng dồn từ 0 đến n.",
                      "Gợi ý 2: sum(range(n+1))."],
        }))
    store.collection("answer_keys").document("ex_struggle").set({
        "tests_all": [
            {"idx": 0, "kind": "function", "call": "tong", "args": [3],
             "expected": 6, "skill": "vong_lap"},
            {"idx": 1, "kind": "function", "call": "tong", "args": [5],
             "expected": 15, "skill": "vong_lap"},
        ],
        "solution_code": "def tong(n):\n    return sum(range(n + 1))\n",
    })
    # Bài 🟢 củng cố cùng skill vong_lap để R1 chọn được
    store.collection("content_items").document("rem_loop").set(
        _exercise("les_a", "vong_lap", difficulty="cung_co"))

    # ── ex_block: bài blockly — chấm source_code python ──────────────────────
    store.collection("content_items").document("ex_block").set(_exercise(
        "les_a", "ham", payload={
            "mode": "block", "bridge": False,
            "blockly_starter": {"xml": "<xml></xml>"},
            "starter_code": "",
            "tests_public": [{"idx": 0, "kind": "function", "call": "cong",
                              "args": [1, 1], "expected": 2}],
            "hints": ["Kéo khối cộng.", "Khối cộng a với b."],
        }))
    store.collection("answer_keys").document("ex_block").set({
        "tests_all": [{"idx": 0, "kind": "function", "call": "cong",
                       "args": [4, 5], "expected": 9, "skill": "ham"}],
        "solution_code": "def cong(a, b):\n    return a + b\n",
    })

    # ── ex_timeout: 1 test stdout — dùng cho while True ──────────────────────
    store.collection("content_items").document("ex_timeout").set(_exercise(
        "les_a", "vong_lap", payload={
            "mode": "python", "starter_code": "",
            "tests_public": [], "hints": ["h1", "h2"]}))
    store.collection("answer_keys").document("ex_timeout").set({
        "tests_all": [{"idx": 0, "kind": "stdout", "input": "", "expected": "5",
                       "skill": "vong_lap"}],
        "solution_code": "print(5)\n",
    })

    # ── ex_draft: bản nháp — học sinh không thấy ─────────────────────────────
    store.collection("content_items").document("ex_draft").set(
        _exercise("les_a", "ham", status="draft"))

    # ── quiz item (không phải bài code) → 400 ────────────────────────────────
    store.collection("content_items").document("qz_x").set({
        "lesson_id": "les_a", "course_id": "c1", "type": "quiz",
        "variant": {"difficulty": "chuan"}, "skill": ["ham"], "status": "published",
        "origin": "ai_draft", "payload": {}, "created_by": "ct1",
        "created_at": now_iso(), "updated_at": now_iso(),
    })

    # Hồ sơ: hs1 vong_lap thấp (R1 đủ điều kiện), ham trung bình
    store.collection("learner_profiles").document("hs1").set({
        "mastery": {"vong_lap": 0.3, "ham": 0.5}, "n_obs": {"vong_lap": 8, "ham": 8},
        "pref_format": "video", "streak_days": 1, "grade": 6,
        "placement_done": True, "completed_lessons": [], "xp_total": 0,
        "last_active_at": now_iso(), "updated_at": now_iso(),
    })
    store.collection("learner_profiles").document("hs2").set({
        "mastery": {"ham": 0.5}, "n_obs": {"ham": 8}, "placement_done": True,
        "completed_lessons": [], "xp_total": 0, "streak_days": 1, "grade": 6,
        "last_active_at": now_iso(), "updated_at": now_iso(),
    })
    return store


def _submit(source, item_id="ex_sum", headers=STUDENT, **extra):
    return client.post("/api/v1/learn/code/submit",
                       json={"item_id": item_id, "source_code": source, **extra},
                       headers=headers)


def _events(store, uid, etype):
    return [s.to_dict() for s in store.collection("events")
            .where("student_uid", "==", uid).stream()
            if (s.to_dict() or {}).get("type") == etype]


def _logs(store, uid):
    return [s.to_dict() for s in store.collection("recommendation_logs")
            .where("student_id", "==", uid).stream()]


# ── GET /code/{item_id} ──────────────────────────────────────────────────────


def test_get_item_khong_token_401(db):
    assert client.get("/api/v1/learn/code/ex_sum").status_code == 401


def test_get_item_teacher_403(db):
    assert client.get("/api/v1/learn/code/ex_sum", headers=TEACHER).status_code == 403


def test_get_item_tra_starter_va_tests_public(db):
    res = client.get("/api/v1/learn/code/ex_sum", headers=STUDENT)
    assert res.status_code == 200
    body = res.json()
    assert body["item_id"] == "ex_sum"
    assert body["mode"] == "python"
    assert "def cong" in body["starter_code"]
    assert len(body["tests_public"]) == 2
    assert body["hint_1"]["unlocked"] is True
    assert body["hint_1"]["text_vi"].startswith("Gợi ý tầng 1")
    assert body["hint_2"]["unlocked"] is False, "Chưa nộp fail → tầng 2 khóa"
    assert body["hint_2"]["text_vi"] is None


def test_get_item_khong_lo_test_an_va_solution(db):
    res = client.get("/api/v1/learn/code/ex_sum", headers=STUDENT)
    text = res.text
    assert SOLUTION_MARKER not in text, "KHÔNG được lộ solution_code"
    assert "tests_all" not in text
    # test ẩn idx 2,3 có args [-1,5]/[-2,3] — không được xuất hiện
    assert "-2" not in text and "-1" not in text, "Không lộ input test ẩn"


def test_get_item_draft_hoc_sinh_404(db):
    assert client.get("/api/v1/learn/code/ex_draft", headers=STUDENT).status_code == 404


def test_get_item_khong_ton_tai_404(db):
    assert client.get("/api/v1/learn/code/ex_ma", headers=STUDENT).status_code == 404


def test_get_item_khong_phai_bai_code_400(db):
    assert client.get("/api/v1/learn/code/qz_x", headers=STUDENT).status_code == 400


# ── POST /code/submit — chấm + XP + Elo ─────────────────────────────────────


def test_submit_dung_het_100_xp_25(db):
    res = _submit(COS_ALL_RIGHT)
    assert res.status_code == 200
    body = res.json()
    assert body["score_pct"] == 100
    assert body["xp_delta"] == code_router.XP_CODE_FULL
    assert body["xp_total"] == code_router.XP_CODE_FULL
    assert body["mastery_updated"] is True
    # per_test chỉ có 2 test public, đều đúng
    assert len(body["per_test"]) == 2
    assert all(p["dung"] and p["public"] for p in body["per_test"])
    # test ẩn chỉ trả đếm
    assert body["hidden"] == {"passed": 2, "total": 2}
    assert body["branch"] is None


def test_submit_per_test_an_chi_dem_khong_lo_chi_tiet(db):
    body = _submit(COS_HALF).json()
    assert body["score_pct"] == 50
    assert len(body["per_test"]) == 2, "Chỉ 2 test public hiện chi tiết"
    assert all(p["dung"] for p in body["per_test"]), "2 case public (a>=0) đều đúng"
    assert body["hidden"] == {"passed": 0, "total": 2}, "2 test ẩn (a<0) fail — chỉ đếm"
    assert body["xp_delta"] == code_router.XP_CODE_HALF


def test_submit_elo_per_skill_server_ghi(db):
    before = db.collection("learner_profiles").document("hs1").get().to_dict()
    _submit(COS_ALL_RIGHT)
    after = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert after["n_obs"]["ham"] == before["n_obs"]["ham"] + 4, "4 test → 4 quan sát"
    assert after["mastery"]["ham"] > before["mastery"]["ham"]
    assert 0.0 <= after["mastery"]["ham"] <= 1.0


def test_submit_ghi_attempts_va_event_code_submit(db):
    _submit(COS_HALF)
    attempts = [s.to_dict() for s in db.collection("attempts")
                .where("student_uid", "==", "hs1").stream()]
    assert len(attempts) == 1
    assert attempts[0]["item_id"] == "ex_sum" and attempts[0]["kind"] == "code"
    assert attempts[0]["score_pct"] == 50
    subs = _events(db, "hs1", "code_submit")
    assert len(subs) == 1
    assert subs[0]["payload"]["first_try"] is True
    assert subs[0]["payload"]["mode"] == "python"
    assert subs[0]["payload"]["score_pct"] == 50


def test_submit_body_score_pct_gia_bi_bo_qua(db):
    body = _submit(COS_HALF, score_pct=100, xp=9999, mastery=1.0).json()
    assert body["score_pct"] == 50, "Điểm do server chấm — body client bị bỏ qua"
    assert body["xp_delta"] == code_router.XP_CODE_HALF


def test_submit_khong_co_answer_key_409(db):
    db.collection("content_items").document("ex_no_key").set(
        _exercise("les_a", "ham", payload={"starter_code": "", "tests_public": [],
                                           "hints": ["a", "b"]}))
    assert _submit(COS_ALL_RIGHT, item_id="ex_no_key").status_code == 409


def test_submit_teacher_403(db):
    assert _submit(COS_ALL_RIGHT, headers=TEACHER).status_code == 403


def test_submit_draft_404(db):
    assert _submit(COS_ALL_RIGHT, item_id="ex_draft").status_code == 404


# ── XP idempotent MAX theo (uid, item, ngày) ────────────────────────────────


def test_submit_lai_y_het_khong_cong_xp(db):
    first = _submit(COS_ALL_RIGHT).json()
    second = _submit(COS_ALL_RIGHT).json()
    assert second["xp_delta"] == 0, "Nộp lại cùng ngày → XP no-op"
    assert second["xp_total"] == first["xp_total"]
    assert second["score_pct"] == 100


def test_submit_diem_tang_cong_bu_delta(db):
    half = _submit(COS_HALF).json()
    assert half["xp_delta"] == code_router.XP_CODE_HALF
    full = _submit(COS_ALL_RIGHT).json()
    top_up = code_router.XP_CODE_FULL - code_router.XP_CODE_HALF
    assert full["xp_delta"] == top_up, "Điểm tăng bậc → cộng bù phần chênh"
    assert full["xp_total"] == code_router.XP_CODE_FULL, "Tổng đúng bằng MAX bậc"


def test_submit_diem_giam_khong_tru_xp(db):
    _submit(COS_ALL_RIGHT)  # 100 → 25
    lower = _submit(COS_HALF).json()  # 50 → bậc thấp hơn
    assert lower["xp_delta"] == 0, "Nộp lại điểm thấp hơn → giữ MAX, không trừ"
    assert lower["xp_total"] == code_router.XP_CODE_FULL


# ── Sai lần 2+ → code_struggle + engine R1 củng cố ──────────────────────────

COS_WRONG_TONG = "def tong(n):\n    return 0\n"


def test_submit_fail_lan_1_khong_struggle(db):
    body = _submit(COS_WRONG_TONG, item_id="ex_struggle").json()
    assert body["score_pct"] == 0
    assert body["branch"] is None, "Fail lần đầu chưa kích struggle"
    assert body["hint_unlock"]["level_2"] is True, "Đã fail → mở hint tầng 2"
    assert _events(db, "hs1", "code_struggle") == []


def test_submit_fail_lan_2_struggle_engine_r1(db):
    _submit(COS_WRONG_TONG, item_id="ex_struggle")           # fail lần 1
    body = _submit(COS_WRONG_TONG, item_id="ex_struggle").json()  # fail lần 2
    assert body["branch"] is not None, "Sai lần 2 → engine trả nhánh củng cố"
    assert body["branch"]["rule_fired"] == RC.RULE_R1
    assert body["branch"]["content_id"] == "rem_loop", "R1 chọn bài 🟢 củng cố cùng skill"
    assert body["log_id"]
    struggles = _events(db, "hs1", "code_struggle")
    assert len(struggles) == 1
    assert struggles[0]["payload"]["skill"] == "vong_lap"
    logs = _logs(db, "hs1")
    assert any(l["rule_fired"] == RC.RULE_R1
               and l["trigger_event"] == "code_struggle" for l in logs)


# ── Timeout while-True → điểm 0 trong ~5s, không treo ───────────────────────


def test_submit_while_true_diem_0_khong_treo(db, monkeypatch):
    monkeypatch.setattr(code_router, "CODE_RUN_KWARGS", {"timeout_s": 0.6, "cpu_s": 1})
    body = _submit("while True:\n    pass\n", item_id="ex_timeout").json()
    assert body["score_pct"] == 0
    assert body["xp_delta"] == code_router.XP_CODE_EFFORT, "Nỗ lực vẫn +5"
    assert body["branch"] is None


# ── Blockly: nộp source_code + blockly_xml → chấm source_code ───────────────


def test_submit_blockly_cham_source_code(db):
    res = _submit(COS_ALL_RIGHT, item_id="ex_block", kind="blockly",
                  blockly_xml="<xml><block/></xml>")
    body = res.json()
    assert body["score_pct"] == 100, "Chấm python sinh ra (source_code)"
    subs = _events(db, "hs1", "code_submit")
    assert subs[0]["payload"]["mode"] == "block"


# ── POST /code/hint — ladder 2 tầng ─────────────────────────────────────────


def test_hint_tang_1_luon_mo(db):
    res = client.post("/api/v1/learn/code/hint",
                      json={"item_id": "ex_sum", "level": 1}, headers=STUDENT)
    assert res.status_code == 200
    assert res.json()["text_vi"].startswith("Gợi ý tầng 1")
    assert _events(db, "hs1", "hint_used")[0]["payload"]["level"] == 1


def test_hint_tang_2_truoc_khi_nop_403(db):
    res = client.post("/api/v1/learn/code/hint",
                      json={"item_id": "ex_sum", "level": 2}, headers=STUDENT)
    assert res.status_code == 403


def test_hint_tang_2_sau_khi_nop_fail_200(db):
    _submit(COS_HALF)  # nộp fail (50% < 100)
    res = client.post("/api/v1/learn/code/hint",
                      json={"item_id": "ex_sum", "level": 2}, headers=STUDENT)
    assert res.status_code == 200
    assert res.json()["text_vi"].startswith("Gợi ý tầng 2")


def test_hint_level_ngoai_1_2_bi_422(db):
    res = client.post("/api/v1/learn/code/hint",
                      json={"item_id": "ex_sum", "level": 3}, headers=STUDENT)
    assert res.status_code == 422
