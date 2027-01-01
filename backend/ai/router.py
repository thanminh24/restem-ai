"""AI API — proxy sinh nội dung, để API key KHÔNG bao giờ xuống trình duyệt.

  POST /ai/generate — soạn nội dung bằng Gemini (chỉ giáo viên/admin)

Vì sao có endpoint này: `frontend/lesson/app.js` gọi thẳng
`generativelanguage.googleapis.com` kèm key lấy từ `shared/config.js`. Web tĩnh
thì key phải nằm trong bundle mới gọi được, nên bất kỳ ai mở tab Network cũng
copy được và dùng hết quota của dự án — hoặc tiêu tiền của dự án vào việc khác.
Gom lời gọi về server là cách DUY NHẤT bịt được, không phải làm rối thêm ở client.

Chốt chặn ở đây:
  - chỉ `teacher`/`content`/`reviewer`/`admin` gọi được (soạn giáo án là việc của
    người lớn; học sinh không có lý do gì cần sinh văn bản tự do)
  - giới hạn độ dài prompt — chặn nhét cả cuốn sách vào cho tốn quota
  - rate limit dùng chung middleware sẵn có của app
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.shared.auth import CurrentUser, require_role

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ai", tags=["ai"])

# Prompt dài hơn mức này gần như chắc chắn là dán nhầm cả tài liệu vào.
MAX_PROMPT_CHARS = 8000


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=MAX_PROMPT_CHARS)
    # Gợi ý cho server biết chỗ gọi, để log/tra quota. Không đổi hành vi sinh.
    muc_dich: Optional[str] = Field(default=None, max_length=60)


class GenerateResponse(BaseModel):
    text: str


@router.post("/generate", response_model=GenerateResponse)
async def generate(
    body: GenerateRequest,
    user: CurrentUser = Depends(require_role("teacher", "content", "reviewer")),
) -> GenerateResponse:
    """Sinh văn bản bằng Gemini. Key nằm ở server, client không thấy.

    503 khi Gemini không dùng được (hết quota/chưa cấu hình) — nói thẳng thay vì
    trả chuỗi rỗng để nơi gọi tưởng là sinh ra nội dung trống.
    """
    from backend.shared.gemini_client import get_gemini_client

    client = get_gemini_client()
    text = await client.generate(body.prompt)

    if text is None:
        logger.warning("Gemini không khả dụng (uid=%s, mục đích=%s)", user.uid, body.muc_dich)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Trợ lý AI đang bận hoặc chưa sẵn sàng — thầy/cô thử lại sau ít phút nhé.",
        )
    return GenerateResponse(text=text)
