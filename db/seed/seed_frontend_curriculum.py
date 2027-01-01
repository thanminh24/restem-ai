"""Nạp giáo trình rút từ frontend vào Firestore (courses/lessons/content_items/answer_keys).

Nguồn: ``db/seed/curriculum_from_frontend.json`` — sinh bởi
``db/seed/extract-frontend-curriculum.mjs`` từ ``frontend/shared/curriculum/*.js``.

Vì sao cần bước này: giáo trình được soạn ở frontend, và quiz của nó mang luôn
đáp án trong JS chạy dưới trình duyệt. Chừng nào đáp án còn ở đó thì không có
cách nào chấm điểm đáng tin — học sinh mở DevTools là đọc được. Seed này đưa đề
vào ``content_items`` (client đọc được) và đáp án sang ``answer_keys``
(rules DENY client tuyệt đối), để ``POST /content/quiz/{item_id}/grade`` chấm
phía server.

Field ``bloom`` trên lessons/content_items chính là bậc thang NB/TH/VD/VDC, giữ
nguyên nhãn soạn tay ở frontend chứ không suy ra từ thống kê.

Khóa mới KHÔNG đụng tới khóa ``nhap_mon_lap_trinh`` đang có: id course/lesson
tách bạch nên hai bộ sống song song.
"""

from __future__ import annotations

import json
import os
from typing import Any

from firebase_admin import firestore

SEED_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_CURRICULUM_FILE = os.path.join(SEED_DIR, "curriculum_from_frontend.json")

# Giống CONCEPT_TAG_WHITELIST trong emulator_seed.py — nhân bản ở đây để module
# này chạy độc lập được; test seed đối chiếu lại hai bên.
CONCEPT_TAG_WHITELIST: frozenset[str] = frozenset({
    "bien_so", "kieu_du_lieu", "nhap_xuat", "toan_tu", "dieu_kien",
    "dieu_kien_long", "vong_lap", "vong_lap_long", "ham", "tham_so",
    "danh_sach", "chuoi_ky_tu", "su_kien_block", "go_loi", "thuat_toan",
})

BLOOM_LEVELS: frozenset[str] = frozenset({
    "nhan_biet", "thong_hieu", "van_dung", "van_dung_cao",
})

# Field ĐƯỢC PHÉP có trong mỗi câu hỏi quiz gửi xuống client.
#
# Cố ý dùng danh sách CHO PHÉP chứ không phải danh sách CẤM: đặt tên field mới
# thì dễ (`dap_an`, `correctIdx`, `solution`...), và một danh sách cấm sẽ lặng
# lẽ cho hết những cái tên chưa kịp nghĩ ra đi qua. Thêm field mới vào payload
# quiz thì phải sửa đúng dòng này — tức là phải cân nhắc xem nó có lộ đáp án
# hay không.
QUIZ_QUESTION_ALLOWED_FIELDS: frozenset[str] = frozenset({
    "idx", "cau_hoi", "lua_chon", "concept_tag", "distractor_tags",
})


def _find_answer_fields(item: dict[str, Any]) -> list[str]:
    """Field lạ trong payload quiz gửi cho client. Rỗng = sạch.

    Chỉ soi quiz: item `slide` là phần dạy, không có đáp án nào để giấu.
    """
    if item.get("type") != "quiz":
        return []
    questions = (item.get("payload") or {}).get("questions") or []
    hits: list[str] = []
    for i, question in enumerate(questions):
        if not isinstance(question, dict):
            hits.append(f"questions[{i}] không phải object")
            continue
        for field in question:
            if field not in QUIZ_QUESTION_ALLOWED_FIELDS:
                hits.append(f"questions[{i}].{field}")
    return hits


def _validate(data: dict[str, Any]) -> None:
    """Chặn seed hỏng TRƯỚC khi ghi — fail fast, không nuốt lỗi.

    Bất biến quan trọng nhất: không một field đáp án nào được nằm trong
    ``content_items``. Nếu lọt, học sinh đọc được đáp án qua Firestore và toàn
    bộ lý do của bước migrate này đổ sông đổ bể.
    """
    courses = data["courses"]
    lessons = data["lessons"]
    items = data["content_items"]
    answer_keys = data["answer_keys"]

    if not courses or not lessons:
        raise ValueError("Seed rỗng: cần ít nhất 1 course và 1 lesson")

    course_ids = {c["id"] for c in courses}
    lesson_ids = {lesson["id"] for lesson in lessons}
    if len(lesson_ids) != len(lessons):
        raise ValueError("Lesson id trùng nhau trong seed")

    for course in courses:
        if course["status"] != "published":
            raise ValueError(f"Course {course['id']} phải published, gặp {course['status']!r}")

    for lesson in lessons:
        lid = lesson["id"]
        if lesson["course_id"] not in course_ids:
            raise ValueError(f"Lesson {lid}: course_id {lesson['course_id']!r} không có trong seed")
        if lesson["status"] != "published":
            raise ValueError(f"Lesson {lid} phải published, gặp {lesson['status']!r}")
        if lesson["kind"] not in ("lesson", "project"):
            raise ValueError(f"Lesson {lid}: kind {lesson['kind']!r} ngoài (lesson|project)")
        if lesson["bloom"] not in BLOOM_LEVELS:
            raise ValueError(f"Lesson {lid}: bloom {lesson['bloom']!r} ngoài thang NB/TH/VD/VDC")
        tag_la = set(lesson["concept_tags"]) - CONCEPT_TAG_WHITELIST
        if tag_la:
            raise ValueError(f"Lesson {lid}: concept_tags ngoài whitelist: {sorted(tag_la)}")
        prereq_la = set(lesson["prerequisites"]) - lesson_ids
        if prereq_la:
            raise ValueError(f"Lesson {lid}: prerequisites trỏ tới id không tồn tại: {sorted(prereq_la)}")

    for item in items:
        iid = item["id"]
        if item["lesson_id"] not in lesson_ids:
            raise ValueError(f"Item {iid}: lesson_id {item['lesson_id']!r} không có trong seed")
        if item["status"] != "published":
            raise ValueError(f"Item {iid} phải published, gặp {item['status']!r}")
        if item.get("cognitive_level") not in BLOOM_LEVELS:
            raise ValueError(
                f"Item {iid}: cognitive_level {item.get('cognitive_level')!r} ngoài "
                "thang nhận biết/thông hiểu/vận dụng/vận dụng cao"
            )
        field_la = _find_answer_fields(item)
        if field_la:
            raise ValueError(
                f"Item {iid} có field ngoài danh sách cho phép trong payload gửi "
                f"client: {field_la}. Đáp án chỉ được nằm ở answer_keys; field mới "
                "phải khai báo ở QUIZ_QUESTION_ALLOWED_FIELDS sau khi cân nhắc."
            )

    quiz_ids = {item["id"] for item in items if item["type"] == "quiz"}
    thieu_key = quiz_ids - set(answer_keys)
    if thieu_key:
        raise ValueError(f"Quiz thiếu answer_key (sẽ 409 khi chấm): {sorted(thieu_key)}")
    thua_key = set(answer_keys) - quiz_ids
    if thua_key:
        raise ValueError(f"answer_key không gắn với quiz nào: {sorted(thua_key)}")

    for item_id, key in answer_keys.items():
        questions = key.get("questions")
        if not questions:
            raise ValueError(f"answer_key {item_id} không có câu nào")
        for q in questions:
            if not isinstance(q.get("correct"), int):
                raise ValueError(f"answer_key {item_id} câu {q.get('idx')}: `correct` phải là số nguyên")


def seed_frontend_curriculum() -> dict[str, int]:
    """Ghi courses/lessons/content_items/answer_keys từ giáo trình frontend.

    Trả về số đếm ĐỌC LẠI từ Firestore sau khi ghi (verification-before-completion).
    """
    with open(FRONTEND_CURRICULUM_FILE, encoding="utf-8") as f:
        data = json.load(f)
    _validate(data)

    db = firestore.client()
    now = firestore.SERVER_TIMESTAMP

    for course_spec in data["courses"]:
        course = dict(course_spec)
        course_id = course.pop("id")
        course["created_at"] = now
        db.collection("courses").document(course_id).set(course)

    for lesson_spec in data["lessons"]:
        lesson = dict(lesson_spec)
        lesson_id = lesson.pop("id")
        lesson["created_at"] = now
        db.collection("lessons").document(lesson_id).set(lesson)

    for item_spec in data["content_items"]:
        item = dict(item_spec)
        item_id = item.pop("id")
        item["created_at"] = now
        item["updated_at"] = now
        db.collection("content_items").document(item_id).set(item)

    for item_id, key in data["answer_keys"].items():
        db.collection("answer_keys").document(item_id).set(dict(key))

    # Đọc lại để chắc chắn đã vào đủ, không tin vào lệnh ghi.
    seeded_course_ids = {c["id"] for c in data["courses"]}
    seeded_lesson_ids = {lesson["id"] for lesson in data["lessons"]}
    seeded_item_ids = {item["id"] for item in data["content_items"]}

    n_courses = sum(1 for d in db.collection("courses").stream() if d.id in seeded_course_ids)
    n_lessons = sum(1 for d in db.collection("lessons").stream() if d.id in seeded_lesson_ids)
    n_items = sum(1 for d in db.collection("content_items").stream() if d.id in seeded_item_ids)
    n_keys = sum(1 for d in db.collection("answer_keys").stream() if d.id in data["answer_keys"])

    if (n_courses, n_lessons, n_items, n_keys) != (
        len(seeded_course_ids), len(seeded_lesson_ids), len(seeded_item_ids), len(data["answer_keys"])
    ):
        raise RuntimeError(
            "Seed giáo trình frontend thiếu dữ liệu sau khi ghi: "
            f"courses={n_courses}/{len(seeded_course_ids)}, "
            f"lessons={n_lessons}/{len(seeded_lesson_ids)}, "
            f"items={n_items}/{len(seeded_item_ids)}, "
            f"answer_keys={n_keys}/{len(data['answer_keys'])}"
        )

    return {
        "courses": n_courses,
        "lessons": n_lessons,
        "content_items": n_items,
        "answer_keys": n_keys,
    }
