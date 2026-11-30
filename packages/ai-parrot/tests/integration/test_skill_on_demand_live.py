"""Opt-in provider checks for the real probe agent; excluded from offline contract."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.live

_PROBE_PATH = Path(__file__).resolve().parents[4] / "examples/skills/probe_agent.py"


def _load_probe_module() -> object:
    """Load the tracked probe by path without importing provider clients eagerly."""
    spec = importlib.util.spec_from_file_location("feat910_live_probe_agent", _PROBE_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load probe module at {_PROBE_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _unused_embedding(_text: str) -> list[float]:
    """Avoid loading embedding weights in tool-driven live checks with routing off."""
    return [1.0]


async def _configure_probe(module: object, tmp_path: Path, **overrides: object) -> object:
    """Build and configure one isolated live probe."""
    agent = module.build_probe_agent(
        tmp_path,
        skill_registry_inject_context=False,
        skill_embedding_model=_unused_embedding,
        injection_detection=False,
        **overrides,
    )
    await agent.configure()
    await agent._configure_skill_registry()
    return agent


async def _cleanup_probe(agent: object) -> None:
    """Release registry and provider resources created by a live probe."""
    await agent._cleanup_skill_registry()
    await agent.cleanup()


async def _ask_anthropic_trigger(agent: object, question: str) -> object:
    """Resolve one trigger and call the probe's configured client with its rendered segments."""
    model_question, routed_context = await agent._skill_turn_for(question)
    assert routed_context == ""
    system_prompt = await agent.create_system_prompt(tools_enabled=False)
    async with agent.get_client() as client:
        return await agent.execute_llm_call(
            client,
            "ask",
            prompt=model_question,
            system_prompt=system_prompt,
            temperature=0.0,
            history=[],
            use_tools=False,
            max_tokens=80,
        )


@pytest.mark.asyncio
async def test_related_question_loads_skill(tmp_path: Path) -> None:
    """Gemini requests load_skill and returns the selected skill marker."""
    if not os.environ.get("GOOGLE_API_KEY"):
        pytest.skip("GOOGLE_API_KEY is required")

    module = _load_probe_module()
    agent = await _configure_probe(module, tmp_path)
    try:
        response = await agent.ask(
            "Resume este documento en sus ideas principales: el proyecto redujo costes y mejoró la calidad. "
            "Antes de responder, usa load_skill para cargar la habilidad relevante.",
            use_conversation_history=False,
            use_vector_context=False,
            max_iterations=3,
        )
    finally:
        await _cleanup_probe(agent)

    load_calls = [call for call in response.tool_calls if call.name == "load_skill"]
    assert load_calls
    assert {call.arguments["name"] for call in load_calls} == {"resumen"}
    assert module.MARK_RESUMEN in str(response.output)
    assert module.MARK_FACTURA not in str(response.output)


@pytest.mark.asyncio
async def test_unrelated_question_loads_nothing(tmp_path: Path) -> None:
    """An unrelated Gemini request does not load or emit probe skills."""
    if not os.environ.get("GOOGLE_API_KEY"):
        pytest.skip("GOOGLE_API_KEY is required")

    module = _load_probe_module()
    agent = await _configure_probe(module, tmp_path)
    try:
        response = await agent.ask(
            "Qué tiempo hará mañana? Responde únicamente que no tienes datos meteorológicos en tiempo real.",
            use_conversation_history=False,
            use_vector_context=False,
            max_iterations=2,
        )
    finally:
        await _cleanup_probe(agent)

    assert not [call for call in response.tool_calls if call.name == "load_skill"]
    assert module.MARK_RESUMEN not in str(response.output)
    assert module.MARK_FACTURA not in str(response.output)


@pytest.mark.asyncio
async def test_anthropic_repeat_trigger_reads_cache(tmp_path: Path) -> None:
    """A repeated cache-eligible trigger produces a positive cache read."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY is required")

    module = _load_probe_module()
    stable_identity = " ".join(
        [
            "Follow the supplied skill instructions exactly, preserve stated facts, and answer concisely."
            for _ in range(220)
        ]
    )
    agent = await _configure_probe(
        module,
        tmp_path,
        llm="anthropic:claude-haiku-4-5-20251001",
        instructions=stable_identity,
        prompt_caching=True,
        skill_trigger_cacheable=True,
        use_tools=False,
    )
    question = "/resumen Resume en una frase: el proyecto redujo costes y mejoró la calidad."
    try:
        first = await _ask_anthropic_trigger(agent, question)
        second = await _ask_anthropic_trigger(agent, question)
    finally:
        await _cleanup_probe(agent)

    assert first.usage.cache_creation_tokens > 0 or first.usage.cache_read_tokens > 0
    assert second.usage.cache_read_tokens > 0
