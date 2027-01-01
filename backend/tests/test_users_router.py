"""Đăng ký hồ sơ người dùng — POST/GET /api/v1/users/me.

Trọng tâm là các RANH GIỚI, không phải happy path: client không được tự khai
uid/email/XP, không được tự nâng quyền, và gọi lại lần hai không được đạp mất
tiến độ của người đã dùng lâu.
"""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.shared.auth import CurrentUser, get_current_user
from backend.users import service as users_service
from backend.users.schemas import UserProfileUpsertRequest

client = TestClient(app)


def _dang_nhap_gia(uid="hs-1", email="hs1@example.com", role="student"):
    """Ghi đè dependency xác thực — mô phỏng đã verify xong ID token Firebase."""
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        uid=uid, email=email, role=role
    )


@pytest.fixture(autouse=True)
def _don_dep():
    yield
    app.dependency_overrides.clear()


def test_routes_da_dang_ky():
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/users/me" in paths


def test_chua_dang_nhap_thi_401():
    res = client.post("/api/v1/users/me", json={})
    assert res.status_code == 401


class _FakeDoc:
    def __init__(self, data=None):
        self._data = data
        self.exists = data is not None

    def to_dict(self):
        return dict(self._data or {})


class _FakeRef:
    def __init__(self, store, uid):
        self._store, self._uid = store, uid

    def get(self, transaction=None):
        return _FakeDoc(self._store.get(self._uid))

    def set(self, data, merge=False):
        if merge and self._uid in self._store:
            self._store[self._uid].update(data)
        else:
            self._store[self._uid] = dict(data)

    def update(self, data):
        self._store.setdefault(self._uid, {}).update(data)


class _FakeCollection:
    def __init__(self, store):
        self._store = store

    def document(self, uid):
        return _FakeRef(self._store, uid)


class _FakeDb:
    def __init__(self, store):
        self._store = store

    def collection(self, name):
        assert name == "users", f"collection lạ: {name}"
        return _FakeCollection(self._store)


@pytest.fixture
def store(monkeypatch):
    data: dict[str, dict] = {}
    monkeypatch.setattr(users_service, "_db", lambda: _FakeDb(data))
    # Các test hồ sơ không cần Firebase Auth thật; test claim bên dưới thay
    # bằng fake ghi nhận lời gọi để kiểm hợp đồng Admin SDK.
    monkeypatch.setattr(
        users_service,
        "_firebase_auth",
        lambda: SimpleNamespace(set_custom_user_claims=lambda uid, claims: None),
    )
    return data


def test_dang_ky_tao_ho_so_moi(store):
    _dang_nhap_gia()
    res = client.post("/api/v1/users/me", json={"display_name": "Học sinh Một"})
    assert res.status_code == 201
    body = res.json()
    assert body["uid"] == "hs-1"
    assert body["display_name"] == "Học sinh Một"
    assert body["created"] is True
    # XP mới luôn bằng 0 — client không gửi được XP.
    assert body["xp"] == 0
    assert body["role"] == "student"


def test_email_lay_tu_token_khong_lay_tu_body(store):
    """Khai email người khác trong body không được ăn thua."""
    _dang_nhap_gia(uid="hs-2", email="that@example.com")
    res = client.post(
        "/api/v1/users/me",
        json={"display_name": "Kẻ giả mạo", "email": "nan_nhan@example.com"},
    )
    assert res.status_code == 201
    assert res.json()["email"] == "that@example.com"


def test_khong_the_tu_gui_xp(store):
    _dang_nhap_gia(uid="hs-3")
    res = client.post("/api/v1/users/me", json={"xp": 999999})
    assert res.status_code == 201
    assert res.json()["xp"] == 0


def test_goi_lai_khong_dap_mat_xp_va_vai(store):
    """Trang đăng nhập gọi ở MỌI lần đăng nhập — lần hai phải là không-ghi."""
    _dang_nhap_gia(uid="hs-4")
    assert client.post("/api/v1/users/me", json={"display_name": "Cũ"}).status_code == 201

    # Người dùng đã học một thời gian: có XP, đã được admin nâng vai.
    store["hs-4"]["xp"] = 250
    store["hs-4"]["role"] = "teacher"

    res = client.post("/api/v1/users/me", json={"display_name": "Tên mới toanh"})
    assert res.status_code == 200          # đã tồn tại, không phải tạo mới
    body = res.json()
    assert body["created"] is False
    assert body["xp"] == 250               # KHÔNG bị reset về 0
    assert body["role"] == "teacher"       # KHÔNG bị hạ vai
    assert body["display_name"] == "Cũ"    # không ghi đè


def test_vai_la_bi_ep_ve_student(store):
    """Tự khai 'admin' trong body không thành admin được."""
    _dang_nhap_gia(uid="hs-5")
    res = client.post("/api/v1/users/me", json={"role": "admin"})
    assert res.status_code == 201
    assert res.json()["role"] == "student"


def test_tu_chon_teacher_chi_doi_giao_dien(store):
    """Teacher tự đăng ký được lưu đúng vào hồ sơ ban đầu."""
    _dang_nhap_gia(uid="gv-1")
    res = client.post("/api/v1/users/me", json={"role": "teacher"})
    assert res.status_code == 201
    assert res.json()["role"] == "teacher"


def test_teacher_tu_dang_ky_duoc_cap_custom_claim(store, monkeypatch):
    """Claim phải được cấp sau khi profile teacher mới đã được tạo."""
    calls = []
    monkeypatch.setattr(
        users_service,
        "_firebase_auth",
        lambda: SimpleNamespace(
            set_custom_user_claims=lambda uid, claims: calls.append((uid, claims))
        ),
    )
    _dang_nhap_gia(uid="gv-claim")

    res = client.post("/api/v1/users/me", json={"role": "teacher"})

    assert res.status_code == 201
    assert calls == [("gv-claim", {"role": "teacher"})]


def test_retry_sua_custom_claim_sau_partial_failure(store, monkeypatch):
    calls = []

    def set_claim(uid, claims):
        calls.append((uid, claims))
        if len(calls) == 1:
            raise RuntimeError("Firebase Auth unavailable")

    monkeypatch.setattr(
        users_service,
        "_firebase_auth",
        lambda: SimpleNamespace(set_custom_user_claims=set_claim),
    )
    _dang_nhap_gia(uid="gv-retry")

    first = client.post("/api/v1/users/me", json={"role": "teacher"})
    assert first.status_code == 503
    assert store["gv-retry"]["role"] == "teacher"
    store["gv-retry"]["xp"] = 75

    second = client.post("/api/v1/users/me", json={"role": "teacher"})
    assert second.status_code == 200
    assert second.json()["xp"] == 75
    assert calls == [
        ("gv-retry", {"role": "teacher"}),
        ("gv-retry", {"role": "teacher"}),
    ]


def test_google_va_email_dung_chung_mot_duong(store):
    """Đăng nhập Google chỉ khác ở chỗ token có sẵn tên + ảnh."""
    _dang_nhap_gia(uid="ggl-1", email="ai@gmail.com")
    res = client.post(
        "/api/v1/users/me",
        json={"display_name": "Người Dùng Google", "photo_url": "https://x/a.png"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "ai@gmail.com"
    assert body["photo_url"] == "https://x/a.png"


def test_get_me_truoc_khi_dang_ky_tra_404(store):
    _dang_nhap_gia(uid="chua-co")
    assert client.get("/api/v1/users/me").status_code == 404


def test_get_me_sau_khi_dang_ky(store):
    _dang_nhap_gia(uid="hs-6", email="hs6@example.com")
    client.post("/api/v1/users/me", json={"display_name": "Sáu"})
    res = client.get("/api/v1/users/me")
    assert res.status_code == 200
    assert res.json()["display_name"] == "Sáu"
    assert res.json()["created"] is False


def test_display_name_qua_dai_bi_tu_choi(store):
    _dang_nhap_gia(uid="hs-7")
    res = client.post("/api/v1/users/me", json={"display_name": "x" * 200})
    assert res.status_code == 422


def test_schema_bo_qua_field_la():
    """Field ngoài hợp đồng (uid/email/xp) không lọt vào model."""
    body = UserProfileUpsertRequest(**{"display_name": "A", "uid": "giả", "xp": 5})
    assert not hasattr(body, "uid")
    assert not hasattr(body, "xp")


# ── PATCH /users/me + POST /users/me/xp ──────────────────────────────────────

def test_sua_ho_so_khong_dung_toi_xp_va_vai(store):
    _dang_nhap_gia(uid="hs-8")
    client.post("/api/v1/users/me", json={"display_name": "Cũ", "role": "teacher"})
    store["hs-8"]["xp"] = 77

    res = client.patch("/api/v1/users/me", json={"display_name": "Mới"})
    assert res.status_code == 200
    assert res.json()["display_name"] == "Mới"
    assert res.json()["xp"] == 77
    assert res.json()["role"] == "teacher"


def test_sua_ho_so_bo_qua_xp_role_gui_kem(store):
    """Schema không có xp/role nên gửi kèm cũng vô hiệu."""
    _dang_nhap_gia(uid="hs-9")
    client.post("/api/v1/users/me", json={"display_name": "A"})
    client.patch("/api/v1/users/me", json={"display_name": "B", "xp": 9999, "role": "admin"})
    assert store["hs-9"].get("xp", 0) == 0
    assert store["hs-9"]["role"] == "student"


def test_sua_ho_so_khi_chua_dang_ky_tra_404(store):
    _dang_nhap_gia(uid="chua-dang-ky")
    assert client.patch("/api/v1/users/me", json={"display_name": "X"}).status_code == 404


class _FakeTx:
    """Giao dịch giả — đủ để kiểm logic kiểm-rồi-ghi, không mô phỏng tranh chấp."""

    def set(self, ref, data, merge=False):
        ref.set(data, merge=merge)


class _FakeLedgerDb(_FakeDb):
    def __init__(self, users, ledger, posts=None, projects=None):
        super().__init__(users)
        self._cols = {
            "users": users,
            "xp_ledger": ledger,
            "posts": posts if posts is not None else {},
            "projects": projects if projects is not None else {},
        }

    def collection(self, name):
        return _FakeCollection(self._cols.setdefault(name, {}))

    def transaction(self):
        return _FakeTx()


@pytest.fixture
def xp_store(monkeypatch):
    users: dict[str, dict] = {}
    ledger: dict[str, dict] = {}
    posts: dict[str, dict] = {}
    projects: dict[str, dict] = {}
    db = _FakeLedgerDb(users, ledger, posts, projects)
    monkeypatch.setattr(users_service, "_db", lambda: db)
    # Không cần vá `firestore.transactional` nữa: `chay_giao_dich` tự nhận ra
    # transaction giả (không phải kiểu Transaction thật) và chạy thẳng hàm.
    return users, ledger, posts, projects


def test_cong_xp_server_quyet_so_diem(xp_store):
    users, _, posts, _ = xp_store
    _dang_nhap_gia(uid="hs-xp")
    users["hs-xp"] = {"uid": "hs-xp", "xp": 0, "role": "student"}
    posts["bai-1"] = {"author_id": "hs-xp"}

    res = client.post("/api/v1/users/me/xp", json={"action": "post_created", "ref": "bai-1"})
    assert res.status_code == 200
    assert res.json()["xp_delta"] == 5      # bảng ở server, không phải client gửi
    assert res.json()["xp_total"] == 5


def test_client_khong_gui_duoc_so_diem(xp_store):
    users, _, _, projects = xp_store
    _dang_nhap_gia(uid="hs-xp2")
    users["hs-xp2"] = {"uid": "hs-xp2", "xp": 0}
    projects["da-1"] = {"author_id": "nguoi-khac"}
    res = client.post(
        "/api/v1/users/me/xp",
        json={"action": "project_completed", "ref": "da-1",
              "xp_delta": 100000, "delta": 100000},
    )
    assert res.json()["xp_delta"] == 3, "số điểm phải theo bảng server"


def test_cong_xp_khong_nhan_doi_khi_goi_lai(xp_store):
    users, _, _, projects = xp_store
    _dang_nhap_gia(uid="hs-xp3")
    users["hs-xp3"] = {"uid": "hs-xp3", "xp": 0}
    projects["da1"] = {"author_id": "ai-do"}

    lan1 = client.post("/api/v1/users/me/xp", json={"action": "project_completed", "ref": "da1"})
    lan2 = client.post("/api/v1/users/me/xp", json={"action": "project_completed", "ref": "da1"})
    assert lan1.json()["xp_delta"] == 3
    assert lan2.json()["xp_delta"] == 0
    assert lan2.json()["da_cong_truoc_do"] is True
    assert lan2.json()["xp_total"] == 3, "bấm lại không được cộng đôi"


def test_hanh_dong_la_bi_tu_choi(xp_store):
    _dang_nhap_gia(uid="hs-xp4")
    res = client.post("/api/v1/users/me/xp", json={"action": "tu_che_ra", "ref": "x"})
    assert res.status_code == 400


# ── Chốt chặn chống in XP ────────────────────────────────────────────────────

def test_ref_bia_ra_khong_duoc_cong_xp(xp_store):
    """Đường in XP vô hạn: gọi lặp với ref ngẫu nhiên, mỗi lần một khoá mới."""
    users, _, _, _ = xp_store
    _dang_nhap_gia(uid="ke-gian")
    users["ke-gian"] = {"uid": "ke-gian", "xp": 0}
    res = client.post(
        "/api/v1/users/me/xp",
        json={"action": "post_created", "ref": "khong-ton-tai-dau"},
    )
    assert res.status_code == 404
    assert users["ke-gian"]["xp"] == 0


def test_khong_nhan_xp_cho_bai_cua_nguoi_khac(xp_store):
    users, _, posts, _ = xp_store
    _dang_nhap_gia(uid="ke-gian2")
    users["ke-gian2"] = {"uid": "ke-gian2", "xp": 0}
    posts["bai-nguoi-ta"] = {"author_id": "tac-gia-that"}
    res = client.post(
        "/api/v1/users/me/xp",
        json={"action": "post_created", "ref": "bai-nguoi-ta"},
    )
    assert res.status_code == 403
    assert users["ke-gian2"]["xp"] == 0


def test_ref_bat_buoc(xp_store):
    _dang_nhap_gia(uid="hs-xp5")
    assert client.post("/api/v1/users/me/xp", json={"action": "post_created"}).status_code == 422


def test_cong_xp_yeu_cau_dang_nhap(xp_store):
    app.dependency_overrides.clear()
    assert client.post("/api/v1/users/me/xp", json={"action": "post_created"}).status_code == 401
