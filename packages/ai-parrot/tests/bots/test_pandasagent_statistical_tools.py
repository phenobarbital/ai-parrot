"""Statistical tools use the current PandasAgent session without manual parent binding."""

import asyncio

import pandas as pd
import pytest

from parrot.bots.data import PandasAgent
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.regression_analysis import RegressionAnalysisTool
from parrot_tools.statistical_tests import StatisticalTestsTool


def _frame(slope: float) -> pd.DataFrame:
    """Generate a known sales relationship with enough observations for inference."""
    return pd.DataFrame({"visits": [1, 2, 3, 4, 5, 6], "sales": [slope * i for i in range(1, 7)]})


@pytest.mark.asyncio
@pytest.mark.parametrize("dataset_router", [False, True])
async def test_registered_tools_bind_to_current_session(dataset_router: bool) -> None:
    """Opt-in tools resolve df1 separately for two overlapping request scopes."""
    agent = PandasAgent(
        name="StatisticalToolsRegression",
        df={"own": _frame(1)},
        generate_eda=False,
        tools=["regression_analysis", "statistical_tests"],
        dataset_router=dataset_router,
    )
    regression = agent.tool_manager.get_tool("regression_analysis")
    statistical = agent.tool_manager.get_tool("statistical_tests")
    assert isinstance(regression, RegressionAnalysisTool)
    assert isinstance(statistical, StatisticalTestsTool)
    ready = [asyncio.Event(), asyncio.Event()]

    async def request(index: int, slope: float) -> None:
        manager = DatasetManager()
        manager.add_dataframe(f"session_{index}", _frame(slope), is_active=True)
        with agent.session_dataset_manager_scope(manager):
            ready[index].set()
            await ready[1 - index].wait()
            result = await regression.execute(df_name="df1", target="sales", predictors=["visits"])
            assert result.success, result.error
            assert result.metadata["coefficients"]["visits"] == pytest.approx(slope)
            missing = await statistical.execute(df_name="own", test_type="normality", target_column="sales")
            assert missing.status == "error"
            found = await statistical.execute(df_name="df1", test_type="normality", target_column="sales")
            assert found.success, found.error

    await asyncio.wait_for(asyncio.gather(request(0, 2), request(1, 8)), timeout=10)
    result = await regression.execute(df_name="df1", target="sales", predictors=["visits"])
    assert result.metadata["coefficients"]["visits"] == pytest.approx(1)
    assert regression.dataframes == {}
    assert statistical.dataframes == {}


def test_explicit_provider_is_preserved() -> None:
    """An explicitly supplied dataset provider remains authoritative."""
    frame = _frame(3)
    tool = RegressionAnalysisTool(context_provider=lambda: ({"explicit": frame}, {"explicit": "df1"}))
    PandasAgent(name="ExplicitStatisticalContext", df={"own": _frame(1)}, tools=[tool], generate_eda=False)
    pd.testing.assert_frame_equal(tool._get_dataframe("df1"), frame)


@pytest.mark.asyncio
async def test_registration_after_configure_and_on_session_clones(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use public registration and dispatch on clones after the real Pandas configure hook."""
    from unittest.mock import AsyncMock
    from parrot.bots.agent import BasicAgent
    from parrot_tools.correlationanalysis import CorrelationAnalysisTool
    from parrot_tools.sensitivity_analysis import SensitivityAnalysisTool
    from parrot_tools.montecarlo import MonteCarloSimulationTool
    from parrot_tools.breakeven import BreakEvenAnalysisTool

    monkeypatch.setattr(BasicAgent, "configure", AsyncMock())
    agent = PandasAgent(name="LateAnalysis", df={"stores": _frame(1)}, generate_eda=False)
    await agent.configure()
    agent.register_tools([StatisticalTestsTool()])
    late = agent.tool_manager.get_tool("statistical_tests")
    result = await late.execute(df_name="stores", test_type="normality", target_column="sales")
    assert result.success, result.error
    first, second = agent.tool_manager.clone(), agent.tool_manager.clone()
    # The clone must carry bindings for both instances and registry names loaded later.
    first.register_tool(CorrelationAnalysisTool())
    first.add_tool(SensitivityAnalysisTool())
    second.register_tools([MonteCarloSimulationTool(), BreakEvenAnalysisTool()])
    second.load_tool("correlation_analysis")
    shared = CorrelationAnalysisTool(context_provider=lambda: ({"explicit": _frame(8)}, {}))
    second.add_tool(shared, name="explicit_correlation")
    assert shared._get_dataframe("explicit").sales.iloc[0] == 8
    ready = [asyncio.Event(), asyncio.Event()]

    async def request(index: int, slope: float) -> None:
        dm = DatasetManager()
        dm.add_dataframe(f"session_{index}", _frame(slope), is_active=True)
        manager = [first, second][index]
        with agent.session_dataset_manager_scope(dm):
            ready[index].set()
            await ready[1 - index].wait()
            correlation = await manager.execute_tool(
                "correlation_analysis",
                {"dataframe": "df1", "key_column": "sales", "output_format": "json"},
                return_tool_result=True,
            )
            assert correlation.success, correlation.error
            assert correlation.result["pairwise_n"] == {"visits": 6}
            assert "stores" not in manager.get_tool("correlation_analysis").context_provider()[0]
            if index == 0:
                varied = await manager.get_tool("sensitivity_analysis").execute(
                    df_name="df1",
                    target_metric="sales",
                    variations={"sales": [-2, 2]},
                    variation_mode="absolute",
                )
                assert varied.metadata["base_value"] == pytest.approx(21 * slope)
            else:
                simulated = await manager.get_tool("montecarlo").execute(
                    df_name="df1",
                    target_metrics=["sales"],
                    n_simulations=100,
                    seed=7,
                    variables=[{"column": "sales", "distribution": "uniform", "params": {"min_pct": 0, "max_pct": 0}}],
                )
                assert simulated.success, simulated.error
                threshold = await manager.get_tool("breakeven").execute(
                    df_name="df1",
                    target_metric="sales",
                    target_value=200,
                    variable="sales",
                    variable_range=[0, 300],
                )
                assert threshold.metadata["current_value"] == pytest.approx(21 * slope)
                assert threshold.metadata["breakeven_value"] == pytest.approx(200)
            # Inherited instances also read the current session, not the manager that first registered them.
            missing = await manager.get_tool("statistical_tests").execute(
                df_name="stores",
                test_type="normality",
                target_column="sales",
            )
            assert not missing.success and missing.status == "error"

    await asyncio.wait_for(asyncio.gather(request(0, 2), request(1, 8)), timeout=10)
    assert first.get_tool("correlation_analysis")._get_dataframe("stores").sales.iloc[0] == 1
    assert "correlation_analysis" not in agent.tool_manager.list_tools()
