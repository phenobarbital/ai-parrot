"""UserMemoryToolkit (FEAT-942 M6)."""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.agent_memory.runtime import bind_memory_scope, reset_memory_scope
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore
from parrot.memory.user.tools import UserMemoryToolkit


def _scope() -> MemoryRequestScope:
    """Return one deterministic trusted request scope."""
    return MemoryRequestScope(
        tenant_id="tenant-1",
        agent_id="agent-1",
        user_id="user-1",
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


@pytest.mark.asyncio
async def test_tools_fail_closed_without_scope(tmp_path: Path) -> None:
    """No bound scope or no user_id -> ValueError (AC13)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite") as store:
        toolkit = UserMemoryToolkit(store, intentions=IntentionStore(store, grace=timedelta(hours=72)))
        due_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
        calls = (
            toolkit.list_pending_memories(),
            toolkit.confirm_memory("knowledge-1", 0),
            toolkit.reject_memory("knowledge-1", 0),
            toolkit.create_intention("Review the contract", due_at),
            toolkit.list_intentions(),
            toolkit.reschedule_intention("intention-1", 0, due_at),
            toolkit.complete_intention("intention-1", 0),
            toolkit.cancel_intention("intention-1"),
        )
        for call in calls:
            with pytest.raises(ValueError, match="bound request scope"):
                await call


@pytest.mark.asyncio
async def test_tool_retry_is_duplicate(tmp_path: Path) -> None:
    """Same call in the same turn returns duplicate."""
    async with UserMemoryStore(tmp_path / "memory.sqlite") as store:
        toolkit = UserMemoryToolkit(store, intentions=IntentionStore(store, grace=timedelta(hours=72)))
        token = bind_memory_scope(_scope())
        try:
            due_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
            first = await toolkit.create_intention("Review the contract", due_at)
            duplicate = await toolkit.create_intention("Review the contract", due_at)
        finally:
            reset_memory_scope(token)

    assert first["status"] == "applied"
    assert duplicate["status"] == "duplicate"
    assert duplicate["intention_id"] == first["intention_id"]


@pytest.mark.asyncio
async def test_capability_tools_excluded_when_disabled(tmp_path: Path) -> None:
    """Tool list follows the flags (intentions store present/absent, include_confirmation)."""
    async with UserMemoryStore(tmp_path / "memory.sqlite") as store:
        intentions = IntentionStore(store, grace=timedelta(hours=72))
        confirmation_only = UserMemoryToolkit(store)
        intentions_only = UserMemoryToolkit(store, intentions=intentions, include_confirmation=False)
        neither = UserMemoryToolkit(store, include_confirmation=False)

        confirmation_names = {tool.name for tool in confirmation_only.get_tools()}
        intention_names = {tool.name for tool in intentions_only.get_tools()}
        neither_names = {tool.name for tool in neither.get_tools()}

    assert confirmation_names == {"um_list_pending_memories", "um_confirm_memory", "um_reject_memory"}
    assert intention_names == {
        "um_create_intention",
        "um_list_intentions",
        "um_reschedule_intention",
        "um_complete_intention",
        "um_cancel_intention",
    }
    assert neither_names == set()


def test_no_tool_accepts_identity_arguments(tmp_path: Path) -> None:
    """No tool signature has user_id, tenant_id or agent_id (AC13)."""
    del tmp_path
    identity_arguments = {"user_id", "tenant_id", "agent_id"}
    tool_methods = (
        "list_pending_memories",
        "confirm_memory",
        "reject_memory",
        "create_intention",
        "list_intentions",
        "reschedule_intention",
        "complete_intention",
        "cancel_intention",
    )

    for name in tool_methods:
        assert identity_arguments.isdisjoint(inspect.signature(getattr(UserMemoryToolkit, name)).parameters)


@pytest.mark.asyncio
async def test_old_pending_memory_stays_listable(tmp_path: Path) -> None:
    """A pending record older than 100 newer active ones is still listed."""
    async with UserMemoryStore(tmp_path / "memory.sqlite") as store:
        for index in range(101):
            await store.upsert(
                UserKnowledgeCommand(
                    event_id=f"event-{index}",
                    candidate=UserKnowledgeCandidate(
                        kind="fact",
                        value=f"value-{index}",
                        provenance="inferred" if index == 0 else "explicit",
                        evidence_refs=(f"event:{index}",),
                    ),
                ),
                scope=_scope(),
            )
        toolkit = UserMemoryToolkit(store)
        token = bind_memory_scope(_scope())
        try:
            pending = await toolkit.list_pending_memories()
            with pytest.raises(ValueError, match="limit"):
                await toolkit.list_pending_memories(limit=-1)
        finally:
            reset_memory_scope(token)

    assert [item["value"] for item in pending] == ["value-0"]
