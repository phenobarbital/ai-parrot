"""Dataset-aware correlation and legacy analysis tool regression coverage."""

import json
from typing import Any

import numpy as np
import pandas as pd
import pytest

from parrot_tools.correlationanalysis import CorrelationAnalysisTool
from parrot_tools.sensitivity_analysis import SensitivityAnalysisTool
from parrot_tools.montecarlo import MonteCarloSimulationTool
from parrot_tools.breakeven import BreakEvenAnalysisTool


@pytest.fixture
def observations() -> pd.DataFrame:
    """Different pairwise support, a constant and a single observation."""
    return pd.DataFrame(
        {
            "sales": [3, 5, 7, 9, 11, 14],
            "visits": [1, 2, 3, 4, 5, 6],
            "partial": [1, None, 3, None, 5, None],
            "constant": [1] * 6,
            "one": [1, None, None, None, None, None],
            "negative": [-1, -2, -3, -4, -5, -6],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["stores", "df1", "STORES", "DF1", None])
@pytest.mark.parametrize("method", ["pearson", "spearman", "kendall"])
async def test_correlation_names_and_python_frames(observations: pd.DataFrame, name: str | None, method: str) -> None:
    """Named datasets and direct Python frames expose identical coefficients and sample counts."""
    before = observations.copy(deep=True)
    tool = CorrelationAnalysisTool(dataframes={"stores": observations})
    result = await tool.execute(
        dataframe=name if name is not None else observations,
        key_column="sales",
        correlation_method=method,
        output_format="json",
    )
    assert result.success, result.error
    body = result.result
    assert body["rows"] == 6
    assert body["pairwise_n"] == {"visits": 6, "partial": 3, "constant": 6, "one": 1, "negative": 6}
    assert body["json_output"]["correlations"]["visits"] == pytest.approx(
        observations.sales.corr(observations.visits, method=method)
    )
    assert body["json_output"]["correlations"]["constant"] is None
    assert body["json_output"]["correlations"]["one"] is None
    assert body["undefined_correlations"] == {"constant": "constant_column", "one": "insufficient_pairs"}
    assert body["valid_correlations_count"] == 3
    assert body["analysis_summary"]["highest_negative_correlation"]["column"] == "negative"
    json.dumps(body, allow_nan=False)
    pd.testing.assert_frame_equal(before, observations)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "columns,positive,negative",
    [
        (["constant", "one"], False, False),
        (["visits", "constant"], True, False),
        (["negative", "one"], False, True),
    ],
)
async def test_undefined_values_do_not_enter_summaries_or_charts(
    observations: pd.DataFrame,
    columns: list[str],
    positive: bool,
    negative: bool,
) -> None:
    """All output formats stay JSON-safe, and extrema are genuinely signed."""
    result = await CorrelationAnalysisTool().execute(
        dataframe=observations,
        key_column="sales",
        comparison_columns=columns,
        output_format="all",
    )
    assert result.success, result.error
    body = result.result
    summary = body["analysis_summary"]
    assert (summary["highest_positive_correlation"]["value"] is not None) == positive
    assert (summary["highest_negative_correlation"]["value"] is not None) == negative
    if not positive and not negative:
        assert summary["mean_absolute_correlation"] is None
        assert body["heatmap_output"]["heatmap_vegalite"] == {}
    else:
        assert summary["mean_absolute_correlation"] > 0.9
        charts = json.dumps(body["heatmap_output"])
        assert "constant" not in charts and '"one"' not in charts
    for record in body["dataframe_output"]["correlation_dataframe"]:
        if record["column"] in {"constant", "one"}:
            assert record["correlation"] is None and record["abs_correlation"] is None
            assert record["reason"]
    json.dumps(body, allow_nan=False)


@pytest.mark.asyncio
async def test_pairwise_constant_and_missing_key() -> None:
    """A column varying globally can be constant on the complete pairs actually used."""
    frame = pd.DataFrame({"key": [1, 2, None, None], "x": [7, 7, 8, 9], "missing": [np.nan] * 4})
    result = await CorrelationAnalysisTool().execute(dataframe=frame, key_column="key", output_format="json")
    assert result.result["pairwise_n"] == {"x": 2, "missing": 0}
    assert result.result["undefined_correlations"] == {"x": "constant_column", "missing": "insufficient_pairs"}


@pytest.mark.asyncio
async def test_per_column_failure_and_infinity_stay_undefined(
    observations: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed calculation must not masquerade as zero correlation."""
    frame = observations.assign(infinite=[1, 2, 3, 4, 5, np.inf])

    def fail(*args: Any, **kwargs: Any) -> float:
        raise ValueError("synthetic calculation failure")

    monkeypatch.setattr(pd.Series, "corr", fail)
    result = await CorrelationAnalysisTool().execute(
        dataframe=frame,
        key_column="sales",
        comparison_columns=["visits", "infinite"],
        output_format="json",
    )
    assert result.success, result.error
    assert result.result["json_output"]["correlations"] == {"visits": None, "infinite": None}
    assert result.result["undefined_correlations"]["visits"].startswith("calculation_error:")
    assert result.result["undefined_correlations"]["infinite"] == "non_finite_values"
    json.dumps(result.result, allow_nan=False)


@pytest.mark.asyncio
async def test_threshold_keeps_undefined_diagnostics(observations: pd.DataFrame) -> None:
    """Thresholding excludes weak coefficients without hiding missing-data explanations."""
    observations["zero"] = [1, -1, 0, -1, 1, 0]
    result = await CorrelationAnalysisTool().execute(
        dataframe=observations,
        key_column="sales",
        comparison_columns=["zero", "constant"],
        min_correlation_threshold=0.9,
        output_format="all",
    )
    assert result.result["json_output"]["correlations"] == {"constant": None}
    assert result.result["valid_correlations_count"] == 0
    assert result.result["pairwise_n"] == {"zero": 6, "constant": 6}
    json.dumps(result.result, allow_nan=False)


@pytest.mark.asyncio
async def test_correlation_schema_and_errors() -> None:
    """The LLM sees a string dataset argument and failures carry both error signals."""
    tool = CorrelationAnalysisTool()
    assert tool.args_schema.model_json_schema()["properties"]["dataframe"]["type"] == "string"
    result = await tool.execute(dataframe="stores", key_column="sales")
    assert result.status == "error" and not result.success
    assert "Available datasets: []" in result.error


LEGACY_CALLS = [
    (
        SensitivityAnalysisTool,
        {"target_metric": "driver", "variations": {"driver": [-2, 2]}, "variation_mode": "absolute"},
    ),
    (
        MonteCarloSimulationTool,
        {
            "target_metrics": ["driver"],
            "n_simulations": 100,
            "seed": 7,
            "variables": [{"column": "driver", "distribution": "uniform", "params": {"min_pct": 0, "max_pct": 0}}],
        },
    ),
    (
        BreakEvenAnalysisTool,
        {"target_metric": "driver", "target_value": 4, "variable": "driver", "variable_range": [0, 10]},
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_type,arguments", LEGACY_CALLS)
async def test_legacy_tools_use_injected_aliases(tool_type: type, arguments: dict[str, Any]) -> None:
    """The old parent hook is no longer needed, and direct failures are marked as errors."""
    tool = tool_type(dataframes={"stores": pd.DataFrame({"driver": [1.0, 2.0]})})
    result = await tool.execute(df_name="df1", **arguments)
    assert result.success, result.error
    assert result.status == "success"
    if tool_type is SensitivityAnalysisTool:
        assert result.metadata["base_value"] == 3
    elif tool_type is BreakEvenAnalysisTool:
        assert result.metadata["breakeven_value"] == pytest.approx(4)
    else:
        assert result.metadata["percentiles"]["driver"]["mean"] == pytest.approx(3)
    failed = await tool._execute(df_name="absent", **arguments)
    assert not failed.success and failed.status == "error"
