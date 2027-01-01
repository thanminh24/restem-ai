"""P4 workstream C — test thuần logic validator bài luyện code (db/**).

Chạy riêng (KHÔNG nằm trong testpaths=backend/tests nên không đụng bộ 546):
    .venv/bin/python -m pytest db/seed/test_p4_code_exercise_seed.py -q

Phủ (fail-fast, KHÔNG nuốt lỗi):
  - _validate_code_exercise_payload: kind_practice/starter_code/tests_public/
    hints[2]/blockly_xml/bridge + tests_all(≥1 test ẩn)/solution_code;
  - chặn tests_all/solution_code lọt payload item;
  - _validate_code_exercises_present: đủ bộ 4 bài;
  - seed thật content_items_demo.json qua _validate_content_items PHẢI xanh,
    và không rò field đáp án ra payload (tái dùng _find_answer_fields P1).
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_FILE = REPO_ROOT / "db" / "seed" / "content_items_demo.json"
COURSE_FILE = REPO_ROOT / "db" / "seed" / "course_nhap_mon_lap_trinh.json"


def _seed_mod():
    spec = importlib.util.spec_from_file_location(
        "emulator_seed_p4_under_test", REPO_ROOT / "db" / "seed" / "emulator_seed.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


SEED = _seed_mod()


def _good_payload_key(kind_practice="python", bridge=False, test_kind="stdout"):
    if test_kind == "stdout":
        pub = [{"idx": 0, "kind": "stdout", "input": "3", "expected": "6"}]
        allt = [
            {"idx": 0, "kind": "stdout", "input": "3", "expected": "6", "skill": "vong_lap"},
            {"idx": 1, "kind": "stdout", "input": "5", "expected": "15", "skill": "vong_lap"},
        ]
    else:
        pub = [{"idx": 0, "kind": "function", "call": "f(3)", "expected": "6"}]
        allt = [
            {"idx": 0, "kind": "function", "call": "f(3)", "expected": "6", "skill": "ham"},
            {"idx": 1, "kind": "function", "call": "f(5)", "expected": "15", "skill": "ham"},
        ]
    payload = {
        "kind_practice": kind_practice,
        "starter_code": "# code của em\n",
        "tests_public": pub,
        "hints": ["Gợi ý hướng: dùng vòng lặp.", "Gợi ý cụ thể: for i in range(1, n+1)."],
    }
    if kind_practice == "blockly":
        payload["blockly_starter_xml"] = "<xml></xml>"
    if bridge:
        payload["bridge"] = True
        payload["blockly_starter_xml"] = "<xml></xml>"
        payload["python_tuong_duong"] = "Khối lặp N lần ↔ for i in range(N)"
    key = {"solution_code": "print(6)\n", "tests_all": allt}
    return payload, key


# --- happy path -------------------------------------------------------------

def test_payload_python_hop_le():
    payload, key = _good_payload_key()
    SEED._validate_code_exercise_payload("it", payload, key)  # không ném


def test_payload_blockly_hop_le():
    payload, key = _good_payload_key(kind_practice="blockly")
    SEED._validate_code_exercise_payload("it", payload, key)


def test_payload_bridge_hop_le():
    payload, key = _good_payload_key(kind_practice="blockly", bridge=True)
    SEED._validate_code_exercise_payload("it", payload, key)


# --- fail-fast ---------------------------------------------------------------

def test_thieu_starter_code_bi_chan():
    payload, key = _good_payload_key()
    payload.pop("starter_code")
    with pytest.raises(ValueError, match="starter_code"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_kind_practice_la_bi_chan():
    payload, key = _good_payload_key()
    payload["kind_practice"] = "scratch"
    with pytest.raises(ValueError, match="kind_practice"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_hints_khac_2_tang_bi_chan():
    payload, key = _good_payload_key()
    payload["hints"] = ["chỉ một tầng"]
    with pytest.raises(ValueError, match="2 tầng"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_blockly_thieu_xml_bi_chan():
    payload, key = _good_payload_key(kind_practice="blockly")
    payload.pop("blockly_starter_xml")
    with pytest.raises(ValueError, match="blockly_starter_xml"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_bridge_thieu_python_tuong_duong_bi_chan():
    payload, key = _good_payload_key(kind_practice="blockly", bridge=True)
    payload.pop("python_tuong_duong")
    with pytest.raises(ValueError, match="python tương đương"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_thieu_answer_key_bi_chan():
    payload, _ = _good_payload_key()
    with pytest.raises(ValueError, match="THIẾU answer_keys"):
        SEED._validate_code_exercise_payload("it", payload, None)


def test_khong_co_test_an_bi_chan():
    payload, key = _good_payload_key()
    # tests_all == tests_public → không có test ẩn dư ra
    key["tests_all"] = key["tests_all"][:1]
    with pytest.raises(ValueError, match="test ẩn"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_thieu_solution_code_bi_chan():
    payload, key = _good_payload_key()
    key.pop("solution_code")
    with pytest.raises(ValueError, match="solution_code"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_test_skill_ngoai_whitelist_bi_chan():
    payload, key = _good_payload_key()
    key["tests_all"][1]["skill"] = "khong_co_trong_whitelist"
    with pytest.raises(ValueError, match="ngoài whitelist"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_stdout_thieu_input_bi_chan():
    payload, key = _good_payload_key()
    key["tests_all"][1].pop("input")
    with pytest.raises(ValueError, match="input"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_function_thieu_call_bi_chan():
    payload, key = _good_payload_key(test_kind="function")
    key["tests_all"][1].pop("call")
    with pytest.raises(ValueError, match="call"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_tests_all_lot_payload_bi_chan():
    payload, key = _good_payload_key()
    payload["tests_all"] = key["tests_all"]  # rò đáp án vào payload item
    with pytest.raises(ValueError, match="server-only"):
        SEED._validate_code_exercise_payload("it", payload, key)


def test_solution_code_lot_payload_bi_chan():
    payload, key = _good_payload_key()
    payload["solution_code"] = "print(6)"
    with pytest.raises(ValueError, match="server-only"):
        SEED._validate_code_exercise_payload("it", payload, key)


# --- đủ bộ 4 bài -------------------------------------------------------------

def _mk_item(iid, payload):
    return {"id": iid, "type": "exercise", "payload": payload}


def test_present_du_4_bai():
    ps, ks = _good_payload_key(test_kind="stdout")
    pf, kf = _good_payload_key(test_kind="function")
    pb, kb = _good_payload_key(kind_practice="blockly")
    pr, kr = _good_payload_key(kind_practice="blockly", bridge=True)
    items = [
        _mk_item("s", ps), _mk_item("f", pf), _mk_item("b", pb), _mk_item("r", pr),
    ]
    keys = {"s": ks, "f": kf, "b": kb, "r": kr}
    SEED._validate_code_exercises_present(items, keys)  # không ném


def test_present_thieu_bridge_bi_chan():
    # đủ 4 bài (qua ngưỡng đếm) nhưng KHÔNG bài nào bridge → vẫn phải chặn
    ps, ks = _good_payload_key(test_kind="stdout")
    pf, kf = _good_payload_key(test_kind="function")
    pb, kb = _good_payload_key(kind_practice="blockly")
    pb2, kb2 = _good_payload_key(kind_practice="blockly")
    items = [
        _mk_item("s", ps), _mk_item("f", pf), _mk_item("b", pb), _mk_item("b2", pb2),
    ]
    keys = {"s": ks, "f": kf, "b": kb, "b2": kb2}
    with pytest.raises(ValueError, match="bridge"):
        SEED._validate_code_exercises_present(items, keys)


# --- seed thật ---------------------------------------------------------------

def test_seed_that_content_items_hop_le():
    data = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    course = json.loads(COURSE_FILE.read_text(encoding="utf-8"))
    lesson_ids = {le["id"] for le in course["lessons"]}
    full = {
        le["id"]
        for le in sorted(course["lessons"], key=lambda x: x["order"])[
            : SEED.P3_FULL_LESSON_COUNT
        ]
    }
    # PHẢI xanh — chứa đủ 4 bài luyện code + mọi validator P1/P3/P4
    SEED._validate_content_items(data, lesson_ids, full)


def test_seed_that_payload_khong_ro_dap_an():
    """Tái dùng bộ dò field đáp án P1: không bài luyện code nào lộ tests_all/
    solution_code/correct/explain_vi ra payload client-đọc-được."""
    from backend.content.service import _find_answer_fields

    data = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    for it in data["content_items"]:
        payload = it.get("payload") or {}
        if "kind_practice" not in payload:
            continue
        assert not _find_answer_fields(payload), f"{it['id']} rò field đáp án"
        assert not SEED._find_code_secret_keys(payload), f"{it['id']} rò tests_all/solution_code"
        # đáp án phải nằm ở answer_keys
        assert it["id"] in data["answer_keys"], f"{it['id']} thiếu answer_keys"


def test_seed_that_du_4_bai_luyen_code():
    data = json.loads(SEED_FILE.read_text(encoding="utf-8"))
    code = [
        it for it in data["content_items"]
        if it["type"] == "exercise" and "kind_practice" in (it.get("payload") or {})
    ]
    assert len(code) >= SEED.P4_CODE_EXERCISE_MIN
    SEED._validate_code_exercises_present(data["content_items"], data["answer_keys"])
