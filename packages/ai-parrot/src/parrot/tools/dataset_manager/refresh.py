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

import hashlib
import json
import logging
import uuid
import weakref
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
                raise DatasetRefreshError(
                    "refresh_config_conflict", "refresh computed-column definition is invalid"
                )
            function_name = definition.get("func")
            if function_name not in expected or get_computed_function(function_name) is not expected[function_name]:
                # shortcut: v1 accepts only the two intact deterministic built-ins.
                raise DatasetRefreshError(
                    "refresh_config_conflict", "refresh computed function is not supported"
                )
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
            raise DatasetRefreshError("refresh_config_conflict", "refresh source filters are not deterministic") from exc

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
                raise DatasetRefreshError("refresh_config_conflict", "table refresh SQL violates source columns") from exc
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
            if (
                source._principal is not None
                or source._definition is not None
                or source.require_filterable
            ):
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
