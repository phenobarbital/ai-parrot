"""Catalog shapes, validation, and the code-only trusted sentinel."""

from __future__ import annotations

import re
from datetime import datetime
from enum import IntEnum
from typing import Annotated, Any, Final, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


def physical_table_identity(table: str) -> str:
    """Return the comparison identity of a physical table name (case-folded, without ``public.``)."""
    return table.lower().removeprefix("public.")


class Confidentiality(IntEnum):
    """Increasing access clearance."""

    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2
    RESTRICTED = 3


class CatalogGrant(BaseModel):
    """Conjunctive agent filters; None means unrestricted within caller access."""

    model_config = ConfigDict(extra="forbid")

    categories: list[str] | None = None
    data_types: list[str] | None = None
    products: list[str] | None = None
    names: list[str] | None = None
    tenant: str | None = None
    default_category: str | None = None

    def matches(self, entry: CatalogEntry) -> bool:
        """Check every configured filter against an entry.

        ``tenant`` pins the active tenant; global entries (``entry.tenant is None``) stay eligible.
        """
        return (
            (self.categories is None or entry.category in self.categories)
            and (self.data_types is None or entry.data_type in self.data_types)
            and (self.products is None or entry.product in self.products)
            and (self.names is None or entry.name in self.names)
            and (self.tenant is None or entry.tenant is None or entry.tenant == self.tenant)
        )


# This position supports config.py importing CatalogGrant after its DatasourceSpec alias.
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN, DatasourceSpec  # noqa: E402

# Every payload field that `dataset_manager.config` marks as secret.
_SECRET_PAYLOAD_FIELDS = ("dsn", "credentials", "api_key", "access_token")
# Secrets can also hide in free-form mappings such as an iceberg ``catalog_params``.
_SECRET_KEY_RE = re.compile(
    r"(^|[._-])(password|passwd|secret|secret[._-]access[._-]key|access[._-]key([._-]id)?"
    r"|api[._-]?key|token|credentials?)$",
    re.IGNORECASE,
)
_URL_PASSWORD_RE = re.compile(r"://[^/\s:@]*:[^/\s@]+@")
_MODEL_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_-]*")
_TABLE_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$-]*(\.[A-Za-z_][A-Za-z0-9_$-]*){0,2}")


def _holds_secret(value: Any) -> bool:
    """Return True when a nested value names a secret or embeds a password in a URL."""
    if isinstance(value, dict):
        return any(
            (bool(item) and _SECRET_KEY_RE.search(str(key)) is not None) or _holds_secret(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_holds_secret(item) for item in value)
    return isinstance(value, str) and _URL_PASSWORD_RE.search(value) is not None


class SemanticPublication(BaseModel):
    """Trusted payload. Validate a nonempty exact table-to-entry mapping or raise ValueError."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["semantic_model"]
    model: str
    tables: dict[str, str]

    @model_validator(mode="after")
    def _validate_tables(self) -> SemanticPublication:
        """Require a model name and one distinct catalog entry per physical table."""
        if _MODEL_NAME_RE.fullmatch(self.model) is None:
            raise ValueError("Semantic publication model must be an identifier")
        if not self.tables:
            raise ValueError("Semantic publication requires at least one table dependency")
        if any(_TABLE_NAME_RE.fullmatch(table) is None for table in self.tables):
            raise ValueError("Semantic publication table names must be SQL identifiers")
        if any(re.fullmatch(r"\S+", entry_id) is None for entry_id in self.tables.values()):
            raise ValueError("Semantic publication dependencies must be catalog entry ids")
        identities = {physical_table_identity(table) for table in self.tables}
        if len(identities) != len(self.tables) or len(set(self.tables.values())) != len(self.tables):
            raise ValueError("Semantic publication repeats a physical table identity")
        return self


class CatalogEntry(BaseModel):
    """A curated descriptor without persisted credentials."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    entry_id: str | None = None
    name: str
    tenant: str | None = None
    category: str
    data_type: str | None = None
    product: str | None = None
    confidentiality: Confidentiality = Confidentiality.INTERNAL
    description: str | None = None
    payload: Annotated[Union[DatasourceSpec, SemanticPublication], Field(discriminator="kind")]
    connection_env: str | None = None
    tenant_key: str | None = None
    source_tenant: str | None = None
    metadata: dict[str, Any] | None = None
    refreshed_at: datetime | None = None
    is_active: bool = True
    version: int = 1
    owner: str | None = None

    @model_validator(mode="after")
    def _validate_catalog_fields(self) -> CatalogEntry:
        """Validate the M1 naming, secret, and tenant-binding invariants."""
        if re.fullmatch(CATALOG_NAME_PATTERN, self.name) is None:
            raise ValueError("Catalog entry name must be a lowercase identifier without dots")

        if self.connection_env is not None and re.fullmatch(r"^[A-Z][A-Z0-9_]{0,126}$", self.connection_env) is None:
            raise ValueError("connection_env must be an uppercase environment variable name")

        if any(getattr(self.payload, field, None) is not None for field in _SECRET_PAYLOAD_FIELDS) or _holds_secret(
            # "columns" maps column names to types, so a column called "token" is not a secret.
            [
                self.payload.model_dump(),
                {k: v for k, v in (self.metadata or {}).items() if k != "columns"},
                (
                    list(((self.metadata or {}).get("columns") or {}).values())
                    if isinstance((self.metadata or {}).get("columns"), dict)
                    else (self.metadata or {}).get("columns")
                ),
            ]
        ):
            raise ValueError("Catalog payloads cannot persist connection secrets; use connection_env")

        if isinstance(self.payload, SemanticPublication):
            if self.connection_env is not None:
                raise ValueError("connection_env is not allowed on semantic publications")
            if self.entry_id in self.payload.tables.values():
                raise ValueError("A semantic publication cannot depend on itself")

        if self.tenant_key is not None:
            if self.tenant is not None:
                raise ValueError("tenant_key is only allowed on global catalog entries")
            if self.payload.kind not in {"query_slug", "table"}:
                raise ValueError("tenant_key is only allowed for query_slug or table payloads")

        if self.source_tenant is not None and self.payload.kind != "query_slug":
            raise ValueError("source_tenant is only allowed for query_slug payloads")

        return self


class ResolvedEntry(BaseModel):
    """One visible entry under its effective tenant and public name."""

    entry: CatalogEntry
    tenant: str | None
    exposed_name: str


class CatalogAccessDenied(PermissionError):
    """Data access denied without disclosing inaccessible entries."""


class _TrustedInternal:
    """Private marker for explicitly trusted in-process consumers."""


TRUSTED_INTERNAL: Final = _TrustedInternal()
