"""Unit tests for GoogleGenAIClient.ask_stream() tool-activity guard, usage, and turn_id."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, AsyncIterator, List

import pytest

from parrot.clients.google.client import GoogleGenAIClient
from parrot.models.responses import AIMessage


def _text_chunk(text: str, *, usage: Any = None) -> Any:
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason=None,
                content=SimpleNamespace(parts=[SimpleNamespace(text=text, function_call=None, thought=False)]),
            )
        ],
        usage_metadata=usage,
    )


class _FakeAsyncChat:
    """Fake google-genai async chat streaming canned rounds."""

    def __init__(self, rounds: List[List[Any]]) -> None:
        self._rounds = list(rounds)
        self.sent_messages: List[Any] = []
        self._config = SimpleNamespace(max_output_tokens=None, tools=None)

    async def send_message_stream(self, message: Any) -> AsyncIterator[Any]:
        self.sent_messages.append(message)
        chunks = self._rounds.pop(0)

        async def _gen() -> AsyncIterator[Any]:
            for chunk in chunks:
                yield chunk

        return _gen()


@pytest.mark.asyncio
async def test_ask_stream_suppresses_hallucinated_tool_activity_and_retries() -> None:
    """A leading <tool-activity> text block with no tool calls is suppressed and retried once."""
    usage_r1 = SimpleNamespace(prompt_token_count=100, candidates_token_count=40, total_token_count=140)
    usage_r2 = SimpleNamespace(prompt_token_count=150, candidates_token_count=20, total_token_count=170)
    fake_chat = _FakeAsyncChat(
        rounds=[
            [
                _text_chunk("<tool-"),
                _text_chunk("activity>\n- python_repl_pandas ok 0.0s\n</tool-activity>", usage=usage_r1),
            ],
            [
                _text_chunk("Account 50105 Payroll Processing is "),
                _text_chunk("-$2,483.27.", usage=usage_r2),
            ],
        ]
    )
    created_configs: List[Any] = []

    def _create_chat(*, model: Any, history: Any, config: Any) -> _FakeAsyncChat:
        created_configs.append(config)
        return fake_chat

    client = GoogleGenAIClient(model="gemini-3.6-flash", api_key="test-key")
    fake_sdk = SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=_create_chat)))

    async def _fake_get_client(**_: Any) -> Any:
        return fake_sdk

    client.get_client = _fake_get_client  # type: ignore[method-assign]

    yielded: List[Any] = []
    async for item in client.ask_stream(
        prompt="amount of payroll on current month",
        model="gemini-3.6-flash",
        use_tools=False,
        turn_id="expected-turn-id",
    ):
        yielded.append(item)

    text_chunks = [x for x in yielded if isinstance(x, str)]
    ai_messages = [x for x in yielded if isinstance(x, AIMessage)]

    assert "".join(text_chunks) == "Account 50105 Payroll Processing is -$2,483.27."
    assert "<tool-activity>" not in "".join(text_chunks)
    assert len(fake_chat.sent_messages) == 2
    assert "Never emit `<tool-activity>`" in fake_chat.sent_messages[1]

    assert len(ai_messages) == 1
    msg = ai_messages[0]
    assert msg.turn_id == "expected-turn-id"
    assert msg.output == "Account 50105 Payroll Processing is -$2,483.27."
    assert msg.usage.prompt_tokens == 250
    assert msg.usage.completion_tokens == 60
    assert msg.usage.total_tokens == 310


@pytest.mark.asyncio
async def test_ask_stream_passes_normal_prose_immediately_and_captures_usage() -> None:
    """Ordinary text streams without retry and still captures usage and turn_id."""
    usage = SimpleNamespace(prompt_token_count=80, candidates_token_count=12, total_token_count=92)
    fake_chat = _FakeAsyncChat(
        rounds=[
            [
                _text_chunk("Payroll "),
                _text_chunk("is -$2,483.27.", usage=usage),
            ]
        ]
    )

    client = GoogleGenAIClient(model="gemini-3.6-flash", api_key="test-key")
    fake_sdk = SimpleNamespace(aio=SimpleNamespace(chats=SimpleNamespace(create=lambda **_: fake_chat)))

    async def _fake_get_client(**_: Any) -> Any:
        return fake_sdk

    client.get_client = _fake_get_client  # type: ignore[method-assign]

    yielded = [
        item
        async for item in client.ask_stream(
            prompt="amount of payroll",
            model="gemini-3.6-flash",
            use_tools=False,
            turn_id="normal-turn-id",
        )
    ]

    text_chunks = [x for x in yielded if isinstance(x, str)]
    msg = [x for x in yielded if isinstance(x, AIMessage)][0]

    assert text_chunks == ["Payroll ", "is -$2,483.27."]
    assert len(fake_chat.sent_messages) == 1
    assert msg.turn_id == "normal-turn-id"
    assert msg.usage.prompt_tokens == 80
    assert msg.usage.completion_tokens == 12
    assert msg.usage.total_tokens == 92
