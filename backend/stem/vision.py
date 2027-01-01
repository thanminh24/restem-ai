"""Nhận xét sản phẩm STEM bằng Gemini Vision — ẢNH ĐÃ BLUR MẶT (bất biến §10b).

Chỉ gửi ảnh đã làm mờ mặt lên API ngoài. Nhận xét chi tiết ở trạng thái
``pending_review`` (chỉ GV/admin đọc tới khi duyệt). Guardrails §0: xưng "Trợ lý
ReSTEM AI", giọng khích lệ, tiếng Việt hướng học sinh ("em/các em").
"""
from __future__ import annotations

import logging
from typing import Optional

from backend.shared.gemini_client import get_gemini_client

logger = logging.getLogger(__name__)

_VISION_PROMPT = (
    "Em vừa nộp ảnh một sản phẩm STEM tái chế của học sinh tiểu học/THCS.\n"
    "Bối cảnh dự án: {project_title}.\n\n"
    "Hãy đóng vai 'Trợ lý ReSTEM AI' viết một lời nhận xét NGẮN (2–4 câu) bằng "
    "tiếng Việt, giọng ấm áp khích lệ, xưng hô với học sinh là 'em':\n"
    "- Khen một điểm cụ thể quan sát được trên sản phẩm.\n"
    "- Gợi ý MỘT cải tiến nhỏ khả thi.\n"
    "- Nhắc nhẹ một lưu ý an toàn nếu thấy cần.\n"
    "Tuyệt đối KHÔNG nhắc tới khuôn mặt/người trong ảnh. Chỉ trả về lời nhận xét, "
    "không thêm tiêu đề hay giải thích."
)


async def generate_vision_feedback(
    image_path: str, *, project_title: str = ""
) -> Optional[str]:
    """Gọi Gemini Vision trên ảnh ĐÃ blur → lời nhận xét tiếng Việt.

    Trả None khi Gemini không sẵn sàng hoặc lỗi (KHÔNG nuốt — caller quyết định
    fallback). Ảnh nạp bằng PIL để truyền part cho model vision.
    """
    client = get_gemini_client()
    if not client.available:
        logger.warning("Gemini Vision không sẵn sàng — bỏ qua nhận xét chi tiết.")
        return None

    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow luôn có trong requirements
        logger.error("Pillow chưa cài — không dựng ảnh cho Gemini Vision.")
        return None

    try:
        with Image.open(image_path) as raw:
            img = raw.convert("RGB")
            prompt = _VISION_PROMPT.format(project_title=project_title or "sản phẩm tái chế")
            text = await client.generate(prompt, img)
    except FileNotFoundError:
        logger.error("Ảnh nhận xét không tồn tại: %s", image_path)
        return None
    except Exception as exc:
        logger.error("Gemini Vision lỗi khi nhận xét ảnh %s: %s", image_path, exc)
        return None

    if not text:
        logger.warning("Gemini Vision trả rỗng cho ảnh %s.", image_path)
        return None
    return text.strip()
