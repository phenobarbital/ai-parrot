"""DatasetManager configuration (FEAT-593): persisted datasource descriptors."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SECRET = {"x-secret": True}
FILE_SUFFIXES = (".csv", ".xls", ".xlsx", ".xlsm", ".xlsb", ".parquet")
# A dataset context name: lowercase, starts with a letter (vault dotted paths read digits as list indexes).
CONTEXT_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,63}$"
# Catalog entry name grammar, shared by semantic aliases and catalog references.
CATALOG_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,62}$"
# ``SemanticQuery`` fields an agent may default; ``model`` and SQL are never accepted.
_SEMANTIC_QUERY_KEYS = frozenset(
    {"metrics", "dimensions", "time_dimensions", "filters", "order_by", "limit", "offset", "timezone", "saved_query"}
)


class _DatasourceBase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    description: str | None = None
    metadata: dict[str, Any] | None = None
    is_active: bool = True


class QuerySlugDatasource(_DatasourceBase):
    kind: Literal["query_slug"]
    slug: str
    permanent_filter: dict[str, Any] | None = None


class SqlDatasource(_DatasourceBase):
    kind: Literal["sql"]
    sql: str
    driver: str
    dsn: str | None = Field(default=None, json_schema_extra=_SECRET)
    credentials: dict[str, Any] | None = Field(default=None, json_schema_extra=_SECRET)


class TableDatasource(_DatasourceBase):
    kind: Literal["table"]
    table: str
    driver: str
    dsn: str | None = Field(default=None, json_schema_extra=_SECRET)
    credentials: dict[str, Any] | None = Field(default=None, json_schema_extra=_SECRET)
    strict_schema: bool = True
    permanent_filter: dict[str, Any] | None = None
    allowed_columns: list[str] | None = None


class FileDatasource(_DatasourceBase):
    kind: Literal["file"]
    path: str
    delta_path: str | None = None

    @field_validator("path")
    @classmethod
    def _validate_suffix(cls, value: str) -> str:
        suffix = Path(value).suffix.lower()
        if suffix not in FILE_SUFFIXES:
            raise ValueError(f"Unsupported file suffix {suffix!r}; must be one of {FILE_SUFFIXES}")
        return value

    @model_validator(mode="after")
    def _validate_delta_path(self) -> "FileDatasource":
        if self.delta_path is not None and not self.is_parquet:
            raise ValueError("delta_path is only allowed for .parquet files")
        return self

    @property
    def is_parquet(self) -> bool:
        return Path(self.path).suffix.lower() == ".parquet"

    @property
    def effective_delta_path(self) -> str:
        return self.delta_path or str(Path(self.path).with_suffix(".delta"))


class AirtableDatasource(_DatasourceBase):
    kind: Literal["airtable"]
    base_id: str
    table: str
    view: str | None = None
    api_key: str | None = Field(default=None, json_schema_extra=_SECRET)


class SmartsheetDatasource(_DatasourceBase):
    kind: Literal["smartsheet"]
    sheet_id: str
    access_token: str | None = Field(default=None, json_schema_extra=_SECRET)


class IcebergDatasource(_DatasourceBase):
    kind: Literal["iceberg"]
    table_id: str
    catalog_params: dict[str, Any]
    factory: str = "pandas"
    credentials: dict[str, Any] | None = Field(default=None, json_schema_extra=_SECRET)
    dsn: str | None = Field(default=None, json_schema_extra=_SECRET)


class MongoDatasource(_DatasourceBase):
    kind: Literal["mongo"]
    collection: str
    database: str
    credentials: dict[str, Any] | None = Field(default=None, json_schema_extra=_SECRET)
    dsn: str | None = Field(default=None, json_schema_extra=_SECRET)
    required_filter: bool = True


class DeltaTableDatasource(_DatasourceBase):
    kind: Literal["deltatable"]
    path: str
    table_name: str | None = None
    mode: str = "error"
    credentials: dict[str, Any] | None = Field(default=None, json_schema_extra=_SECRET)


class SemanticRequirement(BaseModel):
    """Agent request. Forbid extras and unsupported query keys. Raise ValueError on malformed input."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["semantic"]
    name: str
    catalog_ref: str
    default_query: dict[str, Any] | None = None

    @field_validator("name", "catalog_ref")
    @classmethod
    def _validate_identifier(cls, value: str) -> str:
        if re.fullmatch(CATALOG_NAME_PATTERN, value) is None:
            raise ValueError("Semantic aliases and references must be lowercase identifiers without dots")
        return value

    @field_validator("default_query")
    @classmethod
    def _validate_default_keys(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        unsupported = sorted(set(value or {}) - _SEMANTIC_QUERY_KEYS)
        if unsupported:
            raise ValueError(f"Unsupported default_query key(s): {', '.join(unsupported)}")
        return value


DatasourceSpec = Annotated[
    Union[
        QuerySlugDatasource,
        SqlDatasource,
        TableDatasource,
        FileDatasource,
        AirtableDatasource,
        SmartsheetDatasource,
        IcebergDatasource,
        MongoDatasource,
        DeltaTableDatasource,
    ],
    Field(discriminator="kind"),
]

# Imported after DatasourceSpec so parrot.datacatalog.models can define CatalogGrant first and import DatasourceSpec.
from parrot.datacatalog.models import CatalogGrant  # noqa: E402


class DatasetManagerConfig(BaseModel):
    """Constructor flags, optional catalog grant, and datasource lists."""

    model_config = ConfigDict(extra="forbid")
    df_prefix: str = "df"
    generate_guide: bool = True
    include_summary_stats: bool = False
    auto_detect_types: bool = True
    usage_rules: str | None = None
    # Semantic requirements are accepted here only: DatasourceSpec and ``contexts`` stay physical.
    datasources: list[
        Annotated[Union[DatasourceSpec, SemanticRequirement], Field(discriminator="kind")]
    ] = Field(default_factory=list)
    # FEAT-949: named dataset contexts; each is activated per user session, never replayed at build time.
    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)
    # FEAT-988: declarative catalog grant resolved per caller on the session-owned manager.
    data_catalog: CatalogGrant | None = None

    @model_validator(mode="after")
    def _validate_unique_names(self) -> "DatasetManagerConfig":
        seen: dict[str, int] = {}
        for source in self.datasources:
            seen[source.name] = seen.get(source.name, 0) + 1
        duplicates = sorted(name for name, count in seen.items() if count > 1)
        if duplicates:
            raise ValueError(f"Duplicate datasource name(s): {', '.join(duplicates)}")
        return self

    @model_validator(mode="after")
    def _validate_catalog_without_contexts(self) -> "DatasetManagerConfig":
        """Context profiles are not catalog-governed, so they cannot accompany a ``data_catalog``."""
        if self.data_catalog is not None and self.contexts:
            raise ValueError("contexts cannot be combined with data_catalog")
        return self

    @model_validator(mode="after")
    def _validate_contexts(self) -> "DatasetManagerConfig":
        """Reject invalid context names and duplicate datasource names within a context.

        Names may repeat across contexts and may repeat a base ``datasources`` name.

        Raises:
            ValueError: If a context name is invalid or contains duplicate datasource names.
        """
        for name, sources in self.contexts.items():
            if re.fullmatch(CONTEXT_NAME_PATTERN, name) is None:
                raise ValueError(f"Invalid dataset context name: {name!r}")
            seen: dict[str, int] = {}
            for source in sources:
                seen[source.name] = seen.get(source.name, 0) + 1
            duplicates = sorted(source_name for source_name, count in seen.items() if count > 1)
            if duplicates:
                raise ValueError(f"Duplicate datasource name(s) in context '{name}': {', '.join(duplicates)}")
        return self
