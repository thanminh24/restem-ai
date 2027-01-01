"""TDD — 5 tầng parse JSON response Gemini + validator sau parse (SPEC P1).

Mỗi tầng ≥ 1 case parse thành công Ở ĐÚNG TẦNG ĐÓ + 1 case rơi xuống tầng dưới.
Tầng 5 (gọi lại Gemini "chỉ trả JSON") dùng mock — không gọi mạng.
"""
from __future__ import annotations

import asyncio

import pytest

from backend.content.parse import (
    ContentValidationError,
    ParseError,
    ScriptTooLong,
    normalize_dap_an,
    parse_json_5_layers,
    validate_bien_the,
    validate_giao_an,
    validate_quiz,
    validate_script,
    validate_slides,
    validate_summarize,
)

WHITELIST = ["bien_so", "vong_lap", "dieu_kien"]


def _parse(text: str, **kwargs):
    return asyncio.run(parse_json_5_layers(text, **kwargs))


# ── Tầng 1: json.loads trực tiếp ─────────────────────────────────────────────


def test_layer1_clean_json():
    result = _parse('{"origin": "ai_draft", "x": 1}')
    assert result.layer == 1
    assert result.data == {"origin": "ai_draft", "x": 1}


def test_layer1_scalar_json_is_not_accepted():
    """JSON hợp lệ nhưng là scalar (không phải object/array) → không dừng ở tầng 1."""
    with pytest.raises(ParseError):
        _parse('"xin chào các em"')


# ── Tầng 2: bóc fence ```json … ``` ──────────────────────────────────────────


def test_layer2_fenced_json():
    result = _parse('```json\n{"a": 1}\n```')
    assert result.layer == 2
    assert result.data == {"a": 1}


def test_layer2_fence_without_lang_tag():
    result = _parse('```\n{"a": 2}\n```')
    assert result.layer == 2
    assert result.data == {"a": 2}


def test_layer2_falls_through_when_no_fence():
    """Không có fence → tầng 2 bó tay, tầng 3 cắt khối JSON."""
    result = _parse('Đây là giáo án của em: {"a": 3} Chúc thầy cô dạy tốt!')
    assert result.layer == 3


# ── Tầng 3: cắt từ { đầu tiên đến } cuối cùng (+ biến thể mảng trần, }{ ) ────


def test_layer3_text_around_json():
    result = _parse('Kết quả đây ạ: {"quiz": [1, 2]} — hết.')
    assert result.layer == 3
    assert result.data == {"quiz": [1, 2]}


def test_layer3_bare_array_wrapped_with_key():
    result = _parse('[{"so_thu_tu": 1}]', wrap_list_key="slides")
    assert result.layer == 3
    assert result.data == {"slides": [{"so_thu_tu": 1}]}


def test_layer3_two_joined_objects_takes_first():
    result = _parse('{"a": 1}{"b": 2}')
    assert result.layer == 3
    assert result.data == {"a": 1}


def test_layer3_falls_through_on_trailing_comma():
    """Cắt khối vẫn không parse được (dấu phẩy thừa) → tầng 4 sửa."""
    result = _parse('Trả lời: {"a": [1, 2,], }')
    assert result.layer == 4


# ── Tầng 4: sửa lỗi phổ biến ─────────────────────────────────────────────────


def test_layer4_trailing_comma():
    result = _parse('{"tien_trinh": [1, 2,],}')
    assert result.layer == 4
    assert result.data == {"tien_trinh": [1, 2]}


def test_layer4_smart_quotes():
    result = _parse('{“ten_bai”: “Vòng lặp”}')
    assert result.layer == 4
    assert result.data == {"ten_bai": "Vòng lặp"}


def test_layer4_raw_newline_inside_string():
    result = _parse('{"loi_giang": "dòng một\ndòng hai"}')
    assert result.layer == 4
    assert result.data == {"loi_giang": "dòng một\ndòng hai"}


def test_layer4_single_quotes():
    result = _parse("{'a': 'b'}")
    assert result.layer == 4
    assert result.data == {"a": "b"}


def test_layer4_falls_through_on_garbage():
    with pytest.raises(ParseError):
        _parse("xin chào các em, hôm nay học vòng lặp nhé")


# ── Tầng 5: gọi lại Gemini "chỉ trả JSON" (mock) ─────────────────────────────


def test_layer5_reask_returns_clean_json():
    async def fake_reask(raw: str) -> str:
        assert "vòng lặp" in raw
        return '{"fixed": true}'

    result = _parse("hôm nay học vòng lặp nhé", reask=fake_reask)
    assert result.layer == 5
    assert result.data == {"fixed": True}


def test_layer5_reask_returns_fenced_json_still_ok():
    async def fake_reask(raw: str) -> str:
        return '```json\n{"fixed": 2}\n```'

    result = _parse("văn bản hỏng hoàn toàn", reask=fake_reask)
    assert result.layer == 5
    assert result.data == {"fixed": 2}


def test_layer5_reask_still_garbage_raises_with_raw_text():
    async def fake_reask(raw: str) -> str:
        return "vẫn không phải JSON"

    with pytest.raises(ParseError) as excinfo:
        _parse("văn bản hỏng", reask=fake_reask)
    # Giữ văn bản thô để hiển thị cho creator + nút "Tạo lại" (quy tắc refs #6)
    assert excinfo.value.raw_text == "văn bản hỏng"


def test_layer5_no_reask_raises():
    with pytest.raises(ParseError) as excinfo:
        _parse("không phải JSON")
    assert excinfo.value.raw_text == "không phải JSON"


def test_layer5_reask_returns_none_raises():
    async def fake_reask(raw: str):
        return None

    with pytest.raises(ParseError):
        _parse("hỏng nặng", reask=fake_reask)


# ── Validator sau parse (6 quy tắc refs) ─────────────────────────────────────


def test_normalize_dap_an_letters_and_ints():
    assert normalize_dap_an("A") == 0
    assert normalize_dap_an("c") == 2
    assert normalize_dap_an("D.") == 3
    assert normalize_dap_an(1) == 1
    assert normalize_dap_an("2") == 2
    with pytest.raises(ContentValidationError):
        normalize_dap_an("E")
    with pytest.raises(ContentValidationError):
        normalize_dap_an(7)


def test_validate_summarize_whitelist_and_dedupe():
    data = {
        "origin": "ai_draft",
        "dan_y": ["Ý 1", "Ý 2"],
        "keywords": [
            {"tu_khoa": "vòng lặp", "giai_thich": "…", "concept_tag": "vong_lap", "tag_de_xuat": None},
            {"tu_khoa": "vòng lặp", "giai_thich": "trùng", "concept_tag": "vong_lap", "tag_de_xuat": None},
            {"tu_khoa": "loop", "giai_thich": "…", "concept_tag": "loop", "tag_de_xuat": None},
        ],
    }
    out, warnings = validate_summarize(data, WHITELIST)
    assert len(out["keywords"]) == 2  # dedupe tu_khoa trùng
    # tag lạ đưa về "khac" + cảnh báo creator
    assert out["keywords"][1]["concept_tag"] == "khac"
    assert any("loop" in w for w in warnings)


def test_validate_summarize_requires_ai_draft_origin():
    with pytest.raises(ContentValidationError):
        validate_summarize({"origin": "human", "dan_y": ["x"], "keywords": []}, WHITELIST)


def test_validate_summarize_missing_dan_y_raises():
    with pytest.raises(ContentValidationError):
        validate_summarize({"origin": "ai_draft", "keywords": []}, WHITELIST)


def _quiz_data(n=2):
    return {
        "origin": "ai_draft",
        "quiz": [
            {
                "cau_hoi": f"Câu {i}?",
                "lua_chon": ["A", "B", "C", "D"],
                "dap_an_dung": "B",
                "giai_thich": "Vì …",
                "concept_tag": "vong_lap",
                "distractor_tags": {"0": "nham_bien_dem", "2": None, "3": None},
            }
            for i in range(n)
        ],
        "phieu_bai_tap": {
            "trac_nghiem": [
                {"cau_hoi": "TN 1?", "lua_chon": ["x", "y"], "dap_an_dung": 0, "concept_tag": "vong_lap"}
            ],
            "tu_luan": [{"de_bai": "Viết …", "goi_y_cham": ["ý 1"], "concept_tag": "vong_lap"}],
        },
    }


def test_validate_quiz_normalizes_dap_an_letter():
    out, _ = validate_quiz(_quiz_data(), WHITELIST)
    assert out["quiz"][0]["dap_an_dung"] == 1  # "B" → 1


def test_validate_quiz_wrong_count_raises():
    with pytest.raises(ContentValidationError):
        validate_quiz(_quiz_data(2), WHITELIST, expected_quiz_count=5)


def test_validate_quiz_raw_html_raises():
    data = _quiz_data()
    data["quiz"][0]["cau_hoi"] = '<script>alert(1)</script> Câu hỏi?'
    with pytest.raises(ContentValidationError):
        validate_quiz(data, WHITELIST)


def test_validate_quiz_empty_raises():
    with pytest.raises(ContentValidationError):
        validate_quiz({"origin": "ai_draft", "quiz": []}, WHITELIST)


def test_validate_slides_clamps_over_4_bullets():
    data = {
        "origin": "ai_draft",
        "ten_bai": "Vòng lặp",
        "slides": [
            {
                "so_thu_tu": 1,
                "tieu_de": "Mở đầu",
                "gach_dau_dong": ["1", "2", "3", "4", "5", "6"],
                "goi_y_hinh": "…",
                "loi_giang": "…",
                "concept_tag": "vong_lap",
            }
        ],
    }
    out, warnings = validate_slides(data, WHITELIST)
    assert len(out["slides"][0]["gach_dau_dong"]) == 4
    assert out["slides"][0]["bi_cat"] is True  # đánh dấu cho biên tập viên
    assert warnings


def test_validate_script_word_count():
    ok = {
        "origin": "ai_draft",
        "tong_thoi_luong_giay": 100,
        "phan_doan": [{"loai": "hook", "loi_doc": "Các em ơi!", "thoi_luong_giay": 8, "slide_so": 1}],
    }
    out, _ = validate_script(ok)
    assert out["phan_doan"][0]["loai"] == "hook"

    long_script = {
        "origin": "ai_draft",
        "tong_thoi_luong_giay": 400,
        "phan_doan": [
            {"loai": "y_chinh", "loi_doc": "từ " * 300, "thoi_luong_giay": 200, "slide_so": 1}
        ],
    }
    with pytest.raises(ScriptTooLong) as excinfo:
        validate_script(long_script)
    assert excinfo.value.max_words == 280


def test_validate_giao_an():
    ok = {
        "origin": "ai_draft",
        "khung_cong_van": "5512",
        "ten_bai": "Vòng lặp",
        "muc_tieu": {"kien_thuc": ["…"], "nang_luc": ["…"], "pham_chat": ["…"]},
        "tien_trinh": [
            {"ten_hoat_dong": "Mở đầu", "muc_tieu": "…", "noi_dung": "…",
             "san_pham": "…", "to_chuc_thuc_hien": "…", "thoi_gian_phut": 10}
        ],
    }
    out, _ = validate_giao_an(ok)
    assert out["ten_bai"] == "Vòng lặp"

    with pytest.raises(ContentValidationError):
        validate_giao_an({"origin": "ai_draft", "ten_bai": "x"})  # thiếu tien_trinh


def test_validate_bien_the():
    ok = {
        "origin": "ai_draft",
        "goc_id": "item1",
        "concept_tag": "vong_lap",
        "bien_the": [
            {"difficulty": "cung_co", "grade": "6", "de_bai": "…", "goi_y": ["…"], "dap_an": "2"},
            {"difficulty": "thu_thach", "grade": "6", "de_bai": "…", "goi_y": [], "dap_an": "5"},
        ],
    }
    out, _ = validate_bien_the(ok)
    assert {b["difficulty"] for b in out["bien_the"]} == {"cung_co", "thu_thach"}

    bad = dict(ok, bien_the=[{"difficulty": "sieu_kho", "de_bai": "x", "dap_an": "1"}])
    with pytest.raises(ContentValidationError):
        validate_bien_the(bad)
