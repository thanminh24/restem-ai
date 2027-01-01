from types import SimpleNamespace

import pytest

from db.seed.prod_seed import _require_own_password, _seed_demo_access


@pytest.mark.parametrize("value", [None, "", "short", "demo-password"])
def test_real_project_refuses_a_missing_or_known_password(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SEED_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("SEED_PASSWORD", value)
    with pytest.raises(SystemExit):
        _require_own_password()


def test_real_project_accepts_its_own_password(monkeypatch):
    monkeypatch.setenv("SEED_PASSWORD", "a-long-private-value")
    _require_own_password()


def test_seed_demo_access_wires_roles_profiles_and_stable_class():
    calls: list[tuple[str, object]] = []
    uids = {
        "student1@example.com": "student-uid",
        "teacher1@example.com": "teacher-uid",
    }

    seed = SimpleNamespace(
        seed_demo_users=lambda: calls.append(("auth", None)) or uids,
        seed_demo_user_docs=lambda value: calls.append(("profiles", value)),
        seed_demo_class=lambda value: calls.append(("class", value))
        or {"id": "demo-class-trqk5y", "code": "TRQK5Y"},
    )

    result_uids, demo_class = _seed_demo_access(seed)

    assert result_uids == uids
    assert demo_class == {"id": "demo-class-trqk5y", "code": "TRQK5Y"}
    assert calls == [("auth", None), ("profiles", uids), ("class", uids)]
