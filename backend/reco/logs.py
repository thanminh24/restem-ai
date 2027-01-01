"""recommendation_logs — ĐÚNG schema §5.4 refs nguyên văn (deliverable D1).

Mọi lần engine kích hoạt (GET /next luôn luôn; POST /events khi rule ≠ R11)
ghi một bản ghi với ĐỦ field:

    student_id, timestamp, trigger_event, inputs{...}, rule_fired,
    recommendation{content_id, variant}, reason_vi, teacher_override,
    content_gap  (§9 doc 1 bổ sung cờ content_gap)

Server-only write (rules DENY client từ P0); ``flag`` (🟠/🔴) là field mở rộng
cho dashboard giáo viên — superset không phá schema.
"""
from __future__ import annotations

from typing import Any, Optional

REQUIRED_LOG_FIELDS: tuple[str, ...] = (
    "student_id",
    "timestamp",
    "trigger_event",
    "inputs",
    "rule_fired",
    "recommendation",
    "reason_vi",
    "teacher_override",
    "content_gap",
)


def build_log_entry(
    *,
    student_id: str,
    timestamp: str,
    trigger_event: str,
    inputs: dict[str, Any],
    rule_fired: str,
    content_id: Optional[str],
    variant: Optional[str],
    reason_vi: str,
    teacher_override: Optional[dict[str, Any]] = None,
    content_gap: bool = False,
    flag: Optional[str] = None,
) -> dict[str, Any]:
    """Dựng bản ghi đúng schema §5.4 — validate đủ field trước khi ghi."""
    entry: dict[str, Any] = {
        "student_id": student_id,
        "timestamp": timestamp,
        "trigger_event": trigger_event,
        "inputs": dict(inputs or {}),
        "rule_fired": rule_fired,
        "recommendation": {"content_id": content_id, "variant": variant},
        "reason_vi": reason_vi,
        "teacher_override": teacher_override,
        "content_gap": bool(content_gap),
    }
    if flag is not None:
        entry["flag"] = flag
    missing = [f for f in REQUIRED_LOG_FIELDS if f not in entry]
    if missing:  # pragma: no cover — hợp đồng lập trình, không phải dữ liệu
        raise ValueError(f"recommendation_log thiếu field schema §5.4: {missing}")
    if not entry["student_id"] or not entry["rule_fired"]:
        raise ValueError("recommendation_log cần student_id và rule_fired khác rỗng")
    return entry


def write_log(db: Any, entry: dict[str, Any]) -> str:
    """Append bản ghi vào ``recommendation_logs`` — trả log_id."""
    ref = db.collection("recommendation_logs").document()
    ref.set(entry)
    return ref.id
