"""Mọi truy vấn collection_group phải có index khai báo sẵn.

VÌ SAO CÓ FILE NÀY:
Firestore emulator KHÔNG đòi composite index — nó chạy tuốt. Firestore thật thì
ném FAILED_PRECONDITION. Nghĩa là một truy vấn thiếu index sẽ xanh hết mọi test
ở đây rồi chết đúng lúc lên production: "test xanh, tính năng chết", đúng kiểu
lỗi đã lọt một lần trong đợt rewire này.

Test này đọc mã nguồn backend, tìm mọi `collection_group("x")` và đòi
`db/firestore.indexes.json` phải có mục COLLECTION_GROUP tương ứng. Nó không
chứng minh index ĐÚNG field, nhưng chặn được ca tệ nhất: quên hẳn.
"""
from __future__ import annotations

import json
import os
import re

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(BACKEND)
INDEXES_FILE = os.path.join(REPO, "db", "firestore.indexes.json")

_COLLECTION_GROUP_RE = re.compile(r"""collection_group\(\s*["']([a-zA-Z_]+)["']""")


def _py_files() -> list[str]:
    ra = []
    for goc, thu_muc, files in os.walk(BACKEND):
        thu_muc[:] = [d for d in thu_muc if d not in {"__pycache__", "tests"}]
        ra.extend(os.path.join(goc, f) for f in files if f.endswith(".py"))
    return ra


def _truy_van_collection_group() -> dict[str, list[str]]:
    """{tên collection: [file dùng nó]}"""
    ra: dict[str, list[str]] = {}
    for path in _py_files():
        with open(path, encoding="utf-8") as f:
            for ten in _COLLECTION_GROUP_RE.findall(f.read()):
                ra.setdefault(ten, []).append(os.path.relpath(path, REPO))
    return ra


def _index_da_khai_bao() -> set[str]:
    with open(INDEXES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    return {
        i["collectionGroup"]
        for i in data.get("indexes", [])
        if i.get("queryScope") == "COLLECTION_GROUP"
    }


def test_moi_collection_group_deu_co_index():
    truy_van = _truy_van_collection_group()
    da_khai = _index_da_khai_bao()
    thieu = {ten: files for ten, files in truy_van.items() if ten not in da_khai}
    assert not thieu, (
        "Truy vấn collection_group thiếu index COLLECTION_GROUP trong "
        f"db/firestore.indexes.json: {thieu}. Emulator chạy được nhưng Firestore "
        "thật sẽ ném FAILED_PRECONDITION."
    )


def test_file_index_hop_le():
    with open(INDEXES_FILE, encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data.get("indexes"), list) and data["indexes"]
    for i in data["indexes"]:
        assert i.get("collectionGroup"), f"index thiếu collectionGroup: {i}"
        assert i.get("queryScope") in {"COLLECTION", "COLLECTION_GROUP"}, i
        assert i.get("fields"), f"index không có field nào: {i}"


def test_test_nay_khong_vo_dung():
    """Chốt lại là bộ dò thật sự tìm thấy thứ gì đó.

    Nếu regex hỏng (đổi cách gọi, đổi tên hàm), `truy_van` rỗng và test trên sẽ
    xanh một cách vô nghĩa. Ở đây khẳng định có ít nhất một truy vấn được nhận
    diện — hiện là `members` trong backend/classes/service.py.
    """
    truy_van = _truy_van_collection_group()
    assert truy_van, "không dò thấy collection_group nào — regex có thể đã hỏng"
    assert "members" in truy_van
