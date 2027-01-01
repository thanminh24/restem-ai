"""Test injector demo P2 (workstream C) — backend/admin/demo.py.

Phủ (TDD trước — spec p2-personalization "C — fixtures + injector + property"):
  - fixture persona_events.json đủ 4 persona minh/lan/tuan/ha (refs §6);
  - inject_scenario ghi events append-only (student_uid/type/payload/at ISO,
    KHÔNG rò expected_rule/ghi_chu) + learner_profiles từ profile_init,
    trường *_days_ago đổi thành ISO so với now (D9: engine nhận now từ caller);
  - đồng hồ ảo demo_state/clock: set_virtual_clock + get_effective_now;
  - CLI python -m backend.admin.demo --scenario minh --now <ISO>;
  - endpoint POST /api/v1/admin/demo/{inject,clock} — require_role admin;
  - validator seed db/seed/{rules_config,profiles_20}.json (nạp qua emulator_seed).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.admin import demo as demo_mod
from backend.main import app
from backend.shared.demo_firestore import DemoFirestore
from backend.shared.timeutil import plus_hours

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_PATH = REPO_ROOT / "backend" / "tests" / "fixtures" / "persona_events.json"
RULES_CONFIG_PATH = REPO_ROOT / "db" / "seed" / "rules_config.json"
PROFILES_PATH = REPO_ROOT / "db" / "seed" / "profiles_20.json"

NOW = "2026-07-21T19:30:00+00:00"

client = TestClient(app)
ADMIN = {"Authorization": "Bearer demo:qt1:admin@example.com:admin"}
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}


@pytest.fixture()
def db() -> DemoFirestore:
    return DemoFirestore(seed={})


@pytest.fixture()
def demo_mode(monkeypatch):
    from backend.shared.config import settings

    monkeypatch.setattr(settings, "demo_mode", True)


@pytest.fixture()
def injected_db(monkeypatch, db):
    """Endpoint/CLI dùng db in-memory riêng cho từng test (không đụng singleton)."""
    monkeypatch.setattr(demo_mod, "_get_db", lambda: db)
    return db


def _events_of(db: DemoFirestore, uid: str) -> list[dict]:
    return [
        snap.to_dict()
        for snap in db.collection("events").where("student_uid", "==", uid).stream()
    ]


# ---------------------------------------------------------------------------
# Fixture persona_events.json
# ---------------------------------------------------------------------------


class TestPersonaFixture:
    def test_du_4_persona_theo_refs(self):
        scenarios = demo_mod.load_scenarios()
        assert set(scenarios) == {"minh", "lan", "tuan", "ha"}

    def test_moi_scenario_du_truong_bat_buoc(self):
        for name, sc in demo_mod.load_scenarios().items():
            assert sc["student_uid"].startswith("hs_"), name
            assert isinstance(sc["profile_init"], dict), name
            assert len(sc["events"]) >= 3, name
            for event in sc["events"]:
                assert isinstance(event["offset_minutes"], (int, float)), name
                assert event["type"], name
                assert isinstance(event["payload"], dict), name

    def test_minh_dung_kich_ban_dinh_i1(self):
        """Chuỗi Minh phải chứa R1 rồi R2 (kịch bản PHẢI chạy đúng trong demo)."""
        minh = demo_mod.load_scenarios()["minh"]
        rules = [e.get("expected_rule") for e in minh["events"] if e.get("expected_rule")]
        assert rules == ["R1_mastery_thap", "R2_sai_lien_tiep"]
        assert minh["profile_init"]["mastery"]["vong_lap"] == 0.35


# ---------------------------------------------------------------------------
# inject_scenario
# ---------------------------------------------------------------------------


class TestInjectScenario:
    def test_minh_ghi_du_su_kien_dung_thu_tu_thoi_gian(self, db):
        summary = demo_mod.inject_scenario("minh", NOW, db=db)

        fixture_events = demo_mod.load_scenarios()["minh"]["events"]
        rows = _events_of(db, "hs_minh")
        assert len(rows) == len(fixture_events) == summary["events_written"]

        for row in rows:
            assert row["student_uid"] == "hs_minh"
            assert row["type"]
            assert isinstance(row["payload"], dict)
            datetime.fromisoformat(row["at"])  # ISO hợp lệ — nổ nếu sai
            # Metadata thuyết minh KHÔNG được rò vào event log thật
            assert "expected_rule" not in row
            assert "ghi_chu" not in row
            assert row["scenario"] == "minh"

        ats = sorted(row["at"] for row in rows)
        assert ats[0] == plus_hours(NOW, 0)  # offset 0 = đúng now
        expected_last = plus_hours(NOW, fixture_events[-1]["offset_minutes"] / 60)
        assert ats[-1] == expected_last

    def test_minh_ghi_profile_init_va_last_active(self, db):
        demo_mod.inject_scenario("minh", NOW, db=db)
        snap = db.collection("learner_profiles").document("hs_minh").get()
        assert snap.exists
        profile = snap.to_dict()
        assert profile["mastery"]["vong_lap"] == 0.35
        assert profile["updated_at"] == NOW
        # last_active_at = sự kiện muộn nhất (offset 51 phút)
        assert profile["last_active_at"] == plus_hours(NOW, 51 / 60)

    def test_ha_vang_3_ngay_last_active_qua_khu(self, db):
        demo_mod.inject_scenario("ha", NOW, db=db)
        profile = db.collection("learner_profiles").document("hs_ha").get().to_dict()
        assert profile["last_active_at"] == plus_hours(NOW, -72)  # 3 ngày trước
        assert profile["streak_days"] == 21

    def test_tuan_doi_truong_tuong_doi_thanh_iso(self, db):
        demo_mod.inject_scenario("tuan", NOW, db=db)
        profile = db.collection("learner_profiles").document("hs_tuan").get().to_dict()
        assert profile["catchup_started_at"] == plus_hours(NOW, -15 * 24)
        assert "catchup_started_days_ago" not in profile
        assert profile["skill_gaps"] == ["dieu_kien"]
        assert profile["joined_late_weeks"] == 4

    def test_summary_tra_ve_du_thong_tin_thuyet_minh(self, db):
        summary = demo_mod.inject_scenario("ha", NOW, db=db)
        assert summary["scenario"] == "ha"
        assert summary["student_uid"] == "hs_ha"
        assert summary["expected_rule_at_now"] == "R6_vang_3_ngay"
        assert summary["now"] == NOW

    def test_scenario_la_bao_loi_ro_rang(self, db):
        with pytest.raises(ValueError, match="khong_ton_tai"):
            demo_mod.inject_scenario("khong_ton_tai", NOW, db=db)

    def test_now_sai_dinh_dang_bao_loi(self, db):
        with pytest.raises(ValueError):
            demo_mod.inject_scenario("minh", "hom-qua-19h", db=db)


# ---------------------------------------------------------------------------
# Đồng hồ ảo demo_state/clock
# ---------------------------------------------------------------------------


class TestVirtualClock:
    def test_set_va_get_effective_now(self, db):
        result = demo_mod.set_virtual_clock(3, db=db, now_iso=NOW)
        assert result["offset_days"] == 3

        doc = db.collection("demo_state").document("clock").get()
        assert doc.exists
        assert doc.to_dict()["offset_days"] == 3

        assert demo_mod.get_effective_now(db=db, base_now_iso=NOW) == plus_hours(NOW, 72)

    def test_chua_set_clock_thi_now_giu_nguyen(self, db):
        assert demo_mod.get_effective_now(db=db, base_now_iso=NOW) == NOW

    def test_offset_am_tua_nguoc(self, db):
        demo_mod.set_virtual_clock(-2.5, db=db, now_iso=NOW)
        assert demo_mod.get_effective_now(db=db, base_now_iso=NOW) == plus_hours(NOW, -60)

    def test_set_lai_ghi_de_offset_cu(self, db):
        demo_mod.set_virtual_clock(3, db=db, now_iso=NOW)
        demo_mod.set_virtual_clock(7, db=db, now_iso=NOW)
        assert db.collection("demo_state").document("clock").get().to_dict()["offset_days"] == 7


# ---------------------------------------------------------------------------
# CLI python -m backend.admin.demo
# ---------------------------------------------------------------------------


class TestCli:
    def test_cli_scenario(self, injected_db, capsys):
        exit_code = demo_mod.main(["--scenario", "minh", "--now", NOW])
        assert exit_code == 0
        assert len(_events_of(injected_db, "hs_minh")) == 9
        out = json.loads(capsys.readouterr().out)
        assert out["scenario"] == "minh"

    def test_cli_clock(self, injected_db, capsys):
        exit_code = demo_mod.main(["--clock-offset-days", "3", "--now", NOW])
        assert exit_code == 0
        doc = injected_db.collection("demo_state").document("clock").get()
        assert doc.to_dict()["offset_days"] == 3

    def test_cli_khong_tham_so_bao_loi(self, injected_db):
        with pytest.raises(SystemExit):
            demo_mod.main([])


# ---------------------------------------------------------------------------
# Endpoints POST /api/v1/admin/demo/{inject,clock}
# ---------------------------------------------------------------------------


class TestDemoEndpoints:
    def test_routes_da_mount(self):
        paths = {getattr(r, "path", "") for r in app.routes}
        assert "/api/v1/admin/demo/inject" in paths
        assert "/api/v1/admin/demo/clock" in paths

    def test_inject_khong_token_401(self):
        res = client.post("/api/v1/admin/demo/inject", json={"scenario": "minh"})
        assert res.status_code == 401

    def test_inject_student_403(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/inject", json={"scenario": "minh"}, headers=STUDENT
        )
        assert res.status_code == 403

    def test_inject_admin_ok(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/inject",
            json={"scenario": "minh", "now": NOW},
            headers=ADMIN,
        )
        assert res.status_code == 200
        body = res.json()
        assert body["student_uid"] == "hs_minh"
        assert body["events_written"] == 9
        assert len(_events_of(injected_db, "hs_minh")) == 9

    def test_inject_scenario_la_400(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/inject", json={"scenario": "ghost"}, headers=ADMIN
        )
        assert res.status_code == 400

    def test_inject_now_sai_400(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/inject",
            json={"scenario": "minh", "now": "hom-qua"},
            headers=ADMIN,
        )
        assert res.status_code == 400

    def test_clock_admin_ok(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/clock", json={"offset_days": 3}, headers=ADMIN
        )
        assert res.status_code == 200
        assert res.json()["offset_days"] == 3
        assert injected_db.collection("demo_state").document("clock").get().exists

    def test_clock_student_403(self, demo_mode, injected_db):
        res = client.post(
            "/api/v1/admin/demo/clock", json={"offset_days": 3}, headers=STUDENT
        )
        assert res.status_code == 403


# ---------------------------------------------------------------------------
# Seed fixtures db/seed/{rules_config,profiles_20}.json + validator emulator_seed
# ---------------------------------------------------------------------------


def _load_emulator_seed_module():
    """Nạp db/seed/emulator_seed.py theo đường dẫn file (db/ không phải package)."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "emulator_seed_under_test", REPO_ROOT / "db" / "seed" / "emulator_seed.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSeedFixtures:
    def test_rules_config_14_rule_dung_thu_tu_xet(self):
        """Thứ tự XÉT chuẩn (sửa tích hợp P2 — khớp constants.py, giải bằng 4
        persona refs §6): R0 đầu; R7b/R7/R6 trước nhóm học thuật; R2 trước R1;
        R11 cuối. Persona Tuấn T6' đòi R7b thắng R1 dù mastery < 0.4."""
        data = json.loads(RULES_CONFIG_PATH.read_text(encoding="utf-8"))
        rules = data["rules"]
        assert [r["ruleId"] for r in rules] == [
            "R0_giao_vien_override",
            "R7b_nguy_co_bo_hoc",
            "R7_vang_7_ngay",
            "R6_vang_3_ngay",
            "R2_sai_lien_tiep",
            "R1_mastery_thap",
            "R3_hoc_vuot",
            "R4_toc_do_cham",
            "R5_toc_do_nhanh",
            "R8_le_ch_giai_dap",
            "R9_doi_dinh_dang",
            "R10_cau_noi_block_python",
            "R12_quen_kien_thuc",
            "R11_du_lieu_thieu_fallback",
        ]
        priorities = [r["priority"] for r in rules]
        assert priorities == sorted(priorities), "priority phải tăng dần theo thứ tự xét"
        # Khớp priority mặc định engine — DB đè lên default không đổi thứ tự
        from backend.reco.constants import DEFAULT_RULES_CONFIG
        for rule in rules:
            assert rule["priority"] == DEFAULT_RULES_CONFIG[rule["ruleId"]]["priority"], (
                f"{rule['ruleId']}: priority seed lệch engine default"
            )
        for rule in rules:
            assert rule["enabled"] is True
            assert isinstance(rule["params"], dict)
            assert rule["reason_vi_template"].strip()
            assert rule["description_vi"].strip()

    def test_rules_config_nguong_nguyen_van_theo_bang_refs(self):
        data = json.loads(RULES_CONFIG_PATH.read_text(encoding="utf-8"))
        by_id = {r["ruleId"]: r["params"] for r in data["rules"]}
        assert by_id["R0_giao_vien_override"]["override_window_days"] == 7
        assert by_id["R1_mastery_thap"]["mastery_max"] == 0.4
        assert by_id["R1_mastery_thap"]["min_n_obs"] == 6
        assert by_id["R2_sai_lien_tiep"]["wrong_same_skill_per_session"] == 2
        assert by_id["R3_hoc_vuot"]["mastery_min"] == 0.85
        assert by_id["R3_hoc_vuot"]["speed_ratio_min"] == 1.3
        assert by_id["R3_hoc_vuot"]["min_n_obs"] == 6
        assert by_id["R4_toc_do_cham"]["slow_ratio_min"] == 2.0
        assert by_id["R5_toc_do_nhanh"]["abandon_streak"] == 2
        assert by_id["R6_vang_3_ngay"]["absent_days"] == 3
        assert by_id["R7_vang_7_ngay"]["absent_days"] == 7
        assert by_id["R7_vang_7_ngay"]["abandons_per_week"] == 4
        assert by_id["R7b_nguy_co_bo_hoc"]["catchup_weeks"] == 2
        assert by_id["R7b_nguy_co_bo_hoc"]["mastery_max"] == 0.6
        assert by_id["R8_le_ch_giai_dap"]["completion_max"] == 0.5
        assert by_id["R10_cau_noi_block_python"]["first_try_correct_streak"] == 3
        assert by_id["R12_quen_kien_thuc"]["mastery_min"] == 0.6
        assert by_id["R12_quen_kien_thuc"]["idle_days"] == 14

    def test_profiles_20_dung_phan_bo_demo_script(self):
        data = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
        profiles = data["profiles"]
        assert len(profiles) == 20
        uids = [p["uid"] for p in profiles]
        assert len(set(uids)) == 20, "uid phải duy nhất"

        by_uid = {p["uid"]: p for p in profiles}
        # 6 hồ sơ đặc tả nguyên văn
        minh = by_uid["hs_minh"]["profile"]
        assert minh["mastery"] == {"bien_so": 0.7, "dieu_kien": 0.6, "vong_lap": 0.35}
        lan = by_uid["hs_lan"]["profile"]
        assert abs(
            sum(lan["mastery"].values()) / len(lan["mastery"]) - 0.88
        ) < 0.005, "Lan mastery trung bình 0.88"

        empty = [p for p in profiles if not p["profile"]["mastery"]]
        assert len(empty) == 3, "1 đặc tả + 2 tự dựng hồ sơ trống dữ liệu"

        abandoners = [
            p
            for p in profiles
            if sum(1 for e in p.get("events", []) if e["type"] == "lesson_abandon") >= 2
        ]
        assert len(abandoners) >= 2, "tối thiểu 2 hồ sơ bỏ ngang (R5)"

        absent_3 = [
            p
            for p in profiles
            if (p["profile"].get("last_active_days_ago") or 0) >= 3
        ]
        assert len(absent_3) >= 1, "tối thiểu 1 hồ sơ vắng 3+ ngày (R6)"

        late = [p for p in profiles if p["profile"].get("joined_late_weeks") == 4]
        assert len(late) == 1, "đúng 1 hồ sơ vào trễ 4 tuần (R7b)"

        grades = {p["profile"]["grade"] for p in profiles}
        assert grades == {6, 7, 8, 9}
        formats = {p["profile"]["pref_format"] for p in profiles}
        assert formats == {"video", "slide"}
        masteries = [
            v for p in profiles for v in p["profile"]["mastery"].values()
        ]
        assert min(masteries) <= 0.25 and max(masteries) >= 0.88, "trải dải 0.2–0.9"

    def test_emulator_seed_validator_chan_du_lieu_hong(self):
        seed_mod = _load_emulator_seed_module()

        rules_data = json.loads(RULES_CONFIG_PATH.read_text(encoding="utf-8"))
        seed_mod._validate_rules_config(rules_data)  # hợp lệ — không nổ

        thieu_rule = {"rules": rules_data["rules"][:13]}
        with pytest.raises(ValueError):
            seed_mod._validate_rules_config(thieu_rule)

        profiles_data = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
        seed_mod._validate_profiles(profiles_data)  # hợp lệ — không nổ

        thieu_profile = {"profiles": profiles_data["profiles"][:19]}
        with pytest.raises(ValueError):
            seed_mod._validate_profiles(thieu_profile)
