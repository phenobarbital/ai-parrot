"""Behavioral regression tests for dataset binding and statistical inference."""

from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from parrot.tools.abstract import ToolResult
from parrot_tools.regression_analysis import RegressionAnalysisTool
from parrot_tools.statistical_tests import StatisticalTestsTool


@pytest.fixture
def stores() -> pd.DataFrame:
    """Independent numeric predictors with a known sales equation."""
    rng = np.random.default_rng(42)
    visits = rng.uniform(1, 20, 100)
    size = rng.uniform(10, 50, 100)
    return pd.DataFrame({"visits": visits, "size": size, "sales": 5 + 1.5 * visits + 2 * size})


def _arguments(tool: Any, name: str = "df1") -> dict[str, Any]:
    """Construct a valid call for either tool against the shared fixture."""
    if isinstance(tool, RegressionAnalysisTool):
        return {"df_name": name, "target": "sales", "predictors": ["visits", "size"]}
    return {"df_name": name, "target_column": "sales", "test_type": "normality"}


def _assert_error(result: ToolResult, text: str) -> None:
    """The public result must carry both failure signals and an actionable reason."""
    assert result.status == "error", result
    assert result.success is False
    assert text.casefold() in result.error.casefold()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_type", [RegressionAnalysisTool, StatisticalTestsTool])
@pytest.mark.parametrize("binding", ["frames", "provider", "parent"])
async def test_dataset_binding_and_aliases(stores: pd.DataFrame, tool_type: type, binding: str) -> None:
    """Direct injection, live context and legacy parent bindings all accept aliases."""
    frames = {"Stores": stores}
    aliases = {"Stores": "df1"}
    tool = tool_type()
    if binding == "frames":
        tool = tool_type(dataframes=frames, alias_map=aliases)
    elif binding == "provider":
        tool = tool_type(context_provider=lambda: (frames, aliases))
    else:
        tool.set_parent_agent(SimpleNamespace(dataframes=frames))
    for name in ["Stores", "stores", "df1", "DF1"]:
        result = await tool.execute(**_arguments(tool, name))
        assert result.success, result.error
        assert result.status == "success"


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_type", [RegressionAnalysisTool, StatisticalTestsTool])
async def test_provider_is_authoritative_even_when_empty(stores: pd.DataFrame, tool_type: type) -> None:
    """A session missing a frame never falls back to another catalog's data."""
    tool = tool_type(dataframes={"private": stores}, context_provider=lambda: ({}, {}))
    result = await tool.execute(**_arguments(tool, "private"))
    _assert_error(result, "not found")
    assert "Available datasets: []" in result.error


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_type", [RegressionAnalysisTool, StatisticalTestsTool])
async def test_missing_dataset_is_public_error(tool_type: type) -> None:
    """An unbound registry tool exposes an error status instead of a success envelope."""
    tool = tool_type()
    _assert_error(await tool.execute(**_arguments(tool)), "not found")


@pytest.mark.asyncio
@pytest.mark.parametrize("prediction", [{}, {"visits": 12}, {"visits": 12, "size": 30, "typo": 1}])
async def test_prediction_requires_exact_predictors(stores: pd.DataFrame, prediction: dict[str, float]) -> None:
    """Missing covariates cannot become zero, and unknown keys cannot hide misspellings."""
    tool = RegressionAnalysisTool(dataframes={"stores": stores})
    _assert_error(await tool.execute(**_arguments(tool), predict_at=prediction), "predict_at")


@pytest.mark.asyncio
async def test_complete_prediction_and_coefficient_intervals(stores: pd.DataFrame) -> None:
    """A complete covariate vector reproduces the known equation."""
    tool = RegressionAnalysisTool(dataframes={"stores": stores})
    result = await tool.execute(**_arguments(tool), predict_at={"visits": 12, "size": 30})
    assert result.success, result.error
    assert result.metadata["prediction"]["value"] == pytest.approx(83)
    assert result.metadata["coefficients"] == pytest.approx({"intercept": 5, "visits": 1.5, "size": 2})
    assert "95% prediction interval" in result.result
    assert "baseline" in result.result and "not causal" in result.result
    assert result.metadata["coefficient_confidence_intervals"]["visits"] == pytest.approx([1.5, 1.5])


@pytest.mark.asyncio
@pytest.mark.parametrize("model_type", ["linear", "polynomial", "log"])
async def test_categorical_predictions_share_training_design(model_type: str) -> None:
    """Categorical effects stay additive; only numeric features are squared or logged."""
    x = np.tile(np.arange(1, 11, dtype=float), 2)
    region = ["north"] * 10 + ["south"] * 10
    transform = {"linear": lambda v: v, "polynomial": lambda v: v + v**2, "log": np.log}[model_type]
    y = 10 + 2 * transform(x) + np.array([0] * 10 + [7] * 10)
    frame = pd.DataFrame({"visits": x, "region": region, "sales": y})
    before = frame.copy(deep=True)
    tool = RegressionAnalysisTool(dataframes={"stores": frame})
    for label, offset in [("north", 0), ("south", 7)]:
        result = await tool.execute(
            df_name="df1",
            target="sales",
            predictors=["visits", "region"],
            model_type=model_type,
            predict_at={"visits": 3, "region": label},
        )
        assert result.success, result.error
        assert result.metadata["prediction"]["value"] == pytest.approx(10 + 2 * transform(3) + offset)
        assert result.metadata["categorical_encoding"]["region"]["reference"] == "north"
        assert result.metadata["coefficients"]["region[south]"] == pytest.approx(7)
    pd.testing.assert_frame_equal(before, frame)
    invalid = await tool.execute(
        df_name="df1",
        target="sales",
        predictors=["visits", "region"],
        predict_at={"visits": 3, "region": "west"},
    )
    _assert_error(invalid, "Unknown category")


@pytest.mark.asyncio
async def test_explicit_numeric_categories_and_unused_levels() -> None:
    """Only observed categorical levels create columns; numeric codes can be categorical."""
    frame = pd.DataFrame(
        {
            "code": pd.Categorical([1, 1, 1, 2, 2, 2], categories=[1, 2, 3]),
            "sales": [10, 11, 12, 20, 21, 22],
        }
    )
    tool = RegressionAnalysisTool(dataframes={"stores": frame})
    result = await tool.execute(
        df_name="df1",
        target="sales",
        predictors=["code"],
        categorical_predictors=["code"],
        predict_at={"code": 2},
    )
    assert result.success, result.error
    assert result.metadata["prediction"]["value"] == pytest.approx(21)
    assert result.metadata["categorical_encoding"]["code"]["levels"] == [1, 2]


@pytest.mark.asyncio
async def test_prediction_interval_matches_independent_ols_oracle(stores: pd.DataFrame) -> None:
    """Noisy data exercise interval width, rather than only testing exact-fit coefficients."""
    stores = stores.copy()
    stores["sales"] += np.random.default_rng(7).normal(0, 3, len(stores))
    tool = RegressionAnalysisTool(dataframes={"stores": stores})
    result = await tool.execute(**_arguments(tool), predict_at={"visits": 12, "size": 30})
    assert result.success, result.error
    design = np.column_stack([np.ones(len(stores)), stores[["visits", "size"]]])
    beta = np.linalg.solve(design.T @ design, design.T @ stores.sales)
    mse = np.sum((stores.sales - design @ beta) ** 2) / (len(stores) - 3)
    new = np.array([1, 12, 30])
    margin = stats.t.ppf(0.975, 97) * np.sqrt(mse * (1 + new @ np.linalg.inv(design.T @ design) @ new))
    assert result.metadata["prediction"]["prediction_interval"] == pytest.approx(
        [new @ beta - margin, new @ beta + margin]
    )


@pytest.mark.asyncio
async def test_confounder_controls_recover_seeded_visit_association() -> None:
    """Omitting size/baseline inflates visits; explicit controls recover the seeded coefficient."""
    rng = np.random.default_rng(19)
    size = rng.normal(100, 20, 1000)
    baseline = 3 * size + rng.normal(0, 30, 1000)
    visits = size / 5 + baseline / 10 + rng.normal(0, 5, 1000)
    sales = 1.5 * visits + 2 * size + 0.8 * baseline + rng.normal(0, 2, 1000)
    tool = RegressionAnalysisTool(
        dataframes={"stores": pd.DataFrame(dict(size=size, baseline=baseline, visits=visits, sales=sales))}
    )
    uncontrolled = await tool.execute(df_name="df1", target="sales", predictors=["visits"])
    controlled = await tool.execute(df_name="df1", target="sales", predictors=["visits", "size", "baseline"])
    assert uncontrolled.metadata["coefficients"]["visits"] > 5
    assert controlled.metadata["coefficients"]["visits"] == pytest.approx(1.5, abs=0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["collinear", "underdetermined", "infinite", "log_zero", "target_predictor", "empty"])
async def test_invalid_regression_designs_are_errors(stores: pd.DataFrame, case: str) -> None:
    """Invalid designs cannot publish fabricated standard errors or predictions."""
    frame = stores.copy()
    kwargs: dict[str, Any] = {}
    predictors = ["visits", "size"]
    if case == "collinear":
        frame["size"] = frame["visits"] * 2
    elif case == "underdetermined":
        frame = frame.iloc[:3]
    elif case == "infinite":
        frame.loc[0, "visits"] = np.inf
    elif case == "log_zero":
        frame.loc[0, "visits"] = 0
        kwargs["model_type"] = "log"
    elif case == "target_predictor":
        predictors = ["sales"]
    else:
        predictors = []
    result = await RegressionAnalysisTool(dataframes={"stores": frame}).execute(
        df_name="df1",
        target="sales",
        predictors=predictors,
        **kwargs,
    )
    _assert_error(result, "")


@pytest.fixture
def grouped() -> pd.DataFrame:
    """Three groups, with sample values chosen to make ordering observable."""
    return pd.DataFrame(
        {
            "visit_type": ["Audit"] * 4 + ["VHI Blitz"] * 4 + ["Control"] * 4,
            "sales": [1, 2, 3, 5, 6, 8, 9, 10, 20, 23, 24, 28],
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("test_type", ["ttest", "mann_whitney"])
async def test_two_sample_tests_require_explicit_pair(grouped: pd.DataFrame, test_type: str) -> None:
    """Three groups must never silently become the first two."""
    tool = StatisticalTestsTool(dataframes={"stores": grouped})
    kwargs = dict(df_name="df1", target_column="sales", group_column="visit_type", test_type=test_type)
    _assert_error(await tool.execute(**kwargs), "exactly 2 groups")
    result = await tool.execute(**kwargs, groups=["Control", "Audit"], alternative="greater")
    assert result.success, result.error
    oracle = stats.ttest_ind if test_type == "ttest" else stats.mannwhitneyu
    expected = oracle([20, 23, 24, 28], [1, 2, 3, 5], alternative="greater")
    assert result.metadata["groups"] == ["Control", "Audit"]
    assert result.metadata["p_value"] == pytest.approx(expected.pvalue)


@pytest.mark.asyncio
@pytest.mark.parametrize("groups", [["missing", "Audit"], ["Audit", "Audit"], []])
async def test_invalid_selected_groups_are_errors(grouped: pd.DataFrame, groups: list[str]) -> None:
    """A missing or empty group cannot shift labels onto another group's samples."""
    result = await StatisticalTestsTool(dataframes={"stores": grouped}).execute(
        df_name="df1",
        test_type="ttest",
        target_column="sales",
        group_column="visit_type",
        groups=groups,
    )
    _assert_error(result, "")


def _contingency_frame(counts: list[list[int]]) -> pd.DataFrame:
    """Expand a fixed observed frequency table into categorical observations."""
    return pd.DataFrame(
        [
            (str(row), str(col))
            for row, values in enumerate(counts)
            for col, count in enumerate(values)
            for _ in range(count)
        ],
        columns=["answer", "account"],
    )


@pytest.mark.asyncio
async def test_chi_square_reports_expected_counts_and_corrects_family() -> None:
    """A nominally significant result becomes non-significant across 18 questions."""
    counts = [[32, 18], [18, 32]]
    tool = StatisticalTestsTool(dataframes={"survey": _contingency_frame(counts)})
    kwargs = dict(df_name="df1", test_type="chi_square", target_column="answer", group_column="account")
    single = await tool.execute(**kwargs)
    corrected = await tool.execute(**kwargs, number_of_tests=18)
    expected = stats.chi2_contingency(counts)
    assert single.metadata["p_value"] == pytest.approx(expected.pvalue)
    assert single.metadata["significant"] is True
    assert corrected.metadata["adjusted_p_value"] == pytest.approx(min(expected.pvalue * 18, 1))
    assert corrected.metadata["correction"] == "bonferroni"
    assert corrected.metadata["minimum_expected_frequency"] == 25
    assert corrected.metadata["inference_valid"] is True
    assert corrected.metadata["significant"] is False
    assert "no multiple-comparison correction" in single.result
    assert "Bonferroni" in corrected.result


@pytest.mark.asyncio
@pytest.mark.parametrize("counts", [[[3, 0], [0, 3]], [[5, 0, 0], [0, 3, 1]]])
async def test_sparse_chi_square_withholds_significance(counts: list[list[int]]) -> None:
    """Small expected counts produce diagnostics, never an unqualified significant result."""
    result = await StatisticalTestsTool(dataframes={"survey": _contingency_frame(counts)}).execute(
        df_name="df1",
        test_type="chi_square",
        target_column="answer",
        group_column="account",
    )
    assert result.success, result.error
    assert result.metadata["minimum_expected_frequency"] < 5
    assert result.metadata["inference_valid"] is False
    assert result.metadata["significant"] is None
    assert "No significance conclusion" in result.result


@pytest.mark.asyncio
@pytest.mark.parametrize("test_type", ["ttest", "anova", "mann_whitney", "kruskal_wallis", "normality"])
async def test_bonferroni_applies_to_every_test(grouped: pd.DataFrame, test_type: str) -> None:
    """The declared family size governs all test decisions consistently."""
    result = await StatisticalTestsTool(dataframes={"stores": grouped}).execute(
        df_name="df1",
        test_type=test_type,
        target_column="sales",
        group_column="visit_type",
        groups=["Audit", "VHI Blitz"],
        number_of_tests=18,
    )
    assert result.success, result.error
    adjusted = min(18 * result.metadata["p_value"], 1)
    assert result.metadata["adjusted_p_value"] == pytest.approx(adjusted)
    assert result.metadata["significant"] == (adjusted < 0.05)


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs", [{"alpha": 0}, {"alpha": 1}, {"number_of_tests": 0}, {"number_of_tests": 1.5}])
async def test_invalid_inference_parameters_are_public_errors(grouped: pd.DataFrame, kwargs: dict[str, Any]) -> None:
    """Invalid inference settings cannot escape as successful tool results."""
    result = await StatisticalTestsTool(dataframes={"stores": grouped}).execute(
        df_name="df1",
        test_type="normality",
        target_column="sales",
        **kwargs,
    )
    _assert_error(result, "")
