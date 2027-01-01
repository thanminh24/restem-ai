"""Đọc vị trí của học sinh trên bậc thang từ tiến độ đã ghi.

`backend/learn/ladder.py` là phần TÍNH thuần (nhận kết quả → trả bậc). File này
là phần ĐỌC: gom bằng chứng có thật trong Firestore rồi đưa vào đó.

Bằng chứng lấy từ đâu:
  `ladder_scores` — điểm do SERVER chấm, ghi lúc `/content/quiz/{id}/grade` chạy
  `progress` — bài đã hoàn thành, dùng cho bài KHÔNG có quiz
  `lessons`  — mỗi bài mang `bloom`, tức bậc thang của nó

Vì sao điểm lấy từ `attempts` chứ không lấy `quizScore` trong `progress`:
`POST /progress` nhận `quiz_score` từ CLIENT. Nếu bậc thang tin con số đó thì chỉ
cần gửi `quiz_score=100` là mở sạch thang mà không làm bài nào — đúng kiểu gian
lận mà cả đợt rewire này đi xoá. `ladder_scores` do server ghi ngay sau khi tự
chấm, và rules DENY client ghi vào đó.

Dùng collection riêng chứ không dùng `attempts`: `attempts` là bản ghi bài làm
đầy đủ của `/learn/quiz/submit`; ghi đè lên ngữ nghĩa đó sinh hai bản ghi cho
cùng một lần nộp.

Bài không có quiz vẫn tính là đã học (qua `progress`): chặn ở đó nghĩa là một bài
lý thuyết thuần sẽ khoá cứng cả nhánh dù em đã học xong thật.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from backend.learn.ladder import KetQuaBac, TrangThaiThang, tinh_trang_thai

logger = logging.getLogger(__name__)


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _bac_theo_bai(db, course_id: str) -> dict[str, str]:
    """{lesson_id: bloom} cho một khoá."""
    ra: dict[str, str] = {}
    for d in db.collection("lessons").where("course_id", "==", course_id).stream():
        data = d.to_dict() or {}
        bloom = data.get("bloom") or data.get("cognitive_level")
        if bloom:
            ra[d.id] = bloom
    return ra


def _course_cua_bai(db, lesson_id: str) -> Optional[str]:
    snap = db.collection("lessons").document(lesson_id).get()
    if not snap.exists:
        return None
    return (snap.to_dict() or {}).get("course_id")


def _bai_co_quiz(db, lesson_ids: set[str]) -> set[str]:
    """Những bài thực sự có quiz — để phân biệt 'chưa làm' với 'không có gì để làm'."""
    co: set[str] = set()
    for d in db.collection("content_items").where("type", "==", "quiz").stream():
        lid = (d.to_dict() or {}).get("lesson_id")
        if lid in lesson_ids:
            co.add(lid)
    return co


def _ket_qua(db, *, uid: str, course_id: str) -> list[KetQuaBac]:
    bac_cua = _bac_theo_bai(db, course_id)
    if not bac_cua:
        return []

    ra: list[KetQuaBac] = []

    # 1. Điểm THẬT do server chấm — nguồn chính.
    for d in db.collection("ladder_scores").where("student_uid", "==", uid).stream():
        data = d.to_dict() or {}
        bac = bac_cua.get(data.get("lesson_id", ""))
        if not bac:
            continue
        ra.append(KetQuaBac(level=bac, score_pct=int(data.get("score_pct") or 0)))

    # 2. Bài KHÔNG có quiz: hoàn thành là đủ, vì không có gì để chấm.
    #    Bài CÓ quiz mà chỉ có `progress` thì bỏ qua — điểm phải đến từ (1),
    #    không lấy con số client tự khai trong progress.
    co_quiz = _bai_co_quiz(db, set(bac_cua))
    for d in (
        db.collection("progress")
        .where("userId", "==", uid)
        .where("curriculumId", "==", course_id)
        .stream()
    ):
        lid = (d.to_dict() or {}).get("lectureId", "")
        bac = bac_cua.get(lid)
        if bac and lid not in co_quiz:
            ra.append(KetQuaBac(level=bac, score_pct=100))

    return ra


async def trang_thai_cua_hoc_sinh(*, uid: str, course_id: str) -> TrangThaiThang:
    """Bậc đang mở của một học sinh trong một khoá."""

    def _lam() -> TrangThaiThang:
        return tinh_trang_thai(_ket_qua(_db(), uid=uid, course_id=course_id))

    try:
        return await asyncio.to_thread(_lam)
    except Exception as exc:  # noqa: BLE001
        # Lỗi đọc -> trạng thái người mới: CHỈ mở bậc thấp nhất. Nói cho đúng,
        # đây là fail-CLOSED (hạn chế), không phải fail-open. Chấp nhận được vì
        # bậc thấp nhất luôn có nội dung nên em không bị chặn khỏi khoá học, và
        # đây là cổng sư phạm — bảo mật thật vẫn nằm ở answer_keys + chấm server.
        logger.warning("Không đọc được bậc thang (uid=%s, course=%s): %s", uid, course_id, exc)
        return tinh_trang_thai([])


async def trang_thai_theo_lesson(*, uid: str, lesson_id: str) -> Optional[TrangThaiThang]:
    """Bậc đang mở, tra khoá từ chính bài học. None nếu bài không thuộc khoá nào."""

    def _lam() -> Optional[TrangThaiThang]:
        db = _db()
        course_id = _course_cua_bai(db, lesson_id)
        if not course_id:
            return None
        return tinh_trang_thai(_ket_qua(db, uid=uid, course_id=course_id))

    try:
        return await asyncio.to_thread(_lam)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không đọc được bậc thang cho bài %s: %s", lesson_id, exc)
        return None


def ra_dict(tt: TrangThaiThang) -> dict[str, Any]:
    """Trạng thái thang -> JSON cho client hiển thị bậc hiện tại."""
    return {
        "bac_dang_mo": tt.bac_dang_mo,
        "bac_da_qua": list(tt.bac_da_qua),
        "bac_ke_tiep": tt.bac_ke_tiep,
        "hoan_thanh": tt.hoan_thanh,
    }
