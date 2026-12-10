"""Metadata-only catalog refresh through existing datasource adapters."""

from __future__ import annotations

from typing import Any

from parrot.tools.dataset_manager.tool import DatasetManager

from .catalog import CatalogView
from .models import CatalogEntry, ResolvedEntry


async def refresh_metadata(entry: CatalogEntry, *, tenant: str | None = None) -> dict[str, Any]:
    """Read source schema in a private manager; fail without persisting partial results."""
    if entry.tenant_key and tenant is None:
        raise ValueError("A tenant is required to refresh a global template")

    resolved = ResolvedEntry(entry=entry, tenant=entry.tenant or tenant, exposed_name=entry.name)
    descriptors = CatalogView(entries=(resolved,)).datasources()
    if not descriptors:
        raise ValueError("The catalog source could not be resolved")

    descriptor = descriptors[0]
    manager = DatasetManager()
    try:
        names = await manager.replay_datasources(descriptors)
        if not names:
            raise ValueError("The catalog source did not register")
        registered = manager.get_dataset_entry(names[0])
        if registered is None or registered.source is None:
            raise ValueError("The catalog source is unavailable")
        try:
            columns = await registered.source.prefetch_schema()
        except Exception:  # noqa: BLE001 - driver errors can quote the DSN
            raise ValueError("The catalog source schema could not be read") from None
        # Query-slug sources swallow failures and return {}; saving that would erase a good snapshot.
        if not columns:
            raise ValueError("The catalog source schema could not be read")
        return {"columns": columns, "kind": descriptor.kind, "source": descriptor.name}
    finally:
        await manager.cleanup()
