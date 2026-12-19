"""DatasetManager source backed by one governed semantic model (FEAT-880, FEAT-1049)."""
from __future__ import annotations

import contextlib
import hashlib
import json
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, ValidationError

from parrot.auth import PermissionContext
from parrot.auth.context import _pctx_var
from parrot.datacatalog.caller import current_caller
from parrot.datacatalog.catalog import CatalogView, DataCatalog
from parrot.datacatalog.models import CatalogAccessDenied, ResolvedEntry, SemanticPublication
from parrot.tools.dataset_manager.sources.base import DataSource

from .context import bind_semantic_context, current_pctx
from .errors import SemanticAccessError, SemanticPolicyError, SemanticValidationError
from .governance.pipeline import subject_digest
from .models import GovernedQuery, SemanticQuery
from .toolkit import SemanticLayerToolkit

QUERY_FIELDS: frozenset[str] = frozenset(
    {"metrics", "dimensions", "time_dimensions", "filters", "order_by", "limit", "offset", "saved_query"}
)


def _physical_identity(table: str) -> str:
    """Return the comparison identity of one physical table name."""
    return table.lower().removeprefix("public.")


def validate_publication(toolkit: SemanticLayerToolkit, publication: SemanticPublication) -> None:
    """Check exact model graph coverage. Raise ValueError for missing, extra or ambiguous physical names.

    The loaded schema, which includes every related model, is the authoritative graph: a mapping
    that omits or adds a table is rejected even when the difference is an unused join. Drivers and
    entry identities are checked against the caller's catalog view at binding and dispatch.

    Args:
        toolkit: Host toolkit holding the loaded model snapshot.
        publication: Trusted publication payload.

    Raises:
        ValueError: If the model is not loaded or the table mapping differs from its graph.
    """
    loaded = toolkit._models.get(publication.model)
    if loaded is None:
        raise ValueError("Publication references a model that is not loaded")
    graph = [_physical_identity(table) for table in loaded.schema.tables]
    mapped = [_physical_identity(table) for table in publication.tables]
    if len(set(graph)) != len(graph) or len(set(mapped)) != len(mapped):
        raise ValueError("Publication or model graph has an ambiguous physical table name")
    if set(graph) != set(mapped):
        missing, extra = sorted(set(graph) - set(mapped)), sorted(set(mapped) - set(graph))
        raise ValueError(f"Publication does not match the model graph: missing={missing} extra={extra}")


class SemanticBinding(BaseModel):
    """Frozen internal authority. Store no credentials. Resolve the live caller on every operation."""

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    catalog: DataCatalog
    catalog_ref: str
    revision: str
    connection_env: str

    @staticmethod
    def revision_of(publication: ResolvedEntry, view: CatalogView) -> str:
        """Digest the publication and dependency identities and versions of one resolved binding."""
        document = [
            [item.entry.entry_id, item.entry.version, item.tenant, item.entry.connection_env]
            for item in (publication, *sorted(view.entries, key=lambda item: str(item.entry.entry_id)))
        ]
        return hashlib.sha256(json.dumps(document).encode("utf-8")).hexdigest()

    async def authorize_semantic_plan(self, plan: GovernedQuery) -> GovernedQuery:
        """Check current scope, revision and physical SQL. Deny unsafe plans with CatalogAccessDenied.

        Args:
            plan: Governed plan produced for the live caller.

        Returns:
            A copy of the plan carrying only the catalog-authorized SQL.

        Raises:
            CatalogAccessDenied: On any scope, subject, revision, lineage or rewrite mismatch.
        """
        caller = current_caller()
        publication, view = await self.catalog.resolve_semantic_binding(caller, self.catalog_ref)
        if self.revision_of(publication, view) != self.revision:
            raise CatalogAccessDenied("Semantic binding is out of date")
        if plan.subject_digest != subject_digest(caller.permission_context):
            raise CatalogAccessDenied("Governed plan belongs to another subject")

        available = {
            _physical_identity(table)
            for table in view.tables(driver=plan.driver, connection_env=self.connection_env)
        }
        if not plan.tables or any(_physical_identity(table) not in available for table in plan.tables):
            raise CatalogAccessDenied("Governed plan reads a table outside the semantic binding")

        authorized = view.authorize_sql(
            plan.sql, driver=plan.driver, dialect=plan.dialect, connection_env=self.connection_env
        )
        # The only accepted rewrite is the catalog's tenant wrapper around the untouched plan.
        statement = plan.sql.strip().removesuffix(";").rstrip()
        if authorized != plan.sql and not authorized.startswith(f"SELECT * FROM ({statement}) AS _rls WHERE "):
            raise CatalogAccessDenied("Catalog rewrite of the governed plan could not be verified")
        return plan.model_copy(update={"sql": authorized})


class SemanticDataSource(DataSource):
    """Dataset source backed by one governed semantic model."""

    def __init__(self, *, name: str, toolkit: SemanticLayerToolkit, model: str,
                 default_query: dict[str, Any] | None = None, description: str | None = None,
                 routing_meta: dict | None = None) -> None:
        """Bind ``model`` of ``toolkit``.

        Raises:
            SemanticPolicyError: ``model_not_found`` / ``invalid_default_query``.
        """
        super().__init__(routing_meta=routing_meta)
        if model not in toolkit._models:
            raise SemanticPolicyError("model_not_found", "Unknown semantic model", details={"model": model})
        if default_query and set(default_query) - QUERY_FIELDS:
            raise SemanticPolicyError("invalid_default_query", "default_query has unsupported keys")
        self.name = name
        self.toolkit = toolkit
        self.model = model
        self.default_query = dict(default_query or {})
        self.description = description
        # Host-only authority, assigned privately before registration; never cleared once set.
        self._binding: SemanticBinding | None = None

    @classmethod
    def from_models_dir(cls, *, name: str, model: str, models_dir: Path, dialect: str,
                        default_query: dict[str, Any] | None = None, description: str | None = None,
                        **toolkit_kwargs: Any) -> "SemanticDataSource":
        """Build a SemanticLayerToolkit and bind ``model``; toolkit errors propagate unchanged."""
        toolkit = SemanticLayerToolkit(models_dir=Path(models_dir), dialect=dialect, **toolkit_kwargs)
        return cls(name=name, toolkit=toolkit, model=model, default_query=default_query, description=description)

    @property
    def self_governed(self) -> bool:
        """Always True: the semantic layer governs access itself."""
        return True

    @property
    def has_builtin_cache(self) -> bool:
        """Always True: DatasetManager must not cache these rows."""
        return True

    @property
    def cache_key(self) -> str:
        """Identifier only; never a cache key for rows."""
        return f"semantic:{self.toolkit._dialect}:{self.model}:{self.name}"

    def describe(self) -> str:
        """Return static text describing how to query this source."""
        return (
            f"Governed semantic model '{self.model}'. Pass the query through fetch_dataset `conditions` "
            f"using the fields: {', '.join(sorted(QUERY_FIELDS))}. Discover the available metrics and "
            "dimensions with the semantic catalog tools; visibility depends on the caller's role."
        )

    async def prefetch_schema(self) -> dict[str, str]:
        """Return ``{}``: visible members depend on the caller's role."""
        return {}

    def _resolve_context(self) -> tuple[PermissionContext, bool]:
        """Return (context, bridged) or raise SemanticAccessError('context_required')."""
        semantic = current_pctx()
        core = _pctx_var.get(None)
        if semantic is not None and core is not None:
            if semantic != core:
                raise SemanticAccessError("context_required", "Semantic and core contexts disagree")
            return semantic, False
        if semantic is not None:
            return semantic, False
        if core is not None and isinstance(core, PermissionContext):
            return core, True
        raise SemanticAccessError("context_required", "A trusted permission context is required")

    def current_owner(self) -> str | None:
        """Return the subject digest of the resolved context, or None; never raises."""
        try:
            context, _ = self._resolve_context()
        except SemanticAccessError:
            return None
        return subject_digest(context)

    async def fetch(self, **params: Any) -> pd.DataFrame:
        """Run one governed semantic query and return its rows (see spec §3 M4 for errors).

        A bound source fails closed until the governed pipeline accepts the binding.
        """
        params.pop("force_refresh", None)
        context, bridged = self._resolve_context()
        if "model" in params or set(params) - QUERY_FIELDS:
            raise SemanticValidationError("invalid_params", "Unsupported query parameters")
        query_params = params or self.default_query
        if not query_params:
            raise SemanticValidationError("query_required", "A semantic query is required")
        try:
            query = SemanticQuery(model=self.model, **query_params)
        except ValidationError as exc:
            raise SemanticValidationError("invalid_query", "Invalid semantic query") from exc
        scope = bind_semantic_context(context) if bridged else contextlib.nullcontext()
        async with scope:
            # Route bound fetches through _run_governed with the binding
            if self._binding is not None:
                result = await self.toolkit._run_governed(query, execute=True, binding=self._binding)
            else:
                result = await self.toolkit.query_metrics(query)
        frame = pd.DataFrame(result.rows, columns=result.columns)
        frame.attrs["semantic"] = {"model": self.model, "audit_id": result.audit_id,
                                   "truncated": result.truncated, "row_count": result.row_count}
        return frame
