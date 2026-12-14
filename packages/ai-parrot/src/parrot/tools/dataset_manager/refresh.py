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

from io import BytesIO
from datetime import datetime
from typing import Any, Literal, Self

import pandas as pd
from pandas.api.types import infer_dtype
from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

from parrot.tools.dataset_manager.computed import (
    _builtin_concatenate,
    _builtin_math_operation,
    get_computed_function,
)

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
