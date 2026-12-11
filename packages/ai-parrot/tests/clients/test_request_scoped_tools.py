"""Per-call ``tools=`` must reach the model and dispatch, without staying in the shared ToolManager."""

import importlib

import pytest

from parrot.clients.openai_base import OpenAIBaseClient
from parrot.tools.manager import ToolDefinition, ToolManager

CLIENTS = [
    ("parrot.clients.openai_base", "OpenAIBaseClient"),
    ("parrot.clients.openai.client", "OpenAIClient"),
    ("parrot.clients.anthropic.client", "AnthropicClient"),
    ("parrot.clients.amazon.bedrock", "BedrockConverseBase"),
    ("parrot.clients.groq.client", "GroqClient"),
    ("parrot.clients.meta.client", "MetaClient"),
    ("parrot.clients.zai.client", "ZaiClient"),
]


class _Stop(Exception):
    """Ends the call once the request has been observed."""


class _ProbeClient(OpenAIBaseClient):
    """OpenAI-compatible client that records what it would send and runs the per-call tool."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.offered: list[str] = []
        self.results: list[object] = []

    async def _chat_completion(self, model, messages, use_tools=False, **kwargs):
        self.offered = [tool["function"]["name"] for tool in kwargs.get("tools") or []]
        if "per_call" in self.offered:
            self.results.append(await self._execute_tool("per_call", {}))
        raise _Stop()


async def _answer() -> str:
    return "ran"


def _tool(name: str) -> ToolDefinition:
    return ToolDefinition(
        name=name, description=name, input_schema={"type": "object", "properties": {}}, function=_answer
    )


def _client() -> _ProbeClient:
    manager = ToolManager()
    manager.register_tool(_tool("registered"))
    client = _ProbeClient(api_key="test", base_url="http://localhost:1", model="probe-model")
    client.tool_manager = manager
    return client


async def _call(client: _ProbeClient, method: str, **kwargs) -> None:
    with pytest.raises(Exception):
        if method == "ask":
            await client.ask("hi", **kwargs)
        else:
            async for _ in client.ask_stream("hi", **kwargs):
                pass


@pytest.mark.parametrize("method", ["ask", "ask_stream"])
async def test_per_call_tool_is_offered_dispatched_and_not_retained(method):
    client = _client()

    await _call(client, method, tools=[_tool("per_call")], use_tools=True)

    assert "per_call" in client.offered
    assert client.results == ["ran"]
    assert client.tool_manager.list_tools() == ["registered"]


async def test_next_call_cannot_see_or_run_an_earlier_calls_tool():
    client = _client()
    await _call(client, "ask", tools=[_tool("per_call")], use_tools=True)

    await _call(client, "ask", use_tools=True)

    assert client.offered == ["registered"]
    assert await client._execute_tool("per_call", {}) != "ran"


async def test_schema_dict_tools_are_scoped_too():
    client = _client()
    schema = {"name": "from_dict", "description": "d", "parameters": {"type": "object", "properties": {}}}

    await _call(client, "ask", tools=[schema], use_tools=True)

    assert "from_dict" in client.offered
    assert client.tool_manager.list_tools() == ["registered"]


@pytest.mark.parametrize(("module", "name"), CLIENTS)
def test_clients_declaring_enforced_request_tools_scope_every_entry_point(module, name):
    cls = getattr(importlib.import_module(module), name)

    assert cls.supports_enforced_request_tools is True
    for method in ("ask", "ask_stream", "invoke"):
        owner = next(klass for klass in cls.__mro__ if method in klass.__dict__)
        if owner is cls or method != "invoke":
            assert getattr(getattr(cls, method), "__request_scoped_tools__", False), f"{name}.{method}"
