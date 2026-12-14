"""Behavioral acceptance for reproducible and bounded WhatIf statistics."""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd
import pytest
from pydantic import BaseModel, ConfigDict

from parrot.outputs.a2ui.recipes.transformers import TransformerRegistry
from parrot_tools.breakeven import BreakEvenAnalysisTool
from parrot_tools.montecarlo import MonteCarloSimulationTool, VariableDistribution
from parrot_tools.sensitivity_analysis import SensitivityAnalysisTool
from parrot_tools.whatif import CuratedTransformRegistration, MetricsCalculator
from parrot_tools.whatif_models import (
    ExecutionLimits,
    PythonTransformRef,
    ScenarioAction,
    ScenarioDefinition,
    TransformParameterDomain,
)
from parrot_tools.whatif_toolkit import WhatIfToolkit

TRANSFORM_NAME = "payroll.add_employees.statistics"
CODE_DIGEST = "c" * 64


class HireParams(BaseModel):
    """Strict parameters for the synthetic curated hiring action."""

    model_config = ConfigDict(extra="forbid")

    count: int
    monthly_salary: float


def _hire(inputs: dict, params: dict) -> dict:
    """Append employees so payroll has a hand-computable independent oracle."""
    frame = inputs["payroll"].copy()
    count = params["count"]
    new_rows = pd.DataFrame(
        {
            "employee_id": [f"new_{index}" for index in range(count)],
            "salary": [params["monthly_salary"]] * count,
        }
    )
    return {"result": pd.concat([frame, new_rows], ignore_index=True)}


def curated_statistics_catalog() -> Dict[str, CuratedTransformRegistration]:
    """Spawn-importable curated catalog used by scenario analysis tests."""
    registered = TransformerRegistry().register(
        TRANSFORM_NAME,
        _hire,
        requires_columns={"payroll": ["employee_id", "salary"]},
    )
    return {
        TRANSFORM_NAME: CuratedTransformRegistration(
            registered=registered,
            version="1",
            code_digest=CODE_DIGEST,
            params_model=HireParams,
            changes_rows=True,
            optimizable_params={
                "monthly_salary": TransformParameterDomain(
                    domain="real",
                    lower=0,
                    upper=10_000,
                    step=1,
                )
            },
        )
    }


class Manager:
    """Small in-memory catalog with the DatasetManager methods used by the toolkit."""

    def __init__(self, frames: Dict[str, pd.DataFrame]) -> None:
        self.frames = frames

    def get_active_dataframes(self) -> Dict[str, pd.DataFrame]:
        """Return visible dataframes."""
        return self.frames

    def add_dataframe(self, name: str, df: pd.DataFrame, description: str = "") -> str:
        """Publish a copied result frame."""
        self.frames[name] = df.copy(deep=True)
        return name


def _payroll() -> pd.DataFrame:
    """Ten employees at 3,000 each: base payroll is exactly 30,000."""
    return pd.DataFrame(
        {
            "employee_id": [f"employee_{index}" for index in range(10)],
            "salary": [3_000.0] * 10,
        }
    )


def _definition() -> ScenarioDefinition:
    """Hire two employees with salary exposed as a curated analysis binding."""
    return ScenarioDefinition(
        entity_key=["employee_id"],
        actions=[
            ScenarioAction(
                id="hire",
                operation="python_transform",
                python=PythonTransformRef(
                    transformer=TRANSFORM_NAME,
                    version="1",
                    input_alias="payroll",
                    params={"count": 2, "monthly_salary": 3_000.0},
                ),
            )
        ],
    )


def test_seeded_statistics_match_independent_oracle() -> None:
    """Identical seeds and snapshots produce identical arrays; invalid samples remain NaN."""
    frame = pd.DataFrame({"driver": [10.0], "metric": [5.0]})
    variable = VariableDistribution(
        column="driver",
        distribution="uniform",
        params={"min_pct": -10, "max_pct": 10},
    )
    tool = MonteCarloSimulationTool()
    first = tool._run_simulations(frame, [variable], 32, ["driver"], MetricsCalculator(), seed=42)
    second = tool._run_simulations(frame, [variable], 32, ["driver"], MetricsCalculator(), seed=42)
    np.testing.assert_array_equal(first["driver"], second["driver"])

    invalid = VariableDistribution(
        column="driver",
        distribution="uniform",
        params={"min_pct": -10, "max_pct": 10},
        lower_bound=2.0,
    )
    rejected = tool._run_simulations(frame, [invalid], 8, ["driver"], MetricsCalculator(), seed=42)
    assert np.isnan(rejected["driver"]).all()


@pytest.mark.asyncio
async def test_invalid_samples_and_integer_thresholds_are_explicit() -> None:
    """Zero-base absolute sensitivity works and integer thresholds are never rounded roots."""
    frame = pd.DataFrame({"driver": [0.0, 0.0]})
    sensitivity = SensitivityAnalysisTool()
    sensitivity._parent_agent = type("Agent", (), {"dataframes": {"data": frame}})()
    varied = await sensitivity._execute(
        df_name="data",
        target_metric="driver",
        variations={"driver": [-2.0, 2.0]},
        variation_mode="absolute",
    )
    assert varied.success
    assert varied.metadata["results"][0]["low_impact"] == pytest.approx(-2.0)
    assert varied.metadata["results"][0]["high_impact"] == pytest.approx(2.0)

    threshold = BreakEvenAnalysisTool()
    threshold._parent_agent = type("Agent", (), {"dataframes": {"data": pd.DataFrame({"x": [1.0]})}})()
    integer = await threshold._execute(
        df_name="data",
        target_metric="x",
        target_value=2.5,
        variable="x",
        variable_range=[0, 5],
        domain="integer",
    )
    assert integer.success
    assert integer.metadata["breakeven_value"] is None
    assert integer.metadata["evaluated_candidates"] == 6

    continuous = await threshold._execute(
        df_name="data",
        target_metric="x",
        target_value=2.5,
        variable="x",
        variable_range=[0, 5],
        domain="real",
    )
    assert continuous.metadata["breakeven_value"] == pytest.approx(2.5)


@pytest.mark.asyncio
async def test_curated_binding_sources_do_not_compound() -> None:
    """Base bindings replay one hire per sample; result source rejects bindings and never rehires."""
    manager = Manager({"payroll": _payroll()})
    toolkit = WhatIfToolkit(
        dataset_manager=manager,
        transform_catalog_factory=curated_statistics_catalog,
        allowed_transformers_provider=lambda: frozenset({TRANSFORM_NAME}),
        execution_limits=ExecutionLimits(timeout_s=30),
    )
    try:
        created = await toolkit.describe_scenario(
            "payroll",
            "hire two",
            definition=_definition(),
            output_format="structured",
        )
        scenario_id = created["scenario_id"]
        solved = await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")
        assert solved["status"] == "ok"

        parameters = {
            "target_metrics": ["salary"],
            "variables": [
                {
                    "variable_id": "salary_sample",
                    "distribution": "uniform",
                    "sampling_mode": "value",
                    "params": {"min": 3_500.0, "max": 3_500.0},
                }
            ],
            "parameter_bindings": [
                {
                    "variable_id": "salary_sample",
                    "action_id": "hire",
                    "parameter": "monthly_salary",
                }
            ],
            "n_simulations": 8,
            "confidence_levels": [0.5],
            "seed": 7,
        }
        first = await toolkit.analyze_scenario(
            scenario_id,
            "monte_carlo",
            parameters,
            source="base",
            output_format="structured",
        )
        second = await toolkit.analyze_scenario(
            scenario_id,
            "monte_carlo",
            parameters,
            source="base",
            output_format="structured",
        )
        assert first["status"] == "ok"
        assert first["result"]["samples"] == second["result"]["samples"]
        assert first["result"]["samples"]["salary"] == [37_000.0] * 8
        assert first["result"]["valid_samples"] == 8
        assert first["result"]["transforms"][0]["action_id"] == "hire"

        compounded = await toolkit.analyze_scenario(
            scenario_id,
            "monte_carlo",
            parameters,
            source="result",
            output_format="structured",
        )
        assert compounded["status"] == "error"
        assert compounded["error"]["code"] == "UNSUPPORTED_PARAMETER"

        result_analysis = await toolkit.analyze_scenario(
            scenario_id,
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
        assert len(manager.frames[solved["result_dataset"]]) == 12
    finally:
        await toolkit._close()


def _toolkit() -> WhatIfToolkit:
    """Toolkit over the ten-employee payroll with the curated hiring transform allowed."""
    return WhatIfToolkit(
        dataset_manager=Manager({"payroll": _payroll()}),
        transform_catalog_factory=curated_statistics_catalog,
        allowed_transformers_provider=lambda: frozenset({TRANSFORM_NAME}),
        execution_limits=ExecutionLimits(timeout_s=30),
    )


def _column_sampling(pct: float) -> Dict[str, Any]:
    """Monte Carlo over the salary column with a degenerate, hand-computable percentage."""
    return {
        "target_metrics": ["salary"],
        "variables": [
            {"column": "salary", "distribution": "uniform", "params": {"min_pct": pct, "max_pct": pct}},
        ],
        "n_simulations": 2,
        "seed": 7,
    }


@pytest.mark.asyncio
async def test_base_source_varies_the_input_and_then_runs_the_fixed_actions() -> None:
    """Without bindings every analysis still hires two people, after varying the base payroll."""
    toolkit = _toolkit()
    try:
        created = await toolkit.describe_scenario(
            "payroll", "hire two", definition=_definition(), output_format="structured"
        )
        scenario_id = created["scenario_id"]
        await toolkit.simulate(scenario_id, mode="simulate", output_format="structured")

        async def analyze(analysis: str, parameters: Dict[str, Any], source: str = "base") -> Dict[str, Any]:
            payload = await toolkit.analyze_scenario(
                scenario_id, analysis, parameters, source=source, output_format="structured"
            )
            assert payload["status"] == "ok", payload
            return payload["result"]

        # 30,000 + 2 x 3,000; then 33,000 + 6,000 (the new hires are not part of the varied input).
        assert (await analyze("monte_carlo", _column_sampling(0)))["samples"]["salary"] == [36_000.0] * 2
        raised = await analyze("monte_carlo", _column_sampling(10))
        assert raised["samples"]["salary"] == pytest.approx([39_000.0] * 2)
        solved = await analyze("monte_carlo", _column_sampling(10), source="result")
        assert solved["samples"]["salary"] == pytest.approx([39_600.0] * 2)

        # A sampled binding and a varied column act on the same single replay: 33,000 + 2 x 3,500.
        combined = _column_sampling(10)
        combined["variables"].append(
            {
                "variable_id": "hire_salary",
                "distribution": "uniform",
                "sampling_mode": "value",
                "params": {"min": 3_500.0, "max": 3_500.0},
            }
        )
        binding = {"variable_id": "hire_salary", "action_id": "hire", "parameter": "monthly_salary"}
        combined["parameter_bindings"] = [binding]
        assert (await analyze("monte_carlo", combined))["samples"]["salary"] == pytest.approx([40_000.0] * 2)

        # Impacts are relative to the scenario, and varying the column keeps the declared 3,000 salary.
        sensitivity = await analyze(
            "sensitivity",
            {
                "target_metric": "salary",
                "variations": {"salary": [-10.0, 10.0], "hire_salary": [3_500.0]},
                "parameter_bindings": [binding],
            },
        )
        assert sensitivity["base_value"] == pytest.approx(36_000.0)
        impacts = {entry["variable"]: entry for entry in sensitivity["ranking"]}
        assert impacts["salary"]["low_impact"] == pytest.approx(-3_000.0)
        assert impacts["salary"]["high_impact"] == pytest.approx(3_000.0)
        assert impacts["hire_salary"]["high_impact"] == pytest.approx(1_000.0)

        # The base payroll that brings the scenario to 40,000 is 34,000.
        threshold = await analyze(
            "threshold",
            {
                "variable": "salary",
                "target_metric": "salary",
                "target_value": 40_000.0,
                "domain": {"type": "real", "lower": 30_000.0, "upper": 50_000.0},
            },
        )
        assert threshold["threshold"] == pytest.approx(34_000.0)
    finally:
        await toolkit._close()


@pytest.mark.asyncio
async def test_base_source_runs_legacy_actions_or_rejects_open_ranges() -> None:
    """Legacy fixed percentages are replayed; a range without a decision fails with its own code."""
    toolkit = _toolkit()
    try:
        outcomes = []
        for low in (10, -10):
            created = await toolkit.describe_scenario("payroll", "legacy raise", output_format="structured")
            await toolkit.add_actions(
                created["scenario_id"],
                [{"type": "adjust_metric", "target": "salary", "parameters": {"min_pct": low, "max_pct": 10}}],
                output_format="structured",
            )
            outcomes.append(
                await toolkit.analyze_scenario(
                    created["scenario_id"],
                    "monte_carlo",
                    _column_sampling(0),
                    source="base",
                    output_format="structured",
                )
            )
        fixed, ranged = outcomes
        assert fixed["result"]["samples"]["salary"] == pytest.approx([33_000.0] * 2)
        assert ranged["status"] == "error"
        assert ranged["error"]["code"] == "AMBIGUOUS_ACTION"
    finally:
        await toolkit._close()
