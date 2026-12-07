"""LinkedSurfaceService — the ONE persistence/refresh entry point for linked surfaces (FEAT-598 S1/S2/S11).

Every save path (REST pin/save, PublishSurfaceTool, InfographicAuthoringMixin.publish_surface) and the refresh
lane delegate here. Unlike RecipeRunner (fail-open on a falsy pctx), this service FAILS CLOSED: a linked
envelope is never validated, snapshotted or refreshed without a configured data-plane guard. Note: the guard
itself fails open when navigator-auth is not installed (DataPlanePolicyGuard.authorize_source) — deployments
exposing linked surfaces must ship navigator-auth.
"""

from __future__ import annotations

import copy
import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any, Mapping

from pydantic import BaseModel, Field

from parrot.auth.exceptions import AuthorizationRequired
from parrot.outputs.a2ui.linked import has_data_sources
from parrot.outputs.a2ui.linked.models import (
    DerivedDataSource,
    HostDataSource,
    LinkedDataSource,
    LinkedSource,
    LinkedSources,
)
from parrot.outputs.a2ui.models import CreateSurface

if TYPE_CHECKING:  # pragma: no cover
    from parrot.auth.permission import PermissionContext
    from parrot.outputs.a2ui.linked.executor import ExecutionOutcome

_EXT_KEY = "parrot_data_sources"


class LinkedGuardRequired(Exception):
    """A linked envelope reached persistence/refresh with no data-plane guard configured (→ HTTP 403)."""


class SnapshotError(Exception):
    """Save-time snapshot failed; nothing may be persisted. Carries the HTTP status + stable code."""

    def __init__(self, status: int, code: str) -> None:
        super().__init__(f"linked snapshot failed: {code}")
        self.status = status
        self.code = code


class RefreshOutcome(BaseModel):
    """Result of LinkedSurfaceService.refresh — the caller persists `envelope` conditionally (S11)."""

    envelope: dict[str, Any]
    snapshot_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    error_status: int | None = None  # set only when EVERY source failed
    error_code: str | None = None


class SourceFetchOutcome(BaseModel):
    """Result of LinkedSurfaceService.fetch_source — one source, never persisted (FEAT-636 S1)."""

    key: str
    rows: list[dict[str, Any]] = Field(default_factory=list)
    truncated: bool = False
    snapshot_at: datetime | None = None
    warnings: list[str] = Field(default_factory=list)
    error_status: int | None = None
    error_code: str | None = None


def _sources(envelope: CreateSurface | dict[str, Any]) -> dict[str, LinkedSource]:
    """Parse metadata.extensions.parrot_data_sources (dict or model envelope) into LinkedDataSource objects."""
    if isinstance(envelope, Mapping):
        metadata = envelope.get("metadata")
        extensions: Any = metadata.get("extensions") if isinstance(metadata, Mapping) else None
    else:
        metadata = envelope.metadata
        extensions = metadata.extensions if metadata is not None else None
        extensions = getattr(extensions, "root", extensions)
    raw = extensions.get(_EXT_KEY) if isinstance(extensions, Mapping) else None
    return LinkedSources.model_validate(raw or {}).root


class LinkedSurfaceService:
    """Validate, snapshot and refresh linked surfaces with owner context and a mandatory guard (spec §3 M5).

    Owner authorization gates every ``(tenant, slug)`` descriptor as an opaque data-plane source: resource
    identity is ``source_type="query_slug"``, ``source_id=f"{tenant or 'public'}:{slug}"`` (PBAC policies key
    on ``query_slug:<tenant|public>:<slug>`` under the existing ``source:read`` gate — confirmed by the owner,
    see TASK-3781's Codebase Contract; not ``dataset:<slug>``, no new ``slug:execute`` action).
    """

    def __init__(self, *, guard: Any | None, max_fetch_rows: int = 5000, max_snapshot_rows: int = 500) -> None:
        self.guard = guard
        self.max_fetch_rows = max_fetch_rows
        self.max_snapshot_rows = max_snapshot_rows
        self.logger = logging.getLogger(__name__)

    def _require_guard(self) -> Any:
        if self.guard is None:
            raise LinkedGuardRequired("linked surfaces require a configured data-plane guard")
        return self.guard

    async def _assert_sources_allowed(
        self, sources: Mapping[str, LinkedSource], owner_pctx: "PermissionContext"
    ) -> None:
        """Owner must be allowed to execute every (tenant, slug) — raises AuthorizationRequired on denial (S2).

        Derived sources fetch nothing: their authorization is transitive through the parent they are computed
        from (validation guarantees the parent is a sibling of the same surface), so they are skipped here.
        """
        from parrot.tools.dataset_manager.sources.resolver import PhysicalResources

        guard = self._require_guard()
        seen: set[tuple[str | None, str]] = set()
        for key, src in sources.items():
            if isinstance(src, DerivedDataSource):
                continue
            pair = (src.tenant, src.slug)
            if pair in seen:
                continue
            seen.add(pair)
            source_id = f"{src.tenant or 'public'}:{src.slug}"
            try:
                await guard.authorize_source(
                    owner_pctx, PhysicalResources(source_type="query_slug", source_id=source_id)
                )
            except AuthorizationRequired:
                self.logger.warning("linked source %r (slug=%s, tenant=%s) denied for owner", key, src.slug, src.tenant)
                raise

    async def validate_for_persistence(
        self, envelope: CreateSurface, *, owner_pctx: "PermissionContext", recipe_backed: bool = False
    ) -> None:
        """No-op for baked envelopes (AC11); for linked ones: TOOL-origin validation + guard + owner check (AC14).

        Static sources (host-served, and every source depending on one) are never authorized or executed: each
        needs a snapshot to be pinned. ``recipe_backed`` surfaces refuse host sources outright (FEAT-972).
        """
        # function-local: linked/ must never import catalog/ at module import time (spec §7 one-way rule)
        from parrot.outputs.a2ui.catalog import ProducerOrigin, validate_envelope
        from parrot.outputs.a2ui.catalog.base import (
            HOST_SOURCE_RECIPE_BACKED,
            HOST_SOURCE_SNAPSHOT_REQUIRED,
            CatalogValidationError,
        )
        from parrot.outputs.a2ui.linked.executor import static_source_keys
        from parrot.outputs.a2ui.linked.pytransform import validate_python_transform

        if not has_data_sources(envelope):
            return
        validate_envelope(envelope, origin=ProducerOrigin.TOOL)  # raises CatalogValidationError (→ 422 at caller)
        sources = _sources(envelope)
        if recipe_backed:
            hosts = [key for key, src in sources.items() if isinstance(src, HostDataSource)]
            if hosts:
                raise CatalogValidationError(
                    "a recipe-backed surface cannot carry host_endpoint sources",
                    issues=[
                        {
                            "code": HOST_SOURCE_RECIPE_BACKED,
                            "path": f"parrot_data_sources.{key}",
                            "message": f"host_endpoint source {key!r} cannot be persisted on a recipe-backed surface.",
                        }
                        for key in hosts
                    ],
                )
        static = static_source_keys(sources)
        data_model = envelope.data_model or {}
        missing = [key for key in sources if key in static and not _has_snapshot(data_model, key, sources[key])]
        if missing:
            raise CatalogValidationError(
                "static linked sources need a snapshot to be persisted",
                issues=[
                    {
                        "code": HOST_SOURCE_SNAPSHOT_REQUIRED,
                        "path": f"parrot_data_sources.{key}",
                        "message": f"Static source {key!r} has no snapshot (snapshot_at and rows are required).",
                    }
                    for key in missing
                ],
            )
        await self._assert_sources_allowed({k: s for k, s in sources.items() if k not in static}, owner_pctx)

        issues: list[dict[str, Any]] = []
        for key, src in sources.items():
            if src.transform is None or src.transform.python is None:
                continue
            for problem in validate_python_transform(src.transform.python):
                issues.append(
                    {
                        "code": "python_transform_invalid",
                        "message": problem,
                        "path": f"/metadata/extensions/parrot_data_sources/{key}/transform/python",
                    }
                )
        if issues:
            raise CatalogValidationError("invalid python transform", issues=issues)

    async def ensure_snapshot(self, envelope: dict[str, Any], *, owner_pctx: "PermissionContext") -> dict[str, Any]:
        """Execute once (owner ctx) when any target lacks rows/snapshot_at; raise SnapshotError on any failure."""
        from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources

        if not has_data_sources(envelope):
            return envelope
        from parrot.outputs.a2ui.linked.executor import static_source_keys

        all_sources = _sources(envelope)
        static = static_source_keys(all_sources)
        sources = {key: src for key, src in all_sources.items() if key not in static}
        if not sources:  # only static sources: nothing to authorize or execute
            return envelope
        self._require_guard()
        await self._assert_sources_allowed(sources, owner_pctx)

        data_model = envelope.get("dataModel") or {}
        if all(_has_snapshot(data_model, key, src) for key, src in sources.items()):
            return envelope

        outcome = await execute_sources(
            sources,
            pctx=owner_pctx,
            guard=self.guard,
            max_snapshot_rows=self.max_snapshot_rows,
            max_fetch_rows=self.max_fetch_rows,
        )
        for key in sources:
            result = outcome.outcomes.get(key)
            if result is not None and result.error is not None:
                raise SnapshotError(ERROR_STATUS.get(result.error, 502), result.error)
        return _patch(copy.deepcopy(envelope), outcome)

    async def refresh(
        self, envelope: dict[str, Any], *, params: Mapping[str, Any], owner_pctx: "PermissionContext"
    ) -> RefreshOutcome:
        """Re-authorise, execute with overrides, patch successful sources; never persists (S11)."""
        from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources, static_source_keys

        all_sources = _sources(envelope)
        static = static_source_keys(all_sources)
        sources = {key: src for key, src in all_sources.items() if key not in static}
        await self._assert_sources_allowed(sources, owner_pctx)

        # `params` is the flat RefreshSurfaceRequest.params dict: a key naming a source with a mapping value is
        # that source's overrides; every other key (and any mapping-valued key that does NOT name a source) is
        # broadcast to every query_slug source (execute_sources ignores names a source does not declare / has
        # locked). A derived source takes no params: it only receives overrides explicitly addressed to it, so
        # they surface as an "ignored params" warning while broadcast params never fan out to derived keys.
        broadcast: dict[str, Any] = {}
        per_source: dict[str, dict[str, Any]] = {key: {} for key in sources}
        for name, value in params.items():
            if name in sources and isinstance(value, Mapping):
                per_source[name].update(value)
            else:
                broadcast[name] = value
        param_overrides = {
            key: (dict(per_source[key]) if isinstance(src, DerivedDataSource) else {**broadcast, **per_source[key]})
            for key, src in sources.items()
        }

        outcome = await execute_sources(
            sources,
            param_overrides=param_overrides,
            pctx=owner_pctx,
            guard=self.guard,
            max_snapshot_rows=self.max_snapshot_rows,
            max_fetch_rows=self.max_fetch_rows,
        )

        patched = _patch(copy.deepcopy(envelope), outcome)

        warnings: list[str] = [f"source {key}: static" for key in all_sources if key in static]
        for key, result in outcome.outcomes.items():
            if result.error is not None:
                warnings.append(f"source {key}: {result.error}")
            if result.ignored_params:
                warnings.append(f"source {key}: ignored params {sorted(result.ignored_params)}")

        error_status: int | None = None
        error_code: str | None = None
        if sources and all(result.error is not None for result in outcome.outcomes.values()):
            first_key = next(iter(sources))
            first_result = outcome.outcomes[first_key]
            error_code = first_result.error
            error_status = ERROR_STATUS.get(error_code, 502)

        stamps = [result.snapshot_at for result in outcome.outcomes.values() if result.snapshot_at is not None]
        snapshot_at = max(stamps) if stamps else None

        return RefreshOutcome(
            envelope=patched,
            snapshot_at=snapshot_at,
            warnings=warnings,
            error_status=error_status,
            error_code=error_code,
        )

    async def fetch_source(
        self, envelope: dict[str, Any], key: str, *, params: Mapping[str, Any], pctx: "PermissionContext"
    ) -> SourceFetchOutcome:
        """Fetch one guarded source with optional Python transformation without persisting it.

        ``params`` are placeholder overrides only. Conditions are rebuilt from the persisted descriptor by
        ``execute_sources``; locked and undeclared names are ignored and reported as warnings.

        Raises:
            LinkedGuardRequired: No data-plane guard is configured.
            AuthorizationRequired: ``pctx`` cannot read the requested source.
        """
        from parrot.outputs.a2ui.linked.executor import ERROR_STATUS, execute_sources, static_source_keys

        sources = _sources(envelope)
        if key in static_source_keys(sources):  # static: never authorized, never executed (FEAT-972)
            return SourceFetchOutcome(key=key, error_status=404, error_code="source_not_found")
        src = sources.get(key)
        if not isinstance(src, LinkedDataSource):
            return SourceFetchOutcome(key=key, error_status=404, error_code="source_not_found")

        single = {key: src}
        await self._assert_sources_allowed(single, pctx)
        outcome = await execute_sources(
            single,
            param_overrides={key: dict(params)},
            pctx=pctx,
            guard=self.guard,
            max_snapshot_rows=None,
            max_fetch_rows=self.max_fetch_rows,
        )
        result = outcome.outcomes[key]
        if result.error is not None:
            return SourceFetchOutcome(
                key=key,
                error_status=ERROR_STATUS.get(result.error, 502),
                error_code=result.error,
            )

        rows = result.rows or []
        warnings = [f"ignored params {sorted(result.ignored_params)}"] if result.ignored_params else []
        return SourceFetchOutcome(
            key=key,
            rows=rows,
            truncated=len(rows) >= self.max_fetch_rows,
            snapshot_at=result.snapshot_at,
            warnings=warnings,
        )


def _has_snapshot(data_model: Mapping[str, Any], key: str, src: LinkedSource) -> bool:
    """True when ``src`` carries ``snapshot_at`` and ``dataModel[key].rows`` is a list."""
    root = data_model.get(key)
    rows = root.get("rows") if isinstance(root, Mapping) else None
    return src.snapshot_at is not None and isinstance(rows, list)


def _patch(envelope: dict[str, Any], outcome: "ExecutionOutcome") -> dict[str, Any]:
    """Write rows into dataModel[<root>] and stamp snapshot_at/snapshot_truncated on each successful source."""
    data_model = envelope.setdefault("dataModel", {})
    for key, patch in outcome.data_model_patch().items():
        existing = data_model.get(key)
        if isinstance(existing, Mapping):
            data_model[key] = {**existing, **patch}
        else:
            data_model[key] = patch

    metadata = envelope.get("metadata")
    extensions = metadata.get("extensions") if isinstance(metadata, Mapping) else None
    sources = extensions.get(_EXT_KEY) if isinstance(extensions, Mapping) else None
    if isinstance(sources, Mapping):
        for key, result in outcome.outcomes.items():
            if result.error is None and key in sources:
                sources[key]["snapshot_at"] = result.snapshot_at.isoformat() if result.snapshot_at else None
                sources[key]["snapshot_truncated"] = result.truncated
    return envelope
