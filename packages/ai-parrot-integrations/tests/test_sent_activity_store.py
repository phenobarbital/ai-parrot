"""Per-delivery sent-activity storage and legacy compatibility."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from botbuilder.schema import ConversationReference

from parrot.integrations.msteams.proactive import SentActivityStore


@pytest.fixture
def redis() -> MagicMock:
    """Return an in-memory async Redis API for the store's operations."""
    values: dict[str, str] = {}
    client = MagicMock()
    client.get = AsyncMock(side_effect=lambda key: values.get(key))
    client.setex = AsyncMock(side_effect=lambda key, ttl, value: values.update({key: value}))
    client.delete = AsyncMock(side_effect=lambda key: values.pop(key, None))
    return client


def _reference(activity_id: str) -> ConversationReference:
    """Build a distinguishable conversation reference."""
    return ConversationReference(
        activity_id=activity_id,
        channel_id="msteams",
        service_url="https://smba.trafficmanager.net/",
    )


@pytest.mark.asyncio
async def test_sent_store_per_delivery_roundtrip(redis: MagicMock) -> None:
    """Two recipients retain independent activity ids, questions and references."""
    store = SentActivityStore(redis, ttl=321)

    await store.set("interaction", _reference("ref-one"), "activity-one", "one@example.com", "delivery-one", "Q1")
    await store.set("interaction", _reference("ref-two"), "activity-two", "two@example.com", "delivery-two", "Q2")

    first = await store.get("interaction", "delivery-one")
    second = await store.get("interaction", "delivery-two")
    latest = await store.get("interaction")

    assert first is not None
    assert first["activity_id"] == "activity-one"
    assert first["recipient"] == "one@example.com"
    assert first["question"] == "Q1"
    assert first["conversation_reference"].activity_id == "ref-one"
    assert second is not None
    assert second["activity_id"] == "activity-two"
    assert second["recipient"] == "two@example.com"
    assert second["question"] == "Q2"
    assert second["conversation_reference"].activity_id == "ref-two"
    assert latest is not None
    assert latest["activity_id"] == "activity-two"
    assert {call.args[1] for call in redis.setex.await_args_list} == {321}
    assert [call.args[0] for call in redis.setex.await_args_list] == [
        "hitl:teams:sent:interaction",
        "hitl:teams:sent:interaction:delivery-one",
        "hitl:teams:sent:interaction",
        "hitl:teams:sent:interaction:delivery-two",
    ]


@pytest.mark.asyncio
async def test_sent_store_falls_back_to_interaction_key(redis: MagicMock) -> None:
    """Old one-key records remain readable after deployment."""
    store = SentActivityStore(redis)
    await store.set("legacy", _reference("legacy-ref"), "legacy-activity", "legacy@example.com")

    legacy = await store.get("legacy")
    fallback = await store.get("legacy", "missing-delivery")

    assert legacy is not None
    assert fallback is not None
    assert fallback["activity_id"] == "legacy-activity"
    assert fallback["recipient"] == "legacy@example.com"
    assert fallback["conversation_reference"].activity_id == "legacy-ref"
    assert "question" not in fallback


@pytest.mark.asyncio
async def test_sent_store_delete_is_per_delivery(redis: MagicMock) -> None:
    """Deleting one key retains the other delivery and latest-send record."""
    store = SentActivityStore(redis)
    await store.set("interaction", _reference("ref-one"), "activity-one", "one@example.com", "delivery-one")
    await store.set("interaction", _reference("ref-two"), "activity-two", "two@example.com", "delivery-two")

    await store.delete("interaction", "delivery-one")
    await store.delete("interaction", "delivery-one")

    assert await redis.get("hitl:teams:sent:interaction:delivery-one") is None
    assert await redis.get("hitl:teams:sent:interaction:delivery-two") is not None
    assert await redis.get("hitl:teams:sent:interaction") is not None
    assert [call.args[0] for call in redis.delete.await_args_list] == [
        "hitl:teams:sent:interaction:delivery-one",
        "hitl:teams:sent:interaction:delivery-one",
    ]

    await store.delete("interaction")

    assert await redis.get("hitl:teams:sent:interaction") is None
    assert await redis.get("hitl:teams:sent:interaction:delivery-two") is not None


@pytest.mark.asyncio
async def test_sent_store_invalid_json_and_failures_are_best_effort(redis: MagicMock) -> None:
    """Serialization and Redis failures are logged and do not escape."""
    store = SentActivityStore(redis)
    redis.get = AsyncMock(return_value="not-json")
    assert await store.get("interaction", "delivery") is None

    redis.get = AsyncMock(side_effect=RuntimeError("redis unavailable"))
    assert await store.get("interaction", "delivery") is None

    redis.setex = AsyncMock(side_effect=RuntimeError("redis unavailable"))
    await store.set("interaction", _reference("ref"), "activity", "user@example.com", "delivery")

    invalid_reference = MagicMock(spec=ConversationReference)
    invalid_reference.serialize.side_effect = ValueError("cannot serialize")
    await store.set("interaction", invalid_reference, "activity", "user@example.com", "delivery")

    redis.delete = AsyncMock(side_effect=RuntimeError("redis unavailable"))
    await store.delete("interaction", "delivery")


@pytest.mark.asyncio
async def test_sent_store_closed_delivery_does_not_fall_back(redis: MagicMock) -> None:
    """A deleted delivery never resolves to the latest card of a per-delivery send."""
    store = SentActivityStore(redis)
    await store.set("interaction", _reference("ref-one"), "activity-one", "one@example.com", "delivery-one")

    await store.delete("interaction", "delivery-one")

    assert await store.get("interaction", "delivery-one") is None
    assert await store.get("interaction") is not None
