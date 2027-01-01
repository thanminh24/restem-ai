"""Property test máy cá nhân hóa P2 (workstream C — hypothesis).

Bất biến kiểm chứng (specs/p2-personalization/spec.md "Định nghĩa xong"):
  1. I2: với MỌI profile/Bank sinh ngẫu nhiên (kể cả rỗng/bẩn/thiếu field),
     đề xuất KHÔNG BAO GIỜ trỏ tới content chưa ``status='published'`` và
     engine KHÔNG raise exception.
  2. Dữ liệu rỗng → ``rule_fired == R11_du_lieu_thieu_fallback`` (không đoán mò).
  3. Với chuỗi quan sát ngẫu nhiên: mastery LUÔN nằm trong [0, 1].
  4. Log sinh ra LUÔN đủ field schema §5.4 (specs/refs/rules-r0-r12.md §4).

Hợp đồng import: engine của workstream A — ``rule_engine.evaluate(ctx)`` với
ctx dict {profile, events, trigger_event, overrides, content_bank, lessons,
rules_config, recent_logs, now, extra_inputs} (khớp make_ctx trong
test_rule_engine.py của A), ``learner_model.update_mastery(m, n_obs, score,
difficulty)``, ``service.get_next(db, uid, now=)`` + ``service.list_logs``.
Khi A CHƯA land, module skip với lý do rõ ràng — verify cuối phase chạy lại.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import plus_hours

# Workstream A — chưa land thì skip cả module (ghi rõ trong summary phase)
_SKIP_REASON = "Workstream A (backend/reco/{}) chưa land — verify cuối phase chạy lại"
C = pytest.importorskip("backend.reco.constants", reason=_SKIP_REASON.format("constants.py"))
rule_engine = pytest.importorskip(
    "backend.reco.rule_engine", reason=_SKIP_REASON.format("rule_engine.py")
)
learner_model = pytest.importorskip(
    "backend.reco.learner_model", reason=_SKIP_REASON.format("learner_model.py")
)
reco_service = pytest.importorskip(
    "backend.reco.service", reason=_SKIP_REASON.format("service.py")
)
reco_logs = pytest.importorskip("backend.reco.logs", reason=_SKIP_REASON.format("logs.py"))

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_RULE_IDS = {
    rule["ruleId"]
    for rule in json.loads(
        (REPO_ROOT / "db" / "seed" / "rules_config.json").read_text(encoding="utf-8")
    )["rules"]
}
COURSE_SEED = json.loads(
    (REPO_ROOT / "db" / "seed" / "course_nhap_mon_lap_trinh.json").read_text(encoding="utf-8")
)

BASE_NOW = "2026-07-21T09:00:00+00:00"
STUDENT_UID = "hs_property"

SKILLS = [
    "bien_so", "kieu_du_lieu", "nhap_xuat", "toan_tu", "dieu_kien",
    "dieu_kien_long", "vong_lap", "vong_lap_long", "ham", "tham_so",
    "danh_sach", "chuoi_ky_tu", "su_kien_block", "go_loi", "thuat_toan",
]
DIFFICULTIES = ["cung_co", "chuan", "thu_thach"]
EVENT_TYPES = [
    "lesson_done", "quiz_submit", "quiz_result", "exercise_result",
    "code_submit", "login", "placement_done", "lesson_abandon", "video_progress",
]
LESSON_IDS = [lesson["id"] for lesson in COURSE_SEED["lessons"]]

# Tên chuẩn rule_fired (spec P2) = ruleId seed + 2 mã rẽ nhánh quiz
CANONICAL_RULES = SEED_RULE_IDS | {"QUIZ_NEXT", "QUIZ_STD"}

# Field bắt buộc theo schema §5.4 NGUYÊN VĂN (refs §4)
LOG_54_FIELDS = (
    "student_id", "timestamp", "trigger_event", "inputs",
    "rule_fired", "recommendation", "reason_vi", "teacher_override",
)


def _make_ctx(
    profile: dict[str, Any],
    events: list[dict[str, Any]],
    bank: list[dict[str, Any]],
    now: str,
    trigger: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Ctx đúng hợp đồng evaluate() của A (test_rule_engine.make_ctx)."""
    return {
        "profile": profile,
        "events": events,
        "trigger_event": trigger,
        "overrides": [],
        "content_bank": bank,
        "lessons": [dict(lesson) for lesson in COURSE_SEED["lessons"]],
        "rules_config": None,  # None = engine dùng DEFAULT_RULES_CONFIG
        "recent_logs": [],
        "now": now,
        "extra_inputs": {},
    }


def _seed_service_db(
    profile: Optional[dict[str, Any]], bank: list[dict[str, Any]]
) -> DemoFirestore:
    """DemoFirestore đúng bố cục service của A đọc (fixture golden_personas)."""
    db = DemoFirestore(seed={})
    for lesson in COURSE_SEED["lessons"]:
        db.collection("lessons").document(lesson["id"]).set(dict(lesson))
    for item in bank:
        db.collection("content_items").document(item["id"]).set(dict(item))
    if profile is not None and profile != {}:
        db.collection("learner_profiles").document(STUDENT_UID).set(dict(profile))
    return db


# ---------------------------------------------------------------------------
# Strategy sinh dữ liệu (kể cả rỗng/bẩn/thiếu field)
# ---------------------------------------------------------------------------

_iso_st = st.integers(min_value=-24 * 30, max_value=0).map(
    lambda hours: plus_hours(BASE_NOW, hours)
)

_mastery_st = st.dictionaries(
    st.sampled_from(SKILLS), st.floats(min_value=0.0, max_value=1.0), max_size=5
)
_n_obs_st = st.dictionaries(
    st.sampled_from(SKILLS), st.integers(min_value=0, max_value=30), max_size=5
)

# Hồ sơ "bẩn": field tùy chọn có thể THIẾU hẳn, rỗng, hoặc None
_profile_st = st.one_of(
    st.just({}),
    st.fixed_dictionaries(
        {},
        optional={
            "mastery": _mastery_st,
            "n_obs": _n_obs_st,
            "pace_sec_per_unit": st.one_of(st.none(), st.floats(min_value=1, max_value=600)),
            "streak_days": st.integers(min_value=0, max_value=60),
            "last_active_at": st.one_of(st.none(), _iso_st),
            "pref_format": st.sampled_from(["video", "slide"]),
            "grade": st.integers(min_value=6, max_value=9),
            "goal_vi": st.sampled_from(["", "Làm game", "Làm web"]),
            "placement_done": st.booleans(),
            "completed_lessons": st.lists(st.sampled_from(LESSON_IDS), max_size=5),
        },
    ),
)

_payload_st = st.fixed_dictionaries(
    {},
    optional={
        "skill": st.sampled_from(SKILLS),
        "lesson_id": st.sampled_from(LESSON_IDS),
        "content_id": st.sampled_from(["it_a", "it_b", "ct_x"]),
        "difficulty": st.sampled_from(DIFFICULTIES),
        "correct": st.booleans(),
        "n_correct": st.integers(min_value=0, max_value=4),
        "n_total": st.just(4),
        "avg_time_per_q_sec": st.integers(min_value=5, max_value=600),
        "standard_time_per_q_sec": st.just(90),
        "completion": st.floats(min_value=0.0, max_value=1.0),
        "first_try_correct": st.booleans(),
    },
)

_event_st = st.builds(
    lambda typ, at, payload: {
        "student_uid": STUDENT_UID, "type": typ, "at": at, "payload": payload
    },
    typ=st.sampled_from(EVENT_TYPES),
    at=_iso_st,
    payload=_payload_st,
)
_events_st = st.lists(_event_st, max_size=8)

_STATUSES = ["draft", "in_review", "published"]
_ITEM_TYPES = ["video", "slide", "quiz", "exercise"]

_bank_item_st = st.builds(
    lambda i, lesson_id, itype, diff, skills, status, minutes: {
        "id": f"item_{i}",
        "lesson_id": lesson_id,
        "type": itype,
        "variant": {"difficulty": diff, "grade_voice": ""},
        "skill": skills,
        "status": status,
        "est_minutes": minutes,
        "payload": {},
        "origin": "ai_draft",
    },
    i=st.integers(min_value=0, max_value=10_000),
    lesson_id=st.sampled_from(LESSON_IDS),
    itype=st.sampled_from(_ITEM_TYPES),
    diff=st.sampled_from(DIFFICULTIES),
    skills=st.lists(st.sampled_from(SKILLS), min_size=0, max_size=2),
    status=st.sampled_from(_STATUSES),
    minutes=st.integers(min_value=1, max_value=45),
)
_bank_st = st.lists(_bank_item_st, max_size=10, unique_by=lambda item: item["id"])

_PROPERTY_SETTINGS = settings(
    max_examples=30,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)


def _minimal_published_bank() -> list[dict[str, Any]]:
    """Bank tối thiểu: mỗi độ khó 1 item published cho bài đầu lộ trình."""
    return [
        {
            "id": f"item_pub_{diff}",
            "lesson_id": "ct-thinking",
            "type": "quiz",
            "variant": {"difficulty": diff, "grade_voice": ""},
            "skill": ["thuat_toan"],
            "status": "published",
            "est_minutes": 5,
            "payload": {},
            "origin": "ai_draft",
        }
        for diff in DIFFICULTIES
    ]


# ---------------------------------------------------------------------------
# Hợp đồng tên rule: constants của A phải khớp ruleId seed (spec P2 chốt tên)
# ---------------------------------------------------------------------------


def test_ten_rule_constants_khop_seed_rules_config():
    rule_consts = {
        value
        for name, value in vars(C).items()
        if name.startswith("RULE_") and isinstance(value, str)
    }
    assert rule_consts, "constants.py phải khai báo RULE_* (tên chuẩn rule_fired)"
    la = rule_consts - CANONICAL_RULES
    assert not la, (
        f"constants RULE_* lệch tên chuẩn spec P2 / db/seed/rules_config.json: {sorted(la)}"
    )


# ---------------------------------------------------------------------------
# Property 1 — I2: không exception, không bao giờ đề xuất content chưa published
# ---------------------------------------------------------------------------


class TestI2KhongDeXuatChuaPublished:
    @_PROPERTY_SETTINGS
    @given(
        profile=_profile_st,
        events=_events_st,
        bank=_bank_st,
        trigger=st.one_of(st.none(), _event_st),
    )
    def test_khong_exception_va_chi_published(self, profile, events, bank, trigger):
        result = rule_engine.evaluate(
            _make_ctx(profile, events, bank, BASE_NOW, trigger=trigger)
        )  # không được nổ với bất kỳ dữ liệu nào

        unpublished = {item["id"] for item in bank if item.get("status") != "published"}
        assert result.content_id is None or result.content_id not in unpublished, (
            f"I2 VỠ: đề xuất {result.content_id} có status != published "
            f"(rule {result.rule_fired})"
        )
        assert result.rule_fired in CANONICAL_RULES

    @_PROPERTY_SETTINGS
    @given(profile=_profile_st, events=_events_st)
    def test_bank_rong_van_khong_exception(self, profile, events):
        """Bank trống hoàn toàn — cold start không làm hệ thống gãy (content_gap)."""
        result = rule_engine.evaluate(_make_ctx(profile, events, [], BASE_NOW))
        assert result.content_id is None or isinstance(result.content_id, str)
        assert result.rule_fired in CANONICAL_RULES


# ---------------------------------------------------------------------------
# Property 2 — dữ liệu rỗng → R11 fallback (không đoán mò)
# ---------------------------------------------------------------------------


class TestDuLieuRongR11:
    def test_profile_rong_events_rong_ve_R11(self):
        result = rule_engine.evaluate(
            _make_ctx({}, [], _minimal_published_bank(), BASE_NOW)
        )
        assert result.rule_fired == "R11_du_lieu_thieu_fallback", (
            f"Hồ sơ trống phải rơi về R11, gặp: {result.rule_fired}"
        )
        assert result.reason_vi and result.reason_vi.strip()

    @_PROPERTY_SETTINGS
    @given(bank=_bank_st)
    def test_profile_rong_moi_bank_van_co_ket_qua_khong_loi(self, bank):
        result = rule_engine.evaluate(_make_ctx({}, [], bank, BASE_NOW))
        assert result.rule_fired in CANONICAL_RULES

    def test_service_ho_so_trong_fallback_R11_khong_loi(self):
        """student2 demo-script: hồ sơ trống dữ liệu → R11 🟡, hệ thống không sập."""
        db = _seed_service_db(None, _minimal_published_bank())
        decision = reco_service.get_next(db, STUDENT_UID, now=BASE_NOW)
        assert decision["rule_fired"] == "R11_du_lieu_thieu_fallback"


# ---------------------------------------------------------------------------
# Property 3 — mastery luôn trong [0,1] với chuỗi quan sát ngẫu nhiên
# ---------------------------------------------------------------------------


class TestMasteryTrong01:
    @_PROPERTY_SETTINGS
    @given(
        start=st.floats(min_value=0.0, max_value=1.0),
        stream=st.lists(
            st.tuples(
                st.sampled_from(DIFFICULTIES),
                st.floats(min_value=0.0, max_value=1.0),  # score = %test case đúng
            ),
            min_size=1,
            max_size=25,
        ),
    )
    def test_moi_chuoi_quan_sat_mastery_khong_thoat_bien(self, start, stream):
        mastery = start
        for n_obs, (difficulty, score) in enumerate(stream):
            mastery = learner_model.update_mastery(mastery, n_obs, score, difficulty)
            assert 0.0 <= mastery <= 1.0, (
                f"Mastery thoát biên [0,1]: {mastery} "
                f"(difficulty={difficulty}, score={score})"
            )

    @_PROPERTY_SETTINGS
    @given(
        stream=st.lists(
            st.tuples(
                st.sampled_from(SKILLS),
                st.sampled_from(DIFFICULTIES),
                st.floats(min_value=0.0, max_value=1.0),
            ),
            min_size=1,
            max_size=15,
        )
    )
    def test_apply_observation_giu_bat_bien_va_khong_dot_bien(self, stream):
        profile: dict[str, Any] = {"mastery": {}, "n_obs": {}}
        for skill, difficulty, score in stream:
            profile = learner_model.apply_observation(
                profile, skill, score, difficulty, now=BASE_NOW
            )
            for s, value in profile["mastery"].items():
                assert 0.0 <= value <= 1.0, f"mastery[{s}]={value} ngoài [0,1]"
            for s, n in profile["n_obs"].items():
                assert isinstance(n, int) and n >= 0


# ---------------------------------------------------------------------------
# Property 4 — log luôn đủ field schema §5.4 (tầng service, log thật vào DB)
# ---------------------------------------------------------------------------


def _assert_log_schema(row: dict[str, Any]) -> None:
    for field in LOG_54_FIELDS:
        assert field in row, f"Log thiếu field §5.4 '{field}': {sorted(row)}"
    # REQUIRED_LOG_FIELDS của A cũng phải được thỏa (2 nguồn cùng khớp)
    for field in reco_logs.REQUIRED_LOG_FIELDS:
        assert field in row, f"Log thiếu field REQUIRED_LOG_FIELDS '{field}'"

    reco = row["recommendation"]
    assert isinstance(reco, dict), "recommendation phải là object {content_id, variant}"
    assert set(reco.keys()) >= {"content_id", "variant"}
    assert isinstance(row["reason_vi"], str) and row["reason_vi"].strip(), (
        "reason_vi bắt buộc (bất biến D1: mọi đề xuất kèm reason_vi)"
    )
    assert row["rule_fired"] in CANONICAL_RULES, (
        f"rule_fired {row['rule_fired']!r} ngoài bộ tên chuẩn spec P2"
    )
    assert isinstance(row["inputs"], dict), "inputs phải là snapshot dict"
    if "content_gap" in row and row["content_gap"] is not None:
        assert row["content_gap"] in (True, False)


class TestLogSchema54:
    @_PROPERTY_SETTINGS
    @given(profile=_profile_st, bank=_bank_st)
    def test_get_next_luon_ghi_log_du_field_va_published(self, profile, bank):
        db = _seed_service_db(profile, bank)
        decision = reco_service.get_next(db, STUDENT_UID, now=BASE_NOW)  # không nổ

        unpublished = {item["id"] for item in bank if item.get("status") != "published"}
        assert decision.get("content_id") is None or (
            decision["content_id"] not in unpublished
        ), "I2 VỠ ở tầng service"

        logs = reco_service.list_logs(db, STUDENT_UID, limit=50)
        assert logs, "GET /next phải GHI recommendation_logs (spec P2 API)"
        for row in logs:
            _assert_log_schema(row)

    def test_ho_so_kieu_minh_log_du_field(self):
        """Deterministic: hồ sơ mastery thấp (n≥6) — log R1 phải đủ schema §5.4."""
        profile = {
            "mastery": {"vong_lap": 0.28, "bien_so": 0.7, "thuat_toan": 0.7},
            "n_obs": {"vong_lap": 7, "bien_so": 8, "thuat_toan": 8},
            "pace_sec_per_unit": 112,
            "grade": 6,
            "pref_format": "video",
            "placement_done": True,
            "last_active_at": BASE_NOW,
            "completed_lessons": ["ct-thinking", "blockly-basics"],
        }
        bank = _minimal_published_bank() + [
            {
                "id": "bt_vonglap_cungco_prop",
                "lesson_id": "blockly-loops-practice",
                "type": "exercise",
                "variant": {"difficulty": "cung_co", "grade_voice": ""},
                "skill": ["vong_lap"],
                "status": "published",
                "est_minutes": 8,
                "payload": {},
                "origin": "ai_draft",
            }
        ]
        db = _seed_service_db(profile, bank)
        reco_service.get_next(db, STUDENT_UID, now=BASE_NOW)
        logs = reco_service.list_logs(db, STUDENT_UID, limit=10)
        assert logs, "Hồ sơ đầy đủ dữ liệu phải sinh recommendation_logs"
        for row in logs:
            _assert_log_schema(row)
