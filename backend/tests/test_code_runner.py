"""TDD hệ chấm code server-side P4 — backend/learn/code_runner.py.

Phủ hợp đồng SPEC P4: đúng / sai / partial / timeout (while True KHÔNG treo) /
in quá lớn (FSIZE) / exception / kind function / dung sai float / vòng lặp vô
hạn → điểm 0 trong ~5s. Chạy tiến trình con thật (rlimit thật) — chậm ~5s ở
riêng test timeout, phần còn lại ~vài chục ms.
"""
from __future__ import annotations

import time

from backend.learn import code_runner as R

# ── Đơn vị thuần: chuẩn hóa + điểm ───────────────────────────────────────────


def test_score_percent_partial_round():
    assert R.score_percent(1, 3) == 33
    assert R.score_percent(2, 3) == 67
    assert R.score_percent(3, 3) == 100
    assert R.score_percent(0, 4) == 0
    assert R.score_percent(0, 0) == 0, "Không có test → 0, không chia 0"


def test_values_equal_chuoi_va_dung_sai_float():
    assert R.values_equal("  42 \n", "42")
    assert R.values_equal("dòng 1\n dòng 2 ", "dòng 1\ndòng 2")
    assert R.values_equal("0.3333333", "0.33333333333")  # |Δ| ≤ 1e-6
    assert not R.values_equal("0.34", "0.33")
    assert not R.values_equal("abc", "abd")


# ── kind=stdout ──────────────────────────────────────────────────────────────


def test_stdout_dung():
    r = R.run_single_test("print(2 + 3)", {"idx": 0, "kind": "stdout",
                                            "input": "", "expected": "5", "skill": "toan_tu"})
    assert r["passed"] is True
    assert r["status"] == R.STATUS_PASS
    assert r["skill"] == "toan_tu"


def test_stdout_doc_stdin():
    src = "n = int(input())\nprint(n * 2)"
    r = R.run_single_test(src, {"idx": 1, "kind": "stdout", "input": "21\n",
                                "expected": "42"})
    assert r["passed"] is True


def test_stdout_sai_ket_qua():
    r = R.run_single_test("print(999)", {"idx": 0, "kind": "stdout",
                                          "input": "", "expected": "5"})
    assert r["passed"] is False
    assert r["status"] == R.STATUS_WRONG
    assert r["got"].strip() == "999"


def test_stdout_exception_khong_lam_treo():
    r = R.run_single_test("raise ValueError('boom')",
                          {"idx": 0, "kind": "stdout", "input": "", "expected": "5"})
    assert r["passed"] is False
    assert r["status"] == R.STATUS_ERROR


# ── kind=function ────────────────────────────────────────────────────────────


def test_function_dung():
    src = "def cong(a, b):\n    return a + b"
    r = R.run_single_test(src, {"idx": 0, "kind": "function", "call": "cong",
                                "args": [3, 4], "expected": 7, "skill": "ham"})
    assert r["passed"] is True


def test_function_tra_list():
    src = "def nhan_doi(xs):\n    return [x * 2 for x in xs]"
    r = R.run_single_test(src, {"idx": 0, "kind": "function", "call": "nhan_doi",
                                "args": [[1, 2, 3]], "expected": [2, 4, 6]})
    assert r["passed"] is True


def test_function_tra_chuoi_vietnamese():
    src = "def chao(ten):\n    return 'Xin chào ' + ten"
    r = R.run_single_test(src, {"idx": 0, "kind": "function", "call": "chao",
                                "args": ["Việt Nam"], "expected": "Xin chào Việt Nam"})
    assert r["passed"] is True, "expected là GIÁ TRỊ chuỗi, serialize nhất quán 2 phía"


def test_function_sai():
    src = "def cong(a, b):\n    return a - b"
    r = R.run_single_test(src, {"idx": 0, "kind": "function", "call": "cong",
                                "args": [3, 4], "expected": 7})
    assert r["passed"] is False
    assert r["status"] == R.STATUS_WRONG


def test_function_thieu_ham_la_loi():
    src = "def khac(a, b):\n    return a + b"
    r = R.run_single_test(src, {"idx": 0, "kind": "function", "call": "cong",
                                "args": [1, 2], "expected": 3})
    assert r["passed"] is False
    assert r["status"] == R.STATUS_ERROR


def test_kind_khong_hop_le_bad_test():
    r = R.run_single_test("print(1)", {"idx": 0, "kind": "magic", "expected": "1"})
    assert r["passed"] is False
    assert r["status"] == R.STATUS_BAD_TEST


# ── Timeout / vòng lặp vô hạn — điểm 0 trong ~5s, KHÔNG treo ─────────────────


def test_vong_lap_vo_han_khong_treo_va_diem_0():
    t0 = time.monotonic()
    r = R.run_single_test("while True:\n    pass",
                          {"idx": 0, "kind": "stdout", "input": "", "expected": "5"})
    elapsed = time.monotonic() - t0
    assert r["passed"] is False
    assert r["status"] == R.STATUS_TIMEOUT
    assert elapsed < 8.0, f"Phải dừng ~5s, không treo (đo {elapsed:.1f}s)"


def test_in_qua_lon_bi_chan_fsize():
    # Ghi stdout ra FILE nên RLIMIT_FSIZE (1MB) chặn được "in quá lớn".
    src = "while True:\n    print('x' * 1000)"
    t0 = time.monotonic()
    r = R.run_single_test(src, {"idx": 0, "kind": "stdout", "input": "",
                                "expected": "ok"})
    elapsed = time.monotonic() - t0
    assert r["passed"] is False
    assert r["status"] == R.STATUS_OUTPUT_TOO_LARGE
    assert elapsed < 8.0


# ── run_tests: tổng hợp + partial credit ────────────────────────────────────


def _sum_tests():
    src = "def cong(a, b):\n    return a + b"
    tests = [
        {"idx": 0, "kind": "function", "call": "cong", "args": [1, 1],
         "expected": 2, "skill": "ham"},
        {"idx": 1, "kind": "function", "call": "cong", "args": [2, 3],
         "expected": 5, "skill": "ham"},
        {"idx": 2, "kind": "function", "call": "cong", "args": [10, 10],
         "expected": 20, "skill": "ham"},
    ]
    return src, tests


def test_run_tests_tat_ca_dung_100():
    src, tests = _sum_tests()
    report = R.run_tests(src, tests)
    assert report["total"] == 3
    assert report["passed"] == 3
    assert report["score_pct"] == 100


def test_run_tests_partial():
    # Hàm sai 1 case (cong sai khi có số âm) → 2/3 = 67%
    src = "def cong(a, b):\n    return abs(a) + b"
    tests = [
        {"idx": 0, "kind": "function", "call": "cong", "args": [1, 1], "expected": 2},
        {"idx": 1, "kind": "function", "call": "cong", "args": [2, 3], "expected": 5},
        {"idx": 2, "kind": "function", "call": "cong", "args": [-4, 1], "expected": -3},
    ]
    report = R.run_tests(src, tests)
    assert report["passed"] == 2
    assert report["total"] == 3
    assert report["score_pct"] == 67


def test_run_tests_rong_diem_0():
    report = R.run_tests("print(1)", [])
    assert report == {"total": 0, "passed": 0, "score_pct": 0, "results": []}


def test_run_tests_bo_qua_phan_tu_khong_phai_dict():
    report = R.run_tests("print(1)", [None, {"idx": 0, "kind": "stdout",
                                             "input": "", "expected": "1"}])
    assert report["total"] == 1
    assert report["passed"] == 1
