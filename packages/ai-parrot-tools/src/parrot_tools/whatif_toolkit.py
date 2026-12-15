"""
WhatIf Toolkit — scoped, versioned What-If scenario analysis.

Provides 10 focused tools for incremental scenario building:
  1. describe_scenario — create & validate a scenario
  2. add_actions — add possible actions to a scenario
  3. set_constraints — set optimization objectives/constraints
  4. simulate — execute the scenario via WhatIfDSL
  5. quick_impact — fast-path for simple single-action queries
  6. compare_scenarios — side-by-side comparison of solved scenarios
  7. get_scenario — read an authorized definition/revision/summary
  8. clone_scenario — copy a definition and its immutable base
  9. list_transformers — discover host-authorized curated transforms
 10. analyze_scenario — run bounded statistical analysis on a scenario

State is scoped by the trusted host context ``(tenant, memory_key_id,
user_id, session_id)``, versioned by ``definition_revision`` with
compare-and-swap edits, and bounded by retention quotas (spec FEAT-1021 M5).

The CPU dispatch seam ``_dispatch_solve`` hands each run to the private
``ScenarioRuntime`` (``whatif_runtime``): one dedicated ``spawn`` process per
job, bounded queue, real cancellation/deadline and cleanup on ``_close``.
"""

import hashlib
import inspect
import json
import logging
import math
import platform
import re
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Tuple, Union

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parrot_tools.toolkit import AbstractToolkit
from parrot_tools.whatif import (
    CuratedTransformRegistration,
    DerivedMetric,
    WhatIfObjective,
    WhatIfConstraint,
    WhatIfAction,
    WhatIfDSL,
    MetricsCalculator,
    ScenarioResult,
)
from parrot_tools.whatif_models import (
    ExecutionLimits,
    MetricDelta,
    ScenarioAction,
    ScenarioDefinition,
    ScenarioSummary,
    TransformProvenance,
)
from parrot_tools.whatif_runtime import ScenarioRuntime, _apply_goals, _configure_actions

Scope = Tuple[str, str, str, str]

_CODE_PREFIX = re.compile(r"^([A-Z][A-Z_]+):\s*(.*)$", re.DOTALL)
_OUTPUT_FORMATS = ("text", "structured")


# ===== Errors =====


class WhatIfToolkitError(ValueError):
    """Coded toolkit failure: stable ``code``, offending ``field`` and explanation.

    Text-mode tools raise it (it is a ``ValueError``); ``structured`` tools
    return :meth:`as_dict` instead. Messages never carry data rows, code or
    host paths.
    """

    def __init__(self, code: str, message: str, field: Optional[str] = None, stage: str = "validate"):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.field = field
        self.stage = stage

    def as_dict(self) -> Dict[str, Any]:
        """Return the structured error envelope."""
        return {"status": "error", "error": {"code": self.code, "field": self.field, "message": self.message}}


def _coded(
    exc: Exception, default_code: str, field: Optional[str] = None, stage: str = "validate"
) -> WhatIfToolkitError:
    """Convert a ``CODE: text`` ValueError (or any error) into a toolkit error."""
    if isinstance(exc, WhatIfToolkitError):
        return exc
    match = _CODE_PREFIX.match(str(exc))
    if match:
        return WhatIfToolkitError(match.group(1), match.group(2), field=field, stage=stage)
    return WhatIfToolkitError(default_code, str(exc), field=field, stage=stage)


def _finite(value: Any) -> Optional[float]:
    """Return ``value`` as a finite float, else ``None``."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _fmt(value: Optional[float], spec: str = ",.2f") -> str:
    """Format a number, rendering undefined values as ``n/a`` (never zero)."""
    return "n/a" if value is None else format(value, spec)


# ===== Retention policy =====


class RetentionPolicy(BaseModel):
    """Host-configurable retention quotas (defaults from spec §3)."""

    model_config = ConfigDict(extra="forbid")

    max_scenarios: int = Field(default=100, gt=0)
    max_runs_per_scenario: int = Field(default=20, gt=0)
    max_bytes: int = Field(default=256 * 1024 * 1024, gt=0)
    ttl_s: float = Field(default=3600.0, gt=0)


# ===== Internal State =====


class RunRecord(BaseModel):
    """One immutable execution of one definition revision (never overwritten)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    run_id: str
    revision: int
    definition_fingerprint: str
    summary: Dict[str, Any] = Field(default_factory=dict)
    result_name: Optional[str] = None
    registered: bool = False
    nbytes: int = 0
    created_at: datetime = Field(default_factory=datetime.now)
    result: Any = Field(default=None, exclude=True)
    dm: Any = Field(default=None, exclude=True)
    pandas_tool: Any = Field(default=None, exclude=True)


class ScenarioState(BaseModel):
    """Internal state for a scenario being built incrementally."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str
    description: str
    df_name: str
    df: pd.DataFrame
    derived_metrics: List[DerivedMetric] = Field(default_factory=list)
    actions: List[Any] = Field(default_factory=list)
    objectives: List[Any] = Field(default_factory=list)
    constraints: List[Any] = Field(default_factory=list)
    result: Optional[Any] = None
    created_at: datetime = Field(default_factory=datetime.now)
    scope: Tuple[str, str, str, str] = ("", "", "", "")
    definition_revision: int = 1
    solved_revision: Optional[int] = None
    base_fingerprint: str = ""
    definition_fingerprint: str = ""
    metadata: Dict[str, Any] = Field(default_factory=dict)
    definition: Optional[ScenarioDefinition] = None
    canonical_actions: List[ScenarioAction] = Field(default_factory=list)
    transforms: List[TransformProvenance] = Field(default_factory=list)
    runs: List[RunRecord] = Field(default_factory=list)
    revisions: Dict[int, Dict[str, Any]] = Field(default_factory=dict)
    active_runs: int = 0
    origin_dm: Any = Field(default=None, exclude=True)
    origin_pandas: Any = Field(default=None, exclude=True)

    @property
    def is_ready(self) -> bool:
        """Scenario has at least one action (or decision) defined."""
        has_decisions = bool(self.definition is not None and self.definition.decisions)
        return len(self.actions) + len(self.canonical_actions) > 0 or has_decisions

    @property
    def is_solved(self) -> bool:
        """The CURRENT definition revision has been simulated."""
        return self.result is not None and self.solved_revision == self.definition_revision


@dataclass
class _Snapshot:
    """Reference-counted immutable base frame, deduplicated by fingerprint."""

    df: pd.DataFrame
    nbytes: int
    refs: int = 1


@dataclass(frozen=True)
class _Job:
    """Trusted context captured once per tool call, before any ``await``."""

    scope: Scope
    dm: Any
    pandas_tool: Any
    allowed: FrozenSet[str]
    authorized: Mapping[str, CuratedTransformRegistration]


@dataclass
class _Outcome:
    """Everything the text/structured renderers need from one run."""

    state: ScenarioState
    run: RunRecord
    summary: ScenarioSummary
    result: ScenarioResult


# ===== Pydantic Input Schemas =====


class DescribeScenarioInput(BaseModel):
    """Input for describe_scenario tool."""

    df_name: str = Field(description="Name or alias of the dataset to analyze")
    scenario_description: str = Field(description="Natural language description of the scenario")
    derived_metrics: List[DerivedMetric] = Field(
        default_factory=list,
        description="Calculated metrics (e.g., ebitda = revenue - expenses)",
    )


class AddActionsInput(BaseModel):
    """Input for add_actions tool."""

    scenario_id: str = Field(description="Scenario ID from describe_scenario")
    actions: List[WhatIfAction] = Field(description="Actions to add to the scenario")


class SetConstraintsInput(BaseModel):
    """Input for set_constraints tool."""

    scenario_id: str = Field(description="Scenario ID from describe_scenario")
    objectives: List[WhatIfObjective] = Field(
        default_factory=list,
        description="Optimization objectives (minimize, maximize, target)",
    )
    constraints: List[WhatIfConstraint] = Field(
        default_factory=list,
        description="Constraints to respect (max_change, min_value, max_value, ratio)",
    )


class SimulateInput(BaseModel):
    """Input for simulate tool."""

    scenario_id: str = Field(description="Scenario ID from describe_scenario")
    algorithm: str = Field(default="greedy", description="Algorithm: 'greedy' or 'genetic'")
    max_actions: int = Field(default=5, description="Maximum actions to apply")


class QuickImpactInput(BaseModel):
    """Input for quick_impact tool -- the simple fast-path."""

    df_name: str = Field(description="Name or alias of the dataset")
    action_description: str = Field(
        description="Natural language: 'remove Belkin', 'increase visits by 30%', 'close North region'"
    )
    action_type: str = Field(
        description="Type: exclude_values, scale_entity, adjust_metric, scale_proportional, close_region"
    )
    target: str = Field(description="Column or entity to act on")
    parameters: Dict[str, Any] = Field(default_factory=dict, description="Action-specific parameters")


class CompareScenariosInput(BaseModel):
    """Input for compare_scenarios tool."""

    scenario_ids: List[str] = Field(
        description="Two or more scenario IDs to compare side by side",
        min_length=2,
    )


# ===== System Prompt =====


WHATIF_TOOLKIT_SYSTEM_PROMPT = """
## What-If Scenario Analysis Toolkit

You have access to a what-if scenario analysis toolkit with these tools:

### Quick Analysis (use for simple questions):
- **quick_impact**: For simple "what if we remove/change X?" questions.
  One call, immediate result. No setup needed. It also creates a queryable
  scenario and returns both scenario and run IDs.

### Full Scenario Analysis (use for complex optimization):
1. **describe_scenario**: Start here. Provide dataset name and description.
   Returns scenario_id and dataset info for planning.
2. **add_actions**: Add possible actions to the scenario.
3. **set_constraints**: (Optional) Add objectives and constraints for optimization.
4. **simulate**: Run the simulation. Returns comparison table.
5. **compare_scenarios**: Compare two or more simulated scenarios.
6. **get_scenario** / **clone_scenario**: Read a scenario's definition and
   revision, or copy it onto the same immutable base.
7. **list_transformers**: Discover the curated Python transformations the host
   authorized for this session (names, versions, parameter schemas).
8. **analyze_scenario**: Run sensitivity, reproducible Monte Carlo, or bounded
   threshold analysis against an explicit base/result source.

### Decision Guide:
- "What if we remove X?" -> quick_impact
- "What if we increase X by Y%?" -> quick_impact
- "How can we optimize X without hurting Y?" -> full workflow (describe -> add_actions -> set_constraints -> simulate)
- "Compare scenario A vs B" -> compare_scenarios

Use ``mode="simulate"`` for fixed actions and ``mode="optimize"`` only when
the user supplied an objective or decision. Do not invent missing units,
entity keys, dates, rates, or other business assumptions: ask for them or
report them explicitly. Call ``list_transformers`` before proposing a curated
Python transform; an empty list means the current session authorizes none.

Pass the revision you last saw as expected_revision when editing or simulating:
a STALE_REVISION error means the scenario changed meanwhile.
""".strip()


# ===== Toolkit =====


class WhatIfToolkit(AbstractToolkit):
    """What-If scenario analysis toolkit for simulating hypothetical changes on datasets."""

    name = "whatif"
    description = "What-If scenario analysis toolkit"
    exclude_tools = ("start", "stop", "cleanup")

    def __init__(
        self,
        dataset_manager: Optional[Any] = None,
        pandas_tool: Optional[Any] = None,
        *,
        dataset_manager_provider: Optional[Callable[[], Any]] = None,
        pandas_tool_provider: Optional[Callable[[], Any]] = None,
        scope_provider: Optional[Callable[[], Tuple[Any, Any, Any, Any]]] = None,
        transform_catalog_factory: Optional[Callable[[], Mapping[str, CuratedTransformRegistration]]] = None,
        allowed_transformers_provider: Optional[Callable[[], FrozenSet[str]]] = None,
        execution_limits: Optional[ExecutionLimits] = None,
        retention: Optional[RetentionPolicy] = None,
        clock: Optional[Callable[[], float]] = None,
        **kwargs: Any,
    ):
        """Host-only providers/factory; default deny transforms and reject factories incompatible with spawn.

        Args:
            dataset_manager: Optional fixed catalog.
            pandas_tool: Optional fixed pandas REPL tool.
            dataset_manager_provider: Resolved on EVERY call (live agent catalog).
            pandas_tool_provider: Resolved on EVERY call.
            scope_provider: Returns ``(tenant, memory_key_id, user_id, session_id)``;
                defaults to the host ContextVars. Never a tool argument.
            transform_catalog_factory: Importable module-level zero-argument
                function returning ``{name: CuratedTransformRegistration}``.
            allowed_transformers_provider: Names enabled in the current scope;
                without it zero transformers are enabled.
            execution_limits: Host execution limits forwarded to the solver.
            retention: Quotas; defaults to 100 scenarios, 20 runs, 256 MiB, 3600 s.
            clock: Monotonic clock (injectable for tests).
        """
        super().__init__(**kwargs)
        for label, provider in (
            ("dataset_manager_provider", dataset_manager_provider),
            ("pandas_tool_provider", pandas_tool_provider),
            ("scope_provider", scope_provider),
            ("allowed_transformers_provider", allowed_transformers_provider),
        ):
            if provider is not None and not callable(provider):
                raise WhatIfToolkitError("INVALID_TRANSFORM_CONFIG", f"{label} must be callable", field=label)
        if transform_catalog_factory is not None:
            self._validate_factory(transform_catalog_factory)
        self._dm = dataset_manager
        self._pandas = pandas_tool
        self._dm_provider = dataset_manager_provider
        self._pandas_provider = pandas_tool_provider
        self._scope_provider = scope_provider
        self._catalog_factory = transform_catalog_factory
        self._allowed_provider = allowed_transformers_provider
        self._limits = execution_limits or ExecutionLimits()
        self._runtime = ScenarioRuntime(self._limits, transform_catalog_factory=transform_catalog_factory)
        self._retention = retention or RetentionPolicy()
        self._clock: Callable[[], float] = clock or time.monotonic
        self._instance_id = uuid.uuid4().hex
        self._scenarios: Dict[str, ScenarioState] = {}
        self._snapshots: Dict[Tuple[Scope, str], _Snapshot] = {}
        self._last_used: Dict[Scope, float] = {}
        self._counter: int = 0
        self._parent_agent: Optional[Any] = None

    # ------------------------------------------------------------------
    # Host-provider resolution (every call, captured before any await)
    # ------------------------------------------------------------------

    @staticmethod
    def _validate_factory(factory: Any) -> None:
        """Reject lambdas, closures and anything a spawned child cannot re-import."""
        qualname = getattr(factory, "__qualname__", "")
        module_name = getattr(factory, "__module__", None)
        problem = None
        if not callable(factory) or not qualname or not module_name:
            problem = "transform_catalog_factory must be an importable module-level function"
        elif "<lambda>" in qualname or "<locals>" in qualname:
            problem = "transform_catalog_factory must not be a lambda or closure"
        else:
            target: Any = sys.modules.get(module_name)
            for part in qualname.split("."):
                target = getattr(target, part, None)
            if target is not factory:
                problem = "transform_catalog_factory cannot be rebuilt by import"
        if problem:
            raise WhatIfToolkitError("INVALID_TRANSFORM_CONFIG", problem, field="transform_catalog_factory")

    def _current_scope(self) -> Scope:
        """Trusted scope from the host; a private namespace without any context."""
        if self._scope_provider is not None:
            values = tuple(self._scope_provider())
            if len(values) != 4:
                raise WhatIfToolkitError("INVALID_SCOPE", "scope provider must return four values", field="scope")
            return tuple("" if v is None else str(v) for v in values)  # type: ignore[return-value]
        from parrot.observability.context import (
            current_memory_key_id,
            current_session_id,
            current_tenant,
            current_user_id,
        )

        values = (
            current_tenant.get(),
            current_memory_key_id.get(),
            current_user_id.get(),
            current_session_id.get(),
        )
        if all(v is None for v in values):
            return ("", "", "", f"instance:{self._instance_id}")
        return tuple("" if v is None else str(v) for v in values)  # type: ignore[return-value]

    def _agent_manager(self) -> Any:
        """The live catalog the parent agent owns (PandasAgent keeps it private)."""
        for attr in ("_dataset_manager", "dataset_manager"):
            candidate = getattr(self._parent_agent, attr, None)
            if candidate is not None:
                return candidate
        return None

    def _current_dm(self) -> Any:
        """The catalog for THIS call: provider, fixed manager, then the agent's."""
        if self._dm_provider is not None:
            provided = self._dm_provider()
            if provided is not None:
                return provided
        return self._dm if self._dm is not None else self._agent_manager()

    def _current_pandas(self) -> Any:
        """The pandas REPL tool for THIS call."""
        if self._pandas_provider is not None:
            provided = self._pandas_provider()
            if provided is not None:
                return provided
        if self._pandas is not None:
            return self._pandas
        getter = getattr(self._parent_agent, "_get_python_pandas_tool", None)
        if callable(getter):
            try:
                return getter()
            except Exception:  # noqa: BLE001 - optional integration
                return None
        return None

    def _allowed_names(self) -> FrozenSet[str]:
        """Names enabled in the current scope; fail closed on any provider error."""
        if self._allowed_provider is None:
            return frozenset()
        try:
            return frozenset(str(name) for name in self._allowed_provider())
        except Exception as exc:  # noqa: BLE001 - authorization fails closed
            self.logger.warning("WhatIfToolkit: allowed_transformers_provider failed: %s", type(exc).__name__)
            return frozenset()

    def _load_catalog(self, allowed: FrozenSet[str]) -> Dict[str, CuratedTransformRegistration]:
        """Run the host factory once per job; keep only authorized, well-formed entries."""
        if not allowed or self._catalog_factory is None:
            return {}
        try:
            catalog = dict(self._catalog_factory())
        except Exception as exc:  # noqa: BLE001 - curated code may fail
            self.logger.warning("WhatIfToolkit: transform catalog factory failed: %s", type(exc).__name__)
            return {}
        return {
            name: registration
            for name, registration in catalog.items()
            if name in allowed and isinstance(registration, CuratedTransformRegistration) and registration.name == name
        }

    async def _begin_job(self) -> _Job:
        """Capture scope, catalogs and authorization together, then touch the scope."""
        await self._expire_idle()
        scope = self._current_scope()
        allowed = self._allowed_names()
        job = _Job(
            scope=scope,
            dm=self._current_dm(),
            pandas_tool=self._current_pandas(),
            allowed=allowed,
            authorized=self._load_catalog(allowed),
        )
        self._last_used[scope] = self._clock()
        return job

    def _generate_id(self) -> str:
        """Generate a unique scenario ID (``sc_<uuid>``)."""
        self._counter += 1
        while True:
            candidate = f"sc_{uuid.uuid4().hex[:12]}"
            if candidate not in self._scenarios:
                return candidate

    # ------------------------------------------------------------------
    # Scoped lookup, CAS, retention
    # ------------------------------------------------------------------

    def _get_state(self, job: _Job, scenario_id: str) -> ScenarioState:
        """Fetch a scenario of the captured scope; foreign ones do not exist."""
        state = self._scenarios.get(scenario_id)
        if state is None or state.scope != job.scope:
            visible = [sid for sid, other in self._scenarios.items() if other.scope == job.scope]
            raise WhatIfToolkitError(
                "SCENARIO_NOT_FOUND",
                f"Scenario '{scenario_id}' not found. Available: {visible}",
                field="scenario_id",
            )
        return state

    def _solved_results(self) -> Dict[str, ScenarioResult]:
        """Current results retained for the caller's scope (a new mapping on every call)."""
        scope = self._current_scope()
        return {
            state.id: state.result
            for state in self._scenarios.values()
            if state.scope == scope and state.result is not None
        }

    @staticmethod
    def _check_revision(state: ScenarioState, expected: Optional[int]) -> None:
        """Compare-and-swap guard for edits and runs."""
        if expected is None:
            return
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise WhatIfToolkitError(
                "INVALID_ACTION", "expected_revision must be an integer", field="expected_revision"
            )
        if expected != state.definition_revision:
            raise WhatIfToolkitError(
                "STALE_REVISION",
                f"Scenario '{state.id}' is at revision {state.definition_revision}, expected {expected}.",
                field="expected_revision",
            )

    def _scope_bytes(self, scope: Scope) -> int:
        """Retained snapshot + result bytes of one scope."""
        total = sum(snap.nbytes for (snap_scope, _), snap in self._snapshots.items() if snap_scope == scope)
        for state in self._scenarios.values():
            if state.scope == scope:
                total += sum(run.nbytes for run in state.runs)
        return total

    def _ensure_capacity(self, scope: Scope, extra_bytes: int = 0, new_scenarios: int = 0) -> None:
        """Reject growth past the quotas; never evict anything active."""
        if new_scenarios:
            count = sum(1 for state in self._scenarios.values() if state.scope == scope)
            if count + new_scenarios > self._retention.max_scenarios:
                raise WhatIfToolkitError(
                    "RESOURCE_LIMIT", f"scenario quota of {self._retention.max_scenarios} reached", field="scenarios"
                )
        if extra_bytes and self._scope_bytes(scope) + extra_bytes > self._retention.max_bytes:
            raise WhatIfToolkitError("RESOURCE_LIMIT", "retained snapshot/result byte quota exceeded", field="bytes")

    @staticmethod
    def _nbytes(df: pd.DataFrame) -> int:
        return int(df.memory_usage(index=True, deep=True).sum())

    @staticmethod
    def _frame_fingerprint(df: pd.DataFrame, metadata: Mapping[str, Any]) -> str:
        """SHA-256 over values, index/key, schema/dtypes and unit/granularity metadata."""
        if df.columns.duplicated().any():
            raise WhatIfToolkitError("INVALID_BASE", "duplicated column names are not supported", field="df_name")
        for column in df.columns:
            if df[column].dtype == object:
                for cell in df[column].tolist():
                    if not pd.api.types.is_scalar(cell) and cell is not None:
                        raise WhatIfToolkitError(
                            "INVALID_BASE",
                            f"column '{column}' holds nested mutable objects; only scalar columns are supported",
                            field=str(column),
                        )
        digest = hashlib.sha256()
        digest.update(
            json.dumps(
                {
                    "columns": [[str(column), str(df[column].dtype)] for column in df.columns],
                    "index_names": [None if n is None else str(n) for n in df.index.names],
                    "index_dtype": str(df.index.dtype),
                    "metadata": metadata,
                },
                sort_keys=True,
                default=str,
            ).encode()
        )
        digest.update(pd.util.hash_pandas_object(df, index=True).to_numpy().tobytes())
        return digest.hexdigest()

    def _acquire_snapshot(
        self, scope: Scope, df: pd.DataFrame, metadata: Mapping[str, Any]
    ) -> Tuple[str, pd.DataFrame]:
        """Fingerprint ``df`` and return the deduplicated, reference-counted snapshot."""
        fingerprint = self._frame_fingerprint(df, metadata)
        key = (scope, fingerprint)
        snapshot = self._snapshots.get(key)
        if snapshot is None:
            nbytes = self._nbytes(df)
            self._ensure_capacity(scope, extra_bytes=nbytes)
            snapshot = _Snapshot(df=df.copy(deep=True), nbytes=nbytes, refs=1)
            self._snapshots[key] = snapshot
        else:
            snapshot.refs += 1
        return fingerprint, snapshot.df

    def _release_snapshot(self, state: ScenarioState) -> None:
        """Drop one reference; free the frame once nothing uses it."""
        key = (state.scope, state.base_fingerprint)
        snapshot = self._snapshots.get(key)
        if snapshot is None:
            return
        snapshot.refs -= 1
        if snapshot.refs <= 0:
            self._snapshots.pop(key, None)

    async def _release_run(self, run: RunRecord) -> None:
        """Remove a dataset this toolkit registered, from the catalog it registered it in."""
        if not (run.registered and run.dm is not None and run.result_name):
            return
        run.registered = False
        remove = getattr(run.dm, "remove", None)
        if callable(remove):
            try:
                outcome = remove(run.result_name)
                if inspect.isawaitable(outcome):
                    await outcome
            except Exception as exc:  # noqa: BLE001 - cleanup is best effort
                self.logger.warning("WhatIfToolkit: could not remove '%s': %s", run.result_name, type(exc).__name__)
        sync = getattr(run.pandas_tool, "sync_from_manager", None)
        if callable(sync):
            try:
                sync()
            except Exception:  # noqa: BLE001 - optional integration
                pass

    async def _discard(self, state: ScenarioState) -> None:
        """Remove one scenario, its snapshot reference and the datasets it owns."""
        if self._scenarios.get(state.id) is state:
            del self._scenarios[state.id]
            self._release_snapshot(state)
        for run in list(state.runs):
            await self._release_run(run)

    async def _expire_idle(self) -> int:
        """Drop scopes idle past the TTL; only owned datasets, never an active run."""
        now = self._clock()
        victims: List[ScenarioState] = []
        for scope, last in list(self._last_used.items()):
            if now - last <= self._retention.ttl_s:
                continue
            owned = [state for state in self._scenarios.values() if state.scope == scope]
            if any(state.active_runs for state in owned):
                continue
            for state in owned:
                del self._scenarios[state.id]
                self._release_snapshot(state)
                victims.append(state)
            del self._last_used[scope]
        for state in victims:
            for run in list(state.runs):
                await self._release_run(run)
        return len(victims)

    async def cleanup(self) -> None:
        """Release every scenario and every dataset this toolkit registered."""
        for state in list(self._scenarios.values()):
            await self._discard(state)
        self._last_used.clear()

    # ------------------------------------------------------------------
    # Fingerprints, provenance, transform authorization
    # ------------------------------------------------------------------

    @staticmethod
    def _dump(items: List[Any]) -> List[Any]:
        return [item.model_dump(mode="json") if isinstance(item, BaseModel) else item for item in items]

    def _definition_fingerprint(self, state: ScenarioState) -> str:
        """Stable hash of base + definition + curated provenance (run IDs excluded)."""
        payload = {
            "schema": 1,
            "base": state.base_fingerprint,
            "derived_metrics": self._dump(state.derived_metrics),
            "actions": self._dump(state.actions),
            "canonical_actions": self._dump(state.canonical_actions),
            "objectives": self._dump(state.objectives),
            "constraints": self._dump(state.constraints),
            "definition": (
                state.definition.model_dump(mode="json", exclude={"description", "actions"})
                if state.definition is not None
                else None
            ),
            "transforms": self._dump(state.transforms),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()

    def _record_revision(self, state: ScenarioState) -> None:
        """Refresh the fingerprint and store the JSON snapshot of the current revision."""
        state.definition_fingerprint = self._definition_fingerprint(state)
        state.revisions[state.definition_revision] = {
            "revision": state.definition_revision,
            "description": state.description,
            "dataset": state.df_name,
            "derived_metrics": self._dump(state.derived_metrics),
            "actions": self._dump(state.actions),
            "canonical_actions": self._dump(state.canonical_actions),
            "objectives": self._dump(state.objectives),
            "constraints": self._dump(state.constraints),
            "definition": state.definition.model_dump(mode="json") if state.definition is not None else None,
            "transforms": self._dump(state.transforms),
            "definition_fingerprint": state.definition_fingerprint,
        }

    def _bump(self, state: ScenarioState) -> None:
        """New revision: the current solution is no longer valid; history stays."""
        state.definition_revision += 1
        state.result = None
        state.solved_revision = None
        self._record_revision(state)

    @staticmethod
    def _unavailable(name: str) -> WhatIfToolkitError:
        """One answer for unknown AND unauthorized names: no catalog enumeration."""
        return WhatIfToolkitError(
            "TRANSFORM_NOT_AVAILABLE",
            f"Transformer '{name}' is not available in this scope.",
            field="python.transformer",
        )

    def _pin(self, job: _Job, action: ScenarioAction, df: pd.DataFrame) -> TransformProvenance:
        """Validate a curated reference without running it and pin its identity."""
        ref = action.python
        registration = job.authorized.get(ref.transformer)
        if registration is None:
            raise self._unavailable(ref.transformer)
        if registration.version != ref.version:
            raise WhatIfToolkitError(
                "TRANSFORM_VERSION_MISMATCH",
                f"Transformer '{ref.transformer}' is not available at version '{ref.version}'.",
                field="python.version",
            )
        aliases = registration.registered.manifest.requires_columns
        if ref.input_alias not in aliases:
            raise WhatIfToolkitError(
                "INVALID_ACTION",
                f"input_alias '{ref.input_alias}' is not declared by '{ref.transformer}'; use one of {sorted(aliases)}",
                field="python.input_alias",
            )
        missing = [column for column in aliases[ref.input_alias] if column not in df.columns]
        if missing:
            raise WhatIfToolkitError(
                "INVALID_ACTION",
                f"required columns missing for '{ref.transformer}': {missing}",
                field="python.input_alias",
            )
        try:
            params = registration.validate_params(ref.params)
        except ValueError as exc:
            raise _coded(exc, "TRANSFORM_INVALID_PARAMS", field="python.params") from exc
        return TransformProvenance(
            action_id=action.id,
            transformer=ref.transformer,
            version=registration.version,
            code_digest=registration.code_digest,
            params=params,
            input_alias=ref.input_alias,
            output=ref.output,
            contract_digest=registration.contract_digest,
            environment_versions={"pandas": pd.__version__, "python": platform.python_version()},
        )

    def _pin_problems(self, state: ScenarioState, job: _Job) -> List[WhatIfToolkitError]:
        """Re-check every pinned transform against the live authorized catalog."""
        problems: List[WhatIfToolkitError] = []
        for pin in state.transforms:
            registration = job.authorized.get(pin.transformer)
            if registration is None:
                problems.append(self._unavailable(pin.transformer))
            elif registration.version != pin.version or registration.code_digest != pin.code_digest:
                problems.append(
                    WhatIfToolkitError(
                        "TRANSFORM_VERSION_MISMATCH",
                        f"Transformer '{pin.transformer}' no longer matches version '{pin.version}' and its pinned "
                        "digest; edit the action explicitly to a new version.",
                        field="python.version",
                    )
                )
        return problems

    def _invalidate_if_drifted(self, state: ScenarioState, job: _Job) -> List[WhatIfToolkitError]:
        """Return pin problems; a changed digest also drops the current solution (history kept)."""
        problems = self._pin_problems(state, job)
        if any(problem.code == "TRANSFORM_VERSION_MISMATCH" for problem in problems):
            state.result = None
            state.solved_revision = None
        return problems

    @staticmethod
    def _coerce(model_cls: Any, item: Any, code: str, field: str) -> Any:
        """Normalize a model instance or a dict identically; coded error otherwise."""
        if isinstance(item, model_cls):
            return item
        try:
            return model_cls.model_validate(item)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first["loc"]) or field
            raise WhatIfToolkitError(code, f"{location}: {first['msg']}", field=field) from exc

    @staticmethod
    def _check_format(output_format: str) -> str:
        if output_format not in _OUTPUT_FORMATS:
            raise WhatIfToolkitError(
                "INVALID_OUTPUT_FORMAT", f"output_format must be one of {list(_OUTPUT_FORMATS)}", field="output_format"
            )
        return output_format

    @staticmethod
    def _fail(exc: WhatIfToolkitError, output_format: str) -> Dict[str, Any]:
        """Text mode raises (never announces success); structured returns the envelope."""
        if output_format == "structured":
            return exc.as_dict()
        raise exc

    # ------------------------------------------------------------------
    # Helper: resolve DataFrame from DM or parent agent
    # ------------------------------------------------------------------

    def _dataset_managers(self) -> List[Any]:
        """Return every DatasetManager this toolkit can consult.

        The toolkit may be constructed with an explicit manager, but when it is
        integrated into an agent the manager usually lives on the agent itself
        (``PandasAgent`` keeps it in the private ``_dataset_manager``). A
        host-provided catalog (``dataset_manager_provider``) is authoritative:
        no global fallback is consulted when it answers.

        Returns:
            The distinct managers found, most specific first.
        """
        if self._dm_provider is not None:
            provided = self._dm_provider()
            if provided is not None:
                return [provided]
        managers: List[Any] = []
        for candidate in (
            self._dm,
            getattr(self._parent_agent, "dataset_manager", None),
            getattr(self._parent_agent, "_dataset_manager", None),
        ):
            if candidate is not None and not any(candidate is m for m in managers):
                managers.append(candidate)
        return managers

    @staticmethod
    def _ask_manager(manager: Any, method: str, *args: Any) -> Any:
        """Call an optional method on a DatasetManager, tolerating its absence.

        Managers are duck-typed here: the toolkit is handed whatever the host
        agent owns, so a missing or failing accessor must degrade to "this
        manager cannot answer" instead of breaking dataset resolution.

        Args:
            manager: The manager to query.
            method: Method name to call.
            *args: Positional arguments for the method.

        Returns:
            The method's return value, or ``None`` if it is unavailable
            or raised.
        """
        func = getattr(manager, method, None)
        if not callable(func):
            return None
        try:
            return func(*args)
        except Exception:  # noqa: BLE001 - optional integration, never fatal
            return None

    def _dataframe_registries(self) -> List[Dict[str, pd.DataFrame]]:
        """Return the name -> DataFrame mappings the toolkit can search."""
        registries: List[Dict[str, pd.DataFrame]] = []
        for manager in self._dataset_managers():
            active = self._ask_manager(manager, "get_active_dataframes")
            if isinstance(active, dict) and active:
                registries.append(active)
        if self._dm_provider is None or self._dm_provider() is None:
            parent_frames = getattr(self._parent_agent, "dataframes", None)
            if isinstance(parent_frames, dict) and parent_frames:
                registries.append(parent_frames)
        return registries

    def _known_datasets(self) -> str:
        """Describe the visible datasets and their aliases, for error messages."""
        names: List[str] = []
        for registry in self._dataframe_registries():
            for name in registry:
                if name not in names:
                    names.append(name)
        aliases: Dict[str, str] = {}
        for manager in self._dataset_managers():
            manager_aliases = self._ask_manager(manager, "_get_alias_map")
            if isinstance(manager_aliases, dict):
                aliases.update(manager_aliases)
        if not names:
            return "No datasets are loaded."
        described = [f"{name} (alias: {aliases[name]})" if name in aliases else name for name in names]
        return f"Available: {', '.join(described)}"

    async def _resolve_dataframe(self, df_name: str) -> Tuple[str, pd.DataFrame]:
        """Resolve a DataFrame by name or alias.

        Every tool documents ``df_name`` as "name or alias", and PandasAgent
        actively tells the LLM to refer to datasets by their alias (``df1``,
        ``df2``...), so alias lookups must work: an LLM that follows the prompt
        would otherwise always be told the dataset does not exist.

        Resolution order is name first, then alias (via the DatasetManager,
        which owns the alias map), then a case-insensitive match. Each source
        is tried in turn: the managers' active datasets, then the parent
        agent's own registry.

        Args:
            df_name: Dataset name, alias, or differently-cased name.

        Returns:
            A ``(canonical_name, dataframe)`` tuple. The name returned is
            always the real dataset name, never the alias, so downstream
            labels and registered result names stay consistent.

        Raises:
            ValueError: If nothing matches, with the visible datasets and
                their aliases listed so the LLM can correct itself.
        """
        # Build the candidate names: what was asked for, plus whatever each
        # manager resolves it to (DatasetManager._resolve_name handles both
        # alias and case-insensitive lookups).
        candidates: List[str] = [df_name]
        for manager in self._dataset_managers():
            canonical = self._ask_manager(manager, "_resolve_name", df_name)
            if isinstance(canonical, str) and canonical not in candidates:
                candidates.append(canonical)

        for registry in self._dataframe_registries():
            for candidate in candidates:
                df = registry.get(candidate)
                if df is not None:
                    return candidate, df
            # Last resort within this registry: case-insensitive match.
            lowered = {str(key).lower(): key for key in registry}
            for candidate in candidates:
                key = lowered.get(candidate.lower())
                if key is not None:
                    return key, registry[key]

        # Managers that hand back the frame itself rather than listing their
        # catalog: get_dataframe() may return the DataFrame, or a payload with
        # a "dataframe" key. DatasetManager returns metadata only (no such
        # key), so this is a fallback, but it is the contract several
        # duck-typed managers are written against.
        for manager in self._dataset_managers():
            fetch = getattr(manager, "get_dataframe", None)
            if not callable(fetch):
                continue
            for candidate in candidates:
                try:
                    payload = fetch(candidate)
                    if inspect.isawaitable(payload):
                        payload = await payload
                except Exception:  # noqa: BLE001 - try the next candidate
                    continue
                if isinstance(payload, pd.DataFrame):
                    return candidate, payload
                if isinstance(payload, dict) and isinstance(payload.get("dataframe"), pd.DataFrame):
                    return candidate, payload["dataframe"]

        raise ValueError(f"Dataset '{df_name}' not found. {self._known_datasets()}")

    async def _resolve_checked(self, df_name: str) -> Tuple[str, pd.DataFrame]:
        """``_resolve_dataframe`` with a coded error."""
        try:
            return await self._resolve_dataframe(df_name)
        except ValueError as exc:
            raise WhatIfToolkitError("DATASET_NOT_FOUND", str(exc), field="df_name") from exc

    # ------------------------------------------------------------------
    # Helper: formatting
    # ------------------------------------------------------------------

    async def _register_result(
        self,
        name: str,
        df: pd.DataFrame,
        description: str,
        *,
        dm: Any = None,
        pandas_tool: Any = None,
    ) -> bool:
        """Publish a scenario's result DataFrame so follow-up queries can use it.

        ``DatasetManager.add_dataframe`` is synchronous, but this used to be
        awaited: the registration itself went through, then awaiting the
        returned ``str`` raised ``TypeError`` into a blanket ``except:
        pass``. The visible damage was small, but a real registration failure
        would have been swallowed the same way while the caller still
        announced success. Awaiting only what is actually awaitable keeps
        duck-typed async managers working too.

        Args:
            name: Dataset name to register the result under.
            df: The mutated DataFrame produced by the scenario.
            description: Human-readable description for the catalog.
            dm: Catalog of ORIGIN captured before the call's awaits.
            pandas_tool: REPL tool captured with it.

        Returns:
            True when the dataset was registered and is available by name.
        """
        register = getattr(dm, "add_dataframe", None)
        if not callable(register):
            return False

        try:
            outcome = register(name=name, df=df, description=description)
            if inspect.isawaitable(outcome):
                await outcome
        except Exception as exc:  # noqa: BLE001 - reported, never fatal
            self.logger.warning(
                "WhatIfToolkit: could not register result dataset '%s': %s",
                name,
                exc,
            )
            return False

        # Keep the pandas REPL's namespace in step, so a follow-up question
        # about the simulated dataset can actually reach it.
        if pandas_tool is not None:
            sync = getattr(pandas_tool, "sync_from_manager", None)
            if callable(sync):
                try:
                    sync()
                except Exception as exc:  # noqa: BLE001 - reported, never fatal
                    self.logger.warning(
                        "WhatIfToolkit: registered '%s' but could not sync it " "into the pandas REPL: %s",
                        name,
                        exc,
                    )
        return True

    @staticmethod
    def _metrics_from_result(result: ScenarioResult) -> Dict[str, MetricDelta]:
        """JSON-safe per-metric deltas from the cached evaluation (undefined stays ``None``)."""
        deltas: Dict[str, MetricDelta] = {}
        for metric, data in (result.compare().get("metrics") or {}).items():
            value = _finite(data.get("value"))
            change = _finite(data.get("change"))
            baseline = _finite(data.get("baseline"))
            if baseline is None and value is not None and change is not None:
                baseline = value - change
            deltas[str(metric)] = MetricDelta(
                baseline=baseline,
                value=value,
                change=change,
                pct_change=_finite(data.get("pct_change")),
                valid_count=1 if value is not None else 0,
                reason=None if value is not None else "undefined",
            )
        return deltas

    @staticmethod
    def _comparison_table(summary: ScenarioSummary) -> str:
        """Markdown table rendered from the single summary."""
        lines = [
            "| Metric | Baseline | Scenario | Change | % Change |",
            "|--------|----------|----------|--------|----------|",
        ]
        for metric, delta in summary.metrics.items():
            pct = "n/a" if delta.pct_change is None else f"{delta.pct_change:+.2f}%"
            lines.append(
                f"| {metric} | {_fmt(delta.baseline)} | {_fmt(delta.value)} | "
                f"{_fmt(delta.change, '+,.2f')} | {pct} |"
            )
        return "\n".join(lines)

    def _describe_action(self, action) -> str:
        """Generate readable description of an action."""
        if action.operation == "exclude":
            return f"Remove {action.value} from {action.column}"
        elif action.operation == "scale":
            pct = (action.value - 1) * 100
            return f"Adjust {action.column} by {pct:+.1f}%"
        elif action.operation == "scale_group":
            group = action.value["group_val"]
            pct = (action.value["scale"] - 1) * 100
            return f"Adjust {action.column} in {group} by {pct:+.1f}%"
        elif action.operation in ("scale_proportional", "scale_proportional_group"):
            pct = (action.value["scale"] - 1) * 100
            affected = ", ".join(action.value["affected"])
            return f"Scale {action.column} by {pct:+.1f}% (affects: {affected})"
        elif action.operation == "scale_by_value":
            entity = action.value["filter_value"]
            pct = (action.value["scale"] - 1) * 100
            return f"Scale {entity} by {pct:+.1f}%"
        return str(action.name)

    @staticmethod
    def _generate_verdict(summary: ScenarioSummary) -> str:
        """Generate verdict about the scenario from the same summary as the table."""
        verdicts = []
        for metric, delta in summary.metrics.items():
            pct = delta.pct_change
            if pct is not None and abs(pct) > 10:
                direction = "increased" if pct > 0 else "decreased"
                verdicts.append(f"{metric} {direction} by {abs(pct):.1f}%")
        if not verdicts:
            return "Minor changes, scenario is viable"
        return " | ".join(verdicts)

    # ------------------------------------------------------------------
    # Scenario creation
    # ------------------------------------------------------------------

    def _metric_names(self, state: ScenarioState) -> set:
        """Metric names a constraint/objective may reference."""
        names = set(state.df.columns)
        names.update(dm.name for dm in state.derived_metrics)
        if state.definition is not None:
            names.update(metric.name for metric in state.definition.metrics)
        return names

    def _probe_dsl(self, job: _Job, state: ScenarioState, df: pd.DataFrame) -> WhatIfDSL:
        """Build the DSL for a state (validating references/metrics/params) without solving."""
        calculator_check = MetricsCalculator()
        try:
            for dm in state.derived_metrics:
                calculator_check.register_definition(dm.to_definition())
            for dm in state.derived_metrics:
                calculator_check.aggregate(df, dm.name)
        except Exception as exc:
            raise WhatIfToolkitError(
                "INVALID_METRIC", f"Invalid derived metric '{dm.name}': {exc}", field="derived_metrics"
            ) from exc
        if state.definition is None and not state.canonical_actions:
            dsl = WhatIfDSL(df, name=state.description)
        else:
            base = state.definition or ScenarioDefinition()
            definition = base.model_copy(update={"actions": list(state.canonical_actions)})
            try:
                dsl = WhatIfDSL(df, name=state.description, definition=definition, transforms=dict(job.authorized))
            except ValueError as exc:
                raise _coded(exc, "INVALID_ACTION", field="actions") from exc
        for dm in state.derived_metrics:
            dsl.calculator.register_definition(dm.to_definition())
            dsl.calculator.descriptions[dm.name] = dm.description or ""
        return dsl

    async def _create_state(
        self,
        job: _Job,
        *,
        description: str,
        df_name: str,
        df: pd.DataFrame,
        derived_metrics: List[DerivedMetric],
        legacy_actions: Optional[List[WhatIfAction]] = None,
        definition: Optional[ScenarioDefinition] = None,
    ) -> ScenarioState:
        """Validate and register a new scenario; the whole step is synchronous (atomic)."""
        self._ensure_capacity(job.scope, new_scenarios=1)
        metadata: Dict[str, Any] = {}
        if definition is not None:
            metadata = {
                "granularity": definition.granularity,
                "entity_key": list(definition.entity_key),
                "units": {m.name: [m.unit, m.currency] for m in definition.metrics},
            }
        fingerprint, snapshot_df = self._acquire_snapshot(job.scope, df, metadata)
        state = ScenarioState(
            id=self._generate_id(),
            description=description,
            df_name=df_name,
            df=snapshot_df,
            derived_metrics=list(derived_metrics),
            actions=list(legacy_actions or []),
            scope=job.scope,
            base_fingerprint=fingerprint,
            metadata=metadata,
            definition=definition,
            canonical_actions=list(definition.actions) if definition is not None else [],
            origin_dm=job.dm,
            origin_pandas=job.pandas_tool,
        )
        try:
            state.transforms = [
                self._pin(job, action, df)
                for action in state.canonical_actions
                if action.operation == "python_transform"
            ]
            self._probe_dsl(job, state, df)
        except Exception:
            self._release_snapshot(state)
            raise
        self._record_revision(state)
        self._scenarios[state.id] = state
        return state

    # ------------------------------------------------------------------
    # Tool 1: describe_scenario
    # ------------------------------------------------------------------

    async def describe_scenario(
        self,
        df_name: str,
        scenario_description: str,
        derived_metrics: Optional[List[DerivedMetric]] = None,
        *,
        definition: Optional[ScenarioDefinition] = None,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Create and validate a what-if scenario on a dataset.
        Returns scenario ID, column inventory, derived metrics status, and suggested actions.
        Use this as the first step of a multi-step what-if analysis.
        Required: df_name (dataset name or alias) and scenario_description.
        output_format is 'text' (default) or 'structured' (JSON dictionary).
        """
        fmt = self._check_format(output_format)
        try:
            return await self._describe(df_name, scenario_description, derived_metrics, definition, fmt)
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    async def _describe(
        self,
        df_name: str,
        scenario_description: str,
        derived_metrics: Optional[List[Any]],
        definition: Optional[Any],
        fmt: str,
    ) -> Union[str, Dict[str, Any]]:
        job = await self._begin_job()
        metrics = [self._coerce(DerivedMetric, m, "INVALID_METRIC", "derived_metrics") for m in derived_metrics or []]
        if definition is not None:
            definition = self._coerce(ScenarioDefinition, definition, "INVALID_ACTION", "definition")
        name, df = await self._resolve_checked(df_name)
        state = await self._create_state(
            job,
            description=scenario_description,
            df_name=name,
            df=df,
            derived_metrics=metrics,
            definition=definition,
        )

        numeric_cols: List[str] = []
        categorical_cols: List[str] = []
        columns: List[Dict[str, str]] = []
        for col in df.columns:
            if pd.api.types.is_numeric_dtype(df[col]):
                numeric_cols.append(f"{col}(numeric, sum={df[col].sum():,.0f})")
                columns.append({"name": str(col), "kind": "numeric"})
            else:
                categorical_cols.append(f"{col}(categorical, {df[col].nunique()} unique)")
                columns.append({"name": str(col), "kind": "categorical"})
        suggestions = [
            f"adjust_metric({col})" if pd.api.types.is_numeric_dtype(df[col]) else f"exclude_values({col})"
            for col in df.columns
        ]
        missing: List[str] = []
        if definition is None or definition.granularity is None:
            missing.append("granularity/unit metadata not declared")
        if definition is None or not definition.entity_key:
            missing.append("entity_key not declared")
        if definition is None or definition.temporal is None:
            missing.append("no temporal horizon: single-period scenario")

        if fmt == "structured":
            return {
                "status": "ok",
                "scenario_id": state.id,
                "definition_revision": state.definition_revision,
                "dataset": name,
                "rows": int(len(df)),
                "columns": columns,
                "derived_metrics": [m.model_dump(mode="json") for m in metrics],
                "base_fingerprint": state.base_fingerprint,
                "definition_fingerprint": state.definition_fingerprint,
                "suggested_actions": suggestions,
                "missing_assumptions": missing,
            }
        lines = [
            f"Scenario {state.id} created for dataset '{name}'",
            f"Revision: {state.definition_revision}",
            f"Rows: {len(df)}",
            f"Columns: {', '.join(numeric_cols + categorical_cols)}",
        ]
        if metrics:
            lines.append(
                "Derived metrics registered: " + "; ".join(f"{m.name} = {m.formula} (validated OK)" for m in metrics)
            )
        lines.append(f"Suggested actions: {', '.join(suggestions)}")
        if missing:
            lines.append(f"Missing assumptions: {'; '.join(missing)}")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Tool 2: add_actions
    # ------------------------------------------------------------------

    async def add_actions(
        self,
        scenario_id: str,
        actions: List[WhatIfAction],
        *,
        expected_revision: Optional[int] = None,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Add possible actions to an existing scenario.
        Validates the ENTIRE batch atomically against the DataFrame schema: any invalid
        action rejects the batch and leaves the scenario untouched. Accepts legacy
        actions (type/target/parameters) and canonical ones (operation=..., including
        python_transform). A canonical action with an existing id replaces it.
        Pass expected_revision to guard against concurrent edits.
        """
        fmt = self._check_format(output_format)
        try:
            return await self._add_actions(scenario_id, actions, expected_revision, fmt)
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    @staticmethod
    def _normalize_action(item: Any) -> Union[WhatIfAction, ScenarioAction]:
        """Models and dicts normalize identically; ``operation`` selects the canonical shape."""
        if isinstance(item, (WhatIfAction, ScenarioAction)):
            return item
        if isinstance(item, dict) and "operation" in item:
            return WhatIfToolkit._coerce(ScenarioAction, item, "INVALID_ACTION", "actions")
        return WhatIfToolkit._coerce(WhatIfAction, item, "INVALID_ACTION", "actions")

    async def _add_actions(
        self, scenario_id: str, actions: List[Any], expected_revision: Optional[int], fmt: str
    ) -> Union[str, Dict[str, Any]]:
        job = await self._begin_job()
        state = self._get_state(job, scenario_id)
        self._check_revision(state, expected_revision)
        normalized = [self._normalize_action(item) for item in actions]
        legacy = [a for a in normalized if isinstance(a, WhatIfAction)]
        canonical = [a for a in normalized if isinstance(a, ScenarioAction)]

        invalid_msgs = []
        for action in legacy:
            ok, msg = self._validate_action(action, state.df)
            if not ok:
                invalid_msgs.append(f"  - {action.type}({action.target}): {msg}")
        if invalid_msgs:
            raise WhatIfToolkitError(
                "INVALID_ACTION",
                f"{len(invalid_msgs)} action(s) invalid; nothing was added:\n" + "\n".join(invalid_msgs),
                field="actions",
            )

        # Canonical batch: replace by id, validate through the DSL, pin curated identities.
        merged = {a.id: a for a in state.canonical_actions}
        order = [a.id for a in state.canonical_actions]
        for action in canonical:
            if action.id not in merged:
                order.append(action.id)
            merged[action.id] = action
        new_canonical = [merged[i] for i in order]
        pins = {p.action_id: p for p in state.transforms}
        for action in canonical:
            pins.pop(action.id, None)
            if action.operation == "python_transform":
                pins[action.id] = self._pin(job, action, state.df)
        candidate = state.model_copy(update={"canonical_actions": new_canonical, "actions": state.actions + legacy})
        if canonical:
            self._probe_dsl(job, candidate, state.df)

        # --- atomic mutation (no awaits below) ---
        state.actions = list(state.actions) + legacy
        state.canonical_actions = new_canonical
        state.transforms = [pins[a.id] for a in new_canonical if a.id in pins]
        if legacy or canonical:
            self._bump(state)

        added = len(legacy) + len(canonical)
        if fmt == "structured":
            return {
                "status": "ok",
                "scenario_id": state.id,
                "definition_revision": state.definition_revision,
                "actions_added": added,
                "total_actions": len(state.actions) + len(state.canonical_actions),
                "ready": state.is_ready,
                "definition_fingerprint": state.definition_fingerprint,
            }
        lines = [f"Actions update for {scenario_id}:"]
        lines.append(f"  {added} action(s) added successfully")
        lines.append(f"  Total actions: {len(state.actions) + len(state.canonical_actions)}")
        lines.append(f"  Scenario ready: {state.is_ready}")
        lines.append(f"  Revision: {state.definition_revision}")
        return "\n".join(lines)

    def _validate_action(self, action: WhatIfAction, df: pd.DataFrame) -> Tuple[bool, str]:
        """Validate a single action against the DataFrame schema."""
        action_type = action.type.lower()
        if action_type == "exclude_values":
            col = action.parameters.get("column", action.target)
            if col not in df.columns:
                return False, f"Column '{col}' not found. Available: {list(df.columns)}"
            values = action.parameters.get("values", [])
            if values:
                actual = set(df[col].unique())
                missing = {str(v) for v in values} - {str(v) for v in actual}
                if missing:
                    return False, f"Values {missing} not found in '{col}'"
        elif action_type == "adjust_metric":
            if action.target not in df.columns:
                return (
                    False,
                    f"Column '{action.target}' not found. Available: {list(df.columns)}",
                )
            if not pd.api.types.is_numeric_dtype(df[action.target]):
                return False, f"Column '{action.target}' is not numeric"
        elif action_type == "scale_entity":
            entity_col = action.parameters.get("entity_column", action.target)
            if entity_col not in df.columns:
                return (
                    False,
                    f"Column '{entity_col}' not found. Available: {list(df.columns)}",
                )
        elif action_type == "scale_proportional":
            if action.target not in df.columns:
                return (
                    False,
                    f"Column '{action.target}' not found. Available: {list(df.columns)}",
                )
        elif action_type == "close_region":
            # Accepts region-like columns
            pass
        return True, "OK"

    # ------------------------------------------------------------------
    # Tool 3: set_constraints
    # ------------------------------------------------------------------

    async def set_constraints(
        self,
        scenario_id: str,
        objectives: Optional[List[WhatIfObjective]] = None,
        constraints: Optional[List[WhatIfConstraint]] = None,
        *,
        expected_revision: Optional[int] = None,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Define optimization objectives and constraints for a scenario.
        Validates metric names (and ratio references) against columns and derived
        metrics for the whole batch atomically; any unknown metric rejects it.
        Items are appended and the previous solution is invalidated (new revision).
        """
        fmt = self._check_format(output_format)
        try:
            return await self._set_constraints(scenario_id, objectives, constraints, expected_revision, fmt)
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    async def _set_constraints(
        self,
        scenario_id: str,
        objectives: Optional[List[Any]],
        constraints: Optional[List[Any]],
        expected_revision: Optional[int],
        fmt: str,
    ) -> Union[str, Dict[str, Any]]:
        job = await self._begin_job()
        state = self._get_state(job, scenario_id)
        self._check_revision(state, expected_revision)
        objs = [self._coerce(WhatIfObjective, o, "INVALID_CONSTRAINT", "objectives") for o in objectives or []]
        cons = [self._coerce(WhatIfConstraint, c, "INVALID_CONSTRAINT", "constraints") for c in constraints or []]
        valid_metrics = self._metric_names(state)
        invalid_msgs: List[str] = []
        for obj in objs:
            if obj.metric not in valid_metrics:
                invalid_msgs.append(f"Objective metric '{obj.metric}' not found in columns or derived metrics")
        for con in cons:
            if con.metric not in valid_metrics:
                invalid_msgs.append(f"Constraint metric '{con.metric}' not found in columns or derived metrics")
            reference = getattr(con, "reference_metric", None)
            if str(con.type).lower() == "ratio" and reference not in valid_metrics:
                invalid_msgs.append(f"Constraint reference metric '{reference}' not found")
        if invalid_msgs:
            raise WhatIfToolkitError(
                "INVALID_CONSTRAINT", "; ".join(invalid_msgs) + " (nothing was changed)", field="constraints"
            )

        # --- atomic mutation (no awaits below) ---
        state.objectives = list(state.objectives) + objs
        state.constraints = list(state.constraints) + cons
        if objs or cons:
            self._bump(state)
        if fmt == "structured":
            return {
                "status": "ok",
                "scenario_id": state.id,
                "definition_revision": state.definition_revision,
                "objectives": len(state.objectives),
                "constraints": len(state.constraints),
                "definition_fingerprint": state.definition_fingerprint,
            }
        return "\n".join(
            [
                f"Optimization configured for {scenario_id}:",
                f"  Objectives: {len(state.objectives)}",
                f"  Constraints: {len(state.constraints)}",
                f"  Revision: {state.definition_revision}",
            ]
        )

    # ------------------------------------------------------------------
    # Execution pipeline shared by simulate and quick_impact
    # ------------------------------------------------------------------

    async def _dispatch_solve(
        self,
        state: ScenarioState,
        *,
        algorithm: str,
        max_actions: int,
        mode: str,
    ) -> ScenarioResult:
        """Private CPU dispatch seam: run one job in the bounded spawn runtime (no second public API).

        Only data and pinned descriptors cross the process boundary; the child rebuilds the curated
        catalog from the host factory and verifies name/version/digests before running anything.
        """
        definition: Optional[ScenarioDefinition] = None
        if state.definition is not None or state.canonical_actions:
            base = state.definition or ScenarioDefinition()
            definition = base.model_copy(update={"actions": list(state.canonical_actions)})
        return await self._runtime.run(
            state.df,
            definition,
            objectives=list(state.objectives),
            constraints=list(state.constraints),
            algorithm=algorithm,
            max_actions=max_actions,
            authorized_transforms=tuple(state.transforms),
            mode=mode,
            name=state.description,
            derived_metrics=list(state.derived_metrics),
            legacy_actions=list(state.actions),
        )

    def _build_dsl(self, job: _Job, state: ScenarioState) -> WhatIfDSL:
        """Assemble the DSL for one run from the immutable base and the current definition."""
        dsl = self._probe_dsl(job, state, state.df)
        dsl.initialize_optimizer()
        _apply_goals(dsl, state.objectives, state.constraints)
        self._configure_dsl_actions(dsl, state.actions)
        return dsl

    def _build_summary(
        self, state: ScenarioState, run_id: str, revision: int, result: ScenarioResult
    ) -> ScenarioSummary:
        """One JSON-safe summary feeding table, verdict and structured output."""
        cache = getattr(result, "summary_cache", None)
        base: Dict[str, Any] = cache.model_dump() if cache is not None else {}
        metrics = base.get("metrics") or self._metrics_from_result(result)
        base.update(
            scenario_id=state.id,
            run_id=run_id,
            revision=revision,
            baseline_fingerprint=state.base_fingerprint,
            metrics=metrics,
            transforms=[pin.model_dump() for pin in state.transforms],
            result_dataset=None,
        )
        if not base.get("actions_applied"):
            base["actions_applied"] = len(result.actions)
        if result.result_df is None and cache is None:
            base["execution_status"] = "no_feasible_candidate"
        return ScenarioSummary.model_validate(base)

    def _stale_reason(self, job: _Job, state: ScenarioState, revision: int) -> Optional[WhatIfToolkitError]:
        """Re-check, after an await, everything that could have changed under us."""
        if self._scenarios.get(state.id) is not state:
            return WhatIfToolkitError(
                "SCENARIO_NOT_FOUND", f"Scenario '{state.id}' no longer exists.", field="scenario_id"
            )
        if state.definition_revision != revision:
            return WhatIfToolkitError(
                "STALE_REVISION",
                f"Scenario '{state.id}' changed from revision {revision} to {state.definition_revision} during the run.",
                field="expected_revision",
            )
        if self._current_scope() != job.scope:
            return WhatIfToolkitError("SCOPE_CHANGED", "The trusted scope changed during the run.", field="scope")
        still_allowed = self._allowed_names()
        for pin in state.transforms:
            if pin.transformer not in still_allowed:
                return self._unavailable(pin.transformer)
        return None

    async def _execute(
        self,
        job: _Job,
        state: ScenarioState,
        *,
        algorithm: str,
        max_actions: int,
        mode: str,
        expected_revision: Optional[int],
        description: str,
    ) -> _Outcome:
        """Validate, solve in the captured scope and publish only a current, authorized result."""
        self._check_revision(state, expected_revision)
        if not state.is_ready:
            raise WhatIfToolkitError(
                "NO_ACTIONS", f"Scenario '{state.id}' has no actions defined. Use add_actions first.", field="actions"
            )
        problems = self._invalidate_if_drifted(state, job)
        if problems:
            raise problems[0]
        if len(state.runs) >= self._retention.max_runs_per_scenario:
            raise WhatIfToolkitError(
                "RESOURCE_LIMIT",
                f"run quota of {self._retention.max_runs_per_scenario} reached for scenario '{state.id}'",
                field="runs",
            )
        revision = state.definition_revision
        run_id = uuid.uuid4().hex[:12]
        try:
            self._build_dsl(job, state)  # validation probe: coded errors surface before any process starts
        except WhatIfToolkitError:
            raise
        except ValueError as exc:
            raise _coded(exc, "INVALID_ACTION", field="actions", stage="configure") from exc

        state.active_runs += 1
        try:
            try:
                result = await self._dispatch_solve(state, algorithm=algorithm, max_actions=max_actions, mode=mode)
            except WhatIfToolkitError:
                raise
            except ValueError as exc:
                raise _coded(exc, "EXECUTION_FAILED", stage="execute") from exc
            except Exception as exc:  # noqa: BLE001 - never leak data/paths to the caller
                self.logger.warning("WhatIfToolkit: execution failed: %s", type(exc).__name__)
                raise WhatIfToolkitError("EXECUTION_FAILED", "Scenario execution failed.", stage="execute") from exc

            stale = self._stale_reason(job, state, revision)
            if stale is not None:
                raise stale
            summary = self._build_summary(state, run_id, revision, result)
            frame = result.result_df
            nbytes = self._nbytes(frame) if frame is not None else 0
            self._ensure_capacity(job.scope, extra_bytes=nbytes)
            if len(state.runs) >= self._retention.max_runs_per_scenario:
                raise WhatIfToolkitError("RESOURCE_LIMIT", "run quota reached", field="runs")

            result_name = f"whatif_{state.id}_r{revision}_{run_id}_result"
            registered = False
            if frame is not None:
                registered = await self._register_result(
                    result_name,
                    frame.copy(deep=True),
                    description,
                    dm=state.origin_dm,
                    pandas_tool=state.origin_pandas,
                )
            record = RunRecord(
                run_id=run_id,
                revision=revision,
                definition_fingerprint=state.definition_fingerprint,
                result_name=result_name if registered else None,
                registered=registered,
                nbytes=nbytes,
                result=result,
                dm=state.origin_dm,
                pandas_tool=state.origin_pandas,
            )
            # Registration awaited: anything may have changed. Never publish a stale/revoked result.
            stale = self._stale_reason(job, state, revision)
            if stale is not None:
                await self._release_run(record)
                raise stale
            if registered:
                summary = summary.model_copy(update={"result_dataset": result_name})
            record.summary = summary.model_dump(mode="json")
            state.runs.append(record)
            state.result = result
            state.solved_revision = revision
            return _Outcome(state=state, run=record, summary=summary, result=result)
        finally:
            state.active_runs -= 1

    def _configure_dsl_actions(self, dsl: WhatIfDSL, actions: List[Any]) -> None:
        """Map WhatIfAction list to DSL method calls (shared with the spawned child)."""
        _configure_actions(dsl, actions)

    async def _close(self) -> None:
        """Release owned runtime/jobs and snapshots, then await the inherited lifecycle hook."""
        try:
            await self._runtime.close()
            await self.cleanup()
            self._snapshots.clear()
        finally:
            await super()._close()

    def _render_outcome(self, outcome: _Outcome, header: str, algorithm: str, fmt: str) -> Union[str, Dict[str, Any]]:
        """Text and structured views of one run, both fed by the single summary."""
        summary, result = outcome.summary, outcome.result
        actions = [self._describe_action(a) for a in result.actions]
        verdict = self._generate_verdict(summary)
        if fmt == "structured":
            return {
                "status": "ok",
                "scenario_id": outcome.state.id,
                "run_id": outcome.run.run_id,
                "revision": outcome.run.revision,
                "algorithm": algorithm,
                "summary": summary.model_dump(mode="json"),
                "actions": actions,
                "verdict": verdict,
                "result_dataset": summary.result_dataset,
            }
        lines = [
            header,
            "",
            self._comparison_table(summary),
            "",
            f"Actions applied ({len(result.actions)}):",
        ]
        lines.extend(f"  {i}. {text}" for i, text in enumerate(actions, 1))
        lines.append("")
        lines.append(f"Verdict: {verdict}")
        lines.append(f"Scenario: {outcome.state.id} (revision {outcome.run.revision}, run {outcome.run.run_id})")
        # Only claim the dataset exists when it really does — an LLM that is
        # told about a dataset it cannot then find wastes a turn on it.
        if summary.result_dataset:
            lines.append(f"Result DataFrame registered as: '{summary.result_dataset}'")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Tool 4: simulate
    # ------------------------------------------------------------------

    async def simulate(
        self,
        scenario_id: str,
        algorithm: str = "greedy",
        max_actions: int = 5,
        *,
        mode: str = "auto",
        expected_revision: Optional[int] = None,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Execute a configured scenario using the WhatIfDSL optimization engine.
        Registers the result DataFrame in the scenario's ORIGIN catalog under
        whatif_<scenario>_r<revision>_<run>_result, only when the run is still current
        (STALE_REVISION otherwise) and its curated transformers are still authorized.
        """
        fmt = self._check_format(output_format)
        try:
            job = await self._begin_job()
            state = self._get_state(job, scenario_id)
            outcome = await self._execute(
                job,
                state,
                algorithm=algorithm,
                max_actions=max_actions,
                mode=mode,
                expected_revision=expected_revision,
                description=f"WhatIf result: {state.description}",
            )
            return self._render_outcome(
                outcome, f"Simulation complete for {scenario_id} ({algorithm} algorithm):", algorithm, fmt
            )
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    async def analyze_scenario(
        self,
        scenario_id: str,
        analysis: str,
        parameters: Dict[str, Any],
        *,
        source: str = "result",
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Analyze an authorized scenario revision without publishing another dataset.

        ``source='base'`` varies the input and then replays the declared action
        sequence exactly once per point/sample; it also permits explicit curated
        ``parameter_bindings``. Actions without a sampled binding keep their
        declared parameters, and sensitivity impacts are measured against the
        unvaried scenario.
        ``source='result'`` analyzes the already solved frame and forbids
        bindings, so hiring or another row-changing action cannot compound.
        Known analyses are ``sensitivity``, ``monte_carlo`` and ``threshold``.
        """
        fmt = self._check_format(output_format)
        try:
            if source not in {"base", "result"}:
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    "source must be 'base' or 'result'",
                    field="source",
                )
            normalized_analysis = analysis.lower().replace("-", "_")
            if normalized_analysis not in {
                "sensitivity",
                "montecarlo",
                "monte_carlo",
                "breakeven",
                "break_even",
                "threshold",
            }:
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    f"Unknown scenario analysis '{analysis}'.",
                    field="analysis",
                )
            if not isinstance(parameters, dict):
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    "parameters must be an object",
                    field="parameters",
                )
            if any(str(key).startswith("_") for key in parameters):
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    "private analysis parameters are reserved for the host",
                    field="parameters",
                )
            try:
                json.dumps(parameters, sort_keys=True, allow_nan=False)
            except (TypeError, ValueError) as exc:
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    "parameters must contain finite JSON values",
                    field="parameters",
                ) from exc
            if source == "result" and parameters.get("parameter_bindings"):
                raise WhatIfToolkitError(
                    "UNSUPPORTED_PARAMETER",
                    "parameter_bindings require source='base'; solved results are varied without replay",
                    field="parameters.parameter_bindings",
                )

            job = await self._begin_job()
            state = self._get_state(job, scenario_id)
            problems = self._invalidate_if_drifted(state, job)
            if problems:
                raise problems[0]
            revision = state.definition_revision
            if source == "result":
                if not state.is_solved or state.result.result_df is None:
                    raise WhatIfToolkitError(
                        "SCENARIO_NOT_SOLVED",
                        f"Scenario '{scenario_id}' has no current solved result.",
                        field="scenario_id",
                    )
                frame = state.result.result_df.copy(deep=True)
            else:
                frame = state.df.copy(deep=True)

            base_definition = state.definition or ScenarioDefinition()
            metrics = list(base_definition.metrics)
            known_metrics = {metric.name for metric in metrics}
            metrics.extend(
                metric.to_definition() for metric in state.derived_metrics if metric.name not in known_metrics
            )
            definition = base_definition.model_copy(
                update={"actions": list(state.canonical_actions), "metrics": metrics}
            )
            runtime_parameters = dict(parameters)
            runtime_parameters["_constraints"] = [
                constraint.model_dump(mode="json") for constraint in state.constraints
            ]
            try:
                result = await self._runtime.analyze(
                    frame,
                    definition,
                    analysis=normalized_analysis,
                    parameters=runtime_parameters,
                    source=source,
                    authorized_transforms=tuple(state.transforms),
                    legacy_actions=list(state.actions),
                )
            except ValueError as exc:
                raise _coded(exc, "EXECUTION_FAILED", stage="analyze") from exc
            stale = self._stale_reason(job, state, revision)
            if stale is not None:
                raise stale
            payload: Dict[str, Any] = {
                "status": "ok",
                "scenario_id": state.id,
                "revision": revision,
                "source": source,
                "baseline_fingerprint": state.base_fingerprint,
                "chosen_parameters": dict(parameters),
                "result": result,
            }
            if fmt == "structured":
                return payload
            return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    # ------------------------------------------------------------------
    # Tool 5: quick_impact
    # ------------------------------------------------------------------

    @staticmethod
    def _quick_action(action_type: str, target: str, parameters: Dict[str, Any]) -> WhatIfAction:
        """Normalize the quick request into one explicit action: no parameter is ignored."""
        kind = action_type.lower()
        try:
            params = WhatIfAction(type=kind, target=target, parameters=parameters).percentage_parameters()
        except ValueError as exc:
            raise _coded(exc, "INVALID_ACTION", field="parameters") from exc
        if kind == "exclude_values":
            params["column"] = params.get("column", target)
            params["values"] = params.get("values", [target])
        elif kind == "scale_entity":
            params.update(
                entity_column=params.get("entity_column", target),
                target_columns=params.get("target_columns", []),
                entities=params.get("entities", []),
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", -50),
            )
        elif kind == "adjust_metric":
            params.update(min_pct=params.get("min_pct", -50), max_pct=params.get("max_pct", 50))
        elif kind == "scale_proportional":
            params.update(
                affected_columns=params.get("affected_columns", []),
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", 100),
            )
        elif kind == "close_region":
            # close_region uses exclude_values on the target column because
            # can_close_regions hardcodes the 'region' column name.
            kind = "exclude_values"
            params = {"column": params.get("column", target), "values": params.get("regions", [target])}
        else:
            raise WhatIfToolkitError("INVALID_ACTION", f"Unknown action type '{action_type}'", field="action_type")
        return WhatIfAction(type=kind, target=target, parameters=params)

    async def quick_impact(
        self,
        df_name: str,
        action_description: str,
        action_type: str,
        target: str,
        parameters: Optional[Dict[str, Any]] = None,
        *,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Fast-path for simple what-if queries. Resolves dataset, applies a single action,
        and returns before/after comparison -- all in one call.
        Use for questions like 'what if we remove X?' or 'what if we increase Y by Z%?'.
        It creates a queryable scenario and returns its scenario ID and run ID.

        For adjust_metric, scale_entity and scale_proportional, parameters.scale=1.1
        means +10%; alternatively pass min_pct=max_pct=10. Do not mix both forms.
        Proportional effects require a metric named <affected_column>_per_<target>.
        parameters.derived_metrics accepts explicit aggregation: for rates use
        ratio_of_sums with numerator and denominator, rather than the default sum.
        """
        fmt = self._check_format(output_format)
        state: Optional[ScenarioState] = None
        try:
            job = await self._begin_job()
            parameters = dict(parameters or {})
            name, df = await self._resolve_checked(df_name)
            metrics = [
                self._coerce(DerivedMetric, m, "INVALID_METRIC", "parameters.derived_metrics")
                for m in parameters.pop("derived_metrics", [])
            ]
            action = self._quick_action(action_type, target, parameters)
            ok, msg = self._validate_action(action, df)
            if not ok:
                raise WhatIfToolkitError("INVALID_ACTION", msg, field="parameters")
            state = await self._create_state(
                job,
                description=action_description,
                df_name=name,
                df=df,
                derived_metrics=metrics,
                legacy_actions=[action],
            )
            outcome = await self._execute(
                job,
                state,
                algorithm="greedy",
                max_actions=1,
                mode="auto",
                expected_revision=None,
                description=f"Quick impact: {action_description}",
            )
            return self._render_outcome(outcome, f"Quick Impact Analysis: {action_description}", "greedy", fmt)
        except WhatIfToolkitError as exc:
            if state is not None and not state.runs:
                await self._discard(state)
            if fmt == "structured":
                return exc.as_dict()
            prefix = {"execute": "Error during simulation", "configure": "Error configuring action"}.get(
                exc.stage, "Error"
            )
            return f"{prefix}: {exc.message}"

    # ------------------------------------------------------------------
    # Tool 6: compare_scenarios
    # ------------------------------------------------------------------

    @staticmethod
    def _metric_polarity(
        scenarios: List[ScenarioState],
    ) -> Dict[str, Tuple[str, Optional[float]]]:
        """Work out what "better" means for each metric, from the objectives.

        A metric has no inherent direction: more revenue is good, more expenses
        is not. The only trustworthy source for that is what the caller
        declared through ``set_constraints`` — guessing from the metric's name
        would quietly mis-rank anything unusually named.

        Objectives are pooled across the compared scenarios. A metric whose
        objectives disagree (one scenario maximizes it, another minimizes it)
        is treated as undirected rather than resolved arbitrarily.

        Args:
            scenarios: The scenarios being compared.

        Returns:
            Mapping of metric name to a ``(direction, target_value)`` pair,
            where direction is ``"maximize"``, ``"minimize"`` or ``"target"``.
            Metrics with no declared or no agreed direction are absent.
        """
        declared: Dict[str, set] = {}
        for scenario in scenarios:
            for objective in scenario.objectives:
                direction = str(objective.type).lower()
                if direction not in ("minimize", "maximize", "target"):
                    continue
                target = getattr(objective, "target_value", None)
                declared.setdefault(objective.metric, set()).add((direction, target if direction == "target" else None))

        polarity: Dict[str, Tuple[str, Optional[float]]] = {}
        for metric, options in declared.items():
            # Contradictory intents leave the metric unranked on purpose.
            if len(options) == 1:
                polarity[metric] = next(iter(options))
        return polarity

    @staticmethod
    def _best_scenarios(
        values: Dict[str, Optional[float]],
        polarity: Optional[Tuple[str, Optional[float]]],
    ) -> List[str]:
        """All winning scenario ids for one metric (ties are not broken arbitrarily).

        Scenarios without a value never win. Equal best values (or equal
        distance to a target) yield several winners; when every compared
        scenario ties there is no winner at all.

        Args:
            values: Metric value per scenario id (``None`` = missing).
            polarity: The metric's ``(direction, target_value)``, or None.

        Returns:
            The winning ids in input order, or ``[]`` when undirected or fully tied.
        """
        present = {sid: v for sid, v in values.items() if v is not None}
        if not polarity or not present:
            return []
        direction, target = polarity
        if direction == "maximize":
            scores = dict(present)
            best = max(scores.values())
        elif direction == "minimize":
            scores = dict(present)
            best = min(scores.values())
        elif direction == "target" and target is not None:
            scores = {sid: abs(v - target) for sid, v in present.items()}
            best = min(scores.values())
        else:
            return []
        winners = [sid for sid, score in scores.items() if math.isclose(score, best, rel_tol=1e-9, abs_tol=1e-12)]
        # A full tie is not a winner; claiming one would be noise.
        if len(winners) == len(present) > 1:
            return []
        return winners

    @staticmethod
    def _best_scenario(
        values: Dict[str, float],
        polarity: Optional[Tuple[str, Optional[float]]],
    ) -> Optional[str]:
        """Pick the single winning scenario for one metric, or None.

        Args:
            values: Metric value per scenario id.
            polarity: The metric's ``(direction, target_value)``, or None.

        Returns:
            The winner id, or ``None`` when no direction is known, every
            scenario ties, or several scenarios tie for best.
        """
        winners = WhatIfToolkit._best_scenarios(values, polarity)
        return winners[0] if len(winners) == 1 else None

    @staticmethod
    def _metric_identity(state: ScenarioState, metric: str) -> Any:
        """How a metric is defined in a scenario (``None`` = raw column)."""
        for derived in state.derived_metrics:
            if derived.name == metric:
                return derived.to_definition().model_dump(mode="json")
        if state.definition is not None:
            for declared in state.definition.metrics:
                if declared.name == metric:
                    return declared.model_dump(mode="json")
        return None

    @staticmethod
    def _horizon(state: ScenarioState) -> Any:
        temporal = state.definition.temporal if state.definition is not None else None
        return None if temporal is None else (temporal.start.isoformat(), temporal.end.isoformat())

    def _check_compatible(self, scenarios: List[ScenarioState], metric_names: List[str]) -> None:
        """Same base/fingerprint, metadata, horizon and compared-metric definitions."""
        first = scenarios[0]
        for other in scenarios[1:]:
            if other.base_fingerprint != first.base_fingerprint:
                raise WhatIfToolkitError(
                    "INCOMPATIBLE_SCENARIOS", "scenarios were built on different base datasets", field="scenario_ids"
                )
            if other.metadata != first.metadata:
                raise WhatIfToolkitError(
                    "INCOMPATIBLE_SCENARIOS",
                    "scenarios declare different unit/granularity metadata",
                    field="scenario_ids",
                )
            if self._horizon(other) != self._horizon(first):
                raise WhatIfToolkitError(
                    "INCOMPATIBLE_SCENARIOS", "scenarios use different temporal horizons", field="scenario_ids"
                )
        for metric in metric_names:
            identities = [json.dumps(self._metric_identity(s, metric), sort_keys=True, default=str) for s in scenarios]
            if len(set(identities)) > 1:
                raise WhatIfToolkitError(
                    "INCOMPATIBLE_SCENARIOS",
                    f"metric '{metric}' is defined differently across scenarios",
                    field="metrics",
                )

    @staticmethod
    def _current_summary(state: ScenarioState) -> Dict[str, Any]:
        for run in reversed(state.runs):
            if run.revision == state.solved_revision:
                return run.summary
        return {}

    async def compare_scenarios(
        self,
        scenario_ids: List[str],
        *,
        output_format: str = "text",
    ) -> Union[str, Dict[str, Any]]:
        """Compare two or more simulated scenarios side by side.
        All scenarios must be in the caller's scope, built on the same base dataset and
        solved at their CURRENT revision (is_solved=True). Returns a comparison matrix
        that marks every tied winner per metric, ranking each metric by the objective
        declared for it (via set_constraints). A metric missing from a scenario shows
        n/a, never zero. Metrics with no declared objective are shown but left
        unranked, because "better" is not defined for them.
        """
        fmt = self._check_format(output_format)
        try:
            return await self._compare(scenario_ids, fmt)
        except WhatIfToolkitError as exc:
            return self._fail(exc, fmt)

    async def _compare(self, scenario_ids: List[str], fmt: str) -> Union[str, Dict[str, Any]]:
        job = await self._begin_job()
        if len(scenario_ids) < 2:
            raise WhatIfToolkitError(
                "INVALID_ACTION", "At least 2 scenario IDs are required for comparison", field="scenario_ids"
            )
        scenarios: List[ScenarioState] = []
        for sid in scenario_ids:
            state = self._get_state(job, sid)
            problems = self._invalidate_if_drifted(state, job)
            if problems:
                raise problems[0]
            if not state.is_solved:
                raise WhatIfToolkitError(
                    "SCENARIO_NOT_SOLVED",
                    f"Scenario '{sid}' has not been simulated at its current revision. Run simulate first.",
                    field="scenario_ids",
                )
            scenarios.append(state)

        # Collect metrics from each scenario's current summary; None = missing.
        header_ids = [s.id for s in scenarios]
        all_metrics: Dict[str, Dict[str, Optional[float]]] = {}
        for scenario in scenarios:
            for metric, delta in (self._current_summary(scenario).get("metrics") or {}).items():
                all_metrics.setdefault(metric, {})[scenario.id] = delta.get("value")
        shared = [m for m, values in all_metrics.items() if len(values) > 1]
        self._check_compatible(scenarios, shared)
        for values in all_metrics.values():
            for sid in header_ids:
                values.setdefault(sid, None)

        polarity = self._metric_polarity(scenarios)
        ranking: Dict[str, Dict[str, Any]] = {}
        for metric, values in all_metrics.items():
            metric_polarity = polarity.get(metric)
            winners = self._best_scenarios(values, metric_polarity)
            present = [v for v in values.values() if v is not None]
            ranking[metric] = {
                "values": {sid: values[sid] for sid in header_ids},
                "direction": metric_polarity[0] if metric_polarity else None,
                "winners": winners,
                "tied": bool(metric_polarity) and len(present) > 1 and not winners,
            }
        transforms = {s.id: [p.model_dump() for p in s.transforms] for s in scenarios if s.transforms}

        if fmt == "structured":
            return {
                "status": "ok",
                "scenarios": [
                    {
                        "scenario_id": s.id,
                        "description": s.description,
                        "revision": s.definition_revision,
                        "definition_fingerprint": s.definition_fingerprint,
                    }
                    for s in scenarios
                ],
                "base_fingerprint": scenarios[0].base_fingerprint,
                "metrics": ranking,
                "unranked": [m for m, info in ranking.items() if info["direction"] is None],
                "transforms": transforms,
            }

        header = "| Metric | " + " | ".join(header_ids) + " | Best |"
        separator = "|--------|" + "|".join(["--------"] * len(header_ids)) + "|------|"
        rows = []
        unranked: List[str] = []
        for metric, info in ranking.items():
            winners = info["winners"]
            if info["direction"] is None:
                unranked.append(metric)
            row_vals = []
            for sid in header_ids:
                val = info["values"][sid]
                marker = " ^" if sid in winners else ""
                row_vals.append(f"{_fmt(val)}{marker}")
            goal = f" ({info['direction']})" if info["direction"] else ""
            if winners:
                best_cell = ", ".join(winners)
            elif info["tied"]:
                best_cell = "tie"
            else:
                best_cell = "n/a"
            rows.append(f"| {metric}{goal} | " + " | ".join(row_vals) + f" | {best_cell} |")

        lines = ["Scenario Comparison:", "", header, separator]
        lines.extend(rows)
        lines.append("")
        if unranked:
            lines.append(
                f"Not ranked ({', '.join(unranked)}): no objective declares "
                f"whether higher or lower is better for these metrics, so no "
                f"scenario is marked best. Lower is NOT assumed for costs. "
                f"Use set_constraints to declare an objective (for example "
                f"minimize expenses) if you need them ranked."
            )
            lines.append("")
        for scenario in scenarios:
            run_actions = (self._current_summary(scenario) or {}).get("actions_applied", 0)
            lines.append(
                f"  {scenario.id}: {scenario.description} "
                f"({run_actions} actions, revision {scenario.definition_revision})"
            )
        for sid, pins in transforms.items():
            for pin in pins:
                lines.append(
                    f"  {sid} transform {pin['transformer']}@{pin['version']} params={json.dumps(pin['params'], sort_keys=True)}"
                )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Tool 7: get_scenario
    # ------------------------------------------------------------------

    async def get_scenario(self, scenario_id: str, revision: Optional[int] = None) -> Dict[str, Any]:
        """Return the authorized definition, revision history entry and run summaries.
        Never returns raw rows or scenarios of another scope. Pass revision to read an
        earlier revision of the definition (histories stay readable without re-running code).
        """
        try:
            job = await self._begin_job()
            state = self._get_state(job, scenario_id)
            problems = self._invalidate_if_drifted(state, job)
            target = state.definition_revision if revision is None else revision
            snapshot = state.revisions.get(target)
            if snapshot is None:
                raise WhatIfToolkitError(
                    "REVISION_NOT_FOUND", f"Scenario '{scenario_id}' has no revision {revision}.", field="revision"
                )
            runs = [
                {
                    "run_id": run.run_id,
                    "revision": run.revision,
                    "result_dataset": run.result_name if run.registered else None,
                    "summary": run.summary,
                }
                for run in state.runs
                if run.revision == target
            ]
            return {
                "status": "ok",
                "scenario_id": state.id,
                "dataset": state.df_name,
                "definition_revision": state.definition_revision,
                "revision": target,
                "solved": state.is_solved and target == state.definition_revision,
                "base_fingerprint": state.base_fingerprint,
                "definition": snapshot,
                "runs": runs,
                "summary": runs[-1]["summary"] if runs else None,
                "warnings": [problem.as_dict()["error"] for problem in problems],
            }
        except WhatIfToolkitError as exc:
            return exc.as_dict()

    # ------------------------------------------------------------------
    # Tool 8: clone_scenario
    # ------------------------------------------------------------------

    async def clone_scenario(self, scenario_id: str, description: str) -> Dict[str, Any]:
        """Clone a scenario's definition and immutable base into a NEW scenario ID.
        The clone shares the same base fingerprint, starts at revision 1 and has no
        solved result. Curated transforms are re-authorized for the current scope.
        """
        try:
            job = await self._begin_job()
            source = self._get_state(job, scenario_id)
            problems = self._invalidate_if_drifted(source, job)
            if problems:
                raise problems[0]
            self._ensure_capacity(job.scope, new_scenarios=1)
            key = (source.scope, source.base_fingerprint)
            snapshot = self._snapshots.get(key)
            if snapshot is None:
                raise WhatIfToolkitError(
                    "SCENARIO_NOT_FOUND", f"Scenario '{scenario_id}' not found.", field="scenario_id"
                )
            snapshot.refs += 1
            clone = ScenarioState(
                id=self._generate_id(),
                description=description,
                df_name=source.df_name,
                df=snapshot.df,
                derived_metrics=[m.model_copy(deep=True) for m in source.derived_metrics],
                actions=[a.model_copy(deep=True) if isinstance(a, BaseModel) else dict(a) for a in source.actions],
                objectives=[o.model_copy(deep=True) for o in source.objectives],
                constraints=[c.model_copy(deep=True) for c in source.constraints],
                scope=source.scope,
                base_fingerprint=source.base_fingerprint,
                metadata=dict(source.metadata),
                definition=source.definition.model_copy(deep=True) if source.definition is not None else None,
                canonical_actions=[a.model_copy(deep=True) for a in source.canonical_actions],
                transforms=[p.model_copy(deep=True) for p in source.transforms],
                origin_dm=source.origin_dm,
                origin_pandas=source.origin_pandas,
            )
            self._record_revision(clone)
            self._scenarios[clone.id] = clone
            return {
                "status": "ok",
                "scenario_id": clone.id,
                "cloned_from": source.id,
                "definition_revision": clone.definition_revision,
                "base_fingerprint": clone.base_fingerprint,
                "definition_fingerprint": clone.definition_fingerprint,
                "solved": False,
            }
        except WhatIfToolkitError as exc:
            return exc.as_dict()

    # ------------------------------------------------------------------
    # Tool 9: list_transformers
    # ------------------------------------------------------------------

    async def list_transformers(self) -> List[Dict[str, Any]]:
        """Discover the curated Python transformations authorized for this scope.
        Returns name, version, digest, description, parameter schema, input aliases,
        required/written columns, output types, row-change flag and optimizable
        parameters. Never returns code, paths, models or callables; unauthorized names
        are not listed and a scope without grants sees an empty list.
        """
        job = await self._begin_job()
        listing = []
        for name in sorted(job.authorized):
            described = job.authorized[name].describe()
            described["digest"] = described["code_digest"]
            described["aliases"] = sorted(described["requires_columns"])
            listing.append(described)
        return listing


# ===== Integration Helper =====


WHATIF_PROMPT_LAYER = "whatif_toolkit"


def inject_whatif_system_prompt(
    agent: Any,
    prompt: str = WHATIF_TOOLKIT_SYSTEM_PROMPT,
) -> Optional[str]:
    """Put the toolkit's usage instructions into an agent's system prompt.

    Without these instructions the model sees terse docstrings and no guidance
    on how they chain, so it tends to fall back to whatever general-purpose
    tool it already trusts.

    Agents assemble their prompt in more than one way, and the mechanisms are
    not interchangeable: bots driven by a ``PromptBuilder`` build from layers
    and ignore ``system_prompt_template`` entirely, so appending to the latter
    reaches nothing. Each mechanism is therefore tried in order of specificity
    and the one that applied is reported back, so a caller can tell injection
    apart from silent failure.

    Args:
        agent: The agent to inject into.
        prompt: The instructions to add.

    Returns:
        The name of the mechanism used, or ``None`` if the agent exposes no
        way to extend its system prompt.
    """
    # 1. An explicit API, if the agent offers one.
    adder = getattr(agent, "add_system_prompt", None)
    if callable(adder):
        adder(prompt)
        return "add_system_prompt"

    # 2. The composable prompt builder — the path a modern bot actually
    #    renders from. Imported lazily: parrot.bots imports this module, so a
    #    module-level import would close a cycle.
    builder = getattr(agent, "prompt_builder", None)
    if builder is not None:
        try:
            from parrot.bots.prompts import LayerPriority, PromptLayer

            if WHATIF_PROMPT_LAYER not in builder.layer_names:
                builder.add(
                    PromptLayer(
                        name=WHATIF_PROMPT_LAYER,
                        priority=LayerPriority.CUSTOM,
                        template=prompt,
                    )
                )
            return "prompt_builder"
        except Exception:  # noqa: BLE001 - fall through to the legacy path
            pass

    # 3. Legacy template used by bots without a builder.
    if hasattr(agent, "system_prompt_template"):
        current = agent.system_prompt_template or ""
        if prompt not in current:
            agent.system_prompt_template = f"{current}\n\n{prompt}"
        return "system_prompt_template"

    return None


def integrate_whatif_toolkit(
    agent: Any,
    dataset_manager: Optional[Any] = None,
    pandas_tool: Optional[Any] = None,
    *,
    transform_catalog_factory: Optional[Callable[[], Mapping[str, CuratedTransformRegistration]]] = None,
    allowed_transformers_provider: Optional[Callable[[], FrozenSet[str]]] = None,
) -> WhatIfToolkit:
    """Integrate WhatIfToolkit into an agent (idempotent).

    The agent's CURRENT dataset manager (``_dataset_manager``) and pandas tool
    (``_get_python_pandas_tool()``) are resolved on every call through
    providers, never captured at construction. Registers all tools and adds
    the system prompt; integrating the same agent twice returns the same
    toolkit and registers nothing again.

    Args:
        agent: The agent to integrate with.
        dataset_manager: Optional fixed DatasetManager instance.
        pandas_tool: Optional fixed PythonPandasTool instance.
        transform_catalog_factory: Trusted host factory for curated transforms.
        allowed_transformers_provider: Trusted per-call allowlist provider.

    Returns:
        The configured WhatIfToolkit instance.
    """
    existing = getattr(agent, "_whatif_toolkit", None)
    if isinstance(existing, WhatIfToolkit):
        requested_factory_change = (
            transform_catalog_factory is not None and transform_catalog_factory is not existing._catalog_factory
        )
        requested_allowlist_change = (
            allowed_transformers_provider is not None
            and allowed_transformers_provider is not existing._allowed_provider
        )
        if existing._scenarios and (requested_factory_change or requested_allowlist_change):
            raise WhatIfToolkitError(
                "INVALID_TRANSFORM_CONFIG",
                "curated transform configuration cannot change after scenarios exist",
                field="transform_catalog_factory",
            )
        if not existing._scenarios:
            factory = transform_catalog_factory if transform_catalog_factory is not None else existing._catalog_factory
            allowlist = (
                allowed_transformers_provider
                if allowed_transformers_provider is not None
                else existing._allowed_provider
            )
            if factory is not existing._catalog_factory:
                existing._validate_factory(factory)
                existing._catalog_factory = factory
                existing._runtime = ScenarioRuntime(
                    existing._limits,
                    transform_catalog_factory=factory,
                )
            existing._allowed_provider = allowlist
        if dataset_manager is not None:
            existing._dm = dataset_manager
        if pandas_tool is not None:
            existing._pandas = pandas_tool
        return existing

    toolkit = WhatIfToolkit(
        dataset_manager=dataset_manager,
        pandas_tool=pandas_tool,
        transform_catalog_factory=transform_catalog_factory,
        allowed_transformers_provider=allowed_transformers_provider,
    )
    toolkit._parent_agent = agent
    try:
        agent._whatif_toolkit = toolkit
    except AttributeError:  # slotted/frozen host: integration still works, just not idempotent
        pass

    # Register all tools from toolkit
    for tool in toolkit.get_tools():
        manager = getattr(agent, "tool_manager", None)
        register = getattr(manager, "register", None)
        if not callable(register):
            register = getattr(manager, "register_tool", None)
        if callable(register):
            register(tool)

    # Add system prompt. Failing to inject leaves the model without any
    # guidance on how to drive the tools, so say so rather than
    # returning a toolkit that looks wired up but is not.
    mechanism = inject_whatif_system_prompt(agent)
    if mechanism is None:
        logging.getLogger(__name__).warning(
            "WhatIfToolkit: could not inject its system prompt into %s -- the "
            "agent exposes neither add_system_prompt(), a prompt_builder, nor "
            "system_prompt_template. The tools are registered but the model "
            "has no instructions on how to use them; add "
            "WHATIF_TOOLKIT_SYSTEM_PROMPT to the agent's prompt yourself.",
            type(agent).__name__,
        )

    return toolkit
