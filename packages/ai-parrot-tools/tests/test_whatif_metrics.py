"""Behavioral acceptance for metrics; independent arithmetic oracles (F01/F02/F03/F06/F07)."""
from __future__ import annotations

import pandas as pd
import pytest

from parrot_tools.whatif import MetricsCalculator, ScenarioOptimizer
from parrot_tools.whatif_models import MetricDefinition


def _payroll_df() -> pd.DataFrame:
    """F01 fixture: payroll 50.000 base, beneficio derived."""
    return pd.DataFrame(
        {
            "revenue": [100_000.0],
            "payroll": [50_000.0],
        }
    )


def test_materialized_metrics_match_independent_arithmetic() -> None:
    """F01: beneficio 50.000 -> 45.000 in report and dataframe after payroll +10%."""
    calc = MetricsCalculator()
    calc.register_definition(
        MetricDefinition(name="beneficio", formula="revenue - payroll", aggregation="sum")
    )
    df = _payroll_df()

    # Baseline: beneficio = 100.000 - 50.000 = 50.000 (independent arithmetic).
    base = calc.add_to_dataframe(df)
    assert float(base["beneficio"].iloc[0]) == pytest.approx(50_000.0)
    assert calc.aggregate(df, "beneficio") == pytest.approx(50_000.0)

    # Scenario: payroll +10% -> 55.000; beneficio = 100.000 - 55.000 = 45.000.
    scenario = df.copy()
    scenario["payroll"] = scenario["payroll"] * 1.10
    materialized = calc.add_to_dataframe(scenario)
    assert float(materialized["beneficio"].iloc[0]) == pytest.approx(45_000.0)
    assert calc.aggregate(scenario, "beneficio") == pytest.approx(45_000.0)

    # The report (optimizer evaluation) agrees with the materialized dataframe.
    optimizer = ScenarioOptimizer(df, calc)
    report = optimizer.evaluate_scenario(scenario)
    assert report["beneficio"]["value"] == pytest.approx(45_000.0)
    assert report["beneficio"]["change"] == pytest.approx(-5_000.0)
    # pct_change = -5.000 / abs(50.000) * 100 = -10.
    assert report["beneficio"]["pct_change"] == pytest.approx(-10.0)

    # A pre-existing stale derived column is replaced, never kept.
    stale = scenario.copy()
    stale["beneficio"] = -1.0
    refreshed = calc.add_to_dataframe(stale)
    assert float(refreshed["beneficio"].iloc[0]) == pytest.approx(45_000.0)


def test_ratio_weighted_null_zero_and_dag_contracts() -> None:
    """F02/F03/F06/F07: DAG chain, ratio 0,18, weights, nulls and zero policies."""
    # F02: coste cargado 65.000, beneficio 35.000; cycle/missing ref fails before mutating.
    df = pd.DataFrame({"revenue": [100_000.0], "payroll": [50_000.0], "overhead": [15_000.0]})
    calc = MetricsCalculator()
    calc.register_definition(
        MetricDefinition(name="coste_cargado", formula="payroll + overhead", aggregation="sum")
    )
    calc.register_definition(
        MetricDefinition(name="beneficio", formula="revenue - coste_cargado", aggregation="sum")
    )
    materialized = calc.add_to_dataframe(df)
    # Independent arithmetic: 50.000 + 15.000 = 65.000; 100.000 - 65.000 = 35.000.
    assert float(materialized["coste_cargado"].iloc[0]) == pytest.approx(65_000.0)
    assert float(materialized["beneficio"].iloc[0]) == pytest.approx(35_000.0)
    assert calc.aggregate(df, "beneficio") == pytest.approx(35_000.0)

    # Cycle fails at schema preparation, before any dataframe mutation.
    cyclic = MetricsCalculator()
    cyclic.register_definition(MetricDefinition(name="a", formula="b + 1", aggregation="sum"))
    with pytest.raises(ValueError, match="METRIC_CYCLE"):
        cyclic.register_definition(MetricDefinition(name="b", formula="a + 1", aggregation="sum"))

    # Unknown reference fails before evaluation.
    missing = MetricsCalculator()
    missing.register_definition(MetricDefinition(name="c", formula="ghost + 1", aggregation="sum"))
    with pytest.raises(ValueError, match="UNKNOWN_REFERENCE"):
        missing.add_to_dataframe(df)

    # F03: ingresos [900, 100], beneficio [90, 90] -> margen global 0,18 (ratio_of_sums).
    ratio_df = pd.DataFrame({"ingresos": [900.0, 100.0], "beneficio": [90.0, 90.0]})
    ratio_calc = MetricsCalculator()
    ratio_calc.register_definition(
        MetricDefinition(
            name="margen",
            formula="beneficio / ingresos",
            aggregation="ratio_of_sums",
            numerator="beneficio",
            denominator="ingresos",
        )
    )
    # Independent oracle: (90 + 90) / (900 + 100) = 0,18 — never the sum of ratios (0,1 + 0,9).
    assert ratio_calc.aggregate(ratio_df, "margen") == pytest.approx(0.18)

    # A ratio without declared aggregation is never summed by inference.
    undeclared = MetricsCalculator()
    undeclared.register_metric("margen", "beneficio / ingresos")
    with pytest.raises(ValueError, match="MISSING_AGGREGATION"):
        undeclared.aggregate(ratio_df, "margen")

    # F06: weighted_mean with explicit weights; null policy skip reports counts.
    weighted_df = pd.DataFrame(
        {"tasa": [0.10, 0.20, None], "volumen": [100.0, 300.0, 50.0]}
    )
    weighted = MetricsCalculator()
    weighted.register_definition(
        MetricDefinition(
            name="tasa_media",
            aggregation="weighted_mean",
            weight_column="volumen",
            null_policy="skip",
        )
    )
    # Independent oracle: (0,10*100 + 0,20*300) / (100 + 300) = 70/400 = 0,175.
    assert weighted.aggregate(weighted_df, "tasa_media") == pytest.approx(0.175)

    # Default null policy is error for columns used in formulas.
    strict = MetricsCalculator()
    strict.register_definition(MetricDefinition(name="tasa_media", aggregation="mean"))
    with pytest.raises(ValueError, match="NULL_VALUES"):
        strict.aggregate(weighted_df, "tasa_media")

    # All nulls under skip -> undefined (None), never an invented value.
    all_null = pd.DataFrame({"tasa": [None, None], "volumen": [1.0, 2.0]})
    assert weighted.aggregate(all_null, "tasa_media") is None

    # F07: zero baseline / zero denominator never pass silently.
    zero_calc = MetricsCalculator()
    zero_calc.register_definition(
        MetricDefinition(
            name="margen",
            formula="beneficio / ingresos",
            aggregation="ratio_of_sums",
            numerator="beneficio",
            denominator="ingresos",
        )
    )
    zero_denom = pd.DataFrame({"ingresos": [0.0, 0.0], "beneficio": [1.0, 2.0]})
    assert zero_calc.aggregate(zero_denom, "margen") is None

    # pct_change policy: base cero y cambio cero -> 0; base cero y cambio != 0 -> None.
    zero_base = pd.DataFrame({"metric": [0.0]})
    opt = ScenarioOptimizer(zero_base, MetricsCalculator())
    same = opt.evaluate_scenario(pd.DataFrame({"metric": [0.0]}))
    assert same["metric"]["pct_change"] == 0.0
    moved = opt.evaluate_scenario(pd.DataFrame({"metric": [5.0]}))
    assert moved["metric"]["pct_change"] is None
    assert moved["metric"]["reason"] == "ZERO_BASELINE"

    # Undefined values raise a coded ValueError through the legacy entry point.
    with pytest.raises(ValueError, match="UNDEFINED_METRIC"):
        zero_calc.get_base_value(zero_denom, "margen")


def test_formula_allowlist_and_resource_limits() -> None:
    """Arbitrary attributes/calls and oversized expressions are rejected; allowed ops vectorize."""
    df = pd.DataFrame({"a": [1.0, -2.0, 4.0], "b": [2.0, 2.0, 0.5]})

    # Allowed vectorized operations and enumerated functions.
    calc = MetricsCalculator()
    calc.register_definition(
        MetricDefinition(name="clipped", formula="clip(abs(a) + b, 0, 3)", aggregation="sum")
    )
    calc.register_definition(
        MetricDefinition(name="rooted", formula="np.sqrt(maximum(a, b))", aggregation="sum")
    )
    out = calc.add_to_dataframe(df)
    # Independent oracle: clip([1+2, 2+2, 4+0,5], 0, 3) = [3, 3, 3].
    assert list(out["clipped"]) == pytest.approx([3.0, 3.0, 3.0])
    # sqrt(maximum([1,2],[2,2],[4,0.5])) = sqrt([2, 2, 4]).
    assert list(out["rooted"]) == pytest.approx([2**0.5, 2**0.5, 2.0])

    # Rejected: arbitrary attribute access.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "a.str.len()")
    # Rejected: arbitrary call.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "__import__('os')")
    # Rejected: subscript.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "a[0]")
    # Rejected: lambda / comprehension.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "(lambda x: x)(a)")
    # Rejected: non-enumerated function even under np.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "np.pi * a")
    # Rejected: non-finite constant.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("bad", "a + float('inf')")

    # Resource limits: characters, nodes and depth.
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("big", "a+" * 3000 + "a")
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("big", "+".join(["a"] * 300))
    deep = "a"
    for _ in range(40):
        deep = f"({deep})+1"
    with pytest.raises(ValueError, match="FORMULA_REJECTED"):
        MetricsCalculator().register_metric("big", deep)
