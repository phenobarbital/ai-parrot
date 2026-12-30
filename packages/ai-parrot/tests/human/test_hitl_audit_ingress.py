"""Focused FEAT-951 regression coverage."""

from __future__ import annotations

import asyncio
import inspect
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
from aiohttp import web
from pydantic import ValidationError

from parrot.bots.base import BaseBot
from parrot.human.events import HitlLifecycleEvent
from parrot.human.ingress import HitlMessageContext, current_hitl_message, hitl_message_scope
from parrot.human.journal import HitlAuditUnavailable, HitlEventJournal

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
        first_task = asyncio.create_task(bot.conversation("For Ada", user_id="human:ada", session_id="session:ada"))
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
        # The scope covers the stream's own steps, never the consumer between chunks.
        assert current_hitl_message() is None
        assert journal.events[0].actor_id == "human:ada"
        await stream.aclose()
        assert current_hitl_message() is None
        assert len(journal.events) == 1

        failed_journal = RecordingJournal(failure=RuntimeError("journal unavailable"))
        failed_bot = make_probe_bot(failed_journal)
        failed_stream = failed_bot.ask_stream("Fail before work")
        with pytest.raises(RuntimeError, match="journal unavailable"):
            await anext(failed_stream)
        assert current_hitl_message() is None


class TestAgentTalkIngress:
    """Verify AgentTalk's trusted ingress and resume boundaries."""

    @staticmethod
    def _handler(
        *,
        data: dict[str, object],
        agent: object,
        run_request: AsyncMock,
        authenticated_user_id: str = "human:ada",
    ) -> object:
        """Build the narrow authenticated AgentTalk surface used by these tests."""

        from parrot.auth.permission import build_principal_context
        from parrot.handlers.agent import AgentTalk

        request = SimpleNamespace(
            app={},
            match_info={"agent_id": "agent:reviewer"},
            session={"user_id": authenticated_user_id},
        )
        request.get = lambda key, default=None: default
        handler = SimpleNamespace(
            request=request,
            logger=MagicMock(),
            query_parameters=lambda _: {},
            _check_pbac_agent_access=AsyncMock(return_value=None),
            _turn_context=build_principal_context(authenticated_user_id, channel="http", tenant_id="acme"),
            handle_upload=AsyncMock(return_value=({}, data)),
            _get_user_session=AsyncMock(return_value=("body:mallory", "session-original")),
            _resolve_bot=AsyncMock(return_value=(agent, False)),
            _run_agent_request=run_request,
            _session_identity=AsyncMock(return_value=None),
        )
        # Other suites may stub the auth decorators, which then add no wrapper.
        handler._post_admitted = AgentTalk._post_admitted.__get__(handler)
        handler.post = inspect.unwrap(AgentTalk.post).__get__(handler)
        return handler

    @staticmethod
    def _interaction() -> object:
        """Return server-loaded interaction state with immutable original evidence."""

        from parrot.human.models import HumanInteraction, InteractionType

        return HumanInteraction(
            interaction_id="interaction-original",
            question="Original trusted question",
            interaction_type=InteractionType.FREE_TEXT,
            target_humans=["human:ada"],
            correlation_id="correlation-original",
            source_message_id="message-original",
            source_message_received_at=RECEIVED_AT,
            source_agent="agent:reviewer",
            originator="human:ada",
            session_id="session-original",
            channel="web",
        )

    @pytest.mark.asyncio
    async def test_ingress_before_lock(self) -> None:
        """Commit authenticated original-message evidence before lock acquisition."""

        journal = RecordingJournal()
        agent = SimpleNamespace(name="agent:reviewer", hitl_journal=journal)
        observed: list[HitlMessageContext | None] = []

        async def run_request(*args: object, **kwargs: object) -> web.Response:
            """Observe the scope at the simulated lock boundary."""

            observed.append(current_hitl_message())
            return web.json_response({"status": "ok"})

        handler = self._handler(
            data={"query": "Original trusted question"},
            agent=agent,
            run_request=AsyncMock(side_effect=run_request),
        )

        response = await handler.post()

        assert response.status == 200
        assert len(journal.events) == 1
        assert observed[0] is not None
        assert observed[0].user_id == "human:ada"
        assert observed[0].session_id == "session-original"
        assert journal.events[0].details == {"question": "Original trusted question"}
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_resume_preserves_original(self) -> None:
        """Restore original correlation for a subsequent HITL request during resume."""

        from parrot.handlers.agent import AgentTalk
        from parrot.human.models import InteractionResult, InteractionStatus, PromptState
        from parrot.human.suspended_store import SuspendedExecution

        interaction = self._interaction()
        journal = RecordingJournal()
        manager = MagicMock(
            get_result=AsyncMock(
                side_effect=[
                    None,
                    InteractionResult(interaction_id=interaction.interaction_id, status=InteractionStatus.COMPLETED),
                ]
            ),
            _load_interaction=AsyncMock(return_value=interaction),
            is_valid_respondent=AsyncMock(return_value=True),
            receive_response=AsyncMock(return_value=PromptState.COMPLETED),
            _get_redis=AsyncMock(return_value=MagicMock()),
            get_event_journal=AsyncMock(return_value=journal),
        )
        suspended = SuspendedExecution(
            interaction_id=interaction.interaction_id,
            tenant_id="acme",
            session_id="session-original",
            user_id="human:ada",
            agent_name="agent:reviewer",
            tool_call_id="tool-call-original",
            messages=[],
        )
        store = MagicMock(load=AsyncMock(return_value=suspended), delete=AsyncMock())
        observed: list[HitlMessageContext | None] = []
        next_request_links: list[tuple[str, str]] = []
        bot = SimpleNamespace()

        async def resume(**kwargs: object) -> str:
            """Capture the context a second HITL request would inherit."""

            context = current_hitl_message()
            observed.append(context)
            assert context is not None
            next_request_links.append((context.correlation_id, context.source_message_id))
            return "resumed"

        bot.resume = resume
        session = MagicMock()
        session.__aenter__ = AsyncMock(return_value=bot)
        session.__aexit__ = AsyncMock(return_value=False)
        agent = SimpleNamespace(name="agent:reviewer", session=MagicMock(return_value=session))
        view = SimpleNamespace(
            logger=MagicMock(),
            _format_response=lambda *args, **kwargs: web.json_response({"status": "success"}),
            _session_identity=AsyncMock(return_value=None),
        )

        with (
            patch("parrot.human.get_default_human_manager", return_value=manager),
            patch("parrot.human.suspended_store.SuspendedExecutionStore", return_value=store),
        ):
            response = await AgentTalk._handle_hitl_resume_inner(
                view,
                hitl_response={"turn_id": interaction.interaction_id, "value": "accepted"},
                agent=agent,
                session_id="session-original",
                user_id="human:ada",
                tenant_id="acme",
                request_session={"user_id": "human:ada"},
            )

        assert response.status == 200
        assert observed == [
            HitlMessageContext(
                correlation_id="correlation-original",
                source_message_id="message-original",
                received_at=RECEIVED_AT,
                source_agent="agent:reviewer",
                user_id="human:ada",
                session_id="session-original",
                channel="web",
            )
        ]
        assert next_request_links == [("correlation-original", "message-original")]
        assert journal.events == []
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_response_body_cannot_replace_identity(self) -> None:
        """Forward delivery hints without accepting body actor or correlation fields."""

        from parrot.handlers.agent import AgentTalk
        from parrot.human.models import InteractionResult, InteractionStatus, PromptState
        from parrot.human.suspended_store import SuspendedExecution

        interaction = self._interaction()
        manager = MagicMock(
            get_result=AsyncMock(
                side_effect=[
                    None,
                    InteractionResult(interaction_id=interaction.interaction_id, status=InteractionStatus.COMPLETED),
                ]
            ),
            _load_interaction=AsyncMock(return_value=interaction),
            is_valid_respondent=AsyncMock(return_value=True),
            receive_response=AsyncMock(return_value=PromptState.COMPLETED),
            _get_redis=AsyncMock(return_value=MagicMock()),
            get_event_journal=AsyncMock(return_value=RecordingJournal()),
        )
        store = MagicMock(
            load=AsyncMock(
                return_value=SuspendedExecution(
                    interaction_id=interaction.interaction_id,
                    tenant_id="acme",
                    session_id="session-original",
                    user_id="human:ada",
                    agent_name="agent:reviewer",
                    tool_call_id="tool-call-original",
                    messages=[],
                )
            ),
            delete=AsyncMock(),
        )
        bot = SimpleNamespace(resume=AsyncMock(return_value="resumed"))
        session = MagicMock()
        session.__aenter__ = AsyncMock(return_value=bot)
        session.__aexit__ = AsyncMock(return_value=False)
        agent = SimpleNamespace(name="agent:reviewer", session=MagicMock(return_value=session))
        view = SimpleNamespace(
            logger=MagicMock(),
            _format_response=lambda *args, **kwargs: web.json_response({"status": "success"}),
            _session_identity=AsyncMock(return_value=None),
        )

        with (
            patch("parrot.human.get_default_human_manager", return_value=manager),
            patch("parrot.human.suspended_store.SuspendedExecutionStore", return_value=store),
        ):
            response = await AgentTalk._handle_hitl_resume_inner(
                view,
                hitl_response={
                    "turn_id": interaction.interaction_id,
                    "value": "accepted",
                    "response_type": "free_text",
                    "delivery_id": "delivery-server-hint",
                    "response_id": "response-client-hint",
                    "respondent": "body:mallory",
                    "correlation_id": "body-correlation",
                    "tier_level": 99,
                },
                agent=agent,
                session_id="session-original",
                user_id="human:ada",
                tenant_id="acme",
                request_session={"user_id": "human:ada"},
            )

        assert response.status == 200
        received = manager.receive_response.await_args.args[0]
        assert received.respondent == "human:ada"
        assert received.delivery_id == "delivery-server-hint"
        assert received.response_id == "response-client-hint"
        assert received.response_type.value == "free_text"
        assert received.interaction_id == "interaction-original"
        assert current_hitl_message() is None

    @pytest.mark.asyncio
    async def test_http_and_started_stream_audit_failure(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Return HTTP 503 before work and an error trailer after a stream starts."""

        from parrot.handlers import agent as agent_module

        journal = RecordingJournal(failure=HitlAuditUnavailable("journal unavailable"))
        agent = SimpleNamespace(name="agent:reviewer", hitl_journal=journal)
        run_request = AsyncMock(return_value=web.json_response({"status": "unexpected"}))
        handler = self._handler(
            data={"query": "Must not start"},
            agent=agent,
            run_request=run_request,
        )

        response = await handler.post()

        assert response.status == 503
        run_request.assert_not_awaited()
        assert current_hitl_message() is None

        class StreamRecorder:
            """Record writes made after the HTTP response has started."""

            last: "StreamRecorder | None" = None

            def __init__(self, **kwargs: object) -> None:
                self.writes: list[bytes] = []
                self.eof = False
                StreamRecorder.last = self

            async def prepare(self, request: object) -> None:
                """Mark the response prepared without network I/O."""

            async def write(self, data: bytes) -> None:
                """Record one chunk."""

                self.writes.append(data)

            async def drain(self) -> None:
                """Accept a drain request."""

            async def write_eof(self) -> None:
                """Record stream completion."""

                self.eof = True

        class FailingStreamBot:
            """Yield one chunk, then fail a durable audit operation."""

            def __init__(self) -> None:
                self.calls = 0

            async def ask_stream(self, **kwargs: object):
                """Fail after the response has visibly started."""

                self.calls += 1
                yield "started"
                raise HitlAuditUnavailable("stream audit unavailable")

        monkeypatch.setattr(agent_module.web, "StreamResponse", StreamRecorder)
        stream_handler = SimpleNamespace(
            request=SimpleNamespace(app={}),
            logger=MagicMock(),
            _maybe_start_avatar_speaker=AsyncMock(return_value=None),
            _cancel_suggestions_task=lambda _: None,
        )
        stream_bot = FailingStreamBot()
        await agent_module.AgentTalk._handle_stream_response(
            stream_handler,
            bot=stream_bot,
            query="Stream request",
            session_id="session-original",
            user_id="human:ada",
            search_type="similarity",
            return_sources=True,
            use_vector_context=True,
            use_conversation_history=True,
            output_mode=agent_module.OutputMode.DEFAULT,
            format_kwargs={},
            llm=None,
            agent_name="agent:reviewer",
        )

        recorder = StreamRecorder.last
        assert recorder is not None
        assert recorder.writes[0] == b"started"
        assert recorder.writes[1].startswith(b"\n\x00")
        # the wire never carries the internal exception text
        assert b"Internal streaming error" in recorder.writes[1]
        assert b"stream audit unavailable" not in recorder.writes[1]
        assert recorder.eof is True
        assert stream_bot.calls == 1

        cancellation_entered = asyncio.Event()
        cancellation_block = asyncio.Event()
        cancellation_journal = RecordingJournal()

        async def running_request(*args: object, **kwargs: object) -> web.Response:
            """Keep the scoped request active until the test cancels it."""

            assert current_hitl_message() is not None
            cancellation_entered.set()
            await cancellation_block.wait()
            return web.json_response({"status": "unexpected"})

        cancellation_handler = self._handler(
            data={"query": "Cancelled stream request"},
            agent=SimpleNamespace(name="agent:reviewer", hitl_journal=cancellation_journal),
            run_request=AsyncMock(side_effect=running_request),
        )
        request_task = asyncio.create_task(cancellation_handler.post())
        await cancellation_entered.wait()
        request_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await request_task

        assert current_hitl_message() is None
