"""issue:8c0bd89928bc — every early return of `PandasAgent.ask` persists its turn.

`PandasAgent.ask` returns early, bypassing the formatter, for an infographic (A2UI or HTML lane), an interactive
artifact (A2UI or HTML lane) and an inline A2UI emit. Before FEAT-921 those five paths returned straight after the
OUTPUT guard, so the turn never reached AnswerMemory, conversation memory or the turn bus. These tests drive the real
`ask()` with a stub client and force each lane.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, Dict, Optional

import pytest

import parrot.bots.data as data_module
from parrot.bots.data import PandasAgent
from parrot.bots.guardrails.base import GuardrailStage
from parrot.bots.guardrails.builtin.secrets import SecretsGuardrail
from parrot.models.outputs import OutputMode

from .test_finalize_persist_turn import _pandas
from .test_pandasagent_output_guardrails import _TextSecretClient
from .test_turn_publish_after_save import SECRET

HTML = "<html><body>chart</body></html>"
A2UI_ENVELOPE: Dict[str, Any] = {"version": "v1.0", "createSurface": {"surfaceId": "s-1", "components": []}}


def _infographic(a2ui: Optional[dict]) -> SimpleNamespace:
    return SimpleNamespace(
        a2ui_envelope=a2ui,
        artifact_id="art-1",
        data_variables=[],
        enhanced=False,
        html_inline=HTML,
        html_url=None,
        template_name="tpl",
        theme="light",
    )


def _interactive(a2ui: Optional[dict]) -> SimpleNamespace:
    return SimpleNamespace(
        a2ui_envelope=a2ui,
        artifact_id="art-2",
        enhanced=False,
        html_inline=HTML,
        html_url=None,
        template_name="tpl",
        theme="light",
        libraries_used=[],
    )


def _force_lane(agent: PandasAgent, lane: str, monkeypatch: pytest.MonkeyPatch) -> Dict[str, Any]:
    """Make the tool-result extractors (or the inline emitter) pick ``lane``; return extra ask() kwargs."""
    agent._extract_last_infographic_result = lambda tool_calls: None  # type: ignore[method-assign]
    agent._extract_last_interactive_result = lambda tool_calls: None  # type: ignore[method-assign]
    if lane == "infographic-a2ui":
        agent._extract_last_infographic_result = lambda tool_calls: _infographic(A2UI_ENVELOPE)  # type: ignore[method-assign]
        return {"output_mode": OutputMode.A2UI}
    if lane == "infographic-html":
        agent._extract_last_infographic_result = lambda tool_calls: _infographic(None)  # type: ignore[method-assign]
        return {}
    if lane == "interactive-a2ui":
        agent._extract_last_interactive_result = lambda tool_calls: _interactive(A2UI_ENVELOPE)  # type: ignore[method-assign]
        return {}
    if lane == "interactive-html":
        agent._extract_last_interactive_result = lambda tool_calls: _interactive(None)  # type: ignore[method-assign]
        return {}
    assert lane == "inline-a2ui"

    def _emit(response: Any, component: str, frame: Any = None) -> SimpleNamespace:
        response.a2ui_envelope = A2UI_ENVELOPE
        return SimpleNamespace(status="emitted", reason=None)

    monkeypatch.setattr(data_module, "emit_inline_component", _emit)
    return {"output_mode": OutputMode.A2UI, "a2ui_component": "Card"}


LANES = ["infographic-a2ui", "infographic-html", "interactive-a2ui", "interactive-html", "inline-a2ui"]


@pytest.mark.parametrize("lane", LANES)
async def test_early_return_persists_the_turn(lane: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """One conversation turn, one bus event and one AnswerMemory record; the text is the answer, never the HTML."""
    agent = _pandas()
    extra = _force_lane(agent, lane, monkeypatch)
    response = await agent.ask("hola", user_id="u", session_id="s", return_structured=False, **extra)

    if lane.endswith("-html"):
        assert response.output == HTML  # the lane really returned early with its artifact
    history = await agent.conversation_memory.get_history("u", "s", chatbot_id=agent.memory_key_id)
    assert [turn.assistant_response for turn in history.turns] == ["ok"]
    assert len(agent.turn_publisher.events) == 1
    assert agent.turn_publisher.events[0].turn["assistant_response"] == "ok"
    remembered = await agent.answer_memory.get(response.turn_id)
    assert remembered is not None and remembered["answer"] == "ok"


async def test_early_return_persists_the_guarded_text() -> None:
    """The stored early-return text carries the same OUTPUT verdict as the answer the caller gets."""
    agent = _pandas()
    agent._llm = _TextSecretClient()  # type: ignore[assignment]
    agent._guardrail_pipelines[GuardrailStage.OUTPUT].add(SecretsGuardrail())
    agent._extract_last_interactive_result = lambda tool_calls: _interactive(None)  # type: ignore[method-assign]
    response = await agent.ask("hola", user_id="u", session_id="s", return_structured=False)

    history = await agent.conversation_memory.get_history("u", "s", chatbot_id=agent.memory_key_id)
    stored = history.turns[0].assistant_response
    remembered = await agent.answer_memory.get(response.turn_id)
    for text in (stored, agent.turn_publisher.events[0].turn["assistant_response"], str(remembered["answer"])):
        assert SECRET not in text, text
        assert "REDACTED" in text, text
