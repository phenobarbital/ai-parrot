"""Offline probe-agent contracts and request-path integration tests."""

from __future__ import annotations

from contextlib import asynccontextmanager
import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any, AsyncIterator

import numpy as np
import pytest

from parrot.bots.mixins.intent_router import IntentRouterMixin
from parrot.models.basic import CompletionUsage
from parrot.models.responses import AIMessage
from parrot.skills.parsers import parse_skill_file
from parrot.skills.tenancy import set_active_skill
from parrot.skills.tools import SkillFileToolkit


def _load_probe_module() -> ModuleType:
    """Load the tracked example by path; examples is not a Python package."""
    path = Path(__file__).resolve().parents[4] / "examples/skills/probe_agent.py"
    spec = importlib.util.spec_from_file_location("feat910_probe_agent", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load probe module at {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _RecordingClient:
    """Offline LLM client that records the exact prompts sent by the agent."""

    client_type = "stub"
    default_model = "offline-stub"
    model = "offline-stub"

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> "_RecordingClient":
        """Return the client for the bot's async context manager boundary."""
        return self

    async def __aexit__(self, *_args: object) -> None:
        """Close the no-op offline client."""

    async def ask(self, **kwargs: Any) -> AIMessage:
        """Record one non-streaming request and return a valid response."""
        self.calls.append(("ask", kwargs))
        prompt = kwargs["prompt"]
        return AIMessage(
            input=prompt,
            output="offline response",
            response="offline response",
            model=self.model,
            provider=self.client_type,
            usage=CompletionUsage(),
        )

    async def ask_stream(self, **kwargs: Any) -> AsyncIterator[str | AIMessage]:
        """Record one streaming request and emit deterministic text plus a sentinel."""
        self.calls.append(("ask_stream", kwargs))
        yield "offline stream"
        yield AIMessage(
            input=kwargs["prompt"],
            output="offline stream",
            response="offline stream",
            model=self.model,
            provider=self.client_type,
            usage=CompletionUsage(),
        )


class _DeterministicEmbedder:
    """Small local embedder with disjoint vectors for the probe scenarios."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_sentence_embedding_dimension(self) -> int:
        """Report the vector size so ``configure()`` needs no probe embedding."""
        return 2

    def encode(self, texts: list[str], **_kwargs: Any) -> np.ndarray:
        """Map known skill/query phrases to fixed unit vectors."""
        vectors = []
        for text in texts:
            self.calls.append(text)
            lowered = text.lower()
            if "tenant-b-only" in lowered:
                vectors.append([0.0, -1.0])
            elif "factura" in lowered:
                vectors.append([1.0, 0.0])
            elif "resumen" in lowered:
                vectors.append([0.0, 1.0])
            else:
                vectors.append([-1.0, -1.0])
        return np.asarray(vectors, dtype=np.float32)


def _system_text(value: Any) -> str:
    """Flatten a normal or cache-segmented system prompt for assertions."""
    if isinstance(value, str):
        return value
    return "".join(getattr(segment, "text", str(segment)) for segment in value)


def _last_call(client: _RecordingClient) -> dict[str, Any]:
    """Return the latest captured client request."""
    assert client.calls
    return client.calls[-1][1]


@asynccontextmanager
async def _configured_probe(
    tmp_path: Path, **overrides: Any
) -> AsyncIterator[tuple[ModuleType, Any, Any, _RecordingClient]]:
    """Build and configure the real probe with only local seams replaced."""
    module = _load_probe_module()
    embedder = overrides.pop("skill_embedding_model", _DeterministicEmbedder())
    agent = module.build_probe_agent(
        tmp_path,
        skill_embedding_model=embedder,
        injection_detection=False,
        **overrides,
    )
    client = _RecordingClient()
    agent._llm = client
    agent.client = client
    await agent._configure_skill_registry()
    try:
        yield module, agent, embedder, client
    finally:
        await agent._cleanup_skill_registry()


def test_probe_factory_isolated_and_unconfigured(tmp_path: Path) -> None:
    """The factory honors the supplied root and attribute overrides."""
    module = _load_probe_module()
    caller_root = tmp_path / "caller-owned"
    framework_root = tmp_path / "framework-default"
    llm_calls: list[tuple[str, dict[str, object]]] = []

    def stub_configure_llm(agent: object, llm: str, **kwargs: object) -> object:
        """Record provider construction without creating a real client."""
        llm_calls.append((llm, kwargs))
        return object()

    def unexpected_configuration(*args: object, **kwargs: object) -> None:
        """Fail if either asynchronous configuration path is invoked."""
        raise AssertionError("the probe factory must not configure the agent")

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr("parrot.conf.AGENTS_DIR", framework_root)
        monkeypatch.setattr(module.SkillProbeAgent, "configure_llm", stub_configure_llm)
        monkeypatch.setattr(module.SkillProbeAgent, "configure", unexpected_configuration)
        monkeypatch.setattr(module.SkillProbeAgent, "_configure_skill_registry", unexpected_configuration)

        agent = module.build_probe_agent(
            caller_root,
            skill_max_tokens=321,
            skill_registry_inject_context=True,
            prompt_caching=True,
            injection_detection=False,
            use_tools=False,
        )

    assert isinstance(agent, module.SkillProbeAgent)
    assert agent.name == "skill-probe"
    assert agent._resolve_agents_dir() == caller_root
    assert agent.skill_max_tokens == 321
    assert agent.skill_registry_inject_context is True
    assert agent._prompt_caching is True
    assert agent._configured is False
    assert agent._skill_registry is None
    assert len(llm_calls) == 1
    assert llm_calls[0][0] == "google:gemini-3.8-flash"
    assert not caller_root.exists()
    assert not framework_root.exists()


def test_probe_skill_markers_are_distinct(tmp_path: Path) -> None:
    """Both tracked skill files parse and carry only their own marker."""
    module = _load_probe_module()
    resumen = parse_skill_file(module.PROBE_SKILLS_DIR / "resumen.md")
    factura = parse_skill_file(module.PROBE_SKILLS_DIR / "factura.md")

    assert resumen.name == "resumen"
    assert resumen.triggers == ["/resumen"]
    assert factura.name == "factura"
    assert factura.triggers == ["/factura"]
    assert 0 < resumen.token_count <= 1500
    assert 0 < factura.token_count <= 1500
    assert module.MARK_RESUMEN in resumen.template_body
    assert module.MARK_RESUMEN not in factura.template_body
    assert module.MARK_FACTURA in factura.template_body
    assert module.MARK_FACTURA not in resumen.template_body
    assert not any(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_plain_question_has_index_only(tmp_path: Path) -> None:
    """A normal request exposes the skill index without loading a body."""
    async with _configured_probe(tmp_path) as (module, agent, embedder, client):
        await agent.ask("¿Qué puedes hacer?", use_vector_context=False, use_conversation_history=False)

        prompt = _last_call(client)
        system_text = _system_text(prompt["system_prompt"])
        assert "<available_skills>" in system_text
        assert module.MARK_RESUMEN not in system_text
        assert module.MARK_FACTURA not in system_text
        assert embedder.calls == []


@pytest.mark.asyncio
async def test_trigger_without_pipeline(tmp_path: Path) -> None:
    """A leading trigger works when no legacy prompt pipeline exists."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        assert agent._prompt_pipeline is None
        await agent.ask("/resumen texto de prueba", use_vector_context=False, use_conversation_history=False)

        prompt = _last_call(client)
        assert prompt["prompt"] == "texto de prueba"
        system_text = _system_text(prompt["system_prompt"])
        assert module.MARK_RESUMEN in system_text
        assert module.MARK_FACTURA not in system_text


@pytest.mark.asyncio
async def test_next_request_clean(tmp_path: Path) -> None:
    """A request-local trigger does not leak into the following request."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        request_options = {"use_vector_context": False, "use_conversation_history": False}
        await agent.ask("/resumen primero", **request_options)
        await agent.ask("segundo", **request_options)

        assert module.MARK_RESUMEN in _system_text(client.calls[-2][1]["system_prompt"])
        assert module.MARK_RESUMEN not in _system_text(client.calls[-1][1]["system_prompt"])


@pytest.mark.asyncio
async def test_mid_sentence_trigger_ignored(tmp_path: Path) -> None:
    """Only a slash command at the beginning of a request activates a skill."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        await agent.ask("hazme un /resumen", use_vector_context=False, use_conversation_history=False)

        prompt = _last_call(client)
        assert prompt["prompt"] == "hazme un /resumen"
        assert module.MARK_RESUMEN not in _system_text(prompt["system_prompt"])


@pytest.mark.asyncio
async def test_ask_stream_honours_trigger(tmp_path: Path) -> None:
    """Streaming uses the same trigger resolver and prompt layer as ask()."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        chunks = [
            chunk
            async for chunk in agent.ask_stream(
                "/factura importe total",
                use_vector_context=False,
                use_conversation_history=False,
            )
        ]

        assert "offline stream" in chunks
        prompt = _last_call(client)
        assert prompt["prompt"] == "importe total"
        assert module.MARK_FACTURA in _system_text(prompt["system_prompt"])
        assert module.MARK_RESUMEN not in _system_text(prompt["system_prompt"])


@pytest.mark.asyncio
async def test_double_trigger_and_preset_skill_are_request_local(tmp_path: Path) -> None:
    """A second slash token is content, while a preset skill is preserved."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        options = {"use_vector_context": False, "use_conversation_history": False}
        await agent.ask("/resumen /factura importe", **options)
        double_trigger_prompt = _last_call(client)
        assert double_trigger_prompt["prompt"] == "/factura importe"
        double_trigger_text = _system_text(double_trigger_prompt["system_prompt"])
        assert module.MARK_RESUMEN in double_trigger_text
        assert module.MARK_FACTURA not in double_trigger_text

        set_active_skill(agent._skill_file_registry.get("/resumen"))
        try:
            await agent.ask("/factura importe", **options)
        finally:
            set_active_skill(None)
        preset_prompt = _last_call(client)
        assert preset_prompt["prompt"] == "/factura importe"
        preset_text = _system_text(preset_prompt["system_prompt"])
        assert module.MARK_RESUMEN in preset_text
        assert module.MARK_FACTURA not in preset_text


@pytest.mark.asyncio
async def test_load_report_lists_over_limit_skill(tmp_path: Path) -> None:
    """Discovery reports a rejected oversized skill with measured metadata."""
    skills_dir = tmp_path / "skill-probe" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "over_limit.md").write_text(
        "---\nname: over_limit\ndescription: Too large\ntriggers:\n  - /over-limit\n---\n\n" + "token " * 1600
    )

    async with _configured_probe(tmp_path) as (_module, agent, _embedder, _client):
        report = agent.skill_load_report()

        assert report.max_tokens == 1500
        assert "resumen" in report.loaded
        assert "factura" in report.loaded
        assert len(report.rejected) == 1
        reject = report.rejected[0]
        assert reject.name == "over_limit"
        assert reject.reason == "token_limit"
        assert reject.token_count is not None and reject.token_count > 1500
        assert reject.max_tokens == 1500


@pytest.mark.asyncio
async def test_agent_limit_override(tmp_path: Path) -> None:
    """An agent-level limit allows the same oversized skill to load."""
    skills_dir = tmp_path / "skill-probe" / "skills"
    skills_dir.mkdir(parents=True)
    (skills_dir / "over_limit.md").write_text(
        "---\nname: over_limit\ndescription: Large but permitted\ntriggers:\n  - /over-limit\n---\n\n" + "token " * 1600
    )

    async with _configured_probe(tmp_path, skill_max_tokens=2000) as (_module, agent, _embedder, _client):
        report = agent.skill_load_report()

        assert report.max_tokens == 2000
        assert "over_limit" in report.loaded
        assert report.rejected == []


@pytest.mark.asyncio
async def test_routing_off_by_default(tmp_path: Path) -> None:
    """The default path never embeds a request or emits routed content."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, embedder, client):
        await agent.ask("factura", use_vector_context=False, use_conversation_history=False)

        assert embedder.calls == []
        system_text = _system_text(_last_call(client)["system_prompt"])
        assert "<relevant_skills>" not in system_text
        assert module.MARK_FACTURA not in system_text


@pytest.mark.asyncio
async def test_routing_injects_full_body(tmp_path: Path) -> None:
    """Opt-in routing injects a matching full body and ignores an unrelated query."""
    async with _configured_probe(
        tmp_path,
        use_tools=False,
        skill_registry_inject_context=True,
        skill_registry_max_context_skills=1,
        skill_registry_max_context_tokens=200,
    ) as (module, agent, embedder, client):
        embedder.calls.clear()
        await agent.ask("factura", use_vector_context=False, use_conversation_history=False)
        routed_text = _system_text(_last_call(client)["system_prompt"])
        assert "<relevant_skills>" in routed_text
        assert module.MARK_FACTURA in routed_text
        assert embedder.calls == ["factura"]

        await agent.ask("astronomía", use_vector_context=False, use_conversation_history=False)
        unrelated_text = _system_text(_last_call(client)["system_prompt"])
        assert "<relevant_skills>" not in unrelated_text
        assert module.MARK_FACTURA not in unrelated_text
        assert embedder.calls == ["factura", "astronomía"]


@pytest.mark.asyncio
async def test_routing_respects_tenant_view(tmp_path: Path) -> None:
    """Routing uses the bound tenant view and cannot expose another tenant's skill."""
    tenant_skills = tmp_path / "skill-probe" / "tenants" / "b" / "skills"
    tenant_skills.mkdir(parents=True)
    (tenant_skills / "tenant_b_only.md").write_text(
        "---\nname: tenant-b-only\ndescription: tenant-b-only\ntriggers:\n  - /tenant-b-only\n---\n\n" "TENANT-B-MARKER"
    )

    own_skills = tmp_path / "skill-probe" / "tenants" / "a" / "skills"
    own_skills.mkdir(parents=True)
    (own_skills / "tenant_a_only.md").write_text(
        "---\nname: tenant-a-only\ndescription: resumen\ntriggers:\n  - /tenant-a-only\n---\n\nTENANT-A-MARKER"
    )

    async with _configured_probe(
        tmp_path,
        use_tools=False,
        tenant_based=True,
        skill_registry_inject_context=True,
        skill_registry_max_context_tokens=200,
    ) as (_module, agent, _embedder, client):
        await agent.ask(
            "tenant-b-only",
            tenant="a",
            use_vector_context=False,
            use_conversation_history=False,
        )
        tenant_a_text = _system_text(_last_call(client)["system_prompt"])
        assert "TENANT-B-MARKER" not in tenant_a_text

        await agent.ask(
            "tenant-b-only",
            tenant="b",
            use_vector_context=False,
            use_conversation_history=False,
        )
        tenant_b_text = _system_text(_last_call(client)["system_prompt"])
        assert "TENANT-B-MARKER" in tenant_b_text


@pytest.mark.asyncio
async def test_trigger_cacheable_segment(tmp_path: Path) -> None:
    """The opt-in trigger layer is the final cacheable system segment."""
    async with _configured_probe(
        tmp_path,
        use_tools=False,
        prompt_caching=True,
        skill_trigger_cacheable=True,
    ) as (module, agent, _embedder, _client):
        await agent._skill_turn_for("/resumen cachea esto")
        segments = await agent.create_system_prompt(tools_enabled=False)

        assert segments[-1].cacheable is True
        assert module.MARK_RESUMEN in segments[-1].text

    async with _configured_probe(
        tmp_path / "uncacheable",
        use_tools=False,
        prompt_caching=True,
        skill_trigger_cacheable=False,
    ) as (module, agent, _embedder, _client):
        await agent._skill_turn_for("/resumen no cache")
        segments = await agent.create_system_prompt(tools_enabled=False)

        assert module.MARK_RESUMEN in segments[-1].text
        assert segments[-1].cacheable is False


@pytest.mark.asyncio
async def test_canonical_question_untouched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Persistence receives the original trigger while the client sees stripped text."""
    async with _configured_probe(tmp_path, use_tools=False) as (_module, agent, _embedder, client):
        stored_questions: list[str] = []

        async def capture_persisted_turn(*_args: Any, **kwargs: Any) -> None:
            """Capture the canonical question at the real persistence seam."""
            stored_questions.append(kwargs["question"])

        monkeypatch.setattr(agent, "_persist_finalized_turn", capture_persisted_turn)
        await agent.ask("/resumen conserva el comando", use_vector_context=False, use_conversation_history=False)

        assert stored_questions == ["/resumen conserva el comando"]
        assert _last_call(client)["prompt"] == "conserva el comando"


@pytest.mark.asyncio
async def test_unknown_tenant_routes_global_skills(tmp_path: Path) -> None:
    """A tenant without a skill tree is routed over the global view."""
    async with _configured_probe(
        tmp_path,
        use_tools=False,
        tenant_based=True,
        skill_registry_inject_context=True,
        skill_registry_max_context_skills=1,
        skill_registry_max_context_tokens=200,
    ) as (module, agent, _embedder, client):
        await agent.ask("factura", tenant="nobody", use_vector_context=False, use_conversation_history=False)

        assert module.MARK_FACTURA in _system_text(_last_call(client)["system_prompt"])


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["ask", "ask_stream"])
async def test_trigger_cacheable_through_request_path(tmp_path: Path, method: str) -> None:
    """With prompt caching on, a real request keeps segments and a prompt addition."""
    async with _configured_probe(tmp_path, use_tools=False, prompt_caching=True, skill_trigger_cacheable=True) as (
        module,
        agent,
        _embedder,
        client,
    ):
        call = getattr(agent, method)(
            "/resumen cachea",
            system_prompt="EXTRA-ADDITION",
            use_vector_context=False,
            use_conversation_history=False,
        )
        if method == "ask":
            await call
        else:
            assert [chunk async for chunk in call]

        system_prompt = _last_call(client)["system_prompt"]
        assert isinstance(system_prompt, list)
        assert any(module.MARK_RESUMEN in seg.text and seg.cacheable for seg in system_prompt)
        assert system_prompt[-1].text == "EXTRA-ADDITION"
        assert system_prompt[-1].cacheable is False


@pytest.mark.asyncio
async def test_trigger_with_custom_system_prompt(tmp_path: Path) -> None:
    """An agent without a prompt builder still receives the triggered body, once."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        agent._prompt_builder = None
        options = {"use_vector_context": False, "use_conversation_history": False}
        await agent.ask("/resumen texto", **options)

        assert _last_call(client)["prompt"] == "texto"
        assert module.MARK_RESUMEN in _system_text(_last_call(client)["system_prompt"])

        await agent.ask("segundo", **options)
        assert module.MARK_RESUMEN not in _system_text(_last_call(client)["system_prompt"])


@pytest.mark.asyncio
@pytest.mark.parametrize("preset", [False, True])
async def test_output_mode_tie_breaker_keeps_the_skill(tmp_path: Path, preset: bool) -> None:
    """The router's internal invoke() neither sees nor consumes the request's skill."""
    async with _configured_probe(tmp_path, use_tools=False) as (module, agent, _embedder, client):
        internal_prompts: list[str] = []

        async def invoke(prompt: str) -> None:
            """Build a system prompt the way a nested invoke() does."""
            internal_prompts.append(_system_text(await agent.create_system_prompt(tools_enabled=False)))

        async def resolve_output_mode(query: str, _ctx: Any) -> None:
            """Run the real ambiguity tie-breaker."""
            await IntentRouterMixin._llm_disambiguate_output_mode(agent, query, ["table", "chart"])

        agent.invoke = invoke
        agent._router_config = None
        agent._resolve_output_mode = resolve_output_mode
        if preset:
            set_active_skill(agent._skill_file_registry.get("/resumen"))
        try:
            question = "texto" if preset else "/resumen texto"
            await agent.ask(question, use_vector_context=False, use_conversation_history=False)
        finally:
            set_active_skill(None)

        assert len(internal_prompts) == 1
        assert module.MARK_RESUMEN not in internal_prompts[0]
        assert module.MARK_RESUMEN in _system_text(_last_call(client)["system_prompt"])


@pytest.mark.asyncio
async def test_bare_trigger_sends_an_instruction(tmp_path: Path) -> None:
    """A message that is only a trigger never reaches the model empty, and is not routed."""
    async with _configured_probe(tmp_path, use_tools=False, skill_registry_inject_context=True) as (
        module,
        agent,
        embedder,
        client,
    ):
        embedder.calls.clear()
        await agent.ask("/resumen", use_vector_context=False, use_conversation_history=False)

        assert _last_call(client)["prompt"] == "Apply the 'resumen' skill."
        assert module.MARK_RESUMEN in _system_text(_last_call(client)["system_prompt"])
        assert embedder.calls == []


@pytest.mark.asyncio
async def test_tool_saved_skill_is_visible_and_indexed(tmp_path: Path) -> None:
    """The agent-facing save path refreshes the report, the view and the routing index."""
    async with _configured_probe(
        tmp_path, use_tools=False, skill_registry_inject_context=True, skill_max_tokens=200
    ) as (_module, agent, embedder, _client):
        toolkit = SkillFileToolkit(
            file_registry=agent._skill_file_registry,
            learned_dir=agent._skill_file_registry.learned_dir,
            on_saved=agent._after_learned_skill_added,
        )
        agent._skill_file_registry.learned_dir.mkdir(parents=True, exist_ok=True)
        embedder.calls.clear()

        saved = await toolkit.save_learned_skill(
            name="nueva", description="nueva factura", content="Cuerpo breve.", triggers=["/nueva"]
        )
        refused = await toolkit.save_learned_skill(
            name="enorme", description="demasiado", content="token " * 400, triggers=["/enorme"]
        )

        assert saved.status == "done"
        assert refused.status == "error"
        report = agent.skill_load_report()
        assert "nueva" in report.loaded
        assert [(reject.name, reject.reason) for reject in report.rejected] == [("enorme", "token_limit")]
        assert agent.current_skill_view().get("/nueva") is not None
        assert any(call.startswith("nueva\n") for call in embedder.calls)
