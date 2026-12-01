"""Behavioral acceptance tests for user forgetting, suppression and derivative retry."""

from pathlib import Path

import aiosqlite
import pytest

from parrot.memory.agent_memory.models import ChatStorageEvidenceRef, MemoryRequestScope
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import ForgetPrincipal, UserMemoryStore


def _scope(*, tenant_id: str = "tenant-1", user_id: str = "user-1") -> MemoryRequestScope:
    """Build one trusted runtime identity."""
    return MemoryRequestScope(
        tenant_id=tenant_id,
        agent_id="agent-1",
        user_id=user_id,
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


def _candidate(
    value: str = "metric",
    *,
    provenance: str = "explicit",
    evidence_refs: tuple[str, ...] = ("chatstorage/v1/tenant-1/agent-1/user-1/session-1/turn-1",),
) -> UserKnowledgeCandidate:
    """Build a keyed claim whose evidence can be changed independently."""
    return UserKnowledgeCandidate(
        kind="preference",
        value=value,
        normalized_key="units",
        provenance=provenance,
        evidence_refs=evidence_refs,
    )


def _upsert(event_id: str, candidate: UserKnowledgeCandidate) -> UserKnowledgeCommand:
    """Build an idempotent upsert command."""
    return UserKnowledgeCommand(event_id=event_id, candidate=candidate)


def _forget(event_id: str, knowledge_id: str, revision: int) -> UserKnowledgeCommand:
    """Build a revision-checked forget command."""
    return UserKnowledgeCommand(
        event_id=event_id,
        operation="forget",
        knowledge_id=knowledge_id,
        expected_revision=revision,
    )


async def _table_rows(path: Path, table: str) -> list[tuple[object, ...]]:
    """Read an owned SQLite table after the store commits."""
    async with aiosqlite.connect(path) as database:
        cursor = await database.execute(f"SELECT * FROM {table}")
        return await cursor.fetchall()


@pytest.mark.asyncio
async def test_forget_physically_erases_and_suppresses(tmp_path: Path) -> None:
    """Forget removes fact content while retaining only a hashed suppression identity."""
    path = tmp_path / "memory.sqlite3"
    store = UserMemoryStore(path)
    scope = _scope()
    candidate = _candidate(evidence_refs=("message:turn-1", "episode:episode-1"))
    applied = await store.upsert(_upsert("upsert-1", candidate), scope=scope)
    assert applied.knowledge_id is not None
    assert applied.revision is not None

    receipt = await store.forget(_forget("forget-1", applied.knowledge_id, applied.revision), scope=scope)

    assert receipt.status == "applied"
    assert await store.recall("metric", scope=scope) == []
    assert await store.list(scope=scope) == []
    await store.close()

    suppressions = await _table_rows(path, "user_knowledge_suppressions")
    assert len(suppressions) == 1
    assert "metric" not in repr(suppressions)
    assert "message:turn-1" not in repr(suppressions)
    database_bytes = path.read_bytes()
    assert b'"value":"metric"' not in database_bytes


@pytest.mark.asyncio
async def test_stale_replay_cannot_resurrect(tmp_path: Path) -> None:
    """Stale evidence stays suppressed, duplicate forget is idempotent, and close alone retains data."""
    path = tmp_path / "memory.sqlite3"
    scope = _scope()
    evidence = ("message:turn-1",)
    store = UserMemoryStore(path)
    applied = await store.upsert(_upsert("upsert-1", _candidate(evidence_refs=evidence)), scope=scope)
    assert applied.knowledge_id is not None
    assert applied.revision is not None
    await store.close()

    reopened = UserMemoryStore(path)
    assert [item.value for item in await reopened.recall("metric", scope=scope)] == ["metric"]
    command = _forget("forget-1", applied.knowledge_id, applied.revision)
    assert (await reopened.forget(command, scope=scope)).status == "applied"
    assert (await reopened.forget(command, scope=scope)).status == "duplicate"

    stale_inference = _candidate(provenance="inferred", evidence_refs=evidence)
    stale_explicit = _candidate(evidence_refs=evidence)
    assert (await reopened.upsert(_upsert("stale-inferred", stale_inference), scope=scope)).status == "ignored"
    assert (await reopened.upsert(_upsert("stale-explicit", stale_explicit), scope=scope)).status == "ignored"
    assert await reopened.list(scope=scope) == []
    await reopened.close()


@pytest.mark.asyncio
async def test_later_explicit_statement_lifts_marker(tmp_path: Path) -> None:
    """A new explicit same-user declaration lifts suppression without serving old content."""
    path = tmp_path / "memory.sqlite3"
    store = UserMemoryStore(path)
    scope = _scope()
    original = await store.upsert(
        _upsert("upsert-1", _candidate(evidence_refs=("message:turn-1",))),
        scope=scope,
    )
    assert original.knowledge_id is not None
    assert original.revision is not None
    await store.forget(_forget("forget-1", original.knowledge_id, original.revision), scope=scope)

    later = await store.upsert(
        _upsert("upsert-2", _candidate("SI metric", evidence_refs=("message:turn-2",))),
        scope=scope,
    )

    assert later.status == "applied"
    assert [item.value for item in await store.recall("metric", scope=scope)] == ["SI metric"]
    await store.close()
    assert await _table_rows(path, "user_knowledge_suppressions") == []


@pytest.mark.asyncio
async def test_derivative_retry_survives_restart(tmp_path: Path) -> None:
    """Source-episode invalidation remains durably queued across store restart."""
    path = tmp_path / "memory.sqlite3"
    store = UserMemoryStore(path)
    scope = _scope()
    applied = await store.upsert(
        _upsert(
            "upsert-1",
            _candidate(evidence_refs=("episode:episode-1", "episode/v1/episode-2")),
        ),
        scope=scope,
    )
    assert applied.knowledge_id is not None
    assert applied.revision is not None
    await store.forget(_forget("forget-1", applied.knowledge_id, applied.revision), scope=scope)
    await store.close()

    reopened = UserMemoryStore(path)
    await reopened.configure()
    await reopened.close()
    rows = await _table_rows(path, "user_derivative_forgets")
    assert {row[:5] for row in rows} == {
        ("tenant-1", "agent-1", "user-1", "episode-1", "forget-1"),
        ("tenant-1", "agent-1", "user-1", "episode-2", "forget-1"),
    }


@pytest.mark.asyncio
async def test_derivative_queue_is_keyed_by_the_forgetting_principal(tmp_path: Path) -> None:
    """Two users citing one episode under one forget event id each queue their own entry (issue:88963719257b).

    The second citation does not overwrite the first's event id, each user reads only their own entries, and
    clearing one user's entries leaves the other's queued.
    """
    first, second = ForgetPrincipal("tenant-1", "agent-1", "user-1"), ForgetPrincipal("tenant-1", "agent-1", "user-2")
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        for principal, refs, forget_id in (
            (first, ("episode:shared-episode",), "shared-forget"),
            (second, ("episode:shared-episode", "episode:own-episode"), "shared-forget"),
        ):
            scope = _scope(user_id=principal.user_id)
            fact = await store.upsert(_upsert("upsert-1", _candidate(evidence_refs=refs)), scope=scope)
            assert fact.knowledge_id is not None
            assert fact.revision is not None
            forgotten = await store.forget(_forget(forget_id, fact.knowledge_id, fact.revision), scope=scope)
            assert forgotten.status == "applied"

        assert await store.derivative_forgets(first) == ("shared-episode",)
        assert set(await store.derivative_forgets(second)) == {"shared-episode", "own-episode"}
        assert await store.derivative_forgets(ForgetPrincipal("tenant-1", "agent-2", "user-1")) == ()

        assert await store.complete_derivative_forgets(second, ["shared-episode", "own-episode"]) == 2
        assert await store.derivative_forgets(second) == ()
        assert await store.derivative_forgets(first) == ("shared-episode",)
        with pytest.raises(ValueError):
            await store.derivative_forgets(first, limit=0)


@pytest.mark.asyncio
async def test_schema2_queue_keeps_only_entries_with_a_provable_principal(tmp_path: Path) -> None:
    """Opening a schema-2 database gives each queue entry the principals whose forget cited its episode.

    The proof is the episode reference's hash in a principal's forget suppression, whatever forget event id
    queued the entry. Users 2 and 5 cited ``episode-shared`` (5 through the forget command, as ``episode/v1/``),
    so both get an entry, while user 3, who forgot under the same event id, gets none. User 4 is the only
    principal that forgot under ``forget-solo`` but never cited ``episode-victim``, so that entry is dropped,
    as is one no forget names. Reopening is a no-op.
    """
    path = tmp_path / "memory.sqlite3"
    async with UserMemoryStore(path) as store:
        for user_id, fact_refs, forget_id, command_refs in (
            ("user-1", ("episode:episode-own",), "forget-own", ()),
            ("user-2", ("episode:episode-shared",), "forget-reused", ()),
            ("user-3", ("message:turn-1",), "forget-reused", ()),
            ("user-4", ("message:turn-1",), "forget-solo", ()),
            ("user-5", ("message:turn-1",), "forget-five", ("episode/v1/episode-shared",)),
        ):
            scope = _scope(user_id=user_id)
            fact = await store.upsert(_upsert("upsert-1", _candidate(evidence_refs=fact_refs)), scope=scope)
            assert fact.knowledge_id is not None
            assert fact.revision is not None
            command = UserKnowledgeCommand(
                event_id=forget_id,
                operation="forget",
                knowledge_id=fact.knowledge_id,
                expected_revision=fact.revision,
                evidence_refs=command_refs,
            )
            assert (await store.forget(command, scope=scope)).status == "applied"
    async with aiosqlite.connect(path) as database:
        await database.executescript("""
            DROP TABLE user_derivative_forgets;
            CREATE TABLE user_derivative_forgets (
                tenant_id TEXT NOT NULL,
                source_episode_id TEXT NOT NULL,
                forget_event_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (tenant_id, source_episode_id)
            );
            INSERT INTO user_derivative_forgets VALUES
                ('tenant-1', 'episode-own', 'forget-own', '2026-11-20T00:00:00+00:00'),
                ('tenant-1', 'episode-shared', 'forget-reused', '2026-11-20T00:00:00+00:00'),
                ('tenant-1', 'episode-victim', 'forget-solo', '2026-11-20T00:00:00+00:00'),
                ('tenant-1', 'episode-orphan', 'forget-missing', '2026-11-20T00:00:00+00:00');
            UPDATE user_memory_schema SET version = 2 WHERE component = 'user_knowledge';
            """)
        await database.commit()

    expected = {
        ("tenant-1", "agent-1", "user-1", "episode-own", "forget-own"),
        ("tenant-1", "agent-1", "user-2", "episode-shared", "forget-reused"),
        ("tenant-1", "agent-1", "user-5", "episode-shared", "forget-reused"),
    }
    queues = {"user-1": ("episode-own",), "user-2": ("episode-shared",), "user-5": ("episode-shared",)}
    for _ in range(2):
        async with UserMemoryStore(path) as reopened:
            for user_id in ("user-1", "user-2", "user-3", "user-4", "user-5"):
                principal = ForgetPrincipal("tenant-1", "agent-1", user_id)
                assert await reopened.derivative_forgets(principal) == queues.get(user_id, ())
        assert {row[:5] for row in await _table_rows(path, "user_derivative_forgets")} == expected
        assert await _table_rows(path, "user_memory_schema") == [("user_knowledge", 3)]


@pytest.mark.asyncio
async def test_tombstoned_or_foreign_tenant_evidence_unavailable(tmp_path: Path) -> None:
    """Unavailable ChatStorage evidence is ignored without content reads or suppression writes."""
    resolved_turns: list[str] = []

    async def resolve_tenant(evidence: ChatStorageEvidenceRef) -> str | None:
        resolved_turns.append(evidence.turn_id)
        if evidence.turn_id == "deleted-turn":
            return None
        if evidence.turn_id == "foreign-turn":
            return "tenant-2"
        return "tenant-1"

    path = tmp_path / "memory.sqlite3"
    store = UserMemoryStore(path, evidence_tenant_resolver=resolve_tenant)
    scope = _scope()
    deleted_ref = ChatStorageEvidenceRef(
        tenant_id="tenant-1",
        agent_name="agent-1",
        user_id="user-1",
        session_id="session-1",
        turn_id="deleted-turn",
    ).to_reference()
    foreign_stored_ref = ChatStorageEvidenceRef(
        tenant_id="tenant-1",
        agent_name="agent-1",
        user_id="user-1",
        session_id="session-1",
        turn_id="foreign-turn",
    ).to_reference()
    forged_tenant_ref = ChatStorageEvidenceRef(
        tenant_id="tenant-2",
        agent_name="agent-1",
        user_id="user-1",
        session_id="session-1",
        turn_id="turn-3",
    ).to_reference()
    missing_tenant_ref = "chatstorage/v1/agent-1/user-1/session-1/turn-4"

    for index, reference in enumerate((deleted_ref, foreign_stored_ref, forged_tenant_ref, missing_tenant_ref)):
        receipt = await store.upsert(
            _upsert(f"upsert-{index}", _candidate(evidence_refs=(reference,))),
            scope=scope,
        )
        assert receipt.status == "ignored"

    assert resolved_turns == ["deleted-turn", "foreign-turn"]
    assert await store.list(scope=scope) == []
    await store.close()
    assert await _table_rows(path, "user_knowledge_suppressions") == []


@pytest.mark.asyncio
async def test_ignored_events_do_not_retain_forgotten_content(tmp_path: Path) -> None:
    """Events that never produced a fact keep only a digest, so a later forget leaves no claim content on disk."""
    path = tmp_path / "memory.sqlite3"
    scope = _scope()
    evidence = ("message:turn-1",)
    store = UserMemoryStore(path)
    applied = await store.upsert(_upsert("upsert-1", _candidate(evidence_refs=evidence)), scope=scope)
    assert applied.knowledge_id is not None and applied.revision is not None
    assert (
        await store.forget(_forget("forget-1", applied.knowledge_id, applied.revision), scope=scope)
    ).status == "applied"

    stale = _upsert("stale-explicit", _candidate(evidence_refs=evidence))
    assert (await store.upsert(stale, scope=scope)).status == "ignored"
    # Replay detection still works without the raw payload: same command is a duplicate, a different one conflicts.
    assert (await store.upsert(stale, scope=scope)).status == "duplicate"
    other = _upsert("stale-explicit", _candidate(evidence_refs=("message:turn-9",)))
    assert (await store.upsert(other, scope=scope)).status == "conflict"
    await store.close()

    async with aiosqlite.connect(path) as database:
        cursor = await database.execute(
            "SELECT command_payload FROM user_knowledge_events WHERE event_id = ?", ("stale-explicit",)
        )
        stored = [row[0] for row in await cursor.fetchall()]
    assert stored and all(payload.startswith("sha256:") for payload in stored)
    assert b'"value":"metric"' not in path.read_bytes()
