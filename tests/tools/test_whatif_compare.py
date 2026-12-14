"""Unit tests for TASK-457: compare_scenarios tool + system prompt + integration helper."""
import pytest
import pandas as pd
from unittest.mock import AsyncMock, MagicMock
from parrot_tools.whatif_toolkit import (
    WhatIfToolkit,
    WHATIF_TOOLKIT_SYSTEM_PROMPT, integrate_whatif_toolkit,
)
from parrot_tools.whatif import WhatIfAction


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        'Project': ['A', 'B', 'C'],
        'Revenue': [100000, 200000, 150000],
        'Expenses': [80000, 150000, 120000],
    })


@pytest.fixture
def toolkit(sample_df):
    """Toolkit over a mocked catalog that serves and registers dataframes."""
    dm = MagicMock()
    dm.get_dataframe = AsyncMock(return_value={'dataframe': sample_df})
    dm.add_dataframe = AsyncMock(return_value="ok")
    return WhatIfToolkit(dataset_manager=dm)


async def _scenario_without(toolkit, project):
    """Create a scenario that removes one project; return its id."""
    created = await toolkit.describe_scenario(
        df_name="test", scenario_description=f"remove {project}", output_format="structured"
    )
    await toolkit.add_actions(
        scenario_id=created["scenario_id"],
        actions=[WhatIfAction(type="exclude_values", target="Project",
                               parameters={"column": "Project", "values": [project]})],
    )
    return created["scenario_id"]


class TestCompareScenarios:
    @pytest.mark.asyncio
    async def test_compare_two_solved_scenarios(self, toolkit):
        ids = [await _scenario_without(toolkit, project) for project in ("A", "B")]
        for scenario_id in ids:
            await toolkit.simulate(scenario_id=scenario_id)

        result = await toolkit.compare_scenarios(scenario_ids=ids)
        assert ids[0] in result
        assert ids[1] in result

    @pytest.mark.asyncio
    async def test_error_unsolved_scenario(self, toolkit):
        ids = [await _scenario_without(toolkit, project) for project in ("A", "B")]
        with pytest.raises(ValueError, match="not been simulated"):
            await toolkit.compare_scenarios(scenario_ids=ids)

    @pytest.mark.asyncio
    async def test_error_nonexistent_scenario(self):
        toolkit = WhatIfToolkit()
        with pytest.raises(ValueError, match="not found"):
            await toolkit.compare_scenarios(scenario_ids=["sc_1", "sc_2"])

    @pytest.mark.asyncio
    async def test_minimum_two_scenarios(self):
        toolkit = WhatIfToolkit()
        with pytest.raises(ValueError, match="At least 2"):
            await toolkit.compare_scenarios(scenario_ids=["sc_1"])


class TestSystemPrompt:
    def test_system_prompt_exists(self):
        assert "quick_impact" in WHATIF_TOOLKIT_SYSTEM_PROMPT
        assert "describe_scenario" in WHATIF_TOOLKIT_SYSTEM_PROMPT

    def test_system_prompt_has_decision_guide(self):
        assert "Decision Guide" in WHATIF_TOOLKIT_SYSTEM_PROMPT

    def test_system_prompt_mentions_all_tools(self):
        assert "add_actions" in WHATIF_TOOLKIT_SYSTEM_PROMPT
        assert "set_constraints" in WHATIF_TOOLKIT_SYSTEM_PROMPT
        assert "simulate" in WHATIF_TOOLKIT_SYSTEM_PROMPT
        assert "compare_scenarios" in WHATIF_TOOLKIT_SYSTEM_PROMPT


class TestIntegrateHelper:
    def test_integrate_function_exists(self):
        assert callable(integrate_whatif_toolkit)

    def test_integrate_creates_toolkit(self):
        agent = MagicMock()
        agent.dataset_manager = MagicMock()
        agent.pandas_tool = MagicMock()
        agent.tool_manager = MagicMock()
        agent.add_system_prompt = MagicMock()

        result = integrate_whatif_toolkit(agent)
        assert isinstance(result, WhatIfToolkit)
        assert agent.tool_manager.register.call_count == 10
        agent.add_system_prompt.assert_called_once()
