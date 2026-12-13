"""Strict configuration boundary for the company ontology example."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class CompanyAgentConfig(BaseModel):
    """Non-secret configuration for the company ontology example."""

    model_config = ConfigDict(extra="forbid")

    graph_root: Path
    tenant_id: str
    mode: Literal["demo", "connected"]
    llm: str
    demo_principals: dict[str, str] = Field(default_factory=dict)

    @field_validator("tenant_id")
    @classmethod
    def _validate_tenant_id(cls, value: str) -> str:
        """Reject empty and whitespace-only tenant identifiers."""
        if not value.strip():
            raise ValueError("tenant_id must be a non-empty string")
        return value

    @field_validator("demo_principals", mode="before")
    @classmethod
    def _parse_demo_principals(cls, value: Any) -> Any:
        """Accept ``None``, a mapping, or the ``"35:E001,42:E002"`` environment form.

        Raises:
            ValueError: If a pair lacks either side or a host user id is repeated.
        """
        if value is None:
            return {}
        if not isinstance(value, str):
            return value
        mapping: dict[str, str] = {}
        for pair in value.split(","):
            if not pair.strip():
                continue
            user_id, separator, employee = pair.partition(":")
            user_id, employee = user_id.strip(), employee.strip()
            if not separator or not user_id or not employee:
                raise ValueError("demo_principals entries must look like <host user id>:<seed employee>")
            if user_id in mapping:
                raise ValueError("demo_principals repeats a host user id")
            mapping[user_id] = employee
        return mapping

    @model_validator(mode="after")
    def _demo_principals_only_in_demo(self) -> "CompanyAgentConfig":
        """Refuse the demo identity mapping outside demo mode."""
        if self.demo_principals and self.mode != "demo":
            raise ValueError("demo_principals is only allowed in demo mode")
        return self


__all__ = ["CompanyAgentConfig"]
