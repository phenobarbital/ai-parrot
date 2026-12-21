"""Worker-local public catalog snapshots (FEAT-1034, spec §2).

One :class:`CatalogSnapshotCache` per application worker publishes verified
public ``query_slug`` frames resolved through an anonymous catalog view and
staged on a private manager. Publication never touches the live manager and
never leaves this process.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator

from parrot.datacatalog.caller import CallerScope
from parrot.datacatalog.models import Confidentiality
from parrot.tools.dataset_manager.config import CATALOG_NAME_PATTERN

if TYPE_CHECKING:
    from parrot.tools.dataset_manager.tool import DatasetManager


class DatasetCachePolicy(BaseModel):
    """Validate the trusted §2 policy. Reject extra fields and invalid intervals at configuration."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    scope: Literal["application"] = "application"
    preload: bool = True
    refresh_interval: int = Field(default=3600, ge=0)
    retry_interval: int = Field(default=300, gt=0)
    load_timeout_seconds: float = Field(default=30.0, gt=0)
    copy_on_write: bool = True
    stale_if_error: bool = True
    max_stale_seconds: int = Field(default=3600, ge=0)
    source_revisions: dict[str, str] = Field(default_factory=dict)
    exclude_entries: frozenset[str] = Field(default_factory=frozenset)
    """Catalog entry names excluded from shared snapshots; sessions fetch them lazily.

    Borrowers must declare the same set as the owner.
    """

    @field_validator("exclude_entries")
    @classmethod
    def _validate_exclude_entries(cls, value: frozenset[str]) -> frozenset[str]:
        """Validate catalog names and retain an immutable set.

        Raises:
            ValueError: If an entry name fails the catalog name pattern.
        """
        for name in sorted(value):
            if re.fullmatch(CATALOG_NAME_PATTERN, name) is None:
                raise ValueError(f"Invalid catalog entry name in exclude_entries: {name!r}")
        return frozenset(value)

    @field_validator("source_revisions")
    @classmethod
    def _validate_source_revisions(cls, value: dict[str, str]) -> dict[str, str]:
        """Reject blank revisions and snapshot the trusted mapping against later mutation."""
        for entry_id, revision in value.items():
            if not isinstance(entry_id, str) or not entry_id.strip():
                raise ValueError("source_revisions keys must be nonblank catalog entry IDs")
            if not isinstance(revision, str) or not revision.strip():
                raise ValueError("source_revisions revisions must be nonblank strings")
        return dict(value)


@dataclass(frozen=True)
class _SnapshotVersion:
    """One immutable published frame with independent column metadata.

    ``frame_safe`` is the immutable safety verdict computed once at publication:
    True when no cell holds a nested mutable Python object, so adopters never
    rescan the frame (spec §2, M2 step 3).
    """

    frame: pd.DataFrame
    column_metadata: dict[str, dict[str, Any]]
    generation: int
    loaded_at: float
    due_at: float
    frame_safe: bool


@dataclass
class _SnapshotRecord:
    """Desired state plus the current version of one published key."""

    descriptor: dict[str, Any]
    exposed_name: str
    entry_id: str
    revision: str | None
    version: _SnapshotVersion | None = None
    pins: int = 0
    stale_since: float | None = None
    retry_at: float | None = None
    last_error: str | None = None


def _jsonable(value: Any) -> bool:
    """Return True when ``value`` round-trips through canonical JSON."""
    try:
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return False
    return True


def _canonical_fingerprint(parts: dict[str, Any]) -> str | None:
    """Hash the canonical §2 identity inputs; unrepresentable keys bypass sharing."""
    try:
        serialized = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return None
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _grant_identity(grant: Any) -> tuple[Any, ...] | None:
    """Return the canonical grant tuple shared by publisher and adopter fingerprints."""
    if grant is None:
        return None
    return (
        tuple(sorted(grant.categories)) if grant.categories is not None else None,
        tuple(sorted(grant.data_types)) if grant.data_types is not None else None,
        tuple(sorted(grant.products)) if grant.products is not None else None,
        tuple(sorted(grant.names)) if grant.names is not None else None,
        grant.tenant,
    )


def _snapshot_fingerprint_parts(
    *,
    scope: str,
    grant: Any,
    entry_id: str,
    exposed_name: str,
    catalog_tenant: str | None,
    source_tenant: str | None,
    slug: str,
    revision: str | None,
    version: Any,
    permanent_filter: dict[str, Any],
) -> dict[str, Any]:
    """Build the exact canonical §2 identity fields shared by publisher and adopter.

    Both the owner cache (:meth:`CatalogSnapshotCache._eligible_descriptors`) and the
    adopting manager (:meth:`DatasetManager._snapshot_binding_fingerprint`) derive the
    fingerprint from this one builder, so a matching trusted binding always hashes to
    the same key and a mismatched one never collides.
    """
    return {
        "namespace": scope,
        "grant": _grant_identity(grant),
        "entry_id": entry_id,
        "exposed_name": exposed_name,
        "catalog_tenant": catalog_tenant,
        "source_tenant": source_tenant,
        "slug": slug,
        "revision": revision,
        "version": version,
        "permanent_filter": permanent_filter,
        "allowed_columns": None,
        "computation": "replay",
    }


class CatalogSnapshotCache:
    """Own public data within one application worker. # shortcut: process-local, revisit for cross-worker sharing."""

    def __init__(self, policy: DatasetCachePolicy) -> None:
        """Start empty. Bind one trusted owner on the first refresh and reject mismatched publishers."""
        if not isinstance(policy, DatasetCachePolicy):
            raise TypeError("policy must be a DatasetCachePolicy")
        self.policy = policy
        self.logger = logging.getLogger(__name__)
        self._owner: DatasetManager | None = None
        self._records: dict[str, _SnapshotRecord] = {}
        self._inflight: dict[str, asyncio.Task[None]] = {}
        self._jobs: set[asyncio.Task[Any]] = set()
        self._generation = 0
        self._closed = False
        self._clock = time.monotonic
        self._resolving: asyncio.Task[frozenset[str]] | None = None
        self._resolved_at: float | None = None
        self._resolved_generation: Any = None
        self._resolve_retry_at: float | None = None

    def _owner_catalog(self, manager: DatasetManager) -> Any:
        """Return the bound owner's catalog, rejecting mismatched publishers."""
        if self._closed:
            raise RuntimeError("catalog snapshot cache is closed")
        if self._owner is None:
            self._owner = manager
        elif self._owner is not manager:
            raise RuntimeError("catalog snapshot cache already has a trusted owner")
        catalog = getattr(manager, "data_catalog", None)
        if catalog is None:
            raise RuntimeError("catalog snapshot owner has no data catalog")
        return catalog

    def _eligible_descriptors(self, view: Any, grant: Any) -> dict[str, tuple[dict[str, Any], str, str | None]]:
        """Keep allowlisted public query_slug descriptors with a representable identity.

        Excluded catalog names are skipped and any obsolete record is withdrawn by refresh.
        """
        eligible: dict[str, tuple[dict[str, Any], str, str | None]] = {}
        for resolved in view.entries:
            entry = resolved.entry
            payload = entry.payload
            if payload.kind != "query_slug" or entry.confidentiality != Confidentiality.PUBLIC:
                continue
            if entry.tenant_key is not None or entry.connection_env is not None:
                continue
            if not _jsonable(payload.permanent_filter or {}):
                continue  # unrepresentable identities bypass sharing
            if entry.name in self.policy.exclude_entries:
                continue
            entry_id = entry.entry_id or f"name:{entry.name}"
            revision = self.policy.source_revisions.get(entry_id)
            if entry_id in self.policy.source_revisions and revision is None:
                continue
            metadata = dict(payload.metadata or {})
            descriptor = {
                "kind": "query_slug",
                "name": resolved.exposed_name,
                "slug": payload.slug,
                "permanent_filter": dict(payload.permanent_filter or {}),
                "description": payload.description,
                "metadata": metadata,
                "is_active": bool(payload.is_active),
            }
            fingerprint = _canonical_fingerprint(
                _snapshot_fingerprint_parts(
                    scope=self.policy.scope,
                    grant=grant,
                    entry_id=entry_id,
                    exposed_name=resolved.exposed_name,
                    catalog_tenant=resolved.tenant,
                    source_tenant=entry.source_tenant,
                    slug=payload.slug,
                    revision=revision,
                    version=entry.version,
                    permanent_filter=descriptor["permanent_filter"],
                )
            )
            if fingerprint is None:
                continue
            eligible[fingerprint] = (descriptor, entry_id, revision)
        return eligible

    async def _resolve_public_view(self, catalog: Any) -> Any:
        """Resolve anonymously in a clean context with only the grant-pinned tenant if present."""
        grant = getattr(catalog, "grant", None)
        tenants = (grant.tenant,) if grant is not None and grant.tenant is not None else ()
        view = await catalog.resolve(CallerScope.anonymous_caller(tenants))
        if not isinstance(view.entries, tuple):
            raise RuntimeError("catalog snapshot resolution returned an invalid view")
        return view

    async def _load_key(self, key: str, generation: int) -> None:
        """Stage one descriptor on a private manager and swap it in when still current."""
        record = self._records.get(key)
        if record is None:
            return
        try:
            from parrot.tools.dataset_manager.tool import DatasetManager

            staging = DatasetManager(generate_guide=False)
            await staging.replay_datasources([dict(record.descriptor)])
            entry = staging._datasets.get(record.exposed_name)
            if entry is None:
                raise RuntimeError("staged replay registered no dataset")
            frame = await entry.materialize()
            if not isinstance(frame, pd.DataFrame):
                raise RuntimeError("staged fetch returned no DataFrame")
            column_metadata = {name: dict(info) for name, info in entry._column_metadata.items()}
            # Compute the immutable safety verdict once, before the version is published:
            # adopters read it instead of rescanning every object column per adoption.
            frame_safe = DatasetManager._snapshot_frame_is_safe(frame)
        except Exception as exc:  # noqa: BLE001 - one failed entry never blocks the others
            self.logger.warning("Catalog snapshot load failed for one public entry: %s", type(exc).__name__)
            current = self._records.get(key)
            if current is not None and not self._closed and generation == self._generation:
                now = self._clock()
                if current.version is not None and current.stale_since is None:
                    current.stale_since = now
                current.retry_at = now + self.policy.retry_interval
                current.last_error = type(exc).__name__
            return
        finally:
            self._inflight.pop(key, None)

        if self._closed or generation != self._generation:
            return  # fence a late obsolete completion
        current = self._records.get(key)
        if current is None:
            return
        now = self._clock()
        interval = self.policy.refresh_interval
        current.version = _SnapshotVersion(
            frame=frame,
            column_metadata=column_metadata,
            generation=generation,
            loaded_at=now,
            due_at=now + interval if interval > 0 else math.inf,  # a zero interval disables polling
            frame_safe=frame_safe,
        )
        current.stale_since = None
        current.retry_at = None
        current.last_error = None

    def _start_load(self, key: str) -> None:
        """Shield one load per key from waiter cancellation."""
        if key in self._inflight or self._closed:
            return
        record = self._records.get(key)
        if record is None:
            return
        task = asyncio.ensure_future(self._load_key(key, self._generation))
        self._inflight[key] = task
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    def _expired(self, version: _SnapshotVersion, now: float) -> bool:
        """Return True once ``version`` is past its declared stale limit. Stale age starts at the due time."""
        stale_age = now - version.due_at
        if stale_age < 0:
            return False
        return not (self.policy.stale_if_error and stale_age < self.policy.max_stale_seconds)

    def _schedule_load(self, key: str, record: _SnapshotRecord, now: float) -> None:
        """Withdraw a version past its stale limit, then start a due load unless a retry is still pending."""
        if record.version is not None and self._expired(record.version, now):
            record.version = None  # the stale copy expired at the declared limit
        if record.retry_at is not None and now < record.retry_at:
            return  # a failed load waits retry_interval instead of hitting the source on every pass
        if record.version is None or now >= record.version.due_at:
            self._start_load(key)

    def _resolution_due(self, now: float) -> bool:
        """Return True when the owner's public view must be resolved again.

        A failed resolution retries after ``retry_interval``. An invalidation of the owner's catalog
        re-resolves on the next pass. Otherwise the view is re-resolved every ``refresh_interval``;
        zero disables polling.
        """
        if self._resolve_retry_at is not None:
            return now >= self._resolve_retry_at
        if self._resolved_at is None:
            return False  # the owner's first refresh has not resolved yet
        catalog = getattr(self._owner, "data_catalog", None)
        if catalog is not None and getattr(catalog, "generation", None) != self._resolved_generation:
            return True
        if self.policy.refresh_interval == 0:
            return False
        return now >= self._resolved_at + self.policy.refresh_interval

    async def _resolve_due(self) -> None:
        """Run (or join) one re-resolution of the owner's public view when it is due."""
        task = self._resolving
        if task is None or task.done():
            owner = self._owner
            if owner is None or not self._resolution_due(self._clock()):
                return
            task = asyncio.ensure_future(self.refresh(owner))
            self._resolving = task
            self._jobs.add(task)
            task.add_done_callback(self._jobs.discard)
        (outcome,) = await asyncio.gather(asyncio.shield(task), return_exceptions=True)
        if isinstance(outcome, Exception):
            self.logger.warning("Catalog snapshot re-resolution failed: %s", type(outcome).__name__)
            self._resolve_retry_at = self._clock() + self.policy.retry_interval

    async def refresh(self, manager: DatasetManager) -> frozenset[str]:
        """Publish verified public entries only. Retain eligible stale rows within their limit and fence revocations.

        A failed resolution keeps the current records and retries after ``retry_interval``.
        """
        catalog = self._owner_catalog(manager)
        generation = getattr(catalog, "generation", None)  # read first: an invalidation mid-resolve re-resolves
        try:
            view = await self._resolve_public_view(catalog)
        except Exception as exc:  # noqa: BLE001 - block adoption on resolution failure
            self.logger.warning("Catalog snapshot resolution failed: %s", type(exc).__name__)
            self._resolve_retry_at = self._clock() + self.policy.retry_interval
            return frozenset(self._records)

        now = self._clock()
        self._resolved_at = now
        self._resolved_generation = generation
        self._resolve_retry_at = None
        eligible = self._eligible_descriptors(view, getattr(catalog, "grant", None))
        for key in list(self._records):
            if key not in eligible:
                # Drop withdrawn or changed keys immediately.
                del self._records[key]
        for key, (descriptor, entry_id, revision) in eligible.items():
            record = self._records.get(key)
            if record is None:
                record = _SnapshotRecord(
                    descriptor=descriptor,
                    exposed_name=str(descriptor["name"]),
                    entry_id=entry_id,
                    revision=revision,
                )
                self._records[key] = record
            else:
                record.descriptor = descriptor
                record.exposed_name = str(descriptor["name"])
                record.entry_id = entry_id
                record.revision = revision
            self._schedule_load(key, record, now)
        return frozenset(self._records)

    async def run_due(self) -> None:
        """Re-resolve the public view when due, then coalesce due loads.

        Failures are reported without exposing descriptors or caller data.
        """
        if self._closed:
            return
        await self._resolve_due()
        if self._closed:
            return
        now = self._clock()
        for key, record in list(self._records.items()):
            self._schedule_load(key, record, now)
        # Coalesce: wait for the in-flight loads this pass started (or joined). The shield
        # keeps a cancelled waiter from cancelling the shared load itself.
        pending = [task for task in self._inflight.values() if not task.done()]
        if pending:
            await asyncio.gather(*(asyncio.shield(task) for task in pending), return_exceptions=True)

    def snapshot(self, key: str) -> _SnapshotVersion | None:
        """Return the current published version of ``key`` while it is within its stale limit, else None."""
        record = self._records.get(key)
        if record is None or record.version is None:
            return None
        if self._expired(record.version, self._clock()):
            return None  # never adopt a copy past its limit, even before the next poll withdraws it
        return record.version

    def snapshot_keys(self) -> frozenset[str]:
        """Return the fingerprints of every published entry."""
        return frozenset(self._records)

    async def close(self) -> None:
        """Cancel owned jobs, drain pending publication and invalidate remaining generations."""
        if self._closed:
            return
        self._closed = True
        self._generation += 1  # fence late completions before cancelling reads
        jobs = [task for task in self._jobs if not task.done()]
        for task in jobs:
            task.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        self._inflight.clear()
        self._records.clear()
        self._resolving = None
        self._owner = None
