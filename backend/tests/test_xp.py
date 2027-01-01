"""TDD P3 (workstream A) — XP idempotent bằng doc id tất định (spec p3 §Quyết định).

Hợp đồng:
- ``xp_ledger/{uid}__{reason}__{ref}`` — ghi lần 2 cùng khóa là NO-OP (không cộng đôi).
- ``reason ∈ lesson_unit_done | quiz_pass | login_daily | badge | streak_bonus``.
- Mức XP: unit_done +5, quiz ≥80% +20, 40–79% +10, <40% +5, login_daily +1, badge +15.
- ``level = floor(xp_total/100) + 1`` — server tính, client không bao giờ gửi.
"""
from __future__ import annotations

import pytest

from backend.learn import constants as L
from backend.learn import xp_service
from backend.shared.demo_firestore import DemoFirestore

NOW = "2026-07-20T19:30:00+00:00"
UID = "hs1"


@pytest.fixture()
def db():
    return DemoFirestore(seed={})


def _ledger_docs(db, uid):
    return [
        (s.id, s.to_dict())
        for s in db.collection("xp_ledger").where("student_uid", "==", uid).stream()
    ]


# ── Mức XP đúng spec ─────────────────────────────────────────────────────────


def test_muc_xp_dung_spec():
    assert L.XP_UNIT_DONE == 5
    assert L.XP_QUIZ_BY_BAND == {"cao": 20, "kha": 10, "can_cung_co": 5}
    assert L.XP_LOGIN_DAILY == 1
    assert L.XP_BADGE == 15
    assert L.XP_PER_LEVEL == 100


def test_reason_hop_le_du_5_loai():
    assert L.XP_REASONS == frozenset(
        {"lesson_unit_done", "quiz_pass", "login_daily", "badge", "streak_bonus"}
    )


# ── Khóa tất định + level ────────────────────────────────────────────────────


def test_ledger_key_tat_dinh():
    key = xp_service.ledger_key(UID, "login_daily", "2026-07-20")
    assert key == "hs1__login_daily__2026-07-20"


def test_ledger_key_thieu_phan_nao_no_value_error():
    with pytest.raises(ValueError):
        xp_service.ledger_key("", "login_daily", "2026-07-20")
    with pytest.raises(ValueError):
        xp_service.ledger_key(UID, "login_daily", "")


def test_level_floor_100_cong_1():
    assert xp_service.level_for_xp(0) == 1
    assert xp_service.level_for_xp(99) == 1
    assert xp_service.level_for_xp(100) == 2
    assert xp_service.level_for_xp(250) == 3
    # Dữ liệu bẩn → không nổ, coi như 0
    assert xp_service.level_for_xp(None) == 1  # type: ignore[arg-type]


# ── award_xp idempotent ──────────────────────────────────────────────────────


def test_award_lan_dau_ghi_ledger_va_cong_vao_profile(db):
    out = xp_service.award_xp(
        db, student_uid=UID, delta=5, reason="lesson_unit_done",
        ref="it1__2026-07-20", at=NOW,
    )
    assert out == {"awarded": True, "xp_delta": 5, "xp_total": 5, "level": 1}

    snap = db.collection("xp_ledger").document(
        "hs1__lesson_unit_done__it1__2026-07-20"
    ).get()
    assert snap.exists, "Doc id phải tất định {uid}__{reason}__{ref}"
    doc = snap.to_dict()
    assert doc["student_uid"] == UID
    assert doc["delta"] == 5
    assert doc["reason"] == "lesson_unit_done"
    assert doc["ref"] == "it1__2026-07-20"
    assert doc["at"] == NOW

    profile = db.collection("learner_profiles").document(UID).get().to_dict()
    assert profile["xp_total"] == 5
    assert profile["level"] == 1


def test_award_lan_hai_cung_khoa_la_no_op(db):
    kwargs = dict(student_uid=UID, delta=5, reason="lesson_unit_done",
                  ref="it1__2026-07-20", at=NOW)
    xp_service.award_xp(db, **kwargs)
    out2 = xp_service.award_xp(db, **kwargs)

    assert out2["awarded"] is False
    assert out2["xp_delta"] == 0
    assert out2["xp_total"] == 5, "Nộp lại KHÔNG cộng đôi"
    assert len(_ledger_docs(db, UID)) == 1, "Chỉ một bản ghi ledger cho một khóa"


def test_award_ref_khac_ngay_khac_cong_tiep(db):
    xp_service.award_xp(db, student_uid=UID, delta=5, reason="lesson_unit_done",
                        ref="it1__2026-07-20", at=NOW)
    out = xp_service.award_xp(db, student_uid=UID, delta=5, reason="lesson_unit_done",
                              ref="it1__2026-07-21", at=NOW)
    assert out["awarded"] is True
    assert out["xp_total"] == 10
    assert len(_ledger_docs(db, UID)) == 2


def test_award_len_level_khi_du_100(db):
    xp_service.award_xp(db, student_uid=UID, delta=15, reason="badge",
                        ref="ve_doi_hinh", at=NOW)
    db.collection("learner_profiles").document(UID).update({"xp_total": 95})
    out = xp_service.award_xp(db, student_uid=UID, delta=20, reason="quiz_pass",
                              ref="q1__2026-07-20", at=NOW)
    assert out["xp_total"] == 115
    assert out["level"] == 2


def test_award_reason_ngoai_danh_sach_no_value_error(db):
    with pytest.raises(ValueError):
        xp_service.award_xp(db, student_uid=UID, delta=5, reason="hack",
                            ref="x", at=NOW)


def test_award_delta_khong_duong_no_value_error(db):
    with pytest.raises(ValueError):
        xp_service.award_xp(db, student_uid=UID, delta=0, reason="badge",
                            ref="x", at=NOW)
    with pytest.raises(ValueError):
        xp_service.award_xp(db, student_uid=UID, delta=-5, reason="badge",
                            ref="x", at=NOW)


def test_award_profile_du_lieu_ban_van_chay(db):
    db.collection("learner_profiles").document(UID).set({"xp_total": "rác"})
    out = xp_service.award_xp(db, student_uid=UID, delta=1, reason="login_daily",
                              ref="2026-07-20", at=NOW)
    assert out["xp_total"] == 1
    assert out["level"] == 1
