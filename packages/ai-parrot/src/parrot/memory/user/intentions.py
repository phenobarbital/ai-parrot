"""Open, time-triggered user intentions (FEAT-942 M3); lifecycle lives in code, not in the model."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.user.models import UserKnowledgeCandidate, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore


class ProspectiveIntention(BaseModel):
    """One open intention of one user."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intention_id: str
    tenant_id: str
    agent_id: str
    user_id: str
    statement: str = Field(min_length=1, max_length=500)
    due_at: datetime
    expires_at: datetime
    evidence_refs: tuple[str, ...]
    created_at: datetime
    updated_at: datetime
    revision: int


class IntentionReceipt(BaseModel):
    """Outcome of one intention mutation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    intention_id: str | None = None
    revision: int | None = None
    status: Literal["applied", "duplicate", "conflict", "ignored"]


class IntentionStore:
    """Open intentions of one user; every method checks identity before any SQL."""

    def __init__(self, store: UserMemoryStore, *, grace: timedelta, max_open: int = 50) -> None:
        """Share the user store's connection through ``store.transaction()``."""
        self._store = store
        self._grace = grace
        self._max_open = max_open
        self.logger = logging.getLogger(__name__)

    @staticmethod
    def _intention_id(scope: MemoryRequestScope, event_id: str) -> str:
        """Derive a stable id from the identity triple and the retry-stable event id."""
        digest = hashlib.sha256()
        for value in (scope.tenant_id, scope.agent_id, scope.user_id or "", event_id):
            encoded = value.encode("utf-8")
            digest.update(len(encoded).to_bytes(4, "big"))
            digest.update(encoded)
        return f"ui-{digest.hexdigest()}"

    @staticmethod
    def _utc(value: datetime, *, name: str) -> datetime:
        """Return an aware datetime in UTC."""
        if value.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware")
        return value.astimezone(timezone.utc)

    @staticmethod
    def _demotion_command(intention: ProspectiveIntention) -> UserKnowledgeCommand:
        """Build the ``fact`` upsert that replaces an expired intention."""
        return UserKnowledgeCommand(
            event_id=f"intention-demote:{intention.intention_id}",
            candidate=UserKnowledgeCandidate(
                kind="fact",
                value={"past_intention": intention.statement, "due_at": intention.due_at.isoformat()},
                provenance="explicit",
                evidence_refs=intention.evidence_refs,
            ),
        )

    async def create(
        self, *, scope: MemoryRequestScope, event_id: str, statement: str, due_at: datetime, now: datetime
    ) -> IntentionReceipt:
        """Insert one intention; ``expires_at`` = ``due_at`` + grace; evidence is ``("event:<event_id>",)``.

        ``intention_id`` is derived from the identity triple and ``event_id``; a repeated
        ``event_id`` returns ``duplicate``. ``ignored`` when the user already has ``max_open``.

        Raises:
            ValueError: missing user identity, blank or over-long statement, naive ``due_at``,
                or ``due_at`` not after ``now``.
        """
        identity = UserMemoryStore._require_identity(scope)
        normalized_statement = statement.strip()
        if not normalized_statement or len(normalized_statement) > 500:
            raise ValueError("statement must be 1..500 characters")
        due_at_utc = self._utc(due_at, name="due_at")
        now_utc = self._utc(now, name="now")
        if due_at_utc <= now_utc:
            raise ValueError("due_at must be after now")

        intention_id = self._intention_id(scope, event_id)
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is not None:
                current = ProspectiveIntention.model_validate_json(row[0])
                return IntentionReceipt(
                    intention_id=current.intention_id,
                    revision=current.revision,
                    status="duplicate",
                )

            cursor = await database.execute(
                "SELECT COUNT(*) FROM user_intentions "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND expires_at > ?",
                (*identity, now_utc.isoformat()),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is not None and int(row[0]) >= self._max_open:
                return IntentionReceipt(status="ignored")

            intention = ProspectiveIntention(
                intention_id=intention_id,
                tenant_id=identity[0],
                agent_id=identity[1],
                user_id=identity[2],
                statement=normalized_statement,
                due_at=due_at_utc,
                expires_at=due_at_utc + self._grace,
                evidence_refs=(f"event:{event_id}",),
                created_at=now_utc,
                updated_at=now_utc,
                revision=0,
            )
            # Refuse now what could never be demoted later (over-long evidence ref or value).
            self._demotion_command(intention)
            await database.execute(
                "INSERT INTO user_intentions "
                "(intention_id, tenant_id, agent_id, user_id, due_at, expires_at, updated_at, payload) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    intention.intention_id,
                    intention.tenant_id,
                    intention.agent_id,
                    intention.user_id,
                    intention.due_at.isoformat(),
                    intention.expires_at.isoformat(),
                    intention.updated_at.isoformat(),
                    intention.model_dump_json(),
                ),
            )
        return IntentionReceipt(intention_id=intention_id, revision=0, status="applied")

    async def open(
        self, *, scope: MemoryRequestScope, now: datetime, horizon: timedelta | None = None, limit: int = 20
    ) -> list[ProspectiveIntention]:
        """Return unexpired intentions ordered by ``due_at``; with ``horizon`` only those due by ``now + horizon``."""
        identity = UserMemoryStore._require_identity(scope)
        now_utc = self._utc(now, name="now")
        parameters: tuple[object, ...] = (*identity, now_utc.isoformat())
        horizon_clause = ""
        if horizon is not None:
            horizon_clause = " AND due_at <= ?"
            parameters = (*parameters, (now_utc + horizon).isoformat())
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND expires_at > ?"
                f"{horizon_clause} ORDER BY due_at, intention_id LIMIT ?",
                (*parameters, limit),
            )
            rows = await cursor.fetchall()
            await cursor.close()
        return [ProspectiveIntention.model_validate_json(row[0]) for row in rows]

    async def reschedule(
        self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int, due_at: datetime, now: datetime
    ) -> IntentionReceipt:
        """Move ``due_at`` and ``expires_at``, bumping ``revision``.

        Returns ``conflict`` on a stale revision and ``ignored`` when unknown.
        """
        identity = UserMemoryStore._require_identity(scope)
        due_at_utc = self._utc(due_at, name="due_at")
        now_utc = self._utc(now, name="now")
        if due_at_utc <= now_utc:
            raise ValueError("due_at must be after now")

        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None:
                return IntentionReceipt(status="ignored")
            current = ProspectiveIntention.model_validate_json(row[0])
            if current.revision != expected_revision:
                return IntentionReceipt(
                    intention_id=current.intention_id,
                    revision=current.revision,
                    status="conflict",
                )
            updated = current.model_copy(
                update={
                    "due_at": due_at_utc,
                    "expires_at": due_at_utc + self._grace,
                    "updated_at": now_utc,
                    "revision": current.revision + 1,
                }
            )
            await database.execute(
                "UPDATE user_intentions SET due_at = ?, expires_at = ?, updated_at = ?, payload = ? "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (
                    updated.due_at.isoformat(),
                    updated.expires_at.isoformat(),
                    updated.updated_at.isoformat(),
                    updated.model_dump_json(),
                    intention_id,
                    *identity,
                ),
            )
        return IntentionReceipt(
            intention_id=intention_id,
            revision=updated.revision,
            status="applied",
        )

    async def complete(
        self, intention_id: str, *, scope: MemoryRequestScope, expected_revision: int
    ) -> IntentionReceipt:
        """Delete a fulfilled intention; ``conflict`` on a stale revision, ``ignored`` when unknown."""
        identity = UserMemoryStore._require_identity(scope)
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None:
                return IntentionReceipt(status="ignored")
            current = ProspectiveIntention.model_validate_json(row[0])
            if current.revision != expected_revision:
                return IntentionReceipt(
                    intention_id=current.intention_id,
                    revision=current.revision,
                    status="conflict",
                )
            await database.execute(
                "DELETE FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
        return IntentionReceipt(
            intention_id=intention_id,
            revision=current.revision,
            status="applied",
        )

    async def cancel(self, intention_id: str, *, scope: MemoryRequestScope) -> IntentionReceipt:
        """Delete an intention without leaving a record; ``ignored`` when unknown."""
        identity = UserMemoryStore._require_identity(scope)
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
            row = await cursor.fetchone()
            await cursor.close()
            if row is None:
                return IntentionReceipt(status="ignored")
            current = ProspectiveIntention.model_validate_json(row[0])
            await database.execute(
                "DELETE FROM user_intentions "
                "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                (intention_id, *identity),
            )
        return IntentionReceipt(
            intention_id=intention_id,
            revision=current.revision,
            status="applied",
        )

    async def sweep_expired(self, *, scope: MemoryRequestScope, now: datetime) -> int:
        """Demote every intention with ``expires_at <= now`` and return how many rows were removed.

        For each, in one transaction: the upsert of an explicit ``fact`` with event_id
        ``intention-demote:<intention_id>``, value ``{"past_intention": statement, "due_at": iso}``
        and the intention's evidence; then the row is deleted whatever the receipt
        (``applied``/``duplicate``: demoted; ``ignored``: the claim was forgotten).
        A failed or unaccepted upsert leaves the row for the next sweep.
        Idempotent across crashes and concurrent callers.
        """
        identity = UserMemoryStore._require_identity(scope)
        now_utc = self._utc(now, name="now")
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_intentions "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND expires_at <= ? "
                "ORDER BY expires_at, intention_id",
                (*identity, now_utc.isoformat()),
            )
            rows = await cursor.fetchall()
            await cursor.close()
        intentions = [ProspectiveIntention.model_validate_json(row[0]) for row in rows]

        removed = 0
        for intention in intentions:
            try:
                # One transaction per row: a cancel, complete or reschedule lands before or after, never between.
                async with self._store.transaction() as database:
                    cursor = await database.execute(
                        "SELECT payload FROM user_intentions "
                        "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ? "
                        "AND expires_at <= ?",
                        (intention.intention_id, *identity, now_utc.isoformat()),
                    )
                    row = await cursor.fetchone()
                    await cursor.close()
                    if row is None:
                        continue
                    command = self._demotion_command(ProspectiveIntention.model_validate_json(row[0]))
                    receipt = await self._store._upsert_locked(database, command, scope=scope)
                    if receipt.status not in {"applied", "duplicate", "ignored"}:
                        continue
                    await database.execute(
                        "DELETE FROM user_intentions "
                        "WHERE intention_id = ? AND tenant_id = ? AND agent_id = ? AND user_id = ?",
                        (intention.intention_id, *identity),
                    )
            except Exception as exc:  # noqa: BLE001 - one failed demotion must not block other expired rows
                self.logger.warning("Intention demotion failed: %s", type(exc).__name__)
                continue
            removed += 1
        return removed
