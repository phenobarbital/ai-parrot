"""Prompt caching on the Bedrock Converse client: ``cachePoint`` placement and gating."""

from types import SimpleNamespace
from unittest.mock import PropertyMock, patch

import pytest

from parrot.bots.abstract import AbstractBot
from parrot.bots.prompts.segments import CacheableSegment
from parrot.clients.amazon.bedrock import (
    MAX_CACHE_POINTS,
    BedrockConverseClient,
    supports_prompt_cache,
)
from parrot.clients.base import AbstractClient

CACHE_POINT = {"cachePoint": {"type": "default"}}
RESPONSE = {
    "output": {"message": {"role": "assistant", "content": [{"text": "Hi!"}]}},
    "stopReason": "end_turn",
    "usage": {"inputTokens": 10, "outputTokens": 5},
}


def _client(model: str = "claude-sonnet-4-5") -> BedrockConverseClient:
    return BedrockConverseClient(model=model)


def _payload(client: BedrockConverseClient, model: str = "claude-sonnet-4-5") -> dict:
    return {"modelId": client._translate_model(model)}


def _sdk_handle(members: dict) -> SimpleNamespace:
    """An SDK handle whose SystemContentBlock shape has ``members``."""
    shape = SimpleNamespace(members=members)
    service_model = SimpleNamespace(shape_for=lambda name: shape)
    return SimpleNamespace(meta=SimpleNamespace(service_model=service_model))


@pytest.fixture
def new_sdk():
    """Pin the SDK capability check: these tests must not depend on the installed botocore."""
    with patch.object(BedrockConverseClient, "_sdk_accepts_cache_point", return_value=True):
        yield


class TestSupportsPromptCache:
    @pytest.mark.parametrize(
        "model_id",
        [
            "us.anthropic.claude-sonnet-5-20260101-v1:0",
            "anthropic.claude-3-7-sonnet-20250219-v1:0",
            "us.amazon.nova-pro-v1:0",
        ],
    )
    def test_supported_families(self, model_id):
        assert supports_prompt_cache(model_id) is True

    @pytest.mark.parametrize("model_id", ["meta.llama3-70b-instruct-v1:0", "mistral.mistral-large-2407-v1:0", "", None])
    def test_unsupported_families(self, model_id):
        assert supports_prompt_cache(model_id) is False


@pytest.mark.usefixtures("new_sdk")
class TestApplyCacheHints:
    def test_checkpoint_follows_the_cacheable_prefix(self):
        client = _client()
        segments = [
            CacheableSegment(text="identity", cacheable=True),
            CacheableSegment(text="rules", cacheable=True),
            CacheableSegment(text="today is Friday", cacheable=False),
        ]
        payload = client._apply_cache_hints(_payload(client), segments)
        assert payload["system"] == [{"text": "identity\n\nrules"}, CACHE_POINT, {"text": "today is Friday"}]

    def test_text_is_the_same_as_the_flattened_prompt(self):
        client = _client()
        segments = [
            CacheableSegment(text="a", cacheable=True),
            CacheableSegment(text="b", cacheable=False),
            CacheableSegment(text="c", cacheable=True),
        ]
        payload = client._apply_cache_hints(_payload(client), segments)
        texts = [block["text"] for block in payload["system"] if "text" in block]
        assert "\n\n".join(texts) == client._resolve_system_prompt(segments)

    def test_no_cacheable_segment_writes_no_checkpoint(self):
        client = _client()
        payload = client._apply_cache_hints(_payload(client), [CacheableSegment(text="dynamic", cacheable=False)])
        assert payload["system"] == [{"text": "dynamic"}]

    def test_blank_segments_are_dropped(self):
        client = _client()
        segments = [CacheableSegment(text="  ", cacheable=True), CacheableSegment(text="kept", cacheable=True)]
        payload = client._apply_cache_hints(_payload(client), segments)
        assert payload["system"] == [{"text": "kept"}, CACHE_POINT]

    def test_only_blank_segments_leave_system_unset(self):
        client = _client()
        payload = client._apply_cache_hints(_payload(client), [CacheableSegment(text="", cacheable=True)])
        assert "system" not in payload

    def test_at_most_max_cache_points(self):
        client = _client()
        segments = []
        for index in range(MAX_CACHE_POINTS + 2):
            segments.append(CacheableSegment(text=f"static {index}", cacheable=True))
            segments.append(CacheableSegment(text=f"dynamic {index}", cacheable=False))
        blocks = client._apply_cache_hints(_payload(client), segments)["system"]
        assert sum(1 for block in blocks if "cachePoint" in block) == MAX_CACHE_POINTS
        # The earliest cacheable blocks are the ones left unmarked.
        assert blocks[:4] == [
            {"text": "static 0"},
            {"text": "dynamic 0"},
            {"text": "static 1"},
            {"text": "dynamic 1"},
        ]
        assert blocks[4:6] == [{"text": "static 2"}, CACHE_POINT]

    def test_unsupported_model_gets_text_only(self):
        client = _client()
        payload = {"modelId": "meta.llama3-70b-instruct-v1:0"}
        client._apply_cache_hints(payload, [CacheableSegment(text="identity", cacheable=True)])
        assert payload["system"] == [{"text": "identity"}]

    def test_checkpoint_blocks_are_independent_objects(self):
        client = _client()
        segments = [
            CacheableSegment(text="a", cacheable=True),
            CacheableSegment(text="b", cacheable=False),
            CacheableSegment(text="c", cacheable=True),
        ]
        blocks = client._apply_cache_hints(_payload(client), segments)["system"]
        points = [block for block in blocks if "cachePoint" in block]
        assert len(points) == 2 and points[0] is not points[1]


class TestSdkCapability:
    def test_old_sdk_gets_text_only(self):
        client = _client()
        handle = _sdk_handle({"text": object(), "guardContent": object()})
        with patch.object(BedrockConverseClient, "client", new_callable=PropertyMock, return_value=handle):
            payload = client._apply_cache_hints(_payload(client), [CacheableSegment(text="identity", cacheable=True)])
        assert payload["system"] == [{"text": "identity"}]

    def test_new_sdk_gets_the_checkpoint(self):
        client = _client()
        handle = _sdk_handle({"text": object(), "cachePoint": object()})
        with patch.object(BedrockConverseClient, "client", new_callable=PropertyMock, return_value=handle):
            payload = client._apply_cache_hints(_payload(client), [CacheableSegment(text="identity", cacheable=True)])
        assert payload["system"] == [{"text": "identity"}, CACHE_POINT]

    def test_unreadable_service_model_is_treated_as_capable(self):
        client = _client()
        broken = PropertyMock(side_effect=RuntimeError("no client"))
        with patch.object(BedrockConverseClient, "client", new_callable=lambda: broken):
            assert client._sdk_accepts_cache_point() is True


@pytest.mark.usefixtures("new_sdk")
class TestAsk:
    @pytest.mark.asyncio
    async def test_prompt_cache_sends_no_additional_model_field(self):
        client = _client()
        with patch.object(client, "_sdk_create", return_value=RESPONSE) as create:
            await client.ask("Hello", system_prompt="You are helpful.", prompt_cache=True)
        sent = create.call_args[0][0]
        assert sent["system"] == [{"text": "You are helpful."}, CACHE_POINT]
        assert "additionalModelRequestFields" not in sent

    @pytest.mark.asyncio
    async def test_plain_string_without_flag_is_not_cached(self):
        client = _client()
        with patch.object(client, "_sdk_create", return_value=RESPONSE) as create:
            await client.ask("Hello", system_prompt="You are helpful.")
        assert create.call_args[0][0]["system"] == [{"text": "You are helpful."}]

    @pytest.mark.asyncio
    async def test_segmented_prompt_is_cached_without_the_flag(self):
        client = _client()
        segments = [
            CacheableSegment(text="identity", cacheable=True),
            CacheableSegment(text="request context", cacheable=False),
        ]
        with patch.object(client, "_sdk_create", return_value=RESPONSE) as create:
            await client.ask("Hello", system_prompt=segments)
        assert create.call_args[0][0]["system"] == [{"text": "identity"}, CACHE_POINT, {"text": "request context"}]

    @pytest.mark.asyncio
    async def test_schema_instruction_lands_after_the_checkpoint(self):
        client = _client()
        segments = [CacheableSegment(text="identity", cacheable=True)]
        schema = {"type": "object", "properties": {"answer": {"type": "string"}}}
        response = {**RESPONSE, "output": {"message": {"role": "assistant", "content": [{"text": '{"answer": "x"}'}]}}}
        with patch.object(client, "_sdk_create", return_value=response) as create:
            await client.ask("Hello", system_prompt=segments, output_schema=schema)
        system = create.call_args[0][0]["system"]
        assert system[:2] == [{"text": "identity"}, CACHE_POINT]
        assert len(system) == 3 and "valid JSON" in system[2]["text"]


@pytest.mark.usefixtures("new_sdk")
class TestAskStream:
    @pytest.mark.asyncio
    async def test_segmented_prompt_is_cached_when_streaming(self):
        client = _client()
        sent: dict = {}

        async def events():
            yield {"contentBlockDelta": {"delta": {"text": "Hi"}}}
            yield {"messageStop": {"stopReason": "end_turn"}}
            yield {"metadata": {"usage": {"inputTokens": 3, "outputTokens": 1}}}

        async def fake_stream(payload, handle=None):
            sent.update(payload)
            return events()

        segments = [CacheableSegment(text="identity", cacheable=True)]
        with patch.object(client, "_sdk_stream", fake_stream):
            async for _ in client.ask_stream("Hello", system_prompt=segments):
                pass
        assert sent["system"] == [{"text": "identity"}, CACHE_POINT]


class TestInvoke:
    @pytest.mark.asyncio
    async def test_segmented_prompt_collapses_to_text(self):
        client = _client()
        segments = [CacheableSegment(text="identity", cacheable=True), CacheableSegment(text="ctx", cacheable=False)]
        with patch.object(client, "_sdk_create", return_value=RESPONSE) as create:
            await client.invoke("Hello", system_prompt=segments)
        assert create.call_args[0][0]["system"] == [{"text": "identity\n\nctx"}]


def test_client_has_its_own_cache_translator():
    """A bot hands segments only to a client that overrides ``_apply_cache_hints``."""
    assert BedrockConverseClient._apply_cache_hints is not AbstractClient._apply_cache_hints
    accepts = getattr(AbstractBot, "_client_accepts_prompt_segments", None)
    if accepts is not None:
        assert accepts(BedrockConverseClient) is True
