"""Firebase Emulator seed data and helpers for E2E tests.

This module provisions Firebase Firestore and Auth emulator with test fixtures.
Run before E2E tests start; call seed_emulator() from test setup.

Environment:
  FIREBASE_USE_EMULATOR=true
  FIREBASE_EMULATOR_HOST=localhost:8080
  FIRESTORE_EMULATOR_HOST=localhost:8080   (google-cloud-firestore đọc biến này)
  FIREBASE_AUTH_EMULATOR_HOST=localhost:9099
"""

import json
import os
import sys
from typing import Any

import firebase_admin
import google.auth.credentials
from firebase_admin import auth, credentials, firestore

SEED_DIR = os.path.dirname(os.path.abspath(__file__))
COURSE_SEED_FILE = os.path.join(SEED_DIR, "course_nhap_mon_lap_trinh.json")
RULES_CONFIG_FILE = os.path.join(SEED_DIR, "rules_config.json")
PROFILES_FILE = os.path.join(SEED_DIR, "profiles_20.json")
CONTENT_ITEMS_FILE = os.path.join(SEED_DIR, "content_items_demo.json")
STEM_PROJECTS_FILE = os.path.join(SEED_DIR, "stem_projects.json")
STEM_PRAISE_FILE = os.path.join(SEED_DIR, "stem_praise_templates.json")

# Script chạy standalone (python db/seed/emulator_seed.py) → sys.path[0] là
# db/seed; thêm root repo để import được nguồn chuẩn backend.shared.timeutil
# (1 đồng hồ duy nhất — SPEC P1, không giữ bản sao now_iso ở đây nữa).
_REPO_ROOT = os.path.dirname(os.path.dirname(SEED_DIR))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from backend.shared.timeutil import now_iso, plus_hours  # noqa: E402

# 14 ruleId theo thứ tự XÉT chuẩn của engine (backend/reco/constants.py —
# sửa tích hợp P2, giải bằng 4 persona refs §6): R0 đứng đầu tuyệt đối;
# R7b/R7/R6 xét TRƯỚC nhóm học thuật, R2 trước R1; R7b & R12 trước R11;
# R11 luôn cuối cùng. Tên chuẩn rule_fired do specs/p2 chốt.
EXPECTED_RULE_IDS: list[str] = [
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

# Whitelist 15 concept_tag khóa pilot "Nhập môn lập trình"
# (specs/refs/prompts-guardrails.md §3 — nguồn sự thật duy nhất)
CONCEPT_TAG_WHITELIST = frozenset({
    "bien_so", "kieu_du_lieu", "nhap_xuat", "toan_tu", "dieu_kien",
    "dieu_kien_long", "vong_lap", "vong_lap_long", "ham", "tham_so",
    "danh_sach", "chuoi_ky_tu", "su_kien_block", "go_loi", "thuat_toan",
})


class EmulatorCredentials(credentials.Base):
    """Credential ẩn danh cho emulator — Admin SDK local không cần service account.

    firebase_admin mặc định gọi google.auth.default() (ADC) kể cả khi
    FIRESTORE_EMULATOR_HOST đã set → DefaultCredentialsError trên máy dev.
    Trả AnonymousCredentials để Firestore client nối thẳng emulator.
    """

    def get_credential(self) -> google.auth.credentials.AnonymousCredentials:
        return google.auth.credentials.AnonymousCredentials()

# 5 vai ReSTEM AI (specs/p0-nen/spec.md — hợp đồng vai trò, custom claim `role`).
# Deterministic demo identities used by emulator and opt-in production seeding.
# The default password is public: prod_seed.py refuses it on a real project.
DEFAULT_SEED_PASSWORD = "demo-password"
DEMO_USERS: list[dict[str, str]] = [
    {"email": "student1@example.com", "display_name": "Học sinh 1", "role": "student"},
    {"email": "teacher1@example.com", "display_name": "Giáo viên 1", "role": "teacher"},
    {"email": "content1@example.com", "display_name": "Biên soạn 1", "role": "content"},
    {"email": "reviewer1@example.com", "display_name": "Duyệt bài 1", "role": "reviewer"},
    {"email": "admin1@example.com", "display_name": "Quản trị 1", "role": "admin"},
]


def reset_emulator_data() -> None:
    """Delete all documents from emulator Firestore."""
    db = firestore.client()
    collections = [
        "users",
        "projects",
        "posts",
        "courses",
        "lessons",
        "lesson_projects",
        "curricula",
        "lectures",
        "quizzes",
        "diagnostics",
        "mastery_scores",
        "progress",
        "content_items",
        "answer_keys",
        "pipeline_runs",
        "render_jobs",
        "llm_cache",
        "events",
        "recommendation_logs",
        "learner_profiles",
        "review_queue",
        "rules_config",
        "xp_ledger",
        "attempts",
        "teacher_overrides",
        "demo_state",
        "placement_bank",
        "stem_projects",
        "stem_submissions",
        "feed_posts",
        "classes",
        "classCodes",
    ]
    for coll_name in collections:
        docs = db.collection(coll_name).stream()
        for doc in docs:
            # Classes contain requests/members subcollections. Deleting only
            # the parent leaves orphaned join state that reappears after the
            # deterministic demo class is seeded with the same id.
            if coll_name == "classes":
                db.recursive_delete(doc.reference)
            else:
                doc.reference.delete()


def seed_test_users() -> dict[str, str]:
    """Seed test users in Firebase Auth emulator. Returns {username: uid}."""
    uids = {}
    test_users = [
        {"email": "student@restem.test", "password": "Test123456!", "display_name": "Student Test"},
        {"email": "teacher@restem.test", "password": "Test123456!", "display_name": "Teacher Test"},
        {"email": "admin@restem.test", "password": "Test123456!", "display_name": "Admin Test"},
    ]

    for user_spec in test_users:
        try:
            user = auth.create_user(
                email=user_spec["email"],
                password=user_spec["password"],
                display_name=user_spec["display_name"],
            )
            uids[user_spec["email"]] = user.uid
        except auth.EmailAlreadyExistsError:
            user = auth.get_user_by_email(user_spec["email"])
            uids[user_spec["email"]] = user.uid

    return uids


def seed_demo_users() -> dict[str, str]:
    """Create deterministic ReSTEM AI users in the configured Firebase Auth target.

    The caller decides whether the Admin SDK targets an emulator or a real demo
    project. Custom claim ``role`` remains the authorization source of truth.
    Returns ``{email: uid}``.
    """
    uids: dict[str, str] = {}
    for user_spec in DEMO_USERS:
        try:
            user = auth.create_user(
                email=user_spec["email"],
                password=os.environ.get("SEED_PASSWORD") or DEFAULT_SEED_PASSWORD,
                display_name=user_spec["display_name"],
            )
        except auth.EmailAlreadyExistsError:
            user = auth.get_user_by_email(user_spec["email"])
        # Custom claim role — nguồn sự thật phân quyền (rules đọc request.auth.token.role)
        auth.set_custom_user_claims(user.uid, {"role": user_spec["role"]})
        uids[user_spec["email"]] = user.uid
    return uids


def seed_demo_user_docs(uids: dict[str, str]) -> None:
    """Tạo document users/{uid} cho 5 user ReSTEM AI (backend Admin SDK ghi — client bị rules chặn)."""
    db = firestore.client()
    roles_by_email = {u["email"]: u["role"] for u in DEMO_USERS}
    names_by_email = {u["email"]: u["display_name"] for u in DEMO_USERS}

    for email, uid in uids.items():
        db.collection("users").document(uid).set({
            "uid": uid,
            "email": email,
            "displayName": names_by_email[email],
            "role": roles_by_email[email],
            "xp": 0,
            "level": 1,
            "createdAt": firestore.SERVER_TIMESTAMP,
        })


DEMO_CLASS_CODE = "TRQK5Y"
DEMO_CLASS_ID = "demo-class-trqk5y"


def seed_demo_class(demo_uids: dict[str, str]) -> dict[str, str]:
    """Seed the stable classroom used by local full-system browser checks."""
    db = firestore.client()
    owner_uid = demo_uids["teacher1@example.com"]
    created_at = now_iso()
    db.collection("classes").document(DEMO_CLASS_ID).set({
        "owner_id": owner_uid,
        "owner_name": "teacher1@example.com",
        "name": "Lớp ReSTEM Demo",
        "code": DEMO_CLASS_CODE,
        "created_at": created_at,
    })
    db.collection("classCodes").document(DEMO_CLASS_CODE).set({
        "class_id": DEMO_CLASS_ID,
        "owner_id": owner_uid,
    })
    return {"id": DEMO_CLASS_ID, "code": DEMO_CLASS_CODE}


def seed_firestore_users(uids: dict[str, str]) -> None:
    """Create user documents in Firestore emulator."""
    db = firestore.client()
    roles = {
        "student@restem.test": "user",
        "teacher@restem.test": "user",
        "admin@restem.test": "admin",
    }

    for email, uid in uids.items():
        db.collection("users").document(uid).set({
            "uid": uid,
            "email": email,
            "displayName": email.split("@")[0].title(),
            "photoURL": None,
            "role": roles.get(email, "user"),
            "xp": 0,
            "level": 1,
            "createdAt": firestore.SERVER_TIMESTAMP,
        })


def seed_test_curriculum(uids: dict[str, str]) -> str:
    """Create a test curriculum. Returns curriculum_id."""
    db = firestore.client()
    teacher_uid = uids.get("teacher@restem.test")

    curr_data = {
        "authorId": teacher_uid,
        "title": "Tái chế nhựa - Test",
        "track": "stem",
        "subject": "Tái chế nhựa",
        "status": "pending",
        "outline": [
            {"order": 1, "title": "Giới thiệu", "objectives": ["Hiểu về tái chế"]},
            {"order": 2, "title": "Phân loại rác", "objectives": ["Phân loại rác nhựa"]},
        ],
        "lectureCount": 2,
        "createdAt": firestore.SERVER_TIMESTAMP,
        "updatedAt": firestore.SERVER_TIMESTAMP,
    }

    curr_ref = db.collection("curricula").document()
    curr_ref.set(curr_data)
    return curr_ref.id


def seed_test_lectures(curriculum_id: str, uids: dict[str, str]) -> list[str]:
    """Create test lectures for a curriculum. Returns [lecture_id1, lecture_id2, ...]."""
    db = firestore.client()
    teacher_uid = uids.get("teacher@restem.test")

    lecture_ids = []
    for order in [1, 2]:
        lec_data = {
            "curriculumId": curriculum_id,
            "authorId": teacher_uid,
            "order": order,
            "title": f"Bài {order}: Test Lecture",
            "content": f"<h1>Bài {order}</h1><p>Nội dung học tập.</p>",
            "exercises": [
                {
                    "prompt": "Làm bài tập này",
                    "answer_key": "Đáp án mẫu",
                    "type": "short_answer",
                }
            ],
            "quiz": [
                {
                    "id": f"q{order}_1",
                    "prompt": "Câu hỏi trắc nghiệm?",
                    "type": "mcq",
                    "options": ["Phương án A", "Phương án B", "Phương án C"],
                    "correct": "Phương án A",
                    "explanation": "Giải thích đáp án",
                }
            ],
            "videoScript": None,
            "scriptSummary": None,
            "infographicScript": None,
            "slides": None,
            "createdAt": firestore.SERVER_TIMESTAMP,
            "updatedAt": firestore.SERVER_TIMESTAMP,
        }
        lec_ref = db.collection("lectures").document()
        lec_ref.set(lec_data)
        lecture_ids.append(lec_ref.id)

    return lecture_ids


def _validate_course_seed(data: dict[str, Any]) -> None:
    """Kiểm tra seed course trước khi ghi — fail fast, KHÔNG nuốt lỗi.

    Quy tắc (spec P1 "Seed + rules delta"):
      - đúng 1 course + 15 lessons, tất cả status='published';
      - concept_tags ⊆ whitelist 15 tag (prompts-guardrails §3);
      - prerequisites chỉ trỏ tới lesson id có trong file (DAG khép kín);
      - kind ∈ {lesson, project} (node remedial legacy map thành lesson).
    """
    course = data["course"]
    lessons = data["lessons"]

    if course["status"] != "published":
        raise ValueError(f"Course {course['id']} phải status='published', gặp {course['status']!r}")
    if len(lessons) != 15:
        raise ValueError(f"Seed phải có đúng 15 lessons, gặp {len(lessons)}")

    lesson_ids = {lesson["id"] for lesson in lessons}
    if len(lesson_ids) != len(lessons):
        raise ValueError("Lesson id trùng nhau trong seed")

    for lesson in lessons:
        lid = lesson["id"]
        if lesson["course_id"] != course["id"]:
            raise ValueError(f"Lesson {lid}: course_id {lesson['course_id']!r} khác course {course['id']!r}")
        if lesson["status"] != "published":
            raise ValueError(f"Lesson {lid} phải status='published', gặp {lesson['status']!r}")
        if lesson["kind"] not in ("lesson", "project"):
            raise ValueError(f"Lesson {lid}: kind {lesson['kind']!r} ngoài (lesson|project)")
        tag_la = set(lesson["concept_tags"]) - CONCEPT_TAG_WHITELIST
        if tag_la:
            raise ValueError(f"Lesson {lid}: concept_tags ngoài whitelist: {sorted(tag_la)}")
        prereq_la = set(lesson["prerequisites"]) - lesson_ids
        if prereq_la:
            raise ValueError(f"Lesson {lid}: prerequisites trỏ tới id không tồn tại: {sorted(prereq_la)}")


def seed_course_nhap_mon_lap_trinh() -> dict[str, int]:
    """Nạp khóa 'Nhập môn lập trình': 1 course + 15 lessons published (P1 workstream D).

    Nguồn: db/seed/course_nhap_mon_lap_trinh.json — port 15 node từ
    the first frontend (programming-thcs.js) theo schema mới
    (specs/p1-content-factory/spec.md); node Scratch giai đoạn A đã chuyển thành
    Blockly (quyết định open question #8). Trả {"courses": n, "lessons": m} đếm
    ĐỌC LẠI từ Firestore sau khi ghi (xác nhận nạp đủ).
    """
    with open(COURSE_SEED_FILE, encoding="utf-8") as f:
        data = json.load(f)
    _validate_course_seed(data)

    db = firestore.client()
    created_at = now_iso()

    course = dict(data["course"])
    course_id = course.pop("id")
    course["created_at"] = created_at
    db.collection("courses").document(course_id).set(course)

    for lesson_spec in data["lessons"]:
        lesson = dict(lesson_spec)
        lesson_id = lesson.pop("id")
        lesson["created_at"] = created_at
        db.collection("lessons").document(lesson_id).set(lesson)

    # Đọc lại để xác nhận nạp đủ (verification-before-completion)
    # Count only this seed's deterministic ids. Other canonical seed bundles
    # share these collections and must not make a rerun appear non-idempotent.
    n_courses = int(db.collection("courses").document(course_id).get().exists)
    n_lessons = sum(
        1 for doc in db.collection("lessons").stream()
        if doc.to_dict().get("course_id") == course_id
    )
    if n_courses < 1 or n_lessons != len(data["lessons"]):
        raise RuntimeError(
            f"Seed course thiếu dữ liệu sau khi ghi: courses={n_courses}, lessons={n_lessons}"
        )
    return {"courses": n_courses, "lessons": n_lessons}


# P3 (workstream C): thứ tự field pipeline_timestamps ①–⑧ (schema P1
# backend/content/schemas.py::PipelineTimestamps — giả lập hợp lệ khi seed tay)
PIPELINE_TS_FIELDS: tuple[str, ...] = (
    "b1_requirements_at",
    "b2_giao_an_at",
    "b3_reviewed_at",
    "b4_summarize_at",
    "b5_generated_at",
    "b6_variants_at",
    "b7_submitted_at",
    "b8_published_at",
)

# P3: 3 lesson đầu khóa phải đủ 4 loại × 3 mức với payload đầy đủ
P3_FULL_ITEM_TYPES: tuple[str, ...] = ("video", "slide", "quiz", "exercise")
P3_FULL_DIFFICULTIES: tuple[str, ...] = ("cung_co", "chuan", "thu_thach")
P3_FULL_LESSON_COUNT = 3

# P4 (workstream C): bài luyện code — 1 hệ chấm duy nhất (D8). payload item
# (client đọc được) chứa starter_code + tests_public[] (ví dụ cho em xem) +
# hints[2] (ladder 2 tầng) + kind_practice; đáp án (tests_all ẩn + solution_code)
# TÁCH RIÊNG vào answer_keys/{item_id} — client DENY tuyệt đối.
CODE_PRACTICE_KINDS: frozenset[str] = frozenset({"python", "blockly"})
CODE_TEST_KINDS: frozenset[str] = frozenset({"stdout", "function"})
# Field CHỈ được nằm ở answer_keys (server-only) — không bao giờ lọt payload item
CODE_SECRET_KEYS: frozenset[str] = frozenset({"tests_all", "solution_code"})
# Đủ bộ 4 bài theo spec: 2 python (1 stdout "in kết quả" + 1 function "viết
# hàm"), 1 blockly, 1 bài cầu nối R10 (bridge)
P4_CODE_EXERCISE_MIN = 4


def _validate_pipeline_timestamps(iid: str, ts: Any) -> None:
    """pipeline_timestamps giả lập phải HỢP LỆ: ISO parse được, b1→b8 không
    giảm, item published phải có b8_published_at (spec P3 workstream C)."""
    from datetime import datetime

    if not isinstance(ts, dict):
        raise ValueError(f"Item {iid}: pipeline_timestamps phải là dict")
    la = set(ts) - set(PIPELINE_TS_FIELDS)
    if la:
        raise ValueError(f"Item {iid}: pipeline_timestamps có field lạ {sorted(la)}")
    if not ts.get("b8_published_at"):
        raise ValueError(
            f"Item {iid}: published nhưng pipeline_timestamps thiếu b8_published_at"
        )
    prev = None
    for field in PIPELINE_TS_FIELDS:
        value = ts.get(field)
        if value is None:
            continue
        try:
            moment = datetime.fromisoformat(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Item {iid}: pipeline_timestamps.{field}={value!r} không phải ISO"
            ) from exc
        if prev is not None and moment < prev:
            raise ValueError(
                f"Item {iid}: pipeline_timestamps.{field} lùi thời gian so với bước trước"
            )
        prev = moment


def _validate_quiz_payload(iid: str, payload: dict[str, Any], key: Any) -> None:
    """Quiz: payload.questions 2–5 câu (idx/cau_hoi/lua_chon), answer_keys
    khớp TỪNG idx, correct là index hợp lệ, explain_vi không rỗng."""
    questions = payload.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError(f"Item {iid}: quiz payload thiếu 'questions'")
    if not 2 <= len(questions) <= 5:
        raise ValueError(
            f"Item {iid}: quiz phải 2–5 câu (spec P3 quiz xen kẽ), gặp {len(questions)}"
        )
    if key is None:
        raise ValueError(f"Item {iid}: quiz có payload nhưng THIẾU answer_keys")
    key_by_idx = {q.get("idx"): q for q in key.get("questions", [])}
    for pos, q in enumerate(questions):
        if q.get("idx") != pos:
            raise ValueError(f"Item {iid}: quiz câu {pos} có idx={q.get('idx')!r} lệch vị trí")
        if not str(q.get("cau_hoi", "")).strip():
            raise ValueError(f"Item {iid}: quiz câu {pos} thiếu cau_hoi")
        lua_chon = q.get("lua_chon")
        if not isinstance(lua_chon, list) or len(lua_chon) < 2:
            raise ValueError(f"Item {iid}: quiz câu {pos} cần ≥2 lựa chọn")
        entry = key_by_idx.get(pos)
        if entry is None:
            raise ValueError(f"Item {iid}: answer_keys thiếu câu idx={pos}")
        correct = entry.get("correct")
        if not isinstance(correct, int) or not 0 <= correct < len(lua_chon):
            raise ValueError(
                f"Item {iid}: câu {pos} correct={correct!r} ngoài dải lựa chọn"
            )
        if not str(entry.get("explain_vi", "")).strip():
            raise ValueError(
                f"Item {iid}: câu {pos} thiếu explain_vi (giải thích tiếng Việt từng câu)"
            )


def _validate_exercise_payload(iid: str, payload: dict[str, Any], key: Any) -> None:
    """Exercise: ≥1 câu trắc nghiệm (để server chấm tự động được), idx liền
    mạch TN rồi TL; answer_keys đủ mọi idx — TN correct hợp lệ + explain_vi,
    TL correct None + explain_vi là gợi ý chấm."""
    trac_nghiem = payload.get("trac_nghiem")
    tu_luan = payload.get("tu_luan", [])
    if not isinstance(trac_nghiem, list) or not trac_nghiem:
        raise ValueError(
            f"Item {iid}: exercise phải có ≥1 câu trắc nghiệm (chấm tự động P1)"
        )
    if key is None:
        raise ValueError(f"Item {iid}: exercise có payload nhưng THIẾU answer_keys")
    key_by_idx = {q.get("idx"): q for q in key.get("questions", [])}
    for pos, q in enumerate(trac_nghiem):
        if q.get("idx") != pos:
            raise ValueError(f"Item {iid}: trắc nghiệm {pos} có idx={q.get('idx')!r} lệch")
        lua_chon = q.get("lua_chon")
        if not str(q.get("cau_hoi", "")).strip() or not isinstance(lua_chon, list) or len(lua_chon) < 2:
            raise ValueError(f"Item {iid}: trắc nghiệm {pos} thiếu cau_hoi/lua_chon")
        entry = key_by_idx.get(pos)
        if entry is None:
            raise ValueError(f"Item {iid}: answer_keys thiếu trắc nghiệm idx={pos}")
        correct = entry.get("correct")
        if not isinstance(correct, int) or not 0 <= correct < len(lua_chon):
            raise ValueError(f"Item {iid}: trắc nghiệm {pos} correct={correct!r} sai")
        if not str(entry.get("explain_vi", "")).strip():
            raise ValueError(f"Item {iid}: trắc nghiệm {pos} thiếu explain_vi")
    for j, q in enumerate(tu_luan):
        idx = len(trac_nghiem) + j
        if q.get("idx") != idx:
            raise ValueError(f"Item {iid}: tự luận {j} có idx={q.get('idx')!r}, cần {idx}")
        if not str(q.get("de_bai", "")).strip():
            raise ValueError(f"Item {iid}: tự luận idx={idx} thiếu de_bai")
        entry = key_by_idx.get(idx)
        if entry is None or entry.get("correct") is not None:
            raise ValueError(
                f"Item {iid}: tự luận idx={idx} cần answer_keys correct=None (không chấm tự động)"
            )
        if not str(entry.get("explain_vi", "")).strip():
            raise ValueError(f"Item {iid}: tự luận idx={idx} thiếu gợi ý chấm explain_vi")


def _find_code_secret_keys(value: Any, path: str = "") -> list[str]:
    """Dò đệ quy field đáp án bài luyện code (tests_all/solution_code) — chống
    lọt vào payload item mà ``_find_answer_fields`` (P1) không bắt được."""
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if key in CODE_SECRET_KEYS:
                found.append(child_path)
            found.extend(_find_code_secret_keys(child, child_path))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            found.extend(_find_code_secret_keys(child, f"{path}[{i}]"))
    return found


def _validate_code_exercise_payload(
    iid: str, payload: dict[str, Any], key: Any
) -> None:
    """Bài luyện code P4 (payload có ``kind_practice``): 1 hệ chấm duy nhất D8.

    payload item (client đọc được) phải có starter_code, tests_public[] (ví dụ
    cho em xem), hints[2] tiếng Việt 2 tầng; KHÔNG lọt tests_all/solution_code.
    Blockly cần blockly_starter_xml; bài cầu nối (bridge=True) cần cả
    blockly_starter_xml + mô tả python tương đương. answer_keys/{iid} chứa
    tests_all[] (≥1 test ẩn ngoài tests_public) — mỗi test {idx, kind(stdout|
    function), input|call, expected, skill⊆whitelist} — + solution_code.
    """
    # 1) payload TUYỆT ĐỐI không được lộ tests_all/solution_code (server-only)
    leaked = _find_code_secret_keys(payload)
    if leaked:
        raise ValueError(
            f"Item {iid}: payload bài luyện code lộ field đáp án server-only {leaked}"
        )

    kind_practice = payload.get("kind_practice")
    if kind_practice not in CODE_PRACTICE_KINDS:
        raise ValueError(
            f"Item {iid}: kind_practice {kind_practice!r} phải ∈ "
            f"{sorted(CODE_PRACTICE_KINDS)}"
        )
    if not str(payload.get("starter_code", "")).strip():
        raise ValueError(f"Item {iid}: bài luyện code thiếu starter_code")

    tests_public = payload.get("tests_public")
    if not isinstance(tests_public, list) or not tests_public:
        raise ValueError(
            f"Item {iid}: bài luyện code thiếu tests_public (ví dụ input/expected cho em xem)"
        )
    for pos, t in enumerate(tests_public):
        if not isinstance(t, dict):
            raise ValueError(f"Item {iid}: tests_public[{pos}] phải là dict")
        has_input = ("input" in t) or str(t.get("call", "")).strip()
        if not has_input:
            raise ValueError(
                f"Item {iid}: tests_public[{pos}] thiếu input/call mô tả cho em"
            )
        if "expected" not in t:
            raise ValueError(
                f"Item {iid}: tests_public[{pos}] thiếu expected (kết quả mong đợi)"
            )

    hints = payload.get("hints")
    if not isinstance(hints, list) or len(hints) != 2:
        raise ValueError(
            f"Item {iid}: hints phải đúng 2 tầng (gợi ý hướng + gợi ý cụ thể)"
        )
    for tier, hint in enumerate(hints, start=1):
        if not str(hint).strip():
            raise ValueError(f"Item {iid}: hint tầng {tier} rỗng")

    is_bridge = payload.get("bridge") is True
    if kind_practice == "blockly" and not str(
        payload.get("blockly_starter_xml", "")
    ).strip():
        raise ValueError(f"Item {iid}: bài blockly thiếu blockly_starter_xml")
    if is_bridge:
        if not str(payload.get("blockly_starter_xml", "")).strip():
            raise ValueError(
                f"Item {iid}: bài cầu nối R10 thiếu blockly_starter_xml"
            )
        if not str(payload.get("python_tuong_duong", "")).strip():
            raise ValueError(
                f"Item {iid}: bài cầu nối R10 thiếu mô tả python tương đương"
            )

    # 2) answer_keys server-only: tests_all + solution_code
    if key is None:
        raise ValueError(
            f"Item {iid}: bài luyện code THIẾU answer_keys (tests_all ẩn + solution_code)"
        )
    tests_all = key.get("tests_all")
    if not isinstance(tests_all, list) or not tests_all:
        raise ValueError(f"Item {iid}: answer_keys thiếu tests_all[]")
    seen_idx: set[int] = set()
    for t in tests_all:
        if not isinstance(t, dict):
            raise ValueError(f"Item {iid}: mỗi phần tử tests_all phải là dict")
        idx = t.get("idx")
        if not isinstance(idx, int) or idx in seen_idx:
            raise ValueError(f"Item {iid}: tests_all idx {idx!r} thiếu/trùng")
        seen_idx.add(idx)
        tkind = t.get("kind")
        if tkind not in CODE_TEST_KINDS:
            raise ValueError(
                f"Item {iid}: tests_all idx={idx} kind {tkind!r} ∉ "
                f"{sorted(CODE_TEST_KINDS)}"
            )
        if tkind == "stdout":
            if "input" not in t:
                raise ValueError(
                    f"Item {iid}: test stdout idx={idx} thiếu 'input' (stdin)"
                )
        elif not str(t.get("call", "")).strip():
            raise ValueError(
                f"Item {iid}: test function idx={idx} thiếu 'call' (lời gọi hàm)"
            )
        if "expected" not in t:
            raise ValueError(f"Item {iid}: tests_all idx={idx} thiếu 'expected'")
        skill = t.get("skill")
        if skill not in CONCEPT_TAG_WHITELIST:
            raise ValueError(
                f"Item {iid}: tests_all idx={idx} skill {skill!r} ngoài whitelist"
            )
    # ≥1 test ẩn/bài: tests_all phải nhiều hơn tests_public (dư ít nhất 1 test
    # em KHÔNG nhìn thấy → không thể tủ/khai điểm)
    if len(tests_all) <= len(tests_public):
        raise ValueError(
            f"Item {iid}: cần ≥1 test ẩn — tests_all ({len(tests_all)}) phải "
            f"nhiều hơn tests_public ({len(tests_public)})"
        )
    if not str(key.get("solution_code", "")).strip():
        raise ValueError(f"Item {iid}: answer_keys thiếu solution_code tham chiếu")


def _validate_code_exercises_present(
    items: list[dict[str, Any]], answer_keys: dict[str, Any]
) -> None:
    """Đủ bộ 4 bài luyện code P4 (spec workstream C): 2 python (1 stdout "in
    kết quả" + 1 function "viết hàm"), 1 blockly, 1 bài cầu nối R10 (bridge)."""
    code_items = [
        item
        for item in items
        if item.get("type") == "exercise"
        and "kind_practice" in (item.get("payload") or {})
    ]
    if len(code_items) < P4_CODE_EXERCISE_MIN:
        raise ValueError(
            f"P4: cần ≥{P4_CODE_EXERCISE_MIN} bài luyện code, gặp {len(code_items)}"
        )

    def test_kinds(item_id: str) -> set[str]:
        entry = answer_keys.get(item_id) or {}
        return {t.get("kind") for t in entry.get("tests_all", [])}

    has_py_stdout = any(
        item["payload"]["kind_practice"] == "python"
        and "stdout" in test_kinds(item["id"])
        for item in code_items
    )
    has_py_func = any(
        item["payload"]["kind_practice"] == "python"
        and "function" in test_kinds(item["id"])
        for item in code_items
    )
    has_blockly = any(
        item["payload"]["kind_practice"] == "blockly"
        and item["payload"].get("bridge") is not True
        for item in code_items
    )
    has_bridge = any(
        item["payload"].get("bridge") is True for item in code_items
    )
    missing = [
        name
        for name, ok in (
            ("python stdout (in kết quả)", has_py_stdout),
            ("python function (viết hàm)", has_py_func),
            ("blockly", has_blockly),
            ("cầu nối R10 (bridge)", has_bridge),
        )
        if not ok
    ]
    if missing:
        raise ValueError(f"P4: seed thiếu loại bài luyện code: {missing}")


def _validate_media_payload(iid: str, item_type: str, payload: dict[str, Any]) -> None:
    """Video: script.phan_doan hook/y_chinh/chot có loi_doc. Slide: 1–8 slide,
    mỗi slide tieu_de + 1–4 gạch đầu dòng (giới hạn ⑤a)."""
    if item_type == "video":
        phan_doan = (payload.get("script") or {}).get("phan_doan")
        if not isinstance(phan_doan, list) or not phan_doan:
            raise ValueError(f"Item {iid}: video payload thiếu script.phan_doan")
        for seg in phan_doan:
            if seg.get("loai") not in ("hook", "y_chinh", "chot"):
                raise ValueError(f"Item {iid}: phân đoạn video có loai lạ {seg.get('loai')!r}")
            if not str(seg.get("loi_doc", "")).strip():
                raise ValueError(f"Item {iid}: phân đoạn video thiếu loi_doc")
        return
    slides = payload.get("slides")
    if not isinstance(slides, list) or not slides:
        raise ValueError(f"Item {iid}: slide payload thiếu 'slides'")
    for slide in slides:
        if not str(slide.get("tieu_de", "")).strip():
            raise ValueError(f"Item {iid}: slide {slide.get('so_thu_tu')!r} thiếu tieu_de")
        bullets = slide.get("gach_dau_dong")
        if not isinstance(bullets, list) or not 1 <= len(bullets) <= 4:
            raise ValueError(
                f"Item {iid}: slide {slide.get('so_thu_tu')!r} cần 1–4 gạch đầu dòng"
            )


def _validate_content_items(
    data: dict[str, Any],
    lesson_ids: set[str],
    full_lesson_ids: set[str] | None = None,
) -> None:
    """Kiểm tra seed content_items trước khi ghi — fail fast, KHÔNG nuốt lỗi.

    Quy tắc (bất biến I2 + schema P1): mọi item status='published', id duy
    nhất, lesson_id thuộc DAG khóa, type hợp lệ, variant.difficulty thuộc
    (cung_co|chuan|thu_thach), skill ⊆ whitelist 15 concept_tag, title_vi
    không rỗng, payload KHÔNG chứa đáp án ở BẤT KỲ tầng nào (đáp án tách
    riêng vào map answer_keys — P1).

    Delta P3 (workstream C): payload không rỗng phải đúng shape theo type
    (đối chiếu answer_keys với quiz/exercise); pipeline_timestamps giả lập
    hợp lệ; ``full_lesson_ids`` (3 lesson đầu khóa) phải đủ 4 loại × 3 mức
    payload đầy đủ để buổi học demo không cần gọi Gemini.
    """
    # Tái dùng máy dò field đáp án đệ quy của Content Factory (KHÔNG copy logic)
    from backend.content.service import _find_answer_fields

    items = data.get("content_items")
    if not isinstance(items, list) or not items:
        raise ValueError("content_items_demo.json thiếu mảng 'content_items'")
    answer_keys = data.get("answer_keys") or {}
    if not isinstance(answer_keys, dict):
        raise ValueError("'answer_keys' phải là map item_id → {questions: [...]}")

    valid_types = {"video", "slide", "quiz", "exercise", "hint", "praise_template"}
    valid_diffs = {"cung_co", "chuan", "thu_thach"}
    seen: set[str] = set()
    for item in items:
        iid = item.get("id")
        if not iid or iid in seen:
            raise ValueError(f"content item thiếu id hoặc id trùng: {iid!r}")
        seen.add(iid)
        if item.get("status") != "published":
            raise ValueError(f"Item {iid}: status phải 'published' (bất biến I2)")
        if item.get("lesson_id") not in lesson_ids:
            raise ValueError(f"Item {iid}: lesson_id {item.get('lesson_id')!r} ngoài DAG khóa")
        if item.get("type") not in valid_types:
            raise ValueError(f"Item {iid}: type {item.get('type')!r} không hợp lệ")
        variant = item.get("variant") or {}
        if variant.get("difficulty") not in valid_diffs:
            raise ValueError(f"Item {iid}: variant.difficulty {variant.get('difficulty')!r} sai")
        skills = item.get("skill")
        if not isinstance(skills, list) or not skills:
            raise ValueError(f"Item {iid}: skill phải là list không rỗng")
        ngoai = set(skills) - CONCEPT_TAG_WHITELIST
        if ngoai:
            raise ValueError(f"Item {iid}: skill ngoài whitelist: {sorted(ngoai)}")
        if not str(item.get("title_vi", "")).strip():
            raise ValueError(f"Item {iid}: thiếu title_vi")

        payload = item.get("payload") or {}
        leaked = _find_answer_fields(payload)
        if leaked:
            raise ValueError(f"Item {iid}: payload chứa field đáp án {leaked}")

        key = answer_keys.get(iid)
        if payload:
            if item["type"] == "quiz":
                _validate_quiz_payload(iid, payload, key)
            elif item["type"] == "exercise":
                # P4: bài luyện code (payload có kind_practice) — hệ chấm D8;
                # exercise trắc nghiệm/tự luận P1/P3 giữ nguyên nhánh cũ
                if "kind_practice" in payload:
                    _validate_code_exercise_payload(iid, payload, key)
                else:
                    _validate_exercise_payload(iid, payload, key)
            elif item["type"] in ("video", "slide"):
                _validate_media_payload(iid, item["type"], payload)
        if "pipeline_timestamps" in item:
            _validate_pipeline_timestamps(iid, item["pipeline_timestamps"])

    # answer_keys không được trỏ tới item không tồn tại / item không chấm được
    by_id = {item["id"]: item for item in items}
    for key_id in answer_keys:
        owner = by_id.get(key_id)
        if owner is None:
            raise ValueError(f"answer_keys thừa cho item không tồn tại: {key_id}")
        if owner["type"] not in ("quiz", "exercise"):
            raise ValueError(f"answer_keys cho item {key_id} type={owner['type']!r} vô nghĩa")

    # P3: 3 lesson đầu khóa đủ 4 loại × 3 mức, payload đầy đủ + timestamps
    for lesson_id in full_lesson_ids or set():
        for item_type in P3_FULL_ITEM_TYPES:
            for diff in P3_FULL_DIFFICULTIES:
                if not any(
                    item["lesson_id"] == lesson_id
                    and item["type"] == item_type
                    and (item.get("variant") or {}).get("difficulty") == diff
                    and item.get("payload")
                    and item.get("pipeline_timestamps")
                    for item in items
                ):
                    raise ValueError(
                        f"Lesson {lesson_id}: thiếu {item_type} mức {diff} có payload "
                        f"+ pipeline_timestamps (P3 cần đủ biến thể 3 mức cho 3 lesson đầu)"
                    )

    # P4: đủ bộ 4 bài luyện code (2 python stdout/function, 1 blockly, 1 cầu nối R10)
    _validate_code_exercises_present(items, answer_keys)


def seed_content_items() -> dict[str, int]:
    """Nạp bank content_items published + answer_keys server-only (P2 → P3).

    Sửa tích hợp P2 (verify): engine chỉ SELECT content_items published trong
    lesson đã mở — thiếu bank thì mọi đề xuất/override đều content_gap.

    Delta P3 (workstream C): 3 lesson đầu khóa (theo ``order``) phải đủ 4
    loại × 3 mức payload đầy đủ; đáp án + giải thích tách vào
    ``answer_keys/{item_id}`` (client DENY tuyệt đối) để buổi học demo chấm
    server được mà KHÔNG cần gọi Gemini. Nguồn:
    db/seed/content_items_demo.json. Trả {"items": n, "answer_keys": m} ĐỌC
    LẠI từ Firestore sau khi ghi.
    """
    with open(CONTENT_ITEMS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    with open(COURSE_SEED_FILE, encoding="utf-8") as f:
        course = json.load(f)
    lesson_ids = {lesson["id"] for lesson in course["lessons"]}
    full_lesson_ids = {
        lesson["id"]
        for lesson in sorted(course["lessons"], key=lambda x: x["order"])[
            :P3_FULL_LESSON_COUNT
        ]
    }
    _validate_content_items(data, lesson_ids, full_lesson_ids)

    db = firestore.client()
    created_at = now_iso()
    for item_spec in data["content_items"]:
        item = dict(item_spec)
        item_id = item.pop("id")
        item.setdefault("created_at", created_at)
        item.setdefault("updated_at", created_at)
        db.collection("content_items").document(item_id).set(item)

    answer_keys = data.get("answer_keys") or {}
    for item_id, key in answer_keys.items():
        db.collection("answer_keys").document(item_id).set(dict(key))

    seeded_item_ids = {item["id"] for item in data["content_items"]}
    n_items = sum(
        1 for doc in db.collection("content_items").stream()
        if doc.id in seeded_item_ids
    )
    if n_items != len(seeded_item_ids):
        raise RuntimeError(
            f"Seed content_items thiếu: chỉ thấy {n_items}/{len(seeded_item_ids)}"
        )
    n_keys = sum(
        1 for doc in db.collection("answer_keys").stream() if doc.id in answer_keys
    )
    if n_keys < len(answer_keys):
        raise RuntimeError(
            f"Seed answer_keys thiếu: chỉ thấy {n_keys}/{len(answer_keys)}"
        )
    return {"items": n_items, "answer_keys": n_keys}


# P5 (workstream C): thư viện dự án STEM + lời khen mẫu
# Nguồn: the first frontend (steam-projects.js) (11 vật liệu, 7 dự án).
STEM_MATERIAL_COUNT = 11
STEM_PROJECT_COUNT = 7
STEM_PRAISE_COUNT = 5
STEM_DIFFICULTIES: frozenset[str] = frozenset({"de", "trung_binh", "kho"})
# E2E (spec p5 "Xác minh cuối"): match với lesson vòng lặp phải ra ≥ vài dự án
# → seed phải có ≥2 dự án giao concept_tags với bài vòng lặp.
STEM_MIN_LOOP_OVERLAP = 2
STEM_PRAISE_DIFFICULTIES: frozenset[str] = frozenset({"cung_co", "chuan", "thu_thach"})


def _loop_lesson_tags() -> set[str]:
    """Union concept_tags của các lesson vòng lặp trong khóa pilot.

    Đọc db/seed/course_nhap_mon_lap_trinh.json — lesson "vòng lặp" = lesson có
    ``vong_lap`` trong concept_tags. Trả tập tag để validator kiểm giao nhau
    (không hard-code — bám dữ liệu thật của khóa).
    """
    with open(COURSE_SEED_FILE, encoding="utf-8") as f:
        course = json.load(f)
    tags: set[str] = set()
    for lesson in course["lessons"]:
        lesson_tags = set(lesson.get("concept_tags", []))
        if "vong_lap" in lesson_tags:
            tags |= lesson_tags
    if not tags:
        raise RuntimeError(
            "Không tìm thấy lesson vòng lặp trong course seed (concept_tags thiếu 'vong_lap')"
        )
    return tags


def _validate_stem_projects(data: dict[str, Any], loop_tags: set[str]) -> None:
    """Kiểm tra seed dự án STEM trước khi ghi — fail fast, KHÔNG nuốt lỗi.

    Quy tắc (spec p5 workstream C):
      - đúng 11 vật liệu (key duy nhất, label_vi không rỗng);
      - đúng 7 dự án (id duy nhất);
      - mỗi dự án: title_vi không rỗng; materials là map key→số lượng ≥1 với
        key ⊆ danh mục vật liệu; age_min ≤ age_max (int ≥ 0); difficulty ∈
        (de|trung_binh|kho); steps + safety_warnings là list không rỗng;
        concept_tags là list không rỗng ⊆ whitelist 15 tag;
      - ≥ STEM_MIN_LOOP_OVERLAP dự án có concept_tags giao với ``loop_tags``
        (đảm bảo E2E "match lesson vòng lặp" ra được kết quả).
    """
    materials = data.get("materials")
    if not isinstance(materials, list) or len(materials) != STEM_MATERIAL_COUNT:
        raise ValueError(
            f"stem_projects.json phải có ĐÚNG {STEM_MATERIAL_COUNT} vật liệu, "
            f"gặp {len(materials or [])}"
        )
    material_keys: set[str] = set()
    for m in materials:
        key = m.get("key")
        if not key or key in material_keys:
            raise ValueError(f"Vật liệu thiếu key hoặc key trùng: {key!r}")
        material_keys.add(key)
        if not str(m.get("label_vi", "")).strip():
            raise ValueError(f"Vật liệu {key}: thiếu label_vi")

    projects = data.get("projects")
    if not isinstance(projects, list) or len(projects) != STEM_PROJECT_COUNT:
        raise ValueError(
            f"stem_projects.json phải có ĐÚNG {STEM_PROJECT_COUNT} dự án, "
            f"gặp {len(projects or [])}"
        )

    seen_ids: set[str] = set()
    n_loop_overlap = 0
    for proj in projects:
        pid = proj.get("id")
        if not pid or pid in seen_ids:
            raise ValueError(f"Dự án thiếu id hoặc id trùng: {pid!r}")
        seen_ids.add(pid)
        if not str(proj.get("title_vi", "")).strip():
            raise ValueError(f"Dự án {pid}: thiếu title_vi")

        proj_materials = proj.get("materials")
        if not isinstance(proj_materials, dict) or not proj_materials:
            raise ValueError(f"Dự án {pid}: materials phải là map không rỗng")
        for key, qty in proj_materials.items():
            if key not in material_keys:
                raise ValueError(
                    f"Dự án {pid}: vật liệu {key!r} ngoài danh mục 11 vật liệu"
                )
            if not (isinstance(qty, int) and qty >= 1):
                raise ValueError(
                    f"Dự án {pid}: số lượng vật liệu {key}={qty!r} phải là int ≥ 1"
                )

        age_min = proj.get("age_min")
        age_max = proj.get("age_max")
        if not (isinstance(age_min, int) and isinstance(age_max, int)):
            raise ValueError(f"Dự án {pid}: age_min/age_max phải là int")
        if not 0 <= age_min <= age_max:
            raise ValueError(
                f"Dự án {pid}: cần 0 ≤ age_min ({age_min}) ≤ age_max ({age_max})"
            )

        if proj.get("difficulty") not in STEM_DIFFICULTIES:
            raise ValueError(
                f"Dự án {pid}: difficulty {proj.get('difficulty')!r} ∉ "
                f"{sorted(STEM_DIFFICULTIES)}"
            )

        for field in ("steps", "safety_warnings"):
            value = proj.get(field)
            if not isinstance(value, list) or not value:
                raise ValueError(f"Dự án {pid}: {field} phải là list không rỗng")
            if any(not str(x).strip() for x in value):
                raise ValueError(f"Dự án {pid}: {field} chứa phần tử rỗng")

        tags = proj.get("concept_tags")
        if not isinstance(tags, list) or not tags:
            raise ValueError(f"Dự án {pid}: concept_tags phải là list không rỗng")
        ngoai = set(tags) - CONCEPT_TAG_WHITELIST
        if ngoai:
            raise ValueError(
                f"Dự án {pid}: concept_tags ngoài whitelist: {sorted(ngoai)}"
            )
        if set(tags) & loop_tags:
            n_loop_overlap += 1

    if n_loop_overlap < STEM_MIN_LOOP_OVERLAP:
        raise ValueError(
            f"Cần ≥{STEM_MIN_LOOP_OVERLAP} dự án giao concept_tags với bài vòng "
            f"lặp {sorted(loop_tags)} (E2E match), chỉ thấy {n_loop_overlap}"
        )


def seed_stem_projects() -> dict[str, int]:
    """Nạp thư viện dự án STEM vào stem_projects/{id} (P5 workstream C).

    Nguồn: db/seed/stem_projects.json — port 11 vật liệu + 7 dự án từ
    the first frontend (steam-projects.js), gắn concept_tags whitelist.
    Rules: mọi user đăng nhập đọc; write DENY (chỉ backend Admin SDK ghi).
    Trả {"materials": n, "projects": m} ĐỌC LẠI từ Firestore sau khi ghi.
    """
    with open(STEM_PROJECTS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    loop_tags = _loop_lesson_tags()
    _validate_stem_projects(data, loop_tags)

    db = firestore.client()
    created_at = now_iso()
    for proj_spec in data["projects"]:
        proj = dict(proj_spec)
        proj_id = proj.pop("id")
        proj.setdefault("created_at", created_at)
        db.collection("stem_projects").document(proj_id).set(proj)

    n_projects = sum(1 for _ in db.collection("stem_projects").stream())
    if n_projects < len(data["projects"]):
        raise RuntimeError(
            f"Seed stem_projects thiếu: chỉ thấy {n_projects}/{len(data['projects'])}"
        )
    return {"materials": len(data["materials"]), "projects": n_projects}


def _validate_stem_praise_templates(data: dict[str, Any]) -> None:
    """Kiểm tra seed lời khen mẫu STEM trước khi ghi — fail fast, KHÔNG nuốt lỗi.

    Quy tắc (spec p5 workstream C — "5 praise_template published"):
      - đúng 5 template, id duy nhất;
      - type == 'praise_template'; status == 'published' (bất biến I2 — lời khen
        NGAY phải đã duyệt sẵn); origin không rỗng;
      - title_vi + payload.text_vi không rỗng; variant.difficulty hợp lệ;
      - text_vi KHÔNG chứa điểm số dạng "x/y" (bất biến: nhận xét định tính,
        KHÔNG chấm điểm số).
    """
    import re

    templates = data.get("praise_templates")
    if not isinstance(templates, list) or len(templates) != STEM_PRAISE_COUNT:
        raise ValueError(
            f"stem_praise_templates.json phải có ĐÚNG {STEM_PRAISE_COUNT} "
            f"template, gặp {len(templates or [])}"
        )

    score_pattern = re.compile(r"\d+\s*/\s*\d+")
    seen: set[str] = set()
    for tpl in templates:
        tid = tpl.get("id")
        if not tid or tid in seen:
            raise ValueError(f"Praise template thiếu id hoặc id trùng: {tid!r}")
        seen.add(tid)
        if tpl.get("type") != "praise_template":
            raise ValueError(f"Template {tid}: type phải 'praise_template'")
        if tpl.get("status") != "published":
            raise ValueError(
                f"Template {tid}: status phải 'published' (lời khen đã duyệt sẵn)"
            )
        if not str(tpl.get("origin", "")).strip():
            raise ValueError(f"Template {tid}: thiếu origin")
        if not str(tpl.get("title_vi", "")).strip():
            raise ValueError(f"Template {tid}: thiếu title_vi")
        variant = tpl.get("variant") or {}
        if variant.get("difficulty") not in STEM_PRAISE_DIFFICULTIES:
            raise ValueError(
                f"Template {tid}: variant.difficulty "
                f"{variant.get('difficulty')!r} sai"
            )
        text_vi = str((tpl.get("payload") or {}).get("text_vi", "")).strip()
        if not text_vi:
            raise ValueError(f"Template {tid}: thiếu payload.text_vi")
        if score_pattern.search(text_vi):
            raise ValueError(
                f"Template {tid}: text_vi chứa điểm số x/y — bất biến cấm chấm điểm"
            )


def seed_stem_praise_templates() -> int:
    """Nạp 5 lời khen mẫu vào content_items/{id} (type=praise_template, P5 C).

    Nguồn: db/seed/stem_praise_templates.json. Đây là content_items published
    (bất biến I2 — nội dung tới học sinh phải đã duyệt); backend workstream A
    chọn NGẪU NHIÊN 1 template khi em nộp ảnh sản phẩm → khen NGAY. Trả số
    template ĐỌC LẠI từ Firestore sau khi ghi.
    """
    with open(STEM_PRAISE_FILE, encoding="utf-8") as f:
        data = json.load(f)
    _validate_stem_praise_templates(data)

    db = firestore.client()
    created_at = now_iso()
    ids = {tpl["id"] for tpl in data["praise_templates"]}
    for tpl_spec in data["praise_templates"]:
        tpl = dict(tpl_spec)
        tpl_id = tpl.pop("id")
        tpl.setdefault("created_at", created_at)
        tpl.setdefault("updated_at", created_at)
        db.collection("content_items").document(tpl_id).set(tpl)

    n_praise = sum(
        1
        for doc in db.collection("content_items").stream()
        if doc.id in ids and (doc.to_dict() or {}).get("type") == "praise_template"
    )
    if n_praise < STEM_PRAISE_COUNT:
        raise RuntimeError(
            f"Seed praise_template thiếu: chỉ thấy {n_praise}/{STEM_PRAISE_COUNT}"
        )
    return n_praise


def seed_placement_bank_collections() -> dict[str, int]:
    """Nạp placement_bank + answer_keys từ db/seed/placement_bank.json.

    Dùng loader chính chủ ``backend.reco.placement.seed_placement_bank`` (tách
    câu ↔ đáp án, idempotent) — một nguồn sự thật duy nhất với runtime.
    """
    from backend.reco.placement import seed_placement_bank

    return seed_placement_bank(firestore.client())


def _validate_rules_config(data: dict[str, Any]) -> None:
    """Kiểm tra seed rules_config trước khi ghi — fail fast, KHÔNG nuốt lỗi.

    Quy tắc (spec P2 workstream C):
      - đúng 14 rule, ruleId + thứ tự khớp EXPECTED_RULE_IDS (thứ tự bảng refs);
      - priority tăng dần nghiêm ngặt (priority nhỏ = xét trước);
      - mỗi rule có enabled bool, params dict, reason_vi_template và
        description_vi không rỗng.
    """
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError("rules_config.json thiếu mảng 'rules'")

    rule_ids = [r.get("ruleId") for r in rules]
    if rule_ids != EXPECTED_RULE_IDS:
        raise ValueError(
            "rules_config phải có ĐÚNG 14 rule theo thứ tự bảng refs; "
            f"nhận được: {rule_ids}"
        )

    priorities = [r["priority"] for r in rules]
    if priorities != sorted(priorities) or len(set(priorities)) != len(priorities):
        raise ValueError(f"priority phải tăng dần nghiêm ngặt, gặp: {priorities}")

    for rule in rules:
        rid = rule["ruleId"]
        if not isinstance(rule.get("enabled"), bool):
            raise ValueError(f"Rule {rid}: 'enabled' phải là bool")
        if not isinstance(rule.get("params"), dict):
            raise ValueError(f"Rule {rid}: 'params' phải là dict")
        for field in ("reason_vi_template", "description_vi"):
            if not str(rule.get(field, "")).strip():
                raise ValueError(f"Rule {rid}: thiếu '{field}'")


def _validate_profiles(data: dict[str, Any]) -> None:
    """Kiểm tra seed 20 hồ sơ đúng phân bố demo-script §3 — fail fast.

    - đúng 20 hồ sơ, uid duy nhất; grade 6–9; pref_format video|slide;
      mastery ∈ [0,1]; n_obs nguyên ≥ 0;
    - phân bố: ≥3 hồ sơ trống dữ liệu (1 đặc tả + 2 tự dựng), ≥2 hồ sơ bỏ
      ngang (≥2 events lesson_abandon), ≥1 hồ sơ vắng 3+ ngày, đúng 1 hồ sơ
      vào trễ 4 tuần; Minh vong_lap 0.35; Lan trung bình 0.88.
    """
    profiles = data.get("profiles")
    if not isinstance(profiles, list) or len(profiles) != 20:
        raise ValueError(
            f"profiles_20.json phải có ĐÚNG 20 hồ sơ, gặp {len(profiles or [])}"
        )

    uids = [p.get("uid") for p in profiles]
    if len(set(uids)) != 20:
        raise ValueError("uid hồ sơ trùng nhau trong profiles_20.json")

    for spec in profiles:
        uid = spec["uid"]
        profile = spec.get("profile")
        if not isinstance(profile, dict):
            raise ValueError(f"Hồ sơ {uid}: thiếu khối 'profile'")
        if profile.get("grade") not in (6, 7, 8, 9):
            raise ValueError(f"Hồ sơ {uid}: grade phải 6–9, gặp {profile.get('grade')!r}")
        if profile.get("pref_format") not in ("video", "slide"):
            raise ValueError(f"Hồ sơ {uid}: pref_format phải video|slide")
        for skill, value in profile.get("mastery", {}).items():
            if not (isinstance(value, (int, float)) and 0.0 <= value <= 1.0):
                raise ValueError(f"Hồ sơ {uid}: mastery[{skill}]={value!r} ngoài [0,1]")
        for skill, n in profile.get("n_obs", {}).items():
            if not (isinstance(n, int) and n >= 0):
                raise ValueError(f"Hồ sơ {uid}: n_obs[{skill}]={n!r} phải là int ≥ 0")

    by_uid = {p["uid"]: p for p in profiles}
    minh = by_uid.get("hs_minh", {}).get("profile", {})
    if minh.get("mastery", {}).get("vong_lap") != 0.35:
        raise ValueError("Đặc tả demo-script: Minh phải có mastery vong_lap = 0.35")
    lan_mastery = by_uid.get("hs_lan", {}).get("profile", {}).get("mastery", {})
    if not lan_mastery or abs(sum(lan_mastery.values()) / len(lan_mastery) - 0.88) >= 0.005:
        raise ValueError("Đặc tả demo-script: Lan phải có mastery trung bình 0.88")

    n_empty = sum(1 for p in profiles if not p["profile"].get("mastery"))
    if n_empty < 3:
        raise ValueError(f"Cần ≥3 hồ sơ trống dữ liệu (R11), gặp {n_empty}")
    n_abandon = sum(
        1
        for p in profiles
        if sum(1 for e in p.get("events", []) if e.get("type") == "lesson_abandon") >= 2
    )
    if n_abandon < 2:
        raise ValueError(f"Cần ≥2 hồ sơ bỏ ngang ≥2 lần (R5), gặp {n_abandon}")
    n_absent = sum(
        1 for p in profiles if (p["profile"].get("last_active_days_ago") or 0) >= 3
    )
    if n_absent < 1:
        raise ValueError("Cần ≥1 hồ sơ vắng 3+ ngày (R6)")
    n_late = sum(1 for p in profiles if p["profile"].get("joined_late_weeks") == 4)
    if n_late != 1:
        raise ValueError(f"Cần ĐÚNG 1 hồ sơ vào trễ 4 tuần (R7b), gặp {n_late}")


def seed_rules_config() -> int:
    """Nạp 14 rule R0–R12 vào rules_config/{ruleId} (P2 workstream C).

    Nguồn: db/seed/rules_config.json — rule-as-config, admin chỉnh ngưỡng
    không cần deploy. Trả về số rule ĐỌC LẠI từ Firestore sau khi ghi.
    """
    with open(RULES_CONFIG_FILE, encoding="utf-8") as f:
        data = json.load(f)
    _validate_rules_config(data)

    db = firestore.client()
    for rule in data["rules"]:
        db.collection("rules_config").document(rule["ruleId"]).set(dict(rule))

    n_rules = sum(1 for _ in db.collection("rules_config").stream())
    if n_rules < len(EXPECTED_RULE_IDS):
        raise RuntimeError(f"Seed rules_config thiếu: chỉ thấy {n_rules}/14 rule")
    return n_rules


def seed_learner_profiles() -> dict[str, int]:
    """Nạp 20 hồ sơ mẫu vào learner_profiles/{uid} + events kèm theo (P2 C).

    Nguồn: db/seed/profiles_20.json. Trường *_days_ago quy đổi thành ISO so
    với now qua backend.admin.demo.materialize_profile (1 nguồn quy đổi duy
    nhất với injector) — hồ sơ "vắng 3 ngày" luôn đúng 3 ngày lúc seed.
    """
    from backend.admin.demo import materialize_profile

    with open(PROFILES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    _validate_profiles(data)

    db = firestore.client()
    now = now_iso()
    n_events = 0
    for spec in data["profiles"]:
        profile = materialize_profile(spec["profile"], now)
        profile["updated_at"] = now
        db.collection("learner_profiles").document(spec["uid"]).set(profile)

        for event in spec.get("events", []):
            db.collection("events").document().set({
                "student_uid": spec["uid"],
                "type": event["type"],
                "payload": dict(event.get("payload", {})),
                "at": plus_hours(now, -float(event["days_ago"]) * 24),
                "source": "seed_profiles_20",
            })
            n_events += 1

    n_profiles = sum(1 for _ in db.collection("learner_profiles").stream())
    if n_profiles < len(data["profiles"]):
        raise RuntimeError(
            f"Seed learner_profiles thiếu: chỉ thấy {n_profiles}/20 hồ sơ"
        )
    return {"profiles": n_profiles, "events": n_events}


def seed_test_progress(curriculum_id: str, lecture_ids: list[str], uids: dict[str, str]) -> None:
    """Mark one lecture complete for the student user."""
    db = firestore.client()
    student_uid = uids.get("student@restem.test")

    if lecture_ids:
        db.collection("progress").document().set({
            "userId": student_uid,
            "lectureId": lecture_ids[0],
            "curriculumId": curriculum_id,
            "completedAt": firestore.SERVER_TIMESTAMP,
            "quizScore": 85,
        })


def seed_emulator() -> dict[str, Any]:
    """Full emulator seed: reset, create users, seed data. Returns {uids, curriculum_id, lecture_ids}."""
    print("🌱 Seeding Firebase emulator...")

    # Reset
    reset_emulator_data()
    print("  ✓ Cleared Firestore collections")

    # Auth users
    uids = seed_test_users()
    print(f"  ✓ Created {len(uids)} test users in Auth emulator")

    # Firestore users
    seed_firestore_users(uids)
    print("  ✓ Seeded user documents in Firestore")

    # 5 vai ReSTEM AI + custom claim role (P0)
    demo_uids = seed_demo_users()
    seed_demo_user_docs(demo_uids)
    print(f"  ✓ Created {len(demo_uids)} ReSTEM AI users with role claims")

    demo_class = seed_demo_class(demo_uids)
    print(f"  ✓ Seeded demo class: {demo_class['code']}")

    # Curriculum + lectures
    curriculum_id = seed_test_curriculum(uids)
    lecture_ids = seed_test_lectures(curriculum_id, uids)
    print(f"  ✓ Created curriculum {curriculum_id} with {len(lecture_ids)} lectures")

    # Progress
    seed_test_progress(curriculum_id, lecture_ids, uids)
    print("  ✓ Seeded progress data")

    # P1: khóa "Nhập môn lập trình" — 1 course + 15 lessons published
    course_counts = seed_course_nhap_mon_lap_trinh()
    print(
        f"  ✓ Seeded khóa 'Nhập môn lập trình': "
        f"{course_counts['courses']} course + {course_counts['lessons']} lessons (published)"
    )

    # P2 (verify) + P3 (workstream C): bank content_items published — 3 lesson
    # đầu đủ 4 loại × 3 mức payload đầy đủ + answer_keys server-only
    content_counts = seed_content_items()
    print(
        f"  ✓ Seeded content_items: {content_counts['items']} item published "
        f"+ {content_counts['answer_keys']} answer_keys (bank demo P2/P3)"
    )

    # Giáo trình soạn ở frontend (python-thcs, stem-thcs): đưa đề vào
    # content_items và ĐÁP ÁN sang answer_keys để backend chấm — trước đó đáp án
    # nằm trong JS trình duyệt nên không chấm tin được.
    # Import trong hàm + tự thêm SEED_DIR vào sys.path: file này vừa chạy như
    # script (`python emulator_seed.py`) vừa được test nạp theo ĐƯỜNG DẪN qua
    # importlib. Ở nhánh importlib, thư mục seed không nằm trong sys.path nên
    # import mức module sẽ ModuleNotFoundError.
    if SEED_DIR not in sys.path:
        sys.path.insert(0, SEED_DIR)
    from seed_frontend_curriculum import seed_frontend_curriculum

    frontend_counts = seed_frontend_curriculum()
    print(
        f"  ✓ Seeded giáo trình frontend: {frontend_counts['courses']} course + "
        f"{frontend_counts['lessons']} lessons + {frontend_counts['content_items']} items "
        f"+ {frontend_counts['answer_keys']} answer_keys (đáp án rời khỏi client)"
    )

    # P2 (workstream B): đề placement + answer_keys server-side
    placement_counts = seed_placement_bank_collections()
    print(
        f"  ✓ Seeded placement_bank: {placement_counts['questions']} câu "
        f"+ {placement_counts['answer_keys']} answer_keys"
    )

    # P2 (workstream C): 14 rule R0–R12 + 20 hồ sơ mẫu (kèm events "bẩn")
    n_rules = seed_rules_config()
    print(f"  ✓ Seeded rules_config: {n_rules} rule R0–R12 (rule-as-config)")

    profile_counts = seed_learner_profiles()
    print(
        f"  ✓ Seeded learner_profiles: {profile_counts['profiles']} hồ sơ mẫu "
        f"+ {profile_counts['events']} events (bỏ ngang/vắng/first-try...)"
    )

    # P5 (workstream C): thư viện dự án STEM + 5 lời khen mẫu published
    stem_counts = seed_stem_projects()
    print(
        f"  ✓ Seeded stem_projects: {stem_counts['projects']} dự án STEM "
        f"({stem_counts['materials']} vật liệu chuẩn)"
    )
    n_praise = seed_stem_praise_templates()
    print(f"  ✓ Seeded praise_template: {n_praise} lời khen mẫu (published)")

    return {
        "uids": uids,
        "demo_uids": demo_uids,
        "demo_class": demo_class,
        "curriculum_id": curriculum_id,
        "lecture_ids": lecture_ids,
        "course_counts": course_counts,
        "content_counts": content_counts,
        "placement_counts": placement_counts,
        "n_rules": n_rules,
        "profile_counts": profile_counts,
        "stem_counts": stem_counts,
        "n_praise": n_praise,
    }


if __name__ == "__main__":
    # Initialize Firebase with emulator when run standalone
    os.environ.setdefault("FIREBASE_USE_EMULATOR", "true")
    os.environ.setdefault("FIREBASE_EMULATOR_HOST", "localhost:8080")
    # google-cloud-firestore chỉ nhận FIRESTORE_EMULATOR_HOST — bắt buộc để
    # Admin SDK ghi vào emulator thay vì đòi credentials production
    os.environ.setdefault("FIRESTORE_EMULATOR_HOST", "localhost:8080")
    os.environ.setdefault("FIREBASE_AUTH_EMULATOR_HOST", "localhost:9099")

    if not firebase_admin._apps:  # type: ignore[attr-defined]
        firebase_admin.initialize_app(
            credential=EmulatorCredentials(),
            options={"projectId": os.environ.get("FIREBASE_PROJECT_ID", "restem-local")},
        )

    result = seed_emulator()
    print("\n✅ Emulator seed complete!")
    print(json.dumps(result, indent=2, default=str))
