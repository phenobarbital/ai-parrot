"""QuerysourceToolkit configuration model (FEAT-593)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from parrot.datacatalog.models import CatalogGrant


class QuerysourceToolkitConfig(BaseModel):
    """Operator-facing Querysource configuration; ``programs`` is the tenant scope."""

    model_config = ConfigDict(extra="forbid")
    programs: list[str] | None = Field(default=None, description="Allowed program slugs (tenants); empty = all")
    allow_write: bool = False
    allow_raw_sql: bool = False
    allow_external_sources: bool = True
    include_sql: bool = True
    max_rows: int = 200
    forced_conditions: dict[str, Any] | None = None
    dsn: str | None = Field(default=None, json_schema_extra={"x-secret": True})
    multiquery_timeout: float = 600.0
    data_catalog: CatalogGrant | None = None
    allow_uncataloged: bool = False

    @model_validator(mode="after")
    def _validate_catalog_migration(self) -> QuerysourceToolkitConfig:
        """Keep the uncatalogued migration exception bounded to explicit programs."""
        if self.allow_uncataloged and not self.programs:
            raise ValueError("allow_uncataloged requires configured programs")
        return self
