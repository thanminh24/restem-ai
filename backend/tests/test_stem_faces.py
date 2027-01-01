"""TDD blur_faces — ảnh không mặt giữ nguyên; mock bbox → vùng đó đổi pixel.

Không phụ thuộc việc build OpenCV hiện tại có Haar cascade hay không: nhánh
"không mặt" copy nguyên byte, nhánh "có mặt" test bằng cách mock _detect_faces
trả bbox (đúng yêu cầu spec "mock detectMultiScale trả bbox").
"""
from __future__ import annotations

import cv2
import numpy as np

from backend.stem import faces


def _write_noise_png(path, seed=0, size=120):
    rng = np.random.default_rng(seed)
    img = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    cv2.imwrite(str(path), img)
    return img


def test_no_face_image_kept_byte_identical(tmp_path):
    in_path = tmp_path / "no_face.png"
    _write_noise_png(in_path, seed=1)
    out_path = tmp_path / "out.png"

    result = faces.blur_faces(str(in_path), str(out_path))

    assert result == str(out_path)
    # Không mặt (hoặc không có cascade) → copy nguyên byte gốc.
    assert in_path.read_bytes() == out_path.read_bytes()


def test_mocked_face_bbox_blurs_that_region(tmp_path, monkeypatch):
    in_path = tmp_path / "face.png"
    original = _write_noise_png(in_path, seed=2, size=120)
    out_path = tmp_path / "blurred.png"

    bbox = (20, 20, 60, 60)  # (x, y, w, h)
    monkeypatch.setattr(faces, "_detect_faces", lambda gray: [bbox])

    faces.blur_faces(str(in_path), str(out_path))

    out = cv2.imread(str(out_path))
    x, y, w, h = bbox
    before = original[y:y + h, x:x + w]
    after = out[y:y + h, x:x + w]
    # Vùng mặt PHẢI đổi pixel sau blur (ảnh nhiễu → blur làm nhòe rõ rệt).
    assert not np.array_equal(before, after)
    # Vùng ngoài bbox gần như giữ nguyên (blur chỉ áp lên ROI mặt).
    corner_before = original[100:120, 100:120]
    corner_after = out[100:120, 100:120]
    assert np.array_equal(corner_before, corner_after)


def test_invalid_image_raises_value_error(tmp_path):
    bad = tmp_path / "not_an_image.png"
    bad.write_bytes(b"this is not an image")
    out = tmp_path / "out.png"
    try:
        faces.blur_faces(str(bad), str(out))
        assert False, "phải nổ ValueError với file không phải ảnh"
    except ValueError:
        pass
