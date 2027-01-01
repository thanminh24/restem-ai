"""Detection service — YOLO local inference + Gemini cross-check + safety gate.

Supports two backends selected at startup via the DETECTION_BACKEND env var:
  - "local"  : runs `best.pt` in-process via ultralytics YOLO (default)
  - "hosted" : proxies to an external Hugging Face Space (DETECTION_HOSTED_URL)

Heavy ultralytics imports are deferred to load time (not import time) so the
application boots cleanly even when the ultralytics package is absent or the
model file is missing — routes return 503 in that case rather than crashing.

Ported from the earlier detection server with the following
structural changes:
  - Retry / circuit-breaker code removed; delegated to shared/gemini_client.py.
  - Safety check delegated to GeminiClient.check_safety().
  - YOLO import deferred to _load_yolo_model() to allow lazy loading.
  - All global state encapsulated in module-level singletons loaded once.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
from PIL import Image, ImageDraw

from backend.detection.schemas import Detection, DetectResponse, GeminiLabel, MaterialItem
from backend.shared.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Label mappings (ported verbatim from app.py L80-122)
# ---------------------------------------------------------------------------

VALID_LABELS: List[str] = [
    "aluminum_can",
    "aluminum_caps",
    "cardboard",
    "combined_plastic",
    "foil",
    "milk_bottle",
    "paper_bag",
    "paper_cups",
    "plastic_bag",
    "plastic_bottle",
    "plastic_cup",
]

LABEL_MAP_VI: Dict[str, str] = {
    "plastic_bottle": "Chai nhựa",
    "aluminum_can": "Lon nhôm",
    "cardboard": "Bìa carton",
    "plastic_bag": "Túi nilon",
    "aluminum_caps": "Nắp chai kim loại",
    "plastic_cup": "Cốc nhựa",
    "paper_cups": "Cốc giấy",
    "paper_bag": "Túi giấy",
    "milk_bottle": "Hộp sữa/nước",
    "combined_plastic": "Bao bì nhựa",
    "foil": "Giấy bạc",
}

YOLO_NAME_TO_KEY: Dict[str, str] = {
    "Aluminum can": "aluminum_can",
    "Aluminum caps": "aluminum_caps",
    "Cardboard": "cardboard",
    "Combined plastic": "combined_plastic",
    "Foil": "foil",
    "Milk bottle": "milk_bottle",
    "Paper bag": "paper_bag",
    "Paper cups": "paper_cups",
    "Plastic bag": "plastic_bag",
    "Plastic bottle": "plastic_bottle",
    "Plastic cup": "plastic_cup",
}

# ---------------------------------------------------------------------------
# Detection thresholds — override via env vars
# ---------------------------------------------------------------------------

PRED_CONF: float = float(os.getenv("PRED_CONF", "0.35"))
PRED_IOU: float = float(os.getenv("PRED_IOU", "0.45"))
MAX_IMAGE_SIDE: int = int(os.getenv("MAX_IMAGE_SIDE", "2048"))
MIN_IMAGE_SIDE: int = int(os.getenv("MIN_IMAGE_SIDE", "100"))

# ---------------------------------------------------------------------------
# Model path — configurable; defaults to sibling model/ folder
# ---------------------------------------------------------------------------

_DEFAULT_MODEL_PATH = str(
    Path(__file__).parent / "model" / "best.pt"
)
DETECTION_MODEL_PATH: str = os.getenv("DETECTION_MODEL_PATH", _DEFAULT_MODEL_PATH)

# ---------------------------------------------------------------------------
# Lazy YOLO loader — called once; returns None on failure (no crash)
# ---------------------------------------------------------------------------

_yolo_model: Any = None  # ultralytics.YOLO or None
_yolo_loaded: bool = False  # True once _load_yolo_model() has been called


def _load_yolo_model() -> Optional[Any]:
    """Import ultralytics and load the YOLO weights lazily.

    Returns the loaded model, or None if:
      - ultralytics is not installed
      - the weights file does not exist at DETECTION_MODEL_PATH
      - any other loading error occurs
    """
    global _yolo_model, _yolo_loaded

    if _yolo_loaded:
        return _yolo_model

    _yolo_loaded = True  # mark even on failure so we don't retry every request

    if not os.path.exists(DETECTION_MODEL_PATH):
        logger.error(
            f"❌ YOLO weights not found at {DETECTION_MODEL_PATH}. "
            "Set DETECTION_MODEL_PATH env var or place best.pt in backend/detection/model/."
        )
        return None

    try:
        from ultralytics import YOLO  # type: ignore[import]

        model = YOLO(DETECTION_MODEL_PATH)
        logger.info(f"✅ YOLO model loaded from {DETECTION_MODEL_PATH}")
        logger.info(f"📊 Model classes: {model.names}")
        _yolo_model = model
        return _yolo_model

    except ImportError:
        logger.error(
            "❌ ultralytics is not installed — local YOLO detection unavailable. "
            "Run: pip install ultralytics"
        )
        return None
    except Exception as exc:
        logger.error(f"❌ YOLO load error: {exc}")
        return None


def get_yolo_model() -> Optional[Any]:
    """Public accessor; triggers lazy load on first call."""
    return _load_yolo_model()


# ---------------------------------------------------------------------------
# Image utilities (ported from app.py L158-188)
# ---------------------------------------------------------------------------

def optimize_image(content: bytes) -> Tuple[Optional[Image.Image], Optional[str]]:
    """Validate and resize a raw image bytes payload.

    Returns (image, error_message). On success error_message is None.
    """
    try:
        img = Image.open(io.BytesIO(content)).convert("RGB")
        width, height = img.size

        if width < MIN_IMAGE_SIDE and height < MIN_IMAGE_SIDE:
            return None, (
                f"Image too small. At least one dimension must be >= {MIN_IMAGE_SIDE}px"
            )

        if width > MAX_IMAGE_SIDE * 2 or height > MAX_IMAGE_SIDE * 2:
            return None, (
                f"Image too large. Maximum size: {MAX_IMAGE_SIDE * 2}x{MAX_IMAGE_SIDE * 2}px"
            )

        if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE:
            img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)

        return img, None

    except Exception as exc:
        return None, f"Invalid image file: {exc}"


def pil_to_base64(img: Image.Image) -> str:
    """Encode a PIL image as a base64 JPEG data-URL."""
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------------------
# Label normalisation helpers (ported from app.py L190-215)
# ---------------------------------------------------------------------------

def _normalize_key(text: str) -> str:
    text = text.lower().strip()
    text = text.replace(" ", "_").replace("-", "_")
    return re.sub(r"[^a-z0-9_]", "", text)


def _fuzzy_match_label(raw_label: str) -> Optional[str]:
    norm = _normalize_key(raw_label)

    if norm in VALID_LABELS:
        return norm

    title = raw_label.strip()
    if title in YOLO_NAME_TO_KEY:
        return YOLO_NAME_TO_KEY[title]

    for k in VALID_LABELS:
        if k in norm or norm in k:
            return k

    return None


# ---------------------------------------------------------------------------
# YOLO local inference (ported from app.py L398-444)
# ---------------------------------------------------------------------------

def _run_yolo_detection(img: Image.Image) -> Tuple[Counter, List[Dict]]:
    """Run YOLO object detection; returns (label_counts, raw_detection_dicts)."""
    yolo_counts: Counter = Counter()
    detections: List[Dict] = []

    model = get_yolo_model()
    if model is None:
        logger.warning("YOLO model not available")
        return yolo_counts, detections

    try:
        results = model.predict(
            img,
            conf=PRED_CONF,
            iou=PRED_IOU,
            agnostic_nms=True,
            verbose=False,
            max_det=100,
            half=False,
        )

        if not results:
            return yolo_counts, detections

        r = results[0]

        for box in r.boxes:
            cls_id = int(box.cls[0])
            yolo_name = r.names.get(cls_id, "unknown")
            key = YOLO_NAME_TO_KEY.get(yolo_name, "unknown")
            conf = float(box.conf[0])

            yolo_counts[key] += 1
            detections.append(
                {
                    "box": box.xyxy[0].tolist(),
                    "key": key,
                    "label_vi": LABEL_MAP_VI.get(key, key),
                    "conf": round(conf, 3),
                }
            )

        if yolo_counts:
            logger.info(f"👁️ YOLO detected: {dict(yolo_counts)}")

    except Exception as exc:
        logger.error(f"YOLO detection error: {exc}")

    return yolo_counts, detections


# ---------------------------------------------------------------------------
# Gemini vision scan (ported from app.py L315-391)
# Uses shared/gemini_client.py instead of duplicating retry logic.
# ---------------------------------------------------------------------------

async def _scan_gemini_labels(img: Image.Image) -> List[Dict]:
    """Ask Gemini to identify recyclable materials; returns normalised label dicts."""
    client = get_gemini_client()

    if not client.available:
        logger.warning("⚠️ Gemini disabled — using YOLO-only mode")
        return []

    try:
        allowed_str = ", ".join(VALID_LABELS)
        prompt = (
            f"Phân tích ảnh này và xác định TẤT CẢ các vật liệu có thể tái chế.\n\n"
            f"**Ưu tiên các vật liệu này (nếu có):** {allowed_str}\n\n"
            f"**Quan trọng:** Nếu phát hiện vật liệu tái chế KHÁC không nằm trong danh sách trên "
            f"(ví dụ: chai thủy tinh, kim loại, vải, giấy báo, hộp carton sữa, v.v.), "
            f"hãy VẪN BÁO CÁO chúng.\n\n"
            f"Trả về JSON array với format:\n"
            f'[{{"key": "plastic_bottle", "name_vi": "Chai nhựa"}}]\n\n'
            f"- 'key': tên tiếng Anh viết thường, dùng dấu gạch dưới\n"
            f"- 'name_vi': tên tiếng Việt tự nhiên, dễ hiểu\n"
            f"- Nếu không có vật liệu tái chế nào, trả về: []\n"
            f"- KHÔNG thêm text giải thích, CHỈ trả về JSON array"
        )

        response_text = await client.generate(prompt, img)

        if not response_text:
            logger.warning("Gemini scan returned no response")
            return []

        # reuse the shared _robust_json_parse via client internals —
        # importing directly since it's in the same shared package
        from backend.shared.gemini_client import _robust_json_parse

        parsed = _robust_json_parse(response_text)

        if not isinstance(parsed, list):
            logger.warning(f"Gemini returned non-list: {type(parsed)}")
            return []

        valid_results: List[Dict] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            if "key" not in item or "name_vi" not in item:
                logger.warning(f"Gemini returned invalid item format: {item}")
                continue

            raw_key = str(item["key"]).strip()
            name_vi = str(item["name_vi"]).strip()
            norm_key = _normalize_key(raw_key)
            matched = _fuzzy_match_label(norm_key)

            if matched:
                valid_results.append(
                    {
                        "key": matched,
                        "name_vi": LABEL_MAP_VI.get(matched, name_vi),
                        "is_known": True,
                    }
                )
                logger.info(f"🧠 Gemini detected (known): {matched}")
            else:
                valid_results.append(
                    {"key": norm_key, "name_vi": name_vi, "is_known": False}
                )
                logger.info(f"🧠 Gemini detected (unknown): {norm_key}")

        logger.info(f"🧠 Gemini total detected: {len(valid_results)} items")
        return valid_results

    except Exception as exc:
        logger.error(f"Gemini scan error: {exc}")
        return []


# ---------------------------------------------------------------------------
# Detection merge (ported from app.py L447-523)
# ---------------------------------------------------------------------------

def _merge_detections(
    yolo_counts: Counter,
    gemini_items: List[Dict],
    raw_detections: List[Dict],
) -> Tuple[List[Detection], List[GeminiLabel]]:
    """Merge YOLO and Gemini results into the contract response shapes.

    Returns (detections_list, gemini_labels_list).
    """
    # Build Detection list from raw YOLO boxes (always included regardless of merge)
    detections: List[Detection] = [
        Detection(
            label=d["key"],
            label_vi=d["label_vi"],
            confidence=d["conf"],
            bbox=d["box"],
        )
        for d in raw_detections
        if d["key"] != "unknown"
    ]

    # Build GeminiLabel list (what Gemini identified)
    gemini_labels: List[GeminiLabel] = [
        GeminiLabel(key=item["key"], name_vi=item["name_vi"])
        for item in gemini_items
    ]

    return detections, gemini_labels


def _build_items(yolo_counts: Counter, gemini_items: List[Dict]) -> List[MaterialItem]:
    """Gộp YOLO + Gemini thành danh sách vật liệu kèm số lượng.

    Cùng thuật toán với HF Space (`backend/detection-service/app.py`
    ``merge_detections``): Gemini lo PHÂN LOẠI, YOLO lo ĐẾM. Loại nào Gemini
    thấy mà YOLO không khoanh được thì để quantity=0 kèm
    ``manual_input_required`` để người dùng tự điền — thà nhờ đếm tay còn hơn
    bịa một con số.

    Nhân bản thuật toán ở đây là cố ý: khi chạy hosted, Space KHÔNG có Gemini
    (metadata trả `gemini_available: false`), nên phần gộp phải làm lại phía
    backend nơi có key — nếu không, hosted luôn cho ra kết quả nghèo hơn local.
    """
    items: List[MaterialItem] = []

    if not gemini_items:
        # Gemini không dùng được → YOLO một mình, vẫn đếm được.
        for key, count in yolo_counts.items():
            if key != "unknown":
                items.append(MaterialItem(
                    name=key,
                    label=LABEL_MAP_VI.get(key, key),
                    quantity=int(count),
                    manual_input_required=False,
                    note="YOLO detection",
                ))
        return items

    processed: set[str] = set()
    for item in gemini_items:
        key = item["key"]
        processed.add(key)
        yolo_qty = int(yolo_counts.get(key, 0))
        is_known = item.get("is_known", False)

        if is_known and yolo_qty > 0:
            items.append(MaterialItem(
                name=key, label=item["name_vi"], quantity=yolo_qty,
                manual_input_required=False, note="Verified by AI",
            ))
        else:
            items.append(MaterialItem(
                name=key, label=item["name_vi"], quantity=0,
                manual_input_required=True,
                note="Please count manually" if is_known
                     else "Detected by Gemini - Please count manually",
            ))

    # YOLO thấy mà Gemini bỏ sót → vẫn đưa vào, đánh dấu cần kiểm tra lại.
    for key, count in yolo_counts.items():
        if key not in processed and key != "unknown":
            items.append(MaterialItem(
                name=key, label=LABEL_MAP_VI.get(key, key), quantity=int(count),
                manual_input_required=True, note="Please verify",
            ))

    return items


# ---------------------------------------------------------------------------
# Annotated image helper (ported from app.py L525-546)
# ---------------------------------------------------------------------------

def _draw_detections(img: Image.Image, raw_detections: List[Dict]) -> Image.Image:
    draw_img = img.copy()
    draw = ImageDraw.Draw(draw_img)

    for det in raw_detections:
        box = det["box"]
        conf = det["conf"]
        label = det["label_vi"]

        draw.rectangle(box, outline="lime", width=3)
        text = f"{label} ({conf:.2f})"
        try:
            bbox = draw.textbbox((box[0], box[1] - 20), text)
            draw.rectangle(bbox, fill="lime")
            draw.text((box[0], box[1] - 20), text, fill="black")
        except Exception:
            pass

    return draw_img


# ---------------------------------------------------------------------------
# Hosted proxy (DETECTION_BACKEND=hosted)
# ---------------------------------------------------------------------------

async def _proxy_to_hosted(
    image_bytes: bytes,
    filename: str,
    content_type: str,
    run_safety_check: bool,
) -> DetectResponse:
    """Dùng HF Space CHỈ để chạy YOLO, phần Gemini làm tại backend.

    Space (`backend/detection-service/app.py` — cùng repo, nên contract dưới đây
    là đọc từ nguồn chứ không phải đoán) trả:
        {items, detections:[{box, key, label_vi, conf}], image, metadata}
    và metadata báo `gemini_available: false` — Space KHÔNG có key Gemini. Vì
    vậy `items` của Space luôn là nhánh "YOLO-only" nghèo nàn, và phần an toàn
    ở đó không thực sự chạy được.

    Nên ở đây: lấy hộp YOLO từ Space, còn kiểm tra an toàn + nhận nhãn vật liệu
    thì gọi Gemini bằng key của backend, rồi gộp lại bằng đúng `_build_items`
    mà chế độ local dùng. Kết quả: hosted và local trả về cùng một chất lượng.

    Ba lỗi của bản trước, đều đã sửa ở đây:
      1. đọc `d["label"]` trong khi Space gửi `key` → mọi nhãn thành "unknown";
      2. bỏ hẳn `items` → bảng vật liệu ở frontend rỗng;
      3. `raise_for_status()` biến 400 SAFETY_BLOCKED (một câu trả lời hợp lệ)
         thành exception, nên ảnh không an toàn báo lỗi hệ thống thay vì báo
         đúng lý do.
    """
    from backend.shared.config import settings  # local import avoids circular dep

    url = settings.detection_hosted_url
    if not url:
        raise RuntimeError("DETECTION_HOSTED_URL is not set in configuration")

    async with httpx.AsyncClient(timeout=60.0) as client:
        files = {"file": (filename, image_bytes, content_type)}
        # Space tự chạy safety bằng Gemini của nó — mà nó không có key, nên tắt
        # và để backend làm việc đó.
        params = {"run_safety_check": "false"}
        response = await client.post(url, files=files, params=params)

        # 400 + error=SAFETY_BLOCKED là KẾT QUẢ, không phải sự cố.
        if response.status_code == 400:
            body = response.json()
            if body.get("error") == "SAFETY_BLOCKED":
                return DetectResponse(
                    is_safe=False,
                    safety_reason=str(body.get("message", "Ảnh không phù hợp")),
                    items=[], detections=[], gemini_labels=[],
                    annotated_image_base64=None,
                )
        response.raise_for_status()
        data = response.json()

    raw_detections: List[Dict] = data.get("detections", []) or []

    # Ảnh cần cho cả safety check lẫn Gemini scan; Space không gửi lại ảnh gốc
    # nên decode từ bytes ta đã có.
    img, error_msg = optimize_image(image_bytes)
    if error_msg or img is None:
        raise ValueError(error_msg or "Không đọc được ảnh")

    gemini_client = get_gemini_client()
    is_safe, safety_reason = True, "Skipped"
    if run_safety_check:
        is_safe, safety_reason = await gemini_client.check_safety(img)
        if not is_safe:
            logger.warning(f"⚠️ Safety check failed (hosted): {safety_reason}")
            return DetectResponse(
                is_safe=False, safety_reason=safety_reason,
                items=[], detections=[], gemini_labels=[],
                annotated_image_base64=None,
            )

    gemini_items = await _scan_gemini_labels(img)

    # Đếm theo `key` — tên field của Space, KHÔNG phải `label`.
    yolo_counts: Counter = Counter(
        d["key"] for d in raw_detections if d.get("key") and d["key"] != "unknown"
    )
    detections = [
        Detection(
            label=d.get("key", "unknown"),
            label_vi=d.get("label_vi", d.get("key", "unknown")),
            confidence=float(d.get("conf", d.get("confidence", 0.0))),
            bbox=d.get("box", d.get("bbox", [0, 0, 0, 0])),
        )
        for d in raw_detections
        if d.get("key") != "unknown"
    ]
    gemini_labels = [
        GeminiLabel(key=g["key"], name_vi=g["name_vi"]) for g in gemini_items
    ]

    logger.info(
        f"🌐 Hosted detect — YOLO(Space): {sum(yolo_counts.values())} boxes, "
        f"Gemini(backend): {len(gemini_items)} labels"
    )

    return DetectResponse(
        is_safe=is_safe,
        safety_reason=safety_reason,
        items=_build_items(yolo_counts, gemini_items),
        detections=detections,
        gemini_labels=gemini_labels,
        annotated_image_base64=data.get("image") or data.get("annotated_image_base64"),
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def run_detection(
    image_bytes: bytes,
    filename: str,
    content_type: str,
    run_safety_check: bool = True,
) -> DetectResponse:
    """Main detection pipeline.

    Selects backend from settings.detection_backend:
      - "local"  → YOLO + Gemini cross-check in-process
      - "hosted" → HTTP proxy to DETECTION_HOSTED_URL

    Raises:
        ValueError: image validation failure (caller maps to HTTP 400)
        RuntimeError: model not loaded (caller maps to HTTP 503)
        httpx.HTTPStatusError: upstream error in hosted mode
    """
    from backend.shared.config import settings  # local import avoids circular dep

    backend = settings.detection_backend

    if backend == "hosted":
        logger.info("🌐 Using hosted detection backend")
        return await _proxy_to_hosted(image_bytes, filename, content_type, run_safety_check)

    # ── local backend ────────────────────────────────────────────────────────
    model = get_yolo_model()
    if model is None:
        raise RuntimeError(
            f"YOLO model not loaded (path: {DETECTION_MODEL_PATH}). "
            "Install ultralytics and ensure the weights file exists."
        )

    img, error_msg = optimize_image(image_bytes)
    if error_msg:
        raise ValueError(error_msg)

    assert img is not None  # narrowing

    # Safety check first — bail early if flagged
    gemini_client = get_gemini_client()
    is_safe = True
    safety_reason = "Skipped"

    if run_safety_check:
        is_safe, safety_reason = await gemini_client.check_safety(img)
        if not is_safe:
            logger.warning(f"⚠️ Safety check failed: {safety_reason}")
            return DetectResponse(
                is_safe=False,
                safety_reason=safety_reason,
                items=[],
                detections=[],
                gemini_labels=[],
                annotated_image_base64=None,
            )

    # Run YOLO and Gemini in parallel for speed
    try:
        (yolo_counts, raw_detections), gemini_items = await asyncio.gather(
            asyncio.to_thread(_run_yolo_detection, img),
            _scan_gemini_labels(img),
        )
    except Exception as exc:
        logger.error(f"Parallel detection error: {exc}")
        raise RuntimeError(f"Detection failed: {exc}") from exc

    detections, gemini_labels = _merge_detections(yolo_counts, gemini_items, raw_detections)

    annotated_img = _draw_detections(img, raw_detections)
    annotated_b64 = pil_to_base64(annotated_img)

    logger.info(
        f"✅ Detection complete — YOLO: {sum(yolo_counts.values())} boxes, "
        f"Gemini: {len(gemini_items)} labels"
    )

    return DetectResponse(
        is_safe=is_safe,
        safety_reason=safety_reason,
        items=_build_items(yolo_counts, gemini_items),
        detections=detections,
        gemini_labels=gemini_labels,
        annotated_image_base64=annotated_b64,
    )
