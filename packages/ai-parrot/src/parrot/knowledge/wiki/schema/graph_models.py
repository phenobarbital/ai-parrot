"""Physical identities and host-only configuration for the graph catalog."""

from __future__ import annotations

import base64
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class TableRef(BaseModel):
    """Exact physical identity; never a DSN or SQL string."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    driver: Literal["pg", "bigquery"]
    database: str
    schema_name: str
    table: str


class ColumnRef(BaseModel):
    """Column path components preserve quoted dots and case."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    table: TableRef
    path: tuple[str, ...] = Field(min_length=1)


class ConnectionSpec(BaseModel):
    """Host configuration references environment names, never secret values."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    driver: Literal["pg", "bigquery"]
    database: str
    schemas: tuple[str, ...] = Field(min_length=1)
    credentials_env: str
    generation: int
    billing_project: str | None = None
    location: str | None = None


class GraphLimits(BaseModel):
    """Explicit positive budgets; BigQuery additionally requires max_bytes_billed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    max_tables: int = Field(gt=0)
    max_columns_per_table: int = Field(gt=0)
    max_candidates_per_table: int = Field(gt=0)
    max_context_tables: int = Field(gt=0)
    max_hops: int = Field(gt=0)
    max_context_chars: int = Field(gt=0)
    max_rows: int = Field(gt=0)
    max_result_bytes: int = Field(gt=0)
    timeout_seconds: int = Field(gt=0)
    max_concurrency: int = Field(gt=0)
    max_llm_calls: int = Field(gt=0)
    max_llm_output_tokens: int = Field(gt=0)
    max_bytes_billed: int | None = Field(default=None, gt=0)


class GraphError(Exception):
    """Stable sanitized domain error; do not retain raw driver secrets."""

    def __init__(self, code: str, message: str, *, details: dict[str, str] | None = None) -> None:
        """Keep stable sanitized error attributes without driver payloads."""
        self.code = code
        self.message = message
        self.details = dict(details or {})
        super().__init__(message)


def encode_table_id(ref: TableRef) -> str:
    """Encode canonical compact UTF-8 JSON tuple as table:v2:base64url without padding."""
    return _encode_identity("table", _table_components(ref))


def decode_table_id(value: str) -> TableRef:
    """Reject noncanonical or malformed input with invalid_identity."""
    try:
        payload = _decode_identity(value, "table")
        if not isinstance(payload, list) or len(payload) != 5 or not all(isinstance(part, str) for part in payload):
            raise ValueError("table payload must contain five string components")
        ref = TableRef(
            connection_id=payload[0],
            driver=payload[1],
            database=payload[2],
            schema_name=payload[3],
            table=payload[4],
        )
    except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GraphError("invalid_identity", "Invalid table identity.") from exc

    if encode_table_id(ref) != value:
        raise GraphError("invalid_identity", "Invalid table identity.")
    return ref


def encode_column_id(ref: ColumnRef) -> str:
    """Encode structured table and path; never split physical names on dots."""
    return _encode_identity("column", (*_table_components(ref.table), list(ref.path)))


def _table_components(ref: TableRef) -> tuple[str, str, str, str, str]:
    """Return the ordered physical components of a table reference."""
    return (ref.connection_id, ref.driver, ref.database, ref.schema_name, ref.table)


def _encode_identity(kind: str, components: object) -> str:
    """Encode a JSON-compatible identity structure with the fixed v2 prefix."""
    payload = json.dumps(components, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    return f"{kind}:v2:{encoded}"


def _decode_identity(value: str, kind: str) -> object:
    """Decode a fixed-kind v2 identity payload without accepting alternate versions."""
    prefix = f"{kind}:v2:"
    if not isinstance(value, str) or not value.startswith(prefix):
        raise ValueError("identity prefix is invalid")

    encoded = value.removeprefix(prefix)
    if not encoded or "=" in encoded:
        raise ValueError("identity payload is not canonical")
    padded = encoded + "=" * (-len(encoded) % 4)
    payload = base64.b64decode(padded, altchars=b"-_", validate=True)
    return json.loads(payload.decode("utf-8"))
