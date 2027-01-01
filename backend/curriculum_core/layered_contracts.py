"""Version 2 contracts for a standard curriculum with layered nodes."""
from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import Field, model_validator

from backend.shared.contracts import ContractModel


class CurriculumLayer(StrEnum):
    START = "start"
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


LAYER_RANK: dict[CurriculumLayer, int] = {
    CurriculumLayer.START: 0,
    CurriculumLayer.EASY: 1,
    CurriculumLayer.MEDIUM: 2,
    CurriculumLayer.HARD: 3,
}

# The teammate model may use tier labels internally. They are boundary aliases,
# never separate curriculum identities or a curriculum-level difficulty field.
TEAMMATE_TIER_TO_LAYER: dict[str, CurriculumLayer] = {
    "calibration": CurriculumLayer.START,
    "easy": CurriculumLayer.EASY,
    "standard": CurriculumLayer.MEDIUM,
    "advanced": CurriculumLayer.HARD,
}


class CurriculumNodeContract(ContractModel):
    node_id: str = Field(min_length=1)
    lecture_id: str = Field(min_length=1)
    order: int = Field(ge=1)
    layer: CurriculumLayer
    title: str = Field(min_length=1)
    learning_objective_ids: list[str] = Field(default_factory=list)
    skill_ids: list[str] = Field(default_factory=list)
    prerequisite_node_ids: list[str] = Field(default_factory=list)
    activity_ids: list[str] = Field(default_factory=list)
    variant_ids: list[str] = Field(default_factory=list)


class CurriculumGraphContract(ContractModel):
    schema_version: Literal[2] = 2
    curriculum_id: str = Field(min_length=1)
    curriculum_version: int = Field(ge=1)
    graph_version: int = Field(ge=1)
    track: Literal["stem", "code"]
    nodes: list[CurriculumNodeContract] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_graph(self) -> "CurriculumGraphContract":
        nodes_by_id = {node.node_id: node for node in self.nodes}
        if len(nodes_by_id) != len(self.nodes):
            raise ValueError("nodeId values must be unique")

        orders = {node.order for node in self.nodes}
        if len(orders) != len(self.nodes):
            raise ValueError("node order values must be unique")

        start_nodes = [node for node in self.nodes if node.layer == CurriculumLayer.START]
        if not start_nodes:
            raise ValueError("a v2 curriculum requires at least one start node")

        for node in self.nodes:
            if node.layer == CurriculumLayer.START and node.prerequisite_node_ids:
                raise ValueError("start nodes cannot have prerequisites")
            if node.layer != CurriculumLayer.START and not node.prerequisite_node_ids:
                raise ValueError("non-start nodes require at least one prerequisite")
            if node.node_id in node.prerequisite_node_ids:
                raise ValueError("a node cannot depend on itself")

            for prerequisite_id in node.prerequisite_node_ids:
                prerequisite = nodes_by_id.get(prerequisite_id)
                if prerequisite is None:
                    raise ValueError(f"unknown prerequisite nodeId: {prerequisite_id}")
                if prerequisite.order >= node.order:
                    raise ValueError("prerequisites must precede their dependent node")
                if LAYER_RANK[prerequisite.layer] > LAYER_RANK[node.layer]:
                    raise ValueError("a node cannot depend on a later layer")

        return self
