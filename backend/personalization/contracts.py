"""Version 2 contracts shared with the teammate-owned learner selector."""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from backend.curriculum_core.layered_contracts import CurriculumLayer
from backend.shared.contracts import TimestampedContractModel

MAX_SELECTION_DECISION_TTL_SECONDS = 60


class EvidenceProvenance(StrEnum):
    PLACEMENT = "placement"
    VERIFIED_ASSESSMENT = "verified_assessment"
    VERIFIED_COMPLETION = "verified_completion"
    TEACHER_OVERRIDE = "teacher_override"


class AccessState(StrEnum):
    LOCKED = "locked"
    AVAILABLE = "available"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class AccessReasonCode(StrEnum):
    START_REQUIRED = "START_REQUIRED"
    START_AVAILABLE = "START_AVAILABLE"
    PREREQUISITE_INCOMPLETE = "PREREQUISITE_INCOMPLETE"
    MASTERY_EVIDENCE_INSUFFICIENT = "MASTERY_EVIDENCE_INSUFFICIENT"
    EVIDENCE_STALE = "EVIDENCE_STALE"
    CURRICULUM_VERSION_MISMATCH = "CURRICULUM_VERSION_MISMATCH"
    GRAPH_VERSION_MISMATCH = "GRAPH_VERSION_MISMATCH"
    SELECTOR_UNAVAILABLE = "SELECTOR_UNAVAILABLE"
    SELECTOR_DECISION_STALE = "SELECTOR_DECISION_STALE"
    SELECTOR_DECISION_INVALID = "SELECTOR_DECISION_INVALID"
    NODE_AVAILABLE = "NODE_AVAILABLE"
    NODE_IN_PROGRESS = "NODE_IN_PROGRESS"
    NODE_COMPLETED = "NODE_COMPLETED"
    TEACHER_OVERRIDE = "TEACHER_OVERRIDE"


class SkillEvidenceResult(TimestampedContractModel):
    skill_id: str = Field(min_length=1)
    score: float = Field(ge=0, le=1)
    passed: bool
    confidence: float = Field(ge=0, le=1)


class LearnerEvidenceEvent(TimestampedContractModel):
    """Server-emitted evidence; never a public learner request body."""

    schema_version: Literal[2] = 2
    event_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    node_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    provenance: EvidenceProvenance
    skill_results: list[SkillEvidenceResult] = Field(default_factory=list)
    occurred_at: datetime
    recorded_at: datetime
    grader_version: str = Field(min_length=1)


class SkillState(TimestampedContractModel):
    skill_id: str = Field(min_length=1)
    mastery: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    updated_at: datetime


class LearnerStateSnapshot(TimestampedContractModel):
    schema_version: Literal[2] = 2
    snapshot_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    source_event_ids: list[str] = Field(default_factory=list)
    skills: list[SkillState] = Field(default_factory=list)
    satisfied_prerequisite_node_ids: list[str] = Field(default_factory=list)
    active_misconception_codes: list[str] = Field(default_factory=list)
    review_due_at: datetime | None = None
    model_version: str = Field(min_length=1)
    generated_at: datetime
    fresh_until: datetime

    @model_validator(mode="after")
    def validate_freshness(self) -> "LearnerStateSnapshot":
        if self.fresh_until <= self.generated_at:
            raise ValueError("freshUntil must be after generatedAt")
        return self


class EligibleNodeSummary(TimestampedContractModel):
    node_id: str = Field(min_length=1)
    order: int = Field(ge=1)
    layer: CurriculumLayer
    learning_objective_ids: list[str] = Field(default_factory=list)
    skill_ids: list[str] = Field(default_factory=list)
    prerequisite_node_ids: list[str] = Field(default_factory=list)
    activity_ids: list[str] = Field(default_factory=list)
    variant_ids: list[str] = Field(default_factory=list)


class SelectionSessionContext(TimestampedContractModel):
    session_id: str = Field(min_length=1)
    locale: str = "vi-VN"
    time_budget_minutes: int | None = Field(default=None, ge=1)
    requested_activity_type: str | None = None


class SelectionRequest(TimestampedContractModel):
    """Server-to-selector request; learner state is referenced, not client supplied."""

    schema_version: Literal[2] = 2
    request_id: str = Field(min_length=1)
    learner_id: str = Field(min_length=1)
    learner_snapshot_id: str = Field(min_length=1)
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    graph_version: int = Field(ge=1)
    eligible_nodes: list[EligibleNodeSummary] = Field(min_length=1)
    session_context: SelectionSessionContext
    requested_at: datetime


class SelectionDecision(TimestampedContractModel):
    """Advisory selector output; AccessPolicy must validate it before use."""

    schema_version: Literal[2] = 2
    decision_id: str = Field(min_length=1)
    request_id: str = Field(min_length=1)
    learner_snapshot_id: str = Field(min_length=1)
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    graph_version: int = Field(ge=1)
    selected_node_id: str | None = None
    selected_activity_id: str | None = None
    selected_variant_id: str | None = None
    recommended_access_state: AccessState
    reason_codes: list[AccessReasonCode] = Field(min_length=1)
    explanation: str = Field(min_length=1)
    policy_version: str = Field(min_length=1)
    model_version: str = Field(min_length=1)
    evaluated_at: datetime
    fresh_until: datetime

    @model_validator(mode="after")
    def validate_freshness(self) -> "SelectionDecision":
        if self.fresh_until <= self.evaluated_at:
            raise ValueError("freshUntil must be after evaluatedAt")
        maximum_ttl = timedelta(seconds=MAX_SELECTION_DECISION_TTL_SECONDS)
        if self.fresh_until - self.evaluated_at > maximum_ttl:
            raise ValueError("selection decision TTL cannot exceed 60 seconds")
        return self


class LearnerNodeAccess(TimestampedContractModel):
    node_id: str = Field(min_length=1)
    lecture_id: str = Field(min_length=1)
    order: int = Field(ge=1)
    layer: CurriculumLayer
    title: str = Field(min_length=1)
    state: AccessState
    reason_codes: list[AccessReasonCode] = Field(min_length=1)
    prerequisite_node_ids: list[str] = Field(default_factory=list)
    missing_prerequisite_node_ids: list[str] = Field(default_factory=list)


class LearnerCurriculumAccess(TimestampedContractModel):
    schema_version: Literal[2] = 2
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    graph_version: int = Field(ge=1)
    policy_version: str = Field(min_length=1)
    evaluated_at: datetime
    fresh_until: datetime
    selector_degraded: bool = False
    nodes: list[LearnerNodeAccess]
    next_node_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_freshness(self) -> "LearnerCurriculumAccess":
        if self.fresh_until <= self.evaluated_at:
            raise ValueError("freshUntil must be after evaluatedAt")
        return self
