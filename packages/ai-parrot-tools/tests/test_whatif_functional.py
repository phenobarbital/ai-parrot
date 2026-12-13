"""Independent end-to-end WhatIf payroll acceptance; synthetic data only."""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path
from typing import Mapping

import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif import CuratedTransformRegistration, WhatIfTool
from parrot_tools.whatif_models import ExecutionLimits, TransformParameterDomain
from parrot_tools.whatif_toolkit import WhatIfToolkit, integrate_whatif_toolkit

pytestmark = pytest.mark.asyncio

_CURATED_NAME = "payroll.add_employees"
_CURATED_MUTATE_NAME = "payroll.mutate_then_fail"
_CURATED_OVERSIZE_NAME = "payroll.oversize"
_CURATED_WAIT_NAME = "payroll.wait_for_release"
_CURATED_VERSION_ENV = "WHATIF_FUNCTIONAL_CURATED_VERSION"
_CURATED_DIGEST_ENV = "WHATIF_FUNCTIONAL_CURATED_DIGEST"
_CURATED_READY_ENV = "WHATIF_FUNCTIONAL_CURATED_READY"
_CURATED_RELEASE_ENV = "WHATIF_FUNCTIONAL_CURATED_RELEASE"
_CURATED_DIGEST_V1 = "1" * 64
_CURATED_DIGEST_V2 = "2" * 64


class _CuratedHireParams(BaseModel):
    """Strict host parameters for deterministic synthetic hiring."""

    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


def _curated_add_employees(inputs: dict[str, object], params: dict[str, object]) -> dict[str, pd.DataFrame]:
    """Append deterministic employees while preserving every declared base column."""
    source = inputs["payroll"]
    assert isinstance(source, pd.DataFrame)
    count = int(params["count"])
    monthly_salary = float(params["monthly_salary"])
    if count == 0:
        return {"result": source.copy(deep=True)}
    rows: list[dict[str, object]] = []
    for index in range(count):
        candidate: dict[str, object] = {}
        for column in source.columns:
            defaults: dict[str, object] = {
                "employee_id": f"new_{index}",
                "team": "A",
                "salary": monthly_salary,
                "effective_from": "2027-04-16",
                "effective_to": None,
                "onboarding": 1_200.0,
                "headcount": 1.0,
            }
            candidate[str(column)] = defaults[str(column)]
        rows.append(candidate)
    additions = pd.DataFrame(rows, columns=source.columns)
    return {"result": pd.concat([source.copy(deep=True), additions], ignore_index=True)}


def _curated_mutate_then_fail(inputs: dict[str, object], params: dict[str, object]) -> dict[str, pd.DataFrame]:
    """Mutate the isolated input copy and fail before returning an output."""
    source = inputs["payroll"]
    assert isinstance(source, pd.DataFrame)
    source.loc[:, "salary"] = float(params["monthly_salary"])
    raise RuntimeError("synthetic curated failure")


def _curated_oversize(inputs: dict[str, object], params: dict[str, object]) -> dict[str, pd.DataFrame]:
    """Return one row beyond the curated output limit without truncation."""
    del inputs
    size = 1_000_001
    output = pd.DataFrame(
        {
            "employee_id": range(size),
            "team": "A",
            "salary": float(params["monthly_salary"]),
        }
    )
    return {"result": output}


def _curated_wait_for_release(inputs: dict[str, object], params: dict[str, object]) -> dict[str, pd.DataFrame]:
    """Signal child entry and wait for an explicit filesystem release handshake."""
    del params
    source = inputs["payroll"]
    assert isinstance(source, pd.DataFrame)
    ready = Path(os.environ[_CURATED_READY_ENV])
    release = Path(os.environ[_CURATED_RELEASE_ENV])
    ready.write_text(str(os.getpid()), encoding="utf-8")
    while not release.exists():
        time.sleep(0.01)
    return {"result": source.copy(deep=True)}


def _curated_registration(
    registry: TransformerRegistry,
    name: str,
    function: object,
    *,
    code_digest: str,
    changes_rows: bool,
    optimizable_params: Mapping[str, TransformParameterDomain] | None = None,
) -> CuratedTransformRegistration:
    """Build one registration from the real A2UI registry."""
    registered = registry.register(
        name,
        function,
        requires_columns={"payroll": ["employee_id", "salary"]},
        description="Deterministic functional payroll transform",
    )
    return CuratedTransformRegistration(
        registered=registered,
        version=os.environ.get(_CURATED_VERSION_ENV, "1"),
        code_digest=code_digest,
        params_model=_CuratedHireParams,
        changes_rows=changes_rows,
        optimizable_params=dict(optimizable_params or {}),
    )


def curated_payroll_catalog() -> Mapping[str, CuratedTransformRegistration]:
    """Return a top-level spawn-importable catalog backed by the real A2UI registry."""
    registry = TransformerRegistry()
    versioned_digest = os.environ.get(_CURATED_DIGEST_ENV, _CURATED_DIGEST_V1)
    count_domain = TransformParameterDomain(domain="integer", lower=0, upper=5, step=1)
    salary_domain = TransformParameterDomain(domain="real", lower=0, upper=10_000, step=1)
    return {
        _CURATED_NAME: _curated_registration(
            registry,
            _CURATED_NAME,
            _curated_add_employees,
            code_digest=versioned_digest,
            changes_rows=True,
            optimizable_params={"count": count_domain, "monthly_salary": salary_domain},
        ),
        _CURATED_MUTATE_NAME: _curated_registration(
            registry,
            _CURATED_MUTATE_NAME,
            _curated_mutate_then_fail,
            code_digest="3" * 64,
            changes_rows=True,
        ),
        _CURATED_OVERSIZE_NAME: _curated_registration(
            registry,
            _CURATED_OVERSIZE_NAME,
            _curated_oversize,
            code_digest="4" * 64,
            changes_rows=True,
        ),
        _CURATED_WAIT_NAME: _curated_registration(
            registry,
            _CURATED_WAIT_NAME,
            _curated_wait_for_release,
            code_digest="5" * 64,
            changes_rows=False,
        ),
    }


def payroll_by_department() -> pd.DataFrame:
    """Return the fixed aggregate payroll fixture used by functional tests."""
    return pd.DataFrame(
        {
            "team": ["A", "B"],
            "headcount": [10, 5],
            "payroll": [30_000.0, 20_000.0],
            "revenue": [100_000.0, 50_000.0],
        }
    )


def _employees() -> pd.DataFrame:
    """Return ten distinct employees in team A at 3,000 monthly salary."""
    return pd.DataFrame(
        {
            "employee_id": [f"employee_{index}" for index in range(10)],
            "team": ["A"] * 10,
            "salary": [3_000.0] * 10,
        }
    )


def _curated_action(
    *,
    name: str = _CURATED_NAME,
    action_id: str = "hire",
    version: str = "1",
    count: object = 2,
    monthly_salary: object = 3_000.0,
    input_alias: str = "payroll",
    output: str = "result",
) -> dict[str, object]:
    """Return one JSON-shaped curated action for generated-tool calls."""
    return {
        "id": action_id,
        "operation": "python_transform",
        "python": {
            "transformer": name,
            "version": version,
            "params": {"count": count, "monthly_salary": monthly_salary},
            "input_alias": input_alias,
            "output": output,
        },
    }


async def _wait_for_path(path: Path, timeout_s: float = 10.0) -> None:
    """Wait for a child-process handshake file without fixed coordination sleeps."""
    deadline = asyncio.get_running_loop().time() + timeout_s
    while not path.exists():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError(f"handshake was not received for {path.name}")
        await asyncio.sleep(0.01)


def _manager(name: str, frame: pd.DataFrame) -> DatasetManager:
    """Create a real in-memory DatasetManager containing one active frame."""
    manager = DatasetManager(generate_guide=False)
    manager.add_dataframe(name=name, df=frame, description=f"Synthetic {name} fixture")
    return manager


def _mapping(value: object) -> Mapping[str, object]:
    """Narrow a structured public response for readable independent assertions."""
    assert isinstance(value, dict), value
    return value


def _published_frame(manager: DatasetManager, response: Mapping[str, object]) -> pd.DataFrame:
    """Resolve the result dataset named by a successful structured response."""
    result_name = response.get("result_dataset")
    assert isinstance(result_name, str), response
    frames = manager.get_active_dataframes()
    assert result_name in frames
    return frames[result_name]


async def _generated_call(
    toolkit: WhatIfToolkit,
    name: str,
    payload: Mapping[str, object],
) -> Mapping[str, object]:
    """Invoke a generated AbstractTool with the dictionary payload an agent sends."""
    tools = {tool.name: tool for tool in toolkit.get_tools()}
    assert name in tools
    execution = await tools[name].execute(**dict(payload))
    assert execution.success, execution.error
    response = _mapping(execution.result)
    assert response.get("status") == "ok", response
    return response


def _aggregate_definition(actions: list[dict[str, object]]) -> dict[str, object]:
    """Build a canonical aggregate definition using JSON-shaped dictionaries."""
    return {
        "entity_key": ["team"],
        "granularity": "department",
        "actions": actions,
    }


def _hire_aggregate_actions(
    payroll_delta: float = 6_000.0,
    team: str = "A",
) -> list[dict[str, object]]:
    """Return fixed actions for two hires in the selected department."""
    selector = [{"column": "team", "operator": "eq", "value": team}]
    return [
        {
            "id": "hire_headcount",
            "operation": "increment",
            "column": "headcount",
            "value": 2,
            "where": selector,
        },
        {
            "id": "hire_payroll",
            "operation": "increment",
            "column": "payroll",
            "value": payroll_delta,
            "where": selector,
        },
    ]


async def test_hire_two_aggregate_and_query_result() -> None:
    """Assert 12 people/36,000 payroll and the full generated-tool flow."""
    baseline = payroll_by_department()
    original = baseline.copy(deep=True)
    manager = _manager("payroll", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)

    scenario_ids: list[str] = []
    runs: list[Mapping[str, object]] = []
    for description in ("hire two", "hire two duplicate"):
        created = await _generated_call(
            toolkit,
            "describe_scenario",
            {
                "df_name": "payroll",
                "scenario_description": description,
                "definition": _aggregate_definition(_hire_aggregate_actions()),
                "output_format": "structured",
            },
        )
        scenario_id = created["scenario_id"]
        assert isinstance(scenario_id, str)
        scenario_ids.append(scenario_id)

        added = await _generated_call(
            toolkit,
            "add_actions",
            {
                "scenario_id": scenario_id,
                "actions": [
                    {
                        "type": "adjust_metric",
                        "target": "revenue",
                        "parameters": {"min_pct": 0, "max_pct": 0, "group_by": "team"},
                    }
                ],
                "output_format": "structured",
            },
        )
        assert added["actions_added"] == 1
        configured = await _generated_call(
            toolkit,
            "set_constraints",
            {
                "scenario_id": scenario_id,
                "constraints": [{"type": "max_value", "metric": "payroll", "value": 100_000.0}],
                "output_format": "structured",
            },
        )
        assert configured["constraints"] == 1
        runs.append(
            await _generated_call(
                toolkit,
                "simulate",
                {
                    "scenario_id": scenario_id,
                    "algorithm": "greedy",
                    "max_actions": 5,
                    "mode": "simulate",
                    "output_format": "structured",
                },
            )
        )

    comparison = await _generated_call(
        toolkit,
        "compare_scenarios",
        {"scenario_ids": scenario_ids, "output_format": "structured"},
    )
    assert comparison["base_fingerprint"]
    assert len(_mapping(comparison["metrics"])) >= 3

    result = _published_frame(manager, runs[0])
    row_a = result.loc[result["team"] == "A"].iloc[0]
    row_b = result.loc[result["team"] == "B"].iloc[0]
    assert float(row_a["headcount"]) == pytest.approx(12.0)
    assert float(row_a["payroll"]) == pytest.approx(36_000.0)
    assert float(row_b["headcount"]) == pytest.approx(5.0)
    assert float(row_b["payroll"]) == pytest.approx(20_000.0)
    assert float(result["payroll"].sum()) == pytest.approx(56_000.0)
    assert float(result["revenue"].sum()) == pytest.approx(150_000.0)
    pd.testing.assert_frame_equal(baseline, original)
    await toolkit._close()


async def test_hire_two_employee_rows_and_query_result() -> None:
    """Assert two distinct inserted entities and unchanged original employees."""
    baseline = _employees()
    original = baseline.copy(deep=True)
    manager = _manager("staff", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "staff",
        "hire two employees",
        definition={
            "entity_key": ["employee_id"],
            "granularity": "employee",
            "actions": [
                {
                    "id": "hire_two",
                    "operation": "insert_rows",
                    "rows": [
                        {"employee_id": "new_1", "team": "A", "salary": 2_500.0},
                        {"employee_id": "new_2", "team": "A", "salary": 3_500.0},
                    ],
                }
            ],
        },
        output_format="structured",
    )
    run = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
    result = _published_frame(manager, run)

    assert len(result) == 12
    assert result["employee_id"].nunique() == 12
    assert float(result["salary"].sum()) == pytest.approx(36_000.0)
    originals_after = result[result["employee_id"].isin(original["employee_id"])].reset_index(drop=True)
    pd.testing.assert_frame_equal(originals_after, original)
    pd.testing.assert_frame_equal(baseline, original)
    summary = _mapping(run["summary"])
    assert _mapping(_mapping(summary["metrics"])["salary"])["change"] == pytest.approx(6_000.0)
    await toolkit._close()


async def test_empty_team_accepts_absolute_hires() -> None:
    """Create two hires in an aggregate team whose starting totals are zero."""
    baseline = pd.DataFrame(
        {
            "team": pd.Series(["C"], dtype="object"),
            "headcount": pd.Series([0], dtype="int64"),
            "payroll": pd.Series([0.0], dtype="float64"),
            "revenue": pd.Series([0.0], dtype="float64"),
        }
    )
    original = baseline.copy(deep=True)
    manager = _manager("empty_team", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "empty_team",
        "first hires",
        definition=_aggregate_definition(_hire_aggregate_actions(team="C")),
        output_format="structured",
    )
    run = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
    result = _published_frame(manager, run)
    assert result.loc[0, "headcount"] == pytest.approx(2.0)
    assert result.loc[0, "payroll"] == pytest.approx(6_000.0)
    pd.testing.assert_frame_equal(baseline, original)
    await toolkit._close()


async def test_explicit_salary_burden_reconciles_metric_chain() -> None:
    """Reconcile gross payroll, 30% burden, total cost, profit and margin."""
    baseline = payroll_by_department()
    manager = _manager("finance", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    definition = _aggregate_definition(_hire_aggregate_actions())
    definition["metrics"] = [
        {"name": "burden", "formula": "payroll * 0.30", "unit": "EUR/month", "currency": "EUR"},
        {"name": "cost", "formula": "payroll + burden", "unit": "EUR/month", "currency": "EUR"},
        {"name": "profit", "formula": "revenue - cost", "unit": "EUR/month", "currency": "EUR"},
        {
            "name": "margin",
            "formula": "profit / revenue",
            "aggregation": "ratio_of_sums",
            "numerator": "profit",
            "denominator": "revenue",
            "unit": "ratio",
            "horizon_aggregation": "ratio_of_sums",
        },
    ]
    created = await toolkit.describe_scenario(
        "finance", "hire with explicit burden", definition=definition, output_format="structured"
    )
    run = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
    result = _published_frame(manager, run)
    summary = _mapping(run["summary"])
    metrics = _mapping(summary["metrics"])

    expected_burden = result["payroll"] * 0.30
    expected_cost = result["payroll"] + expected_burden
    expected_profit = result["revenue"] - expected_cost
    assert float(result["payroll"].sum()) == pytest.approx(56_000.0)
    assert float(expected_burden.sum()) == pytest.approx(16_800.0)
    assert float(expected_cost.sum()) == pytest.approx(72_800.0)
    assert float(expected_profit.sum()) == pytest.approx(77_200.0)
    assert _mapping(metrics["burden"])["value"] == pytest.approx(float(expected_burden.sum()))
    assert _mapping(metrics["cost"])["value"] == pytest.approx(float(expected_cost.sum()))
    assert _mapping(metrics["profit"])["value"] == pytest.approx(float(expected_profit.sum()))
    assert _mapping(metrics["cost"])["change"] == pytest.approx(7_800.0)
    assert _mapping(metrics["profit"])["change"] == pytest.approx(-7_800.0)
    assert _mapping(metrics["margin"])["value"] == pytest.approx(77_200.0 / 150_000.0)
    await toolkit._close()


async def test_infeasible_budget_preserves_requested_simulation() -> None:
    """Keep the 56,000 hypothetical payroll while declaring a 1,000 violation."""
    manager = _manager("payroll", payroll_by_department())
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "payroll",
        "hire above budget",
        definition=_aggregate_definition(_hire_aggregate_actions()),
        output_format="structured",
    )
    scenario_id = created["scenario_id"]
    configured = await toolkit.set_constraints(
        scenario_id,
        constraints=[{"type": "max_value", "metric": "payroll", "value": 55_000.0}],
        output_format="structured",
    )
    assert configured["status"] == "ok"
    run = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
    result = _published_frame(manager, run)
    summary = _mapping(run["summary"])
    evaluations = summary["constraints"]
    assert isinstance(evaluations, list) and len(evaluations) == 1
    violation = _mapping(evaluations[0])

    assert float(result["payroll"].sum()) == pytest.approx(56_000.0)
    assert summary["feasible"] is False
    assert violation["status"] == "violated"
    assert violation["actual"] == pytest.approx(56_000.0)
    assert violation["limit"] == pytest.approx(55_000.0)
    await toolkit._close()


def _integer_hiring_definition() -> dict[str, object]:
    """Return an integer hiring decision bound to headcount and payroll."""
    return {
        "entity_key": ["team"],
        "granularity": "department",
        "actions": [
            {"id": "hire_count", "operation": "increment", "column": "headcount", "value": 0},
            {"id": "hire_payroll", "operation": "increment", "column": "payroll", "value": 0},
        ],
        "decisions": [
            {
                "id": "hires",
                "domain": "integer",
                "lower": 0,
                "upper": 5,
                "step": 1,
                "bindings": [
                    {"action_id": "hire_count", "coefficient": 1},
                    {"action_id": "hire_payroll", "coefficient": 3_000},
                ],
            }
        ],
    }


async def test_integer_hiring_budget_and_no_change_candidate() -> None:
    """Prove the maximal feasible integer and that the zero candidate was evaluated."""
    baseline = pd.DataFrame({"team": ["A"], "headcount": [10], "payroll": [30_000.0]})
    manager = _manager("payroll", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "payroll", "maximize hires", definition=_integer_hiring_definition(), output_format="structured"
    )
    scenario_id = created["scenario_id"]
    await toolkit.set_constraints(
        scenario_id,
        objectives=[{"type": "maximize", "metric": "headcount"}],
        constraints=[{"type": "max_value", "metric": "payroll", "value": 37_000.0}],
        output_format="structured",
    )
    run = await toolkit.simulate(
        scenario_id,
        algorithm="exhaustive",
        mode="optimize",
        output_format="structured",
    )
    result = _published_frame(manager, run)
    summary = _mapping(run["summary"])

    assert float(result["headcount"].sum()) == pytest.approx(12.0)
    assert float(result["payroll"].sum()) == pytest.approx(36_000.0)
    assert 30_000.0 + 3 * 3_000.0 > 37_000.0
    assert 30_000.0 <= 37_000.0
    assert summary["evaluations"] == 6
    assert summary["search_complete"] is True
    assert summary["optimal"] is True
    assert _mapping(summary["assumptions"])["decision.hires"] == 2
    await toolkit._close()


async def test_infeasible_and_incomplete_search_states_are_distinct() -> None:
    """Distinguish a proved infeasible space from an incomplete heuristic search."""
    baseline = pd.DataFrame({"team": ["A"], "headcount": [10], "payroll": [30_000.0]})
    manager = _manager("payroll", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "payroll", "impossible hiring budget", definition=_integer_hiring_definition(), output_format="structured"
    )
    scenario_id = created["scenario_id"]
    await toolkit.set_constraints(
        scenario_id,
        objectives=[{"type": "maximize", "metric": "headcount"}],
        constraints=[{"type": "max_value", "metric": "payroll", "value": 29_000.0}],
        output_format="structured",
    )
    exhaustive = await toolkit.simulate(
        scenario_id, algorithm="exhaustive", mode="optimize", output_format="structured"
    )
    greedy = await toolkit.simulate(scenario_id, algorithm="greedy", mode="optimize", output_format="structured")
    complete = _mapping(exhaustive["summary"])
    incomplete = _mapping(greedy["summary"])

    assert complete["execution_status"] == "no_feasible_candidate"
    assert complete["feasible"] is False and complete["search_complete"] is True
    assert incomplete["execution_status"] == "no_feasible_candidate"
    assert incomplete["feasible"] is False and incomplete["search_complete"] is False
    assert exhaustive["result_dataset"] is None and greedy["result_dataset"] is None
    assert list(manager.get_active_dataframes()) == ["payroll"]
    await toolkit._close()


async def test_temporal_hiring_costs_reconcile() -> None:
    """Reconcile prorated recurring cost, one-time onboarding and closing headcount."""
    baseline = pd.DataFrame(
        {
            "employee_id": [f"employee_{index}" for index in range(10)],
            "effective_from": ["2027-04-01"] * 10,
            "effective_to": [None] * 10,
            "payroll": [3_000.0] * 10,
            "onboarding": [0.0] * 10,
            "headcount": [1.0] * 10,
        }
    )
    manager = _manager("staff", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "staff",
        "hire two on 16 April",
        definition={
            "entity_key": ["employee_id"],
            "granularity": "employee",
            "actions": [
                {
                    "id": "hire_two",
                    "operation": "insert_rows",
                    "rows": [
                        {
                            "employee_id": "new_1",
                            "effective_from": "2027-04-16",
                            "effective_to": None,
                            "payroll": 3_000.0,
                            "onboarding": 1_200.0,
                            "headcount": 1.0,
                        },
                        {
                            "employee_id": "new_2",
                            "effective_from": "2027-04-16",
                            "effective_to": None,
                            "payroll": 3_000.0,
                            "onboarding": 1_200.0,
                            "headcount": 1.0,
                        },
                    ],
                }
            ],
            "temporal": {
                "start": "2027-04-01",
                "end": "2027-07-01",
                "entity_key": ["employee_id"],
                "effective_from": "effective_from",
                "effective_to": "effective_to",
                "column_kinds": {
                    "payroll": "recurring",
                    "onboarding": "one_time",
                    "headcount": "stock",
                },
            },
        },
        output_format="structured",
    )
    run = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
    result = _published_frame(manager, run)
    summary = _mapping(run["summary"])
    state = toolkit._scenarios[created["scenario_id"]]
    assert state.result is not None
    projection = state.result.projection_df
    assert isinstance(projection, pd.DataFrame)
    by_period = projection.groupby("period_start", sort=True).sum(numeric_only=True)

    assert len(result) == 12
    assert by_period["payroll_delta"].tolist() == pytest.approx([3_000.0, 6_000.0, 6_000.0])
    assert by_period["onboarding_delta"].tolist() == pytest.approx([2_400.0, 0.0, 0.0])
    horizon_delta = float(by_period["payroll_delta"].sum() + by_period["onboarding_delta"].sum())
    assert horizon_delta == pytest.approx(17_400.0)
    assert float(by_period["headcount_delta"].iloc[-1]) == pytest.approx(2.0)
    metrics = _mapping(summary["metrics"])
    assert _mapping(metrics["payroll"])["change"] == pytest.approx(15_000.0)
    assert _mapping(metrics["onboarding"])["change"] == pytest.approx(2_400.0)
    assert _mapping(metrics["headcount"])["change"] == pytest.approx(2.0)
    await toolkit._close()


async def test_partial_fte_hiring_uses_declared_formula() -> None:
    """Apply two half-FTE hires as +2 headcount, +1 FTE and +3,000 payroll."""
    baseline = pd.DataFrame({"team": ["A"], "headcount": [10], "fte": [10.0], "payroll": [30_000.0]})
    original = baseline.copy(deep=True)
    manager = _manager("staff", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    selector = [{"column": "team", "operator": "eq", "value": "A"}]
    created = await toolkit.describe_scenario(
        "staff",
        "two half-FTE hires",
        definition={
            "entity_key": ["team"],
            "granularity": "department",
            "assumptions": {"salary_per_fte": 3_000.0, "fte_per_hire": 0.5},
            "actions": [
                {"id": "headcount", "operation": "increment", "column": "headcount", "value": 2, "where": selector},
                {"id": "fte", "operation": "increment", "column": "fte", "value": 1, "where": selector},
                {"id": "payroll", "operation": "increment", "column": "payroll", "value": 3_000, "where": selector},
            ],
        },
        output_format="structured",
    )
    run = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
    result = _published_frame(manager, run)

    assert float(result["headcount"].sum()) == pytest.approx(12.0)
    assert float(result["fte"].sum()) == pytest.approx(11.0)
    assert float(result["payroll"].sum()) == pytest.approx(33_000.0)
    assert 2 * 0.5 * 3_000.0 == pytest.approx(3_000.0)
    pd.testing.assert_frame_equal(baseline, original)
    await toolkit._close()


async def test_revision_history_and_queryable_results() -> None:
    """Keep the prior run queryable while an edit invalidates and replaces the current result."""
    baseline = payroll_by_department()
    original = baseline.copy(deep=True)
    manager = _manager("payroll", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "payroll",
        "revisioned hiring",
        definition=_aggregate_definition(_hire_aggregate_actions()),
        output_format="structured",
    )
    scenario_id = created["scenario_id"]
    first = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
    first_frame = _published_frame(manager, first)
    assert float(first_frame["payroll"].sum()) == pytest.approx(56_000.0)

    edited = await toolkit.add_actions(
        scenario_id,
        [
            {
                "id": "hire_payroll",
                "operation": "increment",
                "column": "payroll",
                "value": 9_000.0,
                "where": [{"column": "team", "operator": "eq", "value": "A"}],
            }
        ],
        expected_revision=1,
        output_format="structured",
    )
    assert edited["definition_revision"] == 2
    current = await toolkit.get_scenario(scenario_id)
    previous = await toolkit.get_scenario(scenario_id, revision=1)
    assert current["solved"] is False and previous["solved"] is False
    assert previous["runs"][0]["result_dataset"] == first["result_dataset"]
    assert first["result_dataset"] in manager.get_active_dataframes()

    second = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
    second_frame = _published_frame(manager, second)
    assert float(second_frame["payroll"].sum()) == pytest.approx(59_000.0)
    assert second["result_dataset"] != first["result_dataset"]
    pd.testing.assert_frame_equal(baseline, original)
    await toolkit._close()


async def test_scenario_statistics_are_reproducible() -> None:
    """Check seeded Monte Carlo and sensitivity against independent arithmetic."""
    baseline = pd.DataFrame({"team": ["A"], "payroll": [30_000.0]})
    manager = _manager("payroll", baseline)
    toolkit = WhatIfToolkit(dataset_manager=manager)
    created = await toolkit.describe_scenario(
        "payroll",
        "statistical payroll",
        definition={
            "entity_key": ["team"],
            "actions": [{"id": "hire", "operation": "increment", "column": "payroll", "value": 6_000.0}],
        },
        output_format="structured",
    )
    scenario_id = created["scenario_id"]
    await toolkit.set_constraints(
        scenario_id,
        constraints=[{"type": "max_value", "metric": "payroll", "value": 36_000.0}],
        output_format="structured",
    )
    solved = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
    assert solved["status"] == "ok"

    sensitivity = await toolkit.analyze_scenario(
        scenario_id,
        "sensitivity",
        {
            "target_metric": "payroll",
            "variations": {"payroll": [-10.0, 10.0]},
            "variation_mode": "percent",
        },
        source="result",
        output_format="structured",
    )
    ranking = _mapping(sensitivity["result"])["ranking"]
    assert isinstance(ranking, list) and len(ranking) == 1
    points = _mapping(ranking[0])["points"]
    assert isinstance(points, list)
    assert [_mapping(point)["value"] for point in points] == pytest.approx([32_400.0, 39_600.0])

    parameters = {
        "target_metrics": ["payroll"],
        "variables": [
            {
                "column": "payroll",
                "distribution": "uniform",
                "params": {"min_pct": -10.0, "max_pct": 10.0},
            }
        ],
        "n_simulations": 32,
        "confidence_levels": [0.25, 0.5, 0.75],
        "seed": 42,
    }
    first = await toolkit.analyze_scenario(
        scenario_id, "monte_carlo", parameters, source="result", output_format="structured"
    )
    second = await toolkit.analyze_scenario(
        scenario_id, "monte_carlo", parameters, source="result", output_format="structured"
    )
    first_result = _mapping(first["result"])
    second_result = _mapping(second["result"])
    assert first_result["samples"] == second_result["samples"]
    assert first_result["valid_samples"] == 32 and first_result["invalid_samples"] == 0
    payroll_samples = _mapping(first_result["samples"])["payroll"]
    assert isinstance(payroll_samples, list)
    percentiles = _mapping(_mapping(first_result["percentiles"])["payroll"])
    assert percentiles["P25"] <= percentiles["P50"] <= percentiles["P75"]
    probabilities = _mapping(first_result["constraint_violation_probability"])
    assert len(probabilities) == 1
    expected_probability = sum(float(sample) > 36_000.0 for sample in payroll_samples) / len(payroll_samples)
    assert next(iter(probabilities.values())) == pytest.approx(expected_probability)
    await toolkit._close()


async def test_curated_hiring_matches_catalog_and_preserves_base() -> None:
    """Discover and invoke curated hiring through generated tools with pinned provenance."""
    baseline = _employees()
    original = baseline.copy(deep=True)
    manager = _manager("staff", baseline)
    allowed = {_CURATED_NAME}
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
    )
    try:
        tools = {tool.name: tool for tool in toolkit.get_tools()}
        discovery = await tools["list_transformers"].execute()
        assert discovery.success, discovery.error
        listing = discovery.result
        assert isinstance(listing, list) and len(listing) == 1
        registration = _mapping(listing[0])
        assert registration["name"] == _CURATED_NAME
        assert registration["version"] == "1"
        assert registration["digest"] == _CURATED_DIGEST_V1
        assert registration["aliases"] == ["payroll"]
        params_schema = _mapping(registration["params_schema"])
        properties = _mapping(params_schema["properties"])
        assert _mapping(properties["count"])["type"] == "integer"
        assert "registered" not in registration and "func" not in registration

        created = await _generated_call(
            toolkit,
            "describe_scenario",
            {
                "df_name": "staff",
                "scenario_description": "curated hiring",
                "definition": {
                    "entity_key": ["employee_id"],
                    "granularity": "employee",
                    "actions": [_curated_action()],
                },
                "output_format": "structured",
            },
        )
        scenario_id = str(created["scenario_id"])
        assert created["definition_revision"] == 1
        run = await _generated_call(
            toolkit,
            "simulate",
            {"scenario_id": scenario_id, "mode": "simulate", "output_format": "structured"},
        )
        result = _published_frame(manager, run)
        assert len(result) == 12
        assert result["employee_id"].nunique() == 12
        assert float(result["salary"].sum()) == pytest.approx(36_000.0)
        assert float(result["salary"].sum() - baseline["salary"].sum()) == pytest.approx(6_000.0)
        pd.testing.assert_frame_equal(baseline, original)

        summary = _mapping(run["summary"])
        transforms = summary["transforms"]
        assert isinstance(transforms, list) and len(transforms) == 1
        pin = _mapping(transforms[0])
        assert (pin["transformer"], pin["version"], pin["code_digest"]) == (
            _CURATED_NAME,
            "1",
            _CURATED_DIGEST_V1,
        )
        assert pin["params"] == {"count": 2, "monthly_salary": 3_000.0}
        assert len(str(pin["contract_digest"])) == 64
        assert "python" in _mapping(pin["environment_versions"])
    finally:
        await toolkit._close()


async def test_curated_gate_rejects_references_params_aliases_and_output() -> None:
    """Fail closed for hostile references, strict params, aliases, columns and output selection."""
    manager = _manager("staff", _employees())
    allowed = {_CURATED_NAME}
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
    )
    missing_manager = _manager("incomplete", _employees().drop(columns=["salary"]))
    missing_toolkit = WhatIfToolkit(
        dataset_manager=missing_manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
    )
    try:
        created = await toolkit.describe_scenario(
            "staff",
            "curated gate",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        scenario_id = created["scenario_id"]

        for field, value in (
            ("code", "import os"),
            ("path", "/tmp/untrusted.py"),
            ("code_digest", "f" * 64),
        ):
            action = _curated_action()
            reference = action["python"]
            assert isinstance(reference, dict)
            reference[field] = value
            refused = await toolkit.add_actions(scenario_id, [action], output_format="structured")
            assert refused["error"]["code"] == "INVALID_ACTION"

        unknown = await toolkit.add_actions(
            scenario_id,
            [_curated_action(name="payroll.unknown")],
            output_format="structured",
        )
        blocked = await toolkit.add_actions(
            scenario_id,
            [_curated_action(name=_CURATED_MUTATE_NAME)],
            output_format="structured",
        )
        assert unknown["error"]["code"] == blocked["error"]["code"] == "TRANSFORM_NOT_AVAILABLE"
        wrong_version = await toolkit.add_actions(
            scenario_id,
            [_curated_action(version="2")],
            output_format="structured",
        )
        assert wrong_version["error"]["code"] == "TRANSFORM_VERSION_MISMATCH"
        bad_count = await toolkit.add_actions(
            scenario_id,
            [_curated_action(count="2")],
            output_format="structured",
        )
        assert bad_count["error"]["code"] == "TRANSFORM_INVALID_PARAMS"
        bad_alias = await toolkit.add_actions(
            scenario_id,
            [_curated_action(input_alias="missing")],
            output_format="structured",
        )
        assert bad_alias["error"]["code"] == "INVALID_ACTION"
        assert (await toolkit.get_scenario(scenario_id))["definition_revision"] == 1

        incomplete = await missing_toolkit.describe_scenario(
            "incomplete",
            "missing required salary",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        missing_column = await missing_toolkit.add_actions(
            incomplete["scenario_id"],
            [_curated_action()],
            output_format="structured",
        )
        assert missing_column["error"]["code"] == "INVALID_ACTION"

        accepted = await toolkit.add_actions(
            scenario_id,
            [_curated_action(output="missing")],
            output_format="structured",
        )
        assert accepted["status"] == "ok"
        invalid_output = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
        assert invalid_output["error"]["code"] == "TRANSFORM_INVALID_OUTPUT"
        assert list(manager.get_active_dataframes()) == ["staff"]
        assert (await toolkit.get_scenario(scenario_id))["runs"] == []
    finally:
        await missing_toolkit._close()
        await toolkit._close()


async def test_curated_failure_and_oversize_are_atomic() -> None:
    """Discard mutation-then-error and oversized output without datasets, runs or truncation."""
    baseline = _employees()
    original = baseline.copy(deep=True)
    manager = _manager("staff", baseline)
    allowed = {_CURATED_MUTATE_NAME, _CURATED_OVERSIZE_NAME}
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
        execution_limits=ExecutionLimits(timeout_s=15),
    )
    try:
        for name, expected_code in (
            (_CURATED_MUTATE_NAME, "TRANSFORM_FAILED"),
            (_CURATED_OVERSIZE_NAME, "RESOURCE_LIMIT"),
        ):
            created = await toolkit.describe_scenario(
                "staff",
                name,
                definition={"entity_key": ["employee_id"]},
                output_format="structured",
            )
            scenario_id = created["scenario_id"]
            added = await toolkit.add_actions(
                scenario_id,
                [_curated_action(name=name, action_id=name)],
                output_format="structured",
            )
            assert added["status"] == "ok"
            failed = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
            assert failed["error"]["code"] == expected_code
            view = await toolkit.get_scenario(scenario_id)
            assert view["runs"] == [] and view["solved"] is False
            assert list(manager.get_active_dataframes()) == ["staff"]
            pd.testing.assert_frame_equal(baseline, original)
    finally:
        await toolkit._close()


async def test_curated_scope_revocation_and_version_pinning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Enforce scope isolation, active-run revocation, digest drift and explicit upgrades."""
    alice_manager = _manager("staff", _employees())
    bob_manager = _manager("staff", _employees().assign(team="B"))
    context: dict[str, object] = {
        "manager": alice_manager,
        "scope": ("tenant", "memory", "alice", "session-a"),
        "allowed": {_CURATED_NAME},
    }
    toolkit = WhatIfToolkit(
        dataset_manager_provider=lambda: context["manager"],
        scope_provider=lambda: context["scope"],
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(context["allowed"]),
        execution_limits=ExecutionLimits(timeout_s=10),
    )
    try:
        alice = await toolkit.describe_scenario(
            "staff",
            "alice scenario",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        await toolkit.add_actions(
            alice["scenario_id"],
            [_curated_action()],
            output_format="structured",
        )
        context.update(
            manager=bob_manager,
            scope=("tenant", "memory", "bob", "session-b"),
            allowed=set(),
        )
        assert await toolkit.list_transformers() == []
        assert (await toolkit.get_scenario(alice["scenario_id"]))["error"]["code"] == "SCENARIO_NOT_FOUND"

        context.update(
            manager=alice_manager,
            scope=("tenant", "memory", "alice", "session-a"),
            allowed={_CURATED_WAIT_NAME},
        )
        ready = tmp_path / "revocation-ready"
        release = tmp_path / "revocation-release"
        monkeypatch.setenv(_CURATED_READY_ENV, str(ready))
        monkeypatch.setenv(_CURATED_RELEASE_ENV, str(release))
        waiting = await toolkit.describe_scenario(
            "staff",
            "revoked while active",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        await toolkit.add_actions(
            waiting["scenario_id"],
            [_curated_action(name=_CURATED_WAIT_NAME, action_id="wait", count=0)],
            output_format="structured",
        )
        active = asyncio.create_task(
            toolkit.simulate(waiting["scenario_id"], mode="simulate", output_format="structured")
        )
        await _wait_for_path(ready)
        context["allowed"] = set()
        release.touch()
        revoked = await active
        assert revoked["error"]["code"] == "TRANSFORM_NOT_AVAILABLE"
        assert (await toolkit.get_scenario(waiting["scenario_id"]))["runs"] == []
        assert list(alice_manager.get_active_dataframes()) == ["staff"]

        context["allowed"] = {_CURATED_NAME}
        versioned = await toolkit.describe_scenario(
            "staff",
            "versioned hiring",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        scenario_id = versioned["scenario_id"]
        await toolkit.add_actions(scenario_id, [_curated_action()], output_format="structured")
        first = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
        assert first["status"] == "ok"
        first_pin = _mapping(_mapping(first["summary"])["transforms"][0])
        assert first_pin["code_digest"] == _CURATED_DIGEST_V1

        monkeypatch.setenv(_CURATED_DIGEST_ENV, _CURATED_DIGEST_V2)
        drifted = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
        assert drifted["error"]["code"] == "TRANSFORM_VERSION_MISMATCH"
        current = await toolkit.get_scenario(scenario_id)
        assert current["solved"] is False
        historical = await toolkit.get_scenario(scenario_id, revision=2)
        assert historical["runs"][0]["run_id"] == first["run_id"]
        assert historical["runs"][0]["summary"]["transforms"][0]["code_digest"] == _CURATED_DIGEST_V1

        monkeypatch.setenv(_CURATED_VERSION_ENV, "2")
        upgraded = await toolkit.add_actions(
            scenario_id,
            [_curated_action(version="2")],
            output_format="structured",
        )
        assert upgraded["definition_revision"] == 3
        second = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
        second_pin = _mapping(_mapping(second["summary"])["transforms"][0])
        assert (second_pin["version"], second_pin["code_digest"]) == ("2", _CURATED_DIGEST_V2)
        assert float(_published_frame(alice_manager, second)["salary"].sum()) == pytest.approx(36_000.0)
        assert (await toolkit.get_scenario(scenario_id, revision=2))["runs"][0]["run_id"] == first["run_id"]
    finally:
        await toolkit._close()


async def test_curated_spawn_timeout_and_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Time out and reap a handshaken child, then reuse the released runtime capacity."""
    ready = tmp_path / "timeout-ready"
    release = tmp_path / "timeout-release"
    monkeypatch.setenv(_CURATED_READY_ENV, str(ready))
    monkeypatch.setenv(_CURATED_RELEASE_ENV, str(release))
    allowed = {_CURATED_WAIT_NAME}
    manager = _manager("staff", _employees())
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
        execution_limits=ExecutionLimits(timeout_s=0.25, max_workers=1, queue_size=1),
    )
    try:
        created = await toolkit.describe_scenario(
            "staff",
            "timeout",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        await toolkit.add_actions(
            created["scenario_id"],
            [_curated_action(name=_CURATED_WAIT_NAME, action_id="wait", count=0)],
            output_format="structured",
        )
        timed_out = await toolkit.simulate(created["scenario_id"], mode="simulate", output_format="structured")
        assert timed_out["error"]["code"] == "TIMEOUT"
        await _wait_for_path(ready)
        child_pid = int(ready.read_text(encoding="utf-8"))
        assert child_pid != os.getpid()
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
        assert list(manager.get_active_dataframes()) == ["staff"]

        allowed.clear()
        allowed.add(_CURATED_NAME)
        recovery = await toolkit.describe_scenario(
            "staff",
            "recovery",
            definition={"entity_key": ["employee_id"]},
            output_format="structured",
        )
        await toolkit.add_actions(recovery["scenario_id"], [_curated_action()], output_format="structured")
        recovered = await toolkit.simulate(recovery["scenario_id"], mode="simulate", output_format="structured")
        assert recovered["status"] == "ok"
        assert float(_published_frame(manager, recovered)["salary"].sum()) == pytest.approx(36_000.0)
    finally:
        await toolkit._close()


async def test_curated_parameter_search_and_sampling() -> None:
    """Validate integer search, seeded salary samples, temporal arithmetic and result no-replay."""
    manager = _manager("staff", _employees())
    allowed = {_CURATED_NAME}
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_payroll_catalog,
        allowed_transformers_provider=lambda: frozenset(allowed),
        execution_limits=ExecutionLimits(timeout_s=30),
    )
    try:
        optimized = await toolkit.describe_scenario(
            "staff",
            "optimize curated hiring",
            definition={
                "entity_key": ["employee_id"],
                "actions": [_curated_action(count=0)],
                "decisions": [
                    {
                        "id": "hires",
                        "domain": "integer",
                        "lower": 0,
                        "upper": 5,
                        "step": 1,
                        "transform_bindings": [
                            {"variable_id": "hires", "action_id": "hire", "parameter": "count"}
                        ],
                    }
                ],
            },
            output_format="structured",
        )
        optimized_id = optimized["scenario_id"]
        await toolkit.set_constraints(
            optimized_id,
            objectives=[{"type": "maximize", "metric": "salary"}],
            constraints=[{"type": "max_value", "metric": "salary", "value": 37_000.0}],
            output_format="structured",
        )
        optimum = await toolkit.simulate(
            optimized_id,
            algorithm="exhaustive",
            mode="optimize",
            output_format="structured",
        )
        optimum_frame = _published_frame(manager, optimum)
        optimum_summary = _mapping(optimum["summary"])
        assert len(optimum_frame) == 12
        assert float(optimum_frame["salary"].sum()) == pytest.approx(36_000.0)
        assert optimum_summary["evaluations"] == 6
        assert _mapping(optimum_summary["assumptions"])["decision.hires"] == 2
        assert 30_000.0 + 3 * 3_000.0 > 37_000.0
        assert 30_000.0 + 0 * 3_000.0 == pytest.approx(30_000.0)

        analysis = await toolkit.describe_scenario(
            "staff",
            "curated salary samples",
            definition={"entity_key": ["employee_id"], "actions": [_curated_action()]},
            output_format="structured",
        )
        analysis_id = analysis["scenario_id"]
        solved = await toolkit.simulate(analysis_id, mode="simulate", output_format="structured")
        parameters = {
            "target_metrics": ["salary"],
            "variables": [
                {
                    "variable_id": "sampled_salary",
                    "distribution": "uniform",
                    "sampling_mode": "value",
                    "params": {"min": 3_500.0, "max": 3_500.0},
                }
            ],
            "parameter_bindings": [
                {
                    "variable_id": "sampled_salary",
                    "action_id": "hire",
                    "parameter": "monthly_salary",
                }
            ],
            "n_simulations": 8,
            "confidence_levels": [0.5],
            "seed": 7,
        }
        first = await toolkit.analyze_scenario(
            analysis_id,
            "monte_carlo",
            parameters,
            source="base",
            output_format="structured",
        )
        second = await toolkit.analyze_scenario(
            analysis_id,
            "monte_carlo",
            parameters,
            source="base",
            output_format="structured",
        )
        assert first["result"]["samples"] == second["result"]["samples"]
        assert first["result"]["samples"]["salary"] == [37_000.0] * 8
        result_analysis = await toolkit.analyze_scenario(
            analysis_id,
            "monte_carlo",
            {
                "target_metrics": ["salary"],
                "variables": [
                    {
                        "column": "salary",
                        "distribution": "uniform",
                        "params": {"min_pct": 0, "max_pct": 0},
                    }
                ],
                "n_simulations": 2,
                "seed": 7,
            },
            source="result",
            output_format="structured",
        )
        assert result_analysis["result"]["samples"]["salary"] == [36_000.0, 36_000.0]
        assert len(_published_frame(manager, solved)) == 12

        temporal_base = pd.DataFrame(
            {
                "employee_id": [f"temporal_{index}" for index in range(10)],
                "salary": [3_000.0] * 10,
                "effective_from": ["2027-04-01"] * 10,
                "effective_to": [None] * 10,
                "onboarding": [0.0] * 10,
                "headcount": [1.0] * 10,
            }
        )
        manager.add_dataframe("temporal_staff", temporal_base, description="Synthetic temporal payroll fixture")
        temporal = await toolkit.describe_scenario(
            "temporal_staff",
            "curated temporal hiring",
            definition={
                "entity_key": ["employee_id"],
                "actions": [_curated_action()],
                "temporal": {
                    "start": "2027-04-01",
                    "end": "2027-07-01",
                    "entity_key": ["employee_id"],
                    "effective_from": "effective_from",
                    "effective_to": "effective_to",
                    "column_kinds": {
                        "salary": "recurring",
                        "onboarding": "one_time",
                        "headcount": "stock",
                    },
                },
            },
            output_format="structured",
        )
        temporal_run = await toolkit.simulate(
            temporal["scenario_id"], mode="simulate", output_format="structured"
        )
        assert len(_published_frame(manager, temporal_run)) == 12
        state = toolkit._scenarios[temporal["scenario_id"]]
        assert state.result is not None and isinstance(state.result.projection_df, pd.DataFrame)
        by_period = state.result.projection_df.groupby("period_start", sort=True).sum(numeric_only=True)
        assert by_period["salary_delta"].tolist() == pytest.approx([3_000.0, 6_000.0, 6_000.0])
        assert by_period["onboarding_delta"].tolist() == pytest.approx([2_400.0, 0.0, 0.0])
        temporal_delta = float(by_period["salary_delta"].sum() + by_period["onboarding_delta"].sum())
        assert temporal_delta == pytest.approx(17_400.0)
    finally:
        await toolkit._close()


class _FailingDatasetManager(DatasetManager):
    """Real DatasetManager that can reject only WhatIf result publication."""

    def __init__(self) -> None:
        super().__init__(generate_guide=False)
        self.fail_publication = False

    def add_dataframe(
        self,
        name: str,
        df: pd.DataFrame,
        description: str | None = None,
        **kwargs: object,
    ) -> str:
        """Delegate normal writes and fail only generated result names when enabled."""
        if self.fail_publication and name.startswith("whatif_"):
            raise RuntimeError("catalog unavailable")
        return super().add_dataframe(name=name, df=df, description=description, **kwargs)


async def test_scope_and_revision_isolation() -> None:
    """Interleave real catalogs/scopes and reject cross-scope or failed publication."""
    first = _manager("staff", pd.DataFrame({"team": ["A"], "payroll": [30_000.0]}))
    second = _manager("staff", pd.DataFrame({"team": ["B"], "payroll": [80_000.0]}))
    context: dict[str, object] = {
        "manager": first,
        "scope": ("tenant", "memory", "alice", "session-a"),
    }
    toolkit = WhatIfToolkit(
        dataset_manager_provider=lambda: context["manager"],
        scope_provider=lambda: context["scope"],
    )
    definition = {
        "entity_key": ["team"],
        "actions": [{"id": "raise", "operation": "increment", "column": "payroll", "value": 1_000.0}],
    }
    alice = await toolkit.describe_scenario("staff", "alice payroll", definition=definition, output_format="structured")
    context.update(manager=second, scope=("tenant", "memory", "bob", "session-b"))
    bob = await toolkit.describe_scenario("staff", "bob payroll", definition=definition, output_format="structured")

    context.update(manager=first, scope=("tenant", "memory", "alice", "session-a"))
    alice_run = await toolkit.simulate(alice["scenario_id"], mode="simulate", output_format="structured")
    assert float(_published_frame(first, alice_run)["payroll"].sum()) == pytest.approx(31_000.0)
    assert alice_run["result_dataset"] not in second.get_active_dataframes()
    assert (await toolkit.get_scenario(bob["scenario_id"]))["error"]["code"] == "SCENARIO_NOT_FOUND"
    cross_scope = await toolkit.compare_scenarios(
        [alice["scenario_id"], bob["scenario_id"]], output_format="structured"
    )
    assert cross_scope["error"]["code"] == "SCENARIO_NOT_FOUND"

    context.update(manager=second, scope=("tenant", "memory", "bob", "session-b"))
    bob_run = await toolkit.simulate(bob["scenario_id"], mode="simulate", output_format="structured")
    assert float(_published_frame(second, bob_run)["payroll"].sum()) == pytest.approx(81_000.0)
    assert bob_run["result_dataset"] not in first.get_active_dataframes()
    await toolkit._close()

    failing = _FailingDatasetManager()
    failing.add_dataframe("staff", pd.DataFrame({"team": ["A"], "payroll": [30_000.0]}))
    failed_toolkit = WhatIfToolkit(dataset_manager=failing)
    failed = await failed_toolkit.describe_scenario(
        "staff", "publication failure", definition=definition, output_format="structured"
    )
    failing.fail_publication = True
    failed_run = await failed_toolkit.simulate(failed["scenario_id"], mode="simulate", output_format="structured")
    assert failed_run["status"] == "ok" and failed_run["result_dataset"] is None
    assert all(not name.startswith("whatif_") for name in failing.get_active_dataframes())
    await failed_toolkit._close()


class _ToolManager:
    """Minimal host tool manager used to exercise idempotent integration."""

    def __init__(self) -> None:
        self.registered: list[object] = []

    def register(self, tool: object) -> None:
        """Record one generated tool registration."""
        self.registered.append(tool)


class _Agent:
    """Minimal agent exposing the live catalog required by the legacy adapter."""

    def __init__(self, manager: DatasetManager) -> None:
        self._dataset_manager = manager
        self.dataframes = manager.get_active_dataframes()
        self.tool_manager = _ToolManager()
        self.system_prompt_template = "BASE"


async def test_quick_complete_and_legacy_paths_are_equivalent() -> None:
    """Assert quick, complete and legacy paths publish the same numeric result."""
    baseline = pd.DataFrame({"team": ["A", "B"], "payroll": [30_000.0, 20_000.0]})
    original = baseline.copy(deep=True)
    manager = _manager("staff", baseline)
    agent = _Agent(manager)
    toolkit = integrate_whatif_toolkit(agent, dataset_manager=manager)
    assert integrate_whatif_toolkit(agent) is toolkit
    assert sorted(tool.name for tool in agent.tool_manager.registered) == [
        "add_actions",
        "analyze_scenario",
        "clone_scenario",
        "compare_scenarios",
        "describe_scenario",
        "get_scenario",
        "list_transformers",
        "quick_impact",
        "set_constraints",
        "simulate",
    ]

    quick = await toolkit.quick_impact(
        "staff",
        "increase payroll ten percent",
        "adjust_metric",
        "payroll",
        {"min_pct": 10, "max_pct": 10},
        output_format="structured",
    )
    complete_created = await toolkit.describe_scenario("staff", "complete path", output_format="structured")
    await toolkit.add_actions(
        complete_created["scenario_id"],
        [
            {
                "type": "adjust_metric",
                "target": "payroll",
                "parameters": {"min_pct": 10, "max_pct": 10},
            }
        ],
        output_format="structured",
    )
    complete = await toolkit.simulate(
        complete_created["scenario_id"], max_actions=1, mode="simulate", output_format="structured"
    )

    legacy = WhatIfTool()
    legacy.set_parent_agent(agent)
    legacy_result = await legacy._execute(
        scenario_description="legacy path",
        df_name="staff",
        possible_actions=[
            {
                "type": "adjust_metric",
                "target": "payroll",
                "parameters": {"min_pct": 10, "max_pct": 10},
            }
        ],
        max_actions=1,
    )
    assert legacy_result.success, legacy_result.error
    legacy_payload = _mapping(legacy_result.result)

    values = [
        _mapping(_mapping(_mapping(quick["summary"])["metrics"])["payroll"])["value"],
        _mapping(_mapping(_mapping(complete["summary"])["metrics"])["payroll"])["value"],
        _mapping(_mapping(_mapping(legacy_payload["comparison"])["metrics"])["payroll"])["value"],
    ]
    assert values == pytest.approx([55_000.0, 55_000.0, 55_000.0])
    quick_frame = _published_frame(manager, quick)
    complete_frame = _published_frame(manager, complete)
    legacy_frame = manager.get_active_dataframes()[legacy_payload["result_dataset"]]
    pd.testing.assert_frame_equal(quick_frame, complete_frame)
    pd.testing.assert_frame_equal(complete_frame, legacy_frame)
    pd.testing.assert_frame_equal(baseline, original)
    await toolkit._close()
