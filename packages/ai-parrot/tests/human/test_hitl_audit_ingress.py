"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import ValidationError

from parrot.bots.base import BaseBot
from parrot.human.events import HitlLifecycleEvent
from parrot.human.ingress import HitlMessageContext, current_hitl_message, hitl_message_scope
from parrot.human.journal import HitlEventJournal

RECEIVED_AT = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)


class RecordingJournal(HitlEventJournal):
    """Record successful appends without requiring an external Redis service."""

    def __init__(self, *, failure: Exception | None = None) -> None:
        """Create a deterministic journal double.

        Args:
            failure: Exception raised instead of recording an append.
        """

        self.failure = failure
        self.attempts: list[HitlLifecycleEvent] = []
        self.events: list[HitlLifecycleEvent] = []

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Record one append attempt and return assigned immutable evidence."""

        self.attempts.append(event)
        if self.failure is not None:
            raise self.failure
        stored = event.model_copy(update={"sequence": len(self.events) + 1})
        self.events.append(stored)
        return stored


class TestMessageScope:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_fresh_receipt_and_full_question(self) -> None:
        """Verify fresh receipt evidence, trusted identity, and UTC validation."""

        journal = RecordingJournal()
        question = f"Approve this payload? {'x' * 700}"

        async with hitl_message_scope(
            journal,
            question=question,
            source_agent="agent:reviewer",
            user_id="human:ada",
            session_id="session-1",
            channel="web",
            received_at=RECEIVED_AT,
        ) as context:
            assert current_hitl_message() is context
            assert context.user_id == "human:ada"
            assert context.session_id == "session-1"
            assert context.channel == "web"
            UUID(context.correlation_id)
            UUID(context.source_message_id)
            with pytest.raises(ValidationError, match="frozen"):
                context.user_id = "human:mallory"

        assert current_hitl_message() is None
        assert len(journal.events) == 1
        receipt = journal.events[0]
        assert receipt.event_name == "hitl.message.received"
        assert receipt.event_id == receipt.source_message_id == context.source_message_id
        assert receipt.correlation_id == context.correlation_id
        assert receipt.occurred_at == context.received_at == RECEIVED_AT
        assert receipt.interaction_id is None
        assert receipt.actor_kind == "human"
        assert receipt.actor_id == "human:ada"
        assert receipt.source_agent == "agent:reviewer"
        assert receipt.session_id == "session-1"
        assert receipt.channel == "web"
        assert receipt.details == {"question": question}

        async with hitl_message_scope(
            journal,
            question="Anonymous request",
            source_agent="agent:reviewer",
            user_id="anonymous",
            session_id=None,
            received_at=RECEIVED_AT,
        ) as anonymous_context:
            assert anonymous_context.user_id == "anonymous"
            anonymous_receipt = journal.events[-1]
            assert anonymous_receipt.actor_kind == "unknown"
            assert anonymous_receipt.actor_id is None

        with pytest.raises(ValueError, match="timezone-aware UTC"):
            async with hitl_message_scope(
                journal,
                question="Untrusted clock",
                source_agent="agent:reviewer",
                user_id="human:ada",
                session_id="session-1",
                received_at=datetime(2026, 12, 4, 9, 30),
            ):
                pytest.fail("a naive receipt timestamp must fail before yield")
        assert len(journal.events) == 2
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_nested_and_resume_reuse(self) -> None:
        """Verify nested and explicitly resumed operations emit no new receipt."""

        journal = RecordingJournal()
        async with hitl_message_scope(
            journal,
            question="Original question",
            source_agent="agent:origin",
            user_id="human:ada",
            session_id="session-original",
            channel="teams",
            received_at=RECEIVED_AT,
        ) as original:
            async with hitl_message_scope(
                journal,
                question="Nested question must not replace evidence",
                source_agent="agent:nested",
                user_id="human:grace",
                session_id="session-nested",
                channel="web",
            ) as nested:
                assert nested is original
                assert current_hitl_message() is original
                assert len(journal.events) == 1
            assert current_hitl_message() is original

        resumed = HitlMessageContext(
            correlation_id=original.correlation_id,
            source_message_id=original.source_message_id,
            received_at=original.received_at,
            source_agent=original.source_agent,
            user_id=original.user_id,
            session_id=original.session_id,
            channel=original.channel,
        )
        async with hitl_message_scope(
            journal,
            question="Resume response is not new ingress",
            source_agent="agent:untrusted-replacement",
            user_id="human:mallory",
            session_id="session-replacement",
            resume_context=resumed,
        ) as restored:
            assert restored is resumed
            assert current_hitl_message() is resumed
            assert len(journal.events) == 1

        assert current_hitl_message() is None
        assert len(journal.attempts) == 1

        naive_resume = resumed.model_copy(update={"received_at": datetime(2026, 12, 4, 9, 30)})
        with pytest.raises(ValueError, match="timezone-aware UTC"):
            async with hitl_message_scope(
                journal,
                question="Invalid resume",
                source_agent="agent:origin",
                user_id="human:ada",
                session_id="session-original",
                resume_context=naive_resume,
            ):
                pytest.fail("a naive restored timestamp must fail before yield")

    @pytest.mark.asyncio
    async def test_concurrent_contexts_and_cleanup(self) -> None:
        """Verify task isolation and cleanup after success, exception, and cancellation."""

        journal = RecordingJournal()
        both_entered = asyncio.Event()
        release_parallel = asyncio.Event()
        entered_users: set[str] = set()

        async def run_parallel(user_id: str) -> HitlMessageContext:
            """Hold one isolated context while another operation is active."""

            async with hitl_message_scope(
                journal,
                question=f"Question for {user_id}",
                source_agent="agent:shared",
                user_id=user_id,
                session_id=f"session:{user_id}",
                received_at=RECEIVED_AT,
            ) as context:
                entered_users.add(user_id)
                if len(entered_users) == 2:
                    both_entered.set()
                await both_entered.wait()
                assert current_hitl_message() is context
                assert current_hitl_message().user_id == user_id
                await release_parallel.wait()
                assert current_hitl_message() is context
                return context

        first_task = asyncio.create_task(run_parallel("human:ada"))
        second_task = asyncio.create_task(run_parallel("human:grace"))
        await both_entered.wait()
        release_parallel.set()
        first, second = await asyncio.gather(first_task, second_task)

        assert first.correlation_id != second.correlation_id
        assert first.source_message_id != second.source_message_id
        assert current_hitl_message() is None

        with pytest.raises(RuntimeError, match="agent work failed"):
            async with hitl_message_scope(
                journal,
                question="Exceptional operation",
                source_agent="agent:shared",
                user_id="human:exception",
                session_id="session:exception",
                received_at=RECEIVED_AT,
            ):
                raise RuntimeError("agent work failed")
        assert current_hitl_message() is None

        cancellation_entered = asyncio.Event()
        cancellation_block = asyncio.Event()
        cancellation_cleanup: list[HitlMessageContext | None] = []

        async def run_until_cancelled() -> None:
            """Expose cleanup state from inside the cancelled task's context."""

            try:
                async with hitl_message_scope(
                    journal,
                    question="Cancelled operation",
                    source_agent="agent:shared",
                    user_id="human:cancelled",
                    session_id="session:cancelled",
                    received_at=RECEIVED_AT,
                ):
                    cancellation_entered.set()
                    await cancellation_block.wait()
            finally:
                cancellation_cleanup.append(current_hitl_message())

        cancelled_task = asyncio.create_task(run_until_cancelled())
        await cancellation_entered.wait()
        cancelled_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled_task

        assert cancellation_cleanup == [None]
        assert current_hitl_message() is None
        assert len(journal.events) == 4

    @pytest.mark.asyncio
    async def test_journal_failure_prevents_yield(self) -> None:
        """Verify durability failure prevents caller work and leaves no context."""

        journal = RecordingJournal(failure=RuntimeError("journal unavailable"))
        body_started = False

        with pytest.raises(RuntimeError, match="journal unavailable"):
            async with hitl_message_scope(
                journal,
                question="Must be durable",
                source_agent="agent:reviewer",
                user_id="human:ada",
                session_id="session-1",
                received_at=RECEIVED_AT,
            ):
                body_started = True

        assert body_started is False
        assert len(journal.attempts) == 1
        assert journal.events == []
        assert current_hitl_message() is None


def make_probe_bot(journal: HitlEventJournal | None = None) -> BaseBot:
    """Build a minimal BaseBot instance for entry-boundary tests."""

    bot = object.__new__(BaseBot)
    bot.name = "agent:reviewer"
    if journal is not None:
        bot.bind_hitl_journal(journal)
    return bot


class TestBaseBotIngress:
    """Verify the task acceptance criteria at public boundaries."""

    @pytest.mark.asyncio
    async def test_all_four_entry_boundaries(self) -> None:
        """Verify every boundary commits the complete message before agent work."""

        question = f"Approve all attachment references? {'x' * 700}"
        journal = RecordingJournal(failure=RuntimeError("journal unavailable"))
        bot = make_probe_bot(journal)

        for entry_name in ("ask", "invoke", "conversation"):
            with pytest.raises(RuntimeError, match="journal unavailable"):
                await getattr(bot, entry_name)(question, user_id="human:ada", session_id="session-1")
            assert current_hitl_message() is None

        stream = bot.ask_stream(question, user_id="human:ada", session_id="session-1")
        with pytest.raises(RuntimeError, match="journal unavailable"):
            await anext(stream)
        assert current_hitl_message() is None

        assert len(journal.attempts) == 4
        for receipt in journal.attempts:
            assert receipt.event_name == "hitl.message.received"
            assert receipt.details == {"question": question}
            assert receipt.actor_kind == "human"
            assert receipt.actor_id == "human:ada"
            assert receipt.session_id == "session-1"
            assert receipt.source_agent == "agent:reviewer"

    @pytest.mark.asyncio
    async def test_nested_non_hitl_and_fresh_turn(self) -> None:
        """Verify nested reuse, unbound compatibility, and fresh-turn correlation."""

        journal = RecordingJournal()
        bot = make_probe_bot(journal)
        observed: list[HitlMessageContext | None] = []

        async def conversation_body(**kwargs: object) -> HitlMessageContext | None:
            """Return the message scope visible at the first downstream boundary."""

            context = current_hitl_message()
            observed.append(context)
            return context

        bot._conversation_body = conversation_body

        first = await bot.conversation("First", user_id="human:ada", session_id="session-shared")
        second = await bot.conversation("Second", user_id="human:ada", session_id="session-shared")
        assert first is not None
        assert second is not None
        assert first.correlation_id != second.correlation_id
        assert first.source_message_id != second.source_message_id
        assert len(journal.events) == 2

        async with hitl_message_scope(
            journal,
            question="Outer trusted ingress",
            source_agent="agent:http",
            user_id="human:grace",
            session_id="session-outer",
            received_at=RECEIVED_AT,
        ) as outer:
            nested = await bot.conversation("Nested", user_id="human:mallory", session_id="session-nested")
            assert nested is outer
            assert len(journal.events) == 3

        unbound = make_probe_bot()
        unbound._conversation_body = conversation_body
        assert await unbound.conversation("No HITL journal") is None
        assert len(journal.events) == 3
        assert observed == [first, second, outer, None]
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_concurrent_users(self) -> None:
        """Verify a shared bot isolates simultaneous trusted user scopes."""

        journal = RecordingJournal()
        bot = make_probe_bot(journal)
        both_entered = asyncio.Event()
        release = asyncio.Event()
        observed: dict[str, HitlMessageContext] = {}

        async def conversation_body(**kwargs: object) -> HitlMessageContext:
            """Hold each call while both request-local contexts are active."""

            context = current_hitl_message()
            assert context is not None
            user_id = str(kwargs["user_id"])
            observed[user_id] = context
            if len(observed) == 2:
                both_entered.set()
            await both_entered.wait()
            assert current_hitl_message() is context
            await release.wait()
            assert current_hitl_message() is context
            return context

        bot._conversation_body = conversation_body
        first_task = asyncio.create_task(
            bot.conversation("For Ada", user_id="human:ada", session_id="session:ada")
        )
        second_task = asyncio.create_task(
            bot.conversation("For Grace", user_id="human:grace", session_id="session:grace")
        )
        await both_entered.wait()
        release.set()
        first, second = await asyncio.gather(first_task, second_task)

        assert first.user_id == "human:ada"
        assert second.user_id == "human:grace"
        assert first.correlation_id != second.correlation_id
        assert first.source_message_id != second.source_message_id
        assert {event.actor_id for event in journal.events} == {"human:ada", "human:grace"}
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_generator_close_and_failure(self) -> None:
        """Verify stream close and pre-yield audit failure both reset scope."""

        journal = RecordingJournal()
        bot = make_probe_bot(journal)

        async def skill_turn(question: str) -> tuple[str, str]:
            """Return an offline direct-response route while checking ingress."""

            assert current_hitl_message() is not None
            return question, ""

        bot._skill_turn_for = skill_turn
        bot._consume_direct_skill_response = lambda: "direct response"
        bot._apply_default_output_mode = lambda output_mode: output_mode
        bot._exit_task_turn = lambda task_turn: None

        stream = bot.ask_stream("Stream", user_id="human:ada", session_id="session-stream")
        assert await anext(stream) == "direct response"
        active = current_hitl_message()
        assert active is not None
        assert active.user_id == "human:ada"
        await stream.aclose()
        assert current_hitl_message() is None
        assert len(journal.events) == 1

        failed_journal = RecordingJournal(failure=RuntimeError("journal unavailable"))
        failed_bot = make_probe_bot(failed_journal)
        failed_stream = failed_bot.ask_stream("Fail before work")
        with pytest.raises(RuntimeError, match="journal unavailable"):
            await anext(failed_stream)
        assert current_hitl_message() is None
