"""Catalog shapes, validation, and the code-only trusted sentinel."""

from __future__ import annotations

import re
from datetime import datetime
from enum import IntEnum
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, model_validator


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
from parrot.tools.dataset_manager.config import DatasourceSpec  # noqa: E402

# Every payload field that `dataset_manager.config` marks as secret.
_SECRET_PAYLOAD_FIELDS = ("dsn", "credentials", "api_key", "access_token")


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
    payload: DatasourceSpec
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
        if re.fullmatch(r"^[a-z][a-z0-9_-]{0,62}$", self.name) is None:
            raise ValueError("Catalog entry name must be a lowercase identifier without dots")

        if self.connection_env is not None and re.fullmatch(r"^[A-Z][A-Z0-9_]{0,126}$", self.connection_env) is None:
            raise ValueError("connection_env must be an uppercase environment variable name")

        if any(getattr(self.payload, field, None) is not None for field in _SECRET_PAYLOAD_FIELDS):
            raise ValueError("Catalog payloads cannot persist connection secrets; use connection_env")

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
