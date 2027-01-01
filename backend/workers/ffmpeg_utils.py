"""Bọc ffmpeg/ffprobe (đã có sẵn PATH) cho worker video — segment + concat + probe.

Mỗi slide = 1 segment (ảnh PNG lặp + audio mp3, dừng theo audio); các segment
được mã hóa cùng tham số (libx264/aac 44.1kHz mono) nên concat được bằng
demuxer `-c copy`. Mọi lệnh trả mã ≠ 0 → FFmpegError kèm đuôi stderr.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Sequence

from backend.workers.errors import FFmpegError

logger = logging.getLogger(__name__)

_STDERR_TAIL_CHARS = 800


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    """Chạy lệnh ffmpeg/ffprobe; raise FFmpegError khi trả mã lỗi."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError as exc:
        raise FFmpegError(f"Không tìm thấy lệnh {cmd[0]} trong PATH.") from exc
    if proc.returncode != 0:
        tail = (proc.stderr or "")[-_STDERR_TAIL_CHARS:]
        raise FFmpegError(
            f"{cmd[0]} trả mã {proc.returncode} (lệnh: {' '.join(cmd[:6])}…): {tail}"
        )
    return proc


def build_segment(image_path: Path | str, audio_path: Path | str, out_path: Path | str) -> Path:
    """Ghép 1 ảnh PNG + 1 file audio thành 1 segment mp4 (dừng theo audio)."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _run([
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", "24", "-i", str(image_path),
        "-i", str(audio_path),
        "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "44100", "-ac", "1", "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(out),
    ])
    return out


def concat_segments(segment_paths: Sequence[Path | str], out_path: Path | str) -> Path:
    """Nối các segment (cùng codec) thành 1 mp4 bằng concat demuxer `-c copy`."""
    if not segment_paths:
        raise FFmpegError("Không có segment nào để nối.")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    list_file = out.with_suffix(".concat.txt")
    lines = []
    for seg in segment_paths:
        abs_path = str(Path(seg).resolve())
        if "'" in abs_path:  # concat demuxer quote bằng nháy đơn
            raise FFmpegError(f"Đường dẫn segment chứa nháy đơn không hỗ trợ: {abs_path}")
        lines.append(f"file '{abs_path}'")
    list_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    try:
        _run([
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(list_file),
            "-c", "copy",
            "-movflags", "+faststart",
            str(out),
        ])
    finally:
        list_file.unlink(missing_ok=True)
    return out


def probe_duration(path: Path | str) -> float:
    """Đọc duration (giây) của file media bằng ffprobe."""
    proc = _run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0", str(path),
    ])
    raw = (proc.stdout or "").strip()
    try:
        return float(raw)
    except ValueError as exc:
        raise FFmpegError(f"ffprobe không trả duration hợp lệ cho {path}: {raw!r}") from exc


def probe_stream_types(path: Path | str) -> set[str]:
    """Trả về tập codec_type ('video', 'audio', …) trong file media."""
    proc = _run([
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type",
        "-of", "csv=p=0", str(path),
    ])
    return {line.strip() for line in (proc.stdout or "").splitlines() if line.strip()}
