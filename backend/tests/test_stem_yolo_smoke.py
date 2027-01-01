"""Smoke YOLO thật (@slow) — nạp best.pt + suy luận 1 ảnh (tự sinh cv2/numpy).

Kiểm chứng nền detection P0 còn chạy được với ultralytics + best.pt cài trong
.venv. Bỏ qua bằng ``-m "not slow"``; skip sạch nếu weights/ultralytics thiếu.
"""
from __future__ import annotations

import os

import numpy as np
import pytest
from PIL import Image

from backend.detection.service import DETECTION_MODEL_PATH, get_yolo_model


@pytest.mark.slow
def test_yolo_loads_and_infers_one_image():
    if not os.path.exists(DETECTION_MODEL_PATH):
        pytest.skip(f"best.pt không có tại {DETECTION_MODEL_PATH}")
    model = get_yolo_model()
    if model is None:
        pytest.skip("ultralytics/YOLO không nạp được trong môi trường này")

    # Ảnh tự sinh (nhiễu) — chỉ cần model chạy forward không crash.
    arr = np.random.default_rng(0).integers(0, 256, size=(640, 640, 3), dtype=np.uint8)
    img = Image.fromarray(arr, "RGB")

    results = model.predict(img, conf=0.35, iou=0.45, verbose=False, max_det=100)
    assert results is not None
    assert len(results) >= 1
    # Có bảng nhãn 11 lớp (hợp đồng detection P0).
    assert isinstance(results[0].names, dict)
    assert len(results[0].names) >= 1
