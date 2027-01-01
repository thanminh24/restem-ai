"""Detection domain router — POST /api/v1/detect.

Accepts a multipart image upload, runs the detection pipeline (local YOLO +
Gemini cross-check by default, or proxied to hosted backend), and returns the
contracted response shape from API_CONTRACT.md.

Backend selection: DETECTION_BACKEND env var ("local" | "hosted").
Model path: DETECTION_MODEL_PATH env var (defaults to backend/detection/model/best.pt).
"""
from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from backend.detection.schemas import DetectResponse
from backend.detection.service import run_detection
from backend.shared.auth import CurrentUser, get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/detect", tags=["detection"])

_ALLOWED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}


@router.post("", response_model=DetectResponse, summary="Detect recyclable materials in an image")
async def detect(
    file: UploadFile = File(..., description="JPEG or PNG image to analyse"),
    run_safety_check: bool = Form(True, description="Run Gemini safety gate (default true)"),
    user: CurrentUser = Depends(get_current_user),
) -> DetectResponse:
    """POST /api/v1/detect — yêu cầu đăng nhập (mọi vai).

    Accepts a JPEG / PNG image and returns:
    - Safety verdict (is_safe, safety_reason)
    - YOLO bounding-box detections (label, label_vi, confidence, bbox)
    - Gemini material labels (key, name_vi)
    - Annotated image encoded as a base64 JPEG data-URL
    """
    if file.content_type not in _ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{file.content_type}'. Expected JPEG or PNG.",
        )

    try:
        image_bytes = await file.read()
    except Exception as exc:
        logger.error(f"Failed to read uploaded file: {exc}")
        raise HTTPException(status_code=400, detail="Could not read uploaded file")

    try:
        result = await run_detection(
            image_bytes=image_bytes,
            filename=file.filename or "upload.jpg",
            content_type=file.content_type or "image/jpeg",
            run_safety_check=run_safety_check,
        )
        return result

    except ValueError as exc:
        # Image validation error (too small, invalid format, etc.)
        raise HTTPException(status_code=400, detail=str(exc))

    except RuntimeError as exc:
        # Model not loaded or pipeline failure
        logger.error(f"Detection runtime error: {exc}")
        raise HTTPException(status_code=503, detail=str(exc))

    except httpx.HTTPStatusError as exc:
        # Hosted backend returned a non-2xx status
        logger.error(f"Hosted backend error: {exc.response.status_code} — {exc.response.text[:200]}")
        raise HTTPException(
            status_code=502,
            detail=f"Hosted detection backend returned {exc.response.status_code}",
        )

    except httpx.RequestError as exc:
        logger.error(f"Hosted backend connection error: {exc}")
        raise HTTPException(status_code=503, detail="Hosted detection backend unreachable")

    except Exception as exc:
        logger.exception(f"Unexpected detection error: {exc}")
        raise HTTPException(status_code=500, detail="Internal server error during detection")
