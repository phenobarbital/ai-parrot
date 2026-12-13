"""Validated JSON-only WhatIf contracts; no import from whatif.

Canonical Pydantic v2 models for the What-If Scenario Evolution feature
(FEAT-1021, spec revision 0.2, module M1). Every model forbids extra keys,
validates finite JSON values and typed discriminators so malformed input
fails before any mutation is applied to a scenario.
"""
from __future__ import annotations

import math
import re
from datetime import date
from typing import Any, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

# JSON scalar values accepted by the contracts. NaN/Inf are rejected by the
# finite validators below; nested mutable objects are not scalars. JSONValue
# is validated structurally by ``_ensure_finite`` rather than by the type
# system, so it stays a plain ``Any`` alias for pydantic.
JSONScalar = Union[str, int, float, bool, None]
JSONValue = Any

_NON_EMPTY = re.compile(r"\S")
_FORBIDDEN_REF_KEYS = frozenset(
    {
        "code",
        "source",
        "source_code",
        "path",
        "module",
        "import",
        "callable",
        "func",
        "function",
        "digest",
        "code_digest",
        "contract_digest",
    }
)


def _ensure_finite(value: Any, field_name: str) -> Any:
    """Reject NaN/Inf floats recursively; JSON must never carry them."""
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite JSON number, got {value!r}")
    if isinstance(value, list):
        for item in value:
            _ensure_finite(item, field_name)
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{field_name} keys must be strings")
            _ensure_finite(item, field_name)
    return value


def _ensure_non_empty(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not _NON_EMPTY.search(value):
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


class RowFilter(BaseModel):
    """One conjunctive typed row filter; arity validated per operator."""

    model_config = ConfigDict(extra="forbid")

    column: str
    operator: Literal["eq", "in", "gt", "ge", "lt", "le", "is_null"]
    value: Union[JSONScalar, List[JSONScalar]] = None

    @field_validator("column")
    @classmethod
    def _column_non_empty(cls, v: str) -> str:
        return _ensure_non_empty(v, "column")

    @field_validator("value")
    @classmethod
    def _value_finite(cls, v: Any) -> Any:
        return _ensure_finite(v, "value")

    @model_validator(mode="after")
    def _check_arity(self) -> "RowFilter":
        if self.operator == "is_null":
            if self.value is not None:
                raise ValueError("is_null filter takes no value")
        elif self.operator == "in":
            if not isinstance(self.value, list) or not self.value:
                raise ValueError("in filter requires a non-empty list of scalars")
            for item in self.value:
                if isinstance(item, (list, dict)):
                    raise ValueError("in filter values must be scalars")
        else:
            if isinstance(self.value, (list, dict)):
                raise ValueError(f"{self.operator} filter requires a single scalar value")
        return self


class MetricDefinition(BaseModel):
    """Declared metric with explicit aggregation and null policy."""

    model_config = ConfigDict(extra="forbid")

    name: str
    formula: Optional[str] = None
    aggregation: Literal["sum", "mean", "weighted_mean", "ratio_of_sums", "count", "nunique", "last"] = "sum"
    numerator: Optional[str] = None
    denominator: Optional[str] = None
    weight_column: Optional[str] = None
    unit: Optional[str] = None
    currency: Optional[str] = None
    domain: Literal["integer", "real"] = "real"
    null_policy: Literal["error", "skip"] = "error"
    report: bool = True
    horizon_aggregation: Literal["sum", "last", "ratio_of_sums"] = "sum"

    @field_validator("name")
    @classmethod
    def _name_non_empty(cls, v: str) -> str:
        return _ensure_non_empty(v, "name")

    @model_validator(mode="after")
    def _check_aggregation_requirements(self) -> "MetricDefinition":
        if self.aggregation == "ratio_of_sums" or self.horizon_aggregation == "ratio_of_sums":
            if not self.numerator or not self.denominator:
                raise ValueError("ratio_of_sums requires numerator and denominator")
        if self.aggregation == "weighted_mean" and not self.weight_column:
            raise ValueError("weighted_mean requires weight_column")
        return self


class PythonTransformRef(BaseModel):
    """Name/version/params reference only; forbid source code, imports and
    client-supplied digests (AC19)."""

    model_config = ConfigDict(extra="forbid")

    transformer: str
    version: str
    params: Dict[str, JSONValue] = Field(default_factory=dict)
    input_alias: str = "source"
    output: str = "result"

    @field_validator("transformer", "version", "input_alias", "output")
    @classmethod
    def _non_empty(cls, v: str, info: Any) -> str:
        return _ensure_non_empty(v, info.field_name)

    @field_validator("params")
    @classmethod
    def _params_json_only(cls, v: Dict[str, JSONValue]) -> Dict[str, JSONValue]:
        for key in v:
            if key in _FORBIDDEN_REF_KEYS:
                raise ValueError(f"params must not carry code/path/digest key '{key}'")
        _ensure_finite(v, "params")
        return v


class ScenarioAction(BaseModel):
    """Canonical scenario action; field combination validated per operation."""

    model_config = ConfigDict(extra="forbid")

    id: str
    operation: Literal[
        "scale",
        "increment",
        "set_value",
        "insert_rows",
        "remove_rows",
        "scale_proportional",
        "python_transform",
    ]
    where: List[RowFilter] = Field(default_factory=list)
    column: Optional[str] = None
    value: JSONScalar = None
    scope: Literal["per_row", "per_group", "total"] = "per_row"
    group_by: List[str] = Field(default_factory=list)
    allocation: Optional[Literal["equal", "weighted"]] = None
    weight_column: Optional[str] = None
    rows: List[Dict[str, JSONValue]] = Field(default_factory=list)
    effects: Dict[str, str] = Field(default_factory=dict)
    compose: bool = False
    allow_empty: bool = False
    python: Optional[PythonTransformRef] = None

    @field_validator("id")
    @classmethod
    def _id_non_empty(cls, v: str) -> str:
        return _ensure_non_empty(v, "id")

    @field_validator("value")
    @classmethod
    def _value_finite(cls, v: Any) -> Any:
        return _ensure_finite(v, "value")

    @field_validator("rows")
    @classmethod
    def _rows_finite(cls, v: List[Dict[str, JSONValue]]) -> List[Dict[str, JSONValue]]:
        _ensure_finite(v, "rows")
        return v

    @model_validator(mode="after")
    def _check_operation_combination(self) -> "ScenarioAction":
        op = self.operation
        if op == "python_transform":
            if self.python is None:
                raise ValueError("python_transform requires a python reference")
            forbidden = []
            if self.where:
                forbidden.append("where")
            if self.column is not None:
                forbidden.append("column")
            if self.value is not None:
                forbidden.append("value")
            if self.rows:
                forbidden.append("rows")
            if self.effects:
                forbidden.append("effects")
            if self.allocation is not None:
                forbidden.append("allocation")
            if self.group_by:
                forbidden.append("group_by")
            if forbidden:
                raise ValueError(
                    f"python_transform does not accept {', '.join(forbidden)}; "
                    "declare business filters in typed params"
                )
            return self
        if self.python is not None:
            raise ValueError("python reference is only valid for python_transform")
        if op in ("scale", "increment", "set_value"):
            if not self.column:
                raise ValueError(f"{op} requires column")
            if self.value is None:
                raise ValueError(f"{op} requires value")
            if not isinstance(self.value, (int, float)) or isinstance(self.value, bool):
                raise ValueError(f"{op} requires a finite numeric value")
        if op == "scale" and isinstance(self.value, (int, float)) and self.value < 0:
            raise ValueError("scale multiplier must be non-negative")
        if op == "increment":
            if self.scope in ("per_group", "total"):
                if self.allocation is None:
                    raise ValueError("increment with per_group/total scope requires allocation")
                if self.allocation == "weighted" and not self.weight_column:
                    raise ValueError("weighted allocation requires weight_column")
            if self.scope == "per_group" and not self.group_by:
                raise ValueError("per_group scope requires group_by")
        if op == "insert_rows":
            if not self.rows:
                raise ValueError("insert_rows requires at least one row")
        if op == "remove_rows":
            if self.rows:
                raise ValueError("remove_rows selects via where, not rows")
        if op == "scale_proportional":
            if not self.column:
                raise ValueError("scale_proportional requires a driver column")
            if not self.effects:
                raise ValueError("scale_proportional requires explicit effects relations")
        return self


class TransformParameterBinding(BaseModel):
    """Bind one declared numeric parameter to a decision/sample variable."""

    model_config = ConfigDict(extra="forbid")

    variable_id: str
    action_id: str
    parameter: str
    offset: float = 0.0
    coefficient: float = 1.0

    @field_validator("variable_id", "action_id", "parameter")
    @classmethod
    def _non_empty(cls, v: str, info: Any) -> str:
        return _ensure_non_empty(v, info.field_name)

    @field_validator("offset", "coefficient")
    @classmethod
    def _finite(cls, v: float, info: Any) -> float:
        if not math.isfinite(v):
            raise ValueError(f"{info.field_name} must be finite")
        return v


class TransformParameterDomain(BaseModel):
    """Finite host-declared bounds and positive step; candidates can only
    restrict them."""

    model_config = ConfigDict(extra="forbid")

    domain: Literal["integer", "real"] = "real"
    lower: float
    upper: float
    step: float = 1.0

    @field_validator("lower", "upper", "step")
    @classmethod
    def _finite(cls, v: float, info: Any) -> float:
        if not math.isfinite(v):
            raise ValueError(f"{info.field_name} must be finite")
        return v

    @model_validator(mode="after")
    def _check_bounds(self) -> "TransformParameterDomain":
        if self.step <= 0:
            raise ValueError("step must be positive")
        if self.lower > self.upper:
            raise ValueError("lower must not exceed upper")
        if self.domain == "integer":
            for name, bound in (("lower", self.lower), ("upper", self.upper), ("step", self.step)):
                if float(bound) != int(bound):
                    raise ValueError(f"integer domain requires integral {name}")
        return self


class TransformProvenance(BaseModel):
    """Immutable JSON execution identity fixed by the host; never exposes
    Python objects or host paths."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    transformer: str
    version: str
    code_digest: str
    params: Dict[str, JSONValue] = Field(default_factory=dict)
    input_alias: str = "source"
    output: str = "result"
    contract_digest: str
    environment_versions: Dict[str, str] = Field(default_factory=dict)

    @field_validator("action_id", "transformer", "version", "code_digest", "contract_digest")
    @classmethod
    def _non_empty(cls, v: str, info: Any) -> str:
        return _ensure_non_empty(v, info.field_name)

    @field_validator("code_digest", "contract_digest")
    @classmethod
    def _sha256_hex(cls, v: str, info: Any) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", v):
            raise ValueError(f"{info.field_name} must be a SHA-256 hex digest")
        return v

    @field_validator("params")
    @classmethod
    def _params_finite(cls, v: Dict[str, JSONValue]) -> Dict[str, JSONValue]:
        _ensure_finite(v, "params")
        return v


class DecisionVariable(BaseModel):
    """One bounded choice with increment bindings and transform bindings."""

    model_config = ConfigDict(extra="forbid")

    id: str
    domain: Literal["integer", "real"] = "real"
    lower: float
    upper: float
    step: float = 1.0
    bindings: List[Dict[str, JSONValue]] = Field(default_factory=list)
    transform_bindings: List[TransformParameterBinding] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _id_non_empty(cls, v: str) -> str:
        return _ensure_non_empty(v, "id")

    @field_validator("lower", "upper", "step")
    @classmethod
    def _finite(cls, v: float, info: Any) -> float:
        if not math.isfinite(v):
            raise ValueError(f"{info.field_name} must be finite")
        return v

    @model_validator(mode="after")
    def _check_domain_and_bindings(self) -> "DecisionVariable":
        if self.step <= 0:
            raise ValueError("step must be positive")
        if self.lower > self.upper:
            raise ValueError("lower must not exceed upper")
        if self.domain == "integer":
            for name, bound in (("lower", self.lower), ("upper", self.upper), ("step", self.step)):
                if float(bound) != int(bound):
                    raise ValueError(f"integer domain requires integral {name}")
        if not self.bindings and not self.transform_bindings:
            raise ValueError("decision requires at least one binding")
        seen_params = set()
        for tb in self.transform_bindings:
            key = (tb.action_id, tb.parameter)
            if key in seen_params:
                raise ValueError(f"duplicate transform binding on parameter '{tb.parameter}'")
            seen_params.add(key)
        return self


class ExecutionLimits(BaseModel):
    """P2 host limits; positive integers/floats, LLM input can only reduce."""

    model_config = ConfigDict(extra="forbid")

    max_evaluations: int = 10000
    timeout_s: float = 30.0
    max_rows: int = 1000000
    max_input_bytes: int = 268435456
    max_workers: int = 1
    queue_size: int = 4

    @field_validator("max_evaluations", "max_rows", "max_input_bytes", "max_workers", "queue_size")
    @classmethod
    def _positive_int(cls, v: int, info: Any) -> int:
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise ValueError(f"{info.field_name} must be a positive integer")
        return v

    @field_validator("timeout_s")
    @classmethod
    def _positive_finite(cls, v: float) -> float:
        if not math.isfinite(v) or v <= 0:
            raise ValueError("timeout_s must be a positive finite number")
        return v


class TemporalConfig(BaseModel):
    """Monthly calendar and column classification for P3 projection."""

    model_config = ConfigDict(extra="forbid")

    start: date
    end: date
    frequency: Literal["MS"] = "MS"
    entity_key: List[str] = Field(default_factory=list)
    effective_from: Optional[str] = None
    effective_to: Optional[str] = None
    column_kinds: Dict[str, Literal["recurring", "one_time", "stock"]] = Field(default_factory=dict)
    assume_active_for_horizon: bool = False

    @model_validator(mode="after")
    def _check_month_bounds(self) -> "TemporalConfig":
        if self.start.day != 1 or self.end.day != 1:
            raise ValueError("start/end must be month boundaries")
        if self.start >= self.end:
            raise ValueError("start must precede end")
        months = (self.end.year - self.start.year) * 12 + (self.end.month - self.start.month)
        if months > 120:
            raise ValueError("horizon must not exceed 120 months")
        return self


class ScenarioDefinition(BaseModel):
    """Validated schema-versioned definition; rejects unknown operations,
    fields and invalid limits."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    description: str = ""
    dataset_name: Optional[str] = None
    entity_key: List[str] = Field(default_factory=list)
    granularity: Optional[str] = None
    mode: Literal["simulate", "optimize", "auto"] = "auto"
    metrics: List[MetricDefinition] = Field(default_factory=list)
    actions: List[ScenarioAction] = Field(default_factory=list)
    decisions: List[DecisionVariable] = Field(default_factory=list)
    assumptions: Dict[str, JSONScalar] = Field(default_factory=dict)
    temporal: Optional[TemporalConfig] = None

    @field_validator("assumptions")
    @classmethod
    def _assumptions_finite(cls, v: Dict[str, JSONScalar]) -> Dict[str, JSONScalar]:
        _ensure_finite(v, "assumptions")
        return v

    @model_validator(mode="after")
    def _check_references(self) -> "ScenarioDefinition":
        action_ids = [a.id for a in self.actions]
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("action ids must be unique")
        decision_ids = [d.id for d in self.decisions]
        if len(decision_ids) != len(set(decision_ids)):
            raise ValueError("decision ids must be unique")
        id_set = set(action_ids) | set(decision_ids)
        for decision in self.decisions:
            for tb in decision.transform_bindings:
                if tb.action_id not in action_ids:
                    raise ValueError(f"transform binding references unknown action '{tb.action_id}'")
                if tb.variable_id != decision.id and tb.variable_id not in id_set:
                    raise ValueError(f"transform binding references unknown variable '{tb.variable_id}'")
        return self


class MetricDelta(BaseModel):
    """JSON-safe per-metric delta; undefined values are None with a reason."""

    model_config = ConfigDict(extra="forbid")

    baseline: Optional[float] = None
    value: Optional[float] = None
    change: Optional[float] = None
    pct_change: Optional[float] = None
    unit: Optional[str] = None
    currency: Optional[str] = None
    valid_count: int = 0
    omitted_count: int = 0
    reason: Optional[str] = None

    @field_validator("baseline", "value", "change", "pct_change")
    @classmethod
    def _finite(cls, v: Optional[float], info: Any) -> Optional[float]:
        if v is not None and not math.isfinite(v):
            raise ValueError(f"{info.field_name} must be finite or null")
        return v

    @field_validator("valid_count", "omitted_count")
    @classmethod
    def _non_negative(cls, v: int, info: Any) -> int:
        if v < 0:
            raise ValueError(f"{info.field_name} must be non-negative")
        return v


class ConstraintEvaluation(BaseModel):
    """One constraint outcome; undefined never silently passes."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    scope: str = "overall"
    period: Optional[date] = None
    status: Literal["satisfied", "violated", "undefined"]
    actual: Optional[float] = None
    limit: Optional[float] = None
    reason: Optional[str] = None

    @field_validator("metric")
    @classmethod
    def _metric_non_empty(cls, v: str) -> str:
        return _ensure_non_empty(v, "metric")

    @field_validator("actual", "limit")
    @classmethod
    def _finite(cls, v: Optional[float], info: Any) -> Optional[float]:
        if v is not None and not math.isfinite(v):
            raise ValueError(f"{info.field_name} must be finite or null")
        return v


class ScenarioSummary(BaseModel):
    """JSON-safe execution and feasibility result; never serializes a
    dataframe or a non-finite float."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    scenario_id: str
    run_id: str
    revision: int = 0
    baseline_fingerprint: Optional[str] = None
    execution_status: Literal[
        "completed", "limit_reached", "no_feasible_candidate", "failed"
    ] = "completed"
    feasible: Optional[bool] = None
    search_complete: bool = True
    optimal: bool = False
    metrics: Dict[str, MetricDelta] = Field(default_factory=dict)
    constraints: List[ConstraintEvaluation] = Field(default_factory=list)
    actions_requested: int = 0
    actions_applied: int = 0
    actions_rejected: int = 0
    assumptions: Dict[str, JSONScalar] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    evaluations: int = 0
    elapsed_s: Optional[float] = None
    result_dataset: Optional[str] = None
    projection_dataset: Optional[str] = None
    transforms: List[TransformProvenance] = Field(default_factory=list)

    @field_validator("scenario_id", "run_id")
    @classmethod
    def _non_empty(cls, v: str, info: Any) -> str:
        return _ensure_non_empty(v, info.field_name)

    @field_validator("revision", "actions_requested", "actions_applied", "actions_rejected", "evaluations")
    @classmethod
    def _non_negative(cls, v: int, info: Any) -> int:
        if v < 0:
            raise ValueError(f"{info.field_name} must be non-negative")
        return v

    @field_validator("elapsed_s")
    @classmethod
    def _elapsed_finite(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and (not math.isfinite(v) or v < 0):
            raise ValueError("elapsed_s must be a non-negative finite number or null")
        return v

    @field_validator("assumptions")
    @classmethod
    def _assumptions_finite(cls, v: Dict[str, JSONScalar]) -> Dict[str, JSONScalar]:
        _ensure_finite(v, "assumptions")
        return v
