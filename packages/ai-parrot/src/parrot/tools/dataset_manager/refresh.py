"""Strict dataset refresh contracts for FEAT-1027 (spec §2/§3, module M1).

This module owns the model block of the dataset background-refresh feature:
the manual/interval policy, the trusted fixed recipe, the Python-only
registration config, the safe consumer-facing status and the typed error.
It is a core-only module: it must never import ``DatasetManager``,
``DatasetEntry`` or any server package at runtime (later service code in
this same file imports them under ``TYPE_CHECKING`` only).

Stable error codes recorded here (spec §2, no new public enum):
``refresh_not_configured``, ``refresh_unsupported_source``,
``refresh_scope_required``, ``refresh_recipe_mismatch``,
``refresh_config_conflict``, ``refresh_unavailable``, ``refresh_timeout``,
``refresh_fetch_failed``, ``refresh_invalid_result``,
``refresh_schema_changed``, ``refresh_transform_failed``,
``refresh_unserializable``, ``refresh_in_progress`` and
``refresh_superseded``.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import multiprocessing
import uuid
import weakref
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextvars import Context
from datetime import datetime, timezone
from io import BytesIO
from typing import Any, Literal, Self, TYPE_CHECKING

import pandas as pd
from pandas.api.types import infer_dtype
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
import redis.asyncio as aioredis

from parrot.tools.dataset_manager.computed import (
    _builtin_concatenate,
    _builtin_math_operation,
    get_computed_function,
)
from parrot.tools.dataset_manager.sources.authorizing import AuthorizingDataSource
from parrot.tools.dataset_manager.sources.query_slug import QuerySlugSource
from parrot.tools.dataset_manager.sources.sql import SQLQuerySource
from parrot.tools.dataset_manager.sources.table import TableSource

if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetEntry, DatasetManager

# Stable §2 error codes carried by ``DatasetRefreshError.code``. Recorded as
# data, not as a new public enum or API.
REFRESH_ERROR_CODES: frozenset[str] = frozenset(
    {
        "refresh_not_configured",
        "refresh_unsupported_source",
        "refresh_scope_required",
        "refresh_recipe_mismatch",
        "refresh_config_conflict",
        "refresh_unavailable",
        "refresh_timeout",
        "refresh_fetch_failed",
        "refresh_invalid_result",
        "refresh_schema_changed",
        "refresh_transform_failed",
        "refresh_unserializable",
        "refresh_in_progress",
        "refresh_superseded",
    }
)

#: Minimum allowed interval between two automatic attempts (spec §2).
MIN_INTERVAL_SECONDS: int = 30
#: Inclusive bounds for a single refresh attempt timeout (spec §2).
MIN_TIMEOUT_SECONDS: int = 1
MAX_TIMEOUT_SECONDS: int = 300

#: Condition keys reserved for execution control or credentials; a trusted
#: recipe must never carry them (spec §2, AC9).
RESERVED_CONDITION_KEYS: frozenset[str] = frozenset(
    {
        "force_refresh",
        "refresh",
        "dsn",
        "credentials",
        "password",
        "api_key",
        "access_token",
    }
)


def _reject_bool(value: object, field_name: str) -> None:
    """Reject booleans where a numeric setting is required (spec §2).

    Args:
        value: The raw value supplied for a numeric field.
        field_name: Public field name used in the error message.

    Raises:
        ValueError: Always, when ``value`` is a ``bool``.
    """
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, not a boolean")


class DatasetRefreshPolicy(BaseModel):
    """Strict manual/interval refresh policy; numeric booleans are invalid.

    Bounds (spec §2): interval mode requires ``interval_seconds`` of at
    least 30 and at least the timeout; ``timeout_seconds`` is 1-300;
    ``max_stale_seconds`` is positive and, in interval mode, at least
    ``interval_seconds + timeout_seconds``. Manual mode forbids an
    interval. Extra fields are rejected.
    """

    model_config = ConfigDict(extra="forbid")

    mode: Literal["manual", "interval"] = "manual"
    interval_seconds: int | None = None
    max_stale_seconds: int = 900
    timeout_seconds: int = 60
    on_error: Literal["keep_last_good"] = "keep_last_good"

    @field_validator("interval_seconds", "max_stale_seconds", "timeout_seconds", mode="before")
    @classmethod
    def _reject_boolean_numbers(cls, value: object, info) -> object:
        """Reject booleans before any numeric coercion can accept them."""
        _reject_bool(value, info.field_name)
        return value

    @field_validator("interval_seconds")
    @classmethod
    def _validate_interval(cls, value: int | None) -> int | None:
        """Enforce the minimum interval when one is configured."""
        if value is not None and value < MIN_INTERVAL_SECONDS:
            raise ValueError(f"interval_seconds must be at least {MIN_INTERVAL_SECONDS} seconds")
        return value

    @field_validator("timeout_seconds")
    @classmethod
    def _validate_timeout(cls, value: int) -> int:
        """Enforce the inclusive 1-300 second timeout bound."""
        if not MIN_TIMEOUT_SECONDS <= value <= MAX_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds must be between {MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS} seconds")
        return value

    @field_validator("max_stale_seconds")
    @classmethod
    def _validate_max_stale(cls, value: int) -> int:
        """Enforce a positive max-stale horizon."""
        if value <= 0:
            raise ValueError("max_stale_seconds must be positive")
        return value

    @model_validator(mode="after")
    def _validate_mode_consistency(self) -> Self:
        """Enforce manual/interval field compatibility and cross-field bounds."""
        if self.mode == "interval":
            if self.interval_seconds is None:
                raise ValueError("interval_seconds is required in interval mode")
            if self.interval_seconds < self.timeout_seconds:
                raise ValueError("interval_seconds must be at least timeout_seconds")
            if self.max_stale_seconds < self.interval_seconds + self.timeout_seconds:
                raise ValueError("max_stale_seconds must be at least interval_seconds + timeout_seconds")
        elif self.interval_seconds is not None:
            raise ValueError("interval_seconds is only allowed in interval mode")
        return self


class DatasetRefreshRecipe(BaseModel):
    """Trusted fixed query without execution overrides or embedded credentials.

    ``scope_id`` and ``source_revision`` are trusted, non-empty identities;
    ``conditions`` must be JSON values and must not use reserved
    execution/credential keys (spec §2, AC2, AC9).
    """

    model_config = ConfigDict(extra="forbid")

    scope_id: str
    source_revision: str
    sql: str | None = None
    conditions: dict[str, JsonValue] = Field(default_factory=dict)

    @field_validator("scope_id", "source_revision")
    @classmethod
    def _validate_identity(cls, value: str, info) -> str:
        """Reject empty or whitespace-only trusted identities."""
        if not value.strip():
            raise ValueError(f"{info.field_name} must be a non-empty string")
        return value

    @field_validator("conditions")
    @classmethod
    def _validate_conditions(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Reject reserved execution/credential keys in recipe conditions."""
        reserved = sorted(key for key in value if key in RESERVED_CONDITION_KEYS)
        if reserved:
            raise ValueError(f"conditions must not contain reserved keys: {', '.join(reserved)}")
        return value


class DatasetRefreshConfig(BaseModel):
    """Python-only refresh registration passed to ``service.bind``."""

    model_config = ConfigDict(extra="forbid")

    recipe: DatasetRefreshRecipe
    policy: DatasetRefreshPolicy = Field(default_factory=DatasetRefreshPolicy)


class DatasetRefreshStatus(BaseModel):
    """Safe refresh metadata for the exact version the consumer sees.

    Contains no recipe SQL/conditions, connection strings, credential
    values or runtime binding objects (spec §2/§3).
    """

    model_config = ConfigDict(extra="forbid")

    policy: DatasetRefreshPolicy
    version: str | None = None
    latest_version: str | None = None
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    next_attempt_at: datetime | None = None
    age_seconds: float | None = None
    freshness: Literal["unloaded", "fresh", "stale", "expired"] = "unloaded"
    activity: Literal["idle", "running", "error"] = "idle"
    error_code: str | None = None
    last_error: str | None = None


class DatasetRefreshError(RuntimeError):
    """Typed refresh failure carrying a stable §2 code and sanitized text."""

    code: str

    def __init__(self, code: str, message: str) -> None:
        """Construct an error without exposing source exceptions or secrets.

        Args:
            code: One of the stable §2 codes (see ``REFRESH_ERROR_CODES``).
            message: Sanitized, credential-free text safe for metadata/logs.
        """
        self.code = code
        super().__init__(message)

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle with both constructor arguments so worker errors cross the process boundary."""
        return (type(self), (self.code, str(self)))


class _CandidateInput(BaseModel):
    """Serializable worker inputs without clients or authorization contexts."""

    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    frame: pd.DataFrame
    previous_frame: pd.DataFrame | None
    previous_families: dict[str, str]
    computed_columns: list[dict[str, Any]]


class _PreparedCandidate(BaseModel):
    """Verified payload and schema metadata for a single publication."""

    model_config = ConfigDict(extra="forbid")

    payload: bytes
    columns: list[str]
    families: dict[str, str]
    column_types: dict[str, str]
    dtypes: dict[str, str]


def _column_family(series: pd.Series) -> str:
    """Return the stable schema family for the non-null values in a series."""
    non_null = series[series.notna()]
    if non_null.empty:
        return "unknown"

    inferred = infer_dtype(non_null, skipna=True)
    if inferred in {"integer", "floating", "mixed-integer-float"}:
        return "number"
    if inferred not in {"datetime", "datetime64"}:
        return inferred

    awareness: set[bool] = set()
    for value in non_null:
        tzinfo = getattr(value, "tzinfo", None)
        try:
            aware = tzinfo is not None and value.utcoffset() is not None
        except (AttributeError, TypeError, ValueError):
            aware = False
        awareness.add(aware)
    if len(awareness) != 1:
        return "mixed"
    return "datetime-aware" if awareness.pop() else "datetime-naive"


def _resolved_families(
    frame: pd.DataFrame,
    previous_frame: pd.DataFrame | None,
    previous_families: dict[str, str],
) -> dict[str, str]:
    """Validate ordered schema compatibility and retain resolved families."""
    columns = list(frame.columns)
    if previous_frame is not None and len(previous_frame.columns) > 0:
        if columns != list(previous_frame.columns):
            raise DatasetRefreshError("refresh_schema_changed", "dataset columns changed")

    families: dict[str, str] = {}
    for column in columns:
        current = _column_family(frame[column])
        previous = previous_families.get(column, "unknown")
        if previous == "unknown" and previous_frame is not None and column in previous_frame:
            previous = _column_family(previous_frame[column])
        if current != "unknown" and previous != "unknown" and current != previous:
            raise DatasetRefreshError("refresh_schema_changed", "dataset column family changed")
        families[column] = previous if current == "unknown" else current
    return families


def _apply_computed_columns(frame: pd.DataFrame, definitions: list[dict[str, Any]]) -> pd.DataFrame:
    """Apply only intact deterministic built-ins, propagating every failure."""
    result = frame
    expected_functions = {
        "math_operation": _builtin_math_operation,
        "concatenate": _builtin_concatenate,
    }
    for definition in definitions:
        try:
            function_name = definition["func"]
            expected = expected_functions.get(function_name)
            function = get_computed_function(function_name)
            if expected is None or function is not expected:
                raise ValueError("computed function is not an intact supported built-in")
            result = function(
                result,
                definition["name"],
                definition["columns"],
                **definition.get("kwargs", {}),
            )
            if not isinstance(result, pd.DataFrame):
                raise TypeError("computed function did not return a DataFrame")
        except Exception as exc:
            raise DatasetRefreshError("refresh_transform_failed", "dataset transformation failed") from exc
    return result


def _is_forbidden_container(value: Any) -> bool:
    """Return whether a cell contains a container forbidden by the v1 shortcut."""
    if isinstance(value, (dict, list, tuple, set, pd.api.extensions.ExtensionArray)):
        return True
    value_type = type(value)
    return (value_type.__module__, value_type.__name__) in {
        ("array", "array"),
        ("numpy", "ndarray"),
    }


def _reject_container_cells(frame: pd.DataFrame) -> None:
    """Reject non-scalar cells before Arrow can normalize them silently."""
    # shortcut: v1 requires JSON and array values to be cast to scalar text by the query.
    for column in frame.columns:
        if any(_is_forbidden_container(value) for value in frame[column]):
            raise DatasetRefreshError("refresh_unserializable", "dataset contains unsupported container values")


def _values_equal(left: Any, right: Any) -> bool:
    """Compare two non-null scalar values without lossy numeric coercion."""
    try:
        equal = left == right
        if isinstance(equal, bool):
            return equal
        if type(equal).__module__ == "numpy":
            return bool(equal)
        return False
    except (TypeError, ValueError):
        return False


def _verify_round_trip(candidate: pd.DataFrame, read_back: pd.DataFrame) -> None:
    """Require equal indexed values, nulls and type families after Parquet."""
    if list(candidate.columns) != list(read_back.columns) or not candidate.index.equals(read_back.index):
        raise DatasetRefreshError("refresh_unserializable", "dataset structure changed during serialization")
    if len(candidate) != len(read_back):
        raise DatasetRefreshError("refresh_unserializable", "dataset row count changed during serialization")

    for column in candidate.columns:
        before = candidate[column]
        after = read_back[column]
        if before.isna().tolist() != after.isna().tolist():
            raise DatasetRefreshError("refresh_unserializable", "dataset nulls changed during serialization")
        if _column_family(before) != _column_family(after):
            raise DatasetRefreshError("refresh_unserializable", "dataset type family changed during serialization")
        for left, right, is_null in zip(before, after, before.isna(), strict=True):
            if not is_null and not _values_equal(left, right):
                raise DatasetRefreshError("refresh_unserializable", "dataset values changed during serialization")


def _categorize_columns(frame: pd.DataFrame) -> dict[str, str]:
    """Build DatasetManager-compatible semantic types from the read-back frame."""
    column_types: dict[str, str] = {}
    for column in frame.columns:
        series = frame[column]
        if pd.api.types.is_bool_dtype(series):
            column_types[column] = "boolean"
        elif pd.api.types.is_numeric_dtype(series):
            column_types[column] = "integer" if pd.api.types.is_integer_dtype(series) else "float"
        elif pd.api.types.is_datetime64_any_dtype(series):
            column_types[column] = "datetime"
        elif isinstance(series.dtype, pd.CategoricalDtype):
            column_types[column] = "categorical"
        else:
            try:
                unique_count = series.nunique()
                unique_ratio = unique_count / len(frame) if len(frame) > 0 else 0
                column_types[column] = "categorical_text" if unique_ratio < 0.1 and unique_count < 50 else "text"
            except TypeError:
                column_types[column] = "text"
    return column_types


def _prepare_candidate(candidate: _CandidateInput) -> _PreparedCandidate:
    """Transform, validate and round-trip one isolated candidate in a spawned worker."""
    frame = candidate.frame.copy(deep=True)
    frame = _apply_computed_columns(frame, candidate.computed_columns)

    if len(frame.columns) == 0 and candidate.previous_frame is not None:
        frame = candidate.previous_frame.iloc[0:0].copy(deep=True)

    families = _resolved_families(frame, candidate.previous_frame, candidate.previous_families)
    _reject_container_cells(frame)

    try:
        buffer = BytesIO()
        frame.to_parquet(buffer, index=True)
        payload = buffer.getvalue()
        read_back = pd.read_parquet(BytesIO(payload))
        _verify_round_trip(frame, read_back)
    except DatasetRefreshError:
        raise
    except Exception as exc:
        raise DatasetRefreshError("refresh_unserializable", "dataset could not be serialized losslessly") from exc

    read_back_families = _resolved_families(read_back, candidate.previous_frame, families)
    return _PreparedCandidate(
        payload=payload,
        columns=list(read_back.columns),
        families=read_back_families,
        column_types=_categorize_columns(read_back),
        dtypes={column: str(dtype) for column, dtype in read_back.dtypes.items()},
    )


_REGISTER_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
local payload = KEYS[3]
local descriptor = ARGV[1]
local generation = ARGV[2]
local policy = ARGV[3]
local mode = ARGV[4]
local interval = ARGV[5]
local due = ARGV[6]

if redis.call('EXISTS', control) == 0 or redis.call('HGET', control, 'retired') == '1' then
    local old_attempt_token = redis.call('HGET', control, 'attempt_token')
    if old_attempt_token and old_attempt_token ~= '' and redis.call('GET', lease) == old_attempt_token then
        redis.call('DEL', lease)
    end
    redis.call('DEL', payload)
    redis.call('HSET', control,
        'descriptor_hash', descriptor,
        'generation', generation,
        'config_revision', '1',
        'sequence', '0',
        'policy', policy,
        'mode', mode,
        'interval_seconds', interval,
        'due_at', due,
        'last_attempt_at', '',
        'last_success_at', '',
        'attempt_token', '',
        'activity', 'idle',
        'error_code', '',
        'last_error', '',
        'current_version', '',
        'snapshot_meta', '',
        'retired', '0')
elseif redis.call('HGET', control, 'descriptor_hash') ~= descriptor then
    return {'__conflict__'}
end
return redis.call('HGETALL', control)
"""

_SET_POLICY_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
if redis.call('EXISTS', control) == 0 or redis.call('HGET', control, 'retired') == '1' then
    return {'__missing__'}
end
if redis.call('HGET', control, 'generation') ~= ARGV[1] then
    return {'__superseded__'}
end
local attempt_token = redis.call('HGET', control, 'attempt_token')
if attempt_token ~= '' and redis.call('GET', lease) == attempt_token then
    redis.call('DEL', lease)
end
redis.call('HINCRBY', control, 'config_revision', 1)
redis.call('HSET', control,
    'policy', ARGV[2],
    'mode', ARGV[3],
    'interval_seconds', ARGV[4],
    'due_at', ARGV[5],
    'attempt_token', '',
    'activity', 'idle')
return redis.call('HGETALL', control)
"""

_CLAIM_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
if redis.call('EXISTS', control) == 0 or redis.call('HGET', control, 'retired') == '1' then
    return {'missing'}
end
if redis.call('HGET', control, 'generation') ~= ARGV[1] then
    return {'superseded'}
end
local mode = redis.call('HGET', control, 'mode')
local due = redis.call('HGET', control, 'due_at')
if ARGV[5] == '1' then
    if mode ~= 'interval' or due == '' or tonumber(due) > tonumber(ARGV[3]) then
        return {'not_due'}
    end
end
if not redis.call('SET', lease, ARGV[2], 'NX', 'PX', ARGV[4]) then
    return {'busy'}
end
if mode == 'interval' then
    local interval = tonumber(redis.call('HGET', control, 'interval_seconds'))
    redis.call('HSET', control, 'due_at', tostring(tonumber(ARGV[3]) + interval))
end
redis.call('HSET', control,
    'last_attempt_at', ARGV[3],
    'attempt_token', ARGV[2],
    'activity', 'running',
    'error_code', '',
    'last_error', '')
return {
    'claimed',
    redis.call('HGET', control, 'generation'),
    redis.call('HGET', control, 'config_revision'),
    redis.call('HGET', control, 'sequence'),
    redis.call('HGET', control, 'policy')
}
"""

_PUBLISH_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
local payload = KEYS[3]
if redis.call('EXISTS', control) == 0 or redis.call('HGET', control, 'retired') == '1' then
    return {'missing'}
end
if redis.call('GET', lease) ~= ARGV[1] then
    return {'lost'}
end
if redis.call('HGET', control, 'generation') ~= ARGV[2]
    or redis.call('HGET', control, 'config_revision') ~= ARGV[3]
    or redis.call('HGET', control, 'sequence') ~= ARGV[4]
    or redis.call('HGET', control, 'attempt_token') ~= ARGV[1] then
    return {'superseded'}
end
local sequence = tonumber(ARGV[4]) + 1
local version = ARGV[2] .. ':' .. tostring(sequence)
redis.call('SET', payload, ARGV[5])
redis.call('HSET', control,
    'sequence', tostring(sequence),
    'current_version', version,
    'snapshot_meta', ARGV[6],
    'last_success_at', ARGV[7],
    'attempt_token', '',
    'activity', 'idle',
    'error_code', '',
    'last_error', '')
redis.call('DEL', lease)
return {'published', version}
"""

_RELEASE_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
if redis.call('GET', lease) ~= ARGV[1] then
    return 0
end
if redis.call('EXISTS', control) == 0
    or redis.call('HGET', control, 'retired') == '1'
    or redis.call('HGET', control, 'generation') ~= ARGV[2]
    or redis.call('HGET', control, 'config_revision') ~= ARGV[3]
    or redis.call('HGET', control, 'attempt_token') ~= ARGV[1] then
    return 0
end
redis.call('DEL', lease)
if redis.call('HGET', control, 'activity') == 'running' then
    redis.call('HSET', control, 'activity', 'idle', 'attempt_token', '')
end
return 1
"""

_RETIRE_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
local payload = KEYS[3]
if redis.call('EXISTS', control) == 0 or redis.call('HGET', control, 'retired') == '1' then
    return 0
end
if redis.call('HGET', control, 'generation') ~= ARGV[1] then
    return 0
end
local attempt_token = redis.call('HGET', control, 'attempt_token')
if attempt_token ~= '' and redis.call('GET', lease) == attempt_token then
    redis.call('DEL', lease)
end
redis.call('HINCRBY', control, 'config_revision', 1)
redis.call('HSET', control,
    'retired', '1',
    'attempt_token', '',
    'activity', 'idle',
    'due_at', '',
    'current_version', '',
    'snapshot_meta', '')
redis.call('DEL', payload)
return 1
"""

_FAIL_SCRIPT = """
local control = KEYS[1]
local lease = KEYS[2]
if redis.call('GET', lease) ~= ARGV[1] then
    return 0
end
if redis.call('EXISTS', control) == 0
    or redis.call('HGET', control, 'retired') == '1'
    or redis.call('HGET', control, 'generation') ~= ARGV[2]
    or redis.call('HGET', control, 'config_revision') ~= ARGV[3]
    or redis.call('HGET', control, 'attempt_token') ~= ARGV[1] then
    return 0
end
redis.call('DEL', lease)
redis.call('HSET', control,
    'attempt_token', '',
    'activity', 'error',
    'error_code', ARGV[4],
    'last_error', ARGV[5])
return 1
"""

_CONTROL_SCRIPT = """
return redis.call('HGETALL', KEYS[1])
"""

# Atomic control + payload read: the payload is returned only when it differs from the version the
# caller already holds, so a reader can never combine one version's frame with another's metadata.
_READ_SCRIPT = """
local control = KEYS[1]
local payload = KEYS[2]
if redis.call('EXISTS', control) == 0 then
    return {'missing'}
end
local fields = redis.call('HGETALL', control)
local version = redis.call('HGET', control, 'current_version')
if version and version ~= '' and version ~= ARGV[1] then
    local data = redis.call('GET', payload)
    if data then
        table.insert(fields, '__payload__')
        table.insert(fields, data)
    end
end
return fields
"""

#: Seconds ``close`` waits for in-flight CPU work before leaving it to exit on its own.
_CLOSE_DRAIN_SECONDS: float = 10.0


def _spawn_executor() -> ProcessPoolExecutor:
    """Create the single spawned CPU worker; a forked child would inherit threads, sockets and locks."""
    # shortcut: one CPU worker process per service, so candidates are prepared one at a time.
    return ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))


def _decode_snapshot(payload: bytes) -> pd.DataFrame:
    """Decode one published payload; runs in a thread because Arrow releases the GIL."""
    return pd.read_parquet(BytesIO(payload))


def _version_order(version: str) -> tuple[str, int]:
    """Split an opaque ``generation:sequence`` version into comparable parts."""
    generation, _, sequence = version.rpartition(":")
    return generation, int(sequence)


class _Snapshot:
    """The newest complete decoded version this process holds for one identity."""

    def __init__(
        self,
        *,
        identity: str,
        version: str,
        frame: pd.DataFrame,
        families: dict[str, str],
        column_types: dict[str, str],
        dtypes: dict[str, str],
        last_success_at: datetime | None,
    ) -> None:
        self.identity = identity
        self.version = version
        self.frame = frame
        self.families = families
        self.column_types = column_types
        self.dtypes = dtypes
        self.last_success_at = last_success_at


def _text(value: Any) -> str:
    """Normalize a Redis scalar from a binary client."""
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _hash_result(values: list[Any]) -> dict[str, str]:
    """Convert a flat Redis ``HGETALL`` result into text fields."""
    if len(values) % 2:
        raise DatasetRefreshError("refresh_unavailable", "refresh control record is invalid")
    return {_text(values[index]): _text(values[index + 1]) for index in range(0, len(values), 2)}


def _timestamp(value: str | None) -> datetime | None:
    """Convert a stored UTC timestamp to an aware datetime."""
    if not value:
        return None
    return datetime.fromtimestamp(float(value), timezone.utc)


class _RefreshClaim:
    """Unique lease plus the fences observed when it was acquired."""

    def __init__(
        self,
        *,
        identity: str,
        token: str,
        generation: str,
        config_revision: int,
        sequence: int,
        policy: DatasetRefreshPolicy,
    ) -> None:
        self.identity = identity
        self.token = token
        self.generation = generation
        self.config_revision = config_revision
        self.sequence = sequence
        self.policy = policy


class _RefreshBinding:
    """Private attachment shared by an entry and its owning service."""

    def __init__(
        self,
        *,
        service: DatasetRefreshService,
        identity: str,
        owner: DatasetManager,
        entry: DatasetEntry,
        config: DatasetRefreshConfig,
        descriptor_hash: str,
        generation: str,
        config_revision: int,
    ) -> None:
        self.service = service
        self.identity = identity
        self.owner_ref: weakref.ReferenceType[DatasetManager] = weakref.ref(owner)
        self.entry_ref: weakref.ReferenceType[DatasetEntry] = weakref.ref(entry)
        self.config = config
        self.descriptor_hash = descriptor_hash
        self.generation = generation
        self.config_revision = config_revision

    @property
    def owner(self) -> DatasetManager | None:
        """Return the live owner manager, if it still exists."""
        return self.owner_ref()

    @property
    def entry(self) -> DatasetEntry | None:
        """Return the exact registered entry, if it still exists."""
        return self.entry_ref()


class DatasetRefreshService:
    """Application-owned refresh service with fenced version publication."""

    def __init__(self, redis: aioredis.Redis, *, namespace: str, max_concurrency: int = 4) -> None:
        """Borrow binary Redis; validate limits and allocate no background work."""
        if not isinstance(namespace, str) or not namespace.strip():
            raise ValueError("namespace must be a non-empty string")
        if isinstance(max_concurrency, bool) or not isinstance(max_concurrency, int) or max_concurrency <= 0:
            raise ValueError("max_concurrency must be a positive integer")
        connection_pool = getattr(redis, "connection_pool", None)
        connection_kwargs = getattr(connection_pool, "connection_kwargs", {})
        if connection_kwargs.get("decode_responses"):
            raise ValueError("DatasetRefreshService requires a binary Redis client")

        self.logger = logging.getLogger(__name__)
        self._redis = redis
        self._namespace = namespace.strip()
        self._max_concurrency = max_concurrency
        self._bindings: dict[str, _RefreshBinding] = {}
        self._clock = lambda: datetime.now(timezone.utc)
        # Execution state; nothing below starts a task or process before the first attempt.
        self._closed = False
        self._close_lock = asyncio.Lock()
        self._active: dict[str, asyncio.Task[Any]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._claims: dict[str, _RefreshClaim] = {}
        self._snapshots: dict[str, _Snapshot] = {}
        self._decodes: dict[tuple[str, str], asyncio.Future[_Snapshot]] = {}
        self._seen: weakref.WeakKeyDictionary[Any, dict[str, str]] = weakref.WeakKeyDictionary()
        self._outages: set[str] = set()
        self._conflicts: dict[str, tuple[str, str]] = {}
        self._states: dict[str, str] = {}
        self._executor: ProcessPoolExecutor | None = None
        self._executor_factory = _spawn_executor
        self._max_cpu_pending = max_concurrency
        self._cpu_pending = 0
        self._cpu_idle = asyncio.Event()
        self._cpu_idle.set()

    def _now(self) -> datetime:
        """Return an aware UTC time from the injectable private clock."""
        value = self._clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _keys(identity: str) -> tuple[str, str, str]:
        """Return colocated control, lease and payload keys for an opaque identity."""
        prefix = f"dataset-refresh:v1:{{{identity}}}"
        return f"{prefix}:control", f"{prefix}:lease", f"{prefix}:payload"

    @staticmethod
    def _computed_definitions(entry: DatasetEntry) -> list[dict[str, Any]]:
        """Validate and serialize deterministic computed-column definitions."""
        expected = {
            "math_operation": _builtin_math_operation,
            "concatenate": _builtin_concatenate,
        }
        definitions: list[dict[str, Any]] = []
        for value in entry._computed_columns:
            if hasattr(value, "model_dump"):
                definition = value.model_dump(mode="json")
            elif isinstance(value, dict):
                definition = dict(value)
            else:
                raise DatasetRefreshError("refresh_config_conflict", "refresh computed-column definition is invalid")
            function_name = definition.get("func")
            if function_name not in expected or get_computed_function(function_name) is not expected[function_name]:
                # shortcut: v1 accepts only the two intact deterministic built-ins.
                raise DatasetRefreshError("refresh_config_conflict", "refresh computed function is not supported")
            try:
                json.dumps(definition, sort_keys=True, separators=(",", ":"))
            except (TypeError, ValueError) as exc:
                raise DatasetRefreshError(
                    "refresh_config_conflict", "refresh computed-column definition is not deterministic"
                ) from exc
            definitions.append(definition)
        return definitions

    @staticmethod
    def _validate_source(manager: DatasetManager, entry: DatasetEntry, config: DatasetRefreshConfig) -> dict[str, Any]:
        """Validate exact source eligibility and return its safe identity descriptor."""
        if any(
            value is not None
            for value in (
                getattr(manager, "_policy_guard", None),
                getattr(manager, "_dataplane_guard", None),
                getattr(manager, "data_catalog", None),
            )
        ):
            raise DatasetRefreshError(
                "refresh_unsupported_source", "request-dependent dataset guards cannot be refreshed"
            )

        source = entry.source
        if isinstance(source, AuthorizingDataSource) or type(source) not in {
            SQLQuerySource,
            TableSource,
            QuerySlugSource,
        }:
            raise DatasetRefreshError(
                "refresh_unsupported_source",
                "refresh requires a lazy add_sql_source, add_table_source or add_query entry",
            )
        if getattr(source, "catalog_confined", False):
            raise DatasetRefreshError(
                "refresh_unsupported_source", "catalog-confined sources cannot produce shared refresh snapshots"
            )
        if entry._df is not None:
            raise DatasetRefreshError("refresh_config_conflict", "refresh requires an unloaded lazy dataset")

        recipe = config.recipe
        permanent_filter = dict(getattr(source, "_permanent_filter", {}) or {})
        reserved_filters = sorted(key for key in permanent_filter if key in RESERVED_CONDITION_KEYS)
        if reserved_filters:
            raise DatasetRefreshError(
                "refresh_config_conflict", "refresh source filter contains reserved execution keys"
            )
        try:
            json.dumps(permanent_filter, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise DatasetRefreshError(
                "refresh_config_conflict", "refresh source filters are not deterministic"
            ) from exc

        source_descriptor: dict[str, Any] = {
            "class": f"{type(source).__module__}.{type(source).__qualname__}",
            "permanent_filter": permanent_filter,
        }
        if type(source) is SQLQuerySource:
            if recipe.sql is not None:
                raise DatasetRefreshError(
                    "refresh_config_conflict", "SQL source refresh uses its registered template, not recipe.sql"
                )
            try:
                required = set(source._extract_params())
            except ValueError as exc:
                raise DatasetRefreshError("refresh_config_conflict", "SQL source template is invalid") from exc
            missing = sorted(required - set(recipe.conditions))
            if missing:
                raise DatasetRefreshError(
                    "refresh_config_conflict", "refresh recipe does not provide every SQL template parameter"
                )
            try:
                escaped = {key: source._escape_value(recipe.conditions[key]) for key in required}
                source.sql.format(**escaped)
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise DatasetRefreshError(
                    "refresh_config_conflict", "refresh SQL template parameters are invalid"
                ) from exc
            source_descriptor.update(driver=source.driver, sql=source.sql)
        elif type(source) is TableSource:
            if not recipe.sql or not recipe.sql.strip():
                raise DatasetRefreshError("refresh_config_conflict", "table refresh requires fixed recipe SQL")
            if recipe.conditions:
                raise DatasetRefreshError("refresh_config_conflict", "table refresh does not accept conditions")
            lowered_sql = recipe.sql.casefold()
            if source.table.casefold() not in lowered_sql and source.short_table_name.casefold() not in lowered_sql:
                raise DatasetRefreshError("refresh_config_conflict", "table refresh SQL does not reference its source")
            try:
                source._validate_column_access(recipe.sql)
            except ValueError as exc:
                raise DatasetRefreshError(
                    "refresh_config_conflict", "table refresh SQL violates source columns"
                ) from exc
            source_descriptor.update(
                driver=source.driver,
                table=source.table,
                allowed_columns=source.allowed_columns,
            )
        else:
            if recipe.sql is not None:
                raise DatasetRefreshError("refresh_config_conflict", "query refresh does not accept recipe SQL")
            if source.is_multiquery:
                raise DatasetRefreshError("refresh_unsupported_source", "multi-query sources cannot be refreshed")
            if source._principal is not None or source._definition is not None or source.require_filterable:
                raise DatasetRefreshError(
                    "refresh_unsupported_source", "request-dependent query sources cannot be refreshed"
                )
            conflicts = {
                key
                for key in recipe.conditions.keys() & permanent_filter.keys()
                if recipe.conditions[key] != permanent_filter[key]
            }
            if conflicts:
                raise DatasetRefreshError("refresh_config_conflict", "refresh conditions conflict with source filters")
            source_descriptor.update(slug=source.slug, tenant=source.tenant)
        return source_descriptor

    def _descriptor(
        self,
        manager: DatasetManager,
        entry: DatasetEntry,
        name: str,
        config: DatasetRefreshConfig,
    ) -> tuple[str, str]:
        """Hash every trusted identity input without exposing recipe material in keys."""
        source_descriptor = self._validate_source(manager, entry, config)
        descriptor = {
            "namespace": self._namespace,
            "name": name,
            "source": source_descriptor,
            "recipe": config.recipe.model_dump(mode="json"),
            "computed_columns": self._computed_definitions(entry),
        }
        try:
            serialized = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise DatasetRefreshError("refresh_config_conflict", "refresh identity is not deterministic") from exc
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        return digest, digest

    async def _eval(self, script: str, keys: tuple[str, ...], *arguments: Any) -> Any:
        """Run one atomic Redis script and redact all backend failures."""
        try:
            return await self._redis.eval(script, len(keys), *keys, *arguments)
        except DatasetRefreshError:
            raise
        except Exception as exc:
            self.logger.warning("Dataset refresh control store is unavailable")
            raise DatasetRefreshError("refresh_unavailable", "dataset refresh store is unavailable") from exc

    async def _register(
        self,
        identity: str,
        descriptor_hash: str,
        config: DatasetRefreshConfig,
    ) -> dict[str, str]:
        """Atomically create or join one durable control record."""
        now = self._now().timestamp()
        due = str(now) if config.policy.mode == "interval" else ""
        interval = str(config.policy.interval_seconds or 0)
        values = await self._eval(
            _REGISTER_SCRIPT,
            self._keys(identity),
            descriptor_hash,
            uuid.uuid4().hex,
            config.policy.model_dump_json(),
            config.policy.mode,
            interval,
            due,
        )
        if values and _text(values[0]) == "__conflict__":
            raise DatasetRefreshError("refresh_config_conflict", "refresh identity conflicts with stored control")
        return _hash_result(values)

    async def bind(self, manager: DatasetManager, name: str, config: DatasetRefreshConfig) -> None:
        """Join/register a trusted lazy source, leaving the entry unchanged on failure."""
        entry = getattr(manager, "_datasets", {}).get(name)
        if entry is None:
            raise DatasetRefreshError("refresh_not_configured", "dataset is not registered")
        identity, descriptor_hash = self._descriptor(manager, entry, name, config)

        attached = getattr(entry, "_refresh_binding", None)
        if attached is not None and (
            not isinstance(attached, _RefreshBinding)
            or attached.service is not self
            or attached.identity != identity
            or attached.owner is not manager
        ):
            raise DatasetRefreshError("refresh_config_conflict", "dataset already has a different refresh binding")

        control = await self._register(identity, descriptor_hash, config)
        try:
            stored_policy = DatasetRefreshPolicy.model_validate_json(control["policy"])
            generation = control["generation"]
            config_revision = int(control["config_revision"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DatasetRefreshError("refresh_unavailable", "refresh control record is invalid") from exc

        stored_config = config.model_copy(update={"policy": stored_policy})
        binding = _RefreshBinding(
            service=self,
            identity=identity,
            owner=manager,
            entry=entry,
            config=stored_config,
            descriptor_hash=descriptor_hash,
            generation=generation,
            config_revision=config_revision,
        )
        self._bindings[identity] = binding
        entry._refresh_binding = binding

    def _owned_binding(self, manager: DatasetManager, name: str) -> _RefreshBinding:
        """Return an exact live owner binding or fail without touching Redis."""
        entry = getattr(manager, "_datasets", {}).get(name)
        attached = getattr(entry, "_refresh_binding", None) if entry is not None else None
        if not isinstance(attached, _RefreshBinding) or attached.service is not self:
            raise DatasetRefreshError("refresh_not_configured", "dataset refresh is not configured")
        registered = self._bindings.get(attached.identity)
        if registered is not attached or attached.owner is not manager or attached.entry is not entry:
            raise DatasetRefreshError("refresh_config_conflict", "only the current refresh owner may change it")
        return attached

    async def unbind(self, manager: DatasetManager, name: str) -> None:
        """Fence owner attempts and retire shared records before detaching locally."""
        binding = self._owned_binding(manager, name)
        retired = await self._eval(
            _RETIRE_SCRIPT,
            self._keys(binding.identity),
            binding.generation,
        )
        if int(retired) != 1:
            raise DatasetRefreshError("refresh_superseded", "refresh binding was replaced or already retired")

        entry = binding.entry
        if entry is not None and getattr(entry, "_refresh_binding", None) is binding:
            delattr(entry, "_refresh_binding")
            entry._frame = None
            entry._frame_types = None
            entry._frame_slots.clear()
        if self._bindings.get(binding.identity) is binding:
            del self._bindings[binding.identity]
        self._snapshots.pop(binding.identity, None)
        self._outages.discard(binding.identity)
        self._conflicts.pop(binding.identity, None)

    async def set_policy(
        self,
        manager: DatasetManager,
        name: str,
        policy: DatasetRefreshPolicy,
    ) -> DatasetRefreshStatus:
        """Atomically revise owner policy and next due time, fencing older work."""
        binding = self._owned_binding(manager, name)
        due = str(self._now().timestamp()) if policy.mode == "interval" else ""
        values = await self._eval(
            _SET_POLICY_SCRIPT,
            self._keys(binding.identity)[:2],
            binding.generation,
            policy.model_dump_json(),
            policy.mode,
            str(policy.interval_seconds or 0),
            due,
        )
        marker = _text(values[0]) if values else "__missing__"
        if marker in {"__missing__", "__superseded__"}:
            raise DatasetRefreshError("refresh_superseded", "refresh binding was replaced or retired")
        control = _hash_result(values)
        binding.config = binding.config.model_copy(update={"policy": policy})
        binding.config_revision = int(control["config_revision"])
        return self._status(control)

    def _status(self, control: dict[str, str]) -> DatasetRefreshStatus:
        """Build safe status from a durable control record."""
        policy = DatasetRefreshPolicy.model_validate_json(control["policy"])
        last_success = _timestamp(control.get("last_success_at"))
        age = None if last_success is None else max(0.0, (self._now() - last_success).total_seconds())
        freshness: Literal["unloaded", "fresh", "stale", "expired"] = "unloaded"
        if age is not None:
            if age > policy.max_stale_seconds:
                freshness = "expired"
            elif policy.mode == "interval" and age > (policy.interval_seconds or 0) + policy.timeout_seconds:
                freshness = "stale"
            else:
                freshness = "fresh"
        current_version = control.get("current_version") or None
        return DatasetRefreshStatus(
            policy=policy,
            version=current_version,
            latest_version=current_version,
            last_attempt_at=_timestamp(control.get("last_attempt_at")),
            last_success_at=last_success,
            next_attempt_at=_timestamp(control.get("due_at")),
            age_seconds=age,
            freshness=freshness,
            activity=control.get("activity", "idle"),
            error_code=control.get("error_code") or None,
            last_error=control.get("last_error") or None,
        )

    async def _claim(self, identity: str, *, automatic: bool = False) -> _RefreshClaim | None:
        """Atomically acquire a unique lease and capture publication fences."""
        binding = self._bindings.get(identity)
        if binding is None:
            raise DatasetRefreshError("refresh_not_configured", "dataset refresh is not configured")
        token = uuid.uuid4().hex
        now = self._now().timestamp()
        ttl_ms = (binding.config.policy.timeout_seconds + 30) * 1000
        result = await self._eval(
            _CLAIM_SCRIPT,
            self._keys(identity)[:2],
            binding.generation,
            token,
            str(now),
            str(ttl_ms),
            "1" if automatic else "0",
        )
        marker = _text(result[0])
        if marker in {"busy", "not_due"}:
            return None
        if marker in {"missing", "superseded"}:
            raise DatasetRefreshError("refresh_superseded", "refresh binding was replaced or retired")
        policy = DatasetRefreshPolicy.model_validate_json(_text(result[4]))
        binding.config = binding.config.model_copy(update={"policy": policy})
        binding.config_revision = int(_text(result[2]))
        return _RefreshClaim(
            identity=identity,
            token=token,
            generation=_text(result[1]),
            config_revision=int(_text(result[2])),
            sequence=int(_text(result[3])),
            policy=policy,
        )

    async def _publish(
        self,
        claim: _RefreshClaim,
        payload: bytes,
        metadata: dict[str, Any],
        *,
        successful_at: datetime | None = None,
    ) -> str:
        """Publish one complete payload only while every claim fence still matches."""
        completed = successful_at or self._now()
        if completed.tzinfo is None:
            completed = completed.replace(tzinfo=timezone.utc)
        try:
            serialized_metadata = json.dumps(metadata, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise DatasetRefreshError("refresh_invalid_result", "refresh metadata is not serializable") from exc
        result = await self._eval(
            _PUBLISH_SCRIPT,
            self._keys(claim.identity),
            claim.token,
            claim.generation,
            str(claim.config_revision),
            str(claim.sequence),
            payload,
            serialized_metadata,
            str(completed.astimezone(timezone.utc).timestamp()),
        )
        if _text(result[0]) != "published":
            raise DatasetRefreshError("refresh_superseded", "refresh attempt no longer owns publication")
        return _text(result[1])

    async def _release(self, claim: _RefreshClaim) -> bool:
        """Release only the exact lease token and matching control revision."""
        result = await self._eval(
            _RELEASE_SCRIPT,
            self._keys(claim.identity)[:2],
            claim.token,
            claim.generation,
            str(claim.config_revision),
        )
        return int(result) == 1

    # ------------------------------------------------------------------
    # Local state, status and binding resolution
    # ------------------------------------------------------------------

    def _log_state(self, key: str, state: str, message: str) -> None:
        """Log only when the state of ``key`` changes, so repeated polls stay quiet."""
        previous = self._states.get(key)
        if previous == state:
            return
        self._states[key] = state
        if state == "ok":
            if previous is not None:
                self.logger.info("Dataset refresh recovered: %s", message)
        else:
            self.logger.warning("Dataset refresh %s: %s", state, message)

    def _set_outage(self, identity: str, unavailable: bool) -> None:
        """Track whether the shared store is reachable for one identity."""
        if unavailable:
            self._outages.add(identity)
            self._log_state(f"store:{identity}", "store-unavailable", "dataset refresh store is unavailable")
        else:
            self._outages.discard(identity)
            self._log_state(f"store:{identity}", "ok", "dataset refresh store is reachable")

    @staticmethod
    def _binding_replaced(binding: _RefreshBinding) -> bool:
        """Return whether the bound entry is no longer the registered one of its owner."""
        owner = binding.owner
        entry = binding.entry
        if owner is None or entry is None:
            return True
        return getattr(owner, "_datasets", {}).get(entry.name) is not entry

    def _fence_replaced(self, binding: _RefreshBinding) -> DatasetRefreshError:
        """Detach a replaced binding locally and return the conflict to raise."""
        if self._bindings.get(binding.identity) is binding:
            del self._bindings[binding.identity]
        error = DatasetRefreshError("refresh_config_conflict", "the bound dataset was replaced or removed")
        self._conflicts[binding.identity] = (error.code, str(error))
        self._log_state(f"conflict:{binding.identity}", error.code, str(error))
        return error

    def _attached_binding(self, manager: DatasetManager, name: str) -> _RefreshBinding:
        """Resolve the live binding of a dataset through any manager holding its entry."""
        entry = getattr(manager, "_datasets", {}).get(name)
        attached = getattr(entry, "_refresh_binding", None) if entry is not None else None
        if not isinstance(attached, _RefreshBinding) or attached.service is not self:
            raise DatasetRefreshError("refresh_not_configured", "dataset refresh is not configured")
        if self._bindings.get(attached.identity) is not attached:
            raise DatasetRefreshError("refresh_config_conflict", "the refresh binding was replaced")
        if self._binding_replaced(attached):
            raise self._fence_replaced(attached)
        return attached

    def _local_control(self, binding: _RefreshBinding) -> dict[str, str]:
        """Build a control view from this process alone, with the true age of its snapshot."""
        return self._local_control_for(binding, self._snapshots.get(binding.identity))

    def _local_control_for(self, binding: _RefreshBinding, snapshot: _Snapshot | None) -> dict[str, str]:
        """Build the process-local control view for one explicit snapshot (or none)."""
        last_success = snapshot.last_success_at if snapshot is not None else None
        return {
            "policy": binding.config.policy.model_dump_json(),
            "current_version": snapshot.version if snapshot is not None else "",
            "last_success_at": "" if last_success is None else str(last_success.timestamp()),
            "activity": "running" if binding.identity in self._active else "idle",
        }

    def local_snapshot_status(self, binding: _RefreshBinding, snapshot: Any) -> DatasetRefreshStatus:
        """Describe one process snapshot (or None) without touching the shared store.

        The version and success time come from the snapshot the caller actually serves, so a
        pinned operation reports its own version's true age; process-local conflict or outage
        state is overlaid without leaking details.

        Args:
            binding: The entry's refresh binding (holds the trusted policy).
            snapshot: The pinned or newest process snapshot, or None when nothing is loaded.

        Returns:
            The safe local status of exactly that snapshot.
        """
        return self._overlay(binding.identity, self._status(self._local_control_for(binding, snapshot)))

    def _overlay(self, identity: str, status: DatasetRefreshStatus) -> DatasetRefreshStatus:
        """Add process-local conflict or outage state to a status without leaking details."""
        local = self._conflicts.get(identity)
        if local is None and identity in self._outages:
            local = ("refresh_unavailable", "dataset refresh store is unavailable")
        if local is None:
            return status
        return status.model_copy(update={"activity": "error", "error_code": local[0], "last_error": local[1]})

    async def _read_control(self, identity: str) -> dict[str, str]:
        """Read one live control record, failing when it is missing or retired."""
        values = await self._eval(_CONTROL_SCRIPT, (self._keys(identity)[0],))
        control = _hash_result(list(values))
        if not control or control.get("retired") == "1":
            raise DatasetRefreshError("refresh_superseded", "refresh binding was replaced or retired")
        return control

    async def _binding_status(self, binding: _RefreshBinding) -> DatasetRefreshStatus:
        """Build the safe status; on a store outage report the local snapshot's true age."""
        try:
            control = await self._read_control(binding.identity)
            self._set_outage(binding.identity, False)
        except DatasetRefreshError as exc:
            if exc.code != "refresh_unavailable":
                raise
            self._set_outage(binding.identity, True)
            control = self._local_control(binding)
        return self._overlay(binding.identity, self._status(control))

    async def binding_status(self, binding: _RefreshBinding) -> DatasetRefreshStatus:
        """Read the shared control record of one binding as a safe status.

        This is the public remote-read counterpart of :meth:`local_snapshot_status`; on a store
        outage it reports the local snapshot's true age, exactly like the private path.

        Args:
            binding: The entry's refresh binding.

        Returns:
            The status described by the shared control record (or the local fallback on outage).
        """
        return await self._binding_status(binding)

    async def _status_or_none(self, binding: _RefreshBinding) -> DatasetRefreshStatus | None:
        """Best-effort status for an error report; never masks the original error."""
        try:
            return await self._binding_status(binding)
        except Exception:  # noqa: BLE001 - the original error is what the caller needs
            return None

    # ------------------------------------------------------------------
    # Store reads and the per-process snapshot
    # ------------------------------------------------------------------

    async def _read_controls(self, bindings: list[_RefreshBinding]) -> dict[str, dict[str, str] | DatasetRefreshError]:
        """Read every control record in one pipeline; failures are per identity."""
        unavailable = DatasetRefreshError("refresh_unavailable", "dataset refresh store is unavailable")
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for binding in bindings:
                    pipe.hgetall(self._keys(binding.identity)[0])
                raw = await pipe.execute(raise_on_error=False)
        except Exception:  # noqa: BLE001 - redacted: store errors may name hosts or credentials
            return {binding.identity: unavailable for binding in bindings}
        result: dict[str, dict[str, str] | DatasetRefreshError] = {}
        for binding, item in zip(bindings, raw, strict=True):
            if isinstance(item, BaseException):
                result[binding.identity] = unavailable
            else:
                result[binding.identity] = {_text(key): _text(value) for key, value in dict(item).items()}
        return result

    async def _read_latest(
        self, bindings: list[_RefreshBinding]
    ) -> dict[str, tuple[dict[str, str], bytes | None] | DatasetRefreshError]:
        """Atomically read control (and the payload when new) of each identity in one pipeline."""
        unavailable = DatasetRefreshError("refresh_unavailable", "dataset refresh store is unavailable")
        try:
            async with self._redis.pipeline(transaction=False) as pipe:
                for binding in bindings:
                    control, _lease, payload = self._keys(binding.identity)
                    held = self._snapshots.get(binding.identity)
                    pipe.eval(_READ_SCRIPT, 2, control, payload, held.version if held is not None else "")
                raw = await pipe.execute(raise_on_error=False)
        except Exception:  # noqa: BLE001 - redacted: store errors may name hosts or credentials
            return {binding.identity: unavailable for binding in bindings}
        result: dict[str, tuple[dict[str, str], bytes | None] | DatasetRefreshError] = {}
        for binding, item in zip(bindings, raw, strict=True):
            if isinstance(item, BaseException):
                result[binding.identity] = unavailable
                continue
            try:
                result[binding.identity] = self._parse_read(item)
            except DatasetRefreshError as exc:
                result[binding.identity] = exc
        return result

    @staticmethod
    def _parse_read(values: Any) -> tuple[dict[str, str], bytes | None]:
        """Split an atomic read result into the control hash and the optional payload."""
        items = list(values)
        if len(items) < 2:
            return {}, None
        payload: bytes | None = None
        if len(items) % 2 == 0 and _text(items[-2]) == "__payload__":
            payload = bytes(items[-1])
            items = items[:-2]
        return _hash_result(items), payload

    @staticmethod
    def _is_newer(candidate: str, held: str) -> bool:
        """Return whether ``candidate`` is a later publication than ``held``."""
        candidate_generation, candidate_sequence = _version_order(candidate)
        held_generation, held_sequence = _version_order(held)
        return candidate_generation != held_generation or candidate_sequence > held_sequence

    async def _apply_read(self, binding: _RefreshBinding, control: dict[str, str], payload: bytes | None) -> None:
        """Adopt a complete published version into the process snapshot when it is new."""
        version = control.get("current_version", "")
        if not control or control.get("retired") == "1" or not version:
            return
        held = self._snapshots.get(binding.identity)
        if held is not None and held.version == version:
            return
        if payload is None:
            raise DatasetRefreshError("refresh_unavailable", "published snapshot payload is missing")
        try:
            meta = json.loads(control["snapshot_meta"])
            last_success = _timestamp(control.get("last_success_at"))
            if not all(key in meta for key in ("columns", "families", "column_types", "dtypes")):
                raise ValueError("snapshot metadata is incomplete")
        except (KeyError, TypeError, ValueError) as exc:
            raise DatasetRefreshError("refresh_invalid_result", "published snapshot metadata is invalid") from exc
        await self._load_snapshot(binding.identity, version, payload, meta, last_success)

    async def _load_snapshot(
        self,
        identity: str,
        version: str,
        payload: bytes,
        meta: dict[str, Any],
        last_success: datetime | None,
    ) -> _Snapshot:
        """Decode one version at most once per process; concurrent callers share the decode."""
        held = self._snapshots.get(identity)
        if held is not None and held.version == version:
            return held
        key = (identity, version)
        pending = self._decodes.get(key)
        if pending is None:
            pending = asyncio.get_running_loop().create_task(
                self._decode(identity, version, payload, meta, last_success), context=Context()
            )
            self._decodes[key] = pending
            pending.add_done_callback(lambda future, decode_key=key: self._decode_done(decode_key, future))
        # shield: one caller's cancellation must not cancel the decode other callers are awaiting.
        return await asyncio.shield(pending)

    def _decode_done(self, key: tuple[str, str], future: asyncio.Future[_Snapshot]) -> None:
        """Forget a finished decode and mark its outcome as observed."""
        self._decodes.pop(key, None)
        if not future.cancelled():
            future.exception()

    async def _decode(
        self,
        identity: str,
        version: str,
        payload: bytes,
        meta: dict[str, Any],
        last_success: datetime | None,
    ) -> _Snapshot:
        """Decode a payload off the event loop and keep it only if it is the newest known version."""
        try:
            frame = await asyncio.to_thread(_decode_snapshot, payload)
        except Exception as exc:
            raise DatasetRefreshError("refresh_invalid_result", "published snapshot could not be decoded") from exc
        if [str(column) for column in frame.columns] != [str(column) for column in meta["columns"]]:
            raise DatasetRefreshError("refresh_invalid_result", "published snapshot does not match its metadata")
        snapshot = _Snapshot(
            identity=identity,
            version=version,
            frame=frame,
            families=dict(meta["families"]),
            column_types=dict(meta["column_types"]),
            dtypes=dict(meta["dtypes"]),
            last_success_at=last_success,
        )
        held = self._snapshots.get(identity)
        if held is None or self._is_newer(version, held.version):
            self._snapshots[identity] = snapshot
            return snapshot
        return held

    async def _load_latest(self, binding: _RefreshBinding) -> None:
        """Strictly load the newest published version before building a candidate against it."""
        result = (await self._read_latest([binding]))[binding.identity]
        if isinstance(result, DatasetRefreshError):
            raise result
        await self._apply_read(binding, *result)

    async def adopt(self, manager: DatasetManager) -> list[str]:
        """Load complete newer process snapshots and return names new to this manager."""
        pairs: list[tuple[str, _RefreshBinding]] = []
        for name, entry in list(getattr(manager, "_datasets", {}).items()):
            attached = getattr(entry, "_refresh_binding", None)
            if (
                isinstance(attached, _RefreshBinding)
                and attached.service is self
                and self._bindings.get(attached.identity) is attached
            ):
                pairs.append((name, attached))
        if not pairs:
            return []

        bindings = {binding.identity: binding for _name, binding in pairs}
        results = await self._read_latest(list(bindings.values()))
        for identity, binding in bindings.items():
            result = results[identity]
            if isinstance(result, DatasetRefreshError):
                # Honest outage: keep the process snapshot, with its true age, and report the error.
                self._set_outage(identity, True)
                continue
            self._set_outage(identity, False)
            try:
                await self._apply_read(binding, *result)
            except DatasetRefreshError as exc:
                self._log_state(f"adopt:{identity}", exc.code, str(exc))

        seen = self._seen.setdefault(manager, {})
        changed: list[str] = []
        for name, binding in pairs:
            snapshot = self._snapshots.get(binding.identity)
            if snapshot is not None and seen.get(name) != snapshot.version:
                seen[name] = snapshot.version
                changed.append(name)
        return changed

    # ------------------------------------------------------------------
    # CPU worker
    # ------------------------------------------------------------------

    def _ensure_executor(self) -> ProcessPoolExecutor:
        """Create the spawned single-worker executor lazily; a failed start is retried next attempt."""
        if self._closed:
            raise DatasetRefreshError("refresh_unavailable", "refresh service is closed")
        if self._executor is None:
            try:
                self._executor = self._executor_factory()
            except Exception as exc:
                raise DatasetRefreshError("refresh_unavailable", "refresh CPU worker could not start") from exc
        return self._executor

    def _discard_executor(self, executor: ProcessPoolExecutor) -> None:
        """Drop a broken executor so the next attempt builds a fresh one."""
        if self._executor is executor:
            self._executor = None
        try:
            executor.shutdown(wait=False, cancel_futures=True)
        except Exception:  # noqa: BLE001 - a broken pool may refuse shutdown
            self.logger.debug("Broken dataset refresh executor did not shut down cleanly")

    def _cpu_finished(self) -> None:
        """Account for one finished worker job, including jobs whose attempt was canceled."""
        self._cpu_pending = max(0, self._cpu_pending - 1)
        if self._cpu_pending == 0:
            self._cpu_idle.set()

    def _check_cpu_capacity(self) -> None:
        """Refuse new work while the bounded CPU backlog is full, before any source query runs."""
        if self._cpu_pending >= self._max_cpu_pending:
            # Canceled jobs keep counting until the worker really finishes them.
            raise DatasetRefreshError("refresh_unavailable", "refresh CPU queue is full")

    async def _prepare(self, candidate: _CandidateInput) -> _PreparedCandidate:
        """Run candidate preparation in the worker process under a bounded backlog."""
        self._check_cpu_capacity()
        executor = self._ensure_executor()
        loop = asyncio.get_running_loop()
        try:
            future = executor.submit(_prepare_candidate, candidate)
        except (BrokenProcessPool, RuntimeError) as exc:
            self._discard_executor(executor)
            raise DatasetRefreshError("refresh_unavailable", "refresh CPU worker is unavailable") from exc
        self._cpu_pending += 1
        self._cpu_idle.clear()

        def signal(_future: Any) -> None:
            try:
                loop.call_soon_threadsafe(self._cpu_finished)
            except RuntimeError:  # the loop is already closed
                pass

        future.add_done_callback(signal)
        try:
            return await asyncio.wrap_future(future)
        except BrokenProcessPool as exc:
            self._discard_executor(executor)
            raise DatasetRefreshError("refresh_unavailable", "refresh CPU worker failed") from exc
        except DatasetRefreshError:
            raise
        except Exception as exc:
            self.logger.warning("Dataset preparation failed in the CPU worker (%s)", type(exc).__name__)
            raise DatasetRefreshError("refresh_transform_failed", "dataset preparation failed") from None

    # ------------------------------------------------------------------
    # Attempt execution
    # ------------------------------------------------------------------

    async def _fetch_slug(self, source: QuerySlugSource, recipe: DatasetRefreshRecipe) -> pd.DataFrame:
        """Fetch through QuerySource with its cache bypassed; only ``DataNotFound`` means empty."""
        try:
            from querysource.exceptions import DataNotFound
        except ImportError:  # QuerySource is an optional dependency
            DataNotFound = None  # noqa: N806
        try:
            return await source.fetch(force_refresh=True, **recipe.conditions)
        except Exception as exc:
            # SlugNotFound and every other QuerySource error stay failures.
            if DataNotFound is not None and isinstance(exc, DataNotFound):
                return pd.DataFrame()
            raise

    async def _fetch_source(self, binding: _RefreshBinding) -> pd.DataFrame:
        """Fetch directly from the trusted source using the fixed recipe, never from a cache."""
        entry = binding.entry
        if entry is None:
            raise DatasetRefreshError("refresh_config_conflict", "the bound dataset was removed")
        source = entry.source
        recipe = binding.config.recipe
        try:
            if type(source) is SQLQuerySource:
                frame = await source.fetch(**recipe.conditions)
            elif type(source) is TableSource:
                frame = await source.fetch(sql=recipe.sql)
            elif type(source) is QuerySlugSource:
                frame = await self._fetch_slug(source, recipe)
            else:
                raise DatasetRefreshError("refresh_unsupported_source", "dataset source type cannot be refreshed")
        except (asyncio.CancelledError, DatasetRefreshError):
            raise
        except Exception as exc:
            # Source exceptions may embed SQL, hosts or credentials: log only the type.
            self.logger.warning("Dataset source fetch failed (%s)", type(exc).__name__)
            raise DatasetRefreshError("refresh_fetch_failed", "dataset source fetch failed") from None
        if not isinstance(frame, pd.DataFrame):
            raise DatasetRefreshError("refresh_invalid_result", "dataset source did not return a DataFrame")
        return frame

    async def _build(self, binding: _RefreshBinding) -> tuple[_PreparedCandidate, datetime]:
        """Fetch and prepare one complete candidate without touching the entry or the snapshot."""
        identity = binding.identity
        self._check_cpu_capacity()
        await self._load_latest(binding)
        frame = await self._fetch_source(binding)
        fetched_at = self._now()
        held = self._snapshots.get(identity)
        previous = held.frame if held is not None else None
        entry = binding.entry
        computed = self._computed_definitions(entry) if entry is not None else []
        if len(frame.columns) == 0:
            # An empty result is data: zero rows of the current columns (already computed), or no schema yet.
            computed = []
            frame = previous.iloc[0:0].copy() if previous is not None and len(previous.columns) else pd.DataFrame()
        candidate = _CandidateInput(
            frame=frame,
            previous_frame=previous,
            previous_families=dict(held.families) if held is not None else {},
            computed_columns=computed,
        )
        return await self._prepare(candidate), fetched_at

    async def _release_quietly(self, claim: _RefreshClaim) -> None:
        """Release an owned lease during cancellation without raising anything but cancellation."""
        try:
            await asyncio.shield(self._release(claim))
        except Exception:  # noqa: BLE001 - lease expiry is the fallback
            self.logger.warning("Dataset refresh lease could not be released")

    async def _record_failure(self, claim: _RefreshClaim, error: DatasetRefreshError) -> None:
        """Record a sanitized failure and release the lease, only while this attempt still owns it."""
        try:
            await asyncio.shield(
                self._eval(
                    _FAIL_SCRIPT,
                    self._keys(claim.identity)[:2],
                    claim.token,
                    claim.generation,
                    str(claim.config_revision),
                    error.code,
                    str(error),
                )
            )
        except Exception:  # noqa: BLE001 - lease expiry is the fallback
            self.logger.warning("Dataset refresh failure could not be recorded")

    async def _attempt(self, binding: _RefreshBinding, claim: _RefreshClaim) -> DatasetRefreshStatus:
        """Run one claimed attempt: build, fence-check and publish; any failure keeps the last good version."""
        identity = binding.identity
        timeout = claim.policy.timeout_seconds
        try:
            try:
                prepared, fetched_at = await asyncio.wait_for(self._build(binding), timeout)
            except TimeoutError:
                raise DatasetRefreshError("refresh_timeout", f"refresh attempt exceeded {timeout} seconds") from None
            if self._binding_replaced(binding):
                raise self._fence_replaced(binding)
            metadata = {
                "columns": prepared.columns,
                "families": prepared.families,
                "column_types": prepared.column_types,
                "dtypes": prepared.dtypes,
            }
            try:
                version = await self._publish(claim, prepared.payload, metadata, successful_at=fetched_at)
            except DatasetRefreshError as exc:
                if exc.code == "refresh_unavailable":
                    self._set_outage(identity, True)
                raise
        except asyncio.CancelledError:
            await self._release_quietly(claim)
            raise
        except DatasetRefreshError as exc:
            await self._record_failure(claim, exc)
            raise
        except Exception as exc:
            self.logger.warning("Dataset refresh attempt failed unexpectedly (%s)", type(exc).__name__)
            error = DatasetRefreshError("refresh_fetch_failed", "refresh attempt failed")
            await self._record_failure(claim, error)
            raise error from None

        # Redis publication is the success boundary: a local adoption failure never re-publishes.
        try:
            await self._load_snapshot(identity, version, prepared.payload, metadata, fetched_at)
        except DatasetRefreshError as exc:
            self._log_state(f"adopt:{identity}", exc.code, str(exc))
        return await self._binding_status(binding)

    async def _execute(self, binding: _RefreshBinding, *, automatic: bool) -> DatasetRefreshStatus | None:
        """Claim the shared lease and run one attempt; ``None`` means an automatic attempt was not due or busy."""
        identity = binding.identity
        if self._binding_replaced(binding):
            raise self._fence_replaced(binding)
        try:
            claim = await self._claim(identity, automatic=automatic)
        except DatasetRefreshError as exc:
            if exc.code == "refresh_unavailable":
                # No coordination, no fetch: workers never query the source on their own.
                self._set_outage(identity, True)
            raise
        self._set_outage(identity, False)
        if claim is None:
            if automatic:
                return None
            raise DatasetRefreshError("refresh_in_progress", "another refresh attempt owns this dataset")
        self._claims[claim.token] = claim
        try:
            return await self._attempt(binding, claim)
        finally:
            self._claims.pop(claim.token, None)

    async def _run(self, binding: _RefreshBinding, automatic: bool) -> DatasetRefreshStatus | None:
        """Task body: manual attempts report their error, automatic ones only record and log it."""
        if not automatic:
            return await self._execute(binding, automatic=False)
        identity = binding.identity
        try:
            status = await self._execute(binding, automatic=True)
        except DatasetRefreshError as exc:
            self._log_state(f"attempt:{identity}", exc.code, str(exc))
            return None
        except Exception as exc:  # noqa: BLE001 - a background attempt must never escape
            self._log_state(f"attempt:{identity}", "unexpected", type(exc).__name__)
            return None
        if status is not None:
            self._log_state(f"attempt:{identity}", "ok", "refresh attempt succeeded")
        return status

    def _spawn(self, binding: _RefreshBinding, *, automatic: bool) -> asyncio.Task[Any]:
        """Start one tracked attempt in an empty Context under the shared capacity budget."""
        if self._closed:
            raise DatasetRefreshError("refresh_unavailable", "refresh service is closed")
        identity = binding.identity
        if identity in self._active or len(self._active) >= self._max_concurrency:
            raise DatasetRefreshError("refresh_in_progress", "refresh capacity is exhausted for this attempt")
        # An empty Context: never capture a request's ContextVars in a background attempt.
        task = asyncio.get_running_loop().create_task(
            self._run(binding, automatic), name=f"dataset-refresh:{identity[:12]}", context=Context()
        )
        self._active[identity] = task
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        """Release the capacity slot of a finished attempt."""
        self._tasks.discard(task)
        for identity, active in list(self._active.items()):
            if active is task:
                del self._active[identity]
        if not task.cancelled():
            task.exception()

    async def refresh(self, manager: DatasetManager, name: str) -> DatasetRefreshStatus:
        """Fetch and publish under a unique lease; retain last good data on failure."""
        binding = self._attached_binding(manager, name)
        try:
            task = self._spawn(binding, automatic=False)
        except DatasetRefreshError as exc:
            exc.status = await self._status_or_none(binding)  # type: ignore[attr-defined]
            raise
        try:
            status = await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if task.cancelled() and current is not None and current.cancelling() == 0:
                raise DatasetRefreshError("refresh_unavailable", "refresh service was closed") from None
            raise
        except DatasetRefreshError as exc:
            exc.status = await self._status_or_none(binding)  # type: ignore[attr-defined]
            raise
        if status is None:  # a manual attempt always reports a status or raises
            raise DatasetRefreshError("refresh_in_progress", "another refresh attempt owns this dataset")
        return status

    async def run_due(self) -> None:
        """Start bounded tracked attempts and return; only cancellation may escape."""
        if self._closed:
            return
        try:
            await self._poll()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - polling must never raise or the scheduler pauses the job
            self._log_state("poll", f"error:{type(exc).__name__}", "dataset refresh poll failed")

    async def _poll(self) -> None:
        """Read local control records once, then start due attempts without awaiting any fetch."""
        candidates: list[_RefreshBinding] = []
        for binding in list(self._bindings.values()):
            if self._binding_replaced(binding):
                self._fence_replaced(binding)
            elif binding.identity not in self._active:
                candidates.append(binding)
        if not candidates:
            return
        controls = await self._read_controls(candidates)
        now = self._now().timestamp()
        due: list[tuple[float, _RefreshBinding]] = []
        for binding in candidates:
            control = controls[binding.identity]
            if isinstance(control, DatasetRefreshError):
                self._set_outage(binding.identity, True)
                self._log_state("poll", "store-unavailable", "dataset refresh store is unavailable")
                continue
            self._set_outage(binding.identity, False)
            self._log_state("poll", "ok", "dataset refresh store is reachable")
            if (
                not control
                or control.get("retired") == "1"
                or control.get("generation") != binding.generation
                or control.get("mode") != "interval"
                or not control.get("due_at")
            ):
                continue
            try:
                due_at = float(control["due_at"])
            except ValueError:
                continue
            if due_at <= now:
                due.append((due_at, binding))
        # Oldest due first; excess stays due for the next poll (no catch-up or retry loop).
        for _due_at, binding in sorted(due, key=lambda item: item[0]):
            try:
                self._spawn(binding, automatic=True)
            except DatasetRefreshError:
                break

    async def close(self) -> None:
        """Idempotently drain owned work and CPU executor, leaving Redis open."""
        self._closed = True  # stops new claims at once, before any await
        async with self._close_lock:
            tasks = list(self._tasks)
            for task in tasks:
                task.cancel()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            for claim in list(self._claims.values()):
                await self._release_quietly(claim)
            self._claims.clear()
            executor, self._executor = self._executor, None
            if executor is not None:
                executor.shutdown(wait=False, cancel_futures=True)
                try:
                    await asyncio.wait_for(self._cpu_idle.wait(), _CLOSE_DRAIN_SECONDS)
                except TimeoutError:
                    self.logger.warning("Dataset refresh CPU work did not finish before shutdown")
