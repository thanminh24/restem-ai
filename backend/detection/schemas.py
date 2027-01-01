"""Pydantic models for the detection domain — matches API_CONTRACT.md POST /detect."""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class Detection(BaseModel):
    """Single YOLO bounding-box detection."""

    label: str = Field(..., description="Canonical material key, e.g. 'plastic_bottle'")
    label_vi: str = Field(..., description="Vietnamese display name")
    confidence: float = Field(..., ge=0.0, le=1.0)
    bbox: List[float] = Field(
        ...,
        description="[x_min, y_min, x_max, y_max] in pixel coordinates",
        min_length=4,
        max_length=4,
    )


class GeminiLabel(BaseModel):
    """A single item returned by the Gemini vision scan."""

    key: str = Field(..., description="Canonical material key")
    name_vi: str = Field(..., description="Vietnamese display name")


class MaterialItem(BaseModel):
    """Một dòng vật liệu ĐÃ GỘP — thứ giao diện thực sự hiển thị.

    `detections` là hộp YOLO thô (có thể nhiều hộp cùng một loại), còn đây là
    danh sách đã gộp theo loại kèm SỐ LƯỢNG — đúng thứ bảng vật liệu ở
    frontend/detect và ô "Vật liệu" ở trang soạn giáo án cần.

    Giữ nguyên tên field của HF Space (`name`/`label`/`quantity`/
    `manual_input_required`) để frontend không phải map hai kiểu khác nhau tuỳ
    theo DETECTION_BACKEND là local hay hosted.
    """

    name: str = Field(..., description="Canonical material key, e.g. 'plastic_bottle'")
    label: str = Field(..., description="Vietnamese display name")
    quantity: int = Field(0, ge=0, description="0 khi không đếm tự động được")
    manual_input_required: bool = Field(
        False, description="True → giáo viên/học sinh phải tự nhập số lượng"
    )
    note: str = Field("", description="Vì sao có dòng này (YOLO / Gemini / cần kiểm tra)")


class DetectResponse(BaseModel):
    """Response shape for POST /api/v1/detect (API_CONTRACT.md)."""

    is_safe: bool
    safety_reason: str
    items: List[MaterialItem] = Field(
        default_factory=list,
        description="Vật liệu đã gộp + số lượng — nguồn chính cho giao diện",
    )
    detections: List[Detection]
    gemini_labels: List[GeminiLabel]
    annotated_image_base64: Optional[str] = None
