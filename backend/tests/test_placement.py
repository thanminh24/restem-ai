"""P2 workstream B — Placement (specs/p2-personalization/spec.md, refs §3).

Phủ:
- Logic thuần (TDD): score_placement adaptive thô (chuẩn → leo khó / xuống dễ),
  "Em chưa học phần này" (khong_biet — không trừ điểm, init mastery thấp),
  skills_for_grade, build_paper (mỗi skill 2–3 câu, 10–15 phút).
- Seed loader: db/seed/placement_bank.json chứa CẢ câu + đáp án nhưng loader
  TÁCH — câu vào placement_bank, đáp án vào answer_keys (mẫu answer_keys P1).
- Router: GET /placement/questions?grade= KHÔNG lộ đáp án (grep), POST
  /placement/submit chấm SERVER từ answer_keys, init learner_profiles.mastery +
  n_obs + placement_done + event placement_done append-only, nộp lại làm lại
  từ đầu (ghi đè mastery).
"""
from __future__ import annotations


import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.reco import placement
from backend.reco.placement_router import router as placement_router
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore

# ── app thử nghiệm: mount đúng hợp đồng A (/api/v1/reco) ─────────────────────
# (A mount router thật trong backend/main.py; test B không phụ thuộc main.py
# để hai workstream không giẫm chân nhau.)


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(placement_router, prefix="/api/v1/reco")
    return app


client = TestClient(_make_app())

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
STUDENT2 = {"Authorization": "Bearer demo:hs2:hs2@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}

QUESTIONS_URL = "/api/v1/reco/placement/questions"
SUBMIT_URL = "/api/v1/reco/placement/submit"
RESULT_URL = "/api/v1/reco/placement/results"

# Chuỗi tuyệt đối không được xuất hiện trong JSON trả về học sinh
_FORBIDDEN_IN_RESPONSE = ("correct", "answerindex", "answer_index", "dap_an", "explain_vi")


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    return store


# ── helpers dựng dữ liệu logic thuần ─────────────────────────────────────────


def _q(qid: str, skill: str, difficulty: int, n_options: int = 3) -> dict:
    return {
        "id": qid,
        "skill": skill,
        "difficulty": difficulty,
        "prompt_vi": f"Câu hỏi {qid}?",
        "options_vi": [f"Phương án {i}" for i in range(n_options)],
    }


def _ladder(skill: str = "vong_lap") -> list[dict]:
    """Thang 3 câu một skill: dễ(1) / chuẩn(2) / khó(3)."""
    return [
        _q(f"{skill}_chuan", skill, placement.DIFF_CHUAN),
        _q(f"{skill}_kho", skill, placement.DIFF_KHO),
        _q(f"{skill}_de", skill, placement.DIFF_DE),
    ]


_KEYS = {"vong_lap_chuan": 0, "vong_lap_kho": 1, "vong_lap_de": 2}


def _ans(idx: int) -> dict:
    return {"answer_index": idx, "khong_biet": False}


_KHONG_BIET = {"answer_index": None, "khong_biet": True}


# ═════════════════════════════════════════════════════════════════════════════
# 1. Logic thuần — skills_for_grade
# ═════════════════════════════════════════════════════════════════════════════


def test_skills_for_grade_6_7_do_4_skill_giai_doan_a():
    """Lớp 6–7 (giai đoạn A Blockly): 4 skill tiên quyết tư duy."""
    for grade in (6, 7):
        skills = placement.skills_for_grade(grade)
        assert skills == ("thuat_toan", "vong_lap", "dieu_kien", "bien_so")


def test_skills_for_grade_8_9_do_4_skill_giai_doan_b():
    """Lớp 8–9 (giai đoạn B Python): thêm gỡ lỗi, bỏ tuần tự cơ bản."""
    for grade in (8, 9):
        skills = placement.skills_for_grade(grade)
        assert skills == ("vong_lap", "dieu_kien", "bien_so", "go_loi")


def test_skills_for_grade_ngoai_pham_vi_raise():
    for grade in (5, 10, 0):
        with pytest.raises(ValueError):
            placement.skills_for_grade(grade)


# ═════════════════════════════════════════════════════════════════════════════
# 2. Logic thuần — score_placement (adaptive thô: chuẩn → leo/xuống)
# ═════════════════════════════════════════════════════════════════════════════


def test_score_dung_chuan_dung_kho_init_cao():
    """Đúng câu chuẩn + leo lên đúng câu khó → mastery vững nền 0.7, n_obs=2.

    Câu dễ nằm NGOÀI đường đi (đã leo lên) — trả lời sai cũng không tính.
    """
    answers = {
        "vong_lap_chuan": _ans(0),
        "vong_lap_kho": _ans(1),
        "vong_lap_de": _ans(0),  # sai — nhưng ngoài đường đi
    }
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_VUNG == 0.7
    assert result["n_obs"] == 2
    assert result["khong_biet"] is False
    assert result["trang_thai"] == "dat"


def test_score_dung_chuan_sai_kho_init_dat():
    answers = {"vong_lap_chuan": _ans(0), "vong_lap_kho": _ans(0)}
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_DAT == 0.6
    assert result["n_obs"] == 2
    assert result["trang_thai"] == "dat"


def test_score_sai_chuan_dung_de_init_yeu():
    """Sai chuẩn → xuống câu dễ, đúng → 0.35 (khớp hồ sơ Minh: vong_lap 0.35)."""
    answers = {"vong_lap_chuan": _ans(2), "vong_lap_de": _ans(2)}
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_YEU == 0.35
    assert result["n_obs"] == 2
    assert result["trang_thai"] == "can_cung_co"


def test_score_sai_chuan_sai_de_init_hong():
    answers = {"vong_lap_chuan": _ans(2), "vong_lap_de": _ans(0)}
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_HONG == 0.2
    assert result["n_obs"] == 2
    assert result["trang_thai"] == "can_cung_co"


def test_score_khong_biet_cau_chuan_danh_dau_skill_trong():
    """"Em chưa học phần này" ở câu chuẩn: KHÔNG trừ điểm — mastery init thấp,
    n_obs=0, khong_biet=True; các câu sau của skill bị bỏ qua kể cả đúng."""
    answers = {"vong_lap_chuan": dict(_KHONG_BIET), "vong_lap_kho": _ans(1)}
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_KHONG_BIET == 0.1
    assert result["n_obs"] == 0
    assert result["khong_biet"] is True
    assert result["trang_thai"] == "chua_hoc"


def test_score_khong_tra_loi_gi_tinh_nhu_khong_biet():
    result = placement.score_placement(_ladder(), _KEYS, {})["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_KHONG_BIET
    assert result["n_obs"] == 0
    assert result["khong_biet"] is True


def test_score_dung_chuan_bo_qua_cau_kho_dung_lai_o_dat():
    """Đúng chuẩn nhưng bỏ qua/khong_biet câu khó → giữ 0.6 với 1 quan sát."""
    for second in ({}, {"vong_lap_kho": dict(_KHONG_BIET)}):
        answers = {"vong_lap_chuan": _ans(0), **second}
        result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
        assert result["mastery"] == placement.INIT_MASTERY_DAT
        assert result["n_obs"] == 1
        assert result["khong_biet"] is False


def test_score_answer_index_ngoai_pham_vi_tinh_la_sai_khong_exception():
    answers = {"vong_lap_chuan": _ans(99), "vong_lap_de": _ans(2)}
    result = placement.score_placement(_ladder(), _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_YEU  # sai chuẩn, đúng dễ


def test_score_thang_thieu_cau_kho_van_cham_duoc():
    """Bank chỉ có 2 câu (chuẩn + dễ): đúng chuẩn → dừng ở 0.6, n_obs=1."""
    ladder = [
        _q("vong_lap_chuan", "vong_lap", placement.DIFF_CHUAN),
        _q("vong_lap_de", "vong_lap", placement.DIFF_DE),
    ]
    answers = {"vong_lap_chuan": _ans(0)}
    result = placement.score_placement(ladder, _KEYS, answers)["vong_lap"]
    assert result["mastery"] == placement.INIT_MASTERY_DAT
    assert result["n_obs"] == 1


def test_xep_loai_tong():
    def _r(m, kb=False):
        return {"mastery": m, "n_obs": 2, "khong_biet": kb, "trang_thai": "x"}

    vung = {"a": _r(0.7), "b": _r(0.7)}
    chuan = {"a": _r(0.7), "b": _r(0.6)}
    hong_thap = {"a": _r(0.7), "b": _r(0.2)}
    hong_kb = {"a": _r(0.7), "b": _r(0.1, kb=True)}
    assert placement.xep_loai_tong(vung) == "vung_nen"
    assert placement.xep_loai_tong(chuan) == "dung_chuan"
    assert placement.xep_loai_tong(hong_thap) == "hong_nen"
    assert placement.xep_loai_tong(hong_kb) == "hong_nen"


# ═════════════════════════════════════════════════════════════════════════════
# 3. Logic thuần — build_paper (đề per-grade: mỗi skill [chuẩn, khó, dễ])
# ═════════════════════════════════════════════════════════════════════════════


def _bank_questions() -> list[dict]:
    return placement.load_bank_file()["questions"]


def test_build_paper_grade6_du_cau_thu_tu_chuan_kho_de():
    paper = placement.build_paper(_bank_questions(), 6)
    assert paper["grade"] == 6
    assert paper["skills"] == list(placement.skills_for_grade(6))
    assert len(paper["questions"]) == 12  # 4 skill × 3 câu
    # 10–15 phút (spec refs §3: placement 10–15 phút)
    assert 10 <= paper["est_minutes"] <= 15
    # thứ tự trong từng skill: chuẩn → khó → dễ (bắt đầu câu 🟡 của khối lớp)
    for skill in paper["skills"]:
        diffs = [q["difficulty"] for q in paper["questions"] if q["skill"] == skill]
        assert diffs == [placement.DIFF_CHUAN, placement.DIFF_KHO, placement.DIFF_DE]


def test_build_paper_grade8_dung_bo_skill_python():
    paper = placement.build_paper(_bank_questions(), 8)
    assert paper["skills"] == list(placement.skills_for_grade(8))
    assert {q["skill"] for q in paper["questions"]} == set(paper["skills"])


def test_build_paper_thieu_bac_chuan_raise():
    """Bank hỏng (skill không có câu chuẩn) → fail fast, không nuốt lỗi."""
    questions = [q for q in _bank_questions() if q["id"] != "p-loop-2"]
    with pytest.raises(ValueError):
        placement.build_paper(questions, 6)


def test_build_paper_thieu_bac_kho_van_ra_de_2_cau():
    """Thiếu câu khó → skill đó còn 2 câu (spec: mỗi skill 2–3 câu)."""
    questions = [q for q in _bank_questions() if q["id"] != "p-loop-3"]
    paper = placement.build_paper(questions, 6)
    vong_lap = [q for q in paper["questions"] if q["skill"] == "vong_lap"]
    assert len(vong_lap) == 2
    assert [q["difficulty"] for q in vong_lap] == [placement.DIFF_CHUAN, placement.DIFF_DE]


# ═════════════════════════════════════════════════════════════════════════════
# 4. Bank file + seed loader (tách câu / đáp án — mẫu answer_keys P1)
# ═════════════════════════════════════════════════════════════════════════════


def test_bank_file_hop_le_va_du_thang_do_kho():
    data = placement.load_bank_file()
    placement.validate_bank(data)  # không raise
    questions = data["questions"]
    keys = data["answer_keys"]
    assert len(questions) == len(keys)
    # mọi grade: mỗi skill đủ 3 bậc độ khó 1/2/3
    for grade in (6, 7, 8, 9):
        for skill in placement.skills_for_grade(grade):
            diffs = sorted(q["difficulty"] for q in questions if q["skill"] == skill)
            assert diffs == [1, 2, 3], f"skill {skill} thiếu bậc độ khó"
    # correct index nằm trong phạm vi options
    for q in questions:
        key = keys[q["id"]]["questions"][0]
        assert 0 <= key["correct"] < len(q["options_vi"])
        assert key["explain_vi"].strip() != ""


def test_validate_bank_phat_hien_cau_thieu_dap_an():
    data = placement.load_bank_file()
    data["answer_keys"].pop("p-loop-2")
    with pytest.raises(ValueError, match="p-loop-2"):
        placement.validate_bank(data)


def test_validate_bank_phat_hien_correct_ngoai_pham_vi():
    data = placement.load_bank_file()
    data["answer_keys"]["p-loop-2"]["questions"][0]["correct"] = 9
    with pytest.raises(ValueError, match="p-loop-2"):
        placement.validate_bank(data)


def test_seed_tach_cau_vao_placement_bank_dap_an_vao_answer_keys(db):
    counts = placement.seed_placement_bank(db)
    assert counts == {"questions": 15, "answer_keys": 15}
    bank_docs = {snap.id: snap.to_dict() for snap in db.collection("placement_bank").stream()}
    assert len(bank_docs) == 15
    # câu hỏi trong placement_bank TUYỆT ĐỐI không mang field đáp án
    banned_fields = {"correct", "answerIndex", "answer_index", "dap_an", "explain_vi", "answer"}
    for doc in bank_docs.values():
        assert not (set(doc) & banned_fields), f"lộ đáp án trong placement_bank: {doc}"
    # đáp án nằm ở answer_keys — đủ cho từng câu
    for qid in bank_docs:
        key = db.collection("answer_keys").document(qid).get()
        assert key.exists
        assert key.to_dict()["questions"][0]["correct"] >= 0


def test_seed_idempotent_khong_nhan_doi(db):
    placement.seed_placement_bank(db)
    placement.seed_placement_bank(db)
    assert sum(1 for _ in db.collection("placement_bank").stream()) == 15


# ═════════════════════════════════════════════════════════════════════════════
# 5. Router — GET /placement/questions
# ═════════════════════════════════════════════════════════════════════════════


def test_get_questions_yeu_cau_dang_nhap(db):
    assert client.get(f"{QUESTIONS_URL}?grade=6").status_code == 401


def test_get_questions_teacher_khong_co_quyen(db):
    assert client.get(f"{QUESTIONS_URL}?grade=6", headers=TEACHER).status_code == 403


def test_get_questions_thieu_grade_422(db):
    assert client.get(QUESTIONS_URL, headers=STUDENT).status_code == 422


def test_get_questions_grade_ngoai_pham_vi_422(db):
    assert client.get(f"{QUESTIONS_URL}?grade=12", headers=STUDENT).status_code == 422
    assert client.get(f"{QUESTIONS_URL}?grade=5", headers=STUDENT).status_code == 422


def test_get_questions_tra_de_grade6_va_tu_seed_bank(db):
    res = client.get(f"{QUESTIONS_URL}?grade=6", headers=STUDENT)
    assert res.status_code == 200
    body = res.json()
    assert body["grade"] == 6
    assert len(body["questions"]) == 12
    assert 10 <= body["est_minutes"] <= 15
    assert "em" in body["intro_vi"].lower()
    assert body["khong_biet_vi"] == "Em chưa học phần này"
    for q in body["questions"]:
        assert set(q.keys()) == {"id", "skill", "difficulty", "prompt_vi", "options_vi"}
        assert len(q["options_vi"]) >= 2
    # bank được tự seed vào collection khi trống (loader chạy server-side)
    assert sum(1 for _ in db.collection("placement_bank").stream()) == 15


def test_get_questions_json_khong_lo_dap_an(db):
    """Test grep theo spec: JSON đề KHÔNG chứa đáp án dưới mọi tên field."""
    res = client.get(f"{QUESTIONS_URL}?grade=8", headers=STUDENT)
    assert res.status_code == 200
    text = res.text.lower()
    for banned in _FORBIDDEN_IN_RESPONSE:
        assert banned not in text, f"lộ '{banned}' trong JSON đề placement"


# ═════════════════════════════════════════════════════════════════════════════
# 6. Router — POST /placement/submit (chấm server, init profile, idempotent)
# ═════════════════════════════════════════════════════════════════════════════


def _bank_keys() -> dict[str, int]:
    data = placement.load_bank_file()
    return {qid: key["questions"][0]["correct"] for qid, key in data["answer_keys"].items()}


def _paper_questions(grade: int) -> list[dict]:
    return placement.build_paper(_bank_questions(), grade)["questions"]


def _submit(answers: list[dict], grade: int = 6, headers: dict = STUDENT):
    return client.post(SUBMIT_URL, json={"grade": grade, "answers": answers}, headers=headers)


def _answers_all_correct(grade: int = 6) -> list[dict]:
    keys = _bank_keys()
    return [
        {"question_id": q["id"], "answer_index": keys[q["id"]]}
        for q in _paper_questions(grade)
    ]


def _answers_all_wrong(grade: int = 6) -> list[dict]:
    keys = _bank_keys()
    return [
        {"question_id": q["id"], "answer_index": (keys[q["id"]] + 1) % len(q["options_vi"])}
        for q in _paper_questions(grade)
    ]


def test_submit_yeu_cau_dang_nhap(db):
    res = client.post(SUBMIT_URL, json={"grade": 6, "answers": []})
    assert res.status_code == 401


def test_submit_grade_ngoai_pham_vi_422(db):
    assert _submit([], grade=12).status_code == 422


def test_submit_answer_thieu_ca_index_lan_khong_biet_422(db):
    res = _submit([{"question_id": "p-seq-1"}])
    assert res.status_code == 422


def test_submit_unknown_question_400(db):
    res = _submit([{"question_id": "cau_khong_ton_tai", "answer_index": 0}])
    assert res.status_code == 400


def test_submit_trung_question_id_400(db):
    res = _submit(
        [
            {"question_id": "p-seq-1", "answer_index": 0},
            {"question_id": "p-seq-1", "answer_index": 1},
        ]
    )
    assert res.status_code == 400


def test_submit_dung_het_init_mastery_vung(db):
    res = _submit(_answers_all_correct())
    assert res.status_code == 200
    body = res.json()
    assert body["placement_done"] is True
    assert body["xep_loai"] == "vung_nen"
    assert "em" in body["message_vi"].lower()  # giọng "em" (CLAUDE.md)
    for skill in placement.skills_for_grade(6):
        assert body["skills"][skill]["mastery"] == placement.INIT_MASTERY_VUNG
        assert body["skills"][skill]["n_obs"] == 2
        assert body["skills"][skill]["khong_biet"] is False

    # learner_profiles được server ghi
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert profile["placement_done"] is True
    assert profile["grade"] == 6
    for skill in placement.skills_for_grade(6):
        assert profile["mastery"][skill] == placement.INIT_MASTERY_VUNG
        assert profile["n_obs"][skill] == 2
    assert "T" in profile["updated_at"]  # ISO string

    # event placement_done append-only
    events = [
        s.to_dict()
        for s in db.collection("events").where("student_uid", "==", "hs1").stream()
    ]
    assert len(events) == 1
    assert events[0]["type"] == "placement_done"
    assert events[0]["payload"]["xep_loai"] == "vung_nen"
    assert "T" in events[0]["at"]


def test_result_round_trip_is_scoped_to_authenticated_student(db):
    submitted = _submit(_answers_all_correct())
    assert submitted.status_code == 200

    result = client.get(RESULT_URL, headers=STUDENT)
    assert result.status_code == 200
    body = result.json()
    assert body["placement_done"] is True
    assert body["grade"] == 6
    assert body["xep_loai"] == "vung_nen"
    assert body["skills"]["vong_lap"]["mastery"] == placement.INIT_MASTERY_VUNG

    other_student = client.get(RESULT_URL, headers=STUDENT2)
    assert other_student.status_code == 404


def test_submit_khong_biet_mot_skill_khong_tru_diem(db):
    """Đánh dấu 'Em chưa học phần này' cho vong_lap → mastery thấp, không phạt."""
    keys = _bank_keys()
    answers = []
    for q in _paper_questions(6):
        if q["skill"] == "vong_lap":
            answers.append({"question_id": q["id"], "khong_biet": True})
        else:
            answers.append({"question_id": q["id"], "answer_index": keys[q["id"]]})
    res = _submit(answers)
    assert res.status_code == 200
    body = res.json()
    assert body["skills"]["vong_lap"]["khong_biet"] is True
    assert body["skills"]["vong_lap"]["mastery"] == placement.INIT_MASTERY_KHONG_BIET
    assert body["skills"]["vong_lap"]["n_obs"] == 0
    assert body["xep_loai"] == "hong_nen"
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert profile["mastery"]["vong_lap"] == placement.INIT_MASTERY_KHONG_BIET
    assert profile["n_obs"]["vong_lap"] == 0


def test_submit_nop_lai_lam_lai_tu_dau_ghi_de_mastery(db):
    """Idempotent theo spec: nộp lại = làm lại từ đầu — ghi đè mastery/n_obs,
    events vẫn append-only (2 bản ghi)."""
    assert _submit(_answers_all_correct()).status_code == 200
    res2 = _submit(_answers_all_wrong())
    assert res2.status_code == 200
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    for skill in placement.skills_for_grade(6):
        assert profile["mastery"][skill] == placement.INIT_MASTERY_HONG
        assert profile["n_obs"][skill] == 2
    assert profile["placement_done"] is True
    events = [
        s.to_dict()
        for s in db.collection("events").where("student_uid", "==", "hs1").stream()
    ]
    assert len(events) == 2
    assert all(e["type"] == "placement_done" for e in events)


def test_submit_giu_nguyen_field_profile_ngoai_placement(db):
    """Ghi đè mastery placement nhưng KHÔNG phá field khác của learner_profiles."""
    db.collection("learner_profiles").document("hs1").set(
        {
            "mastery": {"ham": 0.9},
            "n_obs": {"ham": 7},
            "pace_sec_per_unit": 80,
            "pref_format": "video",
            "streak_days": 3,
        }
    )
    assert _submit(_answers_all_correct()).status_code == 200
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert profile["mastery"]["ham"] == 0.9  # skill ngoài placement giữ nguyên
    assert profile["n_obs"]["ham"] == 7
    assert profile["pace_sec_per_unit"] == 80
    assert profile["pref_format"] == "video"
    assert profile["streak_days"] == 3
    assert profile["mastery"]["vong_lap"] == placement.INIT_MASTERY_VUNG


def test_submit_response_khong_lo_dap_an(db):
    res = _submit(_answers_all_wrong())
    assert res.status_code == 200
    text = res.text.lower()
    for banned in _FORBIDDEN_IN_RESPONSE:
        assert banned not in text, f"lộ '{banned}' trong response submit"


def test_submit_hai_hoc_sinh_doc_lap(db):
    """Mỗi em một learner_profile riêng theo uid từ token."""
    assert _submit(_answers_all_correct(), headers=STUDENT).status_code == 200
    assert _submit(_answers_all_wrong(), headers=STUDENT2).status_code == 200
    p1 = db.collection("learner_profiles").document("hs1").get().to_dict()
    p2 = db.collection("learner_profiles").document("hs2").get().to_dict()
    assert p1["mastery"]["vong_lap"] == placement.INIT_MASTERY_VUNG
    assert p2["mastery"]["vong_lap"] == placement.INIT_MASTERY_HONG


def test_bank_json_cung_cap_du_dap_an_cho_moi_cau_trong_de(db):
    """Chấm được TOÀN BỘ đề mọi grade từ answer_keys server-side (không thiếu key)."""
    keys = _bank_keys()
    for grade in (6, 7, 8, 9):
        for q in _paper_questions(grade):
            assert q["id"] in keys
