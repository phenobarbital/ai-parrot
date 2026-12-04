"""Deterministic consolidation of one user's atoms through the gate (FEAT-942 M8). No LLM here."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from datetime import datetime

from parrot.memory.agent_memory.models import ChatStorageEvidenceRef, MemoryRequestScope
from parrot.memory.episodic.local_embedding import SharedEpisodeEmbeddingProvider
from parrot.memory.gate import GateConfig, GateItem, GateResult, run_gate
from parrot.memory.user.models import UserKnowledge
from parrot.memory.user.store import UserMemoryStore

_LoadedAtom = tuple[UserKnowledge, str, str, str | None, str | None]


class UserConsolidator:
    """Deterministic consolidation of one user's active atoms. No LLM in this module's Phase 2 surface."""

    def __init__(
        self,
        store: UserMemoryStore,
        *,
        config: GateConfig,
        embedding_provider: SharedEpisodeEmbeddingProvider | None = None,
    ) -> None:
        """Bind the consolidator to one user store and one gate configuration.

        Args:
            store: User memory store whose atoms are gated and where receipts are persisted.
            config: Gate thresholds; also part of every ``run_id``.
            embedding_provider: Optional provider used to embed atoms lacking a vector for its
                model identity; without one the gate runs on the vector-less path.
        """
        self._store = store
        self._config = config
        self._provider = embedding_provider
        self.logger = logging.getLogger(__name__)

    async def run(self, *, scope: MemoryRequestScope, now: datetime) -> GateResult | None:
        """Gate the user's active, currently valid atoms that no schema cites; persist one receipt row per stage.

        At most ``config.max_items`` atoms are gated per run: the most recently updated ones
        (``updated_at`` then ``knowledge_id``, both descending — the store's recency order).

        ``run_id`` is a hash of the sorted input ids and revisions and of the config; when receipts
        for that ``run_id`` already exist the run is skipped and ``None`` is returned.
        With a provider, atoms lacking an embedding for the provider's model identity are
        embedded from ``searchable_text`` in one batch and stored; an embedding failure
        degrades to the vector-less path. Item mapping: ``partition`` = context_key,
        ``group_key`` = kind + normalized_key (an unkeyed atom without a vector gets a group key
        unique to its knowledge_id), ``dedup_key`` = hash of kind + normalized_key + value,
        ``session_key`` = session of the first ChatStorage evidence ref, else the creation date.
        Atoms of another identity can never be read: every query binds the identity triple.
        """
        identity = UserMemoryStore._require_identity(scope)
        atoms = await self._load_atoms(identity, now)
        run_id = self._run_id(atoms)
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT 1 FROM memory_gate_receipts "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND run_id = ? LIMIT 1",
                (*identity, run_id),
            )
            try:
                if await cursor.fetchone() is not None:
                    return None
            finally:
                await cursor.close()

        vectors = await self._embed_missing(identity, atoms, now) if self._provider is not None else {}
        items = [self._to_item(atom, vectors.get(atom[0].knowledge_id)) for atom in atoms]
        # The gate is O(n^2) pure Python; keep it off the event loop.
        result = await asyncio.to_thread(run_gate, items, self._config, run_id=run_id)
        await self._persist(identity, result, now)
        return result

    async def _load_atoms(self, identity: tuple[str, str, str], now: datetime) -> list[_LoadedAtom]:
        """Load active, valid, uncited atoms for exactly one trusted identity.

        Bounded by ``config.max_items``: the most recently updated atoms are kept (same
        ``updated_at DESC, knowledge_id DESC`` order the store uses for its bounded reads), then
        returned ordered by ``knowledge_id``.

        Args:
            identity: Trusted ``(tenant_id, agent_id, user_id)`` triple bound into the query.
            now: Reference time for the validity window.

        Returns:
            At most ``config.max_items`` loaded atoms, ordered by ``knowledge_id``.
        """
        timestamp = now.isoformat()
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT knowledge_id, payload, searchable_text, embedding, embedding_model "
                "FROM user_knowledge "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND status = 'active' "
                "AND (valid_from IS NULL OR valid_from <= ?) AND (expires_at IS NULL OR expires_at > ?) "
                "AND knowledge_id NOT IN (SELECT knowledge_id FROM user_schema_evidence) "
                "ORDER BY updated_at DESC, knowledge_id DESC LIMIT ?",
                (*identity, timestamp, timestamp, self._config.max_items),
            )
            try:
                rows = await cursor.fetchall()
            finally:
                await cursor.close()
        rows = sorted(rows, key=lambda row: str(row[0]))
        return [
            (
                UserKnowledge.model_validate_json(row[1]),
                str(row[1]),
                str(row[2]),
                str(row[3]) if row[3] is not None else None,
                str(row[4]) if row[4] is not None else None,
            )
            for row in rows
        ]

    async def _embed_missing(
        self,
        identity: tuple[str, str, str],
        atoms: list[_LoadedAtom],
        now: datetime,
    ) -> dict[str, tuple[float, ...]]:
        """Embed missing vectors in one batch and persist them without overwriting changed atoms."""
        provider = self._provider
        if provider is None:
            return {}
        try:
            missing = [atom for atom in atoms if atom[4] != provider.identity]
            embedded = await provider.embed_batch([atom[2] for atom in missing]) if missing else []
            if len(embedded) != len(missing):
                raise ValueError("embedding provider returned an unexpected vector count")

            vectors: dict[str, tuple[float, ...]] = {}
            for atom in atoms:
                knowledge, _, _, stored_embedding, embedding_model = atom
                if embedding_model == provider.identity:
                    if stored_embedding is None:
                        raise ValueError("stored embedding is missing")
                    decoded = json.loads(stored_embedding)
                    if not isinstance(decoded, list):
                        raise ValueError("stored embedding is invalid")
                    vectors[knowledge.knowledge_id] = tuple(float(value) for value in decoded)
            vectors.update(
                {
                    atom[0].knowledge_id: tuple(float(value) for value in vector)
                    for atom, vector in zip(missing, embedded, strict=True)
                }
            )

            if missing:
                timestamp = now.isoformat()
                async with self._store.transaction() as database:
                    for atom in missing:
                        knowledge, raw_payload, searchable_text, _, _ = atom
                        vector = vectors[knowledge.knowledge_id]
                        await database.execute(
                            "UPDATE user_knowledge SET embedding = ?, embedding_model = ? "
                            "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND knowledge_id = ? "
                            "AND payload = ? AND searchable_text = ? AND status = 'active' "
                            "AND (valid_from IS NULL OR valid_from <= ?) "
                            "AND (expires_at IS NULL OR expires_at > ?) "
                            "AND knowledge_id NOT IN (SELECT knowledge_id FROM user_schema_evidence)",
                            (
                                json.dumps(vector, separators=(",", ":")),
                                provider.identity,
                                *identity,
                                knowledge.knowledge_id,
                                raw_payload,
                                searchable_text,
                                timestamp,
                                timestamp,
                            ),
                        )
            return vectors
        except Exception as exc:  # noqa: BLE001 - embeddings are optional and must not fail the write path
            self.logger.warning("User atom embedding failed: %s", type(exc).__name__)
            return {}

    def _to_item(self, atom: _LoadedAtom, vector: tuple[float, ...] | None) -> GateItem:
        """Map one user atom to the gate's content-free decision surface."""
        knowledge = atom[0]
        value_json = json.dumps(knowledge.value, sort_keys=True)
        # The kind is part of the key so a fact and a goal with the same unkeyed value never collapse.
        dedup_material = json.dumps([knowledge.kind, knowledge.normalized_key or "", value_json])
        if knowledge.normalized_key:
            group_key = f"{knowledge.kind}:{knowledge.normalized_key}"
        elif vector is None:
            # Unkeyed and vectorless: no evidence links it to another record, so it clusters alone.
            group_key = f"{knowledge.kind}:#{knowledge.knowledge_id}"
        else:
            group_key = f"{knowledge.kind}:"
        session_key = knowledge.created_at.date().isoformat()
        for reference in knowledge.evidence_refs:
            try:
                session_key = ChatStorageEvidenceRef.parse(reference).session_id
                break
            except ValueError:
                continue
        return GateItem(
            item_id=knowledge.knowledge_id,
            dedup_key=hashlib.sha256(dedup_material.encode()).hexdigest(),
            group_key=group_key,
            partition=UserMemoryStore._context_key(knowledge.context),
            session_key=session_key,
            observed_at=knowledge.created_at,
            vector=vector,
        )

    def _run_id(self, atoms: list[_LoadedAtom]) -> str:
        """Hash the sorted atom revisions and gate configuration into a stable run identity."""
        material = (
            json.dumps(
                sorted((atom[0].knowledge_id, atom[0].revision) for atom in atoms),
                separators=(",", ":"),
            )
            + self._config.model_dump_json()
        )
        return hashlib.sha256(material.encode()).hexdigest()

    async def _persist(
        self,
        identity: tuple[str, str, str],
        result: GateResult,
        now: datetime,
    ) -> None:
        """Persist one content-free row per executed gate stage in one transaction."""
        async with self._store.transaction() as database:
            await database.executemany(
                "INSERT OR IGNORE INTO memory_gate_receipts "
                "(tenant_id, agent_id, user_id, run_id, stage, reason, counts, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        *identity,
                        result.run_id,
                        receipt.stage,
                        receipt.reason,
                        json.dumps(receipt.counts, sort_keys=True, separators=(",", ":")),
                        now.isoformat(),
                    )
                    for receipt in result.receipts
                ],
            )
