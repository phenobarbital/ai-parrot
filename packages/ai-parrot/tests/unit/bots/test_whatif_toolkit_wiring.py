"""WhatIf/PandasAgent session and compatibility wiring acceptance."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

import pandas as pd
import pytest

import parrot.bots.data as data_module
import parrot.tools.abstract as abstract_tool_module
from parrot.bots.data import PandasAgent
from parrot.observability.context import current_session_id
from parrot.tools.dataset_manager import DatasetManager
from parrot_tools.whatif import CuratedTransformRegistration, WhatIfTool
from parrot_tools.whatif_toolkit import (
    WhatIfToolkitError,
    integrate_whatif_toolkit,
)


def _empty_catalog() -> Mapping[str, CuratedTransformRegistration]:
    """Return an importable empty curated catalog for host-wiring tests."""
    return {}


def _other_empty_catalog() -> Mapping[str, CuratedTransformRegistration]:
    """Return a distinct importable catalog used to test reconfiguration."""
    return {}


def _allowed_transformers() -> frozenset[str]:
    """Return the trusted allowlist for the active test scope."""
    return frozenset({"payroll.adjust"})


class _RecordingPandasTool:
    """Minimal request-local REPL that records catalog publication syncs."""

    def __init__(self) -> None:
        self.syncs = 0

    def sync_from_manager(self) -> None:
        """Record one result publication."""
        self.syncs += 1


def _manager(payroll: float) -> DatasetManager:
    """Build an isolated catalog with the same logical dataset name."""
    manager = DatasetManager()
    manager.add_dataframe(
        name="staff",
        df=pd.DataFrame({"team": ["A"], "payroll": [payroll]}),
        is_active=True,
    )
    return manager


async def _quick_scale(agent: PandasAgent, manager: DatasetManager, repl: _RecordingPandasTool) -> dict[str, Any]:
    """Execute one generated-tool-equivalent call in a request-local catalog."""
    with agent.session_dataset_manager_scope(manager), agent.session_data_tool_scope(repl):
        return await agent._whatif_toolkit.quick_impact(
            df_name="staff",
            action_description="increase payroll by ten percent",
            action_type="adjust_metric",
            target="payroll",
            parameters={"min_pct": 10, "max_pct": 10},
            output_format="structured",
        )


@pytest.mark.asyncio
async def test_ten_tools_session_providers_and_legacy_parity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify single registration, active catalogs/REPLs and equivalent legacy numeric results."""
    monkeypatch.setattr(data_module, "STATIC_DIR", tmp_path)
    monkeypatch.setattr(abstract_tool_module, "STATIC_DIR", tmp_path)
    agent = PandasAgent(
        name="WhatIfWiring",
        df=pd.DataFrame({"team": ["own"], "payroll": [1.0]}),
        enable_scenarios=True,
        generate_eda=False,
    )
    toolkit = agent._whatif_toolkit
    expected_names = {
        "add_actions",
        "analyze_scenario",
        "clone_scenario",
        "compare_scenarios",
        "describe_scenario",
        "get_scenario",
        "list_transformers",
        "quick_impact",
        "set_constraints",
        "simulate",
    }
    registered = [tool for tool in agent.tool_manager.get_tools() if tool.name in expected_names]
    assert {tool.name for tool in registered} == expected_names
    assert len(registered) == 10
    for tool in registered:
        schema = tool.get_schema()
        rendered = str(schema)
        assert "transform_catalog_factory" not in rendered
        assert "allowed_transformers_provider" not in rendered

    first, second = _manager(100.0), _manager(250.0)
    first_repl, second_repl = _RecordingPandasTool(), _RecordingPandasTool()
    first_result = await _quick_scale(agent, first, first_repl)
    second_result = await _quick_scale(agent, second, second_repl)
    assert first_result["summary"]["metrics"]["payroll"]["value"] == pytest.approx(110.0)
    assert second_result["summary"]["metrics"]["payroll"]["value"] == pytest.approx(275.0)
    assert first_result["result_dataset"] in first.get_active_dataframes()
    assert first_result["result_dataset"] not in second.get_active_dataframes()
    assert second_result["result_dataset"] in second.get_active_dataframes()
    assert first_repl.syncs == second_repl.syncs == 1

    legacy = WhatIfTool()
    legacy.set_parent_agent(agent)
    with agent.session_dataset_manager_scope(first), agent.session_data_tool_scope(first_repl):
        legacy_result = await legacy._execute(
            scenario_description="increase payroll by ten percent",
            df_name="staff",
            possible_actions=[
                {
                    "type": "adjust_metric",
                    "target": "payroll",
                    "parameters": {"min_pct": 10, "max_pct": 10},
                }
            ],
            max_actions=1,
        )
    assert legacy_result.success
    assert legacy_result.result["comparison"]["metrics"]["payroll"]["value"] == pytest.approx(110.0)
    assert legacy_result.result["scenario_id"].startswith("sc_")
    await toolkit._close()


@pytest.mark.asyncio
async def test_legacy_tool_retains_nothing_beyond_the_toolkit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The shared legacy tool exposes only the current session's results, and none after a discard."""
    monkeypatch.setattr(data_module, "STATIC_DIR", tmp_path)
    monkeypatch.setattr(abstract_tool_module, "STATIC_DIR", tmp_path)
    agent = PandasAgent(
        name="WhatIfLegacyCache",
        df=pd.DataFrame({"team": ["own"], "payroll": [1.0]}),
        enable_scenarios=True,
        generate_eda=False,
    )
    legacy = WhatIfTool()
    assert legacy.scenarios_cache == {}
    legacy.set_parent_agent(agent)

    async def run_in_session(session: str, payroll: float) -> dict[str, Any]:
        """Run the legacy tool as one session and return what that session can see."""
        token = current_session_id.set(session)
        try:
            manager, repl = _manager(payroll), _RecordingPandasTool()
            with agent.session_dataset_manager_scope(manager), agent.session_data_tool_scope(repl):
                outcome = await legacy._execute(
                    scenario_description="increase payroll by ten percent",
                    df_name="staff",
                    possible_actions=[
                        {"type": "adjust_metric", "target": "payroll", "parameters": {"min_pct": 10, "max_pct": 10}}
                    ],
                    max_actions=1,
                )
            assert outcome.success, outcome.error
            visible = legacy.scenarios_cache
            assert list(visible) == [outcome.result["scenario_id"]]
            return visible
        finally:
            current_session_id.reset(token)

    first = await run_in_session("session-a", 100.0)
    second = await run_in_session("session-b", 250.0)
    assert not set(first) & set(second)
    assert next(iter(first.values())).result_df["payroll"].tolist() == pytest.approx([110.0])
    assert next(iter(second.values())).result_df["payroll"].tolist() == pytest.approx([275.0])

    await agent._whatif_toolkit.cleanup()
    for session in ("session-a", "session-b"):
        token = current_session_id.set(session)
        assert legacy.scenarios_cache == {}
        current_session_id.reset(token)
    await agent._whatif_toolkit._close()


@pytest.mark.asyncio
async def test_curated_host_reconfiguration_rules(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify empty-only reconfiguration, idempotency and default-deny enable_scenarios."""
    monkeypatch.setattr(data_module, "STATIC_DIR", tmp_path)
    monkeypatch.setattr(abstract_tool_module, "STATIC_DIR", tmp_path)
    agent = PandasAgent(
        name="WhatIfConfiguration",
        df=pd.DataFrame({"payroll": [100.0]}),
        enable_scenarios=True,
        generate_eda=False,
    )
    toolkit = agent._whatif_toolkit
    assert await toolkit.list_transformers() == []

    configured = integrate_whatif_toolkit(
        agent,
        transform_catalog_factory=_empty_catalog,
        allowed_transformers_provider=_allowed_transformers,
    )
    assert configured is toolkit
    assert integrate_whatif_toolkit(agent) is toolkit
    assert toolkit._catalog_factory is _empty_catalog
    assert toolkit._allowed_provider is _allowed_transformers

    described = await toolkit.describe_scenario(
        "df1",
        "configuration lock",
        output_format="structured",
    )
    assert described["status"] == "ok"
    with pytest.raises(WhatIfToolkitError, match="cannot change after scenarios exist"):
        integrate_whatif_toolkit(
            agent,
            transform_catalog_factory=_other_empty_catalog,
        )
    assert toolkit._catalog_factory is _empty_catalog
    assert toolkit._allowed_provider is _allowed_transformers
    await toolkit._close()
