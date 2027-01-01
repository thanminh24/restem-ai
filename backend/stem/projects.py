"""Chấm & đề xuất dự án STEM 50/30/20 + CHẶN theo concept_tags bài đang học.

Port ``calculateProjectScore`` / ``recommendProjects`` từ
``the first frontend (steam-projects.js)`` sang thang 50/30/20 (spec
P5): 50 vật liệu khớp · 30 phù hợp tuổi · 20 phù hợp kinh nghiệm.

Điều kiện CHẶN (spec P5): dự án PHẢI giao ``concept_tags`` với bài đang học
(``lesson_id`` truyền vào /projects/match). Không giao → loại. Nếu KHÔNG dự án
nào giao tag → fallback hiện toàn bộ theo điểm, kèm cờ ``content_gap`` (ghi log).

Nguồn dữ liệu dự án: collection ``stem_projects`` (nếu có) → ``db/seed/
stem_projects.json`` (workstream C) — một nguồn sự thật, không chép cứng.
Logic chấm THUẦN (không chạm DB/đồng hồ) để TDD trực tiếp.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from backend.stem import constants as K

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROJECTS_SEED_PATH = _REPO_ROOT / "db" / "seed" / "stem_projects.json"


# ── Chuẩn hóa đầu vào ────────────────────────────────────────────────────────


def age_from_grade(grade: Any) -> Optional[int]:
    """Suy tuổi từ khối lớp: lớp N ~ N + 5 tuổi. None nếu không rõ."""
    if grade is None:
        return None
    if isinstance(grade, bool):  # bool là int con — loại sớm
        return None
    if isinstance(grade, (int, float)):
        return int(grade) + K.GRADE_TO_AGE_OFFSET
    text = str(grade)
    digits = "".join(ch for ch in text if ch.isdigit())
    if not digits:
        return None
    return int(digits) + K.GRADE_TO_AGE_OFFSET


def build_counts(materials: Any) -> dict[str, int]:
    """Gộp danh sách vật liệu → {key: số lượng}.

    Chấp nhận: list[str] (mỗi lần xuất hiện +1), list[{key, count|qty|quantity}],
    hoặc dict {key: count}. Bỏ qua phần tử không hợp lệ (fail mềm — dữ liệu người
    dùng/thị giác máy có thể bẩn).
    """
    counts: dict[str, int] = {}
    if isinstance(materials, dict):
        for k, v in materials.items():
            key = str(k).strip()
            if not key:
                continue
            try:
                counts[key] = counts.get(key, 0) + max(0, int(v))
            except (TypeError, ValueError):
                counts[key] = counts.get(key, 0) + 1
        return counts
    if not isinstance(materials, (list, tuple)):
        return counts
    for item in materials:
        if isinstance(item, str):
            key = item.strip()
            if key:
                counts[key] = counts.get(key, 0) + 1
        elif isinstance(item, dict):
            key = str(item.get("key") or "").strip()
            if not key:
                continue
            raw = item.get("count", item.get("qty", item.get("quantity", 1)))
            try:
                qty = max(0, int(raw))
            except (TypeError, ValueError):
                qty = 1
            counts[key] = counts.get(key, 0) + qty
    return counts


def _experience_level(profile: dict[str, Any]) -> Optional[int]:
    for key in ("steamExp", "steam_exp", "steam_experience"):
        raw = profile.get(key)
        if isinstance(raw, str) and raw.strip() in K.EXPERIENCE_LEVEL:
            return K.EXPERIENCE_LEVEL[raw.strip()]
    return None


def _difficulty_level(project: dict[str, Any]) -> int:
    diff = project.get("difficulty")
    if isinstance(diff, str) and diff in K.DIFFICULTY_LEVEL:
        return K.DIFFICULTY_LEVEL[diff]
    diff_vi = project.get("difficulty_vi")
    if isinstance(diff_vi, str) and diff_vi in K.DIFFICULTY_LEVEL_VI:
        return K.DIFFICULTY_LEVEL_VI[diff_vi]
    return 2  # mặc định "chuẩn/trung bình" khi thiếu dữ liệu


# ── Chấm 50/30/20 (THUẦN) ────────────────────────────────────────────────────


def score_material(project: dict[str, Any], counts: dict[str, int]) -> int:
    """50 điểm × (số vật liệu bắt buộc ĐỦ / tổng vật liệu bắt buộc)."""
    required = project.get("materials") if isinstance(project.get("materials"), dict) else {}
    if not required:
        return K.W_MATERIAL  # dự án không đòi vật liệu cố định → khớp trọn
    matched = sum(
        1 for k, need in required.items()
        if counts.get(str(k), 0) >= (need if isinstance(need, int) else 1)
    )
    return round(K.W_MATERIAL * matched / len(required))


def score_age(project: dict[str, Any], profile: dict[str, Any]) -> int:
    """30 điểm nếu tuổi trong khoảng chuẩn; 15 nếu nới ±1; 0 nếu ngoài.

    Không rõ tuổi → 30 (trung tính, không phạt — như steam-projects.js).
    """
    age = age_from_grade(profile.get("grade"))
    if age is None:
        return K.W_AGE
    amin = project.get("age_min")
    amax = project.get("age_max")
    if not isinstance(amin, int) or not isinstance(amax, int):
        return K.W_AGE
    if amin <= age <= amax:
        return K.W_AGE
    if amin - K.AGE_TOLERANCE <= age <= amax + K.AGE_TOLERANCE:
        return round(K.W_AGE / 2)
    return 0


def score_experience(project: dict[str, Any], profile: dict[str, Any]) -> int:
    """20 điểm nếu độ khó ≤ mức kinh nghiệm; 10 nếu cao hơn 1 bậc; 0 nếu cao ≥2.

    Không rõ kinh nghiệm → 20 (trung tính).
    """
    exp = _experience_level(profile)
    if exp is None:
        return K.W_EXPERIENCE
    diff = _difficulty_level(project)
    if diff <= exp:
        return K.W_EXPERIENCE
    if diff == exp + 1:
        return round(K.W_EXPERIENCE / 2)
    return 0


def score_project(
    project: dict[str, Any], counts: dict[str, int], profile: dict[str, Any]
) -> dict[str, int]:
    """Bảng điểm chi tiết + tổng 0..100 (THUẦN — TDD trực tiếp)."""
    material = score_material(project, counts)
    age = score_age(project, profile)
    experience = score_experience(project, profile)
    return {
        "material": material,
        "age": age,
        "experience": experience,
        "total": material + age + experience,
    }


# ── Cảnh báo an toàn ─────────────────────────────────────────────────────────


def project_safety_warnings(project: dict[str, Any]) -> list[str]:
    """Cảnh báo an toàn = danh sách safety của dự án + dụng cụ cần người lớn."""
    warnings: list[str] = []
    raw = project.get("safety_warnings")
    if isinstance(raw, list):
        warnings.extend(str(w) for w in raw if isinstance(w, str) and w.strip())
    # Quét extra_need + materials có từ khóa nguy hiểm → nhắc giám sát.
    haystack: list[str] = []
    extra = project.get("extra_need")
    if isinstance(extra, list):
        haystack.extend(str(x).lower() for x in extra if isinstance(x, str))
    for item in haystack:
        for danger in K.SAFETY_ITEMS:
            if danger in item:
                note = f"Cần người lớn giám sát khi dùng: {item}."
                if note not in warnings:
                    warnings.append(note)
                break
    return warnings


def matched_tags(project: dict[str, Any], lesson_tags: list[str]) -> list[str]:
    """Giao concept_tags của dự án với tag bài đang học (giữ thứ tự dự án)."""
    tags = project.get("concept_tags")
    tags = [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
    lesson_set = {t for t in lesson_tags if isinstance(t, str)}
    return [t for t in tags if t in lesson_set]


# ── Ghép & chặn theo concept_tags (THUẦN) ────────────────────────────────────


def match_projects(
    projects: list[dict[str, Any]],
    lesson_tags: list[str],
    counts: dict[str, int],
    profile: dict[str, Any],
) -> tuple[list[dict[str, Any]], bool]:
    """Trả (kết quả xếp theo điểm giảm dần, content_gap).

    - Chỉ giữ dự án GIAO tag với bài đang học.
    - Nếu 0 dự án giao tag → fallback toàn bộ theo điểm, ``content_gap=True``.
    Mỗi phần tử: {project, score, score_breakdown, matched_tags, safety_warnings}.
    """
    scored: list[dict[str, Any]] = []
    for project in projects:
        breakdown = score_project(project, counts, profile)
        scored.append({
            "project": project,
            "score": breakdown["total"],
            "score_breakdown": breakdown,
            "matched_tags": matched_tags(project, lesson_tags),
            "safety_warnings": project_safety_warnings(project),
        })

    def _sort_key(row: dict[str, Any]) -> tuple[int, str]:
        return (-int(row["score"]), str(row["project"].get("id", "")))

    on_topic = [r for r in scored if r["matched_tags"]]
    if on_topic:
        on_topic.sort(key=_sort_key)
        return on_topic, False

    # Không dự án nào khớp tag bài đang học → khoảng trống nội dung.
    scored.sort(key=_sort_key)
    return scored, True


# ── Nạp dữ liệu dự án (DB → seed file) ───────────────────────────────────────


def _load_seed_projects() -> list[dict[str, Any]]:
    if not _PROJECTS_SEED_PATH.is_file():
        logger.warning("stem_projects.json chưa có tại %s — bank dự án rỗng.",
                       _PROJECTS_SEED_PATH)
        return []
    try:
        data = json.loads(_PROJECTS_SEED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("Đọc stem_projects.json lỗi: %s", exc)
        return []
    projects = data.get("projects") if isinstance(data, dict) else None
    return [p for p in (projects or []) if isinstance(p, dict) and p.get("id")]


def load_projects(db: Any) -> list[dict[str, Any]]:
    """Bank dự án: collection ``stem_projects`` nếu có, ngược lại seed file."""
    rows: list[dict[str, Any]] = []
    try:
        for snap in db.collection("stem_projects").stream():
            data = snap.to_dict() or {}
            data.setdefault("id", snap.id)
            rows.append(data)
    except Exception as exc:  # DemoFirestore/emulator không có collection → seed
        logger.debug("Đọc collection stem_projects lỗi (%s) — dùng seed.", exc)
    if rows:
        return rows
    return _load_seed_projects()


def get_project(db: Any, project_id: str) -> Optional[dict[str, Any]]:
    """Một dự án theo id — hướng dẫn từng bước + cảnh báo an toàn."""
    for project in load_projects(db):
        if project.get("id") == project_id:
            return project
    return None


def lesson_concept_tags(db: Any, lesson_id: str) -> list[str]:
    """concept_tags của bài học đang làm dự án (rỗng nếu không tìm thấy)."""
    if not lesson_id:
        return []
    snap = db.collection("lessons").document(lesson_id).get()
    lesson = (snap.to_dict() or {}) if snap.exists else {}
    tags = lesson.get("concept_tags")
    return [t for t in tags if isinstance(t, str)] if isinstance(tags, list) else []
