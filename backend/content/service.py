"""Truy cập Firestore cho Content Factory — server là NGƯỜI GHI DUY NHẤT.

Fail-fast (SPEC P0): lỗi hạ tầng Firestore → HTTP 503 với thông điệp tiếng
Việt, KHÔNG bao giờ trả thành công giả. Đáp án quiz/exercise chỉ đi qua
``answer_keys`` — không bao giờ nằm trong ``content_items.payload``.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

_UNAVAILABLE_VI = "Hệ thống dữ liệu đang gián đoạn — thầy/cô thử lại sau ít phút."

# Field đáp án — TUYỆT ĐỐI không bao giờ nằm trong content_items.payload
# (bất biến P1 — assert lúc ghi trong create_item_with_answer_key).
_ANSWER_FIELD_NAMES = frozenset(
    {"dap_an", "dap_an_dung", "correct", "correct_answer", "answer",
     "giai_thich", "goi_y_cham", "bieu_diem", "answer_key", "explain_vi"}
)

# Field strip THÊM khi trả cho student/teacher: distractor_tags chỉ gắn cho
# phương án SAI → key thiếu lộ luôn đáp án đúng. Đội content vẫn thấy.
_STUDENT_STRIP_FIELDS = _ANSWER_FIELD_NAMES | {"distractor_tags"}


def _db():
    from backend.shared.firestore_client import get_db

    return get_db()


def _service_unavailable(action: str, exc: Exception) -> HTTPException:
    logger.error("content %s failed: %s", action, exc)
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_UNAVAILABLE_VI
    )


async def _run(action: str, fn):
    try:
        return await asyncio.to_thread(fn)
    except HTTPException:
        raise
    except Exception as exc:
        raise _service_unavailable(action, exc) from exc


# ── generic doc helpers ──────────────────────────────────────────────────────


async def get_doc(collection: str, doc_id: str) -> Optional[dict[str, Any]]:
    def _get() -> Optional[dict[str, Any]]:
        snap = _db().collection(collection).document(doc_id).get()
        if not snap.exists:
            return None
        data = snap.to_dict() or {}
        data["id"] = snap.id
        return data

    return await _run(f"get {collection}", _get)


async def set_doc(collection: str, doc_id: str, data: dict[str, Any]) -> None:
    payload = {k: v for k, v in data.items() if k != "id"}

    def _set() -> None:
        _db().collection(collection).document(doc_id).set(payload)

    await _run(f"set {collection}", _set)


async def add_doc(collection: str, data: dict[str, Any]) -> str:
    payload = {k: v for k, v in data.items() if k != "id"}

    def _add() -> str:
        ref = _db().collection(collection).document()
        ref.set(payload)
        return ref.id

    return await _run(f"add {collection}", _add)


async def update_doc(collection: str, doc_id: str, data: dict[str, Any]) -> None:
    payload = {k: v for k, v in data.items() if k != "id"}

    def _update() -> None:
        _db().collection(collection).document(doc_id).set(payload, merge=True)

    await _run(f"update {collection}", _update)


async def query_docs(
    collection: str, filters: list[tuple[str, str, Any]] | None = None
) -> list[dict[str, Any]]:
    def _query() -> list[dict[str, Any]]:
        ref: Any = _db().collection(collection)
        for field, op, value in filters or []:
            ref = ref.where(field, op, value)
        out: list[dict[str, Any]] = []
        for snap in ref.stream():
            data = snap.to_dict() or {}
            data["id"] = snap.id
            out.append(data)
        return out

    return await _run(f"query {collection}", _query)


# ── content_items + answer_keys ──────────────────────────────────────────────


async def get_item_or_404(item_id: str) -> dict[str, Any]:
    item = await get_doc("content_items", item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy nội dung: {item_id}",
        )
    return item


async def create_item_with_answer_key(
    item: dict[str, Any], answer_key: Optional[dict[str, Any]]
) -> str:
    """Ghi item + đáp án TÁCH RIÊNG ngay lúc ghi (bất biến P1).

    ``item['payload']`` không được chứa field đáp án — assert phòng thủ trước
    khi chạm Firestore.
    """
    leaked = _find_answer_fields(item.get("payload", {}))
    if leaked:
        raise RuntimeError(
            f"BUG: payload item chứa field đáp án {leaked} — phải tách vào answer_keys"
        )
    item_id = await add_doc("content_items", item)
    if answer_key is not None:
        await set_doc("answer_keys", item_id, answer_key)
    return item_id


async def get_answer_key(item_id: str) -> Optional[dict[str, Any]]:
    return await get_doc("answer_keys", item_id)


def _find_answer_fields(value: Any, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if key in _ANSWER_FIELD_NAMES:
                found.append(child_path)
            found.extend(_find_answer_fields(child, child_path))
    elif isinstance(value, list):
        for i, child in enumerate(value):
            found.extend(_find_answer_fields(child, f"{path}[{i}]"))
    return found


def strip_answer_fields(value: Any) -> Any:
    """Loại đệ quy mọi field 'giống đáp án' — phòng thủ khi trả cho student/teacher."""
    if isinstance(value, dict):
        return {
            k: strip_answer_fields(v)
            for k, v in value.items()
            if k not in _STUDENT_STRIP_FIELDS
        }
    if isinstance(value, list):
        return [strip_answer_fields(v) for v in value]
    return value


# ── Điểm đã chấm (bằng chứng cho bậc thang) ──────────────────────────────────

async def ghi_diem_cham(
    *, student_uid: str, item_id: str, lesson_id: str, score_pct: int
) -> None:
    """Lưu điểm server vừa chấm vào ``ladder_scores``.

    Collection RIÊNG, không dùng chung `attempts`: `attempts` là bản ghi BÀI LÀM
    đầy đủ do `/learn/quiz/submit` ghi (kèm answers, kind, event). Nhét thêm bản
    ghi hình dạng khác vào đó làm hỏng ngữ nghĩa của nó và sinh hai doc cho cùng
    một lần nộp. Ở đây chỉ cần đúng một thứ: điểm cao nhất mỗi item.

    Khoá tất định ``{uid}__{item_id}``: mỗi item giữ đúng một bản ghi, và chỉ
    nâng lên khi em làm tốt hơn. Client không ghi được vào đây (rules DENY), nên
    không khai khống được.

    Lỗi ghi KHÔNG được làm hỏng việc chấm: em vừa làm xong bài, trả về điểm mới
    là việc chính. Mất một bản ghi thì bậc thang chậm cập nhật, không đáng để
    ném lỗi vào mặt học sinh.
    """
    import asyncio
    import logging
    from datetime import datetime, timezone

    log = logging.getLogger(__name__)

    def _lam() -> None:
        from backend.shared.firestore_client import get_db

        db = get_db()
        ref = db.collection("ladder_scores").document(f"{student_uid}__{item_id}")
        cu = ref.get()
        cao_nhat = int((cu.to_dict() or {}).get("score_pct", 0)) if cu.exists else 0
        if score_pct <= cao_nhat and cu.exists:
            return
        ref.set({
            "student_uid": student_uid,
            "item_id": item_id,
            "lesson_id": lesson_id,
            "score_pct": score_pct,
            "at": datetime.now(timezone.utc).isoformat(),
        })

    try:
        await asyncio.to_thread(_lam)
    except Exception as exc:  # noqa: BLE001
        log.warning("Không ghi được điểm chấm (%s/%s): %s", student_uid, item_id, exc)
