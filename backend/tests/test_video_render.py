"""Tests worker video render (P1 — workstream B, `backend/workers/`).

Unit: máy trạng thái job queued→running→done|error, lỗi KHÔNG nuốt, render_sync
thuần với edge-tts/ffmpeg đã mock (không mạng).
Integration (@pytest.mark.slow): edge-tts + ffmpeg THẬT — render 1 video 2 slide
tiếng Việt, ffprobe kiểm stream audio+video, duration > 3s.

Chạy: .venv/bin/python -m pytest backend/tests/test_video_render.py -q
Bỏ integration: thêm -m "not slow".
"""
from __future__ import annotations

import asyncio
import logging
import subprocess
import time
from pathlib import Path

import pytest
from PIL import Image

from backend.shared.config import settings
from backend.shared.demo_firestore import DemoFirestore
from backend.workers import brand, ffmpeg_utils, slide_render, tts, video_render
from backend.workers.errors import InvalidJobState, RenderError, TTSError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_db() -> DemoFirestore:
    return DemoFirestore(seed={})


def _seed_item(db: DemoFirestore, item_id: str) -> None:
    db.collection("content_items").document(item_id).set(
        {
            "type": "video",
            "status": "draft",
            "origin": "ai_draft",
            "payload": {"script_vi": "..."},
        }
    )


def _seed_queued_job(db: DemoFirestore, job_id: str, item_id: str) -> dict:
    job = {
        "item_id": item_id,
        "status": "queued",
        "script_vi": "Chào các em. Hôm nay học vòng lặp.",
        "slide_texts": ["Vòng lặp là gì?", "Ví dụ vòng lặp"],
        "voice": "vi-VN-HoaiMyNeural",
        "out_path": None,
        "error": None,
        "created_at": "2026-07-18T00:00:00+00:00",
        "started_at": None,
        "finished_at": None,
    }
    db.collection("render_jobs").document(job_id).set(job)
    return job


def _fake_render_ok(job: dict) -> dict:
    return {
        "out_path": f"/media/videos/{job['item_id']}.mp4",
        "duration_s": 6.5,
        "voice_used": "vi-VN-HoaiMyNeural",
        "slide_count": len(job["slide_texts"]),
    }


# ---------------------------------------------------------------------------
# enqueue_render — tạo job queued đúng schema render_jobs (spec P1)
# ---------------------------------------------------------------------------

def test_enqueue_render_creates_queued_job_with_schema():
    db = _make_db()

    job_id = asyncio.run(
        video_render.enqueue_render(
            "item_1",
            "Xin chào các em.",
            ["Slide một", "Slide hai"],
            db=db,
        )
    )

    snap = db.collection("render_jobs").document(job_id).get()
    assert snap.exists
    job = snap.to_dict()
    assert job["item_id"] == "item_1"
    assert job["status"] == "queued"
    assert job["script_vi"] == "Xin chào các em."
    assert job["slide_texts"] == ["Slide một", "Slide hai"]
    assert job["voice"] == "vi-VN-HoaiMyNeural"
    assert job["out_path"] is None
    assert job["error"] is None
    assert "T" in job["created_at"]  # ISO string
    assert job["started_at"] is None
    assert job["finished_at"] is None


def test_enqueue_render_rejects_empty_item_id():
    db = _make_db()
    with pytest.raises(ValueError):
        asyncio.run(video_render.enqueue_render("  ", "kịch bản", ["Slide"], db=db))


def test_enqueue_render_rejects_empty_slide_texts():
    db = _make_db()
    with pytest.raises(ValueError):
        asyncio.run(video_render.enqueue_render("item_1", "kịch bản", [], db=db))
    with pytest.raises(ValueError):
        asyncio.run(video_render.enqueue_render("item_1", "kịch bản", ["ok", "   "], db=db))


# ---------------------------------------------------------------------------
# run_job — máy trạng thái queued → running → done | error
# ---------------------------------------------------------------------------

def test_run_job_success_transitions_to_done_and_updates_item(monkeypatch):
    db = _make_db()
    _seed_item(db, "item_1")
    job = _seed_queued_job(db, "job_1", "item_1")
    monkeypatch.setattr(video_render, "render_sync", _fake_render_ok)

    video_render.run_job(db, "job_1", job)

    after = db.collection("render_jobs").document("job_1").get().to_dict()
    assert after["status"] == "done"
    assert after["out_path"] == "/media/videos/item_1.mp4"
    assert after["duration_s"] == 6.5
    assert after["error"] is None
    assert after["started_at"] and "T" in after["started_at"]
    assert after["finished_at"] and "T" in after["finished_at"]

    item = db.collection("content_items").document("item_1").get().to_dict()
    assert item["payload"]["video_path"] == "/media/videos/item_1.mp4"
    assert item["payload"]["duration_s"] == 6.5
    # payload cũ không bị xóa mất
    assert item["payload"]["script_vi"] == "..."
    assert item["updated_at"]


def test_run_job_error_writes_status_error_and_message(monkeypatch, caplog):
    db = _make_db()
    _seed_item(db, "item_1")
    job = _seed_queued_job(db, "job_1", "item_1")

    def _boom(_job: dict) -> dict:
        raise RenderError("TTS nổ giữa chừng")

    monkeypatch.setattr(video_render, "render_sync", _boom)

    with caplog.at_level(logging.ERROR):
        video_render.run_job(db, "job_1", job)

    after = db.collection("render_jobs").document("job_1").get().to_dict()
    assert after["status"] == "error"
    assert "TTS nổ giữa chừng" in after["error"]
    assert after["finished_at"] is not None
    # Lỗi không được nuốt im lặng — phải có log ERROR kèm chi tiết
    assert "TTS nổ giữa chừng" in caplog.text


def test_run_job_rejects_non_queued_job():
    db = _make_db()
    job = _seed_queued_job(db, "job_1", "item_1")
    job["status"] = "done"
    db.collection("render_jobs").document("job_1").set(job)

    with pytest.raises(InvalidJobState):
        video_render.run_job(db, "job_1", job)


def test_run_job_missing_content_item_marks_error(monkeypatch):
    db = _make_db()  # KHÔNG seed content_items
    job = _seed_queued_job(db, "job_1", "item_thieu")
    monkeypatch.setattr(video_render, "render_sync", _fake_render_ok)

    video_render.run_job(db, "job_1", job)

    after = db.collection("render_jobs").document("job_1").get().to_dict()
    assert after["status"] == "error"
    assert "content_items" in after["error"]


# ---------------------------------------------------------------------------
# poll_once — lỗi 1 job không giết worker, job sau vẫn chạy
# ---------------------------------------------------------------------------

def test_poll_once_survives_job_error_and_processes_next(monkeypatch):
    db = _make_db()
    _seed_item(db, "item_a")
    _seed_item(db, "item_b")
    _seed_queued_job(db, "job_a", "item_a")
    _seed_queued_job(db, "job_b", "item_b")

    def _render(job: dict) -> dict:
        if job["item_id"] == "item_a":
            raise RenderError("hỏng job đầu")
        return _fake_render_ok(job)

    monkeypatch.setattr(video_render, "render_sync", _render)

    processed = asyncio.run(video_render.poll_once(db))

    assert processed == 2
    job_a = db.collection("render_jobs").document("job_a").get().to_dict()
    job_b = db.collection("render_jobs").document("job_b").get().to_dict()
    assert job_a["status"] == "error"
    assert "hỏng job đầu" in job_a["error"]
    assert job_b["status"] == "done"


# ---------------------------------------------------------------------------
# render_sync — orchestration thuần (mock tts + ffmpeg, Pillow THẬT)
# ---------------------------------------------------------------------------

def test_render_sync_orchestrates_slides_tts_ffmpeg(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    captured: dict[str, list] = {"pngs": [], "narrations": [], "segments": []}

    def _fake_tts(text, out_path, voice=tts.PRIMARY_VOICE, fallback=tts.FALLBACK_VOICE):
        captured["narrations"].append(text)
        Path(out_path).write_bytes(b"mp3")
        return voice

    def _fake_segment(image_path, audio_path, out_path):
        # Đo kích thước NGAY tại đây — workdir tạm bị dọn sau khi render_sync xong
        with Image.open(image_path) as im:
            captured["pngs"].append(im.size)
        Path(out_path).write_bytes(b"seg")

    def _fake_concat(segment_paths, out_path):
        captured["segments"] = list(segment_paths)
        Path(out_path).write_bytes(b"mp4")

    monkeypatch.setattr(tts, "synthesize_sync", _fake_tts)
    monkeypatch.setattr(ffmpeg_utils, "build_segment", _fake_segment)
    monkeypatch.setattr(ffmpeg_utils, "concat_segments", _fake_concat)
    monkeypatch.setattr(ffmpeg_utils, "probe_duration", lambda p: 7.5)

    job = {
        "item_id": "item_9",
        "script_vi": "Câu thứ nhất nói về vòng lặp. Câu thứ hai nói về biến số.",
        "slide_texts": ["Vòng lặp", "Biến số"],
    }
    result = video_render.render_sync(job)

    out = Path(result["out_path"])
    assert out == tmp_path / "media" / "videos" / "item_9.mp4"
    assert out.is_file()
    assert result["duration_s"] == 7.5
    assert result["slide_count"] == 2
    # 2 slide → 2 PNG thật 1280x720 + 2 đoạn narration + 2 segment
    assert captured["pngs"] == [(1280, 720), (1280, 720)]
    assert len(captured["narrations"]) == 2
    assert all(n.strip() for n in captured["narrations"])
    assert len(captured["segments"]) == 2


def test_render_sync_empty_script_falls_back_to_slide_text(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    narrations: list[str] = []

    def _fake_tts(text, out_path, voice=tts.PRIMARY_VOICE, fallback=tts.FALLBACK_VOICE):
        narrations.append(text)
        Path(out_path).write_bytes(b"mp3")
        return voice

    monkeypatch.setattr(tts, "synthesize_sync", _fake_tts)
    monkeypatch.setattr(
        ffmpeg_utils, "build_segment", lambda i, a, o: Path(o).write_bytes(b"seg")
    )
    monkeypatch.setattr(
        ffmpeg_utils, "concat_segments", lambda s, o: Path(o).write_bytes(b"mp4")
    )
    monkeypatch.setattr(ffmpeg_utils, "probe_duration", lambda p: 4.0)

    job = {"item_id": "item_x", "script_vi": "", "slide_texts": ["Chào các em", "Hẹn gặp lại"]}
    video_render.render_sync(job)

    assert narrations == ["Chào các em", "Hẹn gặp lại"]


def test_render_sync_validates_job_dict():
    with pytest.raises(ValueError):
        video_render.render_sync({"item_id": "", "script_vi": "x", "slide_texts": ["a"]})
    with pytest.raises(ValueError):
        video_render.render_sync({"item_id": "i", "script_vi": "x", "slide_texts": []})


# ---------------------------------------------------------------------------
# split_script — chia kịch bản theo số slide
# ---------------------------------------------------------------------------

def test_split_script_balances_sentences_across_slides():
    script = "Câu một nói về A. Câu hai nói về B. Câu ba nói về C. Câu bốn nói về D."
    chunks = video_render.split_script(script, 2)

    assert len(chunks) == 2
    assert all(c.strip() for c in chunks)
    # Không mất chữ, giữ nguyên thứ tự
    assert " ".join(chunks).split() == script.split()


def test_split_script_fewer_sentences_than_slides():
    chunks = video_render.split_script("Chỉ có một câu.", 3)
    assert len(chunks) == 3
    assert chunks[0] == "Chỉ có một câu."
    assert chunks[1] == "" and chunks[2] == ""


def test_split_script_invalid_n():
    with pytest.raises(ValueError):
        video_render.split_script("abc", 0)


# ---------------------------------------------------------------------------
# tts — fallback giọng HoaiMy → NamMinh, cả hai hỏng thì raise
# ---------------------------------------------------------------------------

def test_tts_falls_back_to_nam_minh(monkeypatch, tmp_path):
    async def _fake_synth(text, voice, out_path):
        if voice == "vi-VN-HoaiMyNeural":
            raise RuntimeError("HoaiMy không phản hồi")
        Path(out_path).write_bytes(b"mp3")

    monkeypatch.setattr(tts, "_synthesize_async", _fake_synth)

    out = tmp_path / "a.mp3"
    used = tts.synthesize_sync("Xin chào các em", out)

    assert used == "vi-VN-NamMinhNeural"
    assert out.read_bytes() == b"mp3"


def test_tts_raises_when_all_voices_fail(monkeypatch, tmp_path):
    async def _fake_synth(text, voice, out_path):
        raise RuntimeError(f"{voice} hỏng")

    monkeypatch.setattr(tts, "_synthesize_async", _fake_synth)

    with pytest.raises(TTSError) as exc_info:
        tts.synthesize_sync("Xin chào", tmp_path / "b.mp3")

    msg = str(exc_info.value)
    assert "vi-VN-HoaiMyNeural" in msg
    assert "vi-VN-NamMinhNeural" in msg


def test_tts_rejects_empty_text(tmp_path):
    with pytest.raises(TTSError):
        tts.synthesize_sync("   ", tmp_path / "c.mp3")


# ---------------------------------------------------------------------------
# brand — đọc màu gradient ReSTEM AI từ tokens.css (khớp --grad-hero)
# ---------------------------------------------------------------------------

def test_brand_gradient_stops_read_from_tokens_css():
    stops = brand.load_gradient_stops()

    assert len(stops) >= 2
    positions = [p for p, _ in stops]
    assert positions == sorted(positions)
    assert positions[0] == 0.0 and positions[-1] == 1.0
    # --grad-hero trong tokens.css: #065f46 0%, #047857 40%, #4f46e5 100%
    assert stops[0][1] == (0x06, 0x5F, 0x46)
    assert stops[-1][1] == (0x4F, 0x46, 0xE5)


def test_brand_gradient_falls_back_when_css_missing(tmp_path):
    stops = brand.load_gradient_stops(css_path=tmp_path / "khong_ton_tai.css")
    assert stops == brand.DEFAULT_GRADIENT_STOPS


# ---------------------------------------------------------------------------
# slide_render — PNG 1280x720 thật bằng Pillow
# ---------------------------------------------------------------------------

def test_render_slide_creates_1280x720_png(tmp_path):
    out = tmp_path / "slide.png"
    text = "Vòng lặp giúp máy tính lặp lại một việc nhiều lần mà không mệt, các em ạ."

    path = slide_render.render_slide(text, index=0, total=2, out_path=out)

    assert path == out and out.is_file()
    with Image.open(out) as im:
        assert im.size == (1280, 720)
        assert im.mode == "RGB"
        # Nền gradient thương hiệu: góc trên trái phải là màu xanh đậm ReSTEM AI
        r, g, b = im.getpixel((5, 5))
        assert g > r and b < 130  # thiên xanh lục, không phải trắng/đen


# ---------------------------------------------------------------------------
# install_worker — lifespan chạy nền, tự xử lý job queued
# ---------------------------------------------------------------------------

def test_install_worker_lifespan_processes_queued_job(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    db = _make_db()
    _seed_item(db, "item_lf")
    _seed_queued_job(db, "job_lf", "item_lf")

    monkeypatch.setattr(video_render, "get_db", lambda: db)
    monkeypatch.setattr(video_render, "render_sync", _fake_render_ok)
    monkeypatch.setenv("RENDER_POLL_SECONDS", "0.05")

    app = FastAPI()
    video_render.install_worker(app)

    with TestClient(app):
        deadline = time.time() + 5.0
        status = None
        while time.time() < deadline:
            status = (
                db.collection("render_jobs").document("job_lf").get().to_dict()["status"]
            )
            if status == "done":
                break
            time.sleep(0.05)

    assert status == "done"


# ---------------------------------------------------------------------------
# Integration THẬT (mạng): edge-tts + ffmpeg, 2 slide tiếng Việt
# ---------------------------------------------------------------------------

@pytest.mark.slow
def test_render_sync_real_two_slides_produces_valid_mp4(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    job = {
        "item_id": "it_tich_hop",
        "script_vi": (
            "Chào các em, hôm nay chúng ta cùng tìm hiểu về vòng lặp. "
            "Vòng lặp giúp máy tính lặp lại một việc nhiều lần mà không mệt."
        ),
        "slide_texts": ["Vòng lặp là gì?", "Vòng lặp giúp lặp lại công việc"],
    }

    result = video_render.render_sync(job)

    out = Path(result["out_path"])
    assert out.is_file() and out.name == "it_tich_hop.mp4"
    assert result["voice_used"] in ("vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural")

    # ffprobe độc lập: phải có đủ stream video + audio
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type",
            "-of", "csv=p=0", str(out),
        ],
        capture_output=True, text=True, check=True,
    )
    codec_types = set(probe.stdout.split())
    assert "video" in codec_types
    assert "audio" in codec_types

    # ffprobe độc lập: duration > 3 giây
    dur = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "csv=p=0", str(out),
        ],
        capture_output=True, text=True, check=True,
    )
    duration = float(dur.stdout.strip())
    assert duration > 3.0
    assert result["duration_s"] > 3.0


# ---------------------------------------------------------------------------
# Media router: GET /api/v1/media/videos/{item_id}
# (sửa tích hợp P1: main.py mount backend/workers/media_router.py — spec
#  workstream B "Serve file"; mọi vai đăng nhập, draft chỉ content/reviewer/admin)
# ---------------------------------------------------------------------------

STUDENT_HDR = {"Authorization": "Bearer demo:hs1:hs1@example.com:student"}
CONTENT_HDR = {"Authorization": "Bearer demo:ct1:content1@example.com:content"}


@pytest.fixture()
def media_client(monkeypatch, tmp_path):
    """TestClient + DemoFirestore + MEDIA_DIR trỏ tmp_path (không đụng media thật)."""
    from fastapi.testclient import TestClient

    import backend.shared.firestore_client as fsc
    from backend.main import app
    from backend.shared.config import settings

    store = _make_db()
    monkeypatch.setattr(fsc, "_db", store)
    monkeypatch.setattr(settings, "demo_mode", True)
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    videos_dir = tmp_path / "media" / "videos"
    videos_dir.mkdir(parents=True)
    return TestClient(app), store, videos_dir


def _seed_media_item(store, item_id: str, status: str) -> None:
    store.collection("content_items").document(item_id).set(
        {"type": "video", "status": status, "origin": "ai_draft", "payload": {}}
    )


def test_media_router_requires_auth(media_client):
    client, store, videos_dir = media_client
    _seed_media_item(store, "vid_pub", "published")
    (videos_dir / "vid_pub.mp4").write_bytes(b"fake-mp4")
    r = client.get("/api/v1/media/videos/vid_pub")
    assert r.status_code == 401


def test_media_router_student_gets_published_video(media_client):
    client, store, videos_dir = media_client
    _seed_media_item(store, "vid_pub", "published")
    (videos_dir / "vid_pub.mp4").write_bytes(b"fake-mp4-bytes")
    r = client.get("/api/v1/media/videos/vid_pub", headers=STUDENT_HDR)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("video/mp4")
    assert r.content == b"fake-mp4-bytes"


def test_media_router_student_cannot_see_draft(media_client):
    client, store, videos_dir = media_client
    _seed_media_item(store, "vid_draft", "draft")
    (videos_dir / "vid_draft.mp4").write_bytes(b"x")
    r = client.get("/api/v1/media/videos/vid_draft", headers=STUDENT_HDR)
    assert r.status_code == 404


def test_media_router_content_sees_draft(media_client):
    client, store, videos_dir = media_client
    _seed_media_item(store, "vid_draft", "draft")
    (videos_dir / "vid_draft.mp4").write_bytes(b"x")
    r = client.get("/api/v1/media/videos/vid_draft", headers=CONTENT_HDR)
    assert r.status_code == 200


def test_media_router_404_when_item_missing(media_client):
    client, _store, _videos_dir = media_client
    r = client.get("/api/v1/media/videos/khong_ton_tai", headers=STUDENT_HDR)
    assert r.status_code == 404


def test_media_router_404_when_file_not_rendered_yet(media_client):
    client, store, _videos_dir = media_client
    _seed_media_item(store, "vid_pub", "published")
    r = client.get("/api/v1/media/videos/vid_pub", headers=STUDENT_HDR)
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# MEDIA_DIR qua Settings (khớp nối sau P1 — không os.getenv trực tiếp)
# ---------------------------------------------------------------------------

def test_media_videos_dir_reads_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "kho_media"))
    assert video_render._media_videos_dir() == tmp_path / "kho_media" / "videos"


def test_settings_media_dir_default_and_env(monkeypatch):
    from backend.shared.config import Settings

    monkeypatch.delenv("MEDIA_DIR", raising=False)
    assert Settings().media_dir == "./media"
    monkeypatch.setenv("MEDIA_DIR", "/data/media")
    assert Settings().media_dir == "/data/media"
