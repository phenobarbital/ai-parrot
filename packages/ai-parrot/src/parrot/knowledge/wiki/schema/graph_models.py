"""Physical identities and host-only configuration for the graph catalog."""

from __future__ import annotations

import base64
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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


class FacetStatus(BaseModel):
    """Known empty is distinct from unsupported or failed metadata."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["verified", "unsupported", "failed"]
    reason: str | None = None


class ColumnFact(BaseModel):
    """Physical catalog facts; values are never sampled implicitly."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref: ColumnRef
    data_type: str
    nullable: bool
    ordinal: int
    comment: str | None = None
    default: str | None = None


class Evidence(BaseModel):
    """Record provenance and support references, never sampled values."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal["catalog", "name", "type", "constraint", "comment", "llm", "human", "sample"]
    source_refs: tuple[str, ...]
    detail: str
    model: str | None = None
    prompt_digest: str | None = None


class RelationRecord(BaseModel):
    """Preserve ordered composite pairs and distinguish evidence from permission."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    relation_id: str
    source: TableRef
    target: TableRef
    kind: Literal["declared-key", "inferred-key", "same-category"]
    column_pairs: tuple[tuple[ColumnRef, ColumnRef], ...]
    confidence: float = Field(ge=0, le=1)
    evidence: tuple[Evidence, ...]
    state: Literal["eligible", "ambiguous", "rejected", "stale"]
    cardinality: Literal["one-to-one", "many-to-one", "many-to-many", "unknown"]
    enforced: bool | None = None

    @model_validator(mode="after")
    def _validate_column_partitions(self) -> "RelationRecord":
        """Require every ordered pair to refer to its declared table endpoints."""
        for source_column, target_column in self.column_pairs:
            if source_column.table != self.source or target_column.table != self.target:
                raise ValueError("Relation column pairs must match the source and target tables.")
        return self


class TableNode(BaseModel):
    """Immutable physical metadata plus derived descriptions; no raw samples."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref: TableRef
    node_id: str
    object_kind: str
    columns: tuple[ColumnFact, ...]
    primary_keys: tuple[ColumnRef, ...]
    unique_keys: tuple[tuple[ColumnRef, ...], ...]
    facets: dict[str, FacetStatus]
    structural_hash: str
    comment: str | None
    description: str
    category_ids: tuple[str, ...]
    enrichment_state: str

    @model_validator(mode="after")
    def _validate_column_partitions(self) -> "TableNode":
        """Require physical facts and keys to remain in this node's table partition."""
        references = (
            *(column.ref for column in self.columns),
            *self.primary_keys,
            *(column for key in self.unique_keys for column in key),
        )
        if any(reference.table != self.ref for reference in references):
            raise ValueError("Table metadata references must belong to the node table.")
        if self.node_id != encode_table_id(self.ref):
            raise ValueError("Table node_id must be the canonical identity of its table.")
        return self


class QueryParameter(BaseModel):
    """Validate exact declared type and typed null; never text interpolation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    type: Literal["string", "int64", "float64", "bool", "date", "timestamp", "numeric"]
    value: str | int | float | bool | date | datetime | Decimal | None

    @model_validator(mode="before")
    @classmethod
    def _validate_value_type(cls, data: object) -> object:
        """Reject coercion between declared parameter types before Pydantic parsing."""
        if not isinstance(data, dict):
            return data

        value = data.get("value")
        parameter_type = data.get("type")
        if value is None:
            return data

        expected_types = {
            "string": str,
            "int64": int,
            "float64": float,
            "bool": bool,
            "date": date,
            "timestamp": datetime,
            "numeric": Decimal,
        }
        expected_type = expected_types.get(parameter_type)
        if expected_type is None:
            return data
        if type(value) is str and parameter_type in _WIRE_PARSERS:
            value = _parse_wire_value(value, parameter_type)
            data = {**data, "value": value}
        if type(value) is not expected_type:
            raise ValueError(f"Parameter value does not match declared type {parameter_type!r}.")
        if parameter_type == "int64" and not -(2**63) <= value < 2**63:
            raise ValueError("Parameter value is out of the int64 range.")
        return data


_WIRE_PARSERS = {"date": date.fromisoformat, "timestamp": datetime.fromisoformat, "numeric": Decimal}


def _parse_wire_value(value: str, parameter_type: str) -> object:
    """Read the JSON string form of a type that JSON cannot represent natively."""
    try:
        return _WIRE_PARSERS[parameter_type](value)
    except (ValueError, ArithmeticError) as exc:
        raise ValueError(f"Parameter value does not match declared type {parameter_type!r}.") from exc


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
