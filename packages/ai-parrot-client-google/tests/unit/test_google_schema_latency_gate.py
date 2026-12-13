"""Schema-strategy gate for Gemini 3.7/3.8 Flash (FEAT-931). Provider calls are mocked."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import BaseModel

from parrot.clients.google.client import GoogleGenAIClient
from parrot.clients.google.models import GoogleModel
from parrot.models.outputs import StructuredOutputConfig


class _Answer(BaseModel):
    """Tiny schema used by every test in this module."""

    value: int


def _response(text: str) -> SimpleNamespace:
    """Build the minimal response shape consumed by GoogleGenAIClient."""
    part = SimpleNamespace(
        function_call=None,
        text=text,
        thought=False,
        executable_code=None,
        code_execution_result=None,
    )
    candidate = SimpleNamespace(
        content=SimpleNamespace(parts=[part]),
        finish_reason=SimpleNamespace(name="STOP"),
    )
    return SimpleNamespace(candidates=[candidate], usage_metadata=None, text=text)


def _mock_client(response: SimpleNamespace) -> tuple[GoogleGenAIClient, MagicMock]:
    """Create an unopened client whose SDK returns ``response`` without network I/O."""
    client = GoogleGenAIClient(api_key="fake", model="gemini-3.8-flash")
    sdk = MagicMock()
    chat = MagicMock()
    chat.send_message = AsyncMock(return_value=response)
    sdk.aio.chats.create = MagicMock(return_value=chat)
    sdk.aio.models.generate_content = AsyncMock(return_value=response)
    client.get_client = AsyncMock(return_value=sdk)
    return client, sdk


def test_combined_call_prefixes_excludes_3_7_and_3_8_flash() -> None:
    """3.8/3.7 Flash are not whitelisted; 3.6-flash, gemini-4-* and 3.1-pro still are."""
    prefixes = GoogleGenAIClient._default_combined_call_prefixes
    assert "gemini-3.8-flash" not in prefixes and "gemini-3.7-flash" not in prefixes
    for model in ("gemini-3.6-flash", "gemini-4-argon", "gemini-3.1-pro"):
        assert GoogleGenAIClient._supports_combined_tools_and_schema(model, prefixes) is True


def test_reformat_model_default_is_3_6_flash() -> None:
    """The reformat default is the non-deprecated, fast 3.6 Flash."""
    assert GoogleGenAIClient._default_reformat_model == GoogleModel.GEMINI_3_6_FLASH.value


@pytest.mark.parametrize("model", ["gemini-3.8-flash", "gemini-3.7-flash"])
def test_prompt_schema_prefixes_uses_json_mode_without_response_schema(model: str) -> None:
    """Gated models get JSON mode and no server-side schema; 3.6 Flash keeps response_schema."""
    client = GoogleGenAIClient(api_key="fake")
    output_config = StructuredOutputConfig(output_type=_Answer)

    generation_config: dict = {}
    returned_schema = client._apply_structured_output_schema(generation_config, output_config, model=model)

    assert generation_config == {"response_mime_type": "application/json"}
    assert returned_schema == output_config.get_schema()

    ungated_config: dict = {}
    client._apply_structured_output_schema(ungated_config, output_config, model="gemini-3.6-flash")
    assert ungated_config["response_mime_type"] == "application/json"
    assert "response_schema" in ungated_config


def test_prompt_schema_prefixes_kwarg_overrides_default() -> None:
    """prompt_schema_prefixes=() disables the gate; a custom tuple enables it for another model."""
    output_config = StructuredOutputConfig(output_type=_Answer)

    disabled_client = GoogleGenAIClient(api_key="fake", prompt_schema_prefixes=())
    disabled_config: dict = {}
    disabled_client._apply_structured_output_schema(disabled_config, output_config, model="gemini-3.8-flash")
    assert "response_schema" in disabled_config

    custom_client = GoogleGenAIClient(api_key="fake", prompt_schema_prefixes=("test-model",))
    custom_config: dict = {}
    custom_client._apply_structured_output_schema(custom_config, output_config, model="test-model-v1")
    assert custom_config == {"response_mime_type": "application/json"}


def test_build_prompt_schema_instruction_contains_schema() -> None:
    """The instruction embeds the compact JSON schema of the requested output type."""
    client = GoogleGenAIClient(api_key="fake")

    instruction = client._build_prompt_schema_instruction(StructuredOutputConfig(output_type=_Answer))

    assert instruction is not None
    assert instruction.startswith("Respond with a single JSON object")
    assert '"properties":{"value"' in instruction


@pytest.mark.asyncio
async def test_prompt_schema_validation_recovery() -> None:
    """Tool-less ask() and invoke() recover malformed JSON instead of returning raw text."""
    raw_response = _response("not valid JSON")
    expected = _Answer(value=7)

    ask_client, ask_sdk = _mock_client(raw_response)
    ask_client._reformat_to_structured = AsyncMock(return_value=expected)
    ask_message = await ask_client.ask(
        "Return an answer",
        model="gemini-3.8-flash",
        structured_output=_Answer,
        use_tools=False,
    )
    ask_client._reformat_to_structured.assert_awaited_once()
    ask_config = ask_sdk.aio.chats.create.return_value.send_message.await_args.kwargs["config"]
    assert ask_config.response_schema is None
    assert "JSON Schema" in ask_config.system_instruction
    assert ask_message.structured_output == expected

    invoke_client, invoke_sdk = _mock_client(raw_response)
    invoke_client._reformat_to_structured = AsyncMock(return_value=expected)
    invoke_result = await invoke_client.invoke(
        "Return an answer",
        output_type=_Answer,
        model="gemini-3.8-flash",
        use_tools=False,
    )
    invoke_client._reformat_to_structured.assert_awaited_once()
    invoke_config = invoke_sdk.aio.models.generate_content.call_args.kwargs["config"]
    assert invoke_config.response_schema is None
    assert "JSON Schema" in invoke_config.system_instruction
    assert invoke_result.output == expected
