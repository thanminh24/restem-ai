"""Edge-TTS tiếng Việt cho video nháp — giọng chính HoaiMy, fallback NamMinh.

`synthesize_sync` là hàm đồng bộ (chạy trong thread của worker qua
asyncio.to_thread) — bên trong dùng asyncio.run cho API async của edge-tts.
Cả hai giọng đều hỏng → raise TTSError kèm lỗi từng giọng (KHÔNG nuốt).
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import edge_tts

from backend.workers.errors import TTSError

logger = logging.getLogger(__name__)

PRIMARY_VOICE = "vi-VN-HoaiMyNeural"
FALLBACK_VOICE = "vi-VN-NamMinhNeural"


async def _synthesize_async(text: str, voice: str, out_path: Path) -> None:
    """Gọi Edge-TTS thật, ghi mp3; file rỗng cũng coi là thất bại."""
    communicate = edge_tts.Communicate(text, voice)
    await communicate.save(str(out_path))
    if not out_path.is_file() or out_path.stat().st_size == 0:
        raise TTSError(f"Edge-TTS giọng {voice} trả về file rỗng.")


def synthesize_sync(
    text: str,
    out_path: Path | str,
    voice: str = PRIMARY_VOICE,
    fallback: str | None = FALLBACK_VOICE,
) -> str:
    """Sinh mp3 từ `text`; trả về tên giọng đã dùng thành công.

    Thử `voice` trước, hỏng thì thử `fallback`; cả hai hỏng → TTSError gộp
    thông tin lỗi của từng giọng.
    """
    if not text or not text.strip():
        raise TTSError("Văn bản TTS rỗng — không có gì để đọc.")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    voices = [voice]
    if fallback and fallback != voice:
        voices.append(fallback)

    failures: list[str] = []
    for candidate in voices:
        try:
            asyncio.run(_synthesize_async(text.strip(), candidate, out))
            return candidate
        except Exception as exc:  # ghi rõ từng giọng hỏng rồi thử giọng kế
            logger.warning("Edge-TTS giọng %s thất bại: %s", candidate, exc)
            failures.append(f"{candidate}: {exc}")

    raise TTSError("Edge-TTS thất bại với mọi giọng — " + " | ".join(failures))
