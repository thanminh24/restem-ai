"""Router Content Factory — mount ``/api/v1/content`` (SPEC P1, bảng endpoint).

Bất biến thi hành tại đây:
- ``status`` chỉ đổi qua ``state_machine.transition`` (server ghi — I2).
- Người duyệt ≠ người nộp, KỂ CẢ admin (403 khi trùng uid).
- Student/teacher chỉ thấy items ``published`` với payload đã strip; đáp án
  sống ở ``answer_keys`` và CHỈ được đối chiếu server-side khi chấm.
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.content import pipeline, service
from backend.content.parse import ContentValidationError, normalize_dap_an
from backend.content.schemas import (
    REVIEW_DEADLINE_HOURS,
    AdvanceRequest,
    ItemPatchRequest,
    PipelineCreateRequest,
    QuizGradePerQuestion,
    QuizGradeRequest,
    QuizGradeResponse,
    ReviewDecisionRequest,
    ReviewSubmitRequest,
    UnpublishRequest,
)
from backend.content.state_machine import (
    DRAFT,
    IN_REVIEW,
    PUBLISHED,
    InvalidTransition,
    TransitionForbidden,
    transition,
)
from backend.shared.auth import CurrentUser, get_current_user, require_role
from backend.shared.timeutil import now_iso, plus_hours

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/content", tags=["content-factory"])

_STAFF_ROLES = ("content", "reviewer", "admin")


def _apply_transition(item: dict[str, Any], to: str, actor: CurrentUser) -> dict[str, Any]:
    """Map lỗi state machine → HTTP: sai cặp trạng thái 409, sai vai 403."""
    try:
        return transition(item, to, actor.role)
    except TransitionForbidden as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except InvalidTransition as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


# ─────────────────────────────────────────────────────────────────────────────
# Pipeline ①–⑥
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/pipeline", status_code=status.HTTP_201_CREATED)
async def create_pipeline_run(
    body: PipelineCreateRequest,
    user: CurrentUser = Depends(require_role("content")),
):
    """① — tạo run từ requirements; ghi s1 done + timestamps."""
    return await pipeline.create_run(body.requirements, created_by=user.uid)


@router.post("/pipeline/{run_id}/advance")
async def advance_pipeline_run(
    run_id: str,
    body: Optional[AdvanceRequest] = None,
    user: CurrentUser = Depends(require_role("content")),
):
    """Chạy bước kế tiếp ②→⑥ (③ xác nhận sửa tay qua body.giao_an)."""
    return await pipeline.advance_run(run_id, user, body)


@router.get("/pipeline")
async def list_pipeline_runs(
    _: CurrentUser = Depends(require_role("content", "reviewer")),
):
    return {"runs": await pipeline.list_runs()}


@router.get("/pipeline/{run_id}")
async def get_pipeline_run(
    run_id: str,
    _: CurrentUser = Depends(require_role("content", "reviewer")),
):
    """Trạng thái + timestamps từng bước — nguồn đồng hồ D2 trên Studio."""
    return await pipeline.get_run_or_404(run_id)


# ─────────────────────────────────────────────────────────────────────────────
# Courses — catalog cho form ① và cho học sinh chọn khóa
# ─────────────────────────────────────────────────────────────────────────────

_COURSE_FIELDS = (
    "title_vi", "mo_ta_vi", "grade_min", "grade_max", "order", "status",
)


def _course_out(doc: dict[str, Any]) -> dict[str, Any]:
    """Chiếu doc courses về đúng schema hợp đồng — không rò field lạ."""
    out: dict[str, Any] = {"id": doc.get("id")}
    for field in _COURSE_FIELDS:
        out[field] = doc.get(field)
    return out


@router.get("/courses")
async def list_courses(
    user: CurrentUser = Depends(get_current_user),
):
    """Danh sách courses: student/teacher CHỈ thấy published (bất biến I2);
    content/reviewer/admin thấy mọi status."""
    filters: list[tuple[str, str, Any]] = []
    if user.role not in _STAFF_ROLES:
        filters.append(("status", "==", PUBLISHED))

    courses = await service.query_docs("courses", filters)
    courses_out = [_course_out(course) for course in courses]
    courses_out.sort(key=lambda c: c.get("order") or 0)
    return {"courses": courses_out}


# ─────────────────────────────────────────────────────────────────────────────
# Lessons — node DAG cho form ① và Content Bank (seed workstream D)
# ─────────────────────────────────────────────────────────────────────────────

# Schema lessons trả về client (db/schema + frontend/web content-dto.parseLesson)
_LESSON_FIELDS = (
    "course_id", "title_vi", "stage", "order", "kind",
    "concept_tags", "prerequisites", "est_minutes", "status",
)


def _lesson_out(doc: dict[str, Any]) -> dict[str, Any]:
    """Chiếu doc lessons về đúng schema hợp đồng — không rò field lạ."""
    out: dict[str, Any] = {"id": doc.get("id")}
    for field in _LESSON_FIELDS:
        out[field] = doc.get(field)
    out["concept_tags"] = out["concept_tags"] or []
    out["prerequisites"] = out["prerequisites"] or []
    return out


@router.get("/lessons")
async def list_lessons(
    course_id: Optional[str] = None,
    user: CurrentUser = Depends(get_current_user),
):
    """Danh sách lessons: student/teacher CHỈ thấy published (bất biến I2);
    content/reviewer/admin thấy mọi status."""
    filters: list[tuple[str, str, Any]] = []
    if course_id:
        filters.append(("course_id", "==", course_id))
    if user.role not in _STAFF_ROLES:
        filters.append(("status", "==", PUBLISHED))

    lessons = await service.query_docs("lessons", filters)
    lessons_out = [_lesson_out(lesson) for lesson in lessons]
    lessons_out.sort(
        key=lambda l: (l.get("course_id") or "", l.get("stage") or "", l.get("order") or 0)
    )
    return {"lessons": lessons_out}


# ─────────────────────────────────────────────────────────────────────────────
# Items
# ─────────────────────────────────────────────────────────────────────────────


@router.get("/items")
async def list_items(
    lesson_id: Optional[str] = None,
    status_filter: Optional[str] = Query(None, alias="status"),
    user: CurrentUser = Depends(get_current_user),
):
    """content/reviewer/admin: mọi status; student/teacher: CHỈ published, payload strip."""
    filters: list[tuple[str, str, Any]] = []
    if lesson_id:
        filters.append(("lesson_id", "==", lesson_id))

    is_staff = user.role in _STAFF_ROLES
    effective_status = status_filter if is_staff else PUBLISHED
    if effective_status:
        filters.append(("status", "==", effective_status))

    items = await service.query_docs("content_items", filters)

    ladder = None
    if not is_staff:
        items = [
            {**item, "payload": service.strip_answer_fields(item.get("payload", {}))}
            for item in items
        ]
        # CỔNG BẬC THANG: giấu item thuộc bậc em chưa mở.
        #
        # Đây là cổng SƯ PHẠM, không phải cổng bảo mật — nó quyết định em NÊN
        # gặp gì lúc này, chứ không phải giữ bí mật gì. Bảo mật thật vẫn nguyên
        # ở chỗ khác: đáp án nằm trong answer_keys (client DENY) và điểm do
        # server chấm. Vì vậy khi không đọc được trạng thái thang thì fail-open
        # (xem ladder_state) — thà hiện thừa một bài còn hơn khoá em ra khỏi
        # khoá học vì một lỗi đọc.
        if lesson_id:
            from backend.learn import ladder_state
            from backend.learn.ladder import loc_item_duoc_phep

            tt = await ladder_state.trang_thai_theo_lesson(uid=user.uid, lesson_id=lesson_id)
            if tt is not None:
                items = loc_item_duoc_phep(items, tt)
                ladder = ladder_state.ra_dict(tt)

    ket_qua = {"items": sorted(items, key=lambda i: i.get("created_at", ""))}
    if ladder is not None:
        ket_qua["ladder"] = ladder
    return ket_qua


@router.patch("/items/{item_id}")
async def patch_item(
    item_id: str,
    body: ItemPatchRequest,
    _: CurrentUser = Depends(require_role("content")),
):
    """③/chỉnh payload — CHỈ khi item còn draft (spec P1)."""
    item = await service.get_item_or_404(item_id)
    if item.get("status") != DRAFT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Chỉ sửa được bản nháp — item đang ở trạng thái '{item.get('status')}'",
        )

    updates: dict[str, Any] = {}
    if body.payload is not None:
        leaked = service._find_answer_fields(body.payload)
        if leaked:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Payload không được chứa field đáp án: {', '.join(leaked)} "
                "(đáp án sửa qua quy trình answer_keys server-side)",
            )
        updates["payload"] = body.payload
    if body.est_minutes is not None:
        updates["est_minutes"] = body.est_minutes
    if body.curriculum_ref is not None:
        updates["curriculum_ref"] = body.curriculum_ref
    if body.skill is not None:
        updates["skill"] = body.skill
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Không có trường nào để cập nhật",
        )
    updates["updated_at"] = now_iso()
    await service.update_doc("content_items", item_id, updates)
    return {**item, **updates}


@router.post("/items/{item_id}/unpublish")
async def unpublish_item(
    item_id: str,
    body: Optional[UnpublishRequest] = None,
    user: CurrentUser = Depends(require_role("admin")),
):
    """Gỡ khẩn published → draft (chỉ admin) + ghi audit vào review_queue."""
    item = await service.get_item_or_404(item_id)
    updated = _apply_transition(item, DRAFT, user)
    await service.set_doc("content_items", item_id, updated)

    ts = now_iso()
    reason = (body.reason_vi if body else "") or "Gỡ khẩn nội dung đã xuất bản"
    await service.add_doc(
        "review_queue",
        {
            "run_id": item.get("run_id"),
            "item_ids": [item_id],
            "lesson_id": item.get("lesson_id", ""),
            "submitted_by": user.uid,
            "submitted_at": ts,
            "status": "returned",
            "checklist": None,
            "decision_reason_vi": reason,
            "reviewer_uid": user.uid,
            "decided_at": ts,
            "deadline_at": ts,
        },
    )
    return {**updated, "id": item_id}


# ─────────────────────────────────────────────────────────────────────────────
# Review Queue ⑦⑧
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/review/submit", status_code=status.HTTP_201_CREATED)
async def submit_for_review(
    body: ReviewSubmitRequest,
    user: CurrentUser = Depends(require_role("content")),
):
    """⑦ — nộp items vào Review Queue: items draft → in_review + b7."""
    items: list[dict[str, Any]] = []
    for item_id in body.item_ids:
        items.append(await service.get_item_or_404(item_id))

    ts = now_iso()
    for item in items:
        updated = _apply_transition(item, IN_REVIEW, user)
        timestamps = dict(updated.get("pipeline_timestamps") or {})
        timestamps["b7_submitted_at"] = ts
        updated["pipeline_timestamps"] = timestamps
        await service.set_doc("content_items", item["id"], updated)

    entry = {
        "run_id": body.run_id,
        "item_ids": body.item_ids,
        "lesson_id": items[0].get("lesson_id", "") if items else "",
        "submitted_by": user.uid,
        "submitted_at": ts,
        "status": "pending",
        "checklist": None,
        "decision_reason_vi": "",
        "reviewer_uid": None,
        "decided_at": None,
        "deadline_at": plus_hours(ts, REVIEW_DEADLINE_HOURS),
    }
    queue_id = await service.add_doc("review_queue", entry)
    return {**entry, "id": queue_id}


@router.get("/review/queue")
async def get_review_queue(
    _: CurrentUser = Depends(require_role("reviewer")),
):
    """Hàng chờ pending + cờ quá hạn 72h (admin điều phối reviewer thay)."""
    entries = await service.query_docs("review_queue", [("status", "==", "pending")])
    now = now_iso()
    out = [
        {**e, "qua_han": bool(e.get("deadline_at") and e["deadline_at"] < now)}
        for e in sorted(entries, key=lambda e: e.get("submitted_at", ""))
    ]
    return {"queue": out}


@router.post("/review/{queue_id}/decision")
async def review_decision(
    queue_id: str,
    body: ReviewDecisionRequest,
    user: CurrentUser = Depends(require_role("reviewer")),
):
    """⑧ — approve → items published + b8; returned/changes_requested → items draft.

    Người duyệt ≠ người nộp (403 nếu trùng uid, KỂ CẢ admin).
    """
    entry = await service.get_doc("review_queue", queue_id)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy mục review: {queue_id}",
        )
    if entry.get("status") != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Mục review đã quyết định rồi (status='{entry.get('status')}')",
        )
    if entry.get("submitted_by") == user.uid:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Người tạo/biên tập một mục KHÔNG được là người duyệt mục đó "
            "(kể cả admin — quy tắc human-in-the-loop)",
        )

    if body.decision == "approve":
        if not body.checklist.all_checked():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Phải tick đủ 5 mục checklist mới được Duyệt",
            )
        target_status, entry_status = PUBLISHED, "approved"
    else:
        if not body.reason_vi.strip():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Yêu cầu sửa / Trả lại phải kèm lý do (reason_vi)",
            )
        target_status, entry_status = DRAFT, body.decision

    ts = now_iso()
    for item_id in entry.get("item_ids", []):
        item = await service.get_item_or_404(item_id)
        updated = _apply_transition(item, target_status, user)
        if target_status == PUBLISHED:
            timestamps = dict(updated.get("pipeline_timestamps") or {})
            timestamps["b8_published_at"] = ts
            updated["pipeline_timestamps"] = timestamps
        await service.set_doc("content_items", item_id, updated)

    decided = {
        **entry,
        "status": entry_status,
        "checklist": body.checklist.model_dump(),
        "decision_reason_vi": body.reason_vi,
        "reviewer_uid": user.uid,
        "decided_at": ts,
    }
    await service.set_doc("review_queue", queue_id, decided)
    return decided


# ─────────────────────────────────────────────────────────────────────────────
# Chấm quiz server-side ⑤b (bất biến: client không bao giờ cầm answer key)
# ─────────────────────────────────────────────────────────────────────────────


@router.post("/quiz/{item_id}/grade", response_model=QuizGradeResponse)
async def grade_quiz(
    item_id: str,
    body: QuizGradeRequest,
    user: CurrentUser = Depends(get_current_user),
):
    """Chấm quiz: đối chiếu ``answer_keys`` server-side — KHÔNG nhận đáp án từ client."""
    item = await service.get_item_or_404(item_id)
    if item.get("type") not in ("quiz", "exercise"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Nội dung '{item_id}' không phải quiz/exercise",
        )
    # Học sinh/giáo viên chỉ chấm được bản published (không lộ tồn tại bản nháp)
    if user.role not in _STAFF_ROLES and item.get("status") != PUBLISHED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy nội dung: {item_id}",
        )

    key = await service.get_answer_key(item_id)
    if key is None or not key.get("questions"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nội dung này chưa có đáp án trên hệ thống — báo đội content kiểm tra",
        )

    per_question: list[QuizGradePerQuestion] = []
    graded = correct_count = 0
    for q in key["questions"]:
        idx = int(q.get("idx", 0))
        expected = q.get("correct")
        if expected is None:
            continue  # tự luận — không chấm tự động ở endpoint này
        submitted = body.answers[idx] if 0 <= idx < len(body.answers) else None
        is_correct = _compare_answer(expected, submitted)
        graded += 1
        correct_count += int(is_correct)
        per_question.append(
            QuizGradePerQuestion(idx=idx, dung=is_correct, explain_vi=q.get("explain_vi", ""))
        )

    if graded == 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Nội dung này không có câu trắc nghiệm chấm tự động được",
        )
    score = round(correct_count * 100 / graded)

    # Ghi lại điểm SERVER vừa chấm, làm bằng chứng cho bậc thang.
    #
    # Vì sao cần: `POST /progress` nhận `quiz_score` từ client. Nếu bậc thang đọc
    # con số đó thì học sinh chỉ cần gửi quiz_score=100 là mở khoá cả thang mà
    # không làm bài nào — đúng thứ mà cả đợt rewire này đi xoá bỏ. Ở đây server
    # vừa tự chấm nên biết điểm THẬT; ghi lại và cho thang đọc nguồn này.
    #
    # Lưu điểm cao nhất: làm lại để hiểu thêm không được khiến em tụt bậc.
    await service.ghi_diem_cham(
        student_uid=user.uid, item_id=item_id, lesson_id=item.get("lesson_id", ""),
        score_pct=score,
    )
    return QuizGradeResponse(score=score, per_question=per_question)


def _compare_answer(expected: Any, submitted: Any) -> bool:
    """So khớp đáp án: index 0–3 / chữ A–D / chuỗi (biến thể ⑥) — server-side."""
    if submitted is None:
        return False
    if isinstance(expected, int):
        try:
            return normalize_dap_an(submitted) == expected
        except ContentValidationError:
            return False
    expected_text = str(expected).strip()
    submitted_text = str(submitted).strip()
    if not expected_text or not submitted_text:
        return False
    return expected_text.casefold() == submitted_text.casefold()
