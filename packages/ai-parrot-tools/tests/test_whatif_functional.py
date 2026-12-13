"""Independent end-to-end WhatIf payroll acceptance; synthetic data only."""

from __future__ import annotations

from typing import Mapping

import pandas as pd
import pytest

from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif import WhatIfTool
from parrot_tools.whatif_toolkit import WhatIfToolkit, integrate_whatif_toolkit

pytestmark = pytest.mark.asyncio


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
