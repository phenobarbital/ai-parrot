"""Physical identities and host-only configuration for the graph catalog."""

from __future__ import annotations

import base64
import json
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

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
    # Legacy schema origin (`schema:<origin>` pages) this connection replaces; None means connection_id.
    legacy_origin: str | None = Field(default=None, min_length=1)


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
    """Physical catalog facts; values are never sampled implicitly.

    ``project`` and ``use`` are the caller's rights in a filtered view and ``None`` in stored facts.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    ref: ColumnRef
    data_type: str
    nullable: bool
    ordinal: int
    comment: str | None = None
    default: str | None = None
    project: bool | None = None
    use: bool | None = None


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
    description_evidence: tuple[Evidence, ...] = ()
    category_evidence: dict[str, tuple[Evidence, ...]] = Field(default_factory=dict)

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
        if any(category_id not in self.category_ids for category_id in self.category_evidence):
            raise ValueError("Category evidence must reference an assigned category.")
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


class CategoryRecord(BaseModel):
    """Configurable category with attributable support and normalized ID."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    category_id: str
    label: str
    aliases: tuple[str, ...]
    description: str
    evidence: tuple[Evidence, ...]


class Taxonomy(BaseModel):
    """Versioned design thresholds; confidence is not a probability."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    version: str
    categories: tuple[CategoryRecord, ...]
    fuzzy_threshold: float = 85.0
    relation_threshold: float = 0.80
    ambiguity_margin: float = 0.15

    @model_validator(mode="after")
    def _validate_category_ids(self) -> "Taxonomy":
        """Require unambiguous category identities within one taxonomy version."""
        category_ids = tuple(category.category_id for category in self.categories)
        if len(category_ids) != len(set(category_ids)):
            raise ValueError("Taxonomy category IDs must be unique.")
        return self


class CommunityRecord(BaseModel):
    """Deterministic members and support; partial visibility suppresses shared prose."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    community_id: str
    member_ids: tuple[str, ...]
    relation_ids: tuple[str, ...]
    description: str
    algorithm: str
    seed: int
    algorithm_version: str
    evidence_refs: tuple[str, ...]


class CatalogScan(BaseModel):
    """Only complete enumeration can prove deletion; failures preserve prior facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    generation: int = Field(ge=0)
    tables: tuple[TableNode, ...]
    relations: tuple[RelationRecord, ...]
    enumerated_schemas: tuple[str, ...]
    complete_schemas: tuple[str, ...]
    failures: dict[str, str]

    @model_validator(mode="after")
    def _validate_partition_and_copy_members(self) -> "CatalogScan":
        """Keep scans in one connection partition and copy mutable inputs."""
        if any(table.ref.connection_id != self.connection_id for table in self.tables):
            raise ValueError("Catalog scan tables must belong to its connection.")
        if any(
            relation.source.connection_id != self.connection_id or relation.target.connection_id != self.connection_id
            for relation in self.relations
        ):
            raise ValueError("Catalog scan relations must belong to its connection.")
        if not set(self.complete_schemas).issubset(self.enumerated_schemas):
            raise ValueError("Complete schemas must be included in enumerated schemas.")

        object.__setattr__(self, "tables", tuple(table.model_copy(deep=True) for table in self.tables))
        object.__setattr__(self, "relations", tuple(relation.model_copy(deep=True) for relation in self.relations))
        object.__setattr__(self, "failures", dict(self.failures))
        return self


class GraphSnapshot(BaseModel):
    """One coherent bounded partition; validate references and copy mutable members."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    generation: int = Field(ge=0)
    revision: int = Field(ge=0)
    tables: tuple[TableNode, ...]
    relations: tuple[RelationRecord, ...]
    categories: tuple[CategoryRecord, ...]
    communities: tuple[CommunityRecord, ...]
    taxonomy_version: str
    enrichment_digest: str
    failed_objects: dict[str, str]

    @model_validator(mode="after")
    def _validate_references_and_copy_members(self) -> "GraphSnapshot":
        """Require all nested references to resolve within this snapshot partition."""
        table_ids = tuple(table.node_id for table in self.tables)
        relation_ids = tuple(relation.relation_id for relation in self.relations)
        category_ids = tuple(category.category_id for category in self.categories)
        community_ids = tuple(community.community_id for community in self.communities)

        _require_unique(table_ids, "Table node IDs")
        _require_unique(relation_ids, "Relation IDs")
        _require_unique(category_ids, "Category IDs")
        _require_unique(community_ids, "Community IDs")

        table_refs = {table.ref for table in self.tables}
        if any(table.ref.connection_id != self.connection_id for table in self.tables):
            raise ValueError("Snapshot tables must belong to its connection.")
        if any(
            relation.source.connection_id != self.connection_id or relation.target.connection_id != self.connection_id
            for relation in self.relations
        ):
            raise ValueError("Snapshot relations must belong to its connection.")
        if any(relation.source not in table_refs or relation.target not in table_refs for relation in self.relations):
            raise ValueError("Snapshot relations must reference snapshot tables.")
        if any(category_id not in category_ids for table in self.tables for category_id in table.category_ids):
            raise ValueError("Snapshot table categories must reference declared categories.")
        if any(member_id not in table_ids for community in self.communities for member_id in community.member_ids):
            raise ValueError("Community members must reference snapshot tables.")
        if any(
            relation_id not in relation_ids for community in self.communities for relation_id in community.relation_ids
        ):
            raise ValueError("Community relations must reference snapshot relations.")

        object.__setattr__(self, "tables", tuple(table.model_copy(deep=True) for table in self.tables))
        object.__setattr__(self, "relations", tuple(relation.model_copy(deep=True) for relation in self.relations))
        object.__setattr__(self, "categories", tuple(category.model_copy(deep=True) for category in self.categories))
        object.__setattr__(
            self, "communities", tuple(community.model_copy(deep=True) for community in self.communities)
        )
        object.__setattr__(self, "failed_objects", dict(self.failed_objects))
        return self


class RefreshReport(BaseModel):
    """Sanitized publication outcome; no credentials or SQL values."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    old_revision: int
    new_revision: int
    created: tuple[str, ...]
    updated: tuple[str, ...]
    removed: tuple[str, ...]
    unchanged: tuple[str, ...]
    failures: dict[str, str]
    enrichment_pending: tuple[str, ...]

    @model_validator(mode="after")
    def _copy_failures(self) -> "RefreshReport":
        """Prevent a caller from mutating a published report through its input mapping."""
        object.__setattr__(self, "failures", dict(self.failures))
        return self


class MigrationReport(BaseModel):
    """Report backup and mapping outcome without granting execution."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    backup_path: Path
    schema_version: int
    migrated_origins: tuple[str, ...]
    rebuild_required: tuple[str, ...]
    failures: dict[str, str]

    @model_validator(mode="after")
    def _copy_failures(self) -> "MigrationReport":
        """Prevent a caller from mutating a migration report through its input mapping."""
        object.__setattr__(self, "failures", dict(self.failures))
        return self


class ColumnGrant(BaseModel):
    """Independent rights; sample additionally requires project and host opt-in."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    project: bool = False
    use: bool = False
    sample: bool = False


class GraphAccess(BaseModel):
    """Host-resolved identity and exact canonical grants; unknown means denied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject_id: str
    policy_revision: str
    connection_ids: frozenset[str]
    table_grants: dict[str, dict[str, ColumnGrant]]
    allowed_functions: frozenset[str]

    @model_validator(mode="after")
    def _validate_grants_and_copy_members(self) -> "GraphAccess":
        """Require canonical grant IDs and detach mutable grant mappings."""
        table_grants: dict[str, dict[str, ColumnGrant]] = {}
        for table_id, column_grants in self.table_grants.items():
            table_ref = _decode_canonical_table_id(table_id)
            copied_grants: dict[str, ColumnGrant] = {}
            for column_id, grant in column_grants.items():
                column_ref = _decode_canonical_column_id(column_id)
                if column_ref.table != table_ref:
                    raise ValueError("Column grant IDs must belong to their declared table ID.")
                copied_grants[column_id] = grant.model_copy(deep=True)
            table_grants[table_id] = copied_grants

        object.__setattr__(self, "connection_ids", frozenset(self.connection_ids))
        object.__setattr__(self, "table_grants", table_grants)
        object.__setattr__(self, "allowed_functions", frozenset(self.allowed_functions))
        return self


class SamplePolicy(BaseModel):
    """No agent can enable sampling; rows and bytes remain bounded."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    enabled: bool = False
    columns: tuple[ColumnRef, ...] = ()
    max_rows: int = Field(gt=0)
    max_bytes: int = Field(gt=0)

    @model_validator(mode="after")
    def _copy_columns(self) -> "SamplePolicy":
        """Detach nested column identities from the caller's model instances."""
        object.__setattr__(self, "columns", tuple(column.model_copy(deep=True) for column in self.columns))
        return self


class RetrievalRequest(BaseModel):
    """Discovery request; contains no policy, credential or budget override."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str
    connection_id: str | None = None
    table_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _validate_table_ids(self) -> "RetrievalRequest":
        """Accept only canonical table identities supplied by callers."""
        for table_id in self.table_ids:
            _decode_canonical_table_id(table_id)
        return self


class GraphContext(BaseModel):
    """Authorized subgraph; ready has one partition/revision and relation-ID paths."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str | None
    generation: int | None = Field(default=None, ge=0)
    revision: int | None = Field(default=None, ge=0)
    tables: tuple[TableNode, ...]
    relations: tuple[RelationRecord, ...]
    communities: tuple[CommunityRecord, ...]
    join_paths: tuple[tuple[str, ...], ...]
    status: Literal["ready", "needs_clarification", "empty"]
    clarification: str | None
    truncated: bool
    alternatives: tuple[tuple[str, ...], ...] = ()

    @model_validator(mode="after")
    def _validate_partition_and_copy_members(self) -> "GraphContext":
        """Keep every ready context in one revisioned partition with resolved paths."""
        table_ids = tuple(table.node_id for table in self.tables)
        relation_ids = tuple(relation.relation_id for relation in self.relations)
        _require_unique(table_ids, "Context table node IDs")
        _require_unique(relation_ids, "Context relation IDs")

        if self.status == "ready":
            if self.connection_id is None or self.generation is None or self.revision is None:
                raise ValueError("Ready contexts require a connection, generation, and revision.")
            if not self.tables:
                raise ValueError("Ready contexts require at least one table.")
            if self.clarification is not None:
                raise ValueError("Ready contexts cannot carry a clarification message.")
        elif self.status == "needs_clarification" and not self.clarification:
            raise ValueError("Clarification contexts require a clarification message.")

        if self.tables or self.relations or self.communities or self.join_paths:
            if self.connection_id is None:
                raise ValueError("Contexts with graph members require a connection.")
            if self.generation is None or self.revision is None:
                raise ValueError("Contexts with graph members require a generation and revision.")

        table_refs = {table.ref for table in self.tables}
        if self.connection_id is not None:
            if any(table.ref.connection_id != self.connection_id for table in self.tables):
                raise ValueError("Context tables must belong to its connection.")
            if any(
                relation.source.connection_id != self.connection_id
                or relation.target.connection_id != self.connection_id
                for relation in self.relations
            ):
                raise ValueError("Context relations must belong to its connection.")
        if any(relation.source not in table_refs or relation.target not in table_refs for relation in self.relations):
            raise ValueError("Context relations must reference context tables.")

        relation_id_set = set(relation_ids)
        if self.alternatives and self.status != "needs_clarification":
            raise ValueError("Join alternatives are only offered with a clarification.")
        if any(not path for path in self.alternatives):
            raise ValueError("Join alternatives cannot be empty paths.")
        if any(relation_id not in relation_id_set for path in self.alternatives for relation_id in path):
            raise ValueError("Context join alternatives must reference context relations.")
        if any(relation_id not in relation_id_set for path in self.join_paths for relation_id in path):
            raise ValueError("Context join paths must reference context relations.")
        if any(member_id not in table_ids for community in self.communities for member_id in community.member_ids):
            raise ValueError("Context community members must reference context tables.")
        if any(
            relation_id not in relation_id_set
            for community in self.communities
            for relation_id in community.relation_ids
        ):
            raise ValueError("Context community relations must reference context relations.")

        object.__setattr__(self, "tables", tuple(table.model_copy(deep=True) for table in self.tables))
        object.__setattr__(self, "relations", tuple(relation.model_copy(deep=True) for relation in self.relations))
        object.__setattr__(
            self, "communities", tuple(community.model_copy(deep=True) for community in self.communities)
        )
        return self


class QueryRequest(BaseModel):
    """Original untrusted query; revision is freshness evidence, not authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    connection_id: str
    sql: str
    parameters: tuple[QueryParameter, ...] = ()
    revision: int = Field(ge=0)
    generation: int = Field(ge=0)

    @model_validator(mode="after")
    def _copy_parameters(self) -> "QueryRequest":
        """Detach typed parameters from caller-owned model instances."""
        object.__setattr__(self, "parameters", tuple(parameter.model_copy(deep=True) for parameter in self.parameters))
        return self


class ValidationReport(BaseModel):
    """Informational validation result; execution always revalidates."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    valid: bool
    code: str
    message: str
    normalized_sql: str | None
    references: tuple[ColumnRef, ...]
    output_columns: tuple[str, ...]
    revision: int = Field(ge=0)
    generation: int = Field(ge=0)
    limits: GraphLimits

    @model_validator(mode="after")
    def _copy_members(self) -> "ValidationReport":
        """Detach nested references and limits from caller-owned model instances."""
        object.__setattr__(self, "references", tuple(reference.model_copy(deep=True) for reference in self.references))
        object.__setattr__(self, "limits", self.limits.model_copy(deep=True))
        return self


class ExecutionResult(BaseModel):
    """Release values only after postflight and final authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    row_count: int = Field(ge=0)
    truncated: bool
    revision: int = Field(ge=0)
    generation: int = Field(ge=0)
    duration_ms: float = Field(ge=0)
    job_id: str | None = None
    remote_state: Literal["complete", "cancelled", "unknown"]

    @model_validator(mode="after")
    def _copy_rows(self) -> "ExecutionResult":
        """Detach arbitrary row values before publishing a frozen result."""
        object.__setattr__(self, "rows", deepcopy(self.rows))
        return self


def _require_unique(values: tuple[str, ...], label: str) -> None:
    """Raise a stable validation error when an identifier collection is ambiguous."""
    if len(values) != len(set(values)):
        raise ValueError(f"{label} must be unique.")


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


def _decode_canonical_table_id(value: str) -> TableRef:
    """Validate one table grant/request key and return its physical identity."""
    try:
        return decode_table_id(value)
    except GraphError as exc:
        raise ValueError("Table IDs must use the canonical table identity codec.") from exc


def encode_column_id(ref: ColumnRef) -> str:
    """Encode structured table and path; never split physical names on dots."""
    return _encode_identity("column", (*_table_components(ref.table), list(ref.path)))


def _decode_canonical_column_id(value: str) -> ColumnRef:
    """Validate one column grant key without parsing dotted physical names."""
    try:
        payload = _decode_identity(value, "column")
        if (
            not isinstance(payload, list)
            or len(payload) != 6
            or not all(isinstance(part, str) for part in payload[:5])
            or not isinstance(payload[5], list)
            or not payload[5]
            or not all(isinstance(part, str) for part in payload[5])
        ):
            raise ValueError("column payload must contain table components and a nonempty path")
        column = ColumnRef(
            table=TableRef(
                connection_id=payload[0],
                driver=payload[1],
                database=payload[2],
                schema_name=payload[3],
                table=payload[4],
            ),
            path=tuple(payload[5]),
        )
    except (TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Column IDs must use the canonical column identity codec.") from exc

    if encode_column_id(column) != value:
        raise ValueError("Column IDs must use the canonical column identity codec.")
    return column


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
