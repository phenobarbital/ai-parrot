"""FEAT-940 terminal ownership checks across independently configured managers."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from parrot.human.manager import HumanInteractionManager
from parrot.human.models import ConsensusMode, HumanInteraction, HumanResponse, InteractionStatus, InteractionType


def _interaction() -> HumanInteraction:
    """Build a two-target first-response interaction with a unique id."""
    return HumanInteraction(
        interaction_id=f"claim-race-{uuid4()}",
        question="Approve this request?",
        interaction_type=InteractionType.APPROVAL,
        target_humans=["first", "second"],
        consensus_mode=ConsensusMode.FIRST_RESPONSE,
    )


def _gate_claims(*managers: HumanInteractionManager) -> None:
    """Synchronize each manager's first result claim to expose the NX race."""
    barrier = asyncio.Barrier(len(managers))
    for manager in managers:
        persist_result = manager._persist_result

        async def gated(result, *, persist_result=persist_result):
            await asyncio.wait_for(barrier.wait(), timeout=10)
            return await persist_result(result)

        manager._persist_result = gated


@pytest.mark.asyncio
async def test_concurrent_terminal_claims(isolated_redis) -> None:
    """AC31: response, cancellation, and timeout contenders keep one outcome."""
    emissions: list[tuple[str, object]] = []

    async def record_emission(name: str, payload: object) -> None:
        """Capture terminal emissions without changing their callback path."""
        emissions.append((name, payload))

    first = HumanInteractionManager(redis_url=isolated_redis.url, on_event=record_emission)
    second = HumanInteractionManager(redis_url=isolated_redis.url, on_event=record_emission)
    first._trigger_rehydration = AsyncMock()
    second._trigger_rehydration = AsyncMock()

    try:
        response_race = _interaction()
        isolated_redis.track(response_race.interaction_id)
        await first._persist_interaction(response_race)
        _gate_claims(first, second)

        await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=response_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second.receive_response(
                HumanResponse(
                    interaction_id=response_race.interaction_id,
                    respondent="second",
                    response_type=InteractionType.APPROVAL,
                    value=False,
                )
            ),
        )
        response_result = await first.get_result(response_race.interaction_id)
        assert response_result is not None
        assert response_result.status == InteractionStatus.COMPLETED
        assert response_result.consolidated_value in {True, False}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
        assert emissions == []

        cancel_race = _interaction()
        isolated_redis.track(cancel_race.interaction_id)
        await first._persist_interaction(cancel_race)
        first._trigger_rehydration.reset_mock()
        second._trigger_rehydration.reset_mock()

        _, cancellation_won = await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=cancel_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second.cancel_pending(cancel_race.interaction_id, reason="withdrawn"),
        )
        cancel_result = await first.get_result(cancel_race.interaction_id)
        assert cancel_result is not None
        assert cancel_result.status in {InteractionStatus.COMPLETED, InteractionStatus.CANCELLED}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
        if cancel_result.status == InteractionStatus.CANCELLED:
            assert cancellation_won is True
            assert [name for name, _ in emissions] == ["hitl.interaction.cancelled"]
        else:
            assert cancellation_won is False
            assert emissions == []

        timeout_race = _interaction()
        timeout_race.timeout = 0.01
        isolated_redis.track(timeout_race.interaction_id)
        await first._persist_interaction(timeout_race)
        first._trigger_rehydration.reset_mock()
        second._trigger_rehydration.reset_mock()

        await asyncio.gather(
            first.receive_response(
                HumanResponse(
                    interaction_id=timeout_race.interaction_id,
                    respondent="first",
                    response_type=InteractionType.APPROVAL,
                    value=True,
                )
            ),
            second._handle_timeout(timeout_race, "test"),
        )
        timeout_result = await first.get_result(timeout_race.interaction_id)
        assert timeout_result is not None
        assert timeout_result.status in {InteractionStatus.COMPLETED, InteractionStatus.TIMEOUT}
        assert first._trigger_rehydration.await_count + second._trigger_rehydration.await_count == 1
    finally:
        await first.close()
        await second.close()
