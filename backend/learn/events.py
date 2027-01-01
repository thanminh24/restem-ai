"""Ghi ``events`` append-only cho learn — CÙNG shape với reco (P2).

Shape hợp đồng (SPEC): ``{student_uid, type, payload, at, recorded_by}``,
timestamp ISO string thống nhất, không bao giờ update/xóa.
"""
from __future__ import annotations

from typing import Any


def append_event(
    db: Any, *, student_uid: str, event_type: str,
    payload: dict[str, Any], at: str, actor_uid: str = "",
) -> str:
    """Append một event — trả event_id (không bao giờ ghi đè)."""
    ref = db.collection("events").document()
    ref.set({
        "student_uid": student_uid,
        "type": event_type,
        "payload": dict(payload or {}),
        "at": at,
        "recorded_by": actor_uid,
    })
    return ref.id
