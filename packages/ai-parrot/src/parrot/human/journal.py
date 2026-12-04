"""Durable HITL evidence over the manager-owned Redis database."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import uuid4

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
local delivery_mapping = ARGV[2]
local submitted_sequence = ARGV[3]
-- Pre-encoded JSON split around the sequence value. Evidence is never decoded and
-- re-encoded here: cjson would turn empty arrays into objects and round numbers.
local event_prefix, event_suffix = ARGV[4], ARGV[5]
local envelope_prefix, envelope_suffix = ARGV[6], ARGV[7]

local event_type = key_type(event_key)
if event_type ~= "none" and event_type ~= "string" then
    return {"unavailable", "event key has type " .. event_type}
end

if event_type == "string" then
    if has_expiry(event_key) then
        return {"unavailable", "event key unexpectedly expires"}
    end
    local record_ok, record = pcall(cjson.decode, redis.call("GET", event_key))
    if not record_ok or type(record) ~= "table" or type(record["event"]) ~= "string" then
        return {"unavailable", "stored event record is invalid"}
    end
    if record["digest"] ~= digest then
        return {"event_conflict", "event_id already identifies different content"}
    end
    return {"existing", record["event"]}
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

if submitted_sequence ~= "0" then
    return {"input_conflict", "a new event must have sequence zero"}
end

local current = 0
if sequence_type == "string" then
    current = tonumber(redis.call("GET", sequence_key))
    if current == nil or current < 0 or current % 1 ~= 0 then
        return {"unavailable", "sequence value is not a non-negative integer"}
    end
end

local assigned = string.format("%d", current + 1)
local assigned_event = event_prefix .. assigned .. event_suffix
local assigned_envelope = envelope_prefix .. assigned .. envelope_suffix

redis.call("SET", sequence_key, assigned)
redis.call("SET", event_key, cjson.encode({digest=digest, event=assigned_event}))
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

        # Serialize with a unique placeholder so the script only has to splice in the sequence.
        placeholder = f"__hitl_sequence_{uuid4().hex}__"
        template = {**payload, "sequence": placeholder}
        envelope = EventEnvelope(
            topic=event.event_name,
            payload=template,
            event_id=event.event_id,
            timestamp=event.occurred_at,
            correlation_id=event.correlation_id,
            schema_version=event.schema_version,
        )
        encoded_envelope = DefaultCodec().encode(envelope).get("envelope")
        if not isinstance(encoded_envelope, str):
            raise HitlAuditUnavailable("DefaultCodec did not produce the expected envelope field")
        event_json = json.dumps(template, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        event_parts = self._split_at(event_json, placeholder)
        envelope_parts = self._split_at(encoded_envelope, placeholder)

        aggregate = f"i:{event.interaction_id}" if event.interaction_id is not None else f"c:{event.correlation_id}"
        sequence_key = f"hitl:audit:sequence:{aggregate}"
        event_key = f"hitl:audit:event:{event.event_id}"
        # Only dispatch attempts own a delivery mapping; later responses merely reference it.
        owns_delivery = bool(event.delivery_id) and event.event_name.startswith("hitl.dispatch.")
        delivery_key = f"hitl:audit:delivery:{event.delivery_id}" if owns_delivery else ""
        delivery_mapping = self._delivery_mapping(event) if owns_delivery else ""

        try:
            response = await self.redis.eval(
                self._APPEND_SCRIPT,
                4,
                sequence_key,
                event_key,
                self.stream,
                delivery_key,
                digest,
                delivery_mapping,
                str(event.sequence),
                *event_parts,
                *envelope_parts,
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
    def _split_at(encoded: str, placeholder: str) -> tuple[str, str]:
        """Split pre-encoded JSON around the single quoted sequence placeholder."""
        parts = encoded.split(json.dumps(placeholder))
        if len(parts) != 2:
            raise HitlAuditUnavailable("pre-encoded HITL evidence has no unique sequence slot")
        return parts[0], parts[1]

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
