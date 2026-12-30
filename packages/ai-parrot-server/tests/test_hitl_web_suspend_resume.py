"""HITL-web suspend/resume integration tests (FEAT-204 / TASK-1384).

Tests the full stateless HITL suspend → paused → resume → success cycle and
its failure modes, wired against a real HumanInteractionManager with deterministic
Redis and journal doubles.

The tests exercise the component interfaces (SuspendedExecutionStore,
_handle_hitl_resume, SuspendingWebHumanTool) together, providing end-to-end
coverage of the FEAT-204 contract without requiring a live HTTP server.
"""

from __future__ import annotations

import json
from fnmatch import fnmatch
from types import SimpleNamespace
import pytest
from parrot.auth.permission import build_principal_context
from aiohttp import web
import pytest_asyncio
from datetime import datetime, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from parrot.human import HumanInteractionManager, set_default_human_manager
from parrot.human.channels.base import ESCALATE_OPTION_KEY
from parrot.human.ingress import current_hitl_message
from parrot.human.journal import HitlAuditUnavailable, HitlEventJournal
from parrot.human.models import (
    EscalationActionType,
    EscalationPolicy,
    EscalationTier,
    HumanInteraction,
    HumanResponse,
    InteractionType,
    InteractionResult,
    InteractionStatus,
)
from parrot.human.suspended_store import SuspendedExecution, SuspendedExecutionStore
from parrot.handlers.agent import AgentTalk, PausedEnvelope

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def fake_redis():
    """Provide the narrow async Redis contract used by this handler suite."""

    class FakeRedis:
        """In-memory Redis double for non-durability handler regressions."""

        def __init__(self) -> None:
            self.values: dict[str, Any] = {}
            self.ttls: dict[str, int] = {}
            self.published: list[tuple[str, str]] = []

        async def get(self, key: str) -> Any:
            """Return a stored value."""

            return self.values.get(key)

        async def set(self, key: str, value: Any, nx: bool = False, ex: int | None = None) -> bool | None:
            """Store a value with Redis-compatible NX semantics."""

            if nx and key in self.values:
                return None
            self.values[key] = value
            if ex is not None:
                self.ttls[key] = ex
            return True

        async def setex(self, key: str, ttl: int, value: Any) -> bool:
            """Store a value and its test-visible TTL."""

            self.values[key] = value
            self.ttls[key] = ttl
            return True

        async def delete(self, *keys: str) -> int:
            """Delete values and return the number removed."""

            removed = 0
            for key in keys:
                if key in self.values:
                    removed += 1
                    self.values.pop(key)
                    self.ttls.pop(key, None)
            return removed

        async def ttl(self, key: str) -> int:
            """Return the stored TTL or Redis' missing-key sentinel."""

            return self.ttls.get(key, -2)

        async def publish(self, channel: str, message: str) -> None:
            """Record one rehydration notification."""

            self.published.append((channel, message))

        async def keys(self, pattern: str) -> list[str]:
            """Return matching keys."""

            return [key for key in self.values if fnmatch(key, pattern)]

        async def scan_iter(self, match: str):
            """Yield matching keys through the async Redis scan contract."""

            for key in await self.keys(match):
                yield key

        async def aclose(self) -> None:
            """Match the externally owned Redis close contract."""

    client = FakeRedis()
    yield client
    await client.aclose()


class RecordingJournal(HitlEventJournal):
    """Deterministic journal double for handler tests unrelated to Redis Lua."""

    def __init__(self, redis: Any) -> None:
        self.redis = redis
        self.events = []
        self._event_ids: set[str] = set()

    async def get(self, event_id: str) -> Any:
        """Return previously recorded evidence."""

        return next((item for item in self.events if item.event_id == event_id), None)

    async def deliveries(self, interaction_id: str) -> list[dict[str, Any]]:
        """Mirror the delivery index from seeded mappings and recorded dispatches."""

        seeded = [json.loads(await self.redis.get(key)) for key in await self.redis.keys("hitl:audit:delivery:*")]
        return [item for item in seeded if item["interaction_id"] == interaction_id] + [
            {
                "attempt": event.delivery_id,
                "channel": event.channel,
                "interaction_id": event.interaction_id,
                "recipient": event.recipient,
                "tier_level": event.tier_level,
            }
            for event in self.events
            if event.event_name == "hitl.dispatch.before" and event.interaction_id == interaction_id
        ]

    async def append(self, event: Any) -> Any:
        """Record an immutable event once and assign a sequence."""

        if event.event_id in self._event_ids:
            return next(item for item in self.events if item.event_id == event.event_id)
        stored = event.model_copy(update={"sequence": len(self.events) + 1})
        self._event_ids.add(stored.event_id)
        self.events.append(stored)
        return stored

    async def commit_progress(
        self,
        *,
        before: HumanInteraction | None,
        after: HumanInteraction,
        responses: list[HumanResponse] | None,
        events: list[Any],
        ttl: int,
    ) -> None:
        """Persist one progress transition and its evidence."""

        for event in events:
            await self.append(event)
        after.revision = 0 if before is None else before.revision + 1
        await self.redis.setex(
            f"hitl:interaction:{after.interaction_id}",
            ttl,
            after.model_dump_json(),
        )
        if responses is not None:
            await self.redis.setex(
                f"hitl:responses:{after.interaction_id}",
                ttl,
                json.dumps([response.model_dump(mode="json") for response in responses]),
            )

    async def commit_terminal(
        self,
        *,
        interaction: HumanInteraction,
        result: InteractionResult,
        events: list[Any],
    ) -> bool:
        """Persist the first terminal result with its evidence."""

        key = f"hitl:result:{interaction.interaction_id}"
        if await self.redis.get(key) is not None:
            return False
        for event in events:
            await self.append(event)
        await self.redis.setex(key, 86400, result.model_dump_json())
        return True


@pytest_asyncio.fixture
async def manager(fake_redis):
    """HumanInteractionManager wired to Redis and an explicit journal."""

    mgr = HumanInteractionManager(event_journal=RecordingJournal(fake_redis))
    mgr._redis = fake_redis
    set_default_human_manager(mgr)
    yield mgr
    set_default_human_manager(None)


@pytest_asyncio.fixture
async def sus_store(fake_redis):
    """SuspendedExecutionStore backed by the deterministic Redis double."""
    return SuspendedExecutionStore(fake_redis)


@pytest.fixture
def view():
    """Minimal fake AgentTalk view for testing _handle_hitl_resume."""

    class _FakeView:
        logger = MagicMock()

        async def _session_identity(self) -> None:
            """Default trusted-identity hook (FEAT-1058): no host override."""
            return None

        def _format_response(
            self,
            ai_message,
            output_format,
            format_kwargs,
            user_id=None,
            user_session=None,
            response_time_ms=None,
            agent_name=None,
            session_id=None,
            client_message_id=None,
        ):
            from aiohttp import web

            return web.json_response({"status": "success", "content": str(ai_message)})

        _handle_hitl_resume = AgentTalk._handle_hitl_resume
        _handle_hitl_resume_inner = AgentTalk._handle_hitl_resume_inner

    from .test_agenttalk_resume_unit import _authorized_request

    talk = _FakeView()
    talk.request = _authorized_request("test-agent")
    return talk


def _make_interaction(
    interaction_id: str = "iid-1",
    interaction_type: InteractionType = InteractionType.FREE_TEXT,
    options=None,
    **updates: Any,
) -> HumanInteraction:
    """Build a minimal HumanInteraction for testing."""
    kwargs: dict = dict(
        interaction_id=interaction_id,
        question="approve?",
        interaction_type=interaction_type,
        timeout=7200.0,
        target_humans=["user-1"],
        correlation_id="correlation-original",
        source_message_id="message-original",
        source_message_received_at=datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc),
        source_agent="agent:original",
        originator="user-1",
        session_id="sess-original",
        channel="web",
    )
    if options:
        kwargs["options"] = options
    kwargs.update(updates)
    return HumanInteraction(**kwargs)


async def _record_delivery(
    redis: Any,
    *,
    interaction_id: str,
    delivery_id: str,
    recipient: str = "user-1",
    tier_level: int = 0,
) -> None:
    """Persist one server-owned delivery mapping for a response submission."""

    await redis.set(
        f"hitl:audit:delivery:{delivery_id}",
        json.dumps(
            {
                "attempt": delivery_id,
                "channel": "web",
                "interaction_id": interaction_id,
                "recipient": recipient,
                "tier_level": tier_level,
            }
        ),
    )


def _make_suspended(interaction_id: str = "iid-1") -> SuspendedExecution:
    return SuspendedExecution(
        interaction_id=interaction_id,
        session_id="sess-1",
        user_id="user-1",
        tenant_id="acme",
        agent_name="test-agent",
        tool_call_id="tc-1",
        messages=[{"role": "user", "content": "approve?"}],
        created_at=datetime.now(timezone.utc),
    )


# ---------------------------------------------------------------------------
# test_e2e_suspend_returns_paused
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_suspend_returns_paused(manager, sus_store, fake_redis, monkeypatch):
    """Drive the real AgentTalk pause path under an active turn recorder.

    Asserts that:
    - the HTTP 200 envelope is the unchanged PausedEnvelope (status "paused")
    - the active recorder is finished exactly once, with status "paused"
    - SuspendedExecution is persisted at hitl:suspended:{id}
    - hitl:interaction:{id} exists (NOT deleted by the suspend catch)
    """
    import logging

    from aiohttp import web

    import parrot.handlers.agent as agent_module
    from parrot.core.exceptions import HumanInteractionInterrupt
    from parrot.human.models import ChoiceOption
    from parrot.observability.turn import capture_turn_performance

    # 1. Create and persist a rich interaction via manager.
    interaction = _make_interaction(
        interaction_id="iid-suspend-1",
        interaction_type=InteractionType.SINGLE_CHOICE,
        options=[ChoiceOption(key="yes", label="Yes"), ChoiceOption(key="no", label="No")],
    )
    await manager._persist_interaction(interaction)

    # 2. Stub agent whose ask() raises the SUSPEND interrupt, as SuspendingWebHumanTool does.
    agent = MagicMock()
    agent.name = "test-agent"
    agent.tool_manager = None
    agent.enable_tools = False

    class _Session:
        async def __aenter__(self):
            return agent

        async def __aexit__(self, *exc):
            return False

    agent.session = MagicMock(return_value=_Session())
    interrupt = HumanInteractionInterrupt(prompt="approve?", interaction_id="iid-suspend-1")
    interrupt.tool_call_id = "tc-1"
    interrupt.agent_name = "test-agent"
    interrupt.messages = [{"role": "assistant", "content": [{"type": "tool_use", "id": "tc-1"}]}]
    agent.ask = AsyncMock(side_effect=interrupt)

    # 3. Minimal AgentTalk POST surface (same shape as the handler test doubles).
    talk = AgentTalk.__new__(AgentTalk)
    talk.logger = logging.getLogger("test.hitl.suspend")
    talk._request = SimpleNamespace(headers={}, app={})
    talk._get_output_format = lambda *_: "json"
    talk._filter_datasets_for_user = AsyncMock()
    talk._speak_text_to_avatar = AsyncMock()
    talk._turn_auth_requirement = MagicMock(return_value=None)
    talk._format_response = MagicMock(return_value=web.json_response({"status": "success"}))
    context = build_principal_context("user-1", channel="http", tenant_id="acme")
    monkeypatch.setattr(agent_module, "authorize_protected_action", AsyncMock(return_value=context))

    # 4. Run the pause path under an active recorder, as _run_agent_request does.
    with capture_turn_performance(boundary="agent_talk", streaming=False) as recorder:
        response = await talk._post_with_agent(
            agent,
            data={"query": "needs approval"},
            attachments={},
            qs={},
            method_name=None,
            user_id="user-1",
            user_session="sess-1",
            request_session=None,
            is_user_bot=True,
        )
        # The pause path finished the recorder as paused; the outer finish is an idempotent no-op.
        recorder.finish("failed" if response.status >= 500 or response.status == 429 else "success")

    # 5. One paused summary — never reclassified as success by the outer finish.
    assert recorder.summary is not None
    assert recorder.summary.status == "paused"

    # 6. The HTTP 200 envelope is the unchanged PausedEnvelope.
    assert response.status == 200
    d = json.loads(response.body)
    assert d["status"] == "paused"
    assert d["turn_id"] == "iid-suspend-1"
    assert d["interaction_type"] == "single_choice"
    assert d["options"] is not None and len(d["options"]) == 2

    # 7. Assert Redis keys exist.
    assert json.loads(await fake_redis.get("hitl:suspended:iid-suspend-1"))["tenant_id"] == "acme"
    assert await fake_redis.get("hitl:interaction:iid-suspend-1") is not None  # NOT deleted


# ---------------------------------------------------------------------------
# test_e2e_resume_to_success
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_resume_to_success(manager, sus_store, fake_redis, view):
    """POST hitl_response for existing interaction → success response."""
    interaction = _make_interaction(interaction_id="iid-resume-1")
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    suspended = _make_suspended("iid-resume-1")
    await sus_store.save(suspended, ttl=ttl)
    await _record_delivery(fake_redis, interaction_id="iid-resume-1", delivery_id="delivery-resume-1")

    # Build stub agent that returns a final reply from resume()
    session_ctx = MagicMock()
    ai_message_mock = MagicMock()
    ai_message_mock.__str__ = lambda self: "final answer"
    bot_mock = MagicMock()
    observed_context = []

    async def resume(**kwargs: Any):
        """Capture the server-restored original message context."""

        observed_context.append(current_hitl_message())
        return ai_message_mock

    bot_mock.resume = AsyncMock(side_effect=resume)
    session_ctx.__aenter__ = AsyncMock(return_value=bot_mock)
    session_ctx.__aexit__ = AsyncMock(return_value=False)
    agent = MagicMock()
    agent.name = "test-agent"
    agent.session = MagicMock(return_value=session_ctx)

    hitl_resp = {
        "turn_id": "iid-resume-1",
        "value": "yes",
        "delivery_id": "delivery-resume-1",
        "response_id": "response-resume-1",
    }
    request_session = {"user_id": "user-1"}

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=request_session,
        )

    import json as _json

    data = _json.loads(response.body)
    assert data["status"] == "success"
    # receive_response must have persisted a result in Redis
    assert await fake_redis.get("hitl:result:iid-resume-1") is not None
    assert observed_context[0] is not None
    assert observed_context[0].correlation_id == "correlation-original"
    assert observed_context[0].source_message_id == "message-original"
    assert observed_context[0].session_id == "sess-original"


@pytest.mark.asyncio
async def test_failed_identity_hook_allows_a_retry(manager, sus_store, fake_redis, view):
    """A hook failure records nothing, so the same submission can resume later (FEAT-1058)."""
    interaction = _make_interaction(interaction_id="iid-hook-retry")
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-hook-retry"), ttl=ttl)
    await _record_delivery(fake_redis, interaction_id="iid-hook-retry", delivery_id="delivery-hook-retry")

    bot_mock = MagicMock()
    bot_mock.resume = AsyncMock(return_value="final answer")
    session_ctx = MagicMock()
    session_ctx.__aenter__ = AsyncMock(return_value=bot_mock)
    session_ctx.__aexit__ = AsyncMock(return_value=False)
    agent = MagicMock()
    agent.name = "test-agent"
    agent.session = MagicMock(return_value=session_ctx)
    view._session_identity = AsyncMock(side_effect=[RuntimeError("hook exploded"), None])
    submission = {
        "hitl_response": {
            "turn_id": "iid-hook-retry",
            "value": "yes",
            "delivery_id": "delivery-hook-retry",
            "response_id": "response-hook-retry",
        },
        "agent": agent,
        "session_id": "sess-1",
        "user_id": "user-1",
        "request_session": {"user_id": "user-1"},
    }

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        with pytest.raises(RuntimeError, match="hook exploded"):
            await view._handle_hitl_resume(**submission)
        assert await fake_redis.get("hitl:result:iid-hook-retry") is None
        response = await view._handle_hitl_resume(**submission)

    assert response.status == 200
    bot_mock.resume.assert_awaited_once()


@pytest.mark.asyncio
async def test_denied_identity_leaves_the_turn_resumable(manager, sus_store, fake_redis, view):
    """A trusted identity is evaluated with the request, and a denial consumes nothing (FEAT-1058)."""
    interaction = _make_interaction(interaction_id="iid-denied")
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-denied"), ttl=manager._compute_ttl(interaction))
    await _record_delivery(fake_redis, interaction_id="iid-denied", delivery_id="delivery-denied")

    session_ctx = MagicMock()
    session_ctx.__aenter__ = AsyncMock(side_effect=web.HTTPUnauthorized(reason="denied"))
    session_ctx.__aexit__ = AsyncMock(return_value=False)
    agent = MagicMock()
    agent.name = "test-agent"
    agent.session = MagicMock(return_value=session_ctx)
    identity, request = MagicMock(), view.request
    view._session_identity = AsyncMock(return_value=identity)
    view.request = request

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        with pytest.raises(web.HTTPUnauthorized):
            await view._handle_hitl_resume(
                hitl_response={
                    "turn_id": "iid-denied",
                    "value": "yes",
                    "delivery_id": "delivery-denied",
                    "response_id": "response-denied",
                },
                agent=agent,
                session_id="sess-1",
                user_id="user-1",
                request_session={"user_id": "user-1"},
            )

    agent.session.assert_called_once()
    assert agent.session.call_args.kwargs["authorized_identity"] is identity
    assert agent.session.call_args.kwargs["request"] is request
    assert await fake_redis.get("hitl:result:iid-denied") is None
    assert await sus_store.load("iid-denied") is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [InteractionStatus.TIMEOUT, InteractionStatus.COMPLETED])
async def test_resume_skipped_when_another_outcome_wins(status, manager, sus_store, fake_redis, view):
    """A submission that loses the terminal race never resumes the suspended agent."""
    interaction = _make_interaction(interaction_id="iid-race")
    ttl = manager._compute_ttl(interaction)
    await fake_redis.setex("hitl:interaction:iid-race", ttl, interaction.model_dump_json())
    await sus_store.save(_make_suspended("iid-race"), ttl=ttl)
    winner = HumanResponse(
        interaction_id="iid-race",
        response_id="response-winner",
        respondent="user-1",
        response_type=InteractionType.FREE_TEXT,
        value="first",
    )

    async def lose_the_race(response: HumanResponse) -> None:
        """Store an outcome that does not contain the submitted response."""

        result = InteractionResult(
            interaction_id="iid-race",
            status=status,
            responses=[winner] if status == InteractionStatus.COMPLETED else [],
        )
        await fake_redis.setex("hitl:result:iid-race", ttl, result.model_dump_json())

    manager.receive_response = lose_the_race
    agent = MagicMock()
    agent.name = "test-agent"

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        response = await view._handle_hitl_resume(
            hitl_response={"turn_id": "iid-race", "value": "late", "response_id": "response-late"},
            agent=agent,
            session_id="sess-1",
            user_id="user-1",
            request_session={"user_id": "user-1"},
        )

    assert json.loads(response.body)["status"] == "already_answered"
    agent.session.assert_not_called()
    assert await sus_store.load("iid-race") is not None


# ---------------------------------------------------------------------------
# test_resume_expired
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resume_expired(manager, view):
    """Neither interaction nor result present → fast 'expired' reply."""
    hitl_resp = {"turn_id": "iid-no-such", "value": "yes"}
    request_session = {"user_id": "user-1"}
    agent = MagicMock()
    agent.name = "test-agent"

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=request_session,
        )

    import json

    data = json.loads(response.body)
    assert data["status"] == "expired"
    agent.session.assert_not_called()


# ---------------------------------------------------------------------------
# test_resume_already_answered
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resume_already_answered(manager, fake_redis, view):
    """hitl:result tombstone present → 'already_answered', loop NOT re-run."""
    interaction_id = "iid-answered"
    interaction = _make_interaction(interaction_id=interaction_id)
    await manager._persist_interaction(interaction)

    # Simulate a prior answer (tombstone)
    result = InteractionResult(
        interaction_id=interaction_id,
        status=InteractionStatus.COMPLETED,
        consolidated_value="yes",
    )
    await fake_redis.setex(f"hitl:result:{interaction_id}", 86400, result.model_dump_json())

    hitl_resp = {"turn_id": interaction_id, "value": "no"}
    request_session = {"user_id": "user-1"}
    agent = MagicMock()
    agent.name = "test-agent"

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=agent,
            session_id="sess-1",
            user_id="user-1",
            request_session=request_session,
        )

    import json

    data = json.loads(response.body)
    assert data["status"] == "already_answered"
    agent.session.assert_not_called()  # tool-loop NOT re-run


# ---------------------------------------------------------------------------
# test_resume_cross_session_rejected
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resume_cross_session_rejected(manager, view):
    """Respondent not in target_humans → 403 (fails closed)."""
    interaction = _make_interaction(interaction_id="iid-cross")
    await manager._persist_interaction(interaction)

    hitl_resp = {"turn_id": "iid-cross", "value": "yes"}
    # Use a different user_id than target_humans=["user-1"]
    bad_session = {"user_id": "attacker"}

    with patch("parrot.human.get_default_human_manager", return_value=manager):
        response = await view._handle_hitl_resume(
            hitl_response=hitl_resp,
            agent=SimpleNamespace(name="test-agent"),
            session_id="sess-x",
            user_id="attacker",
            request_session=bad_session,
        )

    assert response.status == 403


# ---------------------------------------------------------------------------
# test_structured_types_survive
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_structured_types_survive(manager, sus_store, fake_redis):
    """single_choice/form options/schema survive the suspend → paused round-trip."""
    from parrot.human.models import ChoiceOption

    # single_choice interaction
    interaction = _make_interaction(
        interaction_id="iid-struct",
        interaction_type=InteractionType.SINGLE_CHOICE,
        options=[
            ChoiceOption(key="a", label="Option A"),
            ChoiceOption(key="b", label="Option B"),
        ],
        delivery_id="delivery-structured",
    )
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)

    suspended = _make_suspended("iid-struct")
    await sus_store.save(suspended, ttl=ttl)

    # Rehydrate and build envelope
    rehydrated = await manager._load_interaction("iid-struct")
    assert rehydrated is not None
    assert len(rehydrated.options) == 2

    options_data = [o.model_dump() for o in rehydrated.options]
    paused = PausedEnvelope(
        turn_id="iid-struct",
        interaction_id="iid-struct",
        interaction_type="single_choice",
        question="pick one",
        options=options_data,
        delivery_id=rehydrated.delivery_id,
    )
    d = paused.model_dump()
    assert d["options"][0]["key"] == "a"
    assert d["options"][1]["key"] == "b"
    assert d["status"] == "paused"
    assert d["delivery_id"] == "delivery-structured"

    # Verify TTL is set on the suspended key
    ttl_remaining = await fake_redis.ttl("hitl:suspended:iid-struct")
    assert ttl_remaining > 0


@pytest.mark.asyncio
async def test_missing_or_ambiguous_delivery_keeps_suspended_state(manager, sus_store, fake_redis, view):
    """Unknown and ambiguous delivery hints cannot resume or delete state."""

    interaction = _make_interaction(interaction_id="iid-ambiguous", current_tier_level=1)
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-ambiguous"), ttl=ttl)
    await _record_delivery(
        fake_redis,
        interaction_id="iid-ambiguous",
        delivery_id="delivery-one",
        tier_level=1,
    )
    await _record_delivery(
        fake_redis,
        interaction_id="iid-ambiguous",
        delivery_id="delivery-two",
        tier_level=1,
    )

    agent = MagicMock()
    agent.name = "test-agent"
    response = await view._handle_hitl_resume(
        hitl_response={"turn_id": "iid-ambiguous", "value": "yes", "delivery_id": "delivery-unknown"},
        agent=agent,
        session_id="sess-1",
        user_id="user-1",
        request_session={"user_id": "user-1"},
    )

    assert response.status == 202
    assert await sus_store.load("iid-ambiguous") is not None
    agent.session.assert_not_called()

    response = await view._handle_hitl_resume(
        hitl_response={"turn_id": "iid-ambiguous", "value": "yes"},
        agent=agent,
        session_id="sess-1",
        user_id="user-1",
        request_session={"user_id": "user-1"},
    )

    assert response.status == 202
    assert await sus_store.load("iid-ambiguous") is not None
    stored_events = manager._event_journal.events
    ignored_causes = {
        event.cause
        for event in stored_events
        if event.interaction_id == "iid-ambiguous" and event.event_name == "hitl.response.ignored"
    }
    assert ignored_causes == {"unknown_delivery", "ambiguous_delivery"}


@pytest.mark.asyncio
async def test_partial_response_keeps_suspended_state(manager, sus_store, fake_redis, view):
    """A durable partial response does not resume a multi-party interaction."""

    interaction = _make_interaction(
        interaction_id="iid-partial",
        target_humans=["user-1", "user-2"],
        consensus_mode="all_required",
    )
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-partial"), ttl=ttl)
    await _record_delivery(fake_redis, interaction_id="iid-partial", delivery_id="delivery-partial")

    agent = MagicMock()
    agent.name = "test-agent"
    response = await view._handle_hitl_resume(
        hitl_response={"turn_id": "iid-partial", "value": "yes", "delivery_id": "delivery-partial"},
        agent=agent,
        session_id="sess-1",
        user_id="user-1",
        request_session={"user_id": "user-1"},
    )

    assert response.status == 202
    assert await sus_store.load("iid-partial") is not None
    assert await manager.get_result("iid-partial") is None
    agent.session.assert_not_called()


@pytest.mark.asyncio
async def test_manual_escalation_keeps_suspended_state(manager, sus_store, fake_redis, view):
    """Manual escalation advances tier without consuming suspended execution."""

    policy = EscalationPolicy(
        policy_id="policy:resume-escalation",
        name="Resume escalation",
        tiers=[
            EscalationTier(
                level=1,
                name="Review",
                channel_type="web",
                target_humans=["user-1"],
                timeout=30,
                action_type=EscalationActionType.INTERACT,
            ),
            EscalationTier(
                level=2,
                name="Senior review",
                channel_type="web",
                target_humans=["user-2"],
                timeout=30,
                action_type=EscalationActionType.INTERACT,
            ),
        ],
    )
    manager.register_policy(policy)
    interaction = _make_interaction(
        interaction_id="iid-escalating",
        policy_id=policy.policy_id,
        policy=policy,
        current_tier_level=1,
    )
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-escalating"), ttl=ttl)
    await _record_delivery(
        fake_redis,
        interaction_id="iid-escalating",
        delivery_id="delivery-escalating",
        tier_level=1,
    )

    agent = MagicMock()
    agent.name = "test-agent"
    response = await view._handle_hitl_resume(
        hitl_response={
            "turn_id": "iid-escalating",
            "value": ESCALATE_OPTION_KEY,
            "response_type": "free_text",
            "delivery_id": "delivery-escalating",
        },
        agent=agent,
        session_id="sess-1",
        user_id="user-1",
        request_session={"user_id": "user-1"},
    )

    assert response.status == 202
    assert await sus_store.load("iid-escalating") is not None
    advanced = await manager._load_interaction("iid-escalating")
    assert advanced is not None
    assert advanced.current_tier_level == 2
    assert await manager.get_result("iid-escalating") is None
    agent.session.assert_not_called()


@pytest.mark.asyncio
async def test_audit_failure_before_resume_is_retryable(manager, sus_store, fake_redis, view):
    """A durable response-receipt failure returns 503 without consuming suspension."""

    class FailingJournal(HitlEventJournal):
        """Journal double that simulates durable audit unavailability."""

        async def append(self, event: Any) -> Any:
            """Reject the response receipt before any transition."""

            raise HitlAuditUnavailable("journal unavailable")

    interaction = _make_interaction(interaction_id="iid-audit-failure")
    ttl = manager._compute_ttl(interaction)
    await manager._persist_interaction(interaction)
    await sus_store.save(_make_suspended("iid-audit-failure"), ttl=ttl)
    await _record_delivery(
        fake_redis,
        interaction_id="iid-audit-failure",
        delivery_id="delivery-audit-failure",
    )
    manager._event_journal = FailingJournal(fake_redis)

    agent = MagicMock()
    agent.name = "test-agent"
    response = await view._handle_hitl_resume(
        hitl_response={
            "turn_id": "iid-audit-failure",
            "value": "yes",
            "delivery_id": "delivery-audit-failure",
        },
        agent=agent,
        session_id="sess-1",
        user_id="user-1",
        request_session={"user_id": "user-1"},
    )

    assert response.status == 503
    assert await sus_store.load("iid-audit-failure") is not None
    agent.session.assert_not_called()
