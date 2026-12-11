"""Hydrate graph documents from wiki, procedure and schema plane pages (FEAT-1008, spec Module 4)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from parrot.knowledge.ontology.federated_store import PlaneUnavailableError
from parrot.knowledge.ontology.schema import MergedOntology, PlaneDef


class HydrationResult(BaseModel):
    """Hydrated rows and their availability outcome, consumed by both callers."""

    rows: list[dict[str, Any]] = Field(default_factory=list)
    degraded: bool = False


class PlanePageResolver:
    """Fill documents whose entity declares a ``plane_ref`` property from page planes."""

    def __init__(self, ontology: MergedOntology, *, base_dir: Path) -> None:
        """Use the `kind in ('wiki', 'schema')` planes of `ontology.planes`, and build the map
        collection -> names of its entity's `plane_ref` properties.

        Relative `store`/`path`/`vault` values resolve against base_dir. Each `wiki` mapping
        is validated as WikiNamespaceConfig (verified: wiki/project.py:188); an invalid one
        raises ValueError here. Nothing is opened here.
        """
        from parrot.knowledge.wiki.project import WikiNamespaceConfig

        self.logger = logging.getLogger(__name__)
        self._base_dir = Path(base_dir)
        self._planes: dict[str, PlaneDef] = {
            name: plane for name, plane in ontology.planes.items() if plane.kind in ("wiki", "schema")
        }
        self._handles: dict[str, Any] = {}
        self._open_lock = asyncio.Lock()
        self._ref_props: dict[str, list[str]] = {}
        self._wiki_configs: dict[str, Any] = {}
        self._schema_dirs: dict[str, Path] = {}
        for name, plane in self._planes.items():
            if plane.kind == "schema":
                plane_dir = Path(plane.path or "").expanduser()
                self._schema_dirs[name] = plane_dir if plane_dir.is_absolute() else self._base_dir / plane_dir

        for entity in ontology.entities.values():
            if entity.collection is None:
                continue
            names = [
                name
                for property_group in entity.properties
                for name, property_def in property_group.items()
                if property_def.type == "plane_ref"
            ]
            if names:
                self._ref_props.setdefault(entity.collection, []).extend(names)

        for name, plane in self._planes.items():
            if plane.kind != "wiki":
                continue
            try:
                self._wiki_configs[name] = WikiNamespaceConfig.model_validate(plane.wiki)
            except ValueError as exc:
                raise ValueError(f"invalid wiki plane {name!r}: {exc}") from exc

    async def _open(self, name: str) -> Any:
        """Open (once, even under concurrent turns) and return the read-only page source of a plane."""
        async with self._open_lock:
            handle = self._handles.get(name)
            if handle is None:
                handle = await self._open_plane(name)
                self._handles[name] = handle
            return handle

    async def _open_plane(self, name: str) -> Any:
        """Open the read-only page source of one plane."""
        plane = self._planes[name]
        if plane.kind == "wiki":
            from parrot.knowledge.wiki.federation import open_namespace_store

            handle, _ = await open_namespace_store(
                name,
                self._wiki_configs[name],
                base_dir=self._base_dir,
                read_only=True,
            )
        else:
            from parrot.knowledge.wiki.schema.service import SchemaPlaneService

            handle = SchemaPlaneService.from_dir(self._schema_dirs[name], read_only=True)

        return handle

    async def _read_page(self, name: str, ref: str) -> dict[str, Any] | None:
        """Use one ``get_page(ref, include_body=True)`` path for every plane kind."""
        handle = await self._open(name)
        plane = self._planes[name]
        store = handle if plane.kind == "wiki" else handle.store
        page = await store.get_page(ref, include_body=True)
        if page is not None or plane.kind == "wiki":
            return page

        try:
            found = await handle.lookup(ref)
        except KeyError:
            return None
        if isinstance(found, list):
            if not found:
                return None
            raise PlaneUnavailableError(f"schema reference {ref!r} in plane {name!r} is ambiguous: {found}")
        return await store.get_page(found.page_id, include_body=True)

    async def hydrate(self, rows: list[dict[str, Any]]) -> HydrationResult:
        """Return copied rows with plane content and an explicit degradation flag.

        A row is considered when its `_id` ('<collection>/<key>') belongs to a collection
        with a `plane_ref` property, that property holds a str, and `body` is absent or
        empty. The value is split with split_namespaced_id (verified: wiki/context.py:55);
        a value with no plane part is an error.

        kind 'wiki': open once with open_namespace_store(..., read_only=True)
          (verified: wiki/federation.py:368).
        kind 'schema': open once with SchemaPlaneService.from_dir(path, read_only=True)
          (verified: wiki/schema/service.py:72) and use its PUBLIC .store (:85).

        Both kinds use one get_page(ref, include_body=True) path (wiki/store.py:940).
        Canonical schema page ids need no lookup or rendering. If get_page does not find
        a schema shorthand, call service.lookup(ref) solely to resolve its page_id, then
        get_page(page_id). An ambiguous list or missing page is an error. LookupResult
        has page_id but no title/body (schema/models.py:60); do not render it. The stored
        schema page already contains DDL, columns and relations (schema/render.py:142-160).
        Read title/body with row.get(); use summary when body is empty. Schema, procedure
        and ordinary wiki pages share this field projection and non-overwrite policy.

        Sets title and body, and source = the reference; never overwrites a non-empty
        field. Unknown plane name, missing page, or a failing required plane →
        PlaneUnavailableError. FileNotFoundError and StalePlaneError from the opener count
        as a failing plane. A failing optional plane leaves its content fields unchanged,
        adds page_unavailable=True and sets HydrationResult.degraded=True for the batch.
        A successful batch returns degraded=False. No input row is mutated.
        """
        from parrot.knowledge.wiki.context import split_namespaced_id

        hydrated_rows = [dict(row) for row in rows]
        degraded = False

        for row in hydrated_rows:
            document_id = row.get("_id")
            if not isinstance(document_id, str) or "/" not in document_id or row.get("body"):
                continue
            collection = document_id.split("/", 1)[0]
            ref_properties = self._ref_props.get(collection, ())
            value = next((row.get(name) for name in ref_properties if isinstance(row.get(name), str)), None)
            if value is None:
                continue

            plane_name, ref = split_namespaced_id(value)
            if plane_name is None:
                raise PlaneUnavailableError(f"plane reference {value!r} has no plane name")
            plane = self._planes.get(plane_name)
            if plane is None:
                raise PlaneUnavailableError(f"unknown page plane {plane_name!r} in reference {value!r}")

            try:
                page = await self._read_page(plane_name, ref)
                if page is None:
                    raise PlaneUnavailableError(f"page {ref!r} was not found in plane {plane_name!r}")
            except Exception as exc:
                if plane.required:
                    if isinstance(exc, PlaneUnavailableError):
                        raise
                    raise PlaneUnavailableError(f"required page plane {plane_name!r} is unavailable: {exc}") from exc
                row["page_unavailable"] = True
                degraded = True
                continue

            if not row.get("title"):
                row["title"] = page.get("title")
            if not row.get("body"):
                row["body"] = page.get("body") or page.get("summary")
            if not row.get("source"):
                row["source"] = value

        return HydrationResult(rows=hydrated_rows, degraded=degraded)

    async def close(self) -> None:
        """Close each opened backing store exactly once, including schema service.store."""
        while self._handles:
            name, handle = self._handles.popitem()
            store = handle if self._planes[name].kind == "wiki" else handle.store
            close = getattr(store, "close", None)
            if close is None:
                continue
            try:
                await close()
            except Exception as exc:
                self.logger.warning("Failed to close page plane %s: %s", name, exc)
