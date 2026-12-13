"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import asyncpg
import pytest
from navigator_eventbus.backends.redis_streams import DefaultCodec
from redis.asyncio import Redis

from parrot.human.events import HitlLifecycleEvent
from parrot.human.journal import HitlAuditUnavailable, HitlEventJournal, HitlTransitionConflict
from parrot.human.models import HumanInteraction, HumanResponse, InteractionResult, InteractionStatus, InteractionType

TIMESTAMP = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
EVENT_ID = "00000000-0000-4000-8000-000000000101"


def _event(**overrides: object) -> HitlLifecycleEvent:
    """Create fixed, valid lifecycle evidence for journal tests."""
    values: dict[str, object] = {
        "event_id": EVENT_ID,
        "event_name": "hitl.response.rejected",
        "occurred_at": TIMESTAMP,
        "correlation_id": "correlation-1",
        "interaction_id": "interaction-1",
        "policy_id": "policy-1",
        "tier_level": 1,
        "tier_name": "support",
        "actor_kind": "human",
        "actor_id": "human:ada",
        "value": False,
    }
    values.update(overrides)
    return HitlLifecycleEvent(**values)


def _interaction(*, revision: int = 0, tier_level: int = 1) -> HumanInteraction:
    """Create an interaction snapshot with a fixed journal identity."""
    return HumanInteraction(
        interaction_id="interaction-atomic",
        question="Should this change proceed?",
        policy_id="policy-atomic",
        current_tier_level=tier_level,
        revision=revision,
    )


def _response(respondent: str, value: bool) -> HumanResponse:
    """Create a fixed approval response for the atomic interaction."""
    return HumanResponse(
        interaction_id="interaction-atomic",
        response_id=f"response-{respondent}",
        respondent=respondent,
        response_type=InteractionType.APPROVAL,
        value=value,
    )


class TestJournalAppend:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_event_id_retries(self, hitl_redis: Redis) -> None:
        """Verify identical original and assigned event retries append only once."""
        journal = HitlEventJournal(hitl_redis)
        event = _event()

        first = await journal.append(event)
        second = await journal.append(event)
        recovered = await journal.append(first)

        assert first.sequence == 1
        assert second == first
        assert recovered == first
        assert await hitl_redis.get("hitl:audit:sequence:i:interaction-1") == "1"
        assert await hitl_redis.xlen(journal.stream) == 1

    @pytest.mark.asyncio
    async def test_divergent_id_and_wrongtype_leave_no_writes(self, hitl_redis: Redis) -> None:
        """Verify immutable-ID conflicts and bad key types cannot partially append."""
        journal = HitlEventJournal(hitl_redis)
        event = _event()
        stored = await journal.append(event)
        event_key = f"hitl:audit:event:{event.event_id}"
        record_before = await hitl_redis.get(event_key)

        divergent = _event(actor_id="human:grace")
        with pytest.raises(ValueError, match="different content"):
            await journal.append(divergent)

        assert await hitl_redis.get(event_key) == record_before
        assert await hitl_redis.get("hitl:audit:sequence:i:interaction-1") == str(stored.sequence)
        assert await hitl_redis.xlen(journal.stream) == 1

        wrongtype = _event(
            event_id="00000000-0000-4000-8000-000000000102",
            correlation_id="correlation-wrongtype",
            interaction_id="interaction-wrongtype",
        )
        sequence_key = "hitl:audit:sequence:i:interaction-wrongtype"
        await hitl_redis.rpush(sequence_key, "not-an-integer")

        with pytest.raises(HitlAuditUnavailable, match="sequence key has type list"):
            await journal.append(wrongtype)

        assert await hitl_redis.lrange(sequence_key, 0, -1) == ["not-an-integer"]
        assert not await hitl_redis.exists(f"hitl:audit:event:{wrongtype.event_id}")
        assert await hitl_redis.xlen(journal.stream) == 1

    @pytest.mark.asyncio
    async def test_group_wire_format_and_sequence(self, hitl_redis: Redis) -> None:
        """Verify codec-compatible pending entries and aggregate-local sequencing."""
        journal = HitlEventJournal(hitl_redis)
        receipt = _event(
            event_id="00000000-0000-4000-8000-000000000103",
            event_name="hitl.message.received",
            interaction_id=None,
            policy_id=None,
            tier_level=None,
            tier_name=None,
            actor_kind="unknown",
            actor_id=None,
            value=None,
        )
        dispatched = _event(
            event_id="00000000-0000-4000-8000-000000000104",
            event_name="hitl.dispatch.before",
            actor_kind="agent",
            actor_id="agent:router",
            recipient="human:ada",
            delivery_id="delivery-1",
            channel="teams",
            value=None,
        )
        decision = _event(event_id="00000000-0000-4000-8000-000000000105")

        stored_receipt = await journal.append(receipt)
        stored_dispatch = await journal.append(dispatched)
        stored_decision = await journal.append(decision)

        assert stored_receipt.sequence == 1
        assert stored_dispatch.sequence == 1
        assert stored_decision.sequence == 2
        assert await hitl_redis.get("hitl:audit:sequence:c:correlation-1") == "1"
        assert await hitl_redis.get("hitl:audit:sequence:i:interaction-1") == "2"

        mapping = json.loads(await hitl_redis.get("hitl:audit:delivery:delivery-1"))
        assert mapping == {
            "attempt": "delivery-1",
            "channel": "teams",
            "interaction_id": "interaction-1",
            "recipient": "human:ada",
            "tier_level": 1,
        }

        await hitl_redis.xgroup_create(journal.stream, "hitl-audit", id="0-0")
        deliveries = await hitl_redis.xreadgroup(
            "hitl-audit",
            "audit-worker-1",
            {journal.stream: ">"},
            count=10,
            block=1000,
        )
        assert len(deliveries) == 1
        entries = deliveries[0][1]
        assert len(entries) == 3

        codec = DefaultCodec()
        envelopes = [codec.decode(fields) for _, fields in entries]
        assert [envelope.topic for envelope in envelopes] == [
            "hitl.message.received",
            "hitl.dispatch.before",
            "hitl.response.rejected",
        ]
        for envelope in envelopes:
            payload = HitlLifecycleEvent.model_validate(envelope.payload)
            assert envelope.topic == payload.event_name
            assert envelope.event_id == payload.event_id
            assert envelope.timestamp == payload.occurred_at
            assert envelope.correlation_id == payload.correlation_id
            assert envelope.schema_version == payload.schema_version

        pending = await hitl_redis.xpending(journal.stream, "hitl-audit")
        assert pending["pending"] == 3

        pool = hitl_redis.connection_pool
        byte_pool = type(pool)(
            connection_class=pool.connection_class,
            **{**pool.connection_kwargs, "decode_responses": False},
        )
        byte_client = Redis.from_pool(byte_pool)
        try:
            byte_entries = await byte_client.xrange(journal.stream)
            byte_envelope = codec.decode(byte_entries[0][1])
        finally:
            await byte_client.aclose()
        assert byte_envelope.event_id == receipt.event_id

    @pytest.mark.asyncio
    async def test_evidence_survives_the_script_unchanged(self, hitl_redis: Redis) -> None:
        """Verify empty containers and large integers are stored exactly as submitted."""
        journal = HitlEventJournal(hitl_redis)
        value = {"empty_list": [], "empty_map": {}, "big": 12345678901234567, "text": "", "none": None}
        event = _event(event_name="hitl.response.received", value=value, details={"form": []})

        stored = await journal.append(event)
        retried = await journal.append(event)
        ((_, fields),) = await hitl_redis.xrange(journal.stream)
        published = DefaultCodec().decode(fields).payload

        assert stored.value == retried.value == published["value"] == value
        assert stored.details == published["details"] == {"form": []}
        assert published["sequence"] == 1

    @pytest.mark.asyncio
    async def test_response_may_reference_a_dispatch_delivery(self, hitl_redis: Redis) -> None:
        """Verify a response referencing a delivery ID neither conflicts nor remaps it."""
        journal = HitlEventJournal(hitl_redis)
        dispatched = _event(
            event_name="hitl.dispatch.before",
            actor_kind="agent",
            actor_id="agent:router",
            recipient="human:ada",
            delivery_id="delivery-ref",
            channel="teams",
            value=None,
        )
        await journal.append(dispatched)
        mapping = await hitl_redis.get("hitl:audit:delivery:delivery-ref")

        answer = await journal.append(
            _event(event_id="00000000-0000-4000-8000-000000000106", delivery_id="delivery-ref")
        )

        assert answer.sequence == 2
        assert await hitl_redis.get("hitl:audit:delivery:delivery-ref") == mapping

    @pytest.mark.asyncio
    async def test_postgres_fixture_provides_a_disposable_database(self, hitl_postgres_dsn: str) -> None:
        """Verify the PostgreSQL fixture reaches a real server and its own database."""
        connection = await asyncpg.connect(hitl_postgres_dsn)
        try:
            name = await connection.fetchval("SELECT current_database()")
        finally:
            await connection.close()
        assert name.startswith("parrot_hitl_")

    @pytest.mark.asyncio
    async def test_journal_keys_do_not_expire(self, hitl_redis: Redis) -> None:
        """Verify sequence, event, delivery, and stream keys have no TTL."""
        journal = HitlEventJournal(hitl_redis)
        event = _event(
            event_name="hitl.dispatch.before",
            actor_kind="agent",
            actor_id="agent:router",
            recipient="human:ada",
            delivery_id="delivery-ttl",
            channel="teams",
            value=None,
        )

        await journal.append(event)

        keys = [
            "hitl:audit:sequence:i:interaction-1",
            f"hitl:audit:event:{event.event_id}",
            "hitl:audit:delivery:delivery-ttl",
            journal.stream,
        ]
        assert [await hitl_redis.ttl(key) for key in keys] == [-1, -1, -1, -1]


class TestJournalTransitions:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_atomic_progress(self, hitl_redis: Redis) -> None:
        """Commit exactly one of two concurrent partial response updates."""
        journal = HitlEventJournal(hitl_redis)
        interaction = _interaction()
        initial_event = _event(
            event_id="00000000-0000-4000-8000-000000000201",
            interaction_id=interaction.interaction_id,
            event_name="hitl.interaction.requested",
            value=None,
        )
        await journal.commit_progress(
            before=None,
            after=interaction,
            responses=[],
            events=[initial_event],
            ttl=60,
        )
        assert interaction.revision == 0

        first_before = interaction.model_copy(deep=True)
        second_before = interaction.model_copy(deep=True)
        first_after = interaction.model_copy(update={"status": InteractionStatus.PARTIAL})
        second_after = interaction.model_copy(update={"status": InteractionStatus.PARTIAL})
        first_response = _response("human:ada", True)
        second_response = _response("human:grace", False)
        first_event = _event(
            event_id="00000000-0000-4000-8000-000000000202",
            interaction_id=interaction.interaction_id,
            event_name="hitl.response.received",
            response_id=first_response.response_id,
            value=True,
        )
        second_event = _event(
            event_id="00000000-0000-4000-8000-000000000203",
            interaction_id=interaction.interaction_id,
            event_name="hitl.response.received",
            response_id=second_response.response_id,
            actor_id="human:grace",
            value=False,
        )
        pool = hitl_redis.connection_pool
        second_pool = type(pool)(connection_class=pool.connection_class, **pool.connection_kwargs)
        second_client = Redis.from_pool(second_pool)
        try:
            outcomes = await asyncio.gather(
                journal.commit_progress(
                    before=first_before,
                    after=first_after,
                    responses=[first_response],
                    events=[first_event],
                    ttl=60,
                ),
                HitlEventJournal(second_client).commit_progress(
                    before=second_before,
                    after=second_after,
                    responses=[second_response],
                    events=[second_event],
                    ttl=60,
                ),
                return_exceptions=True,
            )
        finally:
            await second_client.aclose()

        assert sum(result is None for result in outcomes) == 1
        assert sum(isinstance(result, HitlTransitionConflict) for result in outcomes) == 1
        stored = HumanInteraction.model_validate_json(await hitl_redis.get("hitl:interaction:interaction-atomic"))
        stored_responses = [
            HumanResponse.model_validate(item)
            for item in json.loads(await hitl_redis.get("hitl:responses:interaction-atomic"))
        ]
        assert stored.revision == 1
        assert len(stored_responses) == 1
        assert stored_responses[0].respondent in {"human:ada", "human:grace"}
        assert 0 < await hitl_redis.ttl("hitl:interaction:interaction-atomic") <= 60

    @pytest.mark.asyncio
    async def test_atomic_terminal(self, hitl_redis: Redis) -> None:
        """Allow one terminal winner and reject a stale nonterminal snapshot."""
        journal = HitlEventJournal(hitl_redis)
        interaction = _interaction()
        await journal.commit_progress(
            before=None,
            after=interaction,
            responses=[],
            events=[
                _event(
                    event_id="00000000-0000-4000-8000-000000000204",
                    interaction_id=interaction.interaction_id,
                    event_name="hitl.interaction.requested",
                    value=None,
                )
            ],
            ttl=60,
        )
        result = InteractionResult(
            interaction_id=interaction.interaction_id,
            status=InteractionStatus.COMPLETED,
            tier_level=interaction.current_tier_level,
            consolidated_value=True,
        )
        winner_event = _event(
            event_id="00000000-0000-4000-8000-000000000205",
            interaction_id=interaction.interaction_id,
            event_name="hitl.interaction.completed",
            value=True,
        )
        loser_event = _event(
            event_id="00000000-0000-4000-8000-000000000206",
            interaction_id=interaction.interaction_id,
            event_name="hitl.interaction.completed",
            value=True,
        )

        outcomes = await asyncio.gather(
            journal.commit_terminal(interaction=interaction, result=result, events=[winner_event]),
            journal.commit_terminal(interaction=interaction, result=result, events=[loser_event]),
        )

        assert sorted(outcomes) == [False, True]
        assert await journal.commit_terminal(interaction=interaction, result=result, events=[winner_event]) is False
        # A losing worker derives the same terminal event ID with its own content.
        rival_event = winner_event.model_copy(update={"actor_id": "human:rival"})
        assert await journal.commit_terminal(interaction=interaction, result=result, events=[rival_event]) is False
        assert await hitl_redis.xlen(journal.stream) == 2
        assert await hitl_redis.ttl("hitl:result:interaction-atomic") > 86000

        stale = _interaction()
        await hitl_redis.delete("hitl:result:interaction-atomic")
        updated = stale.model_copy(update={"status": InteractionStatus.PARTIAL})
        await journal.commit_progress(
            before=stale,
            after=updated,
            responses=[_response("human:ada", True)],
            events=[
                _event(
                    event_id="00000000-0000-4000-8000-000000000207",
                    interaction_id=interaction.interaction_id,
                    event_name="hitl.response.received",
                    value=True,
                )
            ],
            ttl=60,
        )
        with pytest.raises(HitlTransitionConflict, match="revision or tier changed"):
            await journal.commit_terminal(
                interaction=stale,
                result=result,
                events=[winner_event],
            )

    @pytest.mark.asyncio
    async def test_batch_preflight_no_partial_writes(self, hitl_redis: Redis) -> None:
        """Reject malformed and corrupted batches before changing operational state."""
        journal = HitlEventJournal(hitl_redis)
        interaction = _interaction()
        first_event = _event(
            event_id="00000000-0000-4000-8000-000000000208",
            interaction_id=interaction.interaction_id,
            event_name="hitl.interaction.requested",
            value=None,
        )
        await journal.commit_progress(
            before=None,
            after=interaction,
            responses=None,
            events=[first_event],
            ttl=60,
        )
        before_state = await hitl_redis.get("hitl:interaction:interaction-atomic")
        before_stream = await hitl_redis.xlen(journal.stream)
        update = interaction.model_copy(update={"status": InteractionStatus.PARTIAL})

        with pytest.raises(ValueError, match="must not be empty"):
            await journal.commit_progress(before=interaction, after=update, responses=[], events=[], ttl=60)

        with pytest.raises(ValueError, match="all responses must belong"):
            await journal.commit_progress(
                before=interaction,
                after=update,
                responses=[
                    HumanResponse(
                        interaction_id="foreign-interaction",
                        respondent="human:ada",
                        response_type=InteractionType.APPROVAL,
                        value=True,
                    )
                ],
                events=[
                    _event(
                        event_id="00000000-0000-4000-8000-000000000209",
                        interaction_id=interaction.interaction_id,
                        event_name="hitl.response.received",
                        value=True,
                    )
                ],
                ttl=60,
            )

        with pytest.raises(ValueError, match="different content"):
            await journal.commit_progress(
                before=interaction,
                after=update,
                responses=[_response("human:ada", True)],
                events=[
                    _event(
                        event_id=first_event.event_id,
                        interaction_id=interaction.interaction_id,
                        actor_id="human:grace",
                    )
                ],
                ttl=60,
            )

        await hitl_redis.delete("hitl:audit:sequence:i:interaction-atomic")
        await hitl_redis.rpush("hitl:audit:sequence:i:interaction-atomic", "corrupt")
        with pytest.raises(HitlAuditUnavailable, match="sequence key has type list"):
            await journal.commit_progress(
                before=interaction,
                after=update,
                responses=[_response("human:ada", True)],
                events=[
                    _event(
                        event_id="00000000-0000-4000-8000-000000000209",
                        interaction_id=interaction.interaction_id,
                        event_name="hitl.response.received",
                        value=True,
                    )
                ],
                ttl=60,
            )

        assert await hitl_redis.get("hitl:interaction:interaction-atomic") == before_state
        assert await hitl_redis.xlen(journal.stream) == before_stream
        assert not await hitl_redis.exists("hitl:responses:interaction-atomic")
        assert not await hitl_redis.exists("hitl:audit:event:00000000-0000-4000-8000-000000000209")

    @pytest.mark.asyncio
    async def test_retry_and_expiry(self, hitl_redis: Redis) -> None:
        """Keep immutable evidence after operational state expires and retry safely."""
        journal = HitlEventJournal(hitl_redis)
        interaction = _interaction()
        event = _event(
            event_id="00000000-0000-4000-8000-000000000210",
            interaction_id=interaction.interaction_id,
            event_name="hitl.interaction.requested",
            value=None,
        )
        await journal.commit_progress(before=None, after=interaction, responses=[], events=[event], ttl=1)

        stored = await journal.append(event)
        assert stored.sequence == 1
        await asyncio.sleep(1.1)

        assert await hitl_redis.get("hitl:interaction:interaction-atomic") is None
        assert await hitl_redis.get("hitl:responses:interaction-atomic") is None
        assert await hitl_redis.exists(f"hitl:audit:event:{event.event_id}")
        assert await hitl_redis.xlen(journal.stream) == 1
        assert await hitl_redis.ttl(f"hitl:audit:event:{event.event_id}") == -1


class TestLegacyInteractions:
    """Verify interactions stored before revisions existed can still progress."""

    @pytest.mark.asyncio
    async def test_progress_and_terminal_without_stored_revision(self, hitl_redis: Redis) -> None:
        """Verify a legacy snapshot is journaled from its next observed step."""
        journal = HitlEventJournal(hitl_redis)
        interaction = HumanInteraction(interaction_id="interaction-legacy", question="Approve?")
        legacy = interaction.model_dump(mode="json")
        del legacy["revision"], legacy["current_tier_level"]
        await hitl_redis.set("hitl:interaction:interaction-legacy", json.dumps(legacy), ex=60)

        after = interaction.model_copy()
        await journal.commit_progress(
            before=interaction,
            after=after,
            responses=None,
            events=[_event(interaction_id="interaction-legacy")],
            ttl=60,
        )
        assert after.revision == 1

        legacy_terminal = interaction.model_copy(update={"interaction_id": "interaction-legacy-2"})
        stored = {**legacy, "interaction_id": "interaction-legacy-2"}
        await hitl_redis.set("hitl:interaction:interaction-legacy-2", json.dumps(stored), ex=60)
        won = await journal.commit_terminal(
            interaction=legacy_terminal,
            result=InteractionResult(interaction_id="interaction-legacy-2", status="completed"),
            events=[_event(event_id="00000000-0000-4000-8000-000000000199", interaction_id="interaction-legacy-2")],
        )
        assert won is True


class TestDeliveryIndex:
    """Delivery attempts are listed per interaction without a keyspace scan."""

    @pytest.mark.asyncio
    async def test_attempts_are_listed_once_oldest_first(self, hitl_redis: Redis) -> None:
        """Both write paths index a new attempt once and keep interactions apart."""
        journal = HitlEventJournal(hitl_redis)

        def attempt(number: int, event_name: str = "hitl.dispatch.before", **overrides: object) -> HitlLifecycleEvent:
            values: dict[str, object] = {
                "event_id": f"00000000-0000-4000-8000-{number:012d}",
                "event_name": event_name,
                "interaction_id": "interaction-atomic",
                "delivery_id": f"delivery-{number}",
                "channel": "web",
                "recipient": "human:ada",
                "value": None,
            }
            values.update(overrides)
            return _event(**values)

        interaction = _interaction()
        await journal.commit_progress(before=None, after=interaction, responses=None, events=[attempt(1)], ttl=60)
        await journal.append(attempt(2))
        outcome = attempt(3, "hitl.dispatch.sent", delivery_id="delivery-1")
        stored = await journal.append(outcome)
        await journal.append(stored)
        await journal.append(attempt(4, interaction_id="interaction-other"))

        listed = await journal.deliveries("interaction-atomic")

        assert [item["attempt"] for item in listed] == ["delivery-1", "delivery-2"]
        assert await hitl_redis.ttl("hitl:audit:deliveries:interaction-atomic") == -1
        assert await journal.deliveries("interaction-unknown") == []
