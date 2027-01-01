"""Test pipeline ①–⑥ (SPEC P1) — DEMO_MODE + DemoFirestore in-memory.

Mọi lời gọi Gemini mock qua ``llm_cache.generate_with_cache``; RIÊNG
``test_llm_step2_giao_an_real_gemini`` gọi Gemini THẬT (marker ``llm``,
skip khi không có key trong env).
"""
from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

import backend.shared.firestore_client as fsc
from backend.content import llm_cache, pipeline
from backend.content.schemas import PipelineRequirements
from backend.shared.auth import CurrentUser
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore

CONTENT_USER = CurrentUser(uid="ct1", email="content1@example.com", role="content")

LESSON_ID = "les_vong_lap"


@pytest.fixture()
def db(monkeypatch):
    """DemoFirestore mới tinh cho từng test — mọi get_db() đều trỏ vào đây."""
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    store.collection("lessons").document(LESSON_ID).set(
        {
            "course_id": "course_nhap_mon",
            "title_vi": "Vòng lặp",
            "concept_tags": ["vong_lap", "bien_so"],
            "prerequisites": [],
            "status": "published",
            "created_at": "2026-07-18T00:00:00+00:00",
        }
    )
    return store


def _requirements(**overrides) -> PipelineRequirements:
    base = dict(
        grade="6",
        subject="Tin học",
        muc_tieu_vi="Học sinh hiểu vòng lặp for và biến đếm",
        duration_min=45,
        lesson_id=LESSON_ID,
        so_cau_quiz=2,
        so_trac_nghiem=1,
        so_tu_luan=1,
    )
    base.update(overrides)
    return PipelineRequirements(**base)


# ── Fake Gemini theo template (dispatch trên nội dung prompt) ────────────────

_FAKE_GIAO_AN = {
    "origin": "ai_draft",
    "khung_cong_van": "5512",
    "ten_bai": "Vòng lặp trong lập trình",
    "khoi_lop": "6",
    "mon": "Tin học",
    "thoi_luong": "45 phút",
    "muc_tieu": {"kien_thuc": ["Hiểu for"], "nang_luc": ["Tư duy"], "pham_chat": ["Chăm chỉ"]},
    "thiet_bi_hoc_lieu": ["Máy chiếu"],
    "tien_trinh": [
        {"ten_hoat_dong": f"Hoạt động {i}", "muc_tieu": "…", "noi_dung": "…",
         "san_pham": "…", "to_chuc_thuc_hien": "…", "thoi_gian_phut": 10}
        for i in range(1, 5)
    ],
}

_FAKE_SUMMARY = {
    "origin": "ai_draft",
    "dan_y": ["Vòng lặp giúp lặp lại việc", "Biến đếm đếm số lần", "Ví dụ xếp hàng chào cờ"],
    "keywords": [
        {"tu_khoa": "vòng lặp", "giai_thich": "Lặp lại một việc nhiều lần",
         "concept_tag": "vong_lap", "tag_de_xuat": None},
        {"tu_khoa": "biến đếm", "giai_thich": "Biến đếm số lần lặp",
         "concept_tag": "bien_so", "tag_de_xuat": None},
    ],
}

_FAKE_SLIDES = {
    "origin": "ai_draft",
    "ten_bai": "Vòng lặp",
    "slides": [
        {"so_thu_tu": 1, "tieu_de": "Mở đầu", "gach_dau_dong": ["Câu hỏi gợi mở"],
         "goi_y_hinh": "Hàng học sinh chào cờ", "loi_giang": "…", "concept_tag": "vong_lap"},
        {"so_thu_tu": 2, "tieu_de": "Vòng lặp là gì", "gach_dau_dong": ["Lặp lại", "Biến đếm"],
         "goi_y_hinh": "Sơ đồ", "loi_giang": "…", "concept_tag": "vong_lap"},
    ],
}

_FAKE_QUIZ = {
    "origin": "ai_draft",
    "quiz": [
        {"cau_hoi": "Vòng lặp for dùng để làm gì?",
         "lua_chon": ["Lặp lại", "Rẽ nhánh", "Khai báo", "In ra"],
         "dap_an_dung": 0, "giai_thich": "for giúp lặp lại em nhé",
         "concept_tag": "vong_lap",
         "distractor_tags": {"1": "nham_re_nhanh", "2": "nham_khai_bao", "3": "nham_lenh_in"}},
        {"cau_hoi": "Biến đếm i tăng thế nào?",
         "lua_chon": ["Giảm 1", "Tăng 1", "Không đổi", "Nhân đôi"],
         "dap_an_dung": "B", "giai_thich": "i tăng 1 sau mỗi lần lặp",
         "concept_tag": "bien_so",
         "distractor_tags": {"0": "nham_bien_dem", "2": "quen_khoi_tao", "3": "nham_nhan_doi"}},
    ],
    "phieu_bai_tap": {
        "trac_nghiem": [
            {"cau_hoi": "for i in range(3) lặp mấy lần?", "lua_chon": ["2", "3", "4", "5"],
             "dap_an_dung": 1, "concept_tag": "vong_lap"}
        ],
        "tu_luan": [
            {"de_bai": "Viết vòng lặp in 5 lần chữ ReSTEM AI",
             "goi_y_cham": ["Dùng for", "range(5)", "print trong thân lặp"],
             "concept_tag": "vong_lap"}
        ],
    },
}

_FAKE_SCRIPT = {
    "origin": "ai_draft",
    "tong_thoi_luong_giay": 95,
    "phan_doan": [
        {"loai": "hook", "loi_doc": "Các em đã bao giờ xếp hàng chào cờ chưa?",
         "thoi_luong_giay": 8, "slide_so": 1},
        {"loai": "y_chinh", "loi_doc": "Vòng lặp giúp máy tính lặp lại một việc nhiều lần.",
         "thoi_luong_giay": 25, "slide_so": 2},
        {"loai": "chot", "loi_doc": "Giờ các em thử làm quiz nhé!",
         "thoi_luong_giay": 10, "slide_so": 2},
    ],
}

_FAKE_BIEN_THE = {
    "origin": "ai_draft",
    "goc_id": "goc",
    "concept_tag": "vong_lap",
    "bien_the": [
        {"difficulty": "cung_co", "grade": "6",
         "de_bai": "Em đếm số bạn trong tổ bằng vòng lặp.",
         "goi_y": ["Đếm từng bạn một"], "dap_an": "Dùng for đếm từ 1 đến hết tổ"},
        {"difficulty": "thu_thach", "grade": "6",
         "de_bai": "Vì sao vòng lặp cần điều kiện dừng?",
         "goi_y": [], "dap_an": "Không có điều kiện dừng sẽ lặp vô hạn"},
    ],
}


def _fake_llm_factory(calls: list[str]):
    async def _fake(prompt: str) -> str:
        calls.append(prompt)
        # Dispatch theo header duy nhất của template (tránh khớp nhầm các
        # tham chiếu chéo kiểu "JSON output bước ④" trong template ⑤a/⑤b/⑤c).
        if "NHIỆM VỤ (bước ②" in prompt:
            return json.dumps(_FAKE_GIAO_AN, ensure_ascii=False)
        if "NHIỆM VỤ (bước ④" in prompt:
            return json.dumps(_FAKE_SUMMARY, ensure_ascii=False)
        if "NHIỆM VỤ (bước ⑤a" in prompt:
            return json.dumps(_FAKE_SLIDES, ensure_ascii=False)
        if "NHIỆM VỤ (bước ⑤b" in prompt:
            return json.dumps(_FAKE_QUIZ, ensure_ascii=False)
        if "NHIỆM VỤ (bước ⑤c" in prompt:
            return json.dumps(_FAKE_SCRIPT, ensure_ascii=False)
        if "NHIỆM VỤ (bước ⑥" in prompt:
            return json.dumps(_FAKE_BIEN_THE, ensure_ascii=False)
        raise AssertionError(f"Prompt không nhận diện được: {prompt[:120]}")

    return _fake


@pytest.fixture()
def mock_llm(monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(llm_cache, "generate_with_cache", _fake_llm_factory(calls))
    return calls


def _advance_to(run_id: str, target_step: int, body=None):
    run = None
    for _ in range(target_step - 1):
        run = asyncio.run(pipeline.advance_run(run_id, CONTENT_USER, body))
    return run


# ── ① tạo run ────────────────────────────────────────────────────────────────


def test_create_run_writes_s1_done(db):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    assert run["current_step"] == 1
    assert run["steps"]["s1"]["status"] == "done"
    assert run["steps"]["s1"]["finished_at"]
    assert run["item_ids"] == []
    # Ghi thật vào Firestore
    saved = db.collection("pipeline_runs").document(run["id"]).get().to_dict()
    assert saved["created_by"] == "ct1"


def test_create_run_unknown_lesson_404(db):
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(
            pipeline.create_run(_requirements(lesson_id="les_khong_ton_tai"), created_by="ct1")
        )
    assert excinfo.value.status_code == 404


# ── ②③④ ─────────────────────────────────────────────────────────────────────


def test_advance_step2_generates_giao_an(db, mock_llm):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    out = asyncio.run(pipeline.advance_run(run["id"], CONTENT_USER))
    assert out["current_step"] == 2
    assert out["steps"]["s2"]["status"] == "done"
    assert out["giao_an"]["origin"] == "ai_draft"
    assert len(out["giao_an"]["tien_trinh"]) == 4


def test_advance_step3_accepts_edited_giao_an(db, mock_llm):
    from backend.content.schemas import AdvanceRequest

    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    asyncio.run(pipeline.advance_run(run["id"], CONTENT_USER))
    edited = {**_FAKE_GIAO_AN, "ten_bai": "Vòng lặp (GV đã sửa)"}
    out = asyncio.run(
        pipeline.advance_run(run["id"], CONTENT_USER, AdvanceRequest(giao_an=edited))
    )
    assert out["current_step"] == 3
    assert out["giao_an"]["ten_bai"] == "Vòng lặp (GV đã sửa)"


def test_advance_step4_summarize_whitelist(db, mock_llm):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    out = _advance_to(run["id"], 4)
    assert out["current_step"] == 4
    tags = [kw["concept_tag"] for kw in out["dan_y_keywords"]["keywords"]]
    assert tags == ["vong_lap", "bien_so"]


# ── ⑤ song song + tách answer key + render job ──────────────────────────────


def test_advance_step5_creates_items_and_separates_answers(db, mock_llm):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    out = _advance_to(run["id"], 5)
    assert out["current_step"] == 5
    assert len(out["item_ids"]) == 4  # slide + quiz + exercise + video

    items = {
        doc.id: doc.to_dict()
        for doc in db.collection("content_items").stream()
    }
    types = sorted(i["type"] for i in items.values())
    assert types == ["exercise", "quiz", "slide", "video"]

    # Bất biến: KHÔNG đáp án trong payload — đáp án ở answer_keys
    quiz_id = next(i for i, d in items.items() if d["type"] == "quiz")
    quiz_payload = json.dumps(items[quiz_id]["payload"], ensure_ascii=False)
    assert "dap_an" not in quiz_payload
    assert "giai_thich" not in quiz_payload

    key = db.collection("answer_keys").document(quiz_id).get().to_dict()
    assert [q["correct"] for q in key["questions"]] == [0, 1]  # "B" đã normalize → 1
    assert key["questions"][0]["explain_vi"].startswith("for giúp lặp lại")

    ex_id = next(i for i, d in items.items() if d["type"] == "exercise")
    ex_key = db.collection("answer_keys").document(ex_id).get().to_dict()
    assert ex_key["questions"][0]["correct"] == 1
    assert ex_key["questions"][1]["correct"] is None  # tự luận
    assert "Dùng for" in ex_key["questions"][1]["explain_vi"]

    # Mọi item đều draft + origin ai_draft + có b5
    for data in items.values():
        assert data["status"] == "draft"
        assert data["origin"] == "ai_draft"
        assert data["pipeline_timestamps"]["b5_generated_at"]

    # ⑤c′ — render job queued cho video item (hợp đồng worker B)
    jobs = [d.to_dict() for d in db.collection("render_jobs").stream()]
    assert len(jobs) == 1
    video_id = next(i for i, d in items.items() if d["type"] == "video")
    assert jobs[0]["item_id"] == video_id
    assert jobs[0]["status"] == "queued"
    assert jobs[0]["slide_texts"]

    # asyncio.gather 3 lời gọi ⑤ (a/b/c) — đủ 3 prompt trong lượt advance cuối
    step5_prompts = [p for p in mock_llm if "NHIỆM VỤ (bước ⑤" in p]
    assert len(step5_prompts) == 3


# ── ⑥ biến thể ───────────────────────────────────────────────────────────────


def test_advance_step6_variants(db, mock_llm):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    out = _advance_to(run["id"], 6)
    assert out["current_step"] == 6
    # 4 items ⑤ + (quiz, exercise) × 2 biến thể = 8
    assert len(out["item_ids"]) == 8

    items = {d.id: d.to_dict() for d in db.collection("content_items").stream()}
    variants = {
        i: d for i, d in items.items()
        if d["variant"]["difficulty"] in ("cung_co", "thu_thach")
    }
    assert len(variants) == 4
    for item_id, data in variants.items():
        payload_str = json.dumps(data["payload"], ensure_ascii=False)
        assert "dap_an" not in payload_str  # đáp án biến thể cũng tách
        key = db.collection("answer_keys").document(item_id).get().to_dict()
        assert key["questions"][0]["correct"]
        assert data["pipeline_timestamps"]["b6_variants_at"]

    # b6 cũng được ghi lên items ⑤ gốc
    chuan_quiz = next(
        d for d in items.values()
        if d["type"] == "quiz" and d["variant"]["difficulty"] == "chuan"
    )
    assert chuan_quiz["pipeline_timestamps"]["b6_variants_at"]


def test_advance_past_step6_rejected(db, mock_llm):
    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    _advance_to(run["id"], 6)
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(pipeline.advance_run(run["id"], CONTENT_USER))
    assert excinfo.value.status_code == 400
    assert "review/submit" in str(excinfo.value.detail)


# ── Lỗi parse → step error + văn bản thô, KHÔNG nuốt ────────────────────────


def test_step2_parse_failure_marks_error_and_returns_raw(db, monkeypatch):
    async def _garbage(prompt: str) -> str:
        return "hôm nay trời đẹp, không JSON gì cả"

    monkeypatch.setattr(llm_cache, "generate_with_cache", _garbage)
    deleted: list[str] = []

    async def _fake_invalidate(prompt: str) -> None:
        deleted.append(prompt)

    monkeypatch.setattr(llm_cache, "invalidate_prompt", _fake_invalidate)

    run = asyncio.run(pipeline.create_run(_requirements(), created_by="ct1"))
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(pipeline.advance_run(run["id"], CONTENT_USER))
    assert excinfo.value.status_code == 502
    assert "trời đẹp" in excinfo.value.detail["raw_text"]

    saved = db.collection("pipeline_runs").document(run["id"]).get().to_dict()
    assert saved["steps"]["s2"]["status"] == "error"
    assert saved["current_step"] == 1  # chưa qua bước — advance lại được
    assert deleted  # cache đã xoá để "Tạo lại" gọi model thật


# ── Cache content-hash ───────────────────────────────────────────────────────


def test_llm_cache_hit_skips_api(db, monkeypatch):
    calls = {"n": 0}

    class _FakeClient:
        available = True

        async def generate(self, prompt):
            calls["n"] += 1
            return '{"ok": true}'

    import backend.content.llm_cache as lc

    monkeypatch.setattr(
        "backend.shared.gemini_client.get_gemini_client", lambda: _FakeClient()
    )
    r1 = asyncio.run(lc.generate_with_cache("prompt giống hệt"))
    r2 = asyncio.run(lc.generate_with_cache("prompt giống hệt"))
    assert r1 == r2 == '{"ok": true}'
    assert calls["n"] == 1  # lần 2 hit cache, không gọi API

    key = lc.cache_key(settings.gemini_model_name, "prompt giống hệt")
    assert db.collection("llm_cache").document(key).get().exists


# ── Integration THẬT: bước ② với Gemini pool 4 key ──────────────────────────


@pytest.mark.llm
@pytest.mark.skipif(
    not settings.gemini_api_keys, reason="Không có GEMINI_API_KEYS trong env — bỏ qua test LLM thật"
)
def test_llm_step2_giao_an_real_gemini(db):
    """1 lời gọi Gemini THẬT (bước ② requirements nhỏ) — kiểm parse + guardrails."""
    from backend.shared.gemini_client import reset_gemini_client

    reset_gemini_client()
    run = asyncio.run(
        pipeline.create_run(
            _requirements(muc_tieu_vi="Học sinh lớp 6 hiểu vòng lặp for qua ví dụ xếp hàng"),
            created_by="ct1",
        )
    )
    out = asyncio.run(pipeline.advance_run(run["id"], CONTENT_USER))
    assert out["steps"]["s2"]["status"] == "done"
    giao_an = out["giao_an"]
    assert giao_an["origin"] == "ai_draft"
    assert giao_an["tien_trinh"], "Giáo án thật phải có tiến trình hoạt động"
    assert giao_an.get("ten_bai")
