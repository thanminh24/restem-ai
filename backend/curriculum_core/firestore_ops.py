"""Async Firestore CRUD helpers for the curriculum pipeline.

All public functions are async and wrap synchronous firebase-admin calls via
`asyncio.to_thread` so they don't block the event loop.

Fail-fast (SPEC P0): errors are NEVER swallowed here. A failed write or query
raises to the caller — pretending success while data was lost is worse than a
visible 5xx. `None` / `[]` returns mean strictly "document not found", never
"something went wrong".
"""
from __future__ import annotations

import asyncio
from typing import Optional


def _db():
    """Return the Firestore client or raise RuntimeError if unavailable."""
    from backend.shared.firestore_client import get_db
    return get_db()


# ── Curricula ──────────────────────────────────────────────────────────────

async def save_curriculum(doc_id: str, data: dict) -> None:
    """Create or merge-update a curricula document. Raises on write failure."""
    def _write() -> None:
        _db().collection("curricula").document(doc_id).set(data, merge=True)

    await asyncio.to_thread(_write)


async def get_curriculum(curriculum_id: str) -> Optional[dict]:
    """Return a curricula document as a dict, or None if not found."""
    def _read() -> Optional[dict]:
        doc = _db().collection("curricula").document(curriculum_id).get()
        if doc.exists:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            return data
        return None

    return await asyncio.to_thread(_read)


# ── Lectures ───────────────────────────────────────────────────────────────

async def save_lecture(doc_id: str, data: dict) -> None:
    """Create or overwrite a lectures document. Raises on write failure."""
    def _write() -> None:
        _db().collection("lectures").document(doc_id).set(data)

    await asyncio.to_thread(_write)


async def get_lectures_for_curriculum(curriculum_id: str) -> list[dict]:
    """Return all lecture documents for a curriculum, sorted by order."""
    def _query() -> list[dict]:
        docs = (
            _db()
            .collection("lectures")
            .where("curriculumId", "==", curriculum_id)
            .stream()
        )
        results: list[dict] = []
        for doc in docs:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            results.append(data)
        results.sort(key=lambda x: x.get("order", 0))
        return results

    return await asyncio.to_thread(_query)


async def get_lecture_by_order(curriculum_id: str, order: int) -> Optional[dict]:
    """Find a lecture document by curriculum ID and order number."""
    def _query() -> Optional[dict]:
        docs = (
            _db()
            .collection("lectures")
            .where("curriculumId", "==", curriculum_id)
            .where("order", "==", order)
            .limit(1)
            .stream()
        )
        for doc in docs:
            data = doc.to_dict() or {}
            data["id"] = doc.id
            return data
        return None

    return await asyncio.to_thread(_query)
