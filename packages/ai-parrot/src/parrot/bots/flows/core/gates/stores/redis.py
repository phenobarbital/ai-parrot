"""Redis gate store (FEAT-890 M2)."""

from __future__ import annotations

import logging
from typing import Any

from ..models import GateRecord, GateStatusValue

#: Atomic compare-and-set for one gate (Lua scripts run atomically on the server).
#: KEYS: record key, global pending set, owner pending set.
#: ARGV: record JSON, expected stored status, new status, gate id. Returns 1 when written, 0 otherwise.
_COMPARE_AND_PUT_LUA = """
local current = redis.call('GET', KEYS[1])
if not current then
    return 0
end
if cjson.decode(current)['status'] ~= ARGV[2] then
    return 0
end
redis.call('SET', KEYS[1], ARGV[1])
if ARGV[3] == 'pending' then
    redis.call('SADD', KEYS[2], ARGV[4])
    redis.call('SADD', KEYS[3], ARGV[4])
else
    redis.call('SREM', KEYS[2], ARGV[4])
    redis.call('SREM', KEYS[3], ARGV[4])
end
return 1
"""


class RedisGateStore:
    """GateStore over an async Redis client."""

    def __init__(self, client: Any, *, prefix: str = "parrot:gates") -> None:
        """Initialize the store with an injected async Redis client."""
        self.client = client
        self.prefix = prefix
        self.logger = logging.getLogger(__name__)

    def _key(self, gate_id: str) -> str:
        """Return the Redis key for one gate record."""
        return f"{self.prefix}:{gate_id}"

    def _pending_key(self, owner: str | None = None) -> str:
        """Return the global or owner-specific pending-set key."""
        if owner is None:
            return f"{self.prefix}:pending"
        return f"{self.prefix}:pending:{owner}"

    async def put(self, record: GateRecord) -> None:
        """Write the record and maintain pending sets (global + per owner)."""
        await self.client.set(self._key(record.gate_id), record.model_dump_json())
        if record.status == "pending":
            await self.client.sadd(self._pending_key(), record.gate_id)
            await self.client.sadd(self._pending_key(record.owner), record.gate_id)
            return

        await self.client.srem(self._pending_key(), record.gate_id)
        await self.client.srem(self._pending_key(record.owner), record.gate_id)

    async def compare_and_put(self, record: GateRecord, *, expected_status: GateStatusValue) -> bool:
        """Write ``record`` iff the stored record has ``expected_status``, in one server-side Lua script.

        The script also maintains the global and per-owner pending sets, so the record and its indexes change
        together.

        Args:
            record: The new state of the gate.
            expected_status: Status the stored record must currently have.

        Returns:
            True when the record was written; False when it is missing or its status differs.
        """
        result = await self.client.eval(
            _COMPARE_AND_PUT_LUA,
            3,
            self._key(record.gate_id),
            self._pending_key(),
            self._pending_key(record.owner),
            record.model_dump_json(),
            expected_status,
            record.status,
            record.gate_id,
        )
        return bool(int(result))

    async def get(self, gate_id: str) -> GateRecord | None:
        """Return the record or None."""
        payload = await self.client.get(self._key(gate_id))
        if payload is None:
            return None
        return GateRecord.model_validate_json(payload)

    async def pending(self, owner: str | None = None) -> list[GateRecord]:
        """Return pending records, optionally for one owner, ordered by opened_at."""
        gate_ids = await self.client.smembers(self._pending_key(owner))
        records: list[GateRecord] = []
        for gate_id in gate_ids:
            if isinstance(gate_id, bytes):
                gate_id = gate_id.decode("utf-8")
            record = await self.get(gate_id)
            if record is not None and record.status == "pending":
                records.append(record)
        return sorted(records, key=lambda record: record.opened_at)
