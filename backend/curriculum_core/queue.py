"""Sequential job queue for curriculum generation.

Why a queue at all: every curriculum fans out to ~7 Gemini calls per lecture,
four of them concurrent. With FastAPI BackgroundTasks, N teachers hitting
generate at once meant N simultaneous bursts against the shared key pool — the
fastest way to exhaust every key mid-demo. Jobs now run strictly one at a time.

Ordering is done in Python rather than with a Firestore `order_by`:
  - DemoFirestore supports only `==` filters (backend/shared/demo_firestore.py),
    so a `where(...).order_by(...)` chain breaks the demo flow outright.
  - Against real Firestore it would also require a composite index.
Queue depth is small (one teacher's curricula), so sorting client-side is both
cheaper and portable. Mirrors get_lectures_for_curriculum's existing approach.

Durability is deliberately out of scope: the pending queue lives in memory and
is lost on restart. Jobs are short and the operator is watching, so a crash is
better handled by re-submitting than by resume machinery nobody will exercise.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

from backend.curriculum_core.firestore_ops import save_curriculum

logger = logging.getLogger(__name__)

# Job kinds — determine which pipeline stage the worker runs.
JOB_OUTLINE = "outline"
JOB_LECTURES = "lectures"
JOB_REGENERATE = "regenerate"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CurriculumJob:
    """One unit of generation work, plus the payload its stage needs."""

    def __init__(
        self,
        kind: str,
        curriculum_id: str,
        spec: dict,
        provider: Any,
        author_id: str,
        lecture_order: Optional[int] = None,
    ) -> None:
        self.kind = kind
        self.curriculum_id = curriculum_id
        self.spec = spec
        self.provider = provider
        self.author_id = author_id
        self.lecture_order = lecture_order
        self.queued_at = _now_iso()

    def __repr__(self) -> str:  # pragma: no cover - logging aid
        return f"<CurriculumJob {self.kind} {self.curriculum_id}>"


class CurriculumQueue:
    """FIFO queue drained by a single worker task.

    `pending_ids` mirrors the queue contents so a teacher polling GET
    /curriculum/{id} can be told their position without draining the queue.
    """

    def __init__(self) -> None:
        self._queue: asyncio.Queue[CurriculumJob] = asyncio.Queue()
        self._worker: Optional[asyncio.Task] = None
        self._pending: list[str] = []
        self._active: Optional[str] = None

    # ── Producer side ──────────────────────────────────────────────────────

    async def enqueue(self, job: CurriculumJob) -> int:
        """Add a job and mark the curriculum queued. Returns queue position."""
        self._pending.append(job.curriculum_id)

        # Count the in-flight job too — a teacher who is "next in line" behind a
        # running curriculum still waits a full job, so reporting position 1
        # would understate the ETA.
        position = len(self._pending) + (1 if self._active else 0)

        # Write "queued" BEFORE handing the job to the worker. save_curriculum
        # awaits a thread hop while Queue.put does not, so putting first lets a
        # fast job finish and write its real status only to have this stale
        # "queued" land on top of it.
        patch: dict[str, Any] = {
            "queuePosition": position,
            "queuedAt": job.queued_at,
            "updatedAt": _now_iso(),
        }
        # Only whole-curriculum jobs own the curriculum status. A single-lecture
        # regen leaves it 'approved' — flipping it to 'queued' would misreport a
        # finished curriculum as unbuilt, and on failure would re-open outline
        # editing for lectures that already exist.
        if job.kind != JOB_REGENERATE:
            patch["status"] = "queued"
        await save_curriculum(job.curriculum_id, patch)
        await self._queue.put(job)

        logger.info("Queued %s (position %d)", job, position)
        return position

    def depth(self) -> int:
        """Jobs waiting, excluding the one currently running."""
        return len(self._pending)

    def active_id(self) -> Optional[str]:
        return self._active

    # ── Worker side ────────────────────────────────────────────────────────

    def start(self, runner: Callable[[CurriculumJob], Awaitable[None]]) -> None:
        """Spawn the single worker task. Idempotent."""
        if self._worker is not None and not self._worker.done():
            return
        self._worker = asyncio.create_task(self._run(runner))
        logger.info("Curriculum queue worker started")

    async def stop(self) -> None:
        """Cancel the worker; in-flight job is abandoned (demo-acceptable)."""
        if self._worker is None:
            return
        self._worker.cancel()
        try:
            await self._worker
        except asyncio.CancelledError:
            pass
        self._worker = None
        logger.info("Curriculum queue worker stopped")

    async def _mark_failed(self, job: CurriculumJob, exc: Exception) -> None:
        """Record a job failure without corrupting the curriculum's own state.

        A failed single-lecture regen must NOT flip the parent curriculum to
        'failed': the curriculum's other lectures are still valid, and 'failed'
        re-opens outline editing (see the status guard in the outline endpoint),
        which would let the outline drift away from lectures already generated
        from it. Only whole-curriculum jobs own the curriculum status.
        """
        patch: dict[str, Any] = {
            "lastError": str(exc)[:300],
            "updatedAt": _now_iso(),
        }
        if job.kind != JOB_REGENERATE:
            patch["status"] = "failed"
            patch["error"] = str(exc)[:300]
        await save_curriculum(job.curriculum_id, patch)

    async def _run(self, runner: Callable[[CurriculumJob], Awaitable[None]]) -> None:
        while True:
            job = await self._queue.get()
            if job.curriculum_id in self._pending:
                self._pending.remove(job.curriculum_id)
            self._active = job.curriculum_id
            try:
                await runner(job)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # One bad job must never kill the worker — the rest of the
                # queue still has to drain.
                logger.error("Job %s failed: %s", job, exc, exc_info=True)
                try:
                    await self._mark_failed(job, exc)
                except Exception:
                    logger.error("Could not mark %s failed", job.curriculum_id)
            finally:
                self._active = None
                self._queue.task_done()


# ── Process-level singleton ────────────────────────────────────────────────

_queue: Optional[CurriculumQueue] = None


def get_queue() -> CurriculumQueue:
    global _queue
    if _queue is None:
        _queue = CurriculumQueue()
    return _queue


def reset_queue() -> None:
    """Drop the singleton (tests)."""
    global _queue
    _queue = None
