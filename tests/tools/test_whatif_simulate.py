"""Unit tests for TASK-455: simulate tool method with DatasetManager integration."""
import pytest
import pandas as pd
from unittest.mock import AsyncMock, MagicMock
from parrot_tools.whatif_toolkit import WhatIfToolkit
from parrot_tools.whatif import WhatIfAction, WhatIfObjective


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        'Project': ['IT Vision', 'Walmart', 'Symbits', 'Belkin', 'Flex'],
        'Revenue': [500000, 800000, 300000, 400000, 350000],
        'Expenses': [400000, 600000, 250000, 350000, 300000],
        'kiosks': [50, 80, 30, 40, 35],
    })


def _mock_dm():
    dm = MagicMock()
    dm.add_dataframe = AsyncMock(return_value="registered")
    return dm


async def _ready_scenario(sample_df, with_action=True, objectives=None, **toolkit_kwargs):
    """Create a "remove Belkin" scenario through the public API; return the toolkit and its state."""
    toolkit = WhatIfToolkit(**toolkit_kwargs)
    toolkit._parent_agent = type('Agent', (), {'dataframes': {'test': sample_df}})()
    if "dataset_manager" in toolkit_kwargs:
        toolkit._dm.get_dataframe = AsyncMock(return_value={'dataframe': sample_df})
    created = await toolkit.describe_scenario(
        df_name="test", scenario_description="test scenario", output_format="structured"
    )
    state = toolkit._scenarios[created["scenario_id"]]
    if with_action:
        await toolkit.add_actions(
            scenario_id=state.id,
            actions=[WhatIfAction(type="exclude_values", target="Project",
                                   parameters={"column": "Project", "values": ["Belkin"]})],
        )
    if objectives:
        await toolkit.set_constraints(scenario_id=state.id, objectives=objectives)
    return toolkit, state


class TestSimulate:
    @pytest.mark.asyncio
    async def test_simulate_returns_comparison(self, sample_df):
        toolkit, state = await _ready_scenario(sample_df, dataset_manager=_mock_dm())
        result = await toolkit.simulate(scenario_id=state.id)
        assert "Revenue" in result

    @pytest.mark.asyncio
    async def test_registers_result_in_dm(self, sample_df):
        toolkit, state = await _ready_scenario(sample_df, dataset_manager=_mock_dm())
        await toolkit.simulate(scenario_id=state.id)
        toolkit._dm.add_dataframe.assert_called_once()

    @pytest.mark.asyncio
    async def test_scenario_is_solved_after_simulate(self, sample_df):
        toolkit, state = await _ready_scenario(sample_df, dataset_manager=_mock_dm())
        assert not state.is_solved
        await toolkit.simulate(scenario_id=state.id)
        assert state.is_solved

    @pytest.mark.asyncio
    async def test_error_when_no_actions(self, sample_df):
        toolkit, state = await _ready_scenario(sample_df, with_action=False)
        with pytest.raises(ValueError, match="no actions"):
            await toolkit.simulate(scenario_id=state.id)

    @pytest.mark.asyncio
    async def test_scenario_not_found(self):
        toolkit = WhatIfToolkit()
        with pytest.raises(ValueError, match="not found"):
            await toolkit.simulate(scenario_id="nonexistent")

    @pytest.mark.asyncio
    async def test_without_dm_skips_registration(self, sample_df):
        toolkit, state = await _ready_scenario(sample_df)  # no DM
        result = await toolkit.simulate(scenario_id=state.id)
        assert "Revenue" in result

    @pytest.mark.asyncio
    async def test_simulate_with_objectives(self, sample_df):
        toolkit, state = await _ready_scenario(
            sample_df,
            objectives=[WhatIfObjective(type="maximize", metric="Revenue")],
            dataset_manager=_mock_dm(),
        )
        await toolkit.simulate(scenario_id=state.id)
        assert state.is_solved

    @pytest.mark.asyncio
    async def test_result_dataframe_name(self, sample_df):
        """Result names carry the scenario, the revision and the run, so a rerun never overwrites."""
        toolkit, state = await _ready_scenario(sample_df, dataset_manager=_mock_dm())
        await toolkit.simulate(scenario_id=state.id)
        call_args = toolkit._dm.add_dataframe.call_args
        run = state.runs[-1]
        assert f"whatif_{state.id}_r{run.revision}_{run.run_id}_result" in str(call_args)

    @pytest.mark.asyncio
    async def test_pandas_tool_synced(self, sample_df):
        pandas_tool = MagicMock()
        toolkit, state = await _ready_scenario(sample_df, dataset_manager=_mock_dm(), pandas_tool=pandas_tool)
        await toolkit.simulate(scenario_id=state.id)
        pandas_tool.sync_from_manager.assert_called_once()
