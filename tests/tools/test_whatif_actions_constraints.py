"""Unit tests for TASK-454: add_actions and set_constraints tool methods."""
import pytest
import pytest_asyncio
import pandas as pd
from parrot_tools.whatif_toolkit import WhatIfToolkit
from parrot_tools.whatif import WhatIfAction, WhatIfObjective, WhatIfConstraint, DerivedMetric


@pytest.fixture
def sample_df():
    return pd.DataFrame({
        'Project': ['A', 'B', 'C', 'D'],
        'Region': ['North', 'South', 'North', 'South'],
        'Revenue': [100000, 200000, 150000, 180000],
        'Expenses': [80000, 150000, 120000, 140000],
        'kiosks': [50, 80, 60, 70],
    })


async def _scenario(sample_df, derived_metrics=None):
    """Create a scenario through the public API; return the toolkit and its state."""
    toolkit = WhatIfToolkit()
    toolkit._parent_agent = type('Agent', (), {'dataframes': {'test': sample_df}})()
    created = await toolkit.describe_scenario(
        df_name="test", scenario_description="test",
        derived_metrics=derived_metrics or [], output_format="structured",
    )
    return toolkit, toolkit._scenarios[created["scenario_id"]]


@pytest_asyncio.fixture
async def scenario(sample_df):
    return await _scenario(sample_df)


@pytest_asyncio.fixture
async def scenario_with_derived(sample_df):
    return await _scenario(sample_df, [DerivedMetric(name="ebitda", formula="Revenue - Expenses")])


class TestAddActions:
    @pytest.mark.asyncio
    async def test_add_valid_action(self, scenario):
        toolkit, state = scenario
        result = await toolkit.add_actions(
            scenario_id=state.id,
            actions=[WhatIfAction(type="exclude_values", target="Project",
                                   parameters={"column": "Project", "values": ["A"]})]
        )
        assert len(state.actions) == 1
        assert "1 action(s) added" in result

    @pytest.mark.asyncio
    async def test_invalid_column_reported(self, scenario):
        toolkit, state = scenario
        with pytest.raises(ValueError, match="not found"):
            await toolkit.add_actions(
                scenario_id=state.id,
                actions=[WhatIfAction(type="exclude_values", target="BadColumn",
                                       parameters={"column": "BadColumn", "values": ["X"]})]
            )
        assert len(state.actions) == 0

    @pytest.mark.asyncio
    async def test_invalid_scenario_id(self, scenario):
        toolkit, _ = scenario
        with pytest.raises(ValueError, match="not found"):
            await toolkit.add_actions(scenario_id="bad_id", actions=[])

    @pytest.mark.asyncio
    async def test_invalid_action_rejects_the_whole_batch(self, scenario):
        """Batches are atomic: the valid action is not kept next to a rejected one."""
        toolkit, state = scenario
        with pytest.raises(ValueError, match=r"1 action\(s\) invalid; nothing was added"):
            await toolkit.add_actions(
                scenario_id=state.id,
                actions=[
                    WhatIfAction(type="exclude_values", target="Project",
                                 parameters={"column": "Project", "values": ["A"]}),
                    WhatIfAction(type="exclude_values", target="NonExist",
                                 parameters={"column": "NonExist", "values": ["X"]}),
                ]
            )
        assert state.actions == []
        assert state.definition_revision == 1

    @pytest.mark.asyncio
    async def test_adjust_metric_valid(self, scenario):
        toolkit, state = scenario
        result = await toolkit.add_actions(
            scenario_id=state.id,
            actions=[WhatIfAction(type="adjust_metric", target="Revenue",
                                   parameters={"min_pct": 10, "max_pct": 30})]
        )
        assert len(state.actions) == 1

    @pytest.mark.asyncio
    async def test_adjust_metric_non_numeric(self, scenario):
        toolkit, state = scenario
        with pytest.raises(ValueError, match="not numeric"):
            await toolkit.add_actions(
                scenario_id=state.id,
                actions=[WhatIfAction(type="adjust_metric", target="Project",
                                       parameters={})]
            )
        assert state.actions == []

    @pytest.mark.asyncio
    async def test_scenario_becomes_ready(self, scenario):
        toolkit, state = scenario
        assert not state.is_ready
        await toolkit.add_actions(
            scenario_id=state.id,
            actions=[WhatIfAction(type="exclude_values", target="Project",
                                   parameters={"column": "Project", "values": ["A"]})]
        )
        assert state.is_ready


class TestSetConstraints:
    @pytest.mark.asyncio
    async def test_set_valid_objective(self, scenario):
        toolkit, state = scenario
        result = await toolkit.set_constraints(
            scenario_id=state.id,
            objectives=[WhatIfObjective(type="maximize", metric="Revenue")]
        )
        assert len(state.objectives) == 1

    @pytest.mark.asyncio
    async def test_invalid_metric_name(self, scenario):
        toolkit, state = scenario
        with pytest.raises(ValueError, match="nonexistent"):
            await toolkit.set_constraints(
                scenario_id=state.id,
                constraints=[WhatIfConstraint(type="max_change", metric="nonexistent", value=5.0)]
            )
        assert state.constraints == []

    @pytest.mark.asyncio
    async def test_derived_metric_valid(self, scenario_with_derived):
        toolkit, state = scenario_with_derived
        result = await toolkit.set_constraints(
            scenario_id=state.id,
            objectives=[WhatIfObjective(type="maximize", metric="ebitda")]
        )
        assert len(state.objectives) == 1

    @pytest.mark.asyncio
    async def test_invalid_scenario_id(self, scenario):
        toolkit, _ = scenario
        with pytest.raises(ValueError, match="not found"):
            await toolkit.set_constraints(scenario_id="bad_id")

    @pytest.mark.asyncio
    async def test_optional_params(self, scenario):
        toolkit, state = scenario
        result = await toolkit.set_constraints(scenario_id=state.id)
        assert "Objectives: 0" in result
        assert "Constraints: 0" in result
