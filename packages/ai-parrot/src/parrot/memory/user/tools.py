"""Request-scoped user-memory tools (FEAT-942 M6): confirmation and prospective intentions."""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any

from parrot.memory.agent_memory.models import MemoryRequestScope
from parrot.memory.agent_memory.runtime import current_memory_scope
from parrot.memory.user.intentions import IntentionStore
from parrot.memory.user.models import UserKnowledge, UserKnowledgeCommand
from parrot.memory.user.store import UserMemoryStore
from parrot.tools.toolkit import AbstractToolkit

_CONFIRMATION_TOOLS = ("list_pending_memories", "confirm_memory", "reject_memory")
_INTENTION_TOOLS = (
    "create_intention",
    "list_intentions",
    "reschedule_intention",
    "complete_intention",
    "cancel_intention",
)


class UserMemoryToolkit(AbstractToolkit):
    """Request-scoped user-memory tools. Scope comes only from ``current_memory_scope()``.

    Every tool fails closed with ``ValueError`` when no scope is bound or it has no user_id.
    Mutating tools mint ``event_id = "um:<turn_id>:<sha256(tool|args)[:16]>"`` so a retried
    call in the same turn is a duplicate. Tool arguments never carry identity.
    """

    tool_prefix: str = "um"

    def __init__(self, store: UserMemoryStore, *, intentions: IntentionStore | None = None, **kwargs: Any) -> None:
        """Exclude (``exclude_tools``) the tools of a capability whose store is None."""
        include_confirmation = bool(kwargs.pop("include_confirmation", True))
        self._store = store
        self._intentions = intentions
        excluded: tuple[str, ...] = () if include_confirmation else _CONFIRMATION_TOOLS
        if intentions is None:
            excluded += _INTENTION_TOOLS
        self.exclude_tools = (*type(self).exclude_tools, *excluded)
        self.logger = logging.getLogger(__name__)
        super().__init__(**kwargs)

    @staticmethod
    def _scope() -> MemoryRequestScope:
        """Return the bound request scope or fail closed."""
        scope = current_memory_scope()
        if scope is None or scope.user_id is None:
            raise ValueError("user memory tools require a bound request scope with a user")
        return scope

    @staticmethod
    def _event_id(scope: MemoryRequestScope, tool: str, args: dict[str, Any]) -> str:
        """Return the retry-stable event id for one tool call in one turn."""
        material = f"{tool}|{json.dumps(args, sort_keys=True, default=str)}"
        digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]
        return f"um:{scope.turn_id}:{digest}"

    @staticmethod
    def _parse_due(value: str) -> datetime:
        """Parse an ISO-8601 datetime with a UTC offset."""
        due_at = datetime.fromisoformat(value)
        if due_at.utcoffset() is None:
            raise ValueError("due_at must include a UTC offset")
        return due_at

    def _require_intentions(self) -> IntentionStore:
        """Return the configured intention store for a directly invoked excluded method."""
        if self._intentions is None:
            raise ValueError("intention tools are unavailable")
        return self._intentions

    async def list_pending_memories(self, limit: int = 20) -> list[dict[str, Any]]:
        """List facts inferred about the user that await their confirmation (id, revision, kind, value)."""
        scope = self._scope()
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        identity = UserMemoryStore._require_identity(scope)
        async with self._store.transaction() as database:
            cursor = await database.execute(
                "SELECT payload FROM user_knowledge "
                "WHERE tenant_id = ? AND agent_id = ? AND user_id = ? AND status = 'pending' "
                "ORDER BY updated_at DESC, knowledge_id DESC LIMIT ?",
                (*identity, limit),
            )
            rows = await cursor.fetchall()
            await cursor.close()
        pending = [UserKnowledge.model_validate_json(row[0]) for row in rows]
        return [
            {
                "knowledge_id": memory.knowledge_id,
                "revision": memory.revision,
                "kind": memory.kind,
                "value": memory.value,
            }
            for memory in pending
        ]

    async def confirm_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
        """Confirm a pending inferred fact. Call only after the user explicitly agreed in this conversation."""
        scope = self._scope()
        command = UserKnowledgeCommand(
            event_id=self._event_id(
                scope,
                "confirm_memory",
                {"knowledge_id": knowledge_id, "expected_revision": expected_revision},
            ),
            knowledge_id=knowledge_id,
            expected_revision=expected_revision,
            operation="confirm",
        )
        receipt = await self._store.resolve_pending(command, scope=scope)
        return receipt.model_dump(mode="json")

    async def reject_memory(self, knowledge_id: str, expected_revision: int) -> dict[str, Any]:
        """Discard a pending inferred fact the user said is wrong; it will not be proposed again."""
        scope = self._scope()
        command = UserKnowledgeCommand(
            event_id=self._event_id(
                scope,
                "reject_memory",
                {"knowledge_id": knowledge_id, "expected_revision": expected_revision},
            ),
            knowledge_id=knowledge_id,
            expected_revision=expected_revision,
            operation="reject",
        )
        receipt = await self._store.resolve_pending(command, scope=scope)
        return receipt.model_dump(mode="json")

    async def create_intention(self, statement: str, due_at: str) -> dict[str, Any]:
        """Remember something the user intends to do, to bring it up in a later conversation when it is due.

        This does not send a notification. ``due_at`` must be an ISO-8601 datetime with a UTC
        offset (for example 2026-12-04T09:00:00+01:00); resolve relative dates yourself.
        """
        scope = self._scope()
        intentions = self._require_intentions()
        receipt = await intentions.create(
            scope=scope,
            event_id=self._event_id(scope, "create_intention", {"statement": statement, "due_at": due_at}),
            statement=statement,
            due_at=self._parse_due(due_at),
            now=datetime.now(timezone.utc),
        )
        return receipt.model_dump(mode="json")

    async def list_intentions(self) -> list[dict[str, Any]]:
        """List the user's open intentions with id, revision, due time and whether each is due."""
        scope = self._scope()
        intentions = self._require_intentions()
        now = datetime.now(timezone.utc)
        return [
            {
                "intention_id": intention.intention_id,
                "revision": intention.revision,
                "statement": intention.statement,
                "due_at": intention.due_at.isoformat(),
                "due": intention.due_at <= now,
            }
            for intention in await intentions.open(scope=scope, now=now)
        ]

    async def reschedule_intention(self, intention_id: str, expected_revision: int, due_at: str) -> dict[str, Any]:
        """Move an open intention to a new ISO-8601 datetime with a UTC offset."""
        scope = self._scope()
        intentions = self._require_intentions()
        receipt = await intentions.reschedule(
            intention_id,
            scope=scope,
            expected_revision=expected_revision,
            due_at=self._parse_due(due_at),
            now=datetime.now(timezone.utc),
        )
        return receipt.model_dump(mode="json")

    async def complete_intention(self, intention_id: str, expected_revision: int) -> dict[str, Any]:
        """Mark an intention as done once the user confirms it; it stops being brought up."""
        scope = self._scope()
        intentions = self._require_intentions()
        receipt = await intentions.complete(intention_id, scope=scope, expected_revision=expected_revision)
        return receipt.model_dump(mode="json")

    async def cancel_intention(self, intention_id: str) -> dict[str, Any]:
        """Cancel and erase an open intention at the user's request."""
        scope = self._scope()
        intentions = self._require_intentions()
        receipt = await intentions.cancel(intention_id, scope=scope)
        return receipt.model_dump(mode="json")
