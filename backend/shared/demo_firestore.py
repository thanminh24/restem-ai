"""In-memory Firestore stand-in for local DEMO_MODE (no cloud credentials).

Implements the subset of the Admin SDK surface used by this backend:
  db.collection(name).document(id).set/get
  db.collection(name).document().set  (auto-id)
  db.collection(name).where(...).limit(n).stream()
  db.collection(name).stream()
"""
from __future__ import annotations

import copy
import json
import threading
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional


_REPO_ROOT = Path(__file__).resolve().parents[2]

# Ưu tiên `db/seed/`: đó là nơi mọi seed khác đã nằm, và là thư mục image backend
# thật sự copy vào (backend/Dockerfile chỉ lấy `backend/` + `db/`). Để ở
# `frontend/demo/` thì container backend không thấy file — demo bật lên là kho
# rỗng, trang khoá học trắng, mà không có lỗi nào báo ra.
# Vẫn dò đường cũ để bản checkout nào còn file ở đó không gãy.
_DEMO_DATA_CANDIDATES = (
    _REPO_ROOT / "db" / "seed" / "demo-data.json",
    _REPO_ROOT / "frontend" / "demo" / "demo-data.json",
)


class _DocSnapshot:
    def __init__(self, doc_id: str, data: Optional[dict[str, Any]]):
        self.id = doc_id
        self._data = data

    @property
    def exists(self) -> bool:
        return self._data is not None

    def to_dict(self) -> Optional[dict[str, Any]]:
        return copy.deepcopy(self._data) if self._data is not None else None


class _DocumentRef:
    def __init__(self, store: "DemoFirestore", collection: str, doc_id: Optional[str] = None):
        self._store = store
        self._collection = collection
        self.id = doc_id or f"auto_{uuid.uuid4().hex[:12]}"

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        self._store._set(self._collection, self.id, data, merge=merge)

    def get(self, transaction: Any = None) -> _DocSnapshot:
        # Nhận `transaction=` để khớp chữ ký Firestore thật: code gọi
        # `ref.get(transaction=tx)` chạy chung cho cả hai bản. Kho demo
        # in-memory + có lock nên đọc trong hay ngoài giao dịch là như nhau.
        return _DocSnapshot(self.id, self._store._get(self._collection, self.id))

    def update(self, data: dict[str, Any]) -> None:
        self._store._set(self._collection, self.id, data, merge=True)

    def delete(self) -> None:
        self._store._delete(self._collection, self.id)

    def collection(self, name: str) -> "_CollectionRef":
        """Subcollection, lưu phẳng dưới khoá "cha/{id}/tên".

        Firestore thật có cây thật; ở đây gộp đường dẫn vào tên bucket là đủ để
        `classes/{id}/members` hoạt động, và cho phép collection_group quét theo
        hậu tố. Không có nó thì router lớp học chết ngay ở chế độ demo.
        """
        return _CollectionRef(self._store, f"{self._collection}/{self.id}/{name}")


class _DemoTransaction:
    """Đủ bề mặt cho `tx.set(ref, data)` / `ref.get(transaction=tx)`."""

    def __init__(self, store: "DemoFirestore"):
        self._store = store

    def set(self, ref: "_DocumentRef", data: dict[str, Any], merge: bool = False) -> None:
        ref.set(data, merge=merge)

    def update(self, ref: "_DocumentRef", data: dict[str, Any]) -> None:
        ref.update(data)

    def delete(self, ref: "_DocumentRef") -> None:
        ref.delete()


class _Query:
    def __init__(self, store: "DemoFirestore", collection: str, collection_group: bool = False):
        self._store = store
        self._collection = collection
        self._collection_group = collection_group
        self._filters: list[tuple[str, str, Any]] = []
        self._limit: Optional[int] = None

    def where(self, field: str, op: str, value: Any) -> "_Query":
        self._filters.append((field, op, value))
        return self

    def limit(self, n: int) -> "_Query":
        self._limit = n
        return self

    def stream(self) -> Iterable[_DocSnapshot]:
        if self._collection_group:
            rows = list(self._store._iter_group(self._collection))
        else:
            rows = list(self._store._iter(self._collection))
        for field, op, value in self._filters:
            if op != "==":
                raise NotImplementedError(f"DemoFirestore only supports == filters, got {op}")
            rows = [(i, d) for i, d in rows if d.get(field) == value]
        if self._limit is not None:
            rows = rows[: self._limit]
        for doc_id, data in rows:
            yield _DocSnapshot(doc_id, data)


class _CollectionRef:
    def __init__(self, store: "DemoFirestore", name: str):
        self._store = store
        self._name = name

    def document(self, doc_id: Optional[str] = None) -> _DocumentRef:
        return _DocumentRef(self._store, self._name, doc_id)

    def where(self, field: str, op: str, value: Any) -> _Query:
        return _Query(self._store, self._name).where(field, op, value)

    def limit(self, n: int) -> _Query:
        return _Query(self._store, self._name).limit(n)

    def stream(self) -> Iterable[_DocSnapshot]:
        return _Query(self._store, self._name).stream()

    def add(self, data: dict[str, Any]) -> tuple[Any, _DocumentRef]:
        ref = self.document()
        ref.set(data)
        return None, ref


class DemoFirestore:
    """Thread-safe in-memory document store seeded from demo-data.json."""

    def __init__(self, seed: Optional[dict[str, Any]] = None):
        self._lock = threading.RLock()
        self._data: dict[str, dict[str, dict[str, Any]]] = {}
        payload = seed if seed is not None else self._load_seed()
        self._ingest(payload)

    @staticmethod
    def _load_seed() -> dict[str, Any]:
        for path in _DEMO_DATA_CANDIDATES:
            if path.is_file():
                return json.loads(path.read_text(encoding="utf-8"))
        return {}

    def _ingest(self, seed: dict[str, Any]) -> None:
        mapping = {
            "users": ("users", "uid"),
            "projects": ("projects", "id"),
            "posts": ("posts", "id"),
            "curricula": ("curricula", "id"),
            "lectures": ("lectures", "id"),
            "progress": ("progress", "id"),
        }
        for key, (coll, id_field) in mapping.items():
            for row in seed.get(key, []) or []:
                doc = copy.deepcopy(row)
                doc_id = str(doc.pop(id_field, None) or doc.get("uid") or uuid.uuid4().hex[:12])
                if id_field != "id" and id_field in row:
                    doc[id_field] = row[id_field]
                elif "id" in row:
                    doc["id"] = row["id"]
                self._data.setdefault(coll, {})[doc_id] = doc

        # Collection còn lại nạp thẳng theo dạng {doc_id: {...}} — nhờ vậy giáo
        # trình đã di trú (courses/lessons/content_items/answer_keys) chạy được
        # ở chế độ demo mà không phải thêm một nhánh mapping cho mỗi collection
        # mới. Không có nó thì demo bật lên là trang khoá học trống trơn.
        for key, rows in (seed.get("collections") or {}).items():
            if not isinstance(rows, dict):
                continue
            bucket = self._data.setdefault(key, {})
            for doc_id, doc in rows.items():
                bucket[str(doc_id)] = copy.deepcopy(doc)

    def collection(self, name: str) -> _CollectionRef:
        return _CollectionRef(self, name)

    def collection_group(self, name: str) -> "_Query":
        """Truy vấn xuyên mọi subcollection cùng tên.

        Bản demo lưu subcollection dưới khoá "cha/{id}/tên" (xem _CollectionRef
        của _DocumentRef), nên gom mọi bucket có hậu tố khớp là đủ.
        """
        return _Query(self, name, collection_group=True)

    def transaction(self) -> "_DemoTransaction":
        """Giao dịch giả — kho này in-memory và đã có lock, nên đủ dùng ở demo."""
        return _DemoTransaction(self)

    def _set(self, collection: str, doc_id: str, data: dict[str, Any], merge: bool = False) -> None:
        with self._lock:
            bucket = self._data.setdefault(collection, {})
            if merge and doc_id in bucket:
                bucket[doc_id] = {**bucket[doc_id], **copy.deepcopy(data)}
            else:
                bucket[doc_id] = copy.deepcopy(data)

    def _get(self, collection: str, doc_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            row = self._data.get(collection, {}).get(doc_id)
            return copy.deepcopy(row) if row is not None else None

    def _delete(self, collection: str, doc_id: str) -> None:
        with self._lock:
            self._data.get(collection, {}).pop(doc_id, None)

    def _iter(self, collection: str) -> list[tuple[str, dict[str, Any]]]:
        with self._lock:
            return [(i, copy.deepcopy(d)) for i, d in self._data.get(collection, {}).items()]

    def _iter_group(self, name: str) -> list[tuple[str, dict[str, Any]]]:
        """Mọi doc trong subcollection tên `name`, ở bất kỳ document cha nào."""
        with self._lock:
            ra: list[tuple[str, dict[str, Any]]] = []
            for bucket_name, bucket in self._data.items():
                if bucket_name == name or bucket_name.rsplit("/", 1)[-1] == name:
                    ra.extend((i, copy.deepcopy(d)) for i, d in bucket.items())
            return ra


_demo_db: Optional[DemoFirestore] = None


def get_demo_db() -> DemoFirestore:
    global _demo_db
    if _demo_db is None:
        _demo_db = DemoFirestore()
    return _demo_db
