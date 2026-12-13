"""GroqClient.ask_stream() runs the tool loop between streamed rounds (FEAT-896 / issue:3e76568cae48).

The Groq SDK is mocked: ``create(stream=True)`` returns async-iterable streams of
SimpleNamespace chunks with every field explicit (a bare ``MagicMock`` has a
truthy ``delta.tool_calls``).
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any, Optional

import pytest
from pydantic import BaseModel
from unittest.mock import AsyncMock, MagicMock

from parrot.clients.groq import GroqClient
from parrot.core.exceptions import HumanInteractionInterrupt
from parrot.models import AIMessage

TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Weather for a city",
            "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
        },
    }
]


def _usage(prompt: int, completion: int) -> SimpleNamespace:
    return SimpleNamespace(
        prompt_tokens=prompt,
        completion_tokens=completion,
        total_tokens=prompt + completion,
        completion_time=None,
        prompt_time=None,
        queue_time=None,
        total_time=None,
    )


def _tc_delta(
    index: int, id: Optional[str] = None, name: Optional[str] = None, arguments: Optional[str] = None
) -> SimpleNamespace:
    """One ``delta.tool_calls`` fragment."""
    return SimpleNamespace(index=index, id=id, function=SimpleNamespace(name=name, arguments=arguments))


def _chunk(
    content: Optional[str] = None,
    tool_calls: Optional[list] = None,
    finish_reason: Optional[str] = None,
    usage: Any = None,
) -> SimpleNamespace:
    """Stream chunk with every field explicit."""
    choice = SimpleNamespace(delta=SimpleNamespace(content=content, tool_calls=tool_calls), finish_reason=finish_reason)
    return SimpleNamespace(choices=[choice], usage=usage)


def _usage_chunk(prompt: int, completion: int) -> SimpleNamespace:
    return SimpleNamespace(choices=[], usage=_usage(prompt, completion))


class _Stream:
    """Async-iterable over a fixed chunk list (returned by the mocked create())."""

    def __init__(self, chunks: list) -> None:
        self._chunks = list(chunks)

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for chunk in self._chunks:
            yield chunk


def _text_round(text: str, usage: tuple[int, int] = (5, 3)) -> _Stream:
    return _Stream([_chunk(content=text, finish_reason="stop"), _usage_chunk(*usage)])


def _tool_round(calls: list[tuple[int, str, str, str]], usage: tuple[int, int] = (5, 3)) -> _Stream:
    """A round that streams one complete tool call per tuple (index, id, name, arguments)."""
    chunks = [_chunk(tool_calls=[_tc_delta(i, id=cid, name=name, arguments=args)]) for i, cid, name, args in calls]
    chunks.append(_chunk(finish_reason="tool_calls"))
    chunks.append(_usage_chunk(*usage))
    return _Stream(chunks)


async def _make_client(rounds: Any, *, tool_result: Any = "22C", with_tools: bool = True, **client_kwargs: Any):
    """Client whose SDK returns ``rounds`` in order; records a deep copy of each request."""
    client = GroqClient(api_key="fake_key", **client_kwargs)
    client.logger = MagicMock()
    if with_tools:
        client._prepare_groq_tools = MagicMock(return_value=copy.deepcopy(TOOL_SCHEMA))
    if isinstance(tool_result, BaseException) or callable(tool_result):
        client._execute_tool = AsyncMock(side_effect=tool_result)
    else:
        client._execute_tool = AsyncMock(return_value=tool_result)

    requests: list[dict] = []
    iterator = iter(rounds) if not callable(rounds) else None

    async def _create(**kwargs: Any) -> Any:
        requests.append(copy.deepcopy(kwargs))
        return rounds() if iterator is None else next(iterator)

    sdk = MagicMock()
    sdk.chat.completions.create = AsyncMock(side_effect=_create)
    client.get_client = AsyncMock(return_value=sdk)
    await client._ensure_client()
    return client, requests


async def _drain(agen) -> tuple[list[str], Optional[AIMessage]]:
    texts: list[str] = []
    final: Optional[AIMessage] = None
    async for item in agen:
        if isinstance(item, AIMessage):
            final = item
        else:
            texts.append(item)
    return texts, final


@pytest.mark.asyncio
async def test_stream_text_only_unchanged() -> None:
    stream = _Stream([_chunk(content="Hello"), _chunk(content=" world", finish_reason="stop"), _usage_chunk(4, 2)])
    client, requests = await _make_client([stream], with_tools=False)

    texts, final = await _drain(client.ask_stream("hi"))

    assert texts == ["Hello", " world"]
    assert len(requests) == 1
    assert "tools" not in requests[0] and "tool_choice" not in requests[0]
    assert final.output == "Hello world"
    assert final.tool_calls == []
    assert final.usage.total_tokens == 6
    client._execute_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_stream_executes_tool_call_then_streams_answer() -> None:
    round1 = _Stream(
        [
            _chunk(tool_calls=[_tc_delta(0, id="call_1", name="get_weather", arguments='{"city": ')]),
            _chunk(tool_calls=[_tc_delta(0, arguments='"Madrid"}')], finish_reason="tool_calls"),
            _usage_chunk(10, 5),
        ]
    )
    round2 = _text_round("It is sunny")
    client, requests = await _make_client([round1, round2])

    texts, final = await _drain(client.ask_stream("weather in Madrid?", use_tools=True))

    client._execute_tool.assert_awaited_once_with("get_weather", {"city": "Madrid"})
    assert len(requests) == 2
    assert requests[0]["tools"] == TOOL_SCHEMA
    assert requests[0]["tool_choice"] == "auto"
    assert requests[0]["parallel_tool_calls"] is True
    second_messages = requests[1]["messages"]
    assistant = second_messages[-2]
    assert assistant["role"] == "assistant"
    assert assistant["tool_calls"] == [
        {"id": "call_1", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Madrid"}'}}
    ]
    assert second_messages[-1] == {"role": "tool", "tool_call_id": "call_1", "name": "get_weather", "content": "22C"}
    assert texts == ["It is sunny"]
    assert final.output == "It is sunny"
    assert [tc.name for tc in final.tool_calls] == ["get_weather"]
    assert final.tool_calls[0].result == "22C"
    assert final.tool_calls[0].arguments == {"city": "Madrid"}


@pytest.mark.asyncio
async def test_stream_parallel_tool_calls_by_index() -> None:
    round1 = _Stream(
        [
            _chunk(tool_calls=[_tc_delta(0, id="a", name="f", arguments='{"x": ')]),
            _chunk(tool_calls=[_tc_delta(1, id="b", name="g", arguments='{"y": 2}')]),
            _chunk(tool_calls=[_tc_delta(0, arguments="1}")], finish_reason="tool_calls"),
            _usage_chunk(5, 3),
        ]
    )
    client, requests = await _make_client([round1, _text_round("done")], tool_result=lambda name, args: f"{name}-ok")

    _, final = await _drain(client.ask_stream("go", use_tools=True))

    calls = [c.args for c in client._execute_tool.await_args_list]
    assert calls == [("f", {"x": 1}), ("g", {"y": 2})]
    tool_messages = [m for m in requests[1]["messages"] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_messages] == ["a", "b"]
    assert [m["content"] for m in tool_messages] == ["f-ok", "g-ok"]
    assert [tc.id for tc in final.tool_calls] == ["a", "b"]


@pytest.mark.asyncio
async def test_stream_use_tools_false_sends_no_tools() -> None:
    client, requests = await _make_client([_text_round("plain")], use_tools=True)
    assert client.enable_tools is True

    texts, final = await _drain(client.ask_stream("hi", use_tools=False))

    assert "tools" not in requests[0]
    assert "tool_choice" not in requests[0]
    assert "parallel_tool_calls" not in requests[0]
    client._prepare_groq_tools.assert_not_called()
    assert final.output == "plain"


@pytest.mark.asyncio
async def test_stream_accepts_basebot_kwargs() -> None:
    class Answer(BaseModel):
        text: str

    client, requests = await _make_client([_text_round("ok")])

    # The exact keywords BaseBot.ask_stream() sends (bots/base.py:2350-2368), plus an unknown one.
    agen = client.ask_stream(
        prompt="hi",
        system_prompt="be brief",
        model=None,
        temperature=0,
        history=None,
        use_tools=True,
        tool_type="none",
        max_tokens=128,
        structured_output=Answer,
        some_future_kwarg=object(),
    )
    texts, final = await _drain(agen)

    assert texts == ["ok"]
    assert final.output == "ok"
    assert requests[0]["model"] == "openai/gpt-oss-120b"
    assert requests[0]["max_tokens"] == 128
    assert "response_format" not in requests[0]
    assert requests[0]["messages"][0] == {"role": "system", "content": "be brief"}
    warnings = " ".join(str(call.args[0]) for call in client.logger.warning.call_args_list)
    assert "structured output" in warnings


@pytest.mark.asyncio
async def test_stream_round_cap_forces_tool_choice_none() -> None:
    counter = {"n": 0}

    def _always_tool_round() -> _Stream:
        counter["n"] += 1
        return _tool_round([(0, f"call_{counter['n']}", "get_weather", '{"city": "X"}')])

    client, requests = await _make_client(_always_tool_round)

    _, final = await _drain(client.ask_stream("loop", use_tools=True))

    assert len(requests) == 10
    for request in requests[:9]:
        assert request["tool_choice"] == "auto"
        assert request["tools"] == TOOL_SCHEMA
    assert requests[-1]["tool_choice"] == "none"
    assert "tools" not in requests[-1]
    assert client._execute_tool.await_count == 9
    assert len(final.tool_calls) == 9


@pytest.mark.asyncio
async def test_stream_usage_sums_rounds() -> None:
    round1 = _tool_round([(0, "call_1", "get_weather", '{"city": "Lima"}')], usage=(10, 5))
    round2 = _text_round("warm", usage=(20, 7))
    client, _ = await _make_client([round1, round2])

    _, final = await _drain(client.ask_stream("weather?", use_tools=True))

    assert final.usage.prompt_tokens == 30
    assert final.usage.completion_tokens == 12
    assert final.usage.total_tokens == 42
    assert final.usage.extra_usage["rounds"] == 2


@pytest.mark.asyncio
async def test_stream_tool_error_fed_back() -> None:
    round1 = _tool_round([(0, "call_1", "get_weather", '{"city": "Oslo"}')])
    client, requests = await _make_client([round1, _text_round("sorry")], tool_result=RuntimeError("boom"))

    texts, final = await _drain(client.ask_stream("weather?", use_tools=True))

    assert final.tool_calls[0].error == "boom"
    assert final.tool_calls[0].result is None
    assert requests[1]["messages"][-1] == {
        "role": "tool",
        "tool_call_id": "call_1",
        "name": "get_weather",
        "content": "Error: boom",
    }
    assert texts == ["sorry"]
    assert final.output == "sorry"


@pytest.mark.asyncio
async def test_stream_human_interrupt_propagates() -> None:
    round1 = _tool_round([(0, "call_h", "get_weather", '{"city": "Rome"}')])
    interrupt = HumanInteractionInterrupt("Which Rome?")
    client, requests = await _make_client([round1], tool_result=interrupt)

    with pytest.raises(HumanInteractionInterrupt) as excinfo:
        await _drain(client.ask_stream("weather?", use_tools=True))

    raised = excinfo.value
    assert raised is interrupt
    assert raised.tool_call_id == "call_h"
    assert raised.agent_name == "openai/gpt-oss-120b"
    assert raised.messages[-1]["role"] == "assistant"
    assert raised.messages[-1]["tool_calls"][0]["id"] == "call_h"
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_stream_bad_arguments_not_executed() -> None:
    round1 = _tool_round([(0, "call_bad", "get_weather", '{"city": ')])
    client, requests = await _make_client([round1, _text_round("retry")])

    _, final = await _drain(client.ask_stream("weather?", use_tools=True))

    client._execute_tool.assert_not_awaited()
    bad = final.tool_calls[0]
    assert bad.id == "call_bad"
    assert bad.error and "JSON" in bad.error
    tool_message = requests[1]["messages"][-1]
    assert tool_message["role"] == "tool" and tool_message["tool_call_id"] == "call_bad"
    assert tool_message["content"].startswith("Error:")
    assert final.output == "retry"
