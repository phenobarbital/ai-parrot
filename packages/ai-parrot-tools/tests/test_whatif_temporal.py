"""Behavioral acceptance for monthly what-if projection."""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from parrot_tools.whatif import WhatIfDSL
from parrot_tools.whatif_models import MetricDefinition, ScenarioDefinition, TemporalConfig
from parrot_tools.whatif_temporal import project_scenario


def _empty_temporal_frame(columns: list[str]) -> pd.DataFrame:
    """Return an empty baseline with the exact temporal schema under test."""
    return pd.DataFrame({column: pd.Series(dtype="object") for column in columns})


def test_monthly_hiring_costs_equal_seventeen_thousand_four_hundred() -> None:
    """Reconcile prorated hires, one-time onboarding and closing headcount."""
    columns = ["employee_id", "effective_from", "effective_to", "payroll", "onboarding", "headcount"]
    base = _empty_temporal_frame(columns)
    scenario = pd.DataFrame(
        {
            "employee_id": ["new-1", "new-2"],
            "effective_from": [date(2027, 4, 16), date(2027, 4, 16)],
            "effective_to": [None, None],
            "payroll": [3_000.0, 3_000.0],
            "onboarding": [1_200.0, 1_200.0],
            "headcount": [1.0, 1.0],
        }
    )
    config = TemporalConfig(
        start=date(2027, 4, 1),
        end=date(2027, 7, 1),
        entity_key=["employee_id"],
        effective_from="effective_from",
        effective_to="effective_to",
        column_kinds={"payroll": "recurring", "onboarding": "one_time", "headcount": "stock"},
    )
    metrics = [
        MetricDefinition(name="payroll", horizon_aggregation="sum"),
        MetricDefinition(name="onboarding", horizon_aggregation="sum"),
        MetricDefinition(name="headcount", horizon_aggregation="last"),
    ]

    projection = project_scenario(base, scenario, config, metrics)
    by_period = projection.groupby("period_start", sort=True).sum(numeric_only=True)

    assert by_period["payroll_delta"].tolist() == pytest.approx([3_000.0, 6_000.0, 6_000.0])
    assert by_period["onboarding_delta"].tolist() == pytest.approx([2_400.0, 0.0, 0.0])
    assert float(by_period["payroll_delta"].sum() + by_period["onboarding_delta"].sum()) == pytest.approx(
        17_400.0
    )
    assert float(by_period["headcount_delta"].iloc[-1]) == pytest.approx(2.0)
    assert float(by_period["headcount_delta"].sum()) == pytest.approx(6.0)


def test_dates_leap_month_recurring_one_time_and_stock() -> None:
    """Use actual leap-month days and distinguish average FTE from closing stock."""
    columns = [
        "employee_id",
        "effective_from",
        "effective_to",
        "payroll",
        "onboarding",
        "headcount",
        "fte",
    ]
    base = _empty_temporal_frame(columns)
    scenario = pd.DataFrame(
        {
            "employee_id": ["partial"],
            "effective_from": [date(2024, 2, 10)],
            "effective_to": [date(2024, 3, 16)],
            "payroll": [2_900.0],
            "onboarding": [100.0],
            "headcount": [1.0],
            "fte": [0.5],
        }
    )
    config = TemporalConfig(
        start=date(2024, 2, 1),
        end=date(2024, 4, 1),
        entity_key=["employee_id"],
        effective_from="effective_from",
        effective_to="effective_to",
        column_kinds={
            "payroll": "recurring",
            "onboarding": "one_time",
            "headcount": "stock",
            "fte": "recurring",
        },
    )

    projection = project_scenario(base, scenario, config, [])

    assert projection["payroll_delta"].tolist() == pytest.approx([2_000.0, 2_900.0 * 15.0 / 31.0])
    assert projection["onboarding_delta"].tolist() == pytest.approx([100.0, 0.0])
    assert projection["headcount_delta"].tolist() == pytest.approx([1.0, 0.0])
    assert projection["fte_delta"].tolist() == pytest.approx([0.5 * 20.0 / 29.0, 0.5 * 15.0 / 31.0])


def test_ambiguous_dates_and_one_time_without_effect_date_are_rejected() -> None:
    """Fail closed when an active interval or one-time event date is undeclared."""
    frame = pd.DataFrame({"employee_id": ["e1"], "cost": [100.0]})
    ambiguous = TemporalConfig(
        start=date(2027, 1, 1),
        end=date(2027, 2, 1),
        entity_key=["employee_id"],
        column_kinds={"cost": "recurring"},
    )
    with pytest.raises(ValueError, match="effective_from"):
        project_scenario(frame, frame, ambiguous, [])

    one_time = ambiguous.model_copy(
        update={"column_kinds": {"cost": "one_time"}, "assume_active_for_horizon": True}
    )
    with pytest.raises(ValueError, match="one_time values require an explicit effective_from"):
        project_scenario(frame, frame, one_time, [])


def test_solve_retains_result_and_evaluates_temporal_constraint_scopes() -> None:
    """Attach projection while checking overall flows and every monthly period."""
    frame = pd.DataFrame(
        {
            "employee_id": ["e1"],
            "payroll": [3_000.0],
            "headcount": [1.0],
            "revenue": [300.0],
            "units": [50.0],
        }
    )
    definition = ScenarioDefinition(
        entity_key=["employee_id"],
        metrics=[
            MetricDefinition(name="payroll", horizon_aggregation="sum"),
            MetricDefinition(name="headcount", horizon_aggregation="last"),
            MetricDefinition(name="revenue", horizon_aggregation="sum"),
            MetricDefinition(name="units", horizon_aggregation="sum"),
            MetricDefinition(
                name="revenue_per_unit",
                aggregation="ratio_of_sums",
                numerator="revenue",
                denominator="units",
                horizon_aggregation="ratio_of_sums",
            ),
        ],
        temporal=TemporalConfig(
            start=date(2027, 4, 1),
            end=date(2027, 7, 1),
            entity_key=["employee_id"],
            column_kinds={
                "payroll": "recurring",
                "headcount": "stock",
                "revenue": "recurring",
                "units": "recurring",
            },
            assume_active_for_horizon=True,
        ),
    )
    dsl = WhatIfDSL(frame, "temporal-constraints", definition=definition)
    dsl.constrain_max("payroll", 8_500.0, scope="overall")
    dsl.constrain_max("payroll", 2_500.0, scope="per_period")

    result = dsl.solve(mode="simulate")

    pd.testing.assert_frame_equal(result.result_df, frame)
    assert result.projection_df is not None
    assert len(result.projection_df) == 3
    assert result.summary_cache.feasible is False
    assert [evaluation.scope for evaluation in result.summary_cache.constraints] == [
        "overall",
        "per_period",
        "per_period",
        "per_period",
    ]
    assert all(evaluation.status == "violated" for evaluation in result.summary_cache.constraints)
    assert result.compare()["metrics"]["payroll"]["value"] == pytest.approx(9_000.0)
    assert result.compare()["metrics"]["headcount"]["value"] == pytest.approx(1.0)
    assert result.compare()["metrics"]["revenue_per_unit"]["value"] == pytest.approx(6.0)
