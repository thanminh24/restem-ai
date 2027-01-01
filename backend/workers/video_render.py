"""Worker render video nháp ⑤c′ (P1 — workstream B, spec "Worker video").

Hợp đồng với workstream A:
  - ``await enqueue_render(item_id, script_vi, slide_texts) -> job_id``
    (A gọi ở bước ⑤ pipeline — tạo doc `render_jobs` status='queued').
  - ``install_worker(app)`` — A gọi trong main.py: bọc lifespan FastAPI,
    chạy task nền poll `render_jobs` queued → render → done|error.

Render (mỗi job): từng slide → PNG 1280x720 (Pillow, nền gradient ReSTEM AI từ
tokens.css) + mp3 edge-tts (HoaiMy, fallback NamMinh) → ffmpeg ghép từng
segment ảnh+audio rồi concat → ``MEDIA_DIR/videos/{item_id}.mp4`` (env
MEDIA_DIR, mặc định ./media) → cập nhật render_jobs + payload content_item
{video_path, duration_s}. Lỗi từng job → status='error' + message (log đầy đủ,
KHÔNG nuốt), worker sống tiếp job sau.

``render_sync(job_dict)`` là hàm thuần (không cần app/DB) để test độc lập.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional

from backend.shared.firestore_client import get_db
from backend.workers import ffmpeg_utils, slide_render, tts
from backend.workers.errors import InvalidJobState, RenderError

# Đồng hồ duy nhất của backend (SPEC P1) — bản fallback backend/workers/timeutil.py
# đã xóa sau khi hợp nhất P1 (1 nguồn sự thật).
from backend.shared.timeutil import now_iso

logger = logging.getLogger(__name__)

JOBS_COLLECTION = "render_jobs"
ITEMS_COLLECTION = "content_items"
_DEFAULT_POLL_SECONDS = 2.0
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")


def _media_videos_dir() -> Path:
    """Thư mục ``{settings.media_dir}/videos`` (env MEDIA_DIR, mặc định ./media).

    Đọc qua Settings (khớp nối sau P1) — KHÔNG os.getenv trực tiếp; đọc lúc gọi
    để test monkeypatch ``settings.media_dir`` có hiệu lực.
    """
    from backend.shared.config import settings

    return Path(settings.media_dir) / "videos"


# ---------------------------------------------------------------------------
# Chia kịch bản theo slide
# ---------------------------------------------------------------------------

def split_script(script_vi: str, n: int) -> list[str]:
    """Chia kịch bản thành ``n`` đoạn liền mạch (theo câu, cân bằng số từ).

    Ít câu hơn n → các đoạn cuối rỗng (render_sync sẽ thay bằng chữ trên slide).
    """
    if n <= 0:
        raise ValueError(f"Số đoạn phải > 0, nhận {n}.")

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(script_vi.strip()) if s.strip()]
    buckets: list[list[str]] = [[] for _ in range(n)]

    if not sentences:
        return [""] * n
    if len(sentences) <= n:
        for i, sentence in enumerate(sentences):
            buckets[i].append(sentence)
    else:
        total_words = sum(len(s.split()) for s in sentences)
        accumulated = 0
        bucket_index = 0
        for idx, sentence in enumerate(sentences):
            remaining_sentences = len(sentences) - idx
            remaining_buckets = n - bucket_index - 1
            must_advance = remaining_sentences == remaining_buckets
            over_quota = accumulated >= total_words * (bucket_index + 1) / n
            if buckets[bucket_index] and bucket_index < n - 1 and (over_quota or must_advance):
                bucket_index += 1
            buckets[bucket_index].append(sentence)
            accumulated += len(sentence.split())

    return [" ".join(bucket) for bucket in buckets]


# ---------------------------------------------------------------------------
# render_sync — hàm thuần, không cần app/DB
# ---------------------------------------------------------------------------

def _validate_job(job: dict[str, Any]) -> tuple[str, list[str], str]:
    item_id = str(job.get("item_id") or "").strip()
    if not item_id:
        raise ValueError("Job render thiếu item_id.")
    raw_slides = job.get("slide_texts") or []
    slide_texts = [str(t).strip() for t in raw_slides]
    if not slide_texts or any(not t for t in slide_texts):
        raise ValueError(
            f"Job render item {item_id}: slide_texts phải là danh sách chuỗi không rỗng."
        )
    script_vi = str(job.get("script_vi") or "")
    return item_id, slide_texts, script_vi


def render_sync(job: dict[str, Any]) -> dict[str, Any]:
    """Render trọn 1 job (dict) → mp4 tại MEDIA_DIR/videos/{item_id}.mp4.

    Thuần túy về I/O cục bộ: không đọc/ghi Firestore. Trả về
    ``{out_path, duration_s, voice_used, slide_count}``; raise
    ValueError/RenderError (TTSError/FFmpegError) khi hỏng — caller quyết định
    ghi trạng thái.
    """
    item_id, slide_texts, script_vi = _validate_job(job)
    voice = str(job.get("voice") or tts.PRIMARY_VOICE)

    videos_dir = _media_videos_dir()
    videos_dir.mkdir(parents=True, exist_ok=True)

    narrations = split_script(script_vi, len(slide_texts))
    voice_used: Optional[str] = None

    with tempfile.TemporaryDirectory(prefix=f"restem_render_{item_id}_") as tmp:
        workdir = Path(tmp)
        segments: list[Path] = []
        for i, (slide_text, narration) in enumerate(zip(slide_texts, narrations)):
            text_to_read = narration.strip() or slide_text
            png = slide_render.render_slide(
                slide_text, index=i, total=len(slide_texts),
                out_path=workdir / f"slide_{i:02d}.png",
            )
            mp3 = workdir / f"audio_{i:02d}.mp3"
            used = tts.synthesize_sync(text_to_read, mp3, voice=voice)
            if voice_used is None:
                voice_used = used
                voice = used  # giữ MỘT giọng thống nhất cho các slide sau
            segment = workdir / f"seg_{i:02d}.mp4"
            ffmpeg_utils.build_segment(png, mp3, segment)
            segments.append(segment)

        tmp_out = workdir / f"{item_id}.mp4"
        ffmpeg_utils.concat_segments(segments, tmp_out)
        final_path = videos_dir / f"{item_id}.mp4"
        shutil.move(str(tmp_out), str(final_path))

    duration_s = ffmpeg_utils.probe_duration(final_path)
    logger.info(
        "🎬 Render xong item %s: %s (%.1fs, %d slide, giọng %s)",
        item_id, final_path, duration_s, len(slide_texts), voice_used,
    )
    return {
        "out_path": str(final_path),
        "duration_s": duration_s,
        "voice_used": voice_used,
        "slide_count": len(slide_texts),
    }


# ---------------------------------------------------------------------------
# Máy trạng thái job: queued → running → done | error
# ---------------------------------------------------------------------------

def run_job(db: Any, job_id: str, job: dict[str, Any]) -> dict[str, Any]:
    """Xử lý 1 job queued (đồng bộ — worker gọi qua asyncio.to_thread).

    Thành công: render → cập nhật payload content_item → job done.
    Thất bại (bất kỳ bước nào): log ERROR đầy đủ + job status='error' + message
    — hàm KHÔNG raise để worker sống tiếp job sau.
    """
    status = (job or {}).get("status")
    if status != "queued":
        raise InvalidJobState(
            f"render_jobs/{job_id} đang ở trạng thái {status!r} — chỉ xử lý job 'queued'."
        )

    job_ref = db.collection(JOBS_COLLECTION).document(job_id)
    job_ref.update({"status": "running", "started_at": now_iso()})
    logger.info("▶️ Render job %s (item %s) bắt đầu.", job_id, job.get("item_id"))

    try:
        result = render_sync(job)

        item_id = str(job["item_id"])
        item_ref = db.collection(ITEMS_COLLECTION).document(item_id)
        item_snap = item_ref.get()
        if not item_snap.exists:
            raise RenderError(
                f"content_items/{item_id} không tồn tại — không thể cập nhật payload video."
            )
        item = item_snap.to_dict() or {}
        payload = dict(item.get("payload") or {})
        payload["video_path"] = result["out_path"]
        payload["duration_s"] = result["duration_s"]
        item_ref.update({"payload": payload, "updated_at": now_iso()})

        job_ref.update({
            "status": "done",
            "out_path": result["out_path"],
            "duration_s": result["duration_s"],
            "voice_used": result.get("voice_used"),
            "error": None,
            "finished_at": now_iso(),
        })
    except Exception as exc:
        # KHÔNG nuốt: log stacktrace đầy đủ + ghi message vào job cho Studio UI.
        logger.exception(
            "❌ Render job %s (item %s) lỗi: %s", job_id, job.get("item_id"), exc
        )
        job_ref.update({
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "finished_at": now_iso(),
        })

    return job_ref.get().to_dict() or {}


# ---------------------------------------------------------------------------
# Hợp đồng với A: enqueue + worker nền
# ---------------------------------------------------------------------------

async def enqueue_render(
    item_id: str,
    script_vi: str,
    slide_texts: list[str],
    *,
    db: Any = None,
    voice: str = tts.PRIMARY_VOICE,
) -> str:
    """Tạo doc `render_jobs` status='queued' cho item; trả về job_id."""
    job = {
        "item_id": item_id,
        "script_vi": script_vi,
        "slide_texts": slide_texts,
        "voice": voice,
    }
    checked_item_id, checked_slides, checked_script = _validate_job(job)

    database = db if db is not None else get_db()
    job_ref = database.collection(JOBS_COLLECTION).document()
    job_ref.set({
        "item_id": checked_item_id,
        "status": "queued",
        "script_vi": checked_script,
        "slide_texts": checked_slides,
        "voice": voice,
        "out_path": None,
        "error": None,
        "created_at": now_iso(),
        "started_at": None,
        "finished_at": None,
    })
    logger.info("🎞️ Đã xếp hàng render job %s cho item %s.", job_ref.id, checked_item_id)
    return job_ref.id


async def poll_once(db: Any = None) -> int:
    """Xử lý MỘT lượt tất cả job queued; trả về số job đã xử lý.

    Lỗi từng job đã được run_job ghi vào doc — vòng lặp không dừng.
    """
    database = db if db is not None else get_db()
    processed = 0
    snapshots = list(
        database.collection(JOBS_COLLECTION).where("status", "==", "queued").stream()
    )
    for snapshot in snapshots:
        job = snapshot.to_dict() or {}
        await asyncio.to_thread(run_job, database, snapshot.id, job)
        processed += 1
    return processed


async def worker_loop(*, db: Any = None, poll_seconds: float | None = None) -> None:
    """Task nền: poll render_jobs queued theo chu kỳ (env RENDER_POLL_SECONDS)."""
    interval = (
        poll_seconds
        if poll_seconds is not None
        else float(os.getenv("RENDER_POLL_SECONDS", str(_DEFAULT_POLL_SECONDS)))
    )
    logger.info("🎬 Worker video render chạy nền (poll mỗi %.2fs).", interval)
    while True:
        try:
            await poll_once(db)
        except asyncio.CancelledError:
            logger.info("🛑 Worker video render dừng (app shutdown).")
            raise
        except Exception:
            # Lỗi tầng poll (vd Firestore rớt mạng): log đầy đủ, worker sống tiếp.
            logger.exception("Worker video render: lỗi vòng poll — thử lại sau %.2fs.", interval)
        await asyncio.sleep(interval)


def install_worker(app: Any) -> None:
    """Cài worker vào lifespan FastAPI (A gọi trong main.py).

    Bọc lifespan hiện có: startup → tạo task worker_loop; shutdown → cancel
    và đợi task kết thúc. Giữ nguyên state của lifespan gốc (nếu có).
    """
    existing_lifespan = app.router.lifespan_context

    @contextlib.asynccontextmanager
    async def _lifespan_with_worker(wrapped_app: Any):
        async with existing_lifespan(wrapped_app) as state:
            task = asyncio.create_task(worker_loop(), name="restem-video-render-worker")
            try:
                yield state
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app.router.lifespan_context = _lifespan_with_worker
