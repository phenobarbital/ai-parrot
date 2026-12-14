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

from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator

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
            raise ValueError(
                f"timeout_seconds must be between {MIN_TIMEOUT_SECONDS} and {MAX_TIMEOUT_SECONDS} seconds"
            )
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
