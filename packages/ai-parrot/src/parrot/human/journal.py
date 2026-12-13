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
from .models import HumanInteraction, HumanResponse, InteractionResult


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
local delivery_index_key = KEYS[5]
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
    local index_type = key_type(delivery_index_key)
    if index_type ~= "none" and index_type ~= "list" then
        return {"unavailable", "delivery index has type " .. index_type}
    end
    if index_type == "list" and has_expiry(delivery_index_key) then
        return {"unavailable", "delivery index unexpectedly expires"}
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
    if key_type(delivery_key) == "none" then
        redis.call("RPUSH", delivery_index_key, delivery_mapping)
    end
    redis.call("SET", delivery_key, delivery_mapping)
end
redis.call("XADD", stream_key, "*", "envelope", assigned_envelope)
return {"appended", assigned_event}
"""

    _TRANSITION_SCRIPT = r"""
local function key_type(key)
    return redis.call("TYPE", key)["ok"]
end

local function has_expiry(key)
    local ttl = redis.call("PTTL", key)
    return ttl ~= -1 and ttl ~= -2
end

local function decode_json(value, description)
    local ok, decoded = pcall(cjson.decode, value)
    if not ok or type(decoded) ~= "table" then
        return nil, {"unavailable", description}
    end
    return decoded, nil
end

local interaction_key = KEYS[1]
local responses_key = KEYS[2]
local result_key = KEYS[3]
local stream_key = KEYS[4]
local mode = ARGV[1]
local interaction_json = ARGV[2]
local responses_json = ARGV[3]
local result_json = ARGV[4]
local expected_revision = tonumber(ARGV[5])
local ttl = tonumber(ARGV[6])
local events, events_error = decode_json(ARGV[7], "event batch is invalid")
if events_error then
    return events_error
end

if expected_revision == nil or expected_revision < -1 or expected_revision % 1 ~= 0 then
    return {"unavailable", "expected revision is invalid"}
end
if ttl == nil or ttl <= 0 or ttl % 1 ~= 0 then
    return {"unavailable", "transition TTL is invalid"}
end

local interaction_type = key_type(interaction_key)
if interaction_type ~= "none" and interaction_type ~= "string" then
    return {"unavailable", "interaction key has type " .. interaction_type}
end
local responses_type = key_type(responses_key)
if responses_type ~= "none" and responses_type ~= "string" then
    return {"unavailable", "responses key has type " .. responses_type}
end
local result_type = key_type(result_key)
if result_type ~= "none" and result_type ~= "string" then
    return {"unavailable", "result key has type " .. result_type}
end
local stream_type = key_type(stream_key)
if stream_type ~= "none" and stream_type ~= "stream" then
    return {"unavailable", "stream key has type " .. stream_type}
end
if stream_type == "stream" and has_expiry(stream_key) then
    return {"unavailable", "stream key unexpectedly expires"}
end

local submitted_interaction, interaction_error = decode_json(interaction_json, "interaction payload is invalid")
if interaction_error then
    return interaction_error
end
if responses_json ~= "" then
    local submitted_responses, responses_error = decode_json(responses_json, "responses payload is invalid")
    if responses_error then
        return responses_error
    end
end

if mode == "progress" then
    if result_type == "string" then
        return {"transition_conflict", "a terminal result already exists"}
    end
    if expected_revision == -1 then
        if interaction_type ~= "none" then
            return {"transition_conflict", "interaction already exists"}
        end
        if responses_type ~= "none" then
            return {"transition_conflict", "responses already exist for a new interaction"}
        end
    else
        if interaction_type ~= "string" then
            return {"transition_conflict", "interaction is missing"}
        end
        local current, current_error = decode_json(redis.call("GET", interaction_key), "stored interaction is invalid")
        if current_error then
            return current_error
        end
        if current["interaction_id"] ~= submitted_interaction["interaction_id"] then
            return {"unavailable", "stored interaction belongs to another key"}
        end
        if (current["revision"] or 0) ~= expected_revision then
            return {"transition_conflict", "interaction revision changed"}
        end
    end
elseif mode == "terminal" then
    if result_type == "string" then
        local stored_result, stored_error = decode_json(redis.call("GET", result_key), "stored result is invalid")
        if stored_error then
            return stored_error
        end
        if stored_result["interaction_id"] ~= submitted_interaction["interaction_id"] then
            return {"unavailable", "stored result belongs to another interaction"}
        end
        return {"existing", ""}
    end
    if interaction_type ~= "string" then
        return {"transition_conflict", "interaction is missing"}
    end
    local current, current_error = decode_json(redis.call("GET", interaction_key), "stored interaction is invalid")
    if current_error then
        return current_error
    end
    if current["interaction_id"] ~= submitted_interaction["interaction_id"] then
        return {"unavailable", "stored interaction belongs to another key"}
    end
    if (current["revision"] or 0) ~= expected_revision
        or (current["current_tier_level"] or 0) ~= submitted_interaction["current_tier_level"] then
        return {"transition_conflict", "interaction revision or tier changed"}
    end
else
    return {"unavailable", "transition mode is invalid"}
end

-- State preconditions come first: a worker that lost the race may reuse a
-- deterministic event ID with different content and must see that it lost.
for _, event in ipairs(events) do
    local event_type = key_type(event["event_key"])
    if event_type ~= "none" and event_type ~= "string" then
        return {"unavailable", "event key has type " .. event_type}
    end
    if event_type == "string" then
        if has_expiry(event["event_key"]) then
            return {"unavailable", "event key unexpectedly expires"}
        end
        local record, record_error = decode_json(redis.call("GET", event["event_key"]), "stored event record is invalid")
        if record_error then
            return record_error
        end
        if record["digest"] ~= event["digest"] or type(record["event"]) ~= "string" then
            return {"event_conflict", "event_id already identifies different content"}
        end
    elseif event["submitted_sequence"] ~= "0" then
        return {"input_conflict", "a new event must have sequence zero"}
    end

    local sequence_type = key_type(event["sequence_key"])
    if sequence_type ~= "none" and sequence_type ~= "string" then
        return {"unavailable", "sequence key has type " .. sequence_type}
    end
    if sequence_type == "string" then
        if has_expiry(event["sequence_key"]) then
            return {"unavailable", "sequence key unexpectedly expires"}
        end
        local sequence = tonumber(redis.call("GET", event["sequence_key"]))
        if sequence == nil or sequence < 0 or sequence % 1 ~= 0 then
            return {"unavailable", "sequence value is not a non-negative integer"}
        end
    end

    if event["delivery_mapping"] ~= "" then
        local delivery_type = key_type(event["delivery_key"])
        if delivery_type ~= "none" and delivery_type ~= "string" then
            return {"unavailable", "delivery key has type " .. delivery_type}
        end
        if delivery_type == "string" then
            if has_expiry(event["delivery_key"]) then
                return {"unavailable", "delivery key unexpectedly expires"}
            end
            if redis.call("GET", event["delivery_key"]) ~= event["delivery_mapping"] then
                return {"delivery_conflict", "delivery_id already identifies a different attempt"}
            end
        end
        local index_type = key_type(event["delivery_index_key"])
        if index_type ~= "none" and index_type ~= "list" then
            return {"unavailable", "delivery index has type " .. index_type}
        end
        if index_type == "list" and has_expiry(event["delivery_index_key"]) then
            return {"unavailable", "delivery index unexpectedly expires"}
        end
    end
end

for _, event in ipairs(events) do
    if key_type(event["event_key"]) == "none" then
        local current = 0
        if key_type(event["sequence_key"]) == "string" then
            current = tonumber(redis.call("GET", event["sequence_key"]))
        end
        local assigned = string.format("%d", current + 1)
        redis.call("SET", event["sequence_key"], assigned)
        redis.call("SET", event["event_key"], cjson.encode({digest=event["digest"], event=event["event_prefix"] .. assigned .. event["event_suffix"]}))
        if event["delivery_mapping"] ~= "" then
            if key_type(event["delivery_key"]) == "none" then
                redis.call("RPUSH", event["delivery_index_key"], event["delivery_mapping"])
            end
            redis.call("SET", event["delivery_key"], event["delivery_mapping"])
        end
        redis.call("XADD", stream_key, "*", "envelope", event["envelope_prefix"] .. assigned .. event["envelope_suffix"])
    end
end

if mode == "progress" then
    redis.call("SET", interaction_key, interaction_json, "EX", ttl)
    if responses_json ~= "" then
        redis.call("SET", responses_key, responses_json, "EX", ttl)
    end
else
    redis.call("SET", result_key, result_json, "EX", 86400)
end
return {"committed", ""}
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
        delivery_index_key = self._delivery_index_key(event.interaction_id) if owns_delivery else ""

        try:
            response = await self.redis.eval(
                self._APPEND_SCRIPT,
                5,
                sequence_key,
                event_key,
                self.stream,
                delivery_key,
                delivery_index_key,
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

    async def get(self, event_id: str) -> HitlLifecycleEvent | None:
        """Return the stored event for ``event_id``, if it was ever appended.

        Raises:
            HitlAuditUnavailable: If Redis cannot be read or the record is invalid.
        """
        try:
            raw = await self.redis.get(f"hitl:audit:event:{event_id}")
            if raw is None:
                return None
            return HitlLifecycleEvent.model_validate_json(json.loads(raw)["event"])
        except Exception as exc:
            raise HitlAuditUnavailable("Redis failed to read durable HITL evidence") from exc

    async def deliveries(self, interaction_id: str) -> list[dict[str, Any]]:
        """Return one interaction's delivery attempts, oldest first.

        Raises:
            HitlAuditUnavailable: If Redis cannot be read or a record is invalid.
        """
        try:
            records = await self.redis.lrange(self._delivery_index_key(interaction_id), 0, -1)
            return [json.loads(record) for record in records]
        except Exception as exc:
            raise HitlAuditUnavailable("Redis failed to read HITL delivery evidence") from exc

    async def commit_progress(
        self,
        *,
        before: HumanInteraction | None,
        after: HumanInteraction,
        responses: list[HumanResponse] | None,
        events: list[HitlLifecycleEvent],
        ttl: int,
    ) -> None:
        """Compare revision, increment and atomically persist progress with evidence.

        Args:
            before: Immutable interaction snapshot loaded before the transition, or
                ``None`` when initially creating the interaction.
            after: Interaction state after the transition without a revision bump.
            responses: Active consensus responses to persist, when changed.
            events: Immutable evidence emitted with this transition.
            ttl: Bounded lifetime for operational interaction and response keys.

        Raises:
            ValueError: If the caller supplies an invalid batch or snapshot.
            HitlTransitionConflict: If another worker changed the interaction or won.
            HitlAuditUnavailable: If Redis cannot verify and commit the batch.
        """
        if ttl <= 0:
            raise ValueError("ttl must be positive")
        if before is None:
            if after.revision != 0:
                raise ValueError("a newly created interaction must start at revision zero")
            expected_revision = -1
            persisted = after
        else:
            if before.interaction_id != after.interaction_id:
                raise ValueError("before and after must identify the same interaction")
            if after.revision != before.revision:
                raise ValueError("after must retain the loaded revision until commit")
            expected_revision = before.revision
            persisted = after.model_copy(update={"revision": expected_revision + 1})
        self._validate_responses(responses, after.interaction_id)
        event_batch = self._prepare_event_batch(events, after.interaction_id)

        status, message = await self._commit_transition(
            mode="progress",
            interaction=persisted,
            responses=responses,
            result=None,
            expected_revision=expected_revision,
            ttl=ttl,
            event_batch=event_batch,
        )
        self._raise_transition_status(status, message)
        if status != "committed":
            raise HitlAuditUnavailable("Redis returned an invalid progress transition response")
        after.revision = persisted.revision

    async def commit_terminal(
        self,
        *,
        interaction: HumanInteraction,
        result: InteractionResult,
        events: list[HitlLifecycleEvent],
    ) -> bool:
        """Claim result and terminal evidence once, preserving result EX 86400.

        Args:
            interaction: Current interaction snapshot that owns the terminal attempt.
            result: Consolidated winning result for the interaction.
            events: Immutable terminal evidence to append with the result.

        Returns:
            ``True`` for the terminal winner and ``False`` if a result already exists.

        Raises:
            ValueError: If the result or evidence batch has mismatched ownership.
            HitlTransitionConflict: If a nonterminal interaction changed before claim.
            HitlAuditUnavailable: If Redis cannot verify and commit the batch.
        """
        if result.interaction_id != interaction.interaction_id:
            raise ValueError("result and interaction must identify the same interaction")
        if result.tier_level != interaction.current_tier_level:
            raise ValueError("result tier must match the current interaction tier")
        event_batch = self._prepare_event_batch(events, interaction.interaction_id)
        status, message = await self._commit_transition(
            mode="terminal",
            interaction=interaction,
            responses=None,
            result=result,
            expected_revision=interaction.revision,
            ttl=1,
            event_batch=event_batch,
        )
        self._raise_transition_status(status, message)
        if status == "committed":
            return True
        if status == "existing":
            return False
        raise HitlAuditUnavailable("Redis returned an invalid terminal transition response")

    async def _commit_transition(
        self,
        *,
        mode: str,
        interaction: HumanInteraction,
        responses: list[HumanResponse] | None,
        result: InteractionResult | None,
        expected_revision: int,
        ttl: int,
        event_batch: list[dict[str, str]],
    ) -> tuple[str, str]:
        """Execute one prevalidated bounded Redis transition script."""
        response_payload = ""
        if responses is not None:
            response_payload = json.dumps(
                [response.model_dump(mode="json") for response in responses],
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
        result_payload = "" if result is None else result.model_dump_json()
        try:
            response = await self.redis.eval(
                self._TRANSITION_SCRIPT,
                4,
                f"hitl:interaction:{interaction.interaction_id}",
                f"hitl:responses:{interaction.interaction_id}",
                f"hitl:result:{interaction.interaction_id}",
                self.stream,
                mode,
                interaction.model_dump_json(),
                response_payload,
                result_payload,
                str(expected_revision),
                str(ttl),
                json.dumps(event_batch, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
            )
        except Exception as exc:
            raise HitlAuditUnavailable("Redis failed to commit durable HITL transition") from exc
        return self._decode_response(response)

    def _prepare_event_batch(self, events: list[HitlLifecycleEvent], interaction_id: str) -> list[dict[str, str]]:
        """Validate immutable event ownership and create script-safe batch records."""
        if not events:
            raise ValueError("transition evidence must not be empty")
        records: list[dict[str, str]] = []
        event_ids: set[str] = set()
        delivery_mappings: dict[str, str] = {}
        for event in events:
            if event.interaction_id != interaction_id:
                raise ValueError("transition evidence must belong to the interaction")
            if event.event_id in event_ids:
                raise ValueError("transition evidence contains a duplicate event_id")
            event_ids.add(event.event_id)
            record = self._event_record(event)
            delivery_id = event.delivery_id
            mapping = record["delivery_mapping"]
            if delivery_id and mapping:
                previous_mapping = delivery_mappings.setdefault(delivery_id, mapping)
                if previous_mapping != mapping:
                    raise ValueError("delivery_id identifies different transition attempts")
            records.append(record)
        return records

    @staticmethod
    def _validate_responses(responses: list[HumanResponse] | None, interaction_id: str) -> None:
        """Reject response batches that cannot belong to one interaction."""
        if responses is None:
            return
        if any(response.interaction_id != interaction_id for response in responses):
            raise ValueError("all responses must belong to the interaction")

    def _event_record(self, event: HitlLifecycleEvent) -> dict[str, str]:
        """Pre-encode immutable event evidence for a transition script batch."""
        payload = event.model_dump(mode="json")
        digest_payload = dict(payload)
        digest_payload.pop("sequence", None)
        digest = hashlib.sha256(
            json.dumps(digest_payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).hexdigest()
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
        event_prefix, event_suffix = self._split_at(
            json.dumps(template, ensure_ascii=False, separators=(",", ":"), sort_keys=True), placeholder
        )
        envelope_prefix, envelope_suffix = self._split_at(encoded_envelope, placeholder)
        owns_delivery = bool(event.delivery_id) and event.event_name.startswith("hitl.dispatch.")
        return {
            "delivery_index_key": self._delivery_index_key(event.interaction_id) if owns_delivery else "",
            "delivery_key": f"hitl:audit:delivery:{event.delivery_id}" if owns_delivery else "",
            "delivery_mapping": self._delivery_mapping(event) if owns_delivery else "",
            "digest": digest,
            "envelope_prefix": envelope_prefix,
            "envelope_suffix": envelope_suffix,
            "event_key": f"hitl:audit:event:{event.event_id}",
            "event_prefix": event_prefix,
            "event_suffix": event_suffix,
            "sequence_key": f"hitl:audit:sequence:i:{event.interaction_id}",
            "submitted_sequence": str(event.sequence),
        }

    @staticmethod
    def _raise_transition_status(status: str, message: str) -> None:
        """Map script status values to the public transition failure contract."""
        if status == "transition_conflict":
            raise HitlTransitionConflict(message)
        if status in {"event_conflict", "delivery_conflict", "input_conflict"}:
            raise ValueError(message)
        if status not in {"committed", "existing"}:
            raise HitlAuditUnavailable(message)

    @staticmethod
    def _split_at(encoded: str, placeholder: str) -> tuple[str, str]:
        """Split pre-encoded JSON around the single quoted sequence placeholder."""
        parts = encoded.split(json.dumps(placeholder))
        if len(parts) != 2:
            raise HitlAuditUnavailable("pre-encoded HITL evidence has no unique sequence slot")
        return parts[0], parts[1]

    @staticmethod
    def _delivery_index_key(interaction_id: str | None) -> str:
        """Return the key listing one interaction's delivery attempts."""
        return f"hitl:audit:deliveries:{interaction_id}"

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
