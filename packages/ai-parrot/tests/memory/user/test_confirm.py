"""Confirm / reject of pending user records (FEAT-942 M2)."""

from __future__ import annotations

from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore


def _scope() -> MemoryRequestScope:
    """Build one trusted runtime identity."""
    return MemoryRequestScope(
        tenant_id="tenant-1",
        agent_id="agent-1",
        user_id="user-1",
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


def _inferred(value: str, *, key: str = "units") -> UserKnowledgeCandidate:
    """Build a pending inferred candidate with stable evidence."""
    return UserKnowledgeCandidate(
        kind="preference",
        value=value,
        normalized_key=key,
        provenance="inferred",
        evidence_refs=(f"evidence:{value}",),
    )


def _resolve(operation: str, event_id: str, knowledge_id: str, revision: int) -> UserKnowledgeCommand:
    """Build a revision-checked pending-record command."""
    return UserKnowledgeCommand(
        event_id=event_id,
        operation=operation,
        knowledge_id=knowledge_id,
        expected_revision=revision,
    )


def _upsert(event_id: str, candidate: UserKnowledgeCandidate) -> UserKnowledgeCommand:
    """Build an idempotent inferred upsert command."""
    return UserKnowledgeCommand(event_id=event_id, candidate=candidate)


@pytest.mark.asyncio
async def test_confirm_activates_pending(tmp_path: Path) -> None:
    """pending -> active, confirmed_at set, profile now returns it (AC2)."""
    scope = _scope()
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        proposed = await store.upsert(_upsert("propose-1", _inferred("metric")), scope=scope)
        assert proposed.knowledge_id is not None
        assert proposed.revision is not None
        assert await store.profile(scope=scope) == []

        receipt = await store.resolve_pending(
            _resolve("confirm", "confirm-1", proposed.knowledge_id, proposed.revision),
            scope=scope,
        )
        stored = await store.list(scope=scope)
        profile = await store.profile(scope=scope)

    assert receipt.status == "applied"
    assert [(item.knowledge_id, item.status, item.revision) for item in stored] == [
        (proposed.knowledge_id, "active", proposed.revision)
    ]
    assert stored[0].provenance == "inferred"
    assert stored[0].confirmed_at is not None
    assert [item.knowledge_id for item in profile] == [proposed.knowledge_id]


@pytest.mark.asyncio
async def test_confirm_supersedes_same_key_active(tmp_path: Path) -> None:
    """The previous active record becomes superseded."""
    scope = _scope()
    explicit = UserKnowledgeCandidate(
        kind="preference",
        value="imperial",
        normalized_key="units",
        provenance="explicit",
        evidence_refs=("evidence:imperial",),
    )
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        active = await store.upsert(_upsert("explicit-1", explicit), scope=scope)
        pending = await store.upsert(_upsert("inferred-1", _inferred("metric")), scope=scope)
        assert active.knowledge_id is not None
        assert pending.knowledge_id is not None
        assert pending.revision is not None

        receipt = await store.resolve_pending(
            _resolve("confirm", "confirm-1", pending.knowledge_id, pending.revision),
            scope=scope,
        )
        history = {item.knowledge_id: item for item in await store.list(scope=scope)}
        profile = await store.profile(scope=scope)

    assert receipt.status == "applied"
    assert history[active.knowledge_id].status == "superseded"
    assert history[pending.knowledge_id].status == "active"
    assert history[pending.knowledge_id].supersedes_id == active.knowledge_id
    assert [item.knowledge_id for item in profile] == [pending.knowledge_id]


@pytest.mark.asyncio
async def test_reject_erases_and_blocks_reproposal(tmp_path: Path) -> None:
    """Row and events gone; the same inferred upsert (same evidence) returns ignored (AC3)."""
    scope = _scope()
    candidate = _inferred("metric")
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        proposed = await store.upsert(_upsert("propose-1", candidate), scope=scope)
        assert proposed.knowledge_id is not None
        assert proposed.revision is not None

        receipt = await store.resolve_pending(
            _resolve("reject", "reject-1", proposed.knowledge_id, proposed.revision),
            scope=scope,
        )
        async with store.transaction() as database:
            cursor = await database.execute("SELECT event_id FROM user_knowledge_events ORDER BY event_id")
            event_ids = [str(row[0]) for row in await cursor.fetchall()]
            await cursor.close()
        reproposed = await store.upsert(_upsert("propose-2", candidate), scope=scope)

        assert await store.list(scope=scope) == []
        assert await store.derivative_forget_principals() == ()

    assert receipt.status == "applied"
    assert event_ids == ["reject-1"]
    assert reproposed.status == "ignored"


@pytest.mark.asyncio
async def test_resolve_conflicts_and_replay(tmp_path: Path) -> None:
    """Stale revision / non-pending -> conflict; same event_id -> duplicate (AC4)."""
    scope = _scope()
    candidate = _inferred("metric")
    with pytest.raises(ValueError, match="confirm takes no candidate"):
        UserKnowledgeCommand(
            event_id="invalid-confirm",
            operation="confirm",
            knowledge_id="knowledge-1",
            expected_revision=0,
            candidate=candidate,
        )

    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        proposed = await store.upsert(_upsert("propose-1", candidate), scope=scope)
        assert proposed.knowledge_id is not None
        assert proposed.revision is not None
        stale = await store.resolve_pending(
            _resolve("confirm", "stale-confirm", proposed.knowledge_id, proposed.revision + 1),
            scope=scope,
        )
        command = _resolve("confirm", "confirm-1", proposed.knowledge_id, proposed.revision)
        applied = await store.resolve_pending(command, scope=scope)
        replay = await store.resolve_pending(command, scope=scope)
        non_pending = await store.resolve_pending(
            _resolve("reject", "reject-1", proposed.knowledge_id, proposed.revision),
            scope=scope,
        )

    assert stale.status == "conflict"
    assert applied.status == "applied"
    assert replay.status == "duplicate"
    assert replay.knowledge_id == proposed.knowledge_id
    assert non_pending.status == "conflict"


@pytest.mark.asyncio
async def test_reject_erases_pending_siblings_of_the_claim(tmp_path: Path) -> None:
    """Rejecting one pending record erases every pending sibling of its claim, so none stays confirmable."""
    scope = _scope()
    explicit = UserKnowledgeCandidate(
        kind="preference",
        value="Madrid",
        normalized_key="city",
        provenance="explicit",
        evidence_refs=("evidence:Madrid",),
    )
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        active = await store.upsert(_upsert("explicit-city", explicit), scope=scope)
        rejected = await store.upsert(_upsert("propose-paris-1", _inferred("Paris", key="city")), scope=scope)
        sibling = await store.upsert(_upsert("propose-paris-2", _inferred("Paris", key="city")), scope=scope)
        unrelated = await store.upsert(_upsert("propose-units", _inferred("metric")), scope=scope)
        assert rejected.knowledge_id is not None and rejected.revision is not None
        assert sibling.knowledge_id is not None and sibling.revision is not None
        assert unrelated.knowledge_id is not None and unrelated.revision is not None
        assert sibling.knowledge_id != rejected.knowledge_id

        receipt = await store.resolve_pending(
            _resolve("reject", "reject-paris", rejected.knowledge_id, rejected.revision),
            scope=scope,
        )
        sibling_confirm = await store.resolve_pending(
            _resolve("confirm", "confirm-paris", sibling.knowledge_id, sibling.revision),
            scope=scope,
        )
        unrelated_confirm = await store.resolve_pending(
            _resolve("confirm", "confirm-units", unrelated.knowledge_id, unrelated.revision),
            scope=scope,
        )
        async with store.transaction() as database:
            cursor = await database.execute("SELECT event_id FROM user_knowledge_events ORDER BY event_id")
            event_ids = [str(row[0]) for row in await cursor.fetchall()]
            await cursor.close()
        remaining = {item.knowledge_id: item.status for item in await store.list(scope=scope)}

    assert receipt.status == "applied"
    assert sibling_confirm.status == "ignored"
    assert unrelated_confirm.status == "applied"
    assert remaining == {active.knowledge_id: "active", unrelated.knowledge_id: "active"}
    assert "propose-paris-1" not in event_ids
    assert "propose-paris-2" not in event_ids
