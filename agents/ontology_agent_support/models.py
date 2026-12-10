"""Strict data boundaries for the company ontology example."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from parrot.knowledge.ontology.schema import AuthorizationSpec, ToolCallSpec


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


_NULL_WORDS = frozenset({"", "null", "none"})


def _blank_to_none(value: Any) -> Any:
    """Return None for a str that is empty or a literal null word, else the value unchanged."""
    if isinstance(value, str) and value.strip().strip("_:<>[]()\"'").strip().lower() in _NULL_WORDS:
        return None
    return value


class CompanyArguments(BaseModel):
    """Typed arguments validated before a company operation executes."""

    model_config = ConfigDict(extra="forbid")

    employee_id: str | None = Field(
        default=None,
        pattern=r"^E[0-9]{3}$",
        description="Employee id such as E001, only when the query names one (labor_records, employee_profile).",
    )
    department: str | None = Field(default=None, description="Department name (employees_by_department only).")
    start_date: date | None = Field(
        default=None,
        description=(
            "First day of the period as ISO YYYY-MM-DD, taken from the query. Required by every finance_* and "
            "jira_* operation; optional for labor_records."
        ),
    )
    end_date: date | None = Field(
        default=None,
        description=(
            "Last day of the period as ISO YYYY-MM-DD, taken from the query (31 January -> 2026-01-31). "
            "Required by every finance_* and jira_* operation; optional for labor_records."
        ),
    )
    project: str | None = Field(
        default=None,
        description="Jira project key such as NAV (real Jira), or DEMO and OPS (demo mode); jira_* only.",
    )
    record_kind: Literal["contracts", "time_entries", "leave_balances", "absences"] | None = Field(
        default=None,
        description="Kind of labor record. Only for labor_records; leave empty for every other operation.",
    )

    @model_validator(mode="before")
    @classmethod
    def _blank_strings_to_none(cls, data: Any) -> Any:
        """Map str values that are empty after strip() to None (dict input only).

        Everything else passes through to the existing field validation unchanged.
        """
        if not isinstance(data, dict):
            return data
        return {key: _blank_to_none(value) for key, value in data.items()}

    @model_validator(mode="after")
    def _validate_date_range(self) -> "CompanyArguments":
        """Require an ordered date range when both endpoints are supplied."""
        if self.start_date is not None and self.end_date is not None and self.start_date > self.end_date:
            raise ValueError("start_date must be on or before end_date")
        return self


class CompanySelection(BaseModel):
    """One catalog operation, a clarification, the capability listing or the caller's identity, by ``decision``."""

    model_config = ConfigDict(extra="forbid")

    decision: Literal["operation", "clarification", "capabilities", "identity"]
    operation_id: str | None = None
    arguments: CompanyArguments
    clarification: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _null_words_to_none(cls, data: Any) -> Any:
        """Map blank / literal "null" strings on the optional sides to None (dict input only)."""
        if not isinstance(data, dict):
            return data
        return {
            key: _blank_to_none(value) if key in {"operation_id", "clarification"} else value
            for key, value in data.items()
        }

    @model_validator(mode="after")
    def _validate_decision(self) -> "CompanySelection":
        """Keep only the side ``decision`` names; reject an empty named side."""
        operation_id = self.operation_id.strip() if self.operation_id is not None else ""
        clarification = self.clarification.strip() if self.clarification is not None else ""
        if self.decision == "operation":
            if not operation_id:
                raise ValueError("decision 'operation' requires a non-empty operation_id")
            self.operation_id, self.clarification = operation_id, None
        elif self.decision in {"capabilities", "identity"}:
            self.operation_id, self.clarification = None, None
        else:
            if not clarification:
                raise ValueError("decision 'clarification' requires a non-empty clarification")
            self.operation_id, self.clarification = None, clarification
        return self


class CompanyPolicy(BaseModel):
    """Validated graph policy whose allowlists never come from the LLM."""

    model_config = ConfigDict(extra="forbid")

    policy_id: str
    chapter: Literal["finance", "hr", "labor", "operations"]
    operation_id: str
    revision: int = Field(ge=1)
    enabled: bool
    knowledge_ids: list[str]
    skill_names: list[str]
    authorization: AuthorizationSpec
    steps: list[ToolCallSpec] = Field(max_length=3)
    dataset_names: list[str]
    projects: list[str]
    max_rows: int = Field(ge=1, le=1000)

    @field_validator("policy_id", "operation_id")
    @classmethod
    def _validate_required_identifier(cls, value: str) -> str:
        """Reject empty identifiers at the persisted policy boundary."""
        if not value.strip():
            raise ValueError("policy identifiers must be non-empty")
        return value


class CompanyExecution(BaseModel):
    """Internal company-operation result with provenance and safe errors."""

    model_config = ConfigDict(extra="forbid")

    state: Literal["ok", "denied", "ambiguous", "auth_required", "tool_failed"]
    policy_id: str | None
    revision: int | None = Field(ge=1)
    sources: list[str]
    result: dict[str, Any]
    error: str | None = None
    clarification: str | None = None
    auth_prompt: dict[str, Any] | None = None


__all__ = [
    "CompanyAgentConfig",
    "CompanyArguments",
    "CompanyExecution",
    "CompanyPolicy",
    "CompanySelection",
]
