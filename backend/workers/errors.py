"""Lỗi chuyên biệt của worker render video (P1 — workstream B).

Mọi lỗi kế thừa RenderError để caller bắt được một họ duy nhất; KHÔNG được
nuốt lỗi — luôn log + ghi message vào render_jobs.error trước khi tiếp tục.
"""
from __future__ import annotations


class RenderError(RuntimeError):
    """Lỗi chung của pipeline render (slide/TTS/ffmpeg/cập nhật Firestore)."""


class TTSError(RenderError):
    """Edge-TTS thất bại với mọi giọng đã thử."""


class FFmpegError(RenderError):
    """ffmpeg/ffprobe trả mã lỗi hoặc output không hợp lệ."""


class InvalidJobState(RenderError):
    """Job không ở trạng thái hợp lệ cho thao tác (chỉ xử lý job 'queued')."""
