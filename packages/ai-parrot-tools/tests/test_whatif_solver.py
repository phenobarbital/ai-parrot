"""Behavioral acceptance for the solver: fixed simulation, bounded search and curated bindings (AC07/AC08/AC23)."""

from __future__ import annotations

import itertools
import warnings

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.whatif import CuratedTransformRegistration, WhatIfDSL
from parrot_tools.whatif_models import (
    DecisionVariable,
    ExecutionLimits,
    PythonTransformRef,
    ScenarioAction,
    ScenarioDefinition,
    TransformParameterBinding,
    TransformParameterDomain,
)

DIGEST = "b" * 64


def _scale(action_id: str, column: str, value: float) -> ScenarioAction:
    return ScenarioAction(id=action_id, operation="scale", column=column, value=value)


def _finance_df() -> pd.DataFrame:
    return pd.DataFrame({"rev": [600.0, 400.0], "pay": [200.0, 100.0], "mkt": [60.0, 40.0]})


def _sum(frame: pd.DataFrame, column: str) -> float:
    return float(frame[column].sum())


# ----- fixed simulation and constraint status (F04/F05/F15) -----


def test_fixed_simulation_and_constraint_status() -> None:
    """Feasible budgets do not suppress +10%; a violated budget keeps the impact and says why."""
    df = _finance_df()

    ok = WhatIfDSL(df, "fixed").add_action(_scale("up", "pay", 1.10))
    ok.constrain_max("pay", 400.0)
    result = ok.solve(mode="simulate")
    assert _sum(result.result_df, "pay") == pytest.approx(330.0)
    assert result.summary_cache.feasible is True
    assert result.summary_cache.execution_status == "completed"
    assert result.summary_cache.optimal is False

    tight = WhatIfDSL(df, "fixed").add_action(_scale("up", "pay", 1.10))
    tight.constrain_max("pay", 300.0)
    violated = tight.solve(mode="simulate")
    # The hypothetical result is kept; it is never replaced by the base.
    assert _sum(violated.result_df, "pay") == pytest.approx(330.0)
    assert violated.summary_cache.feasible is False
    assert any("exceeds maximum" in warning for warning in violated.summary_cache.warnings)
    assert [c.status for c in violated.summary_cache.constraints] == ["violated"]
    assert _sum(df, "pay") == pytest.approx(300.0)  # input untouched

    # The same fixed actions give the same result under every algorithm name.
    frames = []
    for algorithm in ("greedy", "exhaustive"):
        dsl = WhatIfDSL(df, "fixed").add_action(_scale("up", "pay", 1.10))
        frames.append(dsl.solve(algorithm=algorithm, mode="simulate").result_df)
    with pytest.warns(DeprecationWarning):
        dsl = WhatIfDSL(df, "fixed").add_action(_scale("up", "pay", 1.10))
        frames.append(dsl.solve(algorithm="genetic", mode="simulate").result_df)
    for frame in frames[1:]:
        pd.testing.assert_frame_equal(frames[0], frame)


def test_auto_mode_resolution_and_ambiguous_ranges() -> None:
    """Constraints alone never activate optimization; open ranges need an objective."""
    dsl = WhatIfDSL(_finance_df(), "auto").add_action(_scale("up", "pay", 1.10))
    dsl.constrain_max("pay", 10_000.0)
    assert dsl._resolve_mode("auto") == "simulate"
    assert _sum(dsl.solve().result_df, "pay") == pytest.approx(330.0)

    dsl.maximize("rev")
    assert dsl._resolve_mode("auto") == "optimize"

    ranged = pd.DataFrame({"customer": ["a", "b"], "expenses": [10.0, 20.0]})
    open_range = WhatIfDSL(ranged, "ranged")
    open_range.initialize_optimizer()
    open_range.can_adjust_metric("expenses", min_pct=-30, max_pct=-3, group_by="customer")
    with pytest.raises(ValueError, match="AMBIGUOUS_ACTION"):
        open_range.solve()

    with pytest.raises(ValueError, match="unknown mode"):
        dsl.solve(mode="bogus")


# ----- bounded search against an independent enumeration (F14) -----


def _decision_dsl(constraint_cap: float | None = None) -> WhatIfDSL:
    """h hires (0..5) and m marketing steps (0..3) bound to three fixed scale actions."""
    dsl = WhatIfDSL(_finance_df(), "search")
    dsl.register_derived_metric("profit", "rev - pay - mkt")
    dsl.add_action(_scale("rev_up", "rev", 1.0))
    dsl.add_action(_scale("pay_up", "pay", 1.0))
    dsl.add_action(_scale("mkt_up", "mkt", 1.0))
    dsl.add_decision(
        DecisionVariable(
            id="h",
            domain="integer",
            lower=0,
            upper=5,
            step=1,
            bindings=[
                {"action_id": "rev_up", "offset": 1.0, "coefficient": 0.12},
                {"action_id": "pay_up", "offset": 1.0, "coefficient": 0.10},
            ],
        )
    )
    dsl.add_decision(
        DecisionVariable(
            id="m",
            domain="integer",
            lower=0,
            upper=3,
            step=1,
            bindings=[
                {"action_id": "rev_up", "offset": 0.0, "coefficient": 0.05},
                {"action_id": "mkt_up", "offset": 1.0, "coefficient": 0.30},
            ],
        )
    )
    if constraint_cap is not None:
        dsl.constrain_max("pay", constraint_cap)
    return dsl


def _oracle(cap: float | None) -> tuple[float, tuple[int, int]]:
    """Independent pure-Python enumeration of the same space."""
    best: tuple[float, tuple[int, int]] | None = None
    for h, m in itertools.product(range(6), range(4)):
        revenue = 1000.0 * (1 + 0.12 * h + 0.05 * m)
        payroll = 300.0 * (1 + 0.10 * h)
        marketing = 100.0 * (1 + 0.30 * m)
        if cap is not None and payroll > cap + 1e-9:
            continue
        profit = revenue - payroll - marketing
        key = (profit, (h, m))
        if best is None or profit > best[0] + 1e-9:
            best = key
    assert best is not None
    return best


def test_search_matches_independent_integer_enumeration() -> None:
    """Exhaustive search equals the oracle and is proven optimal; greedy never claims it."""
    cap = 420.0
    dsl = _decision_dsl(cap)
    dsl.maximize("profit")
    result = dsl.solve(algorithm="exhaustive", mode="optimize")
    expected_profit, (h, m) = _oracle(cap)
    assert result.decision_values == {"h": h, "m": m}
    assert _sum(result.result_df, "rev") - _sum(result.result_df, "pay") - _sum(
        result.result_df, "mkt"
    ) == pytest.approx(expected_profit)
    summary = result.summary_cache
    assert (summary.execution_status, summary.feasible, summary.search_complete, summary.optimal) == (
        "completed",
        True,
        True,
        True,
    )
    assert summary.evaluations == 24  # 6 * 4 candidates, the empty one included

    greedy = _decision_dsl(cap)
    greedy.maximize("profit")
    heuristic = greedy.solve(algorithm="greedy", mode="optimize")
    assert heuristic.summary_cache.optimal is False
    assert heuristic.summary_cache.search_complete is False
    assert heuristic.summary_cache.feasible is True


def test_minimizing_never_forces_an_increase_and_zero_is_a_candidate() -> None:
    """Minimizing payroll keeps the zero-decision candidate instead of forcing hires."""
    dsl = _decision_dsl()
    dsl.minimize("pay")
    result = dsl.solve(algorithm="exhaustive", mode="optimize")
    assert result.decision_values == {"h": 0, "m": 0}
    assert _sum(result.result_df, "pay") == pytest.approx(300.0)
    assert result.summary_cache.optimal is True
    # Only the empty combination keeps revenue within its cap, so it is the sole feasible candidate.
    neutral = _decision_dsl()
    neutral.maximize("rev").constrain_max("rev", 1000.0)
    assert neutral.solve(algorithm="exhaustive", mode="optimize").decision_values == {"h": 0, "m": 0}


def test_infeasible_space_and_partial_search_are_truthful() -> None:
    """No feasible candidate -> no frame; limits give a partial, never an optimal, claim."""
    dsl = _decision_dsl(constraint_cap=10.0)
    dsl.maximize("profit")
    exhausted = dsl.solve(algorithm="exhaustive", mode="optimize")
    assert exhausted.result_df is None
    assert exhausted.summary_cache.execution_status == "no_feasible_candidate"
    assert exhausted.summary_cache.feasible is False
    assert exhausted.summary_cache.search_complete is True

    heuristic = _decision_dsl(constraint_cap=10.0)
    heuristic.maximize("profit")
    greedy = heuristic.solve(algorithm="greedy", mode="optimize")
    assert greedy.result_df is None
    assert greedy.summary_cache.execution_status == "no_feasible_candidate"
    assert greedy.summary_cache.search_complete is False  # not a proof of infeasibility

    partial = _decision_dsl()
    partial.maximize("profit")
    cut = partial.solve(algorithm="exhaustive", mode="optimize", limits=ExecutionLimits(timeout_s=1e-9))
    assert cut.summary_cache.execution_status == "limit_reached"
    assert cut.summary_cache.search_complete is False
    assert cut.summary_cache.optimal is False
    assert any(w.startswith("PARTIAL") for w in cut.summary_cache.warnings)

    with pytest.raises(ValueError, match="SEARCH_SPACE_LIMIT"):
        space = _decision_dsl()
        space.maximize("profit")
        space.solve(algorithm="exhaustive", mode="optimize", limits=ExecutionLimits(max_evaluations=10))


def test_legacy_exhaustive_includes_empty_and_compatible_groups_only() -> None:
    """The exhaustive legacy search takes at most one alternative per decision."""
    df = pd.DataFrame({"customer": ["a", "b"], "expenses": [100.0, 50.0], "revenue": [300.0, 200.0]})
    dsl = WhatIfDSL(df, "legacy")
    dsl.register_derived_metric("ebitda", "revenue - expenses")
    dsl.initialize_optimizer()
    dsl.maximize("ebitda")
    dsl.can_adjust_metric("expenses", min_pct=-30, max_pct=-10, group_by="customer")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        result = dsl.solve(max_actions=3, algorithm="genetic")
    groups = [a.alternative_group for a in result.actions]
    assert len(groups) == len(set(groups))
    assert result.summary_cache.optimal is True
    for customer, before in (("a", 100.0), ("b", 50.0)):
        after = float(result.result_df.loc[result.result_df["customer"] == customer, "expenses"].iloc[0])
        assert after == pytest.approx(before * 0.7)  # -30% bound, never compounded


# ----- curated parameter bindings (AC23) -----


class _HireParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


def _payroll_df() -> pd.DataFrame:
    return pd.DataFrame(
        {"employee_id": [f"emp_{i}" for i in range(10)], "team": ["A"] * 10, "salary": [3_000.0] * 10}
    )


def _curated_dsl(calls: list[int]) -> WhatIfDSL:
    def add_employees(inputs, params):
        calls.append(params["count"])
        frame = inputs["payroll"].copy()
        rows = {
            "employee_id": [f"new_{i}" for i in range(params["count"])],
            "team": ["A"] * params["count"],
            "salary": [params["monthly_salary"]] * params["count"],
        }
        return {"result": pd.concat([frame, pd.DataFrame(rows)], ignore_index=True)}

    registry = TransformerRegistry()
    registered = registry.register(
        "payroll.add_employees",
        add_employees,
        requires_columns={"payroll": ["employee_id", "salary"]},
        description="Add employees to payroll",
    )
    registration = CuratedTransformRegistration(
        registered=registered,
        version="1",
        code_digest=DIGEST,
        params_model=_HireParams,
        changes_rows=True,
        optimizable_params={"count": TransformParameterDomain(domain="integer", lower=0, upper=5, step=1)},
    )
    dsl = WhatIfDSL(
        _payroll_df(),
        "hiring",
        definition=ScenarioDefinition(entity_key=["employee_id"]),
        transforms={"payroll.add_employees": registration},
    )
    dsl.add_action(
        ScenarioAction(
            id="hire",
            operation="python_transform",
            python=PythonTransformRef(
                transformer="payroll.add_employees",
                version="1",
                input_alias="payroll",
                params={"count": 2, "monthly_salary": 3000.0},
            ),
        )
    )
    return dsl


def _hires(offset: float = 0.0, upper: int = 5) -> DecisionVariable:
    return DecisionVariable(
        id="hires",
        domain="integer",
        lower=0,
        upper=upper,
        step=1,
        transform_bindings=[
            TransformParameterBinding(
                variable_id="hires", action_id="hire", parameter="count", offset=offset, coefficient=1.0
            )
        ],
    )


def test_curated_bound_actions_run_once_per_candidate() -> None:
    """Each candidate replays the action once from the base; no accumulation, no preliminary run."""
    calls: list[int] = []
    dsl = _curated_dsl(calls)
    dsl.add_decision(_hires())
    dsl.maximize("salary").constrain_max("salary", 39_000.0)
    result = dsl.solve(algorithm="exhaustive", mode="optimize")

    # Six candidates (0..5 hires) -> six executions with the resolved counts only.
    assert calls == [0, 1, 2, 3, 4, 5]
    assert result.decision_values == {"hires": 3}
    assert len(result.result_df) == 13
    assert len(dsl.base_df) == 10  # the immutable baseline never accumulates
    provenance = result.summary_cache.transforms[0]
    assert provenance.action_id == "hire"
    assert provenance.params["count"] == 3  # chosen params are returned
    assert result.summary_cache.assumptions["decision.hires"] == 3


def test_zero_decision_uses_the_binding_offset_and_domain_is_enforced() -> None:
    """Zero is not identity: it resolves ``offset``; offsets outside the host domain are rejected."""
    calls: list[int] = []
    dsl = _curated_dsl(calls)
    dsl.add_decision(_hires(offset=1.0, upper=4))
    dsl.minimize("salary")
    result = dsl.solve(algorithm="exhaustive", mode="optimize")
    assert result.decision_values == {"hires": 0}
    assert len(result.result_df) == 11  # the zero decision still hires the offset employee

    # offset + coefficient * upper = 6 > host upper 5 -> INVALID_DOMAIN before any candidate runs.
    guarded_calls: list[int] = []
    guarded = _curated_dsl(guarded_calls)
    guarded.add_decision(_hires(offset=2.0, upper=5))
    guarded.maximize("salary")
    with pytest.raises(ValueError, match="INVALID_DOMAIN"):
        guarded.solve(algorithm="exhaustive", mode="optimize")
    assert guarded_calls == []
