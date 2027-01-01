"""Hệ chấm code server-side P4 — chạy `tests_all` trên bài nộp cuối cùng.

Bất biến (SPEC P4 §Quyết định thiết kế):
- Client chấm bằng Pyodide CHỈ để hiển thị; điểm/XP/mastery do server quyết —
  server RE-RUN toàn bộ `tests_all` (kể cả test ẩn) trong tiến trình cô lập.
- Cô lập từng test: ``python -I -X utf8`` (isolated, ép UTF-8), cwd tmp riêng,
  ``env`` rỗng, ``resource.setrlimit`` (CPU 5s, AS 256MB, NPROC 16, FSIZE 1MB),
  wall-timeout 5s/test. stdout chuyển hướng ra FILE để RLIMIT_FSIZE chặn được
  "in quá lớn" (ghi pipe không bị FSIZE ràng buộc).
- KHÔNG có network guard tuyệt đối ở tầng OS (local-first — ghi hạn chế; VPS
  thêm nsjail/firejail lúc deploy). Đây là hàng rào tài nguyên, chưa phải hộp
  cát bảo mật hoàn chỉnh.

So khớp stdout chuẩn hóa: strip từng dòng + dung sai float 1e-6. ``kind``:
- ``stdout``   : chạy source như script, cấp ``input`` vào stdin, so stdout.
- ``function`` : nạp source, gọi ``call(*args)``, in kết quả JSON rồi so.

Module này KHÔNG chạm Firestore/đồng hồ — mọi side effect ở ``code_router``.
"""
from __future__ import annotations

import json
import logging
import os
import resource
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

# ── Hằng số hàng rào tài nguyên (SPEC P4) ────────────────────────────────────

DEFAULT_TIMEOUT_S = 5.0                 # wall-clock mỗi test
DEFAULT_CPU_S = 5                       # RLIMIT_CPU (giây CPU)
DEFAULT_AS_BYTES = 256 * 1024 * 1024    # RLIMIT_AS (địa chỉ ảo)
DEFAULT_NPROC = 16                      # RLIMIT_NPROC (chặn fork bomb)
DEFAULT_FSIZE_BYTES = 1024 * 1024       # RLIMIT_FSIZE (chặn ghi/‑in quá lớn)
FLOAT_TOL = 1e-6                        # dung sai so sánh số thực

_VALID_KINDS = ("stdout", "function")

# Trạng thái một test — dùng cho message + phân loại lỗi (skill struggle).
STATUS_PASS = "pass"
STATUS_WRONG = "wrong"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"
STATUS_OUTPUT_TOO_LARGE = "output_too_large"
STATUS_BAD_TEST = "bad_test"

_MESSAGES_VI = {
    STATUS_PASS: "Đúng rồi ✅",
    STATUS_WRONG: "Kết quả chưa đúng — em xem lại nhé",
    STATUS_TIMEOUT: "Bài chạy quá lâu hoặc vượt giới hạn tài nguyên (~5s)",
    STATUS_ERROR: "Chương trình gặp lỗi khi chạy",
    STATUS_OUTPUT_TOO_LARGE: "Bài in ra quá nhiều — vượt giới hạn cho phép",
    STATUS_BAD_TEST: "Test cấu hình sai — báo đội nội dung kiểm tra",
}

# Harness gọi hàm (kind=function): nạp source, gọi hàm, in kết quả chuẩn hóa.
# Chạy trong tiến trình con nên phải tự chứa — KHÔNG import module backend.
_FUNCTION_HARNESS = """import json, sys
_ns = {}
with open("sol.py", encoding="utf-8") as _f:
    _src = _f.read()
exec(compile(_src, "sol.py", "exec"), _ns)
_call = sys.argv[1]
_args = json.loads(sys.argv[2])
if _call not in _ns or not callable(_ns[_call]):
    sys.stderr.write("NO_SUCH_FUNCTION")
    raise SystemExit(3)
_res = _ns[_call](*_args)
try:
    sys.stdout.write(json.dumps(_res, ensure_ascii=False, sort_keys=True))
except (TypeError, ValueError):
    sys.stdout.write(repr(_res))
"""


# ── So khớp chuẩn hóa ────────────────────────────────────────────────────────


def _norm_text(value: Any) -> str:
    """Chuẩn hóa: strip 2 đầu + strip từng dòng (giữ thứ tự dòng)."""
    text = value if isinstance(value, str) else str(value)
    return "\n".join(line.strip() for line in text.strip().splitlines())


def _as_float(text: str) -> Optional[float]:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def values_equal(actual: str, expected: str) -> bool:
    """So khớp stdout chuẩn hóa — bằng chuỗi, hoặc bằng số với dung sai 1e-6."""
    a, e = _norm_text(actual), _norm_text(expected)
    if a == e:
        return True
    fa, fe = _as_float(a), _as_float(e)
    if fa is not None and fe is not None:
        return abs(fa - fe) <= FLOAT_TOL
    return False


def _serialize_expected(value: Any) -> str:
    """Chuỗi kỳ vọng cho kind=function — CÙNG serializer với harness tiến trình
    con (``json.dumps`` rồi mới so). ``expected`` là GIÁ TRỊ trả về mong đợi
    (số/chuỗi/list… từ answer_keys JSON), không phải chuỗi đã format sẵn — nhờ
    vậy hàm trả chuỗi "hello" khớp expected "hello" (cả hai thành ``"hello"``)."""
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return repr(value)


def score_percent(passed: int, total: int) -> int:
    """Partial credit = round(100 × pass / total); total 0 → 0."""
    if total <= 0:
        return 0
    return round(100 * passed / total)


# ── Hàng rào tài nguyên (áp trong tiến trình con, TRƯỚC exec) ─────────────────


def _make_limits(cpu_s: int, as_bytes: int, nproc: int, fsize_bytes: int):
    def _apply() -> None:  # pragma: no cover — chạy trong tiến trình con
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_s, cpu_s))
        if as_bytes:
            resource.setrlimit(resource.RLIMIT_AS, (as_bytes, as_bytes))
        resource.setrlimit(resource.RLIMIT_FSIZE, (fsize_bytes, fsize_bytes))
        try:
            resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
        except (ValueError, OSError):
            # Vài môi trường CI không cho đặt NPROC — không nuốt lặng nhưng cũng
            # không làm hỏng lượt chấm (các rlimit khác vẫn còn hiệu lực).
            pass

    return _apply


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    try:
        proc.communicate(timeout=2)
    except (subprocess.TimeoutExpired, ValueError):
        pass


def _build_command(kind: str, test: dict[str, Any], workdir: Path) -> tuple[list[str], bytes]:
    """Ghi source + trả (argv, stdin_bytes) cho một test. Nổ ValueError khi test hỏng."""
    py = [sys.executable, "-I", "-X", "utf8"]
    if kind == "function":
        call = test.get("call")
        if not isinstance(call, str) or not call:
            raise ValueError("test kind=function thiếu 'call' (tên hàm)")
        args = test.get("args", [])
        if not isinstance(args, list):
            raise ValueError("test kind=function cần 'args' là list")
        (workdir / "harness.py").write_text(_FUNCTION_HARNESS, encoding="utf-8")
        return py + ["harness.py", call, json.dumps(args)], b""
    # kind == stdout
    stdin_raw = test.get("input", "")
    stdin_bytes = (stdin_raw if isinstance(stdin_raw, str) else str(stdin_raw)).encode("utf-8")
    return py + ["main.py"], stdin_bytes


def _expected_text(kind: str, test: dict[str, Any]) -> str:
    if kind == "function":
        return _serialize_expected(test.get("expected"))
    exp = test.get("expected", "")
    return exp if isinstance(exp, str) else str(exp)


def _classify(returncode: int, out_bytes: bytes, err_text: str,
              fsize_bytes: int) -> str:
    """Phân loại kết cục tiến trình con khi returncode ≠ 0."""
    if len(out_bytes) >= fsize_bytes or "File too large" in err_text:
        return STATUS_OUTPUT_TOO_LARGE
    if returncode in (-signal.SIGKILL, -signal.SIGXCPU, -signal.SIGXFSZ):
        # SIGXFSZ đã bắt ở trên; SIGKILL/SIGXCPU → hết CPU/bộ nhớ/bị hạ.
        if returncode == -signal.SIGXFSZ:
            return STATUS_OUTPUT_TOO_LARGE
        return STATUS_TIMEOUT
    return STATUS_ERROR


def run_single_test(
    source_code: str,
    test: dict[str, Any],
    *,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    cpu_s: int = DEFAULT_CPU_S,
    as_bytes: int = DEFAULT_AS_BYTES,
    nproc: int = DEFAULT_NPROC,
    fsize_bytes: int = DEFAULT_FSIZE_BYTES,
) -> dict[str, Any]:
    """Chạy MỘT test cô lập → dict {idx, kind, skill, passed, status, message,
    expected, got}. KHÔNG bao giờ raise vì lỗi của bài nộp (chỉ raise khi test
    cấu hình sai kiểu — nhưng ở đây bọc thành status=bad_test, không nuốt log)."""
    idx = test.get("idx")
    skill = test.get("skill")
    kind = test.get("kind", "stdout")
    base = {"idx": idx, "kind": kind, "skill": skill}
    if kind not in _VALID_KINDS:
        return {**base, "passed": False, "status": STATUS_BAD_TEST,
                "message": _MESSAGES_VI[STATUS_BAD_TEST], "expected": "", "got": ""}

    expected = _expected_text(kind, test)
    with tempfile.TemporaryDirectory(prefix="restem_code_") as tmp:
        workdir = Path(tmp)
        (workdir / "sol.py").write_text(source_code or "", encoding="utf-8")
        if kind == "stdout":
            (workdir / "main.py").write_text(source_code or "", encoding="utf-8")
        try:
            argv, stdin_bytes = _build_command(kind, test, workdir)
        except ValueError as exc:
            logger.warning("Test %s cấu hình sai: %s", idx, exc)
            return {**base, "passed": False, "status": STATUS_BAD_TEST,
                    "message": _MESSAGES_VI[STATUS_BAD_TEST],
                    "expected": expected, "got": ""}

        out_path = workdir / "out.txt"
        err_path = workdir / "err.txt"
        limits = _make_limits(cpu_s, as_bytes, nproc, fsize_bytes)
        with open(out_path, "wb") as outf, open(err_path, "wb") as errf:
            proc = subprocess.Popen(
                argv, cwd=str(workdir), stdin=subprocess.PIPE,
                stdout=outf, stderr=errf, env={},
                start_new_session=True, preexec_fn=limits,
            )
            timed_out = False
            try:
                proc.communicate(input=stdin_bytes, timeout=timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                _kill_group(proc)

        out_bytes = out_path.read_bytes()
        err_text = err_path.read_bytes().decode("utf-8", "replace")
        got = out_bytes.decode("utf-8", "replace")

    if timed_out:
        return {**base, "passed": False, "status": STATUS_TIMEOUT,
                "message": _MESSAGES_VI[STATUS_TIMEOUT], "expected": expected, "got": ""}
    rc = proc.returncode
    if rc == 0:
        passed = values_equal(got, expected)
        status = STATUS_PASS if passed else STATUS_WRONG
        return {**base, "passed": passed, "status": status,
                "message": _MESSAGES_VI[status], "expected": expected, "got": got}
    status = _classify(rc, out_bytes, err_text, fsize_bytes)
    return {**base, "passed": False, "status": status,
            "message": _MESSAGES_VI[status], "expected": expected, "got": got}


def run_tests(
    source_code: str,
    tests_all: list[dict[str, Any]],
    **limits: Any,
) -> dict[str, Any]:
    """Chấm toàn bộ ``tests_all`` → báo cáo tổng.

    Returns:
        ``{total, passed, score_pct, results: [<run_single_test>...]}`` — thứ tự
        results theo thứ tự ``tests_all``. total 0 (không có test) → score 0.
    """
    results: list[dict[str, Any]] = []
    for test in tests_all or []:
        if not isinstance(test, dict):
            continue
        results.append(run_single_test(source_code, test, **limits))
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    return {
        "total": total,
        "passed": passed,
        "score_pct": score_percent(passed, total),
        "results": results,
    }
