"""FEAT-950 TASK-5972: the inline A2UI path never lets the agent author ``interactions``."""

from __future__ import annotations

from typing import Any

import pytest

from parrot.models.outputs import OutputMode
from parrot.outputs.a2ui.catalog._model import clear_model_cache, component_model
from parrot.outputs.a2ui.catalog.parrot import _interactions
from parrot.outputs.a2ui.inline.prompt import build_component_prompt

from .test_finalize_persist_turn import _PandasClient, _pandas


class _Capture(_PandasClient):
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def ask(self, prompt: str, **kwargs: Any):  # type: ignore[override]
        self.calls.append(kwargs)
        return await super().ask(prompt, **kwargs)


@pytest.fixture(autouse=True)
def _fresh_cache():
    clear_model_cache()
    yield
    clear_model_cache()


_GATES = [frozenset(), frozenset({"cross-filter", "overlays", "drill"})]


@pytest.mark.parametrize(
    "component, enabled", [(c, g) for c in ("Chart", "DataTable", "KPICard", "Map") for g in _GATES]
)
def test_component_model_excludes_interactions(component, enabled, monkeypatch):
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", enabled)
    model = component_model(component, exclude=("interactions",))
    assert "interactions" not in model.model_fields


def test_cache_distinguishes_exclude_and_gate(monkeypatch):
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    with_i = component_model("Chart")
    without = component_model("Chart", exclude=("interactions",))
    assert with_i is not without
    assert "interactions" in with_i.model_fields
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())
    assert "interactions" not in component_model("Chart").model_fields


def test_prompt_forbids_interactions():
    assert "Never emit `interactions`" in build_component_prompt("Chart")


@pytest.mark.parametrize("enabled", [frozenset(), frozenset({"cross-filter"})])
async def test_pandas_ask_forces_a_model_without_interactions(enabled, monkeypatch):
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", enabled)
    agent = _pandas()
    client = _Capture()
    agent._llm = client  # type: ignore[assignment]
    await agent.ask(
        "grafica", user_id="u", session_id="s", return_structured=True,
        output_mode=OutputMode.A2UI, a2ui_component="Chart",
    )
    assert client.calls, "the stub client was never reached"
    config = client.calls[0].get("structured_output")
    assert config is not None
    assert "interactions" not in config.output_type.model_fields
