"""Durable HITL evidence over the manager-owned Redis database."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from navigator_eventbus import EventEnvelope
from navigator_eventbus.backends.redis_streams import DefaultCodec
from redis.asyncio import Redis

from .events import HitlLifecycleEvent


class HitlAuditUnavailable(RuntimeError):
    """A durable journal operation failed; stop the affected step."""


class HitlTransitionConflict(RuntimeError):
    """A loaded interaction snapshot no longer owns the transition."""


class HitlEventJournal:
    """Use an externally owned Redis client and a dedicated untrimmed stream."""

    redis: Redis
    stream: str

    _APPEND_SCRIPT = r"""
local function key_type(key)
    return redis.call("TYPE", key)["ok"]
end

local function has_expiry(key)
    local ttl = redis.call("PTTL", key)
    return ttl ~= -1 and ttl ~= -2
end

local sequence_key = KEYS[1]
local event_key = KEYS[2]
local stream_key = KEYS[3]
local delivery_key = KEYS[4]
local digest = ARGV[1]
local event_json = ARGV[2]
local envelope_json = ARGV[3]
local delivery_mapping = ARGV[4]

local event_type = key_type(event_key)
if event_type ~= "none" and event_type ~= "string" then
    return {"unavailable", "event key has type " .. event_type}
end

if event_type == "string" then
    if has_expiry(event_key) then
        return {"unavailable", "event key unexpectedly expires"}
    end
    local record_ok, record = pcall(cjson.decode, redis.call("GET", event_key))
    if not record_ok or type(record) ~= "table" or type(record["event"]) ~= "table" then
        return {"unavailable", "stored event record is invalid"}
    end
    if record["digest"] ~= digest then
        return {"event_conflict", "event_id already identifies different content"}
    end
    return {"existing", cjson.encode(record["event"])}
end

local sequence_type = key_type(sequence_key)
if sequence_type ~= "none" and sequence_type ~= "string" then
    return {"unavailable", "sequence key has type " .. sequence_type}
end
if sequence_type == "string" and has_expiry(sequence_key) then
    return {"unavailable", "sequence key unexpectedly expires"}
end

local stream_type = key_type(stream_key)
if stream_type ~= "none" and stream_type ~= "stream" then
    return {"unavailable", "stream key has type " .. stream_type}
end
if stream_type == "stream" and has_expiry(stream_key) then
    return {"unavailable", "stream key unexpectedly expires"}
end

if delivery_mapping ~= "" then
    local delivery_type = key_type(delivery_key)
    if delivery_type ~= "none" and delivery_type ~= "string" then
        return {"unavailable", "delivery key has type " .. delivery_type}
    end
    if delivery_type == "string" then
        if has_expiry(delivery_key) then
            return {"unavailable", "delivery key unexpectedly expires"}
        end
        if redis.call("GET", delivery_key) ~= delivery_mapping then
            return {"delivery_conflict", "delivery_id already identifies a different attempt"}
        end
    end
end

local event_ok, event = pcall(cjson.decode, event_json)
local envelope_ok, envelope = pcall(cjson.decode, envelope_json)
if not event_ok or type(event) ~= "table" or not envelope_ok or type(envelope) ~= "table" then
    return {"unavailable", "pre-encoded event or envelope is invalid"}
end
if event["sequence"] ~= 0 then
    return {"input_conflict", "a new event must have sequence zero"}
end
if type(envelope["payload"]) ~= "table" then
    return {"unavailable", "pre-encoded envelope payload is invalid"}
end

local current = 0
if sequence_type == "string" then
    current = tonumber(redis.call("GET", sequence_key))
    if current == nil or current < 0 or current % 1 ~= 0 then
        return {"unavailable", "sequence value is not a non-negative integer"}
    end
end

local assigned = current + 1
event["sequence"] = assigned
envelope["payload"]["sequence"] = assigned
local assigned_event = cjson.encode(event)
local assigned_envelope = cjson.encode(envelope)

redis.call("SET", sequence_key, tostring(assigned))
redis.call("SET", event_key, cjson.encode({digest=digest, event=event}))
if delivery_mapping ~= "" then
    redis.call("SET", delivery_key, delivery_mapping)
end
redis.call("XADD", stream_key, "*", "envelope", assigned_envelope)
return {"appended", assigned_event}
"""

    def __init__(self, redis: Redis, *, stream: str = "parrot:hitl:events") -> None:
        """Bind existing resources without opening another connection."""
        self.redis = redis
        self.stream = stream

    async def append(self, event: HitlLifecycleEvent) -> HitlLifecycleEvent:
        """Append one immutable logical event and return its assigned sequence.

        Args:
            event: Validated versioned lifecycle evidence. New events have sequence
                zero; an event returned by an earlier ambiguous append may be retried.

        Returns:
            The stored event with its aggregate-local sequence assigned.

        Raises:
            ValueError: If an immutable event or delivery identifier is reused for
                different content.
            HitlAuditUnavailable: If Redis cannot prove and commit durable evidence.
        """
        payload = event.model_dump(mode="json")
        digest_payload = dict(payload)
        digest_payload.pop("sequence", None)
        canonical_payload = json.dumps(
            digest_payload,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

        envelope = EventEnvelope(
            topic=event.event_name,
            payload=payload,
            event_id=event.event_id,
            timestamp=event.occurred_at,
            correlation_id=event.correlation_id,
            schema_version=event.schema_version,
        )
        encoded_fields = DefaultCodec().encode(envelope)
        encoded_envelope = encoded_fields.get("envelope")
        if not isinstance(encoded_envelope, str):
            raise HitlAuditUnavailable("DefaultCodec did not produce the expected envelope field")

        aggregate = f"i:{event.interaction_id}" if event.interaction_id is not None else f"c:{event.correlation_id}"
        sequence_key = f"hitl:audit:sequence:{aggregate}"
        event_key = f"hitl:audit:event:{event.event_id}"
        delivery_key = f"hitl:audit:delivery:{event.delivery_id}" if event.delivery_id else ""
        delivery_mapping = self._delivery_mapping(event) if event.delivery_id else ""
        event_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

        try:
            response = await self.redis.eval(
                self._APPEND_SCRIPT,
                4,
                sequence_key,
                event_key,
                self.stream,
                delivery_key,
                digest,
                event_json,
                encoded_envelope,
                delivery_mapping,
            )
        except Exception as exc:
            raise HitlAuditUnavailable("Redis failed to append durable HITL evidence") from exc

        status, stored_event = self._decode_response(response)
        if status in {"event_conflict", "delivery_conflict", "input_conflict"}:
            raise ValueError(stored_event)
        if status not in {"appended", "existing"}:
            raise HitlAuditUnavailable(stored_event)
        try:
            return HitlLifecycleEvent.model_validate_json(stored_event)
        except Exception as exc:
            raise HitlAuditUnavailable("Redis returned invalid stored HITL evidence") from exc

    @staticmethod
    def _delivery_mapping(event: HitlLifecycleEvent) -> str:
        """Return the immutable recipient-attempt mapping for a delivery ID."""
        mapping = {
            "attempt": event.delivery_id,
            "channel": event.channel,
            "interaction_id": event.interaction_id,
            "recipient": event.recipient,
            "tier_level": event.tier_level,
        }
        return json.dumps(mapping, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

    @staticmethod
    def _decode_response(response: Any) -> tuple[str, str]:
        """Normalize redis-py byte/string script responses."""
        if not isinstance(response, (list, tuple)) or len(response) != 2:
            raise HitlAuditUnavailable("Redis returned an invalid journal response")
        values = [value.decode("utf-8") if isinstance(value, bytes) else value for value in response]
        if not all(isinstance(value, str) for value in values):
            raise HitlAuditUnavailable("Redis returned a non-text journal response")
        return values[0], values[1]


__all__ = ["HitlAuditUnavailable", "HitlTransitionConflict", "HitlEventJournal"]
