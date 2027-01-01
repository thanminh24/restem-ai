"""Unit tests cho hợp đồng vai trò P0 — shared/auth.py.

Phủ: demo token 5 vai, token sai định dạng → 401, magic admin@ đã bị gỡ,
require_role 403 (admin luôn qua), verify_id_token đọc claim role,
fallback student khi thiếu claim.
"""
from __future__ import annotations

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from backend.shared.auth import (
    DEFAULT_ROLE,
    VALID_ROLES,
    CurrentUser,
    get_current_user,
    require_admin,
    require_role,
)
from backend.shared.config import settings


def _build_app() -> FastAPI:
    app = FastAPI()

    @app.get("/me")
    async def me(user: CurrentUser = Depends(get_current_user)):
        return {
            "uid": user.uid,
            "email": user.email,
            "role": user.role,
            "is_admin": user.is_admin,
        }

    @app.get("/teacher-only")
    async def teacher_only(user: CurrentUser = Depends(require_role("teacher"))):
        return {"role": user.role}

    @app.get("/content-or-reviewer")
    async def content_or_reviewer(
        user: CurrentUser = Depends(require_role("content", "reviewer")),
    ):
        return {"role": user.role}

    @app.get("/admin-only")
    async def admin_only(user: CurrentUser = Depends(require_admin)):
        return {"role": user.role}

    return app


client = TestClient(_build_app())


def _hdr(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def demo_mode(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)


# ── Demo token: 5 vai hợp lệ ─────────────────────────────────────────────────


@pytest.mark.parametrize("role", VALID_ROLES)
def test_demo_token_each_role(demo_mode, role):
    res = client.get("/me", headers=_hdr(f"demo:u-{role}:{role}@example.com:{role}"))
    assert res.status_code == 200
    body = res.json()
    assert body["uid"] == f"u-{role}"
    assert body["email"] == f"{role}@example.com"
    assert body["role"] == role
    assert body["is_admin"] is (role == "admin")


# ── Demo token: sai hợp đồng → 401 ───────────────────────────────────────────


def test_demo_token_three_parts_401(demo_mode):
    res = client.get("/me", headers=_hdr("demo:u1:u1@example.com"))
    assert res.status_code == 401


def test_demo_token_invalid_role_401(demo_mode):
    res = client.get("/me", headers=_hdr("demo:u1:u1@example.com:hacker"))
    assert res.status_code == 401


def test_demo_token_empty_uid_401(demo_mode):
    res = client.get("/me", headers=_hdr("demo::u1@example.com:student"))
    assert res.status_code == 401


def test_demo_token_five_parts_401(demo_mode):
    res = client.get("/me", headers=_hdr("demo:u1:u1@example.com:student:extra"))
    assert res.status_code == 401


def _install_failing_verify(monkeypatch):
    """Token đi vào đường verify Firebase thật và bị từ chối (không gọi mạng)."""
    import backend.shared.firestore_client as fsc
    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(fsc, "ensure_firebase_app", lambda: object())

    def _raise(token, **kwargs):
        raise ValueError("not a valid Firebase ID token")

    monkeypatch.setattr(fb_auth, "verify_id_token", _raise)


def test_legacy_demo_token_removed(demo_mode, monkeypatch):
    """Magic `demo-token` cũ không còn đặc quyền — bị coi như token Firebase rác."""
    _install_failing_verify(monkeypatch)
    res = client.get("/me", headers=_hdr("demo-token"))
    assert res.status_code == 401


def test_admin_email_magic_removed(demo_mode):
    """Email admin@* KHÔNG còn tự động thành admin — quyền chỉ từ phần <role>."""
    res = client.get("/me", headers=_hdr("demo:u9:admin@example.com:student"))
    assert res.status_code == 200
    assert res.json()["is_admin"] is False
    assert res.json()["role"] == "student"


def test_demo_token_rejected_when_demo_mode_off(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", False)
    _install_failing_verify(monkeypatch)
    res = client.get("/me", headers=_hdr("demo:u1:u1@example.com:admin"))
    assert res.status_code == 401


# ── Header thiếu / sai định dạng ─────────────────────────────────────────────


def test_missing_header_401():
    assert client.get("/me").status_code == 401


def test_non_bearer_header_401():
    res = client.get("/me", headers={"Authorization": "Token abc"})
    assert res.status_code == 401


def test_empty_bearer_token_401():
    res = client.get("/me", headers={"Authorization": "Bearer "})
    assert res.status_code == 401


# ── require_role: 403 sai vai, admin luôn qua ────────────────────────────────


def test_require_role_wrong_role_403(demo_mode):
    res = client.get(
        "/teacher-only", headers=_hdr("demo:hs1:hs1@example.com:student")
    )
    assert res.status_code == 403


def test_require_role_matching_role_200(demo_mode):
    res = client.get(
        "/teacher-only", headers=_hdr("demo:gv1:gv1@example.com:teacher")
    )
    assert res.status_code == 200


@pytest.mark.parametrize(
    "path", ["/teacher-only", "/content-or-reviewer", "/admin-only"]
)
def test_admin_passes_every_require_role(demo_mode, path):
    res = client.get(path, headers=_hdr("demo:qt1:qt1@example.com:admin"))
    assert res.status_code == 200


def test_require_role_multi_roles(demo_mode):
    ok = client.get(
        "/content-or-reviewer", headers=_hdr("demo:rv1:rv1@example.com:reviewer")
    )
    assert ok.status_code == 200
    denied = client.get(
        "/content-or-reviewer", headers=_hdr("demo:gv1:gv1@example.com:teacher")
    )
    assert denied.status_code == 403


def test_require_admin_backward_compat(demo_mode):
    denied = client.get(
        "/admin-only", headers=_hdr("demo:gv1:gv1@example.com:teacher")
    )
    assert denied.status_code == 403


def test_require_role_invalid_declaration_raises():
    with pytest.raises(ValueError):
        require_role("hacker")


# ── verify_id_token: đọc claim role, fallback student ────────────────────────


@pytest.fixture()
def firebase_verify(monkeypatch):
    """Mock verify_id_token + bỏ qua khởi tạo app thật.

    Ghi lại kwargs của lần gọi cuối để assert ``check_revoked=True``.
    """
    import backend.shared.firestore_client as fsc

    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(fsc, "ensure_firebase_app", lambda: object())
    calls: list[dict] = []

    def _install(decoded: dict):
        import firebase_admin.auth as fb_auth

        def _verify(token, **kwargs):
            calls.append(kwargs)
            return decoded

        monkeypatch.setattr(fb_auth, "verify_id_token", _verify)

    _install.calls = calls  # type: ignore[attr-defined]
    return _install


def test_verified_token_reads_role_claim(firebase_verify):
    firebase_verify({"uid": "f1", "email": "gv@example.com", "role": "teacher"})
    res = client.get("/me", headers=_hdr("real-firebase-token"))
    assert res.status_code == 200
    assert res.json()["role"] == "teacher"


def test_verified_token_without_claim_falls_back_student(firebase_verify):
    firebase_verify({"uid": "f2", "email": "moi@example.com"})
    res = client.get("/me", headers=_hdr("real-firebase-token"))
    assert res.status_code == 200
    assert res.json()["role"] == DEFAULT_ROLE
    assert res.json()["is_admin"] is False


def test_verified_token_invalid_claim_falls_back_student(firebase_verify):
    firebase_verify({"uid": "f3", "email": "x@example.com", "role": "superuser"})
    res = client.get("/me", headers=_hdr("real-firebase-token"))
    assert res.status_code == 200
    assert res.json()["role"] == DEFAULT_ROLE


def test_invalid_firebase_token_401(monkeypatch):
    import backend.shared.firestore_client as fsc
    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(fsc, "ensure_firebase_app", lambda: object())

    def _raise(token, **kwargs):
        raise ValueError("bad token")

    monkeypatch.setattr(fb_auth, "verify_id_token", _raise)
    res = client.get("/me", headers=_hdr("garbage"))
    assert res.status_code == 401


# ── check_revoked=True: token thu hồi / tài khoản khóa / lỗi chứng chỉ ───────


def test_verify_passes_check_revoked_true(firebase_verify):
    firebase_verify({"uid": "f1", "email": "gv@example.com", "role": "teacher"})
    res = client.get("/me", headers=_hdr("real-firebase-token"))
    assert res.status_code == 200
    assert firebase_verify.calls, "verify_id_token phải được gọi"
    assert firebase_verify.calls[-1].get("check_revoked") is True


def _install_raising_verify(monkeypatch, exc: Exception):
    import backend.shared.firestore_client as fsc
    import firebase_admin.auth as fb_auth

    monkeypatch.setattr(settings, "demo_mode", False)
    monkeypatch.setattr(fsc, "ensure_firebase_app", lambda: object())

    def _raise(token, **kwargs):
        raise exc

    monkeypatch.setattr(fb_auth, "verify_id_token", _raise)


def test_revoked_token_401_with_vi_message(monkeypatch):
    import firebase_admin.auth as fb_auth

    _install_raising_verify(monkeypatch, fb_auth.RevokedIdTokenError("revoked"))
    res = client.get("/me", headers=_hdr("revoked-token"))
    assert res.status_code == 401
    assert "thu hồi" in res.json()["detail"]


def test_disabled_user_401_with_vi_message(monkeypatch):
    import firebase_admin.auth as fb_auth

    _install_raising_verify(monkeypatch, fb_auth.UserDisabledError("disabled"))
    res = client.get("/me", headers=_hdr("disabled-user-token"))
    assert res.status_code == 401
    assert "vô hiệu hóa" in res.json()["detail"]


def test_certificate_fetch_error_401_with_vi_message(monkeypatch):
    import firebase_admin.auth as fb_auth

    _install_raising_verify(
        monkeypatch, fb_auth.CertificateFetchError("cert fetch failed", cause=None)
    )
    res = client.get("/me", headers=_hdr("any-token"))
    assert res.status_code == 401
    assert "thử lại" in res.json()["detail"]


# ── CurrentUser bất biến ─────────────────────────────────────────────────────


def test_current_user_is_frozen():
    user = CurrentUser(uid="u1", email="u1@example.com", role="student")
    with pytest.raises(Exception):
        user.role = "admin"  # type: ignore[misc]
