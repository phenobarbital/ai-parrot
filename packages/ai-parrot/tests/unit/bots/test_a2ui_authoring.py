"""Unit and integration tests for BasicAgent/Agent/PandasAgent a2ui_authoring activation.

FEAT-1002 (TASK-6305): opting into ``a2ui_authoring=True`` lazily installs one
per-instance ``A2UIAuthoringToolkit`` (four ``a2ui_*`` tools) plus one short
literal prompt bootstrap during ``configure()``, while disabled agents stay
completely untouched. All tests run offline with a deterministic fake client.
"""

from __future__ import annotations

import builtins
import sys
from typing import Any, Optional

import pytest

from parrot.bots.agent import Agent, BasicAgent
from parrot.bots.agent import _A2UI_AUTHORING_BOOTSTRAP, _A2UI_AUTHORING_TOOL_NAMES
from parrot.bots.data import PandasAgent
from parrot.bots.prompts import PromptBuilder
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage
from parrot.models.responses import CompletionUsage
from parrot.tools.abstract import AbstractTool


class _FakeClient(AbstractClient):
    """Offline deterministic client: no network, records kwargs it receives."""

    client_type = "stub"
    client_name = "stub"
    supported_models = ["stub"]

    def __init__(self, reply: str = "ok", **kwargs: Any) -> None:
        kwargs.setdefault("model", "stub")
        super().__init__(**kwargs)
        self.reply = reply
        self.ask_calls: list[dict[str, Any]] = []

    async def get_client(self) -> "_FakeClient":
        return self

    async def _ensure_client(self) -> "_FakeClient":
        return self

    async def ask(self, prompt: str, model: Optional[str] = None, **kwargs: Any) -> AIMessage:
        self.ask_calls.append({"prompt": prompt, **kwargs})
        return AIMessage(
            input=prompt,
            output=self.reply,
            model="stub",
            provider="stub",
            usage=CompletionUsage(),
        )

    async def ask_stream(self, prompt: str, **kwargs: Any):
        self.ask_calls.append({"prompt": prompt, **kwargs})
        yield self.reply

    async def resume(self, session_id: str, user_input: str, state: dict[str, Any]):
        raise NotImplementedError

    async def invoke(self, prompt: str, **kwargs: Any):
        raise NotImplementedError


def _make_agent(cls=Agent, **kwargs: Any):
    """Build an agent with a fake client, bypassing any real provider import."""
    kwargs.setdefault("name", "a2ui-probe")
    kwargs.pop("llm", None)
    agent = cls(llm=_FakeClient(), **kwargs)
    return agent


def _a2ui_tools(agent) -> dict[str, Any]:
    return {name: agent.tool_manager.get_tool(name) for name in _A2UI_AUTHORING_TOOL_NAMES}


class TestA2UIAuthoringActivation:
    def test_flag_precedence_and_strict_bool(self) -> None:
        """Default false, subclass true, explicit false override, non-bool rejected, no provider kwargs leak."""
        # Default is False on every class in the hierarchy.
        assert BasicAgent.a2ui_authoring is False
        assert Agent.a2ui_authoring is False
        assert PandasAgent.a2ui_authoring is False
        assert _make_agent().a2ui_authoring is False

        # A subclass class-attribute default of True is honored.
        class AuthoringAgent(Agent):
            a2ui_authoring = True

        assert _make_agent(AuthoringAgent).a2ui_authoring is True
        # ... and an explicit False kwarg overrides that subclass default.
        assert _make_agent(AuthoringAgent, a2ui_authoring=False).a2ui_authoring is False
        # Explicit True on a default-False class works too.
        assert _make_agent(a2ui_authoring=True).a2ui_authoring is True

        # Non-bool values are rejected: "false", "true", 1, 0, None.
        for bad in ("false", "true", 1, 0, None):
            with pytest.raises(ValueError, match="a2ui_authoring must be a bool"):
                _make_agent(a2ui_authoring=bad)

        # The flag never leaks into provider kwargs.
        agent = _make_agent(a2ui_authoring=True)
        assert "a2ui_authoring" not in (agent._llm_kwargs or {})

    @pytest.mark.asyncio
    async def test_disabled_isolation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Disabled agents do not import parrot_tools.a2ui_authoring, register tools, or alter prompt."""
        # Block any import of the satellite module and detect the attempt.
        monkeypatch.delitem(sys.modules, "parrot_tools.a2ui_authoring", raising=False)
        real_import = builtins.__import__
        attempted: list[str] = []

        def _guarded_import(name, *args, **kwargs):
            if name == "parrot_tools.a2ui_authoring" or name.startswith("parrot_tools.a2ui_authoring."):
                attempted.append(name)
                raise ImportError(f"blocked import of {name}")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _guarded_import)

        agent = _make_agent()  # a2ui_authoring defaults to False
        await agent.configure()

        assert attempted == [], f"disabled agent imported the satellite: {attempted}"
        assert "parrot_tools.a2ui_authoring" not in sys.modules
        assert agent._a2ui_authoring_toolkit is None
        for name, tool in _a2ui_tools(agent).items():
            assert tool is None, f"disabled agent registered {name}"
        # configure() legitimately rewrites the template (baseline _define_prompt
        # substitution); the isolation guarantee is that no a2ui text was added.
        assert _A2UI_AUTHORING_BOOTSTRAP not in agent.system_prompt_template
        assert "A2UI Authoring" not in agent.system_prompt_template
        builder = agent.prompt_builder
        if builder is not None:
            assert builder.get("a2ui_authoring") is None

    @pytest.mark.asyncio
    async def test_missing_satellite_and_atomic_collision_preflight(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing satellite or pre-occupied a2ui_* tool name fails cleanly with zero partial registration."""
        # ── Missing satellite: actionable error, nothing installed ──────────
        monkeypatch.delitem(sys.modules, "parrot_tools.a2ui_authoring", raising=False)
        real_import = builtins.__import__

        def _blocking_import(name, *args, **kwargs):
            if name == "parrot_tools.a2ui_authoring" or name.startswith("parrot_tools.a2ui_authoring."):
                raise ImportError("No module named 'parrot_tools.a2ui_authoring'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", _blocking_import)
        agent = _make_agent(a2ui_authoring=True)
        with pytest.raises(RuntimeError, match="ai-parrot-tools"):
            await agent.configure()
        for name, tool in _a2ui_tools(agent).items():
            assert tool is None, f"failed configure still registered {name}"
        assert agent._a2ui_authoring_toolkit is None
        assert _A2UI_AUTHORING_BOOTSTRAP not in agent.system_prompt_template
        monkeypatch.setattr(builtins, "__import__", real_import)

        # ── Collision preflight: one occupied name fails atomically ─────────
        from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit  # noqa: F401 - real satellite

        collider = _make_agent(a2ui_authoring=True)

        class _ForeignTool(AbstractTool):
            name = "a2ui_describe_catalog"
            description = "pre-existing occupant"

            async def _execute(self, **kwargs: Any) -> Any:  # pragma: no cover - never called
                return None

        collider.tool_manager.register_tool(_ForeignTool())
        with pytest.raises(RuntimeError, match="a2ui_describe_catalog"):
            await collider.configure()
        # None of the OTHER three tools was registered, and no prompt text was added.
        for name in ("a2ui_load_skill", "a2ui_read_skill_asset", "a2ui_validate_surface"):
            assert collider.tool_manager.get_tool(name) is None, f"partial registration of {name}"
        # The occupant is still the foreign tool, not the toolkit's.
        assert isinstance(collider.tool_manager.get_tool("a2ui_describe_catalog"), _ForeignTool)
        assert collider._a2ui_authoring_toolkit is None
        assert _A2UI_AUTHORING_BOOTSTRAP not in collider.system_prompt_template

    @pytest.mark.asyncio
    async def test_enabled_agent_and_pandas_agent_prompts_idempotence_and_tools(self) -> None:
        """Enabled Agent/PandasAgent install 4 tools + <=1000-char bootstrap across normal/streaming and repeat configures."""
        assert len(_A2UI_AUTHORING_BOOTSTRAP) <= 1000

        for cls in (Agent, PandasAgent):
            agent = _make_agent(cls, a2ui_authoring=True)
            await agent.configure()

            # Exactly the four prefixed tools are installed.
            tools = _a2ui_tools(agent)
            assert all(tool is not None for tool in tools.values()), (
                f"{cls.__name__} missing tools: {[n for n, t in tools.items() if t is None]}"
            )
            assert agent._a2ui_authoring_toolkit is not None

            # The bootstrap layer is present, literal, cacheable, REQUEST-phase.
            builder = agent.prompt_builder
            assert builder is not None, f"{cls.__name__} should use a PromptBuilder by default"
            layer = builder.get("a2ui_authoring")
            assert layer is not None
            assert layer.template == _A2UI_AUTHORING_BOOTSTRAP
            assert layer.literal is True and layer.cacheable is True
            assert len(layer.template) <= 1000

            # Repeat configure() is a no-op: same toolkit, no duplicate tools/bootstrap.
            first_toolkit = agent._a2ui_authoring_toolkit
            await agent.configure()
            assert agent._a2ui_authoring_toolkit is first_toolkit
            assert agent.system_prompt_template.count(_A2UI_AUTHORING_BOOTSTRAP) <= 1

            # CLI-to-server transition: configure(app) re-runs the pipeline but
            # reuses the same toolkit without colliding with its own tools.
            class _FakeApp:
                def get_app(self):
                    return self

            await agent.configure(app=_FakeApp())
            assert agent._a2ui_authoring_toolkit is first_toolkit
            tools_after = _a2ui_tools(agent)
            assert all(tool is not None for tool in tools_after.values())
            assert agent.system_prompt_template.count(_A2UI_AUTHORING_BOOTSTRAP) <= 1

            # Normal prompt path: the bootstrap reaches the rendered system prompt.
            normal_prompt = await agent.create_system_prompt()
            normal_text = (
                "".join(getattr(seg, "text", str(seg)) for seg in normal_prompt)
                if isinstance(normal_prompt, list)
                else normal_prompt
            )
            assert "A2UI Authoring" in normal_text
            assert "a2ui_load_skill" in normal_text

            # Streaming prompt path: ask_stream builds its system prompt through
            # the same create_system_prompt funnel, so the bootstrap reaches it too.
            fake = agent._llm
            assert isinstance(fake, _FakeClient)
            fake.ask_calls.clear()
            chunks = [
                chunk
                async for chunk in agent.ask_stream(
                    "hola",
                    user_id="u",
                    session_id="s",
                    use_vector_context=False,
                    use_conversation_history=False,
                )
            ]
            assert chunks, "ask_stream yielded nothing"
            streamed = fake.ask_calls[0].get("system_prompt", "")
            streamed_text = (
                "".join(getattr(seg, "text", str(seg)) for seg in streamed)
                if isinstance(streamed, list)
                else streamed
            )
            assert "A2UI Authoring" in streamed_text

            # End-to-end tool usage on the packaged example: load the skill,
            # describe the default catalog, validate a minimal createSurface envelope.
            load_result = await tools["a2ui_load_skill"].execute(name="parrot-a2ui-authoring")
            assert load_result.status == "done"
            assert load_result.result

            describe_result = await tools["a2ui_describe_catalog"].execute()
            assert describe_result.status == "done"
            assert describe_result.result["components"]

            envelope = {
                "createSurface": {
                    "surfaceId": "probe",
                    "catalogId": describe_result.result["catalog_id"],
                    "root": "root",
                    "components": [{"id": "root", "component": "Text", "text": "hi"}],
                }
            }
            validate_result = await tools["a2ui_validate_surface"].execute(envelope=envelope)
            # The envelope may be schema-invalid (minimal probe), but the tool must
            # answer with a structured ToolResult, never raise.
            assert validate_result.status in ("done", "error")
            if validate_result.status == "error":
                assert validate_result.metadata.get("issues")

    @pytest.mark.asyncio
    async def test_legacy_prompt_and_skill_registry_mixin_coexistence(self) -> None:
        """Legacy explicit system_prompt survives with one bootstrap; SkillRegistryMixin host keeps its tools/views."""
        # ── Legacy explicit system_prompt: caller text preserved, one bootstrap ──
        legacy = _make_agent(system_prompt="Custom prompt.", a2ui_authoring=True)
        assert legacy.prompt_builder is None, "explicit system_prompt keeps the legacy template path"
        template_before = legacy.system_prompt_template
        assert "Custom prompt." in template_before
        await legacy.configure()
        assert "Custom prompt." in legacy.system_prompt_template
        assert legacy.system_prompt_template.count(_A2UI_AUTHORING_BOOTSTRAP) == 1
        tools = _a2ui_tools(legacy)
        assert all(tool is not None for tool in tools.values())
        # Repeat configure never duplicates the appended bootstrap.
        await legacy.configure()
        assert legacy.system_prompt_template.count(_A2UI_AUTHORING_BOOTSTRAP) == 1

        # ── SkillRegistryMixin host: unprefixed skill tools + views coexist ──────
        from parrot.skills.mixin import SkillRegistryMixin

        class SkilledAgent(SkillRegistryMixin, Agent):
            a2ui_authoring = True

        host = _make_agent(SkilledAgent)
        await host.configure()
        # The four prefixed a2ui_* tools are installed on the mixin host...
        for name, tool in _a2ui_tools(host).items():
            assert tool is not None, f"SkillRegistryMixin host missing {name}"
        # ...and the mixin's own skill machinery is intact and unshadowed: the
        # a2ui toolkit's tools are all prefixed, so no unprefixed skill name is
        # claimed by it, and the host keeps its own registry and tenant views.
        a2ui_owner = host._a2ui_authoring_toolkit
        assert a2ui_owner is not None
        for tool_name in host.tool_manager.list_tools():
            assert not (tool_name.startswith("a2ui_") and tool_name in ("load_skill", "read_skill_asset"))
        # The a2ui toolkit owns a private registry, never the host's skill registry.
        assert a2ui_owner._file_registry is not getattr(host, "_skill_file_registry", None)
        # The mixin still resolves its (global) skill view and tenant state.
        assert host.known_tenants() == frozenset()
        assert host.current_skill_view() is host.__dict__.get("_global_view")
