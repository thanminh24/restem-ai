"""E2E: mọi lời gọi frontend → backend → Firestore sau đợt rewire.

Chạy trên Firestore emulator THẬT (không phải fake), với chính giáo trình đã di
trú, đi hết hành trình của một học sinh: đăng ký → kiểm tra đầu vào → mở bài →
làm quiz → ghi tiến độ → sự kiện cá nhân hóa.

Vì sao cần: mỗi tầng riêng lẻ xanh không có nghĩa là ghép lại thì chạy. Đợt
rewire đổi CẢ ba tầng cùng lúc (rules, backend, frontend), nên chỗ hỏng hay nằm
ở khớp nối — ví dụ client ghi thành công nhưng rules chặn, hoặc chấm được nhưng
tiến độ không vào đâu cả.

Chạy:
    firebase emulators:exec --only firestore --project restem-local \\
      'FIRESTORE_EMULATOR_HOST=127.0.0.1:8099 pytest backend/tests/test_e2e_rewired_flows.py'

Không có emulator thì cả file tự skip — bộ test mặc định vẫn chạy được offline.
"""
from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.skipif(
    not os.environ.get("FIRESTORE_EMULATOR_HOST"),
    reason="Cần Firestore emulator (đặt FIRESTORE_EMULATOR_HOST)",
)

HOC_SINH = "e2e-hocsinh"
BAN_KHAC = "e2e-banhoc"
GIAO_VIEN = "e2e-giaovien"

# Bài đầu khóa Python đã di trú — có quiz 2 câu (xem db/seed/curriculum_from_frontend.json).
LESSON_ID = "py-setup"
QUIZ_ITEM_ID = "quiz_py_setup_chuan_01"
COURSE_ID = "python-thcs"


@pytest.fixture(scope="module", autouse=True)
def _seed_va_app():
    """Nạp giáo trình đã di trú vào emulator một lần cho cả file."""
    import sys

    import firebase_admin
    import google.auth.credentials
    from firebase_admin import credentials

    repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(0, os.path.join(repo, "db", "seed"))
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", "restem-local")

    class _Anon(credentials.Base):
        def get_credential(self):
            return google.auth.credentials.AnonymousCredentials()

    if not firebase_admin._apps:
        firebase_admin.initialize_app(_Anon(), {"projectId": "restem-local"})

    from seed_frontend_curriculum import seed_frontend_curriculum

    seed_frontend_curriculum()
    yield


@pytest.fixture
def client():
    from backend.main import app

    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def dang_nhap(uid=HOC_SINH, email=None, role="student"):
    """Giả lập đã verify xong ID token Firebase cho vai chỉ định."""
    from backend.main import app
    from backend.shared.auth import CurrentUser, get_current_user

    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        uid=uid, email=email or f"{uid}@example.com", role=role
    )


def _db():
    from firebase_admin import firestore

    return firestore.client()


# ---------------------------------------------------------------------------
# 1. Đăng ký — thay cho setDoc users/{uid} ở login.html
# ---------------------------------------------------------------------------

def test_dang_ky_tao_ho_so_va_khong_dap_xp_khi_dang_nhap_lai(client):
    from firebase_admin import auth

    uid = f"e2e-{uuid.uuid4().hex[:8]}"
    auth.create_user(uid=uid, email=f"{uid}@example.com", password="Test123456!")
    dang_nhap(uid=uid)

    r1 = client.post("/api/v1/users/me", json={"display_name": "Bạn Mới", "role": "student"})
    assert r1.status_code == 201, r1.text
    assert r1.json()["xp"] == 0

    # Người dùng học một thời gian rồi đăng nhập lại.
    _db().collection("users").document(uid).update({"xp": 320})
    r2 = client.post("/api/v1/users/me", json={"display_name": "Đổi Tên"})
    assert r2.status_code == 200
    assert r2.json()["xp"] == 320, "đăng nhập lại không được reset XP"

    # Trạng thái Firestore khớp với thứ API trả về.
    doc = _db().collection("users").document(uid).get().to_dict()
    assert doc["xp"] == 320 and doc["uid"] == uid

    # Learning state is created separately by login-ping. The leaderboard
    # must still resolve the public name from the registered user profile.
    ping = client.post("/api/v1/learn/login-ping")
    assert ping.status_code == 200, ping.text
    board = client.get("/api/v1/learn/leaderboard")
    assert board.status_code == 200, board.text
    assert board.json()["me"]["ten_hien_thi"] == "Bạn Mới"


# ---------------------------------------------------------------------------
# 2. Nội dung bài học — thay cho giáo trình nhúng sẵn trong bundle JS
# ---------------------------------------------------------------------------

def test_lay_noi_dung_bai_khong_kem_dap_an(client):
    dang_nhap()
    res = client.get(f"/api/v1/content/items?lesson_id={LESSON_ID}")
    assert res.status_code == 200, res.text
    # Endpoint bọc trong {items: [...]} — shared/api.js bóc phong bì này; nếu
    # hợp đồng đổi, test phải đỏ trước khi frontend gãy.
    body = res.json()
    assert isinstance(body, dict) and "items" in body, "hợp đồng /content/items đổi shape"
    items = body["items"]
    assert items, "bài đã di trú phải có nội dung"

    quiz = [i for i in items if i["type"] == "quiz"]
    assert quiz, "bài này phải có quiz"

    # Bất biến lớn nhất của cả đợt migrate.
    blob = res.text
    for cam in ('"correct"', '"answer"', '"answerIndex"', '"explain_vi"'):
        assert cam not in blob, f"đáp án lọt xuống client qua /content/items: {cam}"

    cau_hoi = quiz[0]["payload"]["questions"]
    assert cau_hoi and cau_hoi[0]["lua_chon"], "vẫn phải có đề để hiển thị"


def test_hoc_sinh_khong_doc_duoc_content_chua_published(client):
    _db().collection("content_items").document("e2e-nhap").set(
        {"lesson_id": LESSON_ID, "type": "quiz", "status": "draft", "payload": {"questions": []}}
    )
    dang_nhap()
    res = client.get(f"/api/v1/content/items?lesson_id={LESSON_ID}")
    assert all(i["status"] == "published" for i in res.json()["items"])


# ---------------------------------------------------------------------------
# 3. Chấm quiz — thay cho tự so đáp án trong trình duyệt
# ---------------------------------------------------------------------------

def _dap_an_dung() -> list[int]:
    key = _db().collection("answer_keys").document(QUIZ_ITEM_ID).get().to_dict()
    return [q["correct"] for q in sorted(key["questions"], key=lambda q: q["idx"])]


def test_cham_quiz_server_side(client):
    dang_nhap()
    dung = _dap_an_dung()

    r = client.post(f"/api/v1/content/quiz/{QUIZ_ITEM_ID}/grade", json={"answers": dung})
    assert r.status_code == 200, r.text
    assert r.json()["score"] == 100

    sai = [(d + 1) % 4 for d in dung]
    assert client.post(
        f"/api/v1/content/quiz/{QUIZ_ITEM_ID}/grade", json={"answers": sai}
    ).json()["score"] == 0

    mot_sai = list(dung)
    mot_sai[0] = (mot_sai[0] + 1) % 4
    diem = client.post(
        f"/api/v1/content/quiz/{QUIZ_ITEM_ID}/grade", json={"answers": mot_sai}
    ).json()["score"]
    assert 0 < diem < 100


def test_ket_qua_cham_khong_tiet_lo_dap_an_dung(client):
    """Trả đúng/sai từng câu là chấp nhận được; trả LUÔN đáp án thì không."""
    dang_nhap()
    dung = _dap_an_dung()
    sai = [(d + 1) % 4 for d in dung]
    body = client.post(f"/api/v1/content/quiz/{QUIZ_ITEM_ID}/grade", json={"answers": sai}).json()

    for i, per in enumerate(body["per_question"]):
        assert set(per) <= {"idx", "dung", "explain_vi"}, "field lạ trong kết quả chấm"
        assert per["dung"] is False
        # Không có field nào mang chỉ số đáp án đúng.
        assert dung[i] not in [v for k, v in per.items() if k != "idx"]


def test_cham_quiz_khong_ton_tai_tra_404(client):
    dang_nhap()
    assert client.post("/api/v1/content/quiz/khong-co-that/grade", json={"answers": [0]}).status_code == 404


def test_cham_quiz_yeu_cau_dang_nhap(client):
    from backend.main import app

    app.dependency_overrides.clear()
    assert client.post(
        f"/api/v1/content/quiz/{QUIZ_ITEM_ID}/grade", json={"answers": [0]}
    ).status_code == 401


# ---------------------------------------------------------------------------
# 4. Tiến độ — thay cho ghi thẳng studentProgress
# ---------------------------------------------------------------------------

def test_ghi_tien_do_va_rollup(client):
    uid = f"e2e-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)

    r = client.post("/api/v1/progress", json={
        "lecture_id": LESSON_ID, "curriculum_id": COURSE_ID, "quiz_score": 100,
    })
    assert r.status_code == 201, r.text

    # Nộp lại: idempotent, không tạo bản ghi thứ hai.
    r2 = client.post("/api/v1/progress", json={
        "lecture_id": LESSON_ID, "curriculum_id": COURSE_ID, "quiz_score": 100,
    })
    assert r2.status_code == 200
    assert r2.json()["progress_id"] == r.json()["progress_id"]

    rollup = client.get(f"/api/v1/progress/{COURSE_ID}")
    assert rollup.status_code == 200
    xong = [c["lecture_id"] for c in rollup.json()["completed"]]
    assert LESSON_ID in xong


def test_tien_do_cua_ai_nguoi_nay_thay(client):
    """Rollup phải theo người gọi, không lẫn sang bạn khác."""
    uid_a = f"e2e-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid_a)
    client.post("/api/v1/progress", json={"lecture_id": "py-vars", "curriculum_id": COURSE_ID})

    dang_nhap(uid=BAN_KHAC)
    xong = [c["lecture_id"] for c in client.get(f"/api/v1/progress/{COURSE_ID}").json()["completed"]]
    assert "py-vars" not in xong, "tiến độ của bạn khác bị lộ sang người này"


def test_ghi_tien_do_yeu_cau_dang_nhap(client):
    from backend.main import app

    app.dependency_overrides.clear()
    assert client.post(
        "/api/v1/progress", json={"lecture_id": LESSON_ID, "curriculum_id": COURSE_ID}
    ).status_code in (401, 422)


# ---------------------------------------------------------------------------
# 5. Sự kiện cá nhân hóa — thay cho ghi thẳng recommendations
# ---------------------------------------------------------------------------

def test_ghi_event_lesson_done(client):
    dang_nhap()
    r = client.post("/api/v1/reco/events", json={
        "student_uid": HOC_SINH, "type": "lesson_done",
        "payload": {"course_id": COURSE_ID, "node_id": LESSON_ID},
    })
    assert r.status_code in (200, 201), r.text


@pytest.mark.parametrize("loai", ["quiz_submit", "quiz_result", "code_submit", "exercise_result"])
def test_hoc_sinh_khong_ghi_duoc_event_cham_diem(client, loai):
    """Các event dính điểm là server-only — client tự ghi là đường gian lận."""
    dang_nhap()
    r = client.post("/api/v1/reco/events", json={
        "student_uid": HOC_SINH, "type": loai, "payload": {"score_pct": 100},
    })
    assert r.status_code >= 400, f"event {loai} lẽ ra phải bị từ chối"


def test_khong_ghi_event_ho_nguoi_khac(client):
    dang_nhap(uid=HOC_SINH)
    r = client.post("/api/v1/reco/events", json={
        "student_uid": BAN_KHAC, "type": "lesson_done", "payload": {},
    })
    assert r.status_code == 403


# ---------------------------------------------------------------------------
# 6. Kiểm tra đầu vào — thay cho tự chấm placement ở client
# ---------------------------------------------------------------------------

def test_de_placement_khong_kem_dap_an(client):
    dang_nhap()
    res = client.get("/api/v1/reco/placement/questions?grade=6")
    if res.status_code == 422:
        pytest.skip("bank placement chưa seed trong lần chạy này")
    assert res.status_code == 200, res.text
    for cam in ('"correct"', '"answerIndex"', '"dap_an"'):
        assert cam not in res.text, f"đề placement lộ đáp án: {cam}"


def test_placement_chi_danh_cho_hoc_sinh(client):
    dang_nhap(uid=GIAO_VIEN, role="teacher")
    assert client.get("/api/v1/reco/placement/questions?grade=6").status_code == 403


def test_placement_tu_choi_khoi_lop_ngoai_khoang(client):
    dang_nhap()
    assert client.get("/api/v1/reco/placement/questions?grade=99").status_code == 422


# ---------------------------------------------------------------------------
# 7. Xác thực — hợp đồng 401 mà api.js dựa vào để refresh token
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("header", [None, "", "Token abc", "Bearer ", "Bearer sai-be-bet"])
def test_token_hong_luon_tra_401(client, header):
    """api.js chỉ refresh-rồi-thử-lại khi thấy 401 — nên 401 phải ổn định."""
    from backend.main import app

    app.dependency_overrides.clear()
    headers = {} if header is None else {"Authorization": header}
    res = client.get(f"/api/v1/content/items?lesson_id={LESSON_ID}", headers=headers)
    assert res.status_code == 401, f"header {header!r} cho ra {res.status_code}"


# ---------------------------------------------------------------------------
# 8. Lớp học — thay cho classes.js ghi thẳng Firestore
# ---------------------------------------------------------------------------

def test_vong_doi_lop_hoc_day_du(client):
    """GV tạo lớp → HS xin vào bằng mã → GV duyệt → HS thành thành viên."""
    gv = f"gv-{uuid.uuid4().hex[:8]}"
    hs = f"hs-{uuid.uuid4().hex[:8]}"

    dang_nhap(uid=gv, role="teacher")
    tao = client.post("/api/v1/classes", json={"name": "Lớp 6A"})
    assert tao.status_code == 201, tao.text
    lop = tao.json()
    assert len(lop["code"]) == 6 and lop["owner_id"] == gv

    dang_nhap(uid=hs, role="student")
    xin = client.post("/api/v1/classes/join", json={"code": lop["code"]})
    assert xin.status_code == 200 and xin.json()["ok"] is True

    dang_nhap(uid=gv, role="teacher")
    cho = client.get(f"/api/v1/classes/{lop['id']}/requests").json()["requests"]
    assert [r["student_uid"] for r in cho] == [hs]

    assert client.post(
        f"/api/v1/classes/{lop['id']}/requests/{hs}/approve"
    ).status_code == 200

    thanh_vien = client.get(f"/api/v1/classes/{lop['id']}/members").json()["members"]
    assert hs in [m["uid"] for m in thanh_vien]

    dang_nhap(uid=hs, role="student")
    cua_em = client.get("/api/v1/classes/mine").json()["members"]
    assert lop["id"] in [m["class_id"] for m in cua_em]


def test_ma_lop_duy_nhat(client):
    """Mã lớp không được trùng — đó là lý do việc này về server."""
    dang_nhap(uid=f"gv-{uuid.uuid4().hex[:8]}", role="teacher")
    ma = {client.post("/api/v1/classes", json={"name": f"Lớp {i}"}).json()["code"]
          for i in range(12)}
    assert len(ma) == 12, "sinh trùng mã lớp"


def test_hoc_sinh_khong_tao_duoc_lop(client):
    dang_nhap(uid="hs-thuong", role="student")
    assert client.post("/api/v1/classes", json={"name": "Lớp lậu"}).status_code == 403


def test_khong_duyet_duoc_lop_cua_nguoi_khac(client):
    gv_a, gv_b = f"a-{uuid.uuid4().hex[:6]}", f"b-{uuid.uuid4().hex[:6]}"
    dang_nhap(uid=gv_a, role="teacher")
    lop = client.post("/api/v1/classes", json={"name": "Lớp A"}).json()

    dang_nhap(uid=gv_b, role="teacher")
    assert client.get(f"/api/v1/classes/{lop['id']}/requests").status_code == 403
    assert client.post(
        f"/api/v1/classes/{lop['id']}/requests/ai-do/approve"
    ).status_code == 403


def test_ma_lop_sai_khong_no(client):
    dang_nhap(uid="hs-mo", role="student")
    r = client.post("/api/v1/classes/join", json={"code": "ZZZZZZ"})
    assert r.status_code == 200 and r.json()["ok"] is False


def test_hoc_sinh_chi_tu_roi_lop_khong_duoi_ban(client):
    gv, hs1, hs2 = (f"{p}-{uuid.uuid4().hex[:6]}" for p in ("gv", "h1", "h2"))
    dang_nhap(uid=gv, role="teacher")
    lop = client.post("/api/v1/classes", json={"name": "Lớp C"}).json()
    for hs in (hs1, hs2):
        dang_nhap(uid=hs, role="student")
        client.post("/api/v1/classes/join", json={"code": lop["code"]})
        dang_nhap(uid=gv, role="teacher")
        client.post(f"/api/v1/classes/{lop['id']}/requests/{hs}/approve")

    dang_nhap(uid=hs1, role="student")
    assert client.delete(f"/api/v1/classes/{lop['id']}/members/{hs2}").status_code == 403
    assert client.delete(f"/api/v1/classes/{lop['id']}/members/{hs1}").status_code == 200


# ---------------------------------------------------------------------------
# 9. Giáo án — thay cho lesson/app.js ghi thẳng Firestore
# ---------------------------------------------------------------------------

def test_vong_doi_giao_an(client):
    gv = f"gv-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=gv, role="teacher")

    tao = client.post("/api/v1/lesson-projects",
                      json={"title": "Bài vòng lặp", "payload": {"grade": "THCS"}})
    assert tao.status_code == 201, tao.text
    pid = tao.json()["id"]
    assert tao.json()["author_id"] == gv

    assert pid in [p["id"] for p in client.get("/api/v1/lesson-projects").json()["projects"]]

    sua = client.patch(f"/api/v1/lesson-projects/{pid}",
                       json={"title": "Bài vòng lặp (sửa)", "payload": {"grade": "THCS", "b": 1}})
    assert sua.status_code == 200 and sua.json()["title"] == "Bài vòng lặp (sửa)"

    assert client.delete(f"/api/v1/lesson-projects/{pid}").status_code == 204
    assert client.get(f"/api/v1/lesson-projects/{pid}").status_code == 404


def test_khong_doc_duoc_giao_an_cua_nguoi_khac(client):
    gv_a, gv_b = f"a-{uuid.uuid4().hex[:6]}", f"b-{uuid.uuid4().hex[:6]}"
    dang_nhap(uid=gv_a, role="teacher")
    pid = client.post("/api/v1/lesson-projects",
                      json={"title": "Giáo án riêng", "payload": {}}).json()["id"]

    dang_nhap(uid=gv_b, role="teacher")
    # 404 chứ không 403: 403 sẽ xác nhận id này có thật.
    assert client.get(f"/api/v1/lesson-projects/{pid}").status_code == 404
    assert client.patch(f"/api/v1/lesson-projects/{pid}",
                        json={"title": "Chiếm", "payload": {}}).status_code == 404
    assert client.delete(f"/api/v1/lesson-projects/{pid}").status_code == 404
    assert client.get("/api/v1/lesson-projects").json()["projects"] == []


def test_hoc_sinh_khong_dung_duoc_giao_an(client):
    dang_nhap(uid="hs-tomo", role="student")
    assert client.get("/api/v1/lesson-projects").status_code == 403
    assert client.post("/api/v1/lesson-projects",
                       json={"title": "x", "payload": {}}).status_code == 403


def test_khong_gan_duoc_tac_gia_cho_nguoi_khac(client):
    """author_id lấy từ token; gửi kèm trong body cũng vô hiệu."""
    gv = f"gv-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=gv, role="teacher")
    r = client.post("/api/v1/lesson-projects",
                    json={"title": "T", "payload": {}, "author_id": "nguoi-khac"})
    assert r.json()["author_id"] == gv


# ---------------------------------------------------------------------------
# 10. Cổng bậc thang — được ÁP DỤNG thật, không chỉ tính ra rồi để đó
# ---------------------------------------------------------------------------

# py-setup là nhan_biet; py-types là thong_hieu (xem seed đã di trú).
BAI_NB = "py-setup"
BAI_TH = "py-types"


def _bac_cua_bai(lesson_id: str) -> str:
    return (_db().collection("lessons").document(lesson_id).get().to_dict() or {})["bloom"]


def test_seed_co_du_hai_bac_de_kiem_cong(client):
    """Nếu seed đổi, test cổng bên dưới sẽ vô nghĩa — chốt lại tiền đề."""
    assert _bac_cua_bai(BAI_NB) == "nhan_biet"
    assert _bac_cua_bai(BAI_TH) == "thong_hieu"


def test_nguoi_moi_thay_bac_nhan_biet(client):
    uid = f"moi-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)
    body = client.get(f"/api/v1/content/items?lesson_id={BAI_NB}").json()
    assert body["items"], "bậc thấp nhất phải luôn mở"
    assert body["ladder"]["bac_dang_mo"] == "nhan_biet"
    assert body["ladder"]["bac_da_qua"] == []


def test_bac_chua_mo_bi_giau(client):
    """Chưa qua nhận biết thì KHÔNG thấy nội dung bậc thông hiểu."""
    uid = f"chua-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)
    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["ladder"]["bac_dang_mo"] == "nhan_biet"
    assert body["items"] == [], "bài thông hiểu lẽ ra phải bị giấu"


def _lam_quiz(client, item_id: str, dung: bool):
    """Làm bài thật qua endpoint chấm — server ghi điểm, đó mới là bằng chứng."""
    key = _db().collection("answer_keys").document(item_id).get().to_dict()
    dap_an = [q["correct"] for q in sorted(key["questions"], key=lambda q: q["idx"])]
    answers = dap_an if dung else [(d + 1) % 4 for d in dap_an]
    return client.post(f"/api/v1/content/quiz/{item_id}/grade", json={"answers": answers})


def test_qua_bac_duoi_thi_mo_duoc_bac_tren(client):
    """Leo thang thật: LÀM ĐƯỢC bài nhận biết → thông hiểu mở ra."""
    uid = f"leo-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)

    # Trước khi học: bậc trên đóng.
    assert client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()["items"] == []

    # Làm đúng bài quiz bậc nhận biết — server chấm và ghi điểm.
    assert _lam_quiz(client, QUIZ_ITEM_ID, dung=True).json()["score"] == 100

    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["ladder"]["bac_dang_mo"] == "thong_hieu"
    assert "nhan_biet" in body["ladder"]["bac_da_qua"]
    assert body["items"], "qua bậc dưới rồi mà bậc trên vẫn đóng"


def test_diem_duoi_nguong_khong_mo_bac(client):
    """Làm bài nhưng SAI thì chưa mở bậc kế."""
    uid = f"yeu-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)
    assert _lam_quiz(client, QUIZ_ITEM_ID, dung=False).json()["score"] == 0
    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["ladder"]["bac_dang_mo"] == "nhan_biet"
    assert body["items"] == []


def test_khai_khong_diem_qua_progress_khong_mo_duoc_bac(client):
    """CHỐT CHẶN: `POST /progress` nhận quiz_score từ client — bậc thang KHÔNG tin nó.

    Không có chốt này thì gửi quiz_score=100 là mở sạch thang mà chẳng làm bài nào.
    """
    uid = f"gian-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)

    assert client.post("/api/v1/progress", json={
        "lecture_id": BAI_NB, "curriculum_id": COURSE_ID, "quiz_score": 100,
    }).status_code == 201

    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["ladder"]["bac_dang_mo"] == "nhan_biet", "điểm client tự khai đã mở được bậc"
    assert body["items"] == []


def test_bac_cua_ai_nguoi_nay_chiu(client):
    """Bạn qua bậc không mở đường cho mình."""
    ban = f"ban-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=ban)
    _lam_quiz(client, QUIZ_ITEM_ID, dung=True)

    toi = f"toi-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=toi)
    assert client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()["items"] == []


def test_lam_lai_diem_thap_khong_tut_bac(client):
    """Làm lại để hiểu thêm không được khiến em mất bậc đã đạt."""
    uid = f"lamlai-{uuid.uuid4().hex[:8]}"
    dang_nhap(uid=uid)
    _lam_quiz(client, QUIZ_ITEM_ID, dung=True)
    _lam_quiz(client, QUIZ_ITEM_ID, dung=False)   # nộp thử lại, sai
    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["ladder"]["bac_dang_mo"] == "thong_hieu", "điểm cao nhất mới là điểm tính"


def test_doi_ngu_noi_dung_khong_bi_cong_chan(client):
    """Cổng này dành cho học sinh; người soạn/duyệt phải xem được mọi bậc."""
    dang_nhap(uid="bien-soan", role="content")
    body = client.get(f"/api/v1/content/items?lesson_id={BAI_TH}").json()
    assert body["items"], "vai content bị cổng bậc thang chặn nhầm"
    assert "ladder" not in body, "vai staff không cần trạng thái thang"
