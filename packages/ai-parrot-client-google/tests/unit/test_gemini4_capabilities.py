"""Unit tests for Gemini 4 thinking_level, native JSON Schema 2020-12, and tool-calling parity."""

from __future__ import annotations

import base64
from types import SimpleNamespace
from typing import Optional
from unittest.mock import AsyncMock, MagicMock

import pytest
from google.genai import types
from pydantic import BaseModel, Field

from parrot.clients.google import GoogleGenAIClient, GoogleModel
from parrot.clients.google.models import Gemini4Model, ManagedAgent
from parrot.models import OutputFormat, StructuredOutputConfig
from parrot.tools.abstract import AbstractTool


class _NestedItem(BaseModel):
    label: str
    count: int = Field(ge=1)
    note: Optional[str] = None


class _RichOutput(BaseModel):
    title: str
    items: list[_NestedItem] = Field(default_factory=list)


class _SampleToolArgs(BaseModel):
    query: str = Field(description="Search query")
    limit: int = Field(default=5, description="Max results")


class _SampleTool(AbstractTool):
    name = "sample_lookup"
    description = "Look up sample items"
    args_schema = _SampleToolArgs

    async def _execute(self, query: str, limit: int = 5) -> dict:
        return {"query": query, "limit": limit, "hits": ["alpha"]}


def _make_fake_response(text: str = "", function_calls: list | None = None, sig: bytes | None = None):
    parts = []
    for fc in function_calls or []:
        part = SimpleNamespace(function_call=fc, text=None, thought=False, thought_signature=sig)
        parts.append(part)
    if text:
        parts.append(SimpleNamespace(function_call=None, text=text, thought=False, thought_signature=None))
    cand = SimpleNamespace(
        content=SimpleNamespace(parts=parts),
        finish_reason=SimpleNamespace(name="STOP"),
    )
    usage = SimpleNamespace(
        prompt_token_count=10,
        candidates_token_count=5,
        total_token_count=15,
        thoughts_token_count=0,
    )
    return SimpleNamespace(candidates=[cand], usage_metadata=usage, text=text)


def test_gemini4_model_enum_excludes_argon() -> None:
    """Verify active Gemini 4 models exclude deprecated and legacy values."""
    assert {model.value for model in Gemini4Model} == {
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-4-carbon",
    }
    assert Gemini4Model("gemini-4-carbon") is Gemini4Model.GEMINI_4_CARBON

    for model_name in ("gemini-4-argon", "gemini-3.8-flash"):
        with pytest.raises(ValueError):
            Gemini4Model(model_name)

    assert GoogleModel.GEMINI_4_ARGON.value == "gemini-4-argon"


def test_managed_agent_enum_values() -> None:
    """Verify managed-agent identifiers use the exact Interactions API values."""
    assert {agent.value for agent in ManagedAgent} == {
        "antigravity-preview-09-2026",
        "deep-research-preview-04-2026",
        "deep-research-max-preview-04-2026",
    }
    assert ManagedAgent("antigravity-preview-09-2026") is ManagedAgent.ANTIGRAVITY


class TestThinkingLevelAndConfig:
    """Tests for ThinkingConfig / thinking_level handling across Gemini 3.x and 4.x."""

    @pytest.mark.parametrize("level", ["low", "MEDIUM", "high", "XHIGH", types.ThinkingLevel.XHIGH])
    def test_neon_accepts_supported_thinking_levels(self, level) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg = client._build_thinking_config("gemini-4-neon", thinking_level=level)
        assert cfg is not None
        assert cfg.thinking_budget is None
        assert cfg.thinking_level is not None

    def test_neon_rejects_minimal_level(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with pytest.raises(ValueError, match="Unsupported thinking_level"):
            client._build_thinking_config("gemini-4-neon", thinking_level="MINIMAL")

    @pytest.mark.parametrize("level", ["low", "MEDIUM", "high", "XHIGH", types.ThinkingLevel.XHIGH])
    def test_hydrogen_accepts_supported_thinking_levels(self, level) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg = client._build_thinking_config("gemini-4-hydrogen", thinking_level=level)
        assert cfg is not None
        assert cfg.thinking_budget is None
        assert cfg.thinking_level is not None

    def test_hydrogen_rejects_minimal_level(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with pytest.raises(ValueError, match="Unsupported thinking_level"):
            client._build_thinking_config("gemini-4-hydrogen", thinking_level="MINIMAL")

    @pytest.mark.parametrize("level", ["LOW", "MEDIUM", "HIGH"])
    def test_argon_accepts_supported_thinking_levels(self, level: str) -> None:
        client = GoogleGenAIClient(api_key="fake")
        cfg = client._build_thinking_config("gemini-4-argon", thinking_level=level)
        assert cfg is not None
        assert cfg.thinking_level == types.ThinkingLevel[level]
        assert cfg.thinking_budget is None

    @pytest.mark.parametrize("level", ["MINIMAL", "XHIGH"])
    def test_argon_rejects_unsupported_levels(self, level: str) -> None:
        client = GoogleGenAIClient(api_key="fake")
        with pytest.raises(ValueError, match="Unsupported thinking_level"):
            client._build_thinking_config("gemini-4-argon", thinking_level=level)

    def test_gemini4_never_sends_legacy_thinking_budget(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        for model in ("gemini-4-neon", "gemini-4-argon"):
            assert client._build_thinking_config(model, use_tools=False) is None
            assert client._build_thinking_config(model, use_tools=True) is None

            invoke_struct = client._invoke_thinking_config(model, structured=True)
            assert invoke_struct is not None
            assert invoke_struct.thinking_level == types.ThinkingLevel.LOW
            assert invoke_struct.thinking_budget is None

            assert client._invoke_thinking_config(model, structured=False) is None

    def test_use_thinking_true_is_valid_in_sdk_v3(self) -> None:
        """Regression: legacy max_thinking_* kwargs raised ValidationError on google-genai 3.x."""
        client = GoogleGenAIClient(api_key="fake")
        for model in ("gemini-4-neon", "gemini-3.5-flash"):
            cfg = client._build_thinking_config(model, use_thinking=True)
            assert isinstance(cfg, types.ThinkingConfig)
            assert cfg.include_thoughts is True

    def test_instance_default_thinking_level_propagates(self) -> None:
        client = GoogleGenAIClient(api_key="fake", thinking_level="high")
        cfg = client._build_thinking_config("gemini-4-argon")
        assert cfg is not None
        assert cfg.thinking_level == types.ThinkingLevel.HIGH


def _wired_client(text: str = "ok", *, with_tool: bool = False, **kwargs):
    """Return ``(client, sdk, chat)``; the chat answers ``text`` and generate_content answers valid JSON."""
    client = GoogleGenAIClient(api_key="fake", **kwargs)
    if with_tool:
        client.register_tool(_SampleTool())

    async def _stream():
        yield _make_fake_response(text)

    chat = MagicMock()
    chat.send_message = AsyncMock(return_value=_make_fake_response(text))
    chat.send_message_stream = AsyncMock(side_effect=lambda *args, **kw: _stream())
    sdk = MagicMock()
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock(return_value=_make_fake_response('{"title": "T", "items": []}'))
    client.get_client = AsyncMock(return_value=sdk)
    return client, sdk, chat


class TestThinkingBudgetForwarding:
    """A per-call ``thinking_budget`` reaches the SDK config on every text entry point (FEAT-1012)."""

    @pytest.mark.asyncio
    async def test_ask_forwards_budget(self) -> None:
        client, _sdk, chat = _wired_client()
        await client.ask("hi", model="gemini-3.6-flash", use_tools=False, thinking_budget=1024)
        cfg = chat.send_message.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 1024
        assert cfg.include_thoughts is False

    @pytest.mark.asyncio
    async def test_ask_stream_forwards_budget(self) -> None:
        client, sdk, _chat = _wired_client()
        async for _ in client.ask_stream("hi", model="gemini-3.6-flash", use_tools=False, thinking_budget=1024):
            pass
        cfg = sdk.aio.chats.create.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 1024
        assert cfg.include_thoughts is False

    @pytest.mark.asyncio
    async def test_invoke_forwards_budget_single_call(self) -> None:
        client, sdk, _chat = _wired_client()
        await client.invoke("hi", model="gemini-3.6-flash", thinking_budget=512)
        cfg = sdk.aio.models.generate_content.call_args.kwargs["config"].thinking_config
        assert cfg.thinking_budget == 512

    @pytest.mark.asyncio
    async def test_invoke_forwards_budget_two_call(self) -> None:
        client, _sdk, chat = _wired_client('{"title": "T", "items": []}', with_tool=True)
        result = await client.invoke(
            "hi", output_type=_RichOutput, model="gemini-3.8-flash", use_tools=True, thinking_budget=512
        )
        assert result.output.title == "T"
        cfg = chat.send_message.call_args_list[0].kwargs["config"]
        assert cfg.response_schema is None  # proves the tool phase of the two-call path
        assert cfg.thinking_config.thinking_budget == 512


class TestReformatThinkingOff:
    """Every reformat site sends MINIMAL to a model that rejects ``thinking_budget=0`` (FEAT-1012)."""

    @staticmethod
    def _assert_minimal(sdk: MagicMock) -> None:
        call = sdk.aio.models.generate_content.call_args.kwargs
        assert call["model"] == "gemini-3.5-flash-lite"
        assert call["config"].thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
        assert call["config"].thinking_config.thinking_budget is None

    @pytest.mark.asyncio
    async def test_reformat_helper(self) -> None:
        client, sdk, _chat = _wired_client(reformat_model="gemini-3.5-flash-lite")
        await client._reformat_to_structured("a is one", _RichOutput)
        self._assert_minimal(sdk)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("stream", [False, True])
    async def test_two_phase_inline_sites(self, stream: bool) -> None:
        client, sdk, _chat = _wired_client("plain prose", with_tool=True, reformat_model="gemini-3.5-flash-lite")
        client._reformat_to_structured = AsyncMock(wraps=client._reformat_to_structured)
        kwargs = {"model": "gemini-3.8-flash", "use_tools": True, "structured_output": _RichOutput}
        if stream:
            async for _ in client.ask_stream("hi", **kwargs):
                pass
        else:
            await client.ask("hi", **kwargs)
        client._reformat_to_structured.assert_not_awaited()
        self._assert_minimal(sdk)


class TestNativeJsonSchemaForGemini4:
    """Gemini 4 uses response_json_schema and parameters_json_schema; 3.x keeps cleaned schema."""

    def test_structured_output_uses_response_json_schema_for_gemini4(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        out_cfg = StructuredOutputConfig(output_type=_RichOutput, format=OutputFormat.JSON)

        gen_cfg_v4: dict = {}
        client._apply_structured_output_schema(gen_cfg_v4, out_cfg, model="gemini-4-neon")
        assert gen_cfg_v4["response_mime_type"] == "application/json"
        assert "response_json_schema" in gen_cfg_v4
        assert "response_schema" not in gen_cfg_v4
        assert "$defs" in gen_cfg_v4["response_json_schema"]

        gen_cfg_v3: dict = {}
        client._apply_structured_output_schema(gen_cfg_v3, out_cfg, model="gemini-3.5-flash")
        assert gen_cfg_v3["response_mime_type"] == "application/json"
        assert "response_schema" in gen_cfg_v3
        assert "response_json_schema" not in gen_cfg_v3

    def test_build_tools_uses_parameters_json_schema(self) -> None:
        client = GoogleGenAIClient(api_key="fake")
        client.register_tool(_SampleTool())

        for model_name in ("gemini-4-argon", "gemini-3.5-flash"):
            tools = client._build_tools("custom_functions", model=model_name)
            assert tools and len(tools) == 1
            fd = tools[0].function_declarations[0]
            assert fd.parameters_json_schema is not None
            assert fd.parameters is None
            assert fd.parameters_json_schema["properties"]["limit"]["type"] == "integer"


class TestToolCallingParityAndInvokeCombined:
    """Tests for thought_signature resume, ask_stream FunctionResponse.id, AFC disable, and invoke combined mode."""

    @pytest.mark.asyncio
    async def test_resume_restores_function_call_id_and_thought_signature(self) -> None:
        client = GoogleGenAIClient(api_key="fake", model=GoogleModel.GEMINI_4_NEON)
        raw_sig = b"\xde\xad\xbe\xef"
        fake_chat = MagicMock()
        fake_chat.send_message = AsyncMock(return_value=_make_fake_response("Resumed answer"))

        fake_sdk = MagicMock()
        fake_sdk.aio.chats.create = MagicMock(return_value=fake_chat)
        client.get_client = AsyncMock(return_value=fake_sdk)

        state = {
            "tool_call_id": "call_hitl_1",
            "agent_name": "gemini-4-neon",
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "Need approval"}]},
                {
                    "role": "model",
                    "function_calls": [
                        {
                            "id": "call_hitl_1",
                            "name": "handoff_to_human",
                            "arguments": {"question": "Approve?"},
                            "thought_signature_b64": base64.b64encode(raw_sig).decode("ascii"),
                        }
                    ],
                },
            ],
        }

        await client.resume(session_id="s1", user_input="Approved", state=state)

        create_kwargs = fake_sdk.aio.chats.create.call_args.kwargs
        model_turn = create_kwargs["history"][1]
        part = model_turn.parts[0]
        assert part.function_call.id == "call_hitl_1"
        assert part.function_call.name == "handoff_to_human"
        assert part.thought_signature == raw_sig

        # Gemini 4 resume must not inject default temperature
        sent_config = fake_chat.send_message.call_args.kwargs["config"]
        assert sent_config.temperature is None

    @pytest.mark.asyncio
    async def test_ask_stream_preserves_function_response_id_and_disables_afc(self) -> None:
        client = GoogleGenAIClient(api_key="fake", model=GoogleModel.GEMINI_4_NEON)
        client.register_tool(_SampleTool())

        fc = SimpleNamespace(id="call_stream_99", name="sample_lookup", args={"query": "widgets", "limit": 2})
        chunk_fc = _make_fake_response(function_calls=[fc], sig=b"sig123")
        chunk_final = _make_fake_response(text="Found alpha.")

        async def _stream_turn_1():
            yield chunk_fc

        async def _stream_turn_2():
            yield chunk_final

        fake_chat = MagicMock()
        fake_chat.send_message_stream = AsyncMock(side_effect=[_stream_turn_1(), _stream_turn_2()])

        fake_sdk = MagicMock()
        fake_sdk.aio.chats.create = MagicMock(return_value=fake_chat)
        client.get_client = AsyncMock(return_value=fake_sdk)

        chunks = []
        async for item in client.ask_stream(
            prompt="Lookup widgets",
            model="gemini-4-neon",
            use_tools=True,
            thinking_level="low",
        ):
            chunks.append(item)

        text_chunks = [c for c in chunks if isinstance(c, str)]
        assert "".join(text_chunks) == "Found alpha."

        # Verify chats.create config disabled AFC, used thinking_level, omitted temperature
        cfg = fake_sdk.aio.chats.create.call_args.kwargs["config"]
        assert cfg.automatic_function_calling.disable is True
        assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW
        assert cfg.temperature is None

        # Verify second turn sent FunctionResponse with matching id
        second_call_parts = fake_chat.send_message_stream.call_args_list[1].args[0]
        assert len(second_call_parts) == 1
        assert second_call_parts[0].function_response.id == "call_stream_99"
        assert second_call_parts[0].function_response.name == "sample_lookup"

    @pytest.mark.asyncio
    async def test_invoke_combined_tools_and_structured_output_on_gemini4(self) -> None:
        client = GoogleGenAIClient(api_key="fake", model=GoogleModel.GEMINI_4_NEON)
        client.register_tool(_SampleTool())

        fc = SimpleNamespace(id="call_inv_1", name="sample_lookup", args={"query": "books", "limit": 1})
        turn1 = _make_fake_response(function_calls=[fc], sig=b"sig_inv")
        turn2 = _make_fake_response(text='{"title": "Books", "items": [{"label": "alpha", "count": 1}]}')

        fake_chat = MagicMock()
        fake_chat.send_message = AsyncMock(side_effect=[turn1, turn2])

        fake_sdk = MagicMock()
        fake_sdk.aio.chats.create = MagicMock(return_value=fake_chat)
        fake_sdk.aio.models.generate_content = AsyncMock()
        client.get_client = AsyncMock(return_value=fake_sdk)

        result = await client.invoke(
            prompt="Find books and return _RichOutput",
            output_type=_RichOutput,
            model="gemini-4-neon",
            use_tools=True,
            thinking_level="low",
        )

        assert isinstance(result.output, _RichOutput)
        assert result.output.title == "Books"
        assert result.output.items[0].label == "alpha"
        # Combined mode: used chat loop, NEVER fell back to two-call generate_content
        assert fake_sdk.aio.models.generate_content.call_count == 0
        assert fake_chat.send_message.call_count == 2
        cfg = fake_chat.send_message.call_args_list[0].kwargs["config"]
        assert cfg.response_json_schema is not None
        assert cfg.response_schema is None
        assert cfg.automatic_function_calling.disable is True
        assert cfg.thinking_config.thinking_level == types.ThinkingLevel.LOW
        assert cfg.temperature is None
