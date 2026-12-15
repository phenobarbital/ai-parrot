"""Regression oracles for quick factors, proportional effects and aggregate rates."""

from collections.abc import AsyncIterator

import pandas as pd
import pytest
import pytest_asyncio
from pydantic import ValidationError

from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif import DerivedMetric, MetricsCalculator, ScenarioOptimizer, WhatIfDSL
from parrot_tools.whatif_models import MetricDefinition
from parrot_tools.whatif_toolkit import WhatIfToolkit


@pytest_asyncio.fixture
async def toolkit() -> AsyncIterator[WhatIfToolkit]:
    """Use a real catalog and spawned runtime; unequal denominators distinguish rate aggregation."""
    manager = DatasetManager()
    manager.add_dataframe(
        "visits",
        pd.DataFrame({"team": ["A", "B"], "visits": [20.0, 80.0], "completed": [8.0, 64.0]}),
    )
    instance = WhatIfToolkit(dataset_manager=manager)
    try:
        yield instance
    finally:
        await instance._close()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["adjust_metric", "scale_entity", "scale_proportional"])
async def test_quick_factor_applies_exactly_ten_percent(toolkit: WhatIfToolkit, kind: str) -> None:
    """A 1.1 factor means +10%, including affected columns and entity selection."""
    parameters = {"scale": 1.1}
    target = "visits"
    if kind == "scale_entity":
        target = "team"
        parameters.update(entities=["A"], target_columns=["visits"])
    elif kind == "scale_proportional":
        parameters.update(
            affected_columns=["completed"],
            derived_metrics=[{"name": "completed_per_visits", "formula": "completed / visits"}],
        )
    result = await toolkit.quick_impact("visits", "+10%", kind, target, parameters, output_format="structured")
    assert result["status"] == "ok", result
    metrics = result["summary"]["metrics"]
    assert metrics["visits"]["value"] == pytest.approx(102 if kind == "scale_entity" else 110)
    assert metrics["completed"]["value"] == pytest.approx(79.2 if kind == "scale_proportional" else 72)


@pytest.mark.asyncio
@pytest.mark.parametrize("factor", [True, -1, float("nan"), float("inf"), "bad"])
async def test_quick_invalid_factor_is_rejected(toolkit: WhatIfToolkit, factor: object) -> None:
    """Invalid factors must not turn into default percentage ranges."""
    result = await toolkit.quick_impact(
        "visits", "invalid", "adjust_metric", "visits", {"scale": factor}, output_format="structured"
    )
    assert result["status"] == "error", result
    assert result["error"]["code"] == "INVALID_ACTION"


@pytest.mark.asyncio
async def test_factor_cannot_silently_override_percentage(toolkit: WhatIfToolkit) -> None:
    """Two ways of specifying the same change cannot contradict each other silently."""
    result = await toolkit.quick_impact(
        "visits",
        "ambiguous",
        "adjust_metric",
        "visits",
        {"scale": 1.1, "min_pct": 20, "max_pct": 20},
        output_format="structured",
    )
    assert result["status"] == "error", result
    assert result["error"]["code"] == "INVALID_ACTION"


@pytest.mark.asyncio
@pytest.mark.parametrize("group_by", [None, "team"])
async def test_missing_proportional_relation_is_explicit(toolkit: WhatIfToolkit, group_by: str | None) -> None:
    """A missing relation rejects the request instead of publishing unchanged effects."""
    result = await toolkit.quick_impact(
        "visits",
        "+10%",
        "scale_proportional",
        "visits",
        {"min_pct": 10, "max_pct": 10, "affected_columns": ["completed"], "group_by": group_by},
        output_format="structured",
    )
    assert result["status"] == "error", result
    assert "completed_per_visits" in result["error"]["message"]
    assert not toolkit._scenarios


@pytest.mark.parametrize("group_by", [None, "team"])
def test_proportional_effects_keep_base_alignment_after_exclusion(group_by: str | None) -> None:
    """After removing A, B keeps its own 0.8 completion rate in both action forms."""
    frame = pd.DataFrame({"team": ["A", "B"], "visits": [20.0, 80.0], "completed": [8.0, 64.0]})
    dsl = WhatIfDSL(frame).register_derived_metric("completed_per_visits", "completed / visits")
    dsl.can_exclude_values("team", ["A"])
    dsl.can_scale_proportional("visits", ["completed"], min_pct=10, max_pct=10, group_by=group_by)
    remaining = dsl._apply_action(dsl.possible_actions[0])
    scaled = dsl._apply_action(dsl.possible_actions[-1], remaining)
    assert scaled["completed"].tolist() == pytest.approx([70.4])
    pd.testing.assert_frame_equal(dsl.base_df, frame)


@pytest.mark.asyncio
async def test_visit_score_uses_totals_in_quick_simulation_and_analysis(toolkit: WhatIfToolkit) -> None:
    """72/100 = 0.72, not sum(8/20, 64/80) = 1.2 or mean = 0.6."""
    metric = {
        "name": "visit_score",
        "formula": "completed / visits",
        "aggregation": "ratio_of_sums",
        "numerator": "completed",
        "denominator": "visits",
    }
    result = await toolkit.quick_impact(
        "visits",
        "+10%",
        "adjust_metric",
        "visits",
        {"min_pct": 10, "max_pct": 10, "derived_metrics": [metric]},
        output_format="structured",
    )
    assert result["status"] == "ok", result
    delta = result["summary"]["metrics"]["visit_score"]
    assert delta["baseline"] == pytest.approx(0.72)
    assert delta["value"] == pytest.approx(72 / 110)

    for source, expected in [("base", 72 / 110), ("result", 72 / 110)]:
        analysis = await toolkit.analyze_scenario(
            result["scenario_id"],
            "monte_carlo",
            {
                "target_metrics": ["visit_score"],
                "variables": [{"column": "visits", "distribution": "uniform", "params": {"min_pct": 0, "max_pct": 0}}],
                "n_simulations": 2,
                "seed": 7,
            },
            source=source,
            output_format="structured",
        )
        assert analysis["status"] == "ok", analysis
        assert analysis["result"]["samples"]["visit_score"] == pytest.approx([expected] * 2)


@pytest.mark.asyncio
async def test_multistep_factor_preserves_mean_aggregation(toolkit: WhatIfToolkit) -> None:
    """The multi-step API shares factor handling and honors non-additive metrics."""
    described = await toolkit.describe_scenario(
        "visits",
        "mean",
        [{"name": "score", "formula": "completed / visits", "aggregation": "mean"}],
        output_format="structured",
    )
    sid = described["scenario_id"]
    added = await toolkit.add_actions(
        sid,
        [{"type": "adjust_metric", "target": "visits", "parameters": {"scale": 1.1}}],
        output_format="structured",
    )
    assert added["status"] == "ok", added
    result = await toolkit.simulate(sid, output_format="structured")
    assert result["status"] == "ok", result
    assert result["summary"]["metrics"]["score"]["baseline"] == pytest.approx(0.6)
    assert result["summary"]["metrics"]["score"]["value"] == pytest.approx(0.6 / 1.1)


@pytest.mark.asyncio
async def test_comparison_rejects_different_rate_aggregations(toolkit: WhatIfToolkit) -> None:
    """The same formula with sum versus mean has different units and is not comparable."""
    scenario_ids = []
    for aggregation in ["sum", "mean"]:
        result = await toolkit.quick_impact(
            "visits",
            aggregation,
            "adjust_metric",
            "visits",
            {
                "scale": 1.1,
                "derived_metrics": [{"name": "score", "formula": "completed / visits", "aggregation": aggregation}],
            },
            output_format="structured",
        )
        assert result["status"] == "ok", result
        scenario_ids.append(result["scenario_id"])
    compared = await toolkit.compare_scenarios(scenario_ids, output_format="structured")
    assert compared["status"] == "error", compared
    assert compared["error"]["code"] == "INCOMPATIBLE_SCENARIOS"


@pytest.mark.asyncio
@pytest.mark.parametrize("formula", ["completed / ghost", "score + 1", "completed.__class__"])
async def test_invalid_metric_returns_structured_error(toolkit: WhatIfToolkit, formula: str) -> None:
    """Formula validation failures stay within the public structured error contract."""
    result = await toolkit.describe_scenario(
        "visits", "invalid", [{"name": "score", "formula": formula}], output_format="structured"
    )
    assert result["status"] == "error", result
    assert result["error"]["code"] == "INVALID_METRIC"
    assert not toolkit._scenarios


def test_invalid_derived_aggregation_is_not_ignored() -> None:
    """DerivedMetric validates aggregation metadata instead of dropping extra keys."""
    with pytest.raises(ValidationError):
        DerivedMetric(name="score", formula="completed / visits", aggregation="ratio_of_sums")


@pytest.mark.parametrize("stage", ["baseline", "scenario"])
def test_optimizer_does_not_replace_invalid_declared_aggregation_with_sum(stage: str) -> None:
    """Null weights cannot produce a plausible additive answer in either frame."""
    calculator = MetricsCalculator()
    calculator.register_definition(
        MetricDefinition(
            name="score", formula="completed / visits", aggregation="weighted_mean", weight_column="weight"
        )
    )
    frame = pd.DataFrame({"visits": [20.0, 80.0], "completed": [8.0, 64.0], "weight": [1.0, 2.0]})
    invalid = frame.copy()
    invalid.loc[0, "weight"] = float("nan")
    if stage == "baseline":
        with pytest.raises(ValueError, match="NULL_VALUES"):
            ScenarioOptimizer(invalid, calculator)
    else:
        optimizer = ScenarioOptimizer(frame, calculator)
        with pytest.raises(ValueError, match="NULL_VALUES"):
            optimizer.evaluate_scenario(invalid)
