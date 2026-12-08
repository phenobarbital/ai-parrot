"""Async catalog persistence contracts and an isolated in-memory implementation."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable
from uuid import uuid4

from .models import CatalogEntry, CatalogGrant


class CatalogVersionConflict(ValueError):
    """A conditional update observed a different stored version."""


@runtime_checkable
class CatalogStore(Protocol):
    """Persistence boundary for curated catalog entries."""

    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Return one row or None."""
        ...

    async def list(
        self,
        *,
        tenants: Iterable[str] | None,
        grant: CatalogGrant | None = None,
        include_inactive: bool = False,
        guards_only: bool = False,
    ) -> list[CatalogEntry]:
        """Global entries plus the entries of ``tenants`` (``None`` = every tenant, superuser
        listing only), filtered by ``grant`` in the store. No clearance filtering here.

        ``guards_only`` keeps only rows that restrict access to other entries: query slugs and
        shared rows with a tenant filter."""
        ...

    async def save(
        self,
        entry: CatalogEntry,
        *,
        expected_version: int | None = None,
    ) -> CatalogEntry:
        """Insert (``entry_id`` None) or update; bumps ``version``. Raises
        ``CatalogVersionConflict`` on a version mismatch, ``ValueError`` on a duplicate
        ``(tenant, name)``."""
        ...

    async def delete(self, entry_id: str) -> bool:
        """Delete an existing row and report whether it existed."""
        ...


class InMemoryCatalogStore:
    """Copy-on-read/write store with the same uniqueness and version rules as Pg."""

    def __init__(self) -> None:
        """Initialize an empty in-memory catalog store."""
        self._entries: dict[str, CatalogEntry] = {}

    def _has_name_collision(
        self,
        *,
        tenant: str | None,
        name: str,
        exclude_entry_id: str | None = None,
    ) -> bool:
        """Return True when another stored entry already holds ``(tenant, name)``."""
        return any(
            existing.entry_id != exclude_entry_id and existing.tenant == tenant and existing.name == name
            for existing in self._entries.values()
        )

    async def get(self, entry_id: str) -> CatalogEntry | None:
        """Return an independent copy of the stored row, or ``None`` if absent."""
        stored = self._entries.get(entry_id)
        return stored.model_copy(deep=True) if stored is not None else None

    async def list(
        self,
        *,
        tenants: Iterable[str] | None,
        grant: CatalogGrant | None = None,
        include_inactive: bool = False,
        guards_only: bool = False,
    ) -> list[CatalogEntry]:
        """Apply namespace, grant, and active filters without clearance decisions."""
        allowed_tenants = None if tenants is None else set(tenants)
        matched: list[CatalogEntry] = []
        for stored in self._entries.values():
            if not include_inactive and not stored.is_active:
                continue
            if allowed_tenants is not None and stored.tenant is not None and stored.tenant not in allowed_tenants:
                continue
            if grant is not None and not grant.matches(stored):
                continue
            if guards_only and not (
                stored.payload.kind == "query_slug" or (stored.tenant is None and stored.tenant_key is not None)
            ):
                continue
            matched.append(stored)
        matched.sort(key=lambda item: (item.name, item.tenant is not None, item.tenant or "", item.entry_id or ""))
        return [item.model_copy(deep=True) for item in matched]

    async def save(
        self,
        entry: CatalogEntry,
        *,
        expected_version: int | None = None,
    ) -> CatalogEntry:
        """Enforce uniqueness and atomic version semantics in memory.

        Inserts when ``entry.entry_id`` is ``None`` (assigning a UUID and ``version=1``)
        and updates an existing entry otherwise (incrementing ``version`` by 1).
        """
        if entry.entry_id is None:
            if expected_version is not None:
                raise ValueError("expected_version cannot be used when inserting a new catalog entry")
            if self._has_name_collision(tenant=entry.tenant, name=entry.name):
                raise ValueError(f"Catalog entry {entry.name!r} already exists for tenant {entry.tenant!r}")
            new_id = str(uuid4())
            stored = entry.model_copy(deep=True, update={"entry_id": new_id, "version": 1})
            self._entries[new_id] = stored
            return stored.model_copy(deep=True)

        existing = self._entries.get(entry.entry_id)
        if existing is None:
            raise ValueError(f"Catalog entry {entry.entry_id!r} does not exist")
        if expected_version is not None and existing.version != expected_version:
            raise CatalogVersionConflict(
                f"Catalog entry {entry.entry_id!r} version conflict "
                f"(expected {expected_version}, found {existing.version})"
            )
        if self._has_name_collision(
            tenant=entry.tenant,
            name=entry.name,
            exclude_entry_id=entry.entry_id,
        ):
            raise ValueError(f"Catalog entry {entry.name!r} already exists for tenant {entry.tenant!r}")
        updated = entry.model_copy(deep=True, update={"version": existing.version + 1})
        self._entries[entry.entry_id] = updated
        return updated.model_copy(deep=True)

    async def delete(self, entry_id: str) -> bool:
        """Delete exactly the requested entry and report whether it existed."""
        return self._entries.pop(entry_id, None) is not None
