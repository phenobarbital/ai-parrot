"""Bounded spawn execution for trusted WhatIf jobs.

Every async simulation is solved in a dedicated ``spawn`` child process so the
event loop stays responsive and a job can really be stopped (``Future.cancel``
cannot stop CPU work in Python 3.12). The child receives only data and
host-approved *descriptors* (names, versions, digests, an importable factory
reference); it rebuilds the curated catalog itself and verifies every identity
before running anything. Process isolation here bounds time, memory handling
and cleanup; it is NOT a security sandbox for untrusted code.
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import math
import multiprocessing
import os
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
import numpy as np
from scipy.optimize import brentq

from parrot_tools.montecarlo import MonteCarloSimulationTool, VariableDistribution
from parrot_tools.sensitivity_analysis import SensitivityAnalysisTool
from parrot_tools.whatif import (
    CuratedTransformRegistration,
    DerivedMetric,
    ScenarioResult,
    WhatIfAction,
    WhatIfConstraint,
    WhatIfDSL,
    WhatIfObjective,
)
from parrot_tools.whatif_models import (
    DecisionVariable,
    ExecutionLimits,
    ScenarioDefinition,
    TransformParameterBinding,
    TransformProvenance,
)

logger = logging.getLogger(__name__)

#: Seconds the parent waits for the child's handshake (imports + payload load).
_STARTUP_TIMEOUT_S = 60.0
#: Extra seconds after ``timeout_s`` before the parent kills a child that did not answer.
_DEADLINE_GRACE_S = 1.0
#: Async polling interval of the supervision loop.
_POLL_S = 0.01
#: Seconds granted to ``terminate``/``kill`` before the next escalation.
_REAP_GRACE_S = 2.0
#: Child-side parent-liveness/cancellation check interval.
_WATCHDOG_S = 0.2


# ===== Job payload (data and descriptors only) =====


@dataclass(frozen=True)
class _JobSpec:
    """Picklable job: frames, definitions and descriptors; never catalogs, agents or credentials."""

    df: pd.DataFrame
    name: str
    definition: Optional[ScenarioDefinition]
    derived_metrics: Tuple[DerivedMetric, ...]
    legacy_actions: Tuple[Any, ...]
    objectives: Tuple[WhatIfObjective, ...]
    constraints: Tuple[WhatIfConstraint, ...]
    algorithm: str
    max_actions: int
    mode: str
    limits: ExecutionLimits
    pins: Tuple[TransformProvenance, ...]
    factory: Optional[Tuple[str, str]]


@dataclass(frozen=True)
class _AnalysisSpec:
    """Picklable known-analysis job; parameters contain JSON data, never callables."""

    df: pd.DataFrame
    definition: ScenarioDefinition
    analysis: str
    parameters: Dict[str, Any]
    source: str
    legacy_actions: Tuple[Any, ...]
    pins: Tuple[TransformProvenance, ...]
    factory: Optional[Tuple[str, str]]
    limits: ExecutionLimits


@dataclass(eq=False)
class _RunJob:
    """Parent-side bookkeeping of one admitted job (identity-hashed)."""

    cancel_requested: bool = False


# ===== DSL assembly (shared by the toolkit's validation probe and the child) =====


def _apply_goals(
    dsl: WhatIfDSL, objectives: Sequence[WhatIfObjective], constraints: Sequence[WhatIfConstraint]
) -> None:
    """Map objectives and constraints onto DSL calls."""
    for obj in objectives:
        obj_type = obj.type.lower()
        if obj_type == "minimize":
            dsl.minimize(obj.metric, weight=obj.weight)
        elif obj_type == "maximize":
            dsl.maximize(obj.metric, weight=obj.weight)
        elif obj_type == "target":
            dsl.target(obj.metric, obj.target_value, weight=obj.weight)
    for con in constraints:
        con_type = con.type.lower()
        if con_type == "max_change":
            dsl.constrain_change(con.metric, con.value)
        elif con_type == "min_value":
            dsl.constrain_min(con.metric, con.value)
        elif con_type == "max_value":
            dsl.constrain_max(con.metric, con.value)
        elif con_type == "ratio":
            dsl.constrain_ratio(con.metric, con.reference_metric, con.value)


def _configure_actions(dsl: WhatIfDSL, actions: Sequence[Any]) -> None:
    """Map legacy ``WhatIfAction`` objects/dicts onto DSL ``can_*`` calls."""
    for action in actions:
        if isinstance(action, dict):
            action_type = action.get("type", "").lower()
            params = action.get("parameters", {})
            target = action.get("target", "")
        else:
            action_type = action.type.lower()
            params = action.parameters if hasattr(action, "parameters") else {}
            target = action.target if hasattr(action, "target") else ""

        params = WhatIfAction(type=action_type, target=target, parameters=params).percentage_parameters()

        if action_type == "close_region":
            dsl.can_close_regions(params.get("regions"))
        elif action_type == "exclude_values":
            dsl.can_exclude_values(params.get("column", target), params.get("values"))
        elif action_type == "adjust_metric":
            dsl.can_adjust_metric(
                metric=target,
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", 50),
                group_by=params.get("group_by"),
            )
        elif action_type == "scale_proportional":
            dsl.can_scale_proportional(
                base_column=target,
                affected_columns=params.get("affected_columns", []),
                min_pct=params.get("min_pct", -50),
                max_pct=params.get("max_pct", 100),
                group_by=params.get("group_by"),
            )
        elif action_type == "scale_entity":
            dsl.can_scale_entity(
                entity_column=params.get("entity_column", target),
                target_columns=params.get("target_columns", []),
                entities=params.get("entities"),
                min_pct=params.get("min_pct", -100),
                max_pct=params.get("max_pct", 0),
            )


def _build_dsl(spec: _JobSpec, transforms: Mapping[str, CuratedTransformRegistration]) -> WhatIfDSL:
    """Assemble the DSL of one job from its descriptors (child side)."""
    if spec.definition is None:
        dsl = WhatIfDSL(spec.df, name=spec.name)
    else:
        dsl = WhatIfDSL(spec.df, name=spec.name, definition=spec.definition, transforms=dict(transforms))
    for metric in spec.derived_metrics:
        dsl.calculator.register_definition(metric.to_definition())
        dsl.calculator.descriptions[metric.name] = metric.description or ""
    dsl.initialize_optimizer()
    _apply_goals(dsl, spec.objectives, spec.constraints)
    _configure_actions(dsl, spec.legacy_actions)
    return dsl


# ===== Factory references =====


def _factory_reference(factory: Any) -> Tuple[str, str]:
    """Return ``(module, qualname)`` of an importable module-level factory; reject closures/lambdas."""
    qualname = getattr(factory, "__qualname__", "")
    module_name = getattr(factory, "__module__", None)
    problem: Optional[str] = None
    if not callable(factory) or not qualname or not module_name:
        problem = "transform_catalog_factory must be an importable module-level function"
    elif "<lambda>" in qualname or "<locals>" in qualname:
        problem = "transform_catalog_factory must not be a lambda or closure"
    elif module_name == "__main__":
        problem = "transform_catalog_factory cannot live in __main__; a spawned child cannot import it"
    else:
        try:
            target: Any = importlib.import_module(module_name)
            for part in qualname.split("."):
                target = getattr(target, part)
        except Exception:  # noqa: BLE001 - any import problem means "not rebuildable"
            target = None
        if target is not factory:
            problem = "transform_catalog_factory cannot be rebuilt by import"
    if problem:
        raise ValueError(f"INVALID_TRANSFORM_CONFIG: {problem}")
    return module_name, qualname  # type: ignore[return-value]


def _rebuild_catalog(
    factory: Optional[Tuple[str, str]], pins: Sequence[TransformProvenance]
) -> Dict[str, CuratedTransformRegistration]:
    """Child side: run the host factory once and verify every pinned identity.

    Raises:
        ValueError: ``TRANSFORM_NOT_AVAILABLE`` for a missing/foreign registration or
            ``TRANSFORM_VERSION_MISMATCH`` when version, code digest or contract digest differ.
    """
    if not pins:
        return {}
    if factory is None:
        raise ValueError("TRANSFORM_NOT_AVAILABLE: no curated transform catalog is configured.")
    target: Any = importlib.import_module(factory[0])
    for part in factory[1].split("."):
        target = getattr(target, part)
    catalog = dict(target())
    rebuilt: Dict[str, CuratedTransformRegistration] = {}
    for pin in pins:
        registration = catalog.get(pin.transformer)
        if not isinstance(registration, CuratedTransformRegistration) or registration.name != pin.transformer:
            raise ValueError(
                f"TRANSFORM_NOT_AVAILABLE: Transformer '{pin.transformer}' is not available in this scope."
            )
        if (
            registration.version != pin.version
            or registration.code_digest != pin.code_digest
            or registration.contract_digest != pin.contract_digest
        ):
            raise ValueError(
                f"TRANSFORM_VERSION_MISMATCH: Transformer '{pin.transformer}' no longer matches the pinned "
                "version, code digest and contract."
            )
        rebuilt[pin.transformer] = registration
    return rebuilt


# ===== Child process =====


def _watchdog(cancel_conn: Any, parent_pid: int) -> None:
    """Exit the child as soon as the parent closes the cancel channel or disappears.

    The channel is a pipe, not a ``multiprocessing.Event``: ``Event.set()`` blocks forever when a
    waiter was killed while sleeping, and EOF also fires when the parent process itself dies.
    """
    while True:
        try:
            if cancel_conn.poll(_WATCHDOG_S) or os.getppid() != parent_pid:
                os._exit(0)
        except (OSError, EOFError):
            os._exit(0)


def _child_main(conn: Any, cancel_conn: Any, parent_pid: int, spec: _JobSpec) -> None:
    """Spawned entry point: handshake, rebuild the catalog, solve, answer once."""
    try:
        threading.Thread(target=_watchdog, args=(cancel_conn, parent_pid), daemon=True).start()
        conn.send(("hello", os.getpid()))
        transforms = _rebuild_catalog(spec.factory, spec.pins)
        dsl = _build_dsl(spec, transforms)
        result = dsl.solve(spec.max_actions, spec.algorithm, mode=spec.mode, limits=spec.limits)
        conn.send(("result", result))
    except ValueError as exc:
        _answer(conn, ("error", str(exc)))
    except BaseException as exc:  # noqa: BLE001 - the parent only needs the exception type
        _answer(conn, ("failed", type(exc).__name__))
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - nothing left to report to
            pass


def _analysis_child_main(conn: Any, cancel_conn: Any, parent_pid: int, spec: _AnalysisSpec) -> None:
    """Spawned entry point for the three bounded, known scenario analyses."""
    try:
        threading.Thread(target=_watchdog, args=(cancel_conn, parent_pid), daemon=True).start()
        conn.send(("hello", os.getpid()))
        transforms = _rebuild_catalog(spec.factory, spec.pins)
        result = _run_known_analysis(spec, transforms)
        conn.send(("analysis", result))
    except ValueError as exc:
        _answer(conn, ("error", str(exc)))
    except BaseException as exc:  # noqa: BLE001 - parent receives only a sanitized type
        _answer(conn, ("failed", type(exc).__name__))
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001 - nothing left to report to
            pass


def _sequence_dsl(
    spec: _AnalysisSpec,
    transforms: Mapping[str, CuratedTransformRegistration],
    frame: pd.DataFrame,
    bindings: Mapping[str, Sequence[TransformParameterBinding]],
) -> WhatIfDSL:
    """Build the declared action sequence over ``frame`` with only ``bindings`` left to resolve.

    The definition's own decisions are dropped: an analysis runs the declared action
    parameters, and only an explicit ``parameter_bindings`` entry replaces one of them.
    """
    definition = spec.definition.model_copy(update={"decisions": []})
    dsl = WhatIfDSL(frame, name="scenario-analysis", definition=definition, transforms=transforms)
    for variable_id, variable_bindings in bindings.items():
        dsl.add_decision(
            DecisionVariable(
                id=variable_id,
                domain="real",
                lower=0.0,
                upper=0.0,
                step=1.0,
                transform_bindings=list(variable_bindings),
            )
        )
    _configure_actions(dsl, spec.legacy_actions)
    return dsl


@dataclass(frozen=True)
class _Analysis:
    """One analysis job: the common evaluator plus what is needed to run the sequence per sample."""

    spec: _AnalysisSpec
    transforms: Mapping[str, CuratedTransformRegistration]
    bindings: Mapping[str, List[TransformParameterBinding]]
    dsl: WhatIfDSL

    def scenario_frame(self, frame: pd.DataFrame, assignments: Mapping[str, float]) -> pd.DataFrame:
        """Turn one (possibly varied) input into the frame to evaluate.

        With ``source="base"`` the declared sequence runs exactly once over ``frame``. A solved
        result already contains its actions, so with ``source="result"`` nothing is applied again.
        """
        if self.spec.source == "result" or not (self.spec.definition.actions or self.spec.legacy_actions):
            return frame
        if frame is self.spec.df and set(assignments) == set(self.bindings):
            dsl = self.dsl
        else:
            active = {variable_id: self.bindings[variable_id] for variable_id in assignments}
            dsl = _sequence_dsl(self.spec, self.transforms, frame, active)
        result, _ = dsl._apply_declared(assignments)  # noqa: SLF001 - same-domain runtime seam
        return result


def _prepare_analysis(
    spec: _AnalysisSpec,
    transforms: Mapping[str, CuratedTransformRegistration],
) -> _Analysis:
    """Validate explicit curated bindings and build the evaluator shared by every sample."""
    raw_bindings = spec.parameters.get("parameter_bindings", [])
    bindings = [TransformParameterBinding.model_validate(item) for item in raw_bindings]
    targets = [(binding.action_id, binding.parameter) for binding in bindings]
    if len(targets) != len(set(targets)):
        raise ValueError("INVALID_ACTION: duplicate parameter binding target")
    grouped: Dict[str, List[TransformParameterBinding]] = {}
    for binding in bindings:
        grouped.setdefault(binding.variable_id, []).append(binding)

    dsl = _sequence_dsl(spec, transforms, spec.df, grouped)
    dsl.initialize_optimizer()
    constraints = [WhatIfConstraint.model_validate(item) for item in spec.parameters.get("_constraints", [])]
    _apply_goals(dsl, [], constraints)
    return _Analysis(spec=spec, transforms=transforms, bindings=grouped, dsl=dsl)


def _require_numeric(frame: pd.DataFrame, column: str) -> None:
    """Reject a variable that is not a numeric column of the analyzed frame."""
    if column not in frame.columns or not pd.api.types.is_numeric_dtype(frame[column]):
        raise ValueError(f"INVALID_DOMAIN: variable column '{column}' is missing or non-numeric")


def _sample_frame(
    job: _Analysis,
    assignments: Mapping[str, float],
    column_samples: Mapping[str, tuple[VariableDistribution, float]],
) -> pd.DataFrame:
    """Create one candidate from the declared snapshot without accumulating prior samples."""
    frame = job.spec.df
    if column_samples:
        frame = frame.copy()
        for column, (variable, sampled) in column_samples.items():
            _require_numeric(frame, column)
            if variable.sampling_mode == "multiplier":
                frame[column] = frame[column] * sampled
            else:
                frame[column] = sampled
    return job.scenario_frame(frame, assignments)


def _metric_value(dsl: WhatIfDSL, frame: pd.DataFrame, metric: str) -> float:
    """Evaluate one finite target through the scenario's common metric calculator."""
    if dsl.definition is not None and dsl.definition.temporal is not None:
        candidate = dsl._candidate(frame, {}, [])  # noqa: SLF001 - common temporal evaluator
        metric_data = candidate.metrics.get(metric)
        if not metric_data or metric_data.get("value") is None:
            raise ValueError(f"UNDEFINED_METRIC: metric '{metric}' is undefined")
        value = float(metric_data["value"])
    else:
        value = dsl.calculator.get_base_value(frame, metric)
    if not math.isfinite(value):
        raise ValueError(f"UNDEFINED_METRIC: metric '{metric}' is not finite")
    return float(value)


def _sample_assignments(
    rng: np.random.Generator,
    variables: Sequence[VariableDistribution],
    binding_ids: set[str],
) -> tuple[Dict[str, float], Dict[str, tuple[VariableDistribution, float]]]:
    """Sample independent declared variables and separate bindings from columns."""
    assignments: Dict[str, float] = {}
    columns: Dict[str, tuple[VariableDistribution, float]] = {}
    for variable in variables:
        sampled = MonteCarloSimulationTool._sample(rng, variable)  # noqa: SLF001 - shared statistical evaluator
        if variable.variable_id is not None:
            if variable.variable_id not in binding_ids:
                raise ValueError(f"INVALID_ACTION: no binding declared for variable '{variable.variable_id}'")
            assignments[variable.variable_id] = sampled
        else:
            assert variable.column is not None
            columns[variable.column] = (variable, sampled)
    return assignments, columns


def _constraint_counts(dsl: WhatIfDSL, frame: pd.DataFrame, counts: Dict[str, int]) -> None:
    """Accumulate empirical violations from the same materialized candidate evaluation."""
    if not dsl.constraints:
        return
    if dsl.definition is not None and dsl.definition.temporal is not None:
        assessments = [(evaluation, "") for evaluation in dsl._candidate(frame, {}, []).constraints]  # noqa: SLF001
    else:
        metrics = dsl.optimizer.evaluate_scenario(frame)
        assessments = dsl.optimizer.assess_constraints(metrics, dsl.constraints)
    for evaluation, _ in assessments:
        key = f"{evaluation.metric}:{evaluation.limit}"
        if evaluation.status != "satisfied":
            counts[key] = counts.get(key, 0) + 1
        else:
            counts.setdefault(key, 0)


def _run_monte_carlo_analysis(job: _Analysis) -> Dict[str, Any]:
    """Run seeded conditional statistics and expose invalid samples without clipping."""
    parameters = job.spec.parameters
    dsl, binding_ids = job.dsl, set(job.bindings)
    variables = [VariableDistribution.model_validate(item) for item in parameters.get("variables", [])]
    if not variables:
        raise ValueError("INVALID_DOMAIN: variables must not be empty")
    target_metrics = [str(metric) for metric in parameters.get("target_metrics", [])]
    if not target_metrics:
        raise ValueError("UNKNOWN_METRIC: target_metrics must not be empty")
    n_simulations = int(parameters.get("n_simulations", 10000))
    if n_simulations < 1 or n_simulations > 100000:
        raise ValueError("RESOURCE_LIMIT: n_simulations must be between 1 and 100000")
    levels = [float(level) for level in parameters.get("confidence_levels", [0.05, 0.5, 0.95])]
    if not levels or len(levels) != len(set(levels)) or any(not 0 <= level <= 1 for level in levels):
        raise ValueError("INVALID_DOMAIN: confidence_levels must be unique values between 0 and 1")
    seed = int(parameters.get("seed")) if parameters.get("seed") is not None else secrets.randbits(63)
    if seed < 0:
        raise ValueError("INVALID_DOMAIN: seed must be non-negative")
    rng = np.random.default_rng(seed)
    arrays = {metric: np.full(n_simulations, np.nan, dtype=float) for metric in target_metrics}
    violations: Dict[str, int] = {}
    # A sequence that cannot run at all must fail with its own error, not as N invalid samples.
    job.scenario_frame(job.spec.df, {})
    for index in range(n_simulations):
        try:
            assignments, columns = _sample_assignments(rng, variables, binding_ids)
            frame = _sample_frame(job, assignments, columns)
            values = {metric: _metric_value(dsl, frame, metric) for metric in target_metrics}
            _constraint_counts(dsl, frame, violations)
            for metric, value in values.items():
                arrays[metric][index] = value
        except (ArithmeticError, TypeError, ValueError):
            continue
    jointly_valid = np.ones(n_simulations, dtype=bool)
    for values in arrays.values():
        jointly_valid &= np.isfinite(values)
    valid_count = int(jointly_valid.sum())
    invalid_count = n_simulations - valid_count
    if not valid_count:
        raise ValueError("INVALID_DOMAIN: no valid Monte Carlo samples were produced")
    percentiles = {
        metric: {
            f"P{int(level * 100)}": float(value)
            for level, value in zip(
                levels, np.percentile(values[jointly_valid], np.asarray(levels) * 100), strict=False
            )
        }
        for metric, values in arrays.items()
    }
    return {
        "analysis": "monte_carlo",
        "seed": seed,
        "sample_size": n_simulations,
        "valid_samples": valid_count,
        "invalid_samples": invalid_count,
        "invalid_fraction": invalid_count / n_simulations,
        "samples": {
            metric: [float(value) if math.isfinite(value) else None for value in values]
            for metric, values in arrays.items()
        },
        "percentiles": percentiles,
        "constraint_violation_probability": {key: count / valid_count for key, count in violations.items()},
    }


def _variation_frame(job: _Analysis, variable: str, point: float, mode: str) -> pd.DataFrame:
    """Evaluate a sensitivity/threshold point from the same declared snapshot.

    ``mode`` is ``percent``, ``absolute``, ``value`` (every row takes the point) or ``total``
    (the column is rescaled so that it adds up to the point).
    """
    base = job.spec.df
    if variable in job.bindings:
        return job.scenario_frame(base, {variable: point})
    if variable not in base.columns:
        raise ValueError(f"INVALID_DOMAIN: unknown variable '{variable}'")
    if mode == "value":
        frame = base.copy()
        frame[variable] = point
    elif mode == "total":
        frame = base.copy()
        current = float(frame[variable].sum())
        if current != 0:
            frame[variable] = frame[variable].astype(float) * (point / current)
        elif len(frame) > 0:
            frame[variable] = point / len(frame)
        else:
            raise ValueError("INVALID_DOMAIN: cannot vary a total on an empty dataframe")
    else:
        frame = SensitivityAnalysisTool._apply_variation(base, variable, point, mode)  # noqa: SLF001
    return job.scenario_frame(frame, {})


def _run_sensitivity_analysis(job: _Analysis) -> Dict[str, Any]:
    """Evaluate explicit points and preserve a structured tornado ranking."""
    parameters = job.spec.parameters
    target_metric = str(parameters.get("target_metric", ""))
    variations = parameters.get("variations")
    if not target_metric or not isinstance(variations, dict) or not variations:
        raise ValueError("INVALID_DOMAIN: target_metric and explicit variations are required")
    mode = str(parameters.get("variation_mode", "percent"))
    if mode not in {"percent", "absolute", "value"}:
        raise ValueError("INVALID_DOMAIN: variation_mode must be percent, absolute or value")
    # The unvaried scenario, so an impact never includes the effect of the fixed actions.
    baseline = _metric_value(job.dsl, job.scenario_frame(job.spec.df, {}), target_metric)
    ranking: List[Dict[str, Any]] = []
    for variable, raw_points in variations.items():
        points: List[Dict[str, float]] = []
        for raw_point in raw_points:
            point = float(raw_point)
            if not math.isfinite(point):
                raise ValueError("INVALID_DOMAIN: variations must be finite")
            value = _metric_value(job.dsl, _variation_frame(job, variable, point, mode), target_metric)
            points.append({"variation": point, "value": value, "impact": value - baseline})
        impacts = [point["impact"] for point in points]
        ranking.append(
            {
                "variable": variable,
                "low_impact": min(impacts),
                "high_impact": max(impacts),
                "range": max(impacts) - min(impacts),
                "points": points,
            }
        )
    ranking.sort(key=lambda result: result["range"], reverse=True)
    return {"analysis": "sensitivity", "target_metric": target_metric, "base_value": baseline, "ranking": ranking}


def _run_threshold_analysis(job: _Analysis) -> Dict[str, Any]:
    """Use sign-changing Brent roots for real domains and exact enumeration for integers."""
    parameters = job.spec.parameters
    variable = str(parameters.get("variable_id") or parameters.get("variable") or "")
    metric = str(parameters.get("target_metric", ""))
    target = float(parameters.get("target_value", 0.0))
    domain = parameters.get("domain", {})
    if isinstance(domain, str):
        kind = domain
        lower = float(parameters.get("lower"))
        upper = float(parameters.get("upper"))
        step = float(parameters.get("step", 1.0))
    else:
        kind = str(domain.get("type", domain.get("domain", "real")))
        lower = float(domain.get("lower"))
        upper = float(domain.get("upper"))
        step = float(domain.get("step", 1.0))
    if not variable or not metric or kind not in {"real", "integer"}:
        raise ValueError("INVALID_DOMAIN: variable, target_metric and a real/integer domain are required")
    if not all(math.isfinite(value) for value in (target, lower, upper, step)) or lower > upper or step <= 0:
        raise ValueError("INVALID_DOMAIN: threshold bounds and step must be finite and ordered")

    evaluations = 0

    def objective(candidate: float) -> float:
        nonlocal evaluations
        evaluations += 1
        return _metric_value(job.dsl, _variation_frame(job, variable, candidate, "total"), metric) - target

    found: Optional[float] = None
    if kind == "integer":
        if any(float(value) != int(value) for value in (lower, upper, step)):
            raise ValueError("INVALID_DOMAIN: integer thresholds require integral bounds and step")
        for candidate in range(int(lower), int(upper) + 1, int(step)):
            if abs(objective(float(candidate))) <= 1e-9:
                found = float(candidate)
                break
    else:
        f_lower = objective(lower)
        f_upper = objective(upper)
        if f_lower == 0:
            found = lower
        elif f_upper == 0:
            found = upper
        elif f_lower * f_upper < 0:
            found = float(brentq(objective, lower, upper))
    return {
        "analysis": "threshold",
        "target_metric": metric,
        "target_value": target,
        "domain": kind,
        "found": found is not None,
        "threshold": found,
        "evaluations": evaluations,
    }


def _run_known_analysis(
    spec: _AnalysisSpec,
    transforms: Mapping[str, CuratedTransformRegistration],
) -> Dict[str, Any]:
    """Dispatch only the three spec-defined analyses; no callable/plugin registry exists."""
    job = _prepare_analysis(spec, transforms)
    analysis = spec.analysis.lower().replace("-", "_")
    if analysis in {"montecarlo", "monte_carlo"}:
        result = _run_monte_carlo_analysis(job)
    elif analysis == "sensitivity":
        result = _run_sensitivity_analysis(job)
    elif analysis in {"breakeven", "break_even", "threshold"}:
        result = _run_threshold_analysis(job)
    else:
        raise ValueError(f"UNSUPPORTED_PARAMETER: unknown scenario analysis '{spec.analysis}'")
    result["environment_versions"] = {"numpy": np.__version__, "pandas": pd.__version__}
    result["transforms"] = [pin.model_dump(mode="json") for pin in spec.pins]
    return result


def _answer(conn: Any, message: Tuple[str, str]) -> None:
    """Send a failure message; a broken channel leaves the parent to detect the exit."""
    try:
        conn.send(message)
    except Exception:  # noqa: BLE001 - parent detects the dead channel
        pass


class _Receiver:
    """Read a child's messages without ever blocking the event loop.

    Readiness is a non-blocking poll, but ``recv()`` returns only once the *whole* message has
    arrived: a large result, or a child stalled halfway through one, would freeze the loop and with
    it the supervisor's own deadline. The read therefore runs in a thread.
    """

    def __init__(self, conn: Any) -> None:
        self._conn = conn
        self._read: Optional["asyncio.Future[Any]"] = None

    @property
    def reading(self) -> bool:
        """A message has started to arrive and is not complete yet."""
        return self._read is not None

    async def poll(self) -> Optional[Tuple[Any, ...]]:
        """Return one complete message or ``None``; a broken channel is a worker failure."""
        try:
            if self._read is None:
                if not self._conn.poll(0):
                    return None
                self._read = asyncio.ensure_future(asyncio.to_thread(self._conn.recv))
            await asyncio.wait({self._read}, timeout=_POLL_S)
            if not self._read.done():
                return None
            read, self._read = self._read, None
            return read.result()
        except Exception as exc:  # noqa: BLE001 - EOF, truncated or undecodable message
            logger.warning("WhatIfRuntime: worker channel failed: %s", type(exc).__name__)
            raise ValueError("WORKER_FAILED: the scenario worker failed") from exc

    async def close(self) -> None:
        """Release the channel once the child is gone (its exit ends a pending read with EOF)."""
        if self._read is not None:
            await asyncio.wait({self._read}, timeout=_REAP_GRACE_S)
            if not self._read.done():
                # Closing the descriptor under a live read could hand its number to another file.
                logger.warning("WhatIfRuntime: worker channel still busy; leaving it open")
                return
            if not self._read.cancelled():
                self._read.exception()  # retrieved: the job already has its outcome
        self._conn.close()


async def _collect(proc: Any, receiver: _Receiver, *resources: Any) -> None:
    """Terminate, collect and release one worker process and its channel ends."""
    try:
        if proc.pid is not None:
            for stop in (proc.terminate, proc.kill):
                if not proc.is_alive():
                    break
                stop()
                give_up = time.monotonic() + _REAP_GRACE_S
                while proc.is_alive() and time.monotonic() < give_up:  # noqa: ASYNC110 - an exit has no awaitable
                    await asyncio.sleep(_POLL_S)
            if not proc.is_alive():
                proc.close()
    except Exception as exc:  # noqa: BLE001 - cleanup is best effort
        logger.warning("WhatIfRuntime: could not reap worker: %s", type(exc).__name__)
    await receiver.close()
    for resource in resources:
        try:
            resource.close()
        except Exception:  # noqa: BLE001 - already closed
            pass


async def _reap(proc: Any, receiver: _Receiver, *resources: Any) -> None:
    """Run :func:`_collect` to completion even when the caller is cancelled meanwhile."""
    collecting = asyncio.ensure_future(_collect(proc, receiver, *resources))
    cancelled = False
    while not collecting.done():
        try:
            await asyncio.wait({collecting})
        except asyncio.CancelledError:
            cancelled = True
    collecting.result()
    if cancelled:
        raise asyncio.CancelledError


# ===== Runtime =====


class ScenarioRuntime:
    """Bound CPU work and cleanup; do not pass catalogs/credentials as arguments; this is not a security sandbox."""

    def __init__(
        self,
        limits: ExecutionLimits,
        *,
        transform_catalog_factory: Callable[[], Mapping[str, CuratedTransformRegistration]] | None = None,
    ) -> None:
        """Validate the host factory's importability; create lazy state without spawning at construction time.

        Args:
            limits: Host execution limits (workers, queue, rows, bytes, timeout).
            transform_catalog_factory: Importable module-level zero-argument function returning
                ``{name: CuratedTransformRegistration}``; rebuilt inside every child.

        Raises:
            ValueError: ``INVALID_TRANSFORM_CONFIG`` for closures, lambdas or non-importable factories.
        """
        self._limits = limits
        self._factory_ref: Optional[Tuple[str, str]] = (
            _factory_reference(transform_catalog_factory) if transform_catalog_factory is not None else None
        )
        self._active = 0
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()
        self._closing = False
        self._waiters: Deque["asyncio.Future[None]"] = deque()
        self._jobs: set = set()

    # -- admission and capacity ------------------------------------------------

    def _validate_input(self, df: pd.DataFrame) -> None:
        """Reject oversized input before anything is serialized."""
        if len(df) > self._limits.max_rows:
            raise ValueError("RESOURCE_LIMIT: input exceeds the configured row/byte limits")
        if int(df.memory_usage(index=True, deep=True).sum()) > self._limits.max_input_bytes:
            raise ValueError("RESOURCE_LIMIT: input exceeds the configured row/byte limits")

    def _admit(self) -> _RunJob:
        """Take a bounded queue position (active + waiting) or reject; synchronous, so race-free."""
        if self._closing:
            raise ValueError("CANCELLED: the scenario runtime is closing")
        if self._pending >= self._limits.max_workers + self._limits.queue_size:
            raise ValueError("RESOURCE_LIMIT: the execution queue is full; retry later")
        self._pending += 1
        self._idle.clear()
        job = _RunJob()
        self._jobs.add(job)
        return job

    async def _acquire(self) -> None:
        """Wait for one of ``max_workers`` slots; cancellation/closing leaves no slot behind."""
        if self._active < self._limits.max_workers and not self._waiters:
            self._active += 1
            return
        waiter: "asyncio.Future[None]" = asyncio.get_running_loop().create_future()
        self._waiters.append(waiter)
        try:
            await waiter
        except BaseException:
            if waiter in self._waiters:
                self._waiters.remove(waiter)
            elif waiter.done() and not waiter.cancelled() and waiter.exception() is None:
                self._release_slot()  # the slot was handed to us just before the interruption
            raise

    def _release_slot(self) -> None:
        """Free a slot and hand it to the first live waiter."""
        self._active -= 1
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                self._active += 1
                waiter.set_result(None)
                return

    # -- public API ------------------------------------------------------------

    async def run(
        self,
        df: pd.DataFrame,
        definition: ScenarioDefinition | None,
        *,
        objectives: list[WhatIfObjective],
        constraints: list[WhatIfConstraint],
        algorithm: str,
        max_actions: int,
        authorized_transforms: tuple[TransformProvenance, ...] = (),
        mode: str = "auto",
        name: str = "scenario",
        derived_metrics: Sequence[DerivedMetric] = (),
        legacy_actions: Sequence[Any] = (),
    ) -> ScenarioResult:
        """Rebuild/verify approved transforms, run copied snapshot and reap on cancellation, deadline or failure.

        Args:
            df: Immutable base snapshot (copied into the child by serialization).
            definition: Effective canonical definition, or ``None`` for legacy-only scenarios.
            objectives: Optimization objectives.
            constraints: Optimization constraints.
            algorithm: ``greedy`` / ``exhaustive`` (``genetic`` is a deprecated alias).
            max_actions: Maximum number of legacy actions / greedy rounds.
            authorized_transforms: Pinned curated identities captured by the host before the call.
            mode: ``auto`` / ``simulate`` / ``optimize``.
            name: Scenario name forwarded to the DSL.
            derived_metrics: Derived metrics to register.
            legacy_actions: Legacy ``WhatIfAction`` objects/dicts.

        Returns:
            The solver's :class:`ScenarioResult`, computed inside the child.

        Raises:
            ValueError: Coded failures: ``RESOURCE_LIMIT``, ``TIMEOUT``, ``WORKER_FAILED``,
                ``CANCELLED``, ``TRANSFORM_*`` or the solver's own coded errors.
            asyncio.CancelledError: The caller was cancelled; the child is terminated and collected.
        """
        self._validate_input(df)
        spec = _JobSpec(
            df=df,
            name=name,
            definition=definition,
            derived_metrics=tuple(derived_metrics),
            legacy_actions=tuple(legacy_actions),
            objectives=tuple(objectives),
            constraints=tuple(constraints),
            algorithm=algorithm,
            max_actions=max_actions,
            mode=mode,
            limits=self._limits,
            pins=tuple(authorized_transforms),
            factory=self._factory_ref,
        )
        job = self._admit()
        try:
            await self._acquire()
            try:
                return await self._execute(job, spec)
            finally:
                self._release_slot()
        finally:
            self._jobs.discard(job)
            self._pending -= 1
            if not self._pending:
                self._idle.set()

    async def analyze(
        self,
        df: pd.DataFrame,
        definition: ScenarioDefinition,
        *,
        analysis: str,
        parameters: Dict[str, Any],
        source: str,
        authorized_transforms: Tuple[TransformProvenance, ...] = (),
        legacy_actions: Sequence[Any] = (),
    ) -> Dict[str, Any]:
        """Run one known analysis in a bounded child with pinned transform identities.

        Args:
            df: Explicit base or already-solved snapshot selected by the toolkit.
            definition: Canonical scenario definition used for metrics/actions.
            analysis: ``sensitivity``, ``monte_carlo`` or ``threshold``.
            parameters: Validated JSON-like analysis parameters.
            source: ``base`` varies ``df`` and then runs the declared actions once per sample;
                ``result`` varies an already solved ``df`` and applies no action again.
            authorized_transforms: Host-pinned curated transform identities.
            legacy_actions: Legacy ``WhatIfAction`` objects/dicts that belong to the sequence.

        Returns:
            JSON-safe analytical results, selected seed and bounded provenance.

        Raises:
            ValueError: A stable coded validation, resource, timeout or worker failure.
        """
        self._validate_input(df)
        if not isinstance(parameters, dict):
            raise ValueError("UNSUPPORTED_PARAMETER: parameters must be an object")
        if source not in {"base", "result"}:
            raise ValueError("UNSUPPORTED_PARAMETER: source must be 'base' or 'result'")
        if source == "result" and parameters.get("parameter_bindings"):
            raise ValueError("UNSUPPORTED_PARAMETER: parameter_bindings require source='base'")
        spec = _AnalysisSpec(
            df=df,
            definition=definition,
            analysis=analysis,
            parameters=dict(parameters),
            source=source,
            legacy_actions=tuple(legacy_actions),
            pins=tuple(authorized_transforms),
            factory=self._factory_ref,
            limits=self._limits,
        )
        job = self._admit()
        try:
            await self._acquire()
            try:
                return await self._execute_analysis(job, spec)
            finally:
                self._release_slot()
        finally:
            self._jobs.discard(job)
            self._pending -= 1
            if not self._pending:
                self._idle.set()

    async def close(self) -> None:
        """Cancel/reap active work and drain queued jobs; remain safe on repeated calls."""
        self._closing = True
        try:
            for job in list(self._jobs):
                job.cancel_requested = True
            while self._waiters:
                waiter = self._waiters.popleft()
                if not waiter.done():
                    waiter.set_exception(ValueError("CANCELLED: the scenario runtime was closed"))
            await self._idle.wait()
        finally:
            self._closing = False

    # -- child lifecycle -------------------------------------------------------

    async def _execute(self, job: _RunJob, spec: _JobSpec) -> ScenarioResult:
        """Spawn one dedicated process, supervise it and always reap it before releasing capacity."""
        ctx = multiprocessing.get_context("spawn")
        recv, send = ctx.Pipe(duplex=False)
        receiver = _Receiver(recv)
        cancel_recv, cancel_send = ctx.Pipe(duplex=False)
        proc = ctx.Process(
            target=_child_main,
            args=(send, cancel_recv, os.getpid(), spec),
            name="whatif-scenario-worker",
            daemon=True,
        )
        try:
            await self._start(proc)
            send.close()  # only the child holds the writing end, so its exit shows up as EOF
            cancel_recv.close()
            return await self._supervise(job, proc, receiver, spec.limits, "result", ScenarioResult)
        finally:
            await _reap(proc, receiver, cancel_send, send, cancel_recv)

    async def _execute_analysis(self, job: _RunJob, spec: _AnalysisSpec) -> Dict[str, Any]:
        """Spawn, supervise and reap one known analysis process."""
        ctx = multiprocessing.get_context("spawn")
        recv, send = ctx.Pipe(duplex=False)
        receiver = _Receiver(recv)
        cancel_recv, cancel_send = ctx.Pipe(duplex=False)
        proc = ctx.Process(
            target=_analysis_child_main,
            args=(send, cancel_recv, os.getpid(), spec),
            name="whatif-analysis-worker",
            daemon=True,
        )
        try:
            await self._start(proc)
            send.close()
            cancel_recv.close()
            return await self._supervise(job, proc, receiver, spec.limits, "analysis", dict)
        finally:
            await _reap(proc, receiver, cancel_send, send, cancel_recv)

    @staticmethod
    async def _start(proc: Any) -> None:
        """Start off the event loop (the payload is written to the child while it boots)."""
        starting = asyncio.ensure_future(asyncio.to_thread(proc.start))
        try:
            await asyncio.shield(starting)
        except asyncio.CancelledError:
            # The thread cannot be interrupted: let it finish, then the caller reaps what it started.
            while not starting.done():
                try:
                    await asyncio.wait({starting})
                except asyncio.CancelledError:
                    continue
            if not starting.cancelled():
                starting.exception()
            raise
        except Exception as exc:  # noqa: BLE001 - e.g. an unserializable payload
            logger.warning("WhatIfRuntime: could not start worker: %s", type(exc).__name__)
            raise ValueError("WORKER_FAILED: the scenario worker could not be started") from exc

    async def _supervise(
        self,
        job: _RunJob,
        proc: Any,
        receiver: _Receiver,
        limits: ExecutionLimits,
        answer_kind: str,
        answer_type: type,
    ) -> Any:
        """Watch the child with a deadline and cancellation; only a verified answer is returned."""
        deadline = time.monotonic() + _STARTUP_TIMEOUT_S
        greeted = False
        while True:
            if job.cancel_requested:
                raise ValueError("CANCELLED: the scenario run was cancelled")
            if time.monotonic() >= deadline:
                raise ValueError(f"TIMEOUT: scenario execution exceeded {limits.timeout_s:g}s")
            message = await receiver.poll()
            if message is None and not receiver.reading and not proc.is_alive():
                message = await receiver.poll()  # final drain: the answer may precede the exit
                if message is None and not receiver.reading:
                    raise ValueError("WORKER_FAILED: the scenario worker exited unexpectedly")
            if message is not None:
                kind = message[0] if message else None
                if kind == "hello":
                    greeted = True
                    deadline = time.monotonic() + limits.timeout_s + _DEADLINE_GRACE_S
                    continue
                if kind == answer_kind and greeted and isinstance(message[1], answer_type):
                    return message[1]
                if kind == "error" and isinstance(message[1], str):
                    raise ValueError(message[1])
                if kind == "failed":
                    logger.warning("WhatIfRuntime: worker failed with %s", message[1])
                raise ValueError("WORKER_FAILED: the scenario worker failed")
            if not receiver.reading:  # a pending read already waited for this interval
                await asyncio.sleep(_POLL_S)


__all__ = ["ScenarioRuntime"]
