"""Contract tests cho Admin API cấp vai — backend/admin/router.py.

Phủ: 401 (không token), 403 (không phải admin), 200 (admin, mock firebase),
422 (role ngoài 5 vai), 404 (user không tồn tại), GET /users trả vai đúng.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore

client = TestClient(app)

ADMIN = {"Authorization": "Bearer demo:qt1:admin@example.com:admin"}
STUDENT = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}


@pytest.fixture()
def demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


@pytest.fixture()
def firebase_app_mocked(monkeypatch):
    """Bỏ qua khởi tạo firebase app thật trong _firebase_auth()."""
    import backend.shared.firestore_client as fsc

    monkeypatch.setattr(fsc, "ensure_firebase_app", lambda: object())


def test_admin_routes_registered():
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/admin/users" in paths
    assert "/api/v1/admin/users/{uid}/role" in paths
    assert "/api/v1/admin/users/{uid}" in paths


def test_set_role_requires_auth():
    res = client.post("/api/v1/admin/users/u1/role", json={"role": "teacher"})
    assert res.status_code == 401


def test_list_users_requires_auth():
    assert client.get("/api/v1/admin/users").status_code == 401


def test_set_role_forbidden_for_student(demo_mode):
    res = client.post(
        "/api/v1/admin/users/u1/role", json={"role": "teacher"}, headers=STUDENT
    )
    assert res.status_code == 403


def test_list_users_forbidden_for_student(demo_mode):
    assert client.get("/api/v1/admin/users", headers=STUDENT).status_code == 403


def test_deactivate_user_forbidden_for_student(demo_mode):
    res = client.delete("/api/v1/admin/users/u1", headers=STUDENT)
    assert res.status_code == 403


def test_deactivate_user_disables_auth_and_marks_profile(
    demo_mode, firebase_app_mocked, monkeypatch
):
    """DELETE là soft-delete: khóa Auth và giữ profile kèm audit marker."""
    import backend.shared.firestore_client as fsc
    import firebase_admin.auth as fb_auth

    store = DemoFirestore(seed={})
    updated = []
    monkeypatch.setattr(fsc, "get_db", lambda: store)
    monkeypatch.setattr(
        fb_auth, "update_user", lambda uid, **kwargs: updated.append((uid, kwargs))
    )

    res = client.delete("/api/v1/admin/users/u1", headers=ADMIN)

    assert res.status_code == 204
    assert updated == [("u1", {"disabled": True})]
    profile = store.collection("users").document("u1").get().to_dict()
    assert profile["deactivated_by"] == "qt1"
    assert profile["deactivated_at"]


def test_set_role_success_revokes_refresh_tokens(demo_mode, firebase_app_mocked, monkeypatch):
    """Đổi vai thành công: set claim → PHẢI revoke_refresh_tokens (token cũ chết ngay)."""
    import firebase_admin.auth as fb_auth

    calls = []
    revoked = []

    def _fake_set_claims(uid, claims):
        calls.append((uid, claims))

    monkeypatch.setattr(fb_auth, "set_custom_user_claims", _fake_set_claims)
    monkeypatch.setattr(fb_auth, "revoke_refresh_tokens", lambda uid: revoked.append(uid))

    res = client.post(
        "/api/v1/admin/users/u1/role", json={"role": "teacher"}, headers=ADMIN
    )
    assert res.status_code == 200
    assert res.json() == {"uid": "u1", "role": "teacher"}
    assert calls == [("u1", {"role": "teacher"})]
    assert revoked == ["u1"], "Phải thu hồi refresh tokens sau khi đổi vai"


def test_set_role_revoke_failure_503(demo_mode, firebase_app_mocked, monkeypatch):
    """Set claim OK nhưng revoke lỗi → 503 (admin biết để thử lại)."""
    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(fb_auth, "set_custom_user_claims", lambda uid, claims: None)

    def _raise(uid):
        raise RuntimeError("revoke failed")

    monkeypatch.setattr(fb_auth, "revoke_refresh_tokens", _raise)

    res = client.post(
        "/api/v1/admin/users/u1/role", json={"role": "teacher"}, headers=ADMIN
    )
    assert res.status_code == 503


def test_set_role_invalid_role_422(demo_mode, firebase_app_mocked):
    res = client.post(
        "/api/v1/admin/users/u1/role", json={"role": "hacker"}, headers=ADMIN
    )
    assert res.status_code == 422


def test_set_role_user_not_found_404(demo_mode, firebase_app_mocked, monkeypatch):
    import firebase_admin.auth as fb_auth

    def _raise(uid, claims):
        raise fb_auth.UserNotFoundError("no such user")

    monkeypatch.setattr(fb_auth, "set_custom_user_claims", _raise)

    res = client.post(
        "/api/v1/admin/users/ghost/role", json={"role": "teacher"}, headers=ADMIN
    )
    assert res.status_code == 404


def test_set_role_firebase_error_503(demo_mode, firebase_app_mocked, monkeypatch):
    import firebase_admin.auth as fb_auth

    def _raise(uid, claims):
        raise RuntimeError("emulator down")

    monkeypatch.setattr(fb_auth, "set_custom_user_claims", _raise)

    res = client.post(
        "/api/v1/admin/users/u1/role", json={"role": "teacher"}, headers=ADMIN
    )
    assert res.status_code == 503


def _fake_user(uid, email, role=None, disabled=False):
    return SimpleNamespace(
        uid=uid,
        email=email,
        display_name=None,
        custom_claims={"role": role} if role else None,
        disabled=disabled,
    )


def test_list_users_success(demo_mode, firebase_app_mocked, monkeypatch):
    import firebase_admin.auth as fb_auth

    page = SimpleNamespace(
        iterate_all=lambda: iter(
            [
                _fake_user("u1", "hs1@example.com", role="student"),
                _fake_user("u2", "gv1@example.com", role="teacher"),
                _fake_user("u3", "moi@example.com", role=None),  # chưa có claim
            ]
        )
    )
    monkeypatch.setattr(fb_auth, "list_users", lambda: page)

    res = client.get("/api/v1/admin/users", headers=ADMIN)
    assert res.status_code == 200
    users = {u["uid"]: u for u in res.json()["users"]}
    assert users["u1"]["role"] == "student"
    assert users["u2"]["role"] == "teacher"
    # User chưa có claim → hiển thị vai mặc định student
    assert users["u3"]["role"] == "student"


def test_list_users_firebase_error_503(demo_mode, firebase_app_mocked, monkeypatch):
    import firebase_admin.auth as fb_auth

    def _raise():
        raise RuntimeError("emulator down")

    monkeypatch.setattr(fb_auth, "list_users", _raise)

    res = client.get("/api/v1/admin/users", headers=ADMIN)
    assert res.status_code == 503


# ── GET /users?limit= — mặc định 200, tối đa 1000 ────────────────────────────


def _install_many_users(monkeypatch, n: int):
    import firebase_admin.auth as fb_auth

    page = SimpleNamespace(
        iterate_all=lambda: iter(
            _fake_user(f"u{i}", f"u{i}@example.com", role="student") for i in range(n)
        )
    )
    monkeypatch.setattr(fb_auth, "list_users", lambda: page)


def test_list_users_respects_limit_param(demo_mode, firebase_app_mocked, monkeypatch):
    _install_many_users(monkeypatch, 10)
    res = client.get("/api/v1/admin/users?limit=3", headers=ADMIN)
    assert res.status_code == 200
    assert len(res.json()["users"]) == 3


def test_list_users_default_limit_200(demo_mode, firebase_app_mocked, monkeypatch):
    _install_many_users(monkeypatch, 250)
    res = client.get("/api/v1/admin/users", headers=ADMIN)
    assert res.status_code == 200
    assert len(res.json()["users"]) == 200


@pytest.mark.parametrize("bad_limit", [0, -5, 1001, "abc"])
def test_list_users_invalid_limit_422(demo_mode, firebase_app_mocked, monkeypatch, bad_limit):
    _install_many_users(monkeypatch, 5)
    res = client.get(f"/api/v1/admin/users?limit={bad_limit}", headers=ADMIN)
    assert res.status_code == 422
