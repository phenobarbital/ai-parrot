"""Regression coverage for the default agent tool's strict OpenAI schema."""

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from jsonschema import Draft202012Validator

from parrot.clients.openai import OpenAIClient
from parrot.tools.json_tool import ToJsonArgs, ToJsonTool


@pytest.mark.asyncio
@pytest.mark.parametrize("stream", [False, True])
async def test_openai_request_has_valid_default_json_tool(stream: bool) -> None:
    """Both chat routes send a strict schema with a representable JSON-text argument."""
    client = OpenAIClient(api_key="fake-key", fallback_model=None)
    tools = [ToJsonTool()]
    sdk = MagicMock()

    class CapturedRequest(Exception):
        """Stop before making a network request."""

    captured: list[dict[str, Any]] = []

    async def capture(**kwargs: Any) -> None:
        captured.append(kwargs)
        raise CapturedRequest()

    sdk.chat.completions.create = AsyncMock(side_effect=capture)
    sdk.chat.completions.parse = AsyncMock(side_effect=capture)
    client.get_client = AsyncMock(return_value=sdk)
    await client._ensure_client()

    with pytest.raises(CapturedRequest):
        if stream:
            async for _ in client.ask_stream("Reply OK", use_tools=True, tools=tools):
                pass
        else:
            await client.ask("Reply OK", use_tools=True, tools=tools)

    assert captured
    tool = next(tool["function"] for tool in captured[0]["tools"] if tool["function"]["name"] == "to_json")
    assert tool["strict"] is True
    schema = tool["parameters"]
    Draft202012Validator.check_schema(schema)
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["data"]
    assert schema["properties"]["data"]["type"] == "string"
    assert "anyOf" not in schema["properties"]["data"]
    Draft202012Validator(schema).validate({"data": '{"rows": [1, null, {"name": "A"}]}'})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"rows": [1, None, {"name": "A"}]}, {"rows": [1, None, {"name": "A"}]}),
        ([1, "two", False, None, {"nested": [3]}], [1, "two", False, None, {"nested": [3]}]),
        (' {"rows": [1, null, {"name": "A"}]} ', {"rows": [1, None, {"name": "A"}]}),
        ('[1, "two", false, null, {"nested": [3]}]', [1, "two", False, None, {"nested": [3]}]),
        ("{}", {}),
        ("[]", []),
        ("plain text", "plain text"),
        ("{invalid JSON", "{invalid JSON"),
        ("123", "123"),
        ("null", "null"),
        ("true", "true"),
        ('"text"', '"text"'),
    ],
)
async def test_to_json_preserves_data(data: Any, expected: Any) -> None:
    """Structured JSON text and legacy Python containers serialize without data loss."""
    assert ToJsonArgs(data=data).data == data
    result = await ToJsonTool().execute(data=data)
    assert result.status == "success"
    assert json.loads(result.result) == expected
