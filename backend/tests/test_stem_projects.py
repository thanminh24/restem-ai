"""TDD thuần logic chấm dự án STEM 50/30/20 + chặn concept_tags + content_gap.

Không chạm DB/đồng hồ — chỉ các hàm thuần trong backend.stem.projects.
"""
from __future__ import annotations

from backend.stem import constants as K
from backend.stem import projects as P


# ── Dữ liệu dự án mẫu (khớp schema stem_projects.json) ───────────────────────

XE = {
    "id": "xe-do-choi", "title_vi": "Xe đồ chơi",
    "difficulty": "trung_binh", "age_min": 9, "age_max": 15,
    "materials": {"plastic_bottle": 1, "aluminum_caps": 4},
    "concept_tags": ["vong_lap", "su_kien_block"],
    "safety_warnings": ["Cẩn thận que xiên nhọn."],
    "extra_need": ["que xiên", "dây thun"],
}
DEN = {
    "id": "den-ngu-chai", "title_vi": "Đèn ngủ",
    "difficulty": "de", "age_min": 8, "age_max": 15,
    "materials": {"plastic_bottle": 1},
    "concept_tags": ["vong_lap", "dieu_kien"],
    "safety_warnings": ["Nhờ người lớn khi cắt."],
    "extra_need": ["đèn LED nhỏ", "giấy màu"],
}


# ── age_from_grade / build_counts ────────────────────────────────────────────


def test_age_from_grade_variants():
    assert P.age_from_grade(3) == 8            # lớp 3 ~ 8 tuổi
    assert P.age_from_grade("Lớp 8") == 13
    assert P.age_from_grade(None) is None
    assert P.age_from_grade("mẫu giáo") is None
    assert P.age_from_grade(True) is None       # bool không phải khối lớp


def test_build_counts_from_list_and_dicts():
    assert P.build_counts(["plastic_bottle", "plastic_bottle"]) == {"plastic_bottle": 2}
    assert P.build_counts([{"key": "aluminum_caps", "count": 4}]) == {"aluminum_caps": 4}
    assert P.build_counts({"cardboard": 3}) == {"cardboard": 3}
    # phần tử bẩn bị bỏ qua, count mặc định 1
    assert P.build_counts([{"key": "foil"}, {"bad": 1}, ""]) == {"foil": 1}


# ── 50 vật liệu ──────────────────────────────────────────────────────────────


def test_score_material_full_and_partial():
    # đủ cả 2 vật liệu bắt buộc → full 50
    assert P.score_material(XE, {"plastic_bottle": 2, "aluminum_caps": 4}) == 50
    # chỉ 1/2 nhóm đủ số lượng → 25
    assert P.score_material(XE, {"plastic_bottle": 1, "aluminum_caps": 2}) == 25
    # không đủ số lượng nắp (cần 4) → nhóm đó không tính
    assert P.score_material(XE, {"plastic_bottle": 5}) == 25
    # không có gì → 0
    assert P.score_material(XE, {}) == 0


# ── 30 tuổi ──────────────────────────────────────────────────────────────────


def test_score_age_in_range_tolerance_out():
    assert P.score_age(XE, {"grade": 8}) == 30      # 13 tuổi trong [9,15]
    assert P.score_age(XE, {"grade": 3}) == 15      # 8 tuổi = age_min-1 → nới
    assert P.score_age(XE, {"grade": 1}) == 0       # 6 tuổi ngoài biên
    assert P.score_age(XE, {}) == 30                # không rõ tuổi → trung tính


# ── 20 kinh nghiệm ───────────────────────────────────────────────────────────


def test_score_experience_levels():
    # dự án trung_binh (mức 2)
    assert P.score_experience(XE, {"steamExp": "Trung bình"}) == 20   # 2 <= 2
    assert P.score_experience(XE, {"steamExp": "Cơ bản"}) == 10       # diff = exp+1
    assert P.score_experience(XE, {"steamExp": "Thành thạo"}) == 20   # 2 <= 3
    assert P.score_experience(XE, {}) == 20                            # không rõ → trung tính
    # dự án khó (mức 3) với người mới (mức 1) → cách 2 bậc → 0
    kho = {**XE, "difficulty": "kho"}
    assert P.score_experience(kho, {"steamExp": "Chưa từng"}) == 0


def test_score_project_total_is_50_30_20_sum():
    profile = {"grade": 8, "steamExp": "Cơ bản"}
    counts = {"plastic_bottle": 2, "aluminum_caps": 4}
    breakdown = P.score_project(XE, counts, profile)
    assert breakdown == {"material": 50, "age": 30, "experience": 10, "total": 90}
    assert breakdown["total"] == (
        breakdown["material"] + breakdown["age"] + breakdown["experience"]
    )
    assert 0 <= breakdown["total"] <= (K.W_MATERIAL + K.W_AGE + K.W_EXPERIENCE)


# ── CHẶN theo concept_tags bài đang học ──────────────────────────────────────


def test_match_blocks_projects_without_lesson_tag_overlap():
    # bài học tag ["dieu_kien"] → chỉ DEN giao (DEN có dieu_kien), XE bị loại.
    results, gap = P.match_projects([XE, DEN], ["dieu_kien"], {"plastic_bottle": 1}, {})
    assert gap is False
    ids = [r["project"]["id"] for r in results]
    assert ids == ["den-ngu-chai"]
    assert results[0]["matched_tags"] == ["dieu_kien"]


def test_match_keeps_multiple_and_sorts_by_score():
    # cả hai giao tag vong_lap; xếp theo điểm giảm dần.
    counts = {"plastic_bottle": 2, "aluminum_caps": 4}
    profile = {"grade": 12}
    results, gap = P.match_projects([XE, DEN], ["vong_lap"], counts, profile)
    assert gap is False
    scores = [r["score"] for r in results]
    assert scores == sorted(scores, reverse=True)
    assert {r["project"]["id"] for r in results} == {"xe-do-choi", "den-ngu-chai"}


# ── content_gap fallback ─────────────────────────────────────────────────────


def test_match_content_gap_when_no_tag_overlap():
    # bài học tag ["chuoi_ky_tu"] — KHÔNG dự án nào có → fallback toàn bộ + gap.
    results, gap = P.match_projects([XE, DEN], ["chuoi_ky_tu"], {"plastic_bottle": 1}, {})
    assert gap is True
    assert len(results) == 2                      # vẫn hiện theo điểm
    assert all(r["matched_tags"] == [] for r in results)


def test_match_content_gap_when_lesson_tags_empty():
    results, gap = P.match_projects([XE, DEN], [], {"plastic_bottle": 1}, {})
    assert gap is True
    assert len(results) == 2


# ── Cảnh báo an toàn ─────────────────────────────────────────────────────────


def test_safety_warnings_include_adult_supervision_for_danger_tools():
    den_led = {**DEN, "extra_need": ["đèn LED nhỏ", "pin", "giấy màu"]}
    warnings = P.project_safety_warnings(den_led)
    assert any("Nhờ người lớn" in w for w in warnings)      # cảnh báo gốc
    assert any("pin" in w.lower() for w in warnings)         # pin → cần giám sát
