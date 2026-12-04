"""UserConsolidator (FEAT-942 M8) over a real SQLite file."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.gate import GateConfig
from parrot.memory.user.consolidation import UserConsolidator
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore


class _FakeProvider:
    """Deterministic stand-in for SharedEpisodeEmbeddingProvider (identity + embed_batch)."""

    identity = "fake-model"

    def __init__(self, *, fail: bool = False) -> None:
        """Configure optional failure and retain submitted batches."""
        self.fail = fail
        self.batches: list[list[str]] = []

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Return one stable vector per text, or fail before returning any vector."""
        self.batches.append(texts)
        if self.fail:
            raise RuntimeError("embedding unavailable")
        return [[1.0, float(index + 1)] for index, _ in enumerate(texts)]


def _scope(user_id: str = "user-1") -> MemoryRequestScope:
    """Build one trusted user identity for consolidation tests."""
    return MemoryRequestScope(
        tenant_id="tenant-1",
        agent_id="agent-1",
        user_id=user_id,
        session_id="session-1",
        turn_id="turn-1",
        identity_provenance="runtime_derived",
    )


async def _seed(store: UserMemoryStore, scope: MemoryRequestScope, value: str) -> str:
    """Insert one active explicit atom and return its generated identifier."""
    receipt = await store.upsert(
        UserKnowledgeCommand(
            event_id=f"seed-{scope.user_id}-{value}",
            candidate=UserKnowledgeCandidate(
                kind="preference",
                normalized_key="drink",
                value=value,
                provenance="explicit",
                evidence_refs=(f"event:{value}",),
            ),
        ),
        scope=scope,
    )
    assert receipt.status == "applied"
    assert receipt.knowledge_id is not None
    return receipt.knowledge_id


async def _embedding_row(store: UserMemoryStore, knowledge_id: str) -> tuple[str | None, str | None] | None:
    """Read the vector columns for one atom."""
    async with store.transaction() as database:
        cursor = await database.execute(
            "SELECT embedding, embedding_model FROM user_knowledge WHERE knowledge_id = ?",
            (knowledge_id,),
        )
        try:
            row = await cursor.fetchone()
        finally:
            await cursor.close()
    if row is None:
        return None
    return (
        str(row[0]) if row[0] is not None else None,
        str(row[1]) if row[1] is not None else None,
    )


@pytest.mark.asyncio
async def test_receipts_persisted_and_run_skipped_when_unchanged(tmp_path: Path) -> None:
    """One row per stage; a second run returns None (AC18, AC19)."""
    scope = _scope()
    now = datetime.now(timezone.utc)
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        await _seed(store, scope, "tea")
        consolidator = UserConsolidator(store, config=GateConfig(min_new_items=1))

        first = await consolidator.run(scope=scope, now=now)
        second = await consolidator.run(scope=scope, now=now)

        assert first is not None
        assert second is None
        async with store.transaction() as database:
            cursor = await database.execute(
                "SELECT stage, reason, counts FROM memory_gate_receipts "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND run_id = ? ORDER BY stage",
                (scope.tenant_id, scope.agent_id, scope.user_id, first.run_id),
            )
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()

    assert len(rows) == len(first.receipts)
    assert {str(row[0]) for row in rows} == {receipt.stage for receipt in first.receipts}
    assert all(all(isinstance(value, int) for value in json.loads(row[2]).values()) for row in rows)


@pytest.mark.asyncio
async def test_receipts_hold_no_content(tmp_path: Path) -> None:
    """Stored rows contain reason codes and integers only (AC18)."""
    scope = _scope()
    value = "private-favorite-tea"
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        knowledge_id = await _seed(store, scope, value)
        result = await UserConsolidator(store, config=GateConfig(min_new_items=1)).run(
            scope=scope,
            now=datetime.now(timezone.utc),
        )
        assert result is not None
        async with store.transaction() as database:
            cursor = await database.execute(
                "SELECT run_id, stage, reason, counts, created_at FROM memory_gate_receipts "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ?",
                (scope.tenant_id, scope.agent_id, scope.user_id),
            )
            try:
                stored = json.dumps(await cursor.fetchall())
            finally:
                await cursor.close()

    assert value not in stored
    assert knowledge_id not in stored


@pytest.mark.asyncio
async def test_embedding_failure_degrades(tmp_path: Path) -> None:
    """Provider error -> vector-less path, no exception."""
    scope = _scope()
    provider = _FakeProvider(fail=True)
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        knowledge_id = await _seed(store, scope, "coffee")
        result = await UserConsolidator(
            store,
            config=GateConfig(min_new_items=1),
            embedding_provider=provider,
        ).run(scope=scope, now=datetime.now(timezone.utc))

        assert result is not None
        assert provider.batches and len(provider.batches) == 1
        assert await _embedding_row(store, knowledge_id) == (None, None)


@pytest.mark.asyncio
async def test_embeddings_only_with_provider(tmp_path: Path) -> None:
    """Without a provider no vector is stored; with one, vectors carry the model identity (AC20)."""
    scope_without = _scope("without-provider")
    scope_with = _scope("with-provider")
    provider = _FakeProvider()
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        without_id = await _seed(store, scope_without, "water")
        with_id = await _seed(store, scope_with, "tea")

        await UserConsolidator(store, config=GateConfig(min_new_items=1)).run(
            scope=scope_without,
            now=datetime.now(timezone.utc),
        )
        await UserConsolidator(
            store,
            config=GateConfig(min_new_items=1),
            embedding_provider=provider,
        ).run(scope=scope_with, now=datetime.now(timezone.utc))

        assert await _embedding_row(store, without_id) == (None, None)
        embedding = await _embedding_row(store, with_id)
        assert embedding is not None
        assert json.loads(embedding[0] or "null") == [1.0, 1.0]
        assert embedding[1] == provider.identity

        knowledge = (await store.list(scope=scope_with))[0]
        forgotten = await store.forget(
            UserKnowledgeCommand(
                event_id="forget-vector",
                operation="forget",
                knowledge_id=knowledge.knowledge_id,
                expected_revision=knowledge.revision,
            ),
            scope=scope_with,
        )
        assert forgotten.status == "applied"
        assert await _embedding_row(store, with_id) is None


async def _seed_unkeyed(store: UserMemoryStore, scope: MemoryRequestScope, kind: str, value: str) -> str:
    """Insert one active explicit atom without a normalized key and return its identifier."""
    receipt = await store.upsert(
        UserKnowledgeCommand(
            event_id=f"unkeyed-{kind}-{value}",
            candidate=UserKnowledgeCandidate(
                kind=kind,
                value=value,
                provenance="explicit",
                evidence_refs=(f"event:{kind}-{value}",),
            ),
        ),
        scope=scope,
    )
    assert receipt.status == "applied"
    assert receipt.knowledge_id is not None
    return receipt.knowledge_id


@pytest.mark.asyncio
async def test_unkeyed_vectorless_records_do_not_cluster_together(tmp_path: Path) -> None:
    """Unrelated unkeyed facts of one kind stay separate clusters instead of forming one admitted group."""
    scope = _scope()
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        for value in ("tea", "coffee", "water"):
            await _seed_unkeyed(store, scope, "fact", value)

        result = await UserConsolidator(store, config=GateConfig(min_new_items=1)).run(
            scope=scope,
            now=datetime.now(timezone.utc),
        )

    assert result is not None
    cluster_receipt = next(receipt for receipt in result.receipts if receipt.stage == "cluster")
    assert cluster_receipt.counts == {"items": 3, "clusters": 3}
    assert result.admitted == ()


@pytest.mark.asyncio
async def test_fact_and_goal_with_same_unkeyed_value_do_not_collapse(tmp_path: Path) -> None:
    """A fact and a goal with the same unkeyed value both survive deduplication."""
    scope = _scope()
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        await _seed_unkeyed(store, scope, "fact", "sunny")
        await _seed_unkeyed(store, scope, "goal", "sunny")

        result = await UserConsolidator(store, config=GateConfig(min_new_items=1)).run(
            scope=scope,
            now=datetime.now(timezone.utc),
        )

    assert result is not None
    dedup_receipt = next(receipt for receipt in result.receipts if receipt.stage == "dedup")
    assert dedup_receipt.counts == {"items": 2, "duplicates": 0}


@pytest.mark.asyncio
async def test_max_items_bounds_loaded_atoms_to_most_recent(tmp_path: Path) -> None:
    """Only the ``max_items`` most recently updated atoms are loaded and gated."""
    scope = _scope()
    async with UserMemoryStore(tmp_path / "memory.sqlite3") as store:
        identifiers = [await _seed_unkeyed(store, scope, "fact", f"value-{index}") for index in range(5)]
        async with store.transaction() as database:
            # Pin distinct, increasing update times so recency does not depend on clock resolution.
            for index, knowledge_id in enumerate(identifiers):
                await database.execute(
                    "UPDATE user_knowledge SET updated_at = ? WHERE knowledge_id = ?",
                    (datetime(2026, 1, 1 + index, tzinfo=timezone.utc).isoformat(), knowledge_id),
                )
        consolidator = UserConsolidator(store, config=GateConfig(min_new_items=1, max_items=3))
        now = datetime.now(timezone.utc)
        identity = (scope.tenant_id, scope.agent_id, scope.user_id or "")

        loaded = await consolidator._load_atoms(identity, now)
        result = await consolidator.run(scope=scope, now=now)

    assert [atom[0].knowledge_id for atom in loaded] == sorted(identifiers[2:])
    assert result is not None
    assert result.receipts[0].stage == "triage"
    assert result.receipts[0].counts == {"items": 3}
