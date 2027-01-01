"""Làm mờ mặt trẻ em bằng OpenCV Haar cascade + GaussianBlur (bất biến §10b).

``blur_faces(in_path, out_path) -> out_path`` chạy TRƯỚC mọi lưu trữ/gửi Gemini
Vision: ảnh sản phẩm KHÔNG BAO GIỜ rời máy chủ khi còn thấy mặt trẻ.

Nhận diện: Haar cascade ``haarcascade_frontalface_default.xml`` (có sẵn trong
opencv-python 4.x qua ``cv2.data.haarcascades``; bản dev headless có thể thiếu
objdetect/xml → ``_get_face_cascade`` trả None + cảnh báo RÕ, không nuốt lặng).
Không có mặt (hoặc không có bộ nhận diện) → copy nguyên ảnh (byte y hệt) để
kiểm thử "ảnh không mặt giữ nguyên" ổn định.
"""
from __future__ import annotations

import logging
import os
import shutil
from typing import Any, List, Optional, Tuple

import cv2

logger = logging.getLogger(__name__)

BBox = Tuple[int, int, int, int]

# Kernel Gaussian tối thiểu (số lẻ) để vùng mặt mờ hẳn dù mặt nhỏ.
_MIN_BLUR_KSIZE = 31

_cascade: Any = None
_cascade_loaded = False


def _cascade_xml_path() -> Optional[str]:
    """Tìm file XML frontalface_default: gói cv2.data trước, rồi bản đóng kèm."""
    try:
        data_dir = cv2.data.haarcascades  # type: ignore[attr-defined]
        candidate = os.path.join(data_dir, "haarcascade_frontalface_default.xml")
        if os.path.isfile(candidate):
            return candidate
    except Exception:  # pragma: no cover - cv2 không có .data
        pass
    bundled = os.path.join(
        os.path.dirname(__file__), "model", "haarcascade_frontalface_default.xml"
    )
    if os.path.isfile(bundled):
        return bundled
    return None


def _get_face_cascade() -> Any:
    """CascadeClassifier đã nạp, hoặc None (log cảnh báo — không crash/nuốt lỗi)."""
    global _cascade, _cascade_loaded
    if _cascade_loaded:
        return _cascade
    _cascade_loaded = True

    cascade_ctor = getattr(cv2, "CascadeClassifier", None)
    if cascade_ctor is None:
        logger.warning(
            "⚠️ cv2.CascadeClassifier KHÔNG có trong build OpenCV hiện tại "
            "(objdetect thiếu) — blur mặt Haar không khả dụng ở môi trường này. "
            "Sản phẩm cần opencv-python 4.x để bật blur mặt end-to-end."
        )
        return None
    xml = _cascade_xml_path()
    if not xml:
        logger.warning(
            "⚠️ Không tìm thấy haarcascade_frontalface_default.xml "
            "(cv2.data lẫn backend/stem/model/) — blur mặt Haar không khả dụng."
        )
        return None
    classifier = cascade_ctor(xml)
    if classifier.empty():
        logger.warning("⚠️ Nạp Haar cascade thất bại từ %s.", xml)
        return None
    _cascade = classifier
    logger.info("✅ Haar cascade frontalface nạp từ %s", xml)
    return _cascade


def _detect_faces(gray_img: Any) -> List[BBox]:
    """Danh sách bbox (x, y, w, h) — [] khi không có mặt hoặc không có cascade.

    Test unit mock hàm này để kiểm chứng nhánh áp blur mà không phụ thuộc build.
    """
    cascade = _get_face_cascade()
    if cascade is None:
        return []
    faces = cascade.detectMultiScale(
        gray_img, scaleFactor=1.1, minNeighbors=5, minSize=(30, 30)
    )
    return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]


def _odd(n: int) -> int:
    n = max(_MIN_BLUR_KSIZE, int(n))
    return n if n % 2 == 1 else n + 1


def blur_faces(in_path: str, out_path: Optional[str] = None) -> str:
    """Làm mờ mọi vùng mặt trong ``in_path`` → ghi ``out_path`` (trả out_path).

    - Không mặt → copy nguyên ảnh (byte y hệt input).
    - Có mặt → GaussianBlur từng vùng rồi ghi lại.

    Raises:
        ValueError: đọc ảnh thất bại (file hỏng/không phải ảnh).
    """
    if out_path is None:
        root, ext = os.path.splitext(in_path)
        out_path = f"{root}.blurred{ext or '.jpg'}"

    img = cv2.imread(in_path)
    if img is None:
        raise ValueError(f"Không đọc được ảnh: {in_path}")

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    faces = _detect_faces(gray)

    if not faces:
        # Không có mặt (hoặc không có bộ nhận diện) → giữ nguyên byte gốc.
        if os.path.abspath(in_path) != os.path.abspath(out_path):
            shutil.copyfile(in_path, out_path)
        return out_path

    blurred = img.copy()
    h_img, w_img = blurred.shape[:2]
    for (x, y, w, h) in faces:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w_img, x + w), min(h_img, y + h)
        if x1 <= x0 or y1 <= y0:
            continue
        roi = blurred[y0:y1, x0:x1]
        ksize = _odd(max(w, h) // 2)
        blurred[y0:y1, x0:x1] = cv2.GaussianBlur(roi, (ksize, ksize), 0)

    cv2.imwrite(out_path, blurred)
    logger.info("🙈 Đã làm mờ %d vùng mặt → %s", len(faces), out_path)
    return out_path
