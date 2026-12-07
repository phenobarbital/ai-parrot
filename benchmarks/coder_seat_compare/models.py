"""Result models of the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ArmName = Literal["reference", "ergo", "codex", "agy"]


class ArmRun(BaseModel):
    """How one arm ran. Unknown usage is ``None``, never zero (AC11)."""

    model_config = ConfigDict(extra="forbid")

    arm: ArmName
    model: Optional[str] = None
    launched: bool
    failure_reason: Optional[str] = None
    elapsed_ms: Optional[int] = None
    turns: Optional[int] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    cost_usd: Optional[float] = None


class Score(BaseModel):
    """Executed-check results for one candidate."""

    model_config = ConfigDict(extra="forbid")

    arm: str
    tests_passed: int = Field(ge=0)
    tests_total: int = Field(ge=0)
    lint_clean: bool
    changed_lines: int = Field(ge=0)
    deterministic_pass: bool


class Verdict(BaseModel):
    """The judge's blind ranking; ``label_map`` is attached only after the judge answered."""

    model_config = ConfigDict(extra="forbid")

    ranking: list[str]
    notes: dict[str, str] = Field(default_factory=dict)
    label_map: dict[str, str] = Field(default_factory=dict)


class CompareReport(BaseModel):
    """Everything written to results.json."""

    model_config = ConfigDict(extra="forbid")

    task_sha256: str
    seed: int
    runs: list[ArmRun]
    scores: list[Score]
    verdict: Optional[Verdict] = None
    limits: list[str] = Field(default_factory=list)
