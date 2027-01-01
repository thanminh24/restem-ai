"""Injector demo P2 (workstream C) — bơm chuỗi sự kiện persona + đồng hồ ảo.

Nguồn kịch bản: ``backend/tests/fixtures/persona_events.json`` (chưng cất từ
specs/refs/rules-r0-r12.md §6 — bốn persona Minh/Lan/Tuấn/Hà).

Ba khả năng (spec p2-personalization, workstream C):
  - ``inject_scenario(name, now_iso)``: ghi chuỗi events append-only
    (student_uid/type/payload/at ISO) + learner_profiles từ profile_init.
    Engine của A đọc events/profile này để chạy rule R0–R12.
  - ``set_virtual_clock(offset_days)``: lưu ``demo_state/clock`` — "tua" thời
    gian cho demo (D9). ``get_effective_now()`` = now thật + offset.
  - CLI: ``python -m backend.admin.demo --scenario minh --now <ISO>`` hoặc
    ``--clock-offset-days 3``.

Mọi timestamp qua ``backend.shared.timeutil`` (1 đồng hồ duy nhất); hàm nhận
``now_iso`` từ caller — KHÔNG tự đọc đồng hồ hệ thống trong logic (D9).
Endpoint FastAPI (require_role admin) được mount qua backend/admin/router.py.
"""
from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from backend.shared import timeutil
from backend.shared.auth import CurrentUser, require_role
from backend.shared.timeutil import plus_hours

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = _REPO_ROOT / "backend" / "tests" / "fixtures" / "persona_events.json"

# Trường thuyết minh trong fixture — KHÔNG được ghi vào events (log thật sạch)
_NARRATION_KEYS = ("expected_rule", "ghi_chu")

CLOCK_COLLECTION = "demo_state"
CLOCK_DOC_ID = "clock"

_MINUTES_PER_HOUR = 60.0
_HOURS_PER_DAY = 24.0


def _get_db():
    """Firestore client thật/emulator/demo — indirection để test tiêm db riêng."""
    from backend.shared.firestore_client import get_db

    return get_db()


def _validate_iso(value: str, field: str) -> str:
    """Fail-fast timestamp sai định dạng — không nuốt lỗi, không đoán mò."""
    try:
        datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} phải là ISO 8601, nhận được: {value!r}") from exc
    return value


def load_scenarios() -> dict[str, dict[str, Any]]:
    """Đọc fixture persona — nổ rõ ràng khi file thiếu/hỏng (không fallback)."""
    data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    scenarios = data.get("scenarios")
    if not isinstance(scenarios, dict) or not scenarios:
        raise ValueError(f"Fixture {FIXTURE_PATH} thiếu khối 'scenarios'")
    return scenarios


def materialize_profile(profile_init: dict[str, Any], now: str) -> dict[str, Any]:
    """Đổi các trường *_days_ago tương đối thành timestamp ISO so với ``now``.

    Dùng chung cho injector (profile_init persona) và db/seed/emulator_seed.py
    (profiles_20.json) — một nguồn quy đổi duy nhất, hồ sơ "vắng N ngày" luôn
    đúng N ngày tại thời điểm seed/demo. ``last_active_days_ago = null`` nghĩa
    là chưa từng hoạt động → KHÔNG ghi ``last_active_at``.
    """
    profile = dict(profile_init)

    if "last_active_days_ago" in profile:
        last_days = profile.pop("last_active_days_ago")
        if last_days is not None:
            profile["last_active_at"] = plus_hours(
                now, -float(last_days) * _HOURS_PER_DAY
            )

    days_ago = profile.pop("catchup_started_days_ago", None)
    if days_ago is not None:
        profile["catchup_started_at"] = plus_hours(now, -float(days_ago) * _HOURS_PER_DAY)

    per_skill = profile.pop("skill_last_practiced_days_ago", None)
    if per_skill is not None:
        profile["skill_last_practiced_at"] = {
            skill: plus_hours(now, -float(days) * _HOURS_PER_DAY)
            for skill, days in per_skill.items()
        }
    return profile


def inject_scenario(name: str, now_iso: str, db=None) -> dict[str, Any]:
    """Bơm chuỗi sự kiện persona ``name`` quanh mốc ``now_iso``.

    Ghi:
      - ``events``: append-only ``{student_uid, type, payload, at, scenario}``
        với ``at = now + offset_minutes`` (âm = quá khứ);
      - ``learner_profiles/{uid}``: profile_init + ``last_active_at`` (sự kiện
        muộn nhất) + ``updated_at = now``.

    Returns:
        Summary thuyết minh demo: scenario, student_uid, events_written,
        expected_rule_at_now, danh sách (at, type, expected_rule).

    Raises:
        ValueError: scenario không tồn tại hoặc ``now`` sai định dạng ISO.
    """
    now = _validate_iso(now_iso, "now")
    scenarios = load_scenarios()
    if name not in scenarios:
        raise ValueError(
            f"Scenario {name!r} không tồn tại — chọn một trong: {', '.join(sorted(scenarios))}"
        )
    scenario = scenarios[name]
    student_uid: str = scenario["student_uid"]
    database = db if db is not None else _get_db()

    written: list[dict[str, Any]] = []
    for event_spec in scenario["events"]:
        at = plus_hours(now, float(event_spec["offset_minutes"]) / _MINUTES_PER_HOUR)
        # Whitelist field tường minh — trường thuyết minh (_NARRATION_KEYS)
        # trong fixture KHÔNG bao giờ lọt vào event log thật.
        doc = {
            "student_uid": student_uid,
            "type": event_spec["type"],
            "payload": {
                k: v
                for k, v in dict(event_spec.get("payload", {})).items()
                if k not in _NARRATION_KEYS
            },
            "at": at,
            "scenario": name,
        }
        database.collection("events").document().set(doc)
        written.append(
            {"at": at, "type": doc["type"], "expected_rule": event_spec.get("expected_rule")}
        )

    profile = materialize_profile(scenario["profile_init"], now)
    last_active_at = max(row["at"] for row in written)
    profile["last_active_at"] = last_active_at
    profile["updated_at"] = now
    database.collection("learner_profiles").document(student_uid).set(profile)

    summary = {
        "scenario": name,
        "student_uid": student_uid,
        "now": now,
        "events_written": len(written),
        "profile_written": True,
        "last_active_at": last_active_at,
        "expected_rule_at_now": scenario.get("expected_rule_at_now"),
        "events": written,
    }
    logger.info(
        "Đã bơm scenario %s cho %s: %d events quanh mốc %s",
        name, student_uid, len(written), now,
    )
    return summary


def set_virtual_clock(
    offset_days: float, db=None, now_iso: Optional[str] = None
) -> dict[str, Any]:
    """Lưu offset đồng hồ ảo vào ``demo_state/clock`` (D9 — Demo Panel tua giờ)."""
    base = _validate_iso(now_iso, "now") if now_iso else timeutil.now_iso()
    database = db if db is not None else _get_db()
    database.collection(CLOCK_COLLECTION).document(CLOCK_DOC_ID).set(
        {"offset_days": float(offset_days), "set_at": base}
    )
    effective = plus_hours(base, float(offset_days) * _HOURS_PER_DAY)
    logger.info("Đồng hồ ảo: offset %.2f ngày (effective_now=%s)", offset_days, effective)
    return {"offset_days": float(offset_days), "set_at": base, "effective_now": effective}


def get_effective_now(db=None, base_now_iso: Optional[str] = None) -> str:
    """``now`` hiệu lực = now thật (hoặc ``base_now_iso``) + offset đồng hồ ảo.

    Chưa set clock → trả nguyên base (offset 0). Đây là nguồn ``now`` mà tầng
    router truyền xuống engine trong chế độ demo.
    """
    base = _validate_iso(base_now_iso, "base_now") if base_now_iso else timeutil.now_iso()
    database = db if db is not None else _get_db()
    snap = database.collection(CLOCK_COLLECTION).document(CLOCK_DOC_ID).get()
    if not snap.exists:
        return base
    offset_days = float(snap.to_dict().get("offset_days", 0.0))
    if offset_days == 0.0:
        return base
    return plus_hours(base, offset_days * _HOURS_PER_DAY)


# ---------------------------------------------------------------------------
# Endpoints (mount qua backend/admin/router.py — prefix /admin + /demo)
# ---------------------------------------------------------------------------

router = APIRouter(prefix="/demo", tags=["admin-demo"])


class InjectRequest(BaseModel):
    scenario: str
    now: Optional[str] = None  # ISO 8601; bỏ trống = now thật (timeutil)


class ClockRequest(BaseModel):
    offset_days: float


@router.post("/inject")
async def inject_endpoint(
    body: InjectRequest,
    admin: CurrentUser = Depends(require_role("admin")),  # noqa: B008
) -> dict[str, Any]:
    """Bơm kịch bản persona (admin) — 400 khi scenario/now không hợp lệ."""
    try:
        summary = inject_scenario(
            body.scenario, body.now or timeutil.now_iso(), db=_get_db()
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)
        ) from exc
    logger.info("Admin %s inject scenario %s", admin.uid, body.scenario)
    return summary


@router.post("/clock")
async def clock_endpoint(
    body: ClockRequest,
    admin: CurrentUser = Depends(require_role("admin")),  # noqa: B008
) -> dict[str, Any]:
    """Tua đồng hồ ảo demo (admin) — lưu demo_state/clock."""
    result = set_virtual_clock(body.offset_days, db=_get_db())
    logger.info("Admin %s tua đồng hồ ảo %+.2f ngày", admin.uid, body.offset_days)
    return result


# ---------------------------------------------------------------------------
# CLI: python -m backend.admin.demo --scenario minh --now 2026-07-21T19:30:00+07:00
# ---------------------------------------------------------------------------


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m backend.admin.demo",
        description="Injector demo P2: bơm chuỗi sự kiện persona / tua đồng hồ ảo",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--scenario", choices=sorted(load_scenarios()), help="persona cần bơm"
    )
    group.add_argument(
        "--clock-offset-days", type=float, help="offset đồng hồ ảo (ngày, âm = lùi)"
    )
    parser.add_argument(
        "--now", default=None, help="mốc thời gian ISO 8601 (mặc định: now thật)"
    )
    args = parser.parse_args(argv)

    if args.scenario:
        result = inject_scenario(
            args.scenario, args.now or timeutil.now_iso(), db=_get_db()
        )
    else:
        result = set_virtual_clock(
            args.clock_offset_days, db=_get_db(), now_iso=args.now
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
