"""P5 workstream C — test thuần logic validator seed STEM (db/**).

Chạy riêng (KHÔNG nằm trong testpaths=backend/tests nên không đụng bộ 590):
    .venv/bin/python -m pytest db/seed/test_p5_stem_seed.py -q

Phủ (fail-fast, KHÔNG nuốt lỗi):
  - _validate_stem_projects: 11 vật liệu, 7 dự án, materials⊆danh mục, age,
    difficulty, steps/safety không rỗng, concept_tags⊆whitelist, ≥2 dự án
    giao concept_tags bài vòng lặp;
  - _validate_stem_praise_templates: 5 template published, text_vi không rỗng,
    cấm điểm số x/y;
  - seed thật stem_projects.json + stem_praise_templates.json PHẢI xanh.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
STEM_PROJECTS_FILE = REPO_ROOT / "db" / "seed" / "stem_projects.json"
STEM_PRAISE_FILE = REPO_ROOT / "db" / "seed" / "stem_praise_templates.json"
COURSE_FILE = REPO_ROOT / "db" / "seed" / "course_nhap_mon_lap_trinh.json"


def _seed_mod():
    spec = importlib.util.spec_from_file_location(
        "emulator_seed_p5_under_test", REPO_ROOT / "db" / "seed" / "emulator_seed.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEED = _seed_mod()

# Tag bài vòng lặp thật của khóa pilot (để test validator giao nhau).
LOOP_TAGS = {"vong_lap", "vong_lap_long"}


def _good_projects():
    """Bộ 2 dự án tối thiểu hợp lệ (≥2 giao bài vòng lặp)."""
    return {
        "materials": [
            {"key": f"m{i}", "label_vi": f"Vật liệu {i}"} for i in range(11)
        ],
        "projects": [
            {
                "id": "p1",
                "title_vi": "Dự án 1",
                "difficulty": "de",
                "age_min": 8,
                "age_max": 12,
                "materials": {"m0": 1},
                "concept_tags": ["vong_lap", "dieu_kien"],
                "steps": ["Bước 1", "Bước 2"],
                "safety_warnings": ["Nhờ người lớn hỗ trợ."],
            },
            {
                "id": "p2",
                "title_vi": "Dự án 2",
                "difficulty": "trung_binh",
                "age_min": 9,
                "age_max": 15,
                "materials": {"m1": 2},
                "concept_tags": ["vong_lap"],
                "steps": ["Bước 1"],
                "safety_warnings": ["Cẩn thận khi cắt."],
            },
        ]
        + [
            {
                "id": f"pf{i}",
                "title_vi": f"Dự án phụ {i}",
                "difficulty": "de",
                "age_min": 7,
                "age_max": 13,
                "materials": {"m2": 1},
                "concept_tags": ["su_kien_block"],
                "steps": ["Bước 1"],
                "safety_warnings": ["An toàn."],
            }
            for i in range(5)
        ],
    }


# --- happy path -------------------------------------------------------------

def test_projects_hop_le():
    data = _good_projects()
    SEED._validate_stem_projects(data, LOOP_TAGS)  # không ném


# --- fail-fast: vật liệu / dự án ---------------------------------------------

def test_sai_so_vat_lieu_bi_chan():
    data = _good_projects()
    data["materials"] = data["materials"][:10]
    with pytest.raises(ValueError, match="11 vật liệu"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_sai_so_du_an_bi_chan():
    data = _good_projects()
    data["projects"] = data["projects"][:6]
    with pytest.raises(ValueError, match="7 dự án"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_material_key_trung_bi_chan():
    data = _good_projects()
    data["materials"][1]["key"] = data["materials"][0]["key"]
    with pytest.raises(ValueError, match="trùng"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_du_an_id_trung_bi_chan():
    data = _good_projects()
    data["projects"][1]["id"] = data["projects"][0]["id"]
    with pytest.raises(ValueError, match="id trùng"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_material_ngoai_danh_muc_bi_chan():
    data = _good_projects()
    data["projects"][0]["materials"] = {"khong_co": 1}
    with pytest.raises(ValueError, match="ngoài danh mục"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_so_luong_vat_lieu_am_bi_chan():
    data = _good_projects()
    data["projects"][0]["materials"] = {"m0": 0}
    with pytest.raises(ValueError, match="≥ 1"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_age_min_lon_hon_max_bi_chan():
    data = _good_projects()
    data["projects"][0]["age_min"] = 15
    data["projects"][0]["age_max"] = 8
    with pytest.raises(ValueError, match="age_min"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_difficulty_la_bi_chan():
    data = _good_projects()
    data["projects"][0]["difficulty"] = "sieu_kho"
    with pytest.raises(ValueError, match="difficulty"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_steps_rong_bi_chan():
    data = _good_projects()
    data["projects"][0]["steps"] = []
    with pytest.raises(ValueError, match="steps"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_safety_warnings_rong_bi_chan():
    data = _good_projects()
    data["projects"][0]["safety_warnings"] = []
    with pytest.raises(ValueError, match="safety_warnings"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_concept_tag_ngoai_whitelist_bi_chan():
    data = _good_projects()
    data["projects"][0]["concept_tags"] = ["loop"]  # tag bịa
    with pytest.raises(ValueError, match="ngoài whitelist"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


def test_thieu_giao_bai_vong_lap_bi_chan():
    data = _good_projects()
    # bỏ hết vong_lap khỏi mọi dự án → không dự án nào giao bài vòng lặp
    for proj in data["projects"]:
        proj["concept_tags"] = ["su_kien_block"]
    with pytest.raises(ValueError, match="bài vòng"):
        SEED._validate_stem_projects(data, LOOP_TAGS)


# --- praise templates -------------------------------------------------------

def _good_praise():
    return {
        "praise_templates": [
            {
                "id": f"praise_{i}",
                "type": "praise_template",
                "status": "published",
                "origin": "human",
                "title_vi": f"Lời khen {i}",
                "variant": {"difficulty": "chuan"},
                "skill": [],
                "payload": {"text_vi": f"Em làm tốt lắm số {i}!"},
            }
            for i in range(5)
        ]
    }


def test_praise_hop_le():
    SEED._validate_stem_praise_templates(_good_praise())  # không ném


def test_praise_sai_so_luong_bi_chan():
    data = _good_praise()
    data["praise_templates"] = data["praise_templates"][:4]
    with pytest.raises(ValueError, match="5"):
        SEED._validate_stem_praise_templates(data)


def test_praise_khong_published_bi_chan():
    data = _good_praise()
    data["praise_templates"][0]["status"] = "draft"
    with pytest.raises(ValueError, match="published"):
        SEED._validate_stem_praise_templates(data)


def test_praise_sai_type_bi_chan():
    data = _good_praise()
    data["praise_templates"][0]["type"] = "quiz"
    with pytest.raises(ValueError, match="praise_template"):
        SEED._validate_stem_praise_templates(data)


def test_praise_thieu_text_vi_bi_chan():
    data = _good_praise()
    data["praise_templates"][0]["payload"] = {"text_vi": "  "}
    with pytest.raises(ValueError, match="text_vi"):
        SEED._validate_stem_praise_templates(data)


def test_praise_co_diem_so_bi_chan():
    data = _good_praise()
    data["praise_templates"][0]["payload"]["text_vi"] = "Em đạt 9/10, giỏi quá!"
    with pytest.raises(ValueError, match="điểm số"):
        SEED._validate_stem_praise_templates(data)


def test_praise_id_trung_bi_chan():
    data = _good_praise()
    data["praise_templates"][1]["id"] = data["praise_templates"][0]["id"]
    with pytest.raises(ValueError, match="id trùng"):
        SEED._validate_stem_praise_templates(data)


# --- seed thật ---------------------------------------------------------------

def test_seed_that_stem_projects_hop_le():
    data = json.loads(STEM_PROJECTS_FILE.read_text(encoding="utf-8"))
    course = json.loads(COURSE_FILE.read_text(encoding="utf-8"))
    loop_tags: set[str] = set()
    for lesson in course["lessons"]:
        tags = set(lesson.get("concept_tags", []))
        if "vong_lap" in tags:
            loop_tags |= tags
    assert loop_tags, "course seed thiếu lesson vòng lặp"
    SEED._validate_stem_projects(data, loop_tags)  # PHẢI xanh
    assert len(data["projects"]) == SEED.STEM_PROJECT_COUNT
    assert len(data["materials"]) == SEED.STEM_MATERIAL_COUNT


def test_seed_that_praise_templates_hop_le():
    data = json.loads(STEM_PRAISE_FILE.read_text(encoding="utf-8"))
    SEED._validate_stem_praise_templates(data)  # PHẢI xanh
    assert len(data["praise_templates"]) == SEED.STEM_PRAISE_COUNT


def test_seed_that_du_du_an_giao_bai_vong_lap():
    """E2E: match với lesson vòng lặp phải ra kết quả — kiểm ≥2 dự án giao."""
    data = json.loads(STEM_PROJECTS_FILE.read_text(encoding="utf-8"))
    n = sum(1 for p in data["projects"] if "vong_lap" in p["concept_tags"])
    assert n >= SEED.STEM_MIN_LOOP_OVERLAP, f"chỉ {n} dự án giao bài vòng lặp"
