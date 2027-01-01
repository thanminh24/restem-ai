"""Contract tests GET /api/v1/learn/leaderboard — BXH XP-nỗ-lực (spec P3, WS A).

Hợp đồng: top 10 + hạng của em; CHỈ xp_total/level/streak_days — payload KHÔNG
BAO GIỜ chứa điểm quiz hay mastery (ma trận "ai thấy gì" refs §7). Sort phía
server trong service (DemoFirestore không có orderBy — ghi chú trong service).
Student luôn xem hạng CHÍNH MÌNH; teacher truyền ?student_uid=.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import backend.shared.firestore_client as fsc
from backend.learn import service as learn_service
from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import now_iso

client = TestClient(app)

STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
TEACHER = {"Authorization": "Bearer demo:gv1:gv1@example.com:teacher"}
CONTENT = {"Authorization": "Bearer demo:ct1:ct1@example.com:content"}

_ALLOWED_KEYS = {"student_uid", "ten_hien_thi", "xp_total", "level", "streak_days"}


@pytest.fixture()
def db(monkeypatch):
    store = DemoFirestore(seed={})
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    # 12 học sinh: hs2..hs12 có XP 20..120, hs1 chỉ 10 → hs1 đứng NGOÀI top 10.
    # Hồ sơ cố tình chứa mastery/điểm — BXH tuyệt đối không được lộ.
    for i in range(1, 13):
        store.collection("learner_profiles").document(f"hs{i}").set({
            "display_name": f"Học sinh {i}",
            "xp_total": i * 10, "level": 1, "streak_days": i % 8,
            "mastery": {"vong_lap": 0.35}, "n_obs": {"vong_lap": 9},
            "last_quiz_score": 42, "updated_at": now_iso(),
        })
    store.collection("learner_profiles").document("hs_ban").set({
        "xp_total": "rác", "streak_days": None, "updated_at": now_iso(),
    })
    return store


# ── Phân quyền ───────────────────────────────────────────────────────────────


def test_leaderboard_khong_token_401(db):
    assert client.get("/api/v1/learn/leaderboard").status_code == 401


def test_leaderboard_vai_content_403(db):
    res = client.get("/api/v1/learn/leaderboard", headers=CONTENT)
    assert res.status_code == 403


# ── Top 10 + hạng của em, sort server ────────────────────────────────────────


def test_top_10_sap_xep_giam_dan_theo_xp(db):
    res = client.get("/api/v1/learn/leaderboard", headers=STUDENT)
    assert res.status_code == 200
    top = res.json()["top"]
    assert len(top) == 10, "Đúng top 10 dù có 13 hồ sơ"
    xps = [r["xp_total"] for r in top]
    assert xps == sorted(xps, reverse=True), "Server sort giảm dần theo XP"
    assert top[0]["student_uid"] == "hs12"
    assert top[0]["ten_hien_thi"] == "Học sinh 12"
    assert top[0]["xp_total"] == 120
    assert top[0]["level"] == 2, "level = floor(120/100)+1"


def test_hang_cua_em_ngoai_top_10_van_co(db):
    res = client.get("/api/v1/learn/leaderboard", headers=STUDENT)
    body = res.json()
    assert all(r["student_uid"] != "hs1" for r in body["top"])
    me = body["me"]
    assert me["student_uid"] == "hs1"
    assert me["rank"] == 12, "hs12..hs2 (11 em) trên hs1"
    assert me["xp_total"] == 10


def test_student_khong_nhom_hang_ban_khac_qua_param(db):
    res = client.get("/api/v1/learn/leaderboard",
                     params={"student_uid": "hs5"}, headers=STUDENT)
    assert res.status_code == 200
    assert res.json()["me"]["student_uid"] == "hs1", "Student luôn thấy hạng CHÍNH MÌNH"


def test_teacher_xem_hang_mot_em_hoac_khong_ai(db):
    res = client.get("/api/v1/learn/leaderboard", headers=TEACHER)
    assert res.status_code == 200
    assert res.json()["me"] is None
    res2 = client.get("/api/v1/learn/leaderboard",
                      params={"student_uid": "hs5"}, headers=TEACHER)
    assert res2.json()["me"]["student_uid"] == "hs5"
    assert res2.json()["me"]["rank"] == 8  # hs12..hs6 (7 em) trên hs5


# ── Payload CHỈ XP-nỗ-lực — không điểm, không mastery ───────────────────────


def test_payload_chi_xp_level_streak_khong_score_mastery(db):
    res = client.get("/api/v1/learn/leaderboard", headers=STUDENT)
    body = res.json()
    for row in body["top"]:
        assert set(row.keys()) == _ALLOWED_KEYS, f"Field lạ trong BXH: {row.keys()}"
    assert set(body["me"].keys()) == _ALLOWED_KEYS | {"rank"}
    assert "mastery" not in res.text, "BXH tuyệt đối không lộ mastery"
    assert "score" not in res.text, "BXH tuyệt đối không lộ điểm quiz"
    assert "n_obs" not in res.text


def test_ho_so_ban_khong_lam_vo_bxh(db):
    res = client.get("/api/v1/learn/leaderboard", headers=STUDENT)
    assert res.status_code == 200
    # hs_ban xp "rác" → coi như 0, không tên hiển thị → dùng uid
    rows = learn_service.leaderboard(db, me_uid="hs_ban")
    assert rows["me"]["xp_total"] == 0
    assert rows["me"]["ten_hien_thi"] == "hs_ban"
    assert rows["me"]["rank"] == 13


def test_ten_hien_thi_duoc_lay_tu_ho_so_dang_ky(db):
    """Registration stores identity in users, while learning state stays separate."""
    db.collection("learner_profiles").document("hs_moi").set({
        "xp_total": 5, "streak_days": 1, "updated_at": now_iso(),
    })
    db.collection("users").document("hs_moi").set({
        "display_name": "Bạn Mới", "role": "student",
    })

    rows = learn_service.leaderboard(db, me_uid="hs_moi")

    assert rows["me"]["ten_hien_thi"] == "Bạn Mới"


def test_dong_hang_xp_thi_thu_tu_on_dinh_theo_uid(db):
    db.collection("learner_profiles").document("hs_a").set(
        {"xp_total": 120, "streak_days": 1, "updated_at": now_iso()})
    out = learn_service.leaderboard(db, me_uid=None)
    top_uids = [r["student_uid"] for r in out["top"]]
    assert top_uids.index("hs12") < top_uids.index("hs_a") or \
        top_uids.index("hs_a") < top_uids.index("hs12")
    # cùng 120 XP: tie-break theo uid tăng dần — tất định, không flaky
    assert top_uids[:2] == sorted(["hs12", "hs_a"], key=str)
