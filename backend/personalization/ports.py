"""Integration seam for the teammate-owned learner selector."""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from backend.personalization.contracts import (
    MAX_SELECTION_DECISION_TTL_SECONDS,
    SelectionDecision,
    SelectionRequest,
)

SELECTOR_TIMEOUT_SECONDS = 1.0
SELECTOR_MAX_ATTEMPTS = 2
SELECTOR_DECISION_TTL_SECONDS = MAX_SELECTION_DECISION_TTL_SECONDS


class SelectorError(RuntimeError):
    """Base selector integration failure."""


class SelectorUnavailableError(SelectorError):
    """Raised when the selector cannot return a decision before its timeout."""


class InvalidSelectorDecisionError(SelectorError):
    """Raised when a selector response fails contract or freshness validation."""


@runtime_checkable
class SelectorPort(Protocol):
    """Transport-neutral selector interface used by the modular monolith."""

    async def select(self, request: SelectionRequest) -> SelectionDecision:
        """Return an advisory decision for deterministic policy validation."""
