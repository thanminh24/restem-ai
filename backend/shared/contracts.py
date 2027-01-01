"""Shared primitives for versioned service and API contracts."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator


def _to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part.capitalize() for part in tail)


class ContractModel(BaseModel):
    """Strict immutable model with lower-camel-case JSON field names."""

    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        extra="forbid",
        frozen=True,
        protected_namespaces=(),
        strict=True,
    )


class TimestampedContractModel(ContractModel):
    """Contract model that rejects timestamps without an explicit timezone."""

    @field_validator("*", mode="after")
    @classmethod
    def require_timezone_on_datetimes(cls, value: object) -> object:
        if isinstance(value, datetime) and value.tzinfo is None:
            raise ValueError("timestamps must include a timezone")
        return value
