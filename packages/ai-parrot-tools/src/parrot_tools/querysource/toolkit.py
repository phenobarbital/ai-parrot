"""QuerysourceToolkit — tenant-scoped QuerySource tools for agents (spec FEAT-558 §3 M5/M6).

Generated tool names (tool_prefix 'qs'): qs_get_dialect_reference, qs_list_slugs, qs_describe_slug, qs_execute_slug,
qs_build_linked_surface, qs_build_linked_dashboard, qs_list_components, qs_validate_pipeline, qs_run_multiquery and
— only when allow_write=True — qs_save_multiquery.
"""

from __future__ import annotations

import asyncio
import copy
import re
import time
from collections.abc import Collection, Iterable, Mapping
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

import pandas as pd

from parrot.datacatalog.caller import bind_caller
from parrot.datacatalog.catalog import DataCatalog
from parrot.datacatalog.confine import applies_filters, assert_filters_applied, check_model_conditions
from parrot.datacatalog.models import CatalogAccessDenied, TRUSTED_INTERNAL
from parrot.tools.config_schema import ConfigOption
from parrot.tools.toolkit import AbstractToolkit  # verified: packages/ai-parrot/src/parrot/tools/toolkit.py:206

from parrot_tools.querysource import _qs
from parrot_tools.querysource.catalog import (
    NormalizedPipeline,
    SlugCatalog,
    SlugRecord,
    TenantGuard,
    normalize_pipeline,
)
from parrot_tools.querysource.config import QuerysourceToolkitConfig
from parrot_tools.querysource.dialect import (
    DIALECT_REFERENCE,
    build_conditions,
    check_version_compatibility,
    load_variables,
    reject_variable_values,
    validate_filter,
    validate_placeholders,
)
from parrot_tools.querysource.errors import (
    InvalidConditionsError,
    QuerysourceToolkitError,
    RawSqlForbiddenError,
    SlugNotFoundError,
    TenantDeniedError,
    WriteDisabledError,
)
from parrot_tools.querysource.models import (
    ComponentDoc,
    DashboardSource,
    DashboardWidget,
    DialectReference,
    ExecutionResult,
    FilterValue,
    MultiQueryResult,
    PipelineIssue,
    PipelineValidation,
    PlaceholderInfo,
    SavedSlug,
    SlugDetail,
    SlugSummary,
)
from parrot_tools.querysource.results import frame_to_result, multi_to_result

if TYPE_CHECKING:
    from parrot.outputs.a2ui.linked.models import LinkedDataSource, LinkedSource


_WIDGET_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_RESERVED_LAYOUT_IDS = frozenset({"root", "title", "row_kpis", "row_charts"})
_DASHBOARD_COMPONENTS = frozenset({"Chart", "DataTable", "KPICard"})
_MAX_INLINE_ROWS = 500


# MultiQS merges ``{**request_conditions, **step}``, so request conditions can add any key a step omits.
_UNSAFE_REQUEST_KEYS = ("slug", "query", "raw_query", "tenant", "remote", "worker", "pre-hook", "post-hook")
# Step keys that run SQL or reach hosts the catalog never authorized.
_UNSAFE_STEP_KEYS = ("remote", "worker", "pre-hook", "post-hook")


def _merge_forced(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """Combine two tenant filters, intersecting the values of a shared key."""
    merged = dict(first)
    for key, values in second.items():
        if key in merged:
            values = [value for value in merged[key] if value in values]
            if not values:
                raise CatalogAccessDenied("Query slug denied by data catalog: conflicting tenant filters")
        merged[key] = values
    return merged


def _names_filter_column(mapping: Mapping[str, Any], key: str) -> bool:
    """Return True when ``mapping`` constrains ``key`` through ``filter`` or ``where_cond``."""
    return any(key in (mapping.get(clause) or {}) for clause in ("filter", "where_cond"))


class QuerysourceToolkit(AbstractToolkit):
    """Explain, list, describe and execute QuerySource query-slugs and MultiQuery pipelines, scoped to tenants."""

    #: FEAT-593 — Agent Studio configuration surface.
    config_model = QuerysourceToolkitConfig
    options_params = frozenset({"programs"})
    secret_params = frozenset({"dsn"})

    tool_prefix: str | None = "qs"  # toolkit.py:257
    exclude_tools: tuple[str, ...] = ("open", "close")  # toolkit.py:243
    confirming_tools: frozenset[str] = frozenset({"save_multiquery"})  # toolkit.py:275
    auto_open: bool = True  # toolkit.py:319

    def __init__(
        self,
        programs: list[str] | None = None,
        allow_write: bool = False,
        allow_raw_sql: bool = False,
        allow_external_sources: bool = True,
        include_sql: bool = True,
        max_rows: int = 200,
        forced_conditions: dict[str, Any] | None = None,
        dsn: str | None = None,
        multiquery_timeout: float = 600.0,
        data_catalog: Any = None,
        allow_uncataloged: bool = False,
        **kwargs: Any,
    ) -> None:
        """Configure tenancy and gates; querysource itself is imported lazily on first use.

        Args:
            data_catalog: A catalog instance, declarative grant, ``TRUSTED_INTERNAL``, or ``None``.
            allow_uncataloged: Temporarily admit uncatalogued slugs within ``programs``.

        Raises:
            ValueError: If uncatalogued access is requested without a bounded program list.
        """
        super().__init__(**kwargs)
        self.programs = list(programs) if programs is not None else None
        if allow_uncataloged and not self.programs:
            raise ValueError("allow_uncataloged requires configured programs")
        self.allow_write = allow_write
        self.allow_raw_sql = allow_raw_sql
        self.allow_external_sources = allow_external_sources
        self.include_sql = include_sql
        self.max_rows = int(max_rows)
        self.forced_conditions = dict(forced_conditions or {})
        self.multiquery_timeout = float(multiquery_timeout)
        self.data_catalog: Any = (
            TRUSTED_INTERNAL if data_catalog is TRUSTED_INTERNAL else DataCatalog.from_config(data_catalog)
        )
        self.allow_uncataloged = allow_uncataloged
        if self.data_catalog is None and not self.allow_uncataloged:
            self.logger.warning(
                "%s has no data_catalog configured: every slug call will be denied "
                "(CatalogAccessDenied). Pass data_catalog=<DataCatalog|CatalogGrant>, "
                "data_catalog=TRUSTED_INTERNAL for trusted in-process code, or "
                "allow_uncataloged=True (with programs) while migrating.",
                type(self).__name__,
            )
        self._dsn = dsn
        self.guard = TenantGuard(self.programs)
        self._catalog: SlugCatalog | None = None
        self._components_cache: list[Any] | None = None
        if not self.allow_write:
            self.exclude_tools = self.exclude_tools + ("save_multiquery",)  # pattern: databasequery/toolkit.py:167-170
        try:
            warning = check_version_compatibility(_qs.installed_version())
        except ImportError:
            warning = None
        if warning:
            self.logger.warning("%s", warning)

    @property
    def restricted(self) -> bool:
        return self.guard.restricted

    async def _open(self) -> None:
        """Build the catalog (AsyncDB over querysource's asyncpg_url unless dsn was given)."""
        if self._catalog is None:
            self._catalog = SlugCatalog(
                self._dsn or _qs.default_dsn(),
                self.guard,
                data_catalog=self.data_catalog,
                allow_uncataloged=self.allow_uncataloged,
            )
        await self._catalog.open()

    async def _close(self) -> None:
        if self._catalog is not None:
            await self._catalog.close()

    async def config_options(self, param: str) -> list[ConfigOption]:
        """Dynamic choices for Agent Studio (FEAT-593): catalog program slugs for ``programs``."""
        if param != "programs":
            return await super().config_options(param)
        await self._open()
        return [ConfigOption(value=program, label=program) for program in await self._catalog.list_programs()]

    async def _post_execute(self, tool_name: str, result: Any, /, **kwargs: Any) -> Any:
        """Pydantic → dict for the LLM (pattern: databasequery/toolkit.py:180-199)."""
        if hasattr(result, "model_dump"):
            return result.model_dump()
        if isinstance(result, list):
            return [r.model_dump() if hasattr(r, "model_dump") else r for r in result]
        return result

    def _summary(self, rec: SlugRecord) -> SlugSummary:
        return SlugSummary(
            slug=rec.slug,
            description=rec.description,
            program_slug=rec.program_slug,
            provider=rec.provider,
            is_multiquery=rec.is_multiquery,
            placeholders=rec.placeholder_names,
        )

    async def get_dialect_reference(self) -> DialectReference:
        """Return the QuerySource conditions dialect: which keys are options, which become placeholders, which
        become WHERE filters, the WHERE value grammar with examples, and the '@variables' this deployment
        accepts as values (e.g. '@today'). Call this before building conditions."""
        return DIALECT_REFERENCE.model_copy(update={"variables": load_variables()})

    async def list_slugs(
        self, search: str | None = None, program: str | None = None, limit: int = 50, tenant: str | None = None
    ) -> list[SlugSummary]:
        """List query-slugs visible to this toolkit (allowlist-filtered). `search` matches slug or description.
        `tenant` selects a QuerySource tenant store schema; omit it for public/legacy slugs. Routing, not security."""
        await self._open()
        records = await self._catalog.list(
            search=search, program=program, limit=max(1, min(int(limit), 500)), tenant=tenant
        )
        return [self._summary(r) for r in records]

    def _placeholders_detail(self, rec: SlugRecord) -> tuple[list[PlaceholderInfo], bool]:
        """Build placeholder detail using QuerySource's canonical describe semantics."""
        try:
            describe = _qs.get_describe()
        except (ImportError, OSError):
            return self._legacy_placeholders_detail(rec, supported=True, keyword_types=())
        out = describe.build_variables(rec.query_raw, rec.conditions, rec.cond_definition)
        variables = out.get("variables")
        supported = bool(out.get("variables_supported", False))
        if variables is None:
            return self._legacy_placeholders_detail(rec, supported=supported, keyword_types=describe.KEYWORD_TYPES)
        return (
            [
                PlaceholderInfo(
                    **{key: value for key, value in var.model_dump().items() if key in PlaceholderInfo.model_fields}
                )
                for var in variables
            ],
            supported,
        )

    @staticmethod
    def _legacy_placeholders_detail(
        rec: SlugRecord, *, supported: bool, keyword_types: Any
    ) -> tuple[list[PlaceholderInfo], bool]:
        """Build legacy placeholder detail when QuerySource describe data is unavailable."""
        return (
            [
                PlaceholderInfo(
                    name=name,
                    type=rec.cond_definition.get(name),
                    default=rec.conditions.get(name),
                    required=False,
                    accepts_keywords=rec.cond_definition.get(name) in keyword_types
                    or rec.cond_definition.get(name) is None,
                )
                for name in rec.placeholder_names
            ],
            supported,
        )

    async def describe_slug(self, slug: str, dry_run: bool = False, tenant: str | None = None) -> SlugDetail:
        """Explain a slug: placeholders and types, stored defaults, filtering/fields/ordering/grouping, provider,
        program, and — when the toolkit is configured with include_sql — the SQL or pipeline JSON. dry_run=True also
        returns the rendered query via QS.dry_run() (this performs provider setup, not a pure catalog read). `tenant`
        selects a QuerySource tenant store schema; omit it for public/legacy slugs. Routing, not security. Each
        placeholder reports `required` and `accepts_keywords`."""
        await self._open()
        rec = await self._catalog.get_allowed(slug, tenant=tenant)
        placeholders_detail, variables_supported = self._placeholders_detail(rec)
        detail = SlugDetail(
            **self._summary(rec).model_dump(),
            placeholders_detail=placeholders_detail,
            variables_supported=variables_supported,
            filtering=rec.filtering,
            fields=rec.fields,
            ordering=rec.ordering,
            grouping=rec.grouping,
            is_cached=rec.is_cached,
            cache_timeout=rec.cache_timeout,
            sql=rec.query_raw if (self.include_sql and not rec.is_multiquery) else None,
            pipeline=rec.pipeline if self.include_sql else None,
        )
        if dry_run and not rec.is_multiquery:
            qs = _qs.get_qs()(slug=slug, tenant=tenant)  # qs.py:56-68
            try:
                result, error = await qs.dry_run()  # qs.py:529
                detail.rendered_query = str(result) if result is not None else f"dry_run error: {error}"
            finally:
                await qs.close()  # qs.py:519
        return detail

    async def execute_slug(
        self,
        slug: str,
        placeholders: dict[str, Any] | None = None,
        filter: dict[str, FilterValue] | None = None,
        fields: list[str] | None = None,
        ordering: list[str] | None = None,
        grouping: list[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        refresh: bool = False,
        tenant: str | None = None,
    ) -> ExecutionResult:
        """Run a query-slug. `placeholders` fill the slug's declared conditions (see qs_describe_slug);
        `filter` adds WHERE clauses in the dialect grammar (see qs_get_dialect_reference); `fields`, `ordering`,
        `grouping` override the stored projection; `limit` is capped at the toolkit's max_rows; `refresh` bypasses
        the QuerySource cache. `tenant` selects a QuerySource tenant store schema; omit it for public/legacy slugs.
        Routing, not security. Returns bounded rows plus returned_rows/total_rows/truncated."""
        started = time.monotonic()
        await self._open()
        rec = await self._catalog.get_allowed(slug, tenant=tenant)  # tenant check first (spec §2)
        catalog_forced = self._catalog.forced_tenant_conditions(slug, tenant=tenant)
        step_filters: dict[str, dict[str, Any]] = {}
        if rec.is_multiquery:
            self._assert_pipeline_inspectable(rec.pipeline)
            if rec.pipeline is not None:
                step_filters = await self._assert_pipeline_slugs_allowed(
                    rec.pipeline, tenant=tenant, outer=catalog_forced
                )
                self._raise_for_issues(await self._policy_check(rec.pipeline, tenant=tenant))
        placeholders = dict(placeholders or {})
        columns = {*self.forced_conditions, *catalog_forced, *(key for step in step_filters.values() for key in step)}
        self._assert_model_request(
            {**placeholders, "filter": filter or {}, "fields": fields, "ordering": ordering, "grouping": grouping},
            columns,
        )
        validate_placeholders(placeholders, set(rec.placeholder_names))
        rejected = validate_filter(dict(filter or {}))  # raises when strict (default)
        conditions = build_conditions(
            placeholders=placeholders,
            filter=filter,
            fields=fields,
            ordering=ordering,
            grouping=grouping,
            limit=limit,
            offset=offset,
            refresh=refresh,
            max_rows=self.max_rows,
            forced={**self.forced_conditions, **catalog_forced},
        )
        if not rec.is_multiquery:
            await self._assert_filterable(rec, {**self.forced_conditions, **catalog_forced}, conditions, catalog_forced)
        self.logger.info("qs_execute_slug %s querylimit=%s", slug, conditions.get("querylimit"))
        exc_mod = _qs.get_exceptions()
        if rec.is_multiquery:
            if rec.pipeline is not None:
                self._assert_request_conditions(conditions, rec.pipeline)
                conditions = self._apply_step_filters(conditions, rec.pipeline, step_filters, catalog_forced)
                await self._assert_steps_filterable(rec.pipeline, conditions, step_filters, catalog_forced, tenant)
            return await self._execute_multi(
                slug, conditions=conditions, tenant=tenant, rejected=rejected, started=started, exc_mod=exc_mod
            )
        qs = _qs.get_qs()(slug=slug, conditions=conditions, tenant=tenant)  # qs.py:56-68
        try:
            result, error = await qs.query(output_format="pandas")  # qs.py:363
            if error:
                raise QuerysourceToolkitError(f"query '{slug}' failed: {error}")
        except exc_mod.DataNotFound:
            return frame_to_result(
                None, slug=slug, max_rows=self.max_rows, applied=conditions, rejected=rejected, started=started
            )
        except exc_mod.SlugNotFound as exc:
            raise SlugNotFoundError(f"slug '{slug}' not found") from exc
        except exc_mod.QueryException as exc:
            raise QuerysourceToolkitError(str(exc)) from exc
        finally:
            await qs.close()  # qs.py:519
        return frame_to_result(
            result, slug=slug, max_rows=self.max_rows, applied=conditions, rejected=rejected, started=started
        )

    async def _execute_multi(
        self,
        slug: str,
        *,
        conditions: dict[str, Any],
        tenant: str | None,
        rejected: list[str],
        started: float,
        exc_mod: Any,
    ) -> ExecutionResult:
        """Run a stored MultiQuery slug and normalise its output to one frame."""
        mq = _qs.get_multiqs()(slug=slug, conditions=dict(conditions), tenant=tenant)
        try:
            result, _options = await asyncio.wait_for(mq.query(), timeout=self.multiquery_timeout)
        except exc_mod.DataNotFound:
            return frame_to_result(
                None, slug=slug, max_rows=self.max_rows, applied=conditions, rejected=rejected, started=started
            )
        except asyncio.TimeoutError as exc:
            raise QuerysourceToolkitError(f"multiquery timed out after {self.multiquery_timeout}s") from exc
        except exc_mod.QueryException as exc:
            raise QuerysourceToolkitError(str(exc)) from exc
        if isinstance(result, dict):
            if "result" in result:
                frame = result["result"]
            elif len(result) == 1:
                frame = next(iter(result.values()))
            else:
                raise QuerysourceToolkitError(
                    f"stored multiquery '{slug}' returned multiple frames {sorted(map(str, result))}; use qs_run_multiquery"
                )
        else:
            frame = result
        return frame_to_result(
            frame, slug=slug, max_rows=self.max_rows, applied=conditions, rejected=rejected, started=started
        )

    async def build_linked_surface(
        self,
        slug: str,
        component: dict[str, Any],
        request: dict[str, Any] | None = None,
        tenant: str | None = None,
        snapshot: bool = False,
        surface_id: str | None = None,
        target_key: str | None = None,
        refresh: dict[str, Any] | None = None,
        transform: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Emit a linked A2UI surface for a query slug.

        ``component`` is a Chart, DataTable, or KPICard without its data binding;
        the toolkit adds the binding. ``request`` accepts ``placeholders``,
        ``filter``, ``fields``, ``ordering``, ``grouping``, ``limit``, and
        ``offset`` in the ``qs_execute_slug`` grammar. Relative dates use UDF
        keywords (TODAY, YESTERDAY, FDOM, LDOM, CURRENT_YEAR, CURRENT_MONTH,
        LAST_YEAR); ``@variables`` are rejected. By default (``snapshot=False``)
        the surface is definition-only: the slug is only probed with
        ``querylimit=1`` to validate columns and dtypes, the envelope carries no
        rows, and the renderer fetches them on mount. Pass ``snapshot=True`` only
        when viewers cannot fetch for themselves (share links, offline export):
        it runs the full query and embeds up to 500 current rows.
        ``refresh`` accepts ``policy`` (on_mount, manual, interval) and
        ``interval_seconds``; ``transform`` accepts the linked transform DSL. A source may instead declare
        ``{"python": {"transformer": "<registered name>", "params": {...}, "input_alias": "source", "output": null}}``,
        a server-side registered transformer; it is terminal (no derived views/joins may consume that source) and
        the renderer fetches it through the server.
        """
        from parrot.outputs.a2ui.builders import build_linked_surface as _build
        from parrot.outputs.a2ui.linked.executor import execute_sources

        detail = await self.describe_slug(slug, tenant=tenant)
        key = target_key or self._default_target_key(slug)
        spec = DashboardSource(slug=slug, request=request, tenant=tenant, refresh=refresh, transform=transform)
        await self._assert_linkable(spec, detail)
        source = self._build_linked_source(spec, detail, key=key)
        self.logger.info("qs_build_linked_surface %s tenant=%s key=%s snapshot=%s", slug, tenant, key, snapshot)
        self._warn_manual_without_snapshot({key: refresh}, snapshot)
        execution = await execute_sources({key: source}, pctx=None, guard=None, probe=not snapshot)
        outcome = execution.outcomes[key]
        if outcome.error:
            raise QuerysourceToolkitError(f"query '{slug}' failed while building the linked surface: {outcome.error}")
        frame: pd.DataFrame = execution.frames[key]
        envelope = _build(
            [self._bind_component(component, key)],
            {key: source},
            {key: frame},
            surface_id=surface_id or f"linked-{key}",
            snapshot=snapshot,
        )
        artifacts = [
            {
                "type": "a2ui_linked_surface",
                "surface_id": envelope.surface_id,
                "sources": [key],
                "slug": slug,
                "tenant": tenant,
            }
        ]
        return {
            "a2ui_envelope": envelope.model_dump(mode="json", by_alias=True, exclude_none=True),
            "artifacts": artifacts,
        }

    async def build_linked_dashboard(
        self,
        widgets: list[dict[str, Any]],
        surface_id: str | None = None,
        title: str | None = None,
        snapshot: bool = False,
        sources: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Emit ONE linked A2UI dashboard surface whose data sources are owned by the dashboard.

        ``sources`` maps a source key to ``{slug, request?, tenant?, refresh?, transform?}`` (a source ``transform`` may be the DSL or a server-side
        ``{"python": {"transformer": "<registered name>", ...}}``, which is terminal): each is fetched ONCE
        when the dashboard loads and shared by every widget that reads it — e.g. one query computing six KPIs
        feeds six KPICards. Each widget ``{key, component, section?}`` declares exactly one data origin:
        ``source`` (a key of ``sources``; add ``transform`` DSL ops to derive a view such as a category
        aggregation of the rows another widget shows in full), ``slug`` (its own query-slug source with
        ``request?``/``tenant?``/``refresh?``, refreshed independently), or ``data`` (inline rows, ≤500).
        Components are Chart, DataTable or KPICard without bindings; a KPICard names its column in ``value``.
        KPIs, charts and tables are laid out in rows. By default (``snapshot=False``) the dashboard is
        definition-only: every slug is only probed with ``querylimit=1`` to validate columns and dtypes, the
        envelope carries no rows, and the renderer fetches them on mount. Pass ``snapshot=True`` only when viewers
        cannot fetch for themselves (share links, offline export): it runs every query in full and embeds up to
        500 rows per source. Raises InvalidConditionsError on bad/duplicate keys, unknown sources or grammar;
        QuerysourceToolkitError when a source fails to execute.
        """
        from parrot.outputs.a2ui.builders import build_linked_surface as _build
        from parrot.outputs.a2ui.linked.executor import execute_sources
        from parrot.outputs.a2ui.linked.models import DerivedDataSource, TransformSpec

        try:
            parsed = [DashboardWidget.model_validate(w) for w in widgets]
            shared = {key: DashboardSource.model_validate(spec) for key, spec in (sources or {}).items()}
        except ValueError as exc:
            raise InvalidConditionsError(str(exc)) from exc
        if not parsed:
            raise InvalidConditionsError("widgets must not be empty")
        for key in shared:
            self._check_key(key, "source")
        seen: set[str] = set(shared)
        for widget in parsed:
            self._check_key(widget.key, "widget")
            if widget.key in seen:
                raise InvalidConditionsError(
                    f"duplicate key '{widget.key}' (widget keys and source keys share one namespace)"
                )
            seen.add(widget.key)
            component_type = widget.component.get("component")
            if component_type not in _DASHBOARD_COMPONENTS:
                raise InvalidConditionsError(
                    f"widget '{widget.key}': component must be one of Chart, DataTable, or KPICard"
                )
            if component_type == "KPICard" and not isinstance(widget.component.get("value"), str):
                raise InvalidConditionsError(
                    f"widget '{widget.key}': a KPICard must name its aggregate column as a string in `value`"
                )
            if widget.source is not None and widget.source not in shared:
                raise InvalidConditionsError(
                    f"widget '{widget.key}': source '{widget.source}' is not a key of the dashboard sources"
                )
            if widget.data is not None and len(widget.data) > _MAX_INLINE_ROWS:
                raise InvalidConditionsError(f"widget '{widget.key}': inline data exceeds {_MAX_INLINE_ROWS} rows")

        linked: dict[str, LinkedSource] = {}
        for key, spec in shared.items():
            detail = await self.describe_slug(spec.slug, tenant=spec.tenant)
            await self._assert_linkable(spec, detail)
            linked[key] = self._build_linked_source(spec, detail, key=key)
        inline: dict[str, list[dict[str, Any]]] = {}
        derived: list[str] = []
        for widget in parsed:
            if widget.origin == "slug":
                detail = await self.describe_slug(widget.slug, tenant=widget.tenant)
                await self._assert_linkable(widget, detail)
                linked[widget.key] = self._build_linked_source(widget, detail, key=widget.key)
            elif widget.origin == "data":
                inline[widget.key] = list(widget.data or [])
            elif widget.transform is not None:
                try:
                    transform = TransformSpec.model_validate(widget.transform)
                    linked[widget.key] = DerivedDataSource.model_validate(
                        {
                            "kind": "derived",
                            "from": widget.source,
                            "transform": transform,
                            "target": f"/{widget.key}/rows",
                        }
                    )
                except ValueError as exc:
                    raise InvalidConditionsError(f"widget '{widget.key}': invalid transform — {exc}") from exc
                derived.append(widget.key)
        self.logger.info(
            "qs_build_linked_dashboard %d widgets, %d sources (%d shared, %d derived, %d inline) snapshot=%s",
            len(parsed),
            len(linked),
            len(shared),
            len(derived),
            len(inline),
            snapshot,
        )
        self._warn_manual_without_snapshot(
            {
                **{key: spec.refresh for key, spec in shared.items()},
                **{w.key: w.refresh for w in parsed if w.origin == "slug"},
            },
            snapshot,
        )
        execution = await execute_sources(linked, pctx=None, guard=None, probe=not snapshot)
        # Sources fail independently; report every failure, not just the first in widget order.
        failures = [
            f"'{key}' ({self._source_label(linked[key])}): {outcome.error if outcome is not None else 'no outcome'}"
            for key in linked
            if (outcome := execution.outcomes.get(key)) is None or outcome.error
        ]
        if failures:
            raise QuerysourceToolkitError(
                f"{len(failures)} source(s) failed while building the linked dashboard: {'; '.join(failures)} "
                "(see the 'linked source ... failed' warnings for the underlying errors)"
            )
        components = []
        for widget in parsed:
            bind_key = widget.source if widget.origin == "source" and widget.transform is None else widget.key
            components.append({**self._bind_component(widget.component, bind_key), "id": widget.key})
        layout = self._dashboard_layout(components, parsed, title)
        envelope = _build(
            layout,
            linked,
            {k: execution.frames[k] for k in linked},
            surface_id=surface_id or "linked-dashboard",
            snapshot=snapshot,
            inline=inline,
        )
        return {
            "a2ui_envelope": envelope.model_dump(mode="json", by_alias=True, exclude_none=True),
            "artifacts": [
                {
                    "type": "a2ui_linked_surface",
                    "surface_id": envelope.surface_id,
                    "sources": list(linked),
                    "shared": list(shared),
                    "derived": derived,
                    "inline": list(inline),
                }
            ],
        }

    def _warn_manual_without_snapshot(self, refreshes: Mapping[str, dict[str, Any] | None], snapshot: bool) -> None:
        """The admin lane never runs a ``manual`` source on mount, so without a snapshot it renders empty.

        ``refreshes`` maps each query-slug source key to its ``refresh`` payload.
        """
        if snapshot:
            return
        manual = [key for key, refresh in refreshes.items() if (refresh or {}).get("policy") == "manual"]
        if manual:
            self.logger.warning(
                "linked source(s) %s use refresh.policy='manual' without a snapshot; they render empty until refreshed",
                ", ".join(manual),
            )

    @staticmethod
    def _check_key(key: str, what: str) -> None:
        """Reject keys that are not JSON-pointer-safe identifiers or collide with the layout ids."""
        if not _WIDGET_KEY_RE.match(key):
            raise InvalidConditionsError(f"{what} key '{key}' must match ^[A-Za-z_][A-Za-z0-9_]*$ (JSON-pointer-safe)")
        if key in _RESERVED_LAYOUT_IDS:
            raise InvalidConditionsError(f"{what} key '{key}' is reserved for the dashboard layout")

    @staticmethod
    def _source_label(source: "LinkedSource") -> str:
        """``slug`` for a query-slug source, ``derived from <key>`` for a derived view (failure reports)."""
        return getattr(source, "slug", None) or f"derived from {getattr(source, 'from_', '?')}"

    @staticmethod
    def _dashboard_layout(
        components: list[dict[str, Any]], widgets: list[DashboardWidget], title: str | None
    ) -> list[dict[str, Any]]:
        """Return [root Column, Row(kpis)?, Row(charts)?, *components] with ids = widget keys."""
        inferred = {"KPICard": "kpis", "Chart": "charts", "DataTable": "table"}
        kpis: list[str] = []
        charts: list[str] = []
        tables: list[str] = []
        buckets = {"kpis": kpis, "charts": charts, "table": tables}
        for widget, comp in zip(widgets, components, strict=True):
            section = widget.section or inferred[str(comp.get("component"))]
            buckets[section].append(str(comp["id"]))
        extra: list[dict[str, Any]] = []
        root_children: list[str] = []
        if title:
            extra.append({"id": "title", "component": "Text", "text": title})
            root_children.append("title")
        if kpis:
            extra.append({"id": "row_kpis", "component": "Row", "children": kpis})
            root_children.append("row_kpis")
        if charts:
            extra.append({"id": "row_charts", "component": "Row", "children": charts})
            root_children.append("row_charts")
        root_children.extend(tables)
        root = {"id": "root", "component": "Column", "children": root_children}
        return [root, *extra, *components]

    async def _assert_linkable(self, spec: DashboardSource | DashboardWidget, detail: SlugDetail) -> None:
        """Refuse a linked source whose forced filters would not reach the data."""
        if self.data_catalog is TRUSTED_INTERNAL:
            return
        record = await self._catalog.get_allowed(spec.slug, tenant=spec.tenant)
        tenant_filter = self._catalog.forced_tenant_conditions(spec.slug, tenant=spec.tenant)
        forced = {**self.forced_conditions, **tenant_filter}
        if detail.is_multiquery:
            # The flat set never reaches the steps, so every step must be allowed and need no filter.
            self._assert_pipeline_inspectable(record.pipeline)
            step_filters = {}
            if record.pipeline is not None:
                step_filters = await self._assert_pipeline_slugs_allowed(record.pipeline, tenant=spec.tenant)
                self._raise_for_issues(await self._policy_check(record.pipeline, tenant=spec.tenant))
            if forced or any(step_filters.values()):
                raise CatalogAccessDenied("Query slug denied by data catalog: a filtered multiquery cannot be linked")
            await self._catalog.get_allowed(spec.slug, tenant=spec.tenant)  # rebind the parent
            return
        if "filter" in forced or "where_cond" in forced:
            # A request's own filter replaces a locked one of the same name.
            raise CatalogAccessDenied("Query slug denied by data catalog: a forced filter cannot be linked")
        from parrot.outputs.a2ui.linked.conditions import derive_conditions
        from parrot.outputs.a2ui.linked.models import SourceRequest

        request = SourceRequest.model_validate(spec.request or {})
        conditions = derive_conditions(request, locked=forced)  # exactly what will be fetched
        await self._assert_filterable(record, forced, conditions, tenant_filter)

    def _build_linked_source(
        self, spec: DashboardSource | DashboardWidget, detail: SlugDetail, *, key: str
    ) -> LinkedDataSource:
        """Validate one source spec's request and build its LinkedDataSource targeting ``/<key>/rows``.

        ``spec`` is a dashboard-level ``DashboardSource`` or a widget that owns its slug; both carry
        ``slug``/``request``/``tenant``/``refresh``, and a ``DashboardSource`` may add a source-level ``transform``.
        """
        from parrot.outputs.a2ui.linked.conditions import derive_conditions
        from parrot.outputs.a2ui.linked.models import LinkedDataSource, RefreshPolicy, SourceRequest, TransformSpec

        req = SourceRequest.model_validate(spec.request or {})
        validate_placeholders(dict(req.placeholders), set(detail.placeholders))
        validate_filter(dict(req.filter))
        forced = {
            **self.forced_conditions,
            **self._catalog.forced_tenant_conditions(spec.slug, tenant=spec.tenant),
        }
        self._assert_model_request(req.model_dump(exclude_none=True), forced)
        reject_variable_values({**req.placeholders, "filter": req.filter, **forced})
        params, locked = self._linked_params(detail, forced)
        transform = spec.transform if isinstance(spec, DashboardSource) else None
        source = LinkedDataSource(
            slug=spec.slug,
            tenant=spec.tenant,
            is_multiquery=detail.is_multiquery,
            conditions=derive_conditions(req, locked={name: forced[name] for name in locked}),
            request=req,
            params=params,
            locked=locked,
            transform=TransformSpec.model_validate(transform) if transform else None,
            target=f"/{key}/rows",
            refresh=RefreshPolicy.model_validate(spec.refresh or {}),
        )
        if source.transform is not None and source.transform.python is not None:
            from parrot.outputs.a2ui.linked.pytransform import validate_python_transform

            problems = validate_python_transform(source.transform.python)
            if problems:
                raise InvalidConditionsError(f"source '{key}': invalid python transform — {'; '.join(problems)}")
        return source

    def _linked_params(self, detail: SlugDetail, forced: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        """Build linked parameter metadata and map forced values to locked parameters."""
        from parrot.outputs.a2ui.linked.models import ParamSpec

        params: dict[str, ParamSpec] = {}
        if detail.variables_supported:
            for info in detail.placeholders_detail:
                params[info.name] = ParamSpec(
                    type=info.type,
                    default=info.default,
                    required=info.required,
                    accepts_keywords=info.accepts_keywords,
                )
        for name, value in forced.items():
            if name in params:
                params[name] = params[name].model_copy(update={"default": value, "editable": False})
            else:
                params[name] = ParamSpec(default=value, editable=False)
        return params, list(forced)

    @staticmethod
    def _default_target_key(slug: str) -> str:
        """Return a JSON-pointer-safe data-model root key for ``slug``."""
        key = re.sub(r"\W", "_", slug)
        return f"s_{key}" if key[:1].isdigit() else key

    @staticmethod
    def _bind_component(component: dict[str, Any], key: str) -> dict[str, Any]:
        """Bind one supported component to the source rows."""
        comp = dict(component)
        comp.setdefault("id", "root")
        component_type = comp.get("component")
        if component_type in {"Chart", "DataTable"}:
            comp["data"] = {"path": f"/{key}/rows"}
        elif component_type == "KPICard":
            value = comp.get("value")
            if isinstance(value, str):
                comp["value"] = {"path": f"/{key}/rows/0/{value}"}
        else:
            raise InvalidConditionsError("component must be one of Chart, DataTable, or KPICard")
        return comp

    async def _get_catalog(self) -> list[Any]:
        """ComponentRegistry.get_catalog() via to_thread, cached per instance (handlers/components.py:50)."""
        if self._components_cache is None:
            registry = _qs.get_component_registry()
            self._components_cache = await asyncio.to_thread(registry.get_catalog)  # registry.py:187
        return self._components_cache

    async def _destination_names(self) -> set[str]:
        return {c.name for c in await self._get_catalog() if c.category == "Destinations"}

    async def list_components(self, category: str | None = None) -> list[ComponentDoc]:
        """List MultiQuery pipeline components (Operators, Transformations, Sources, Destinations) with their JSON
        schema and a usage example — the same catalog as GET /api/v3/qs/components. Optional `category` filter."""
        catalog = await self._get_catalog()
        if category:
            catalog = [c for c in catalog if c.category == category]
        return [ComponentDoc(**asdict(c)) for c in catalog]

    async def _policy_check(self, pipeline: dict[str, Any], *, tenant: str | None = None) -> PipelineValidation:
        """Toolkit policy over normalize_pipeline(): tenancy per slug node, raw nodes, external sources, destinations."""
        norm: NormalizedPipeline = normalize_pipeline(pipeline)
        issues: list[PipelineIssue] = []
        await self._open()
        for node, slug in norm.slug_nodes.items():
            try:
                await self._catalog.get_allowed(slug, tenant=tenant)
            except (TenantDeniedError, SlugNotFoundError) as exc:
                issues.append(PipelineIssue(step=node, field="slug", message=str(exc)))
        destinations = sorted(set(norm.output_steps) & await self._destination_names())
        catalog_enforced = self.data_catalog is not TRUSTED_INTERNAL
        if catalog_enforced:
            for node, step in pipeline.get("queries", {}).items():
                unsafe = [key for key in _UNSAFE_STEP_KEYS if key in step]
                if "tenant" in step and step["tenant"] != tenant:
                    unsafe.append("tenant")
                issues.extend(
                    PipelineIssue(step=node, field=key, message=f"step key '{key}' is not allowed under a data catalog")
                    for key in unsafe
                )
        if norm.raw_nodes and (catalog_enforced or self.restricted or not self.allow_raw_sql):
            for node in norm.raw_nodes:
                issues.append(
                    PipelineIssue(
                        step=node,
                        field="query",
                        message="inline query/raw_query nodes are not allowed for this instance",
                    )
                )
        if norm.has_files and (catalog_enforced or not self.allow_external_sources):
            issues.append(
                PipelineIssue(
                    step="files", field="files", message="external files are disabled (allow_external_sources=False)"
                )
            )
        if norm.has_sources and (catalog_enforced or not self.allow_external_sources):
            issues.append(
                PipelineIssue(
                    step="sources",
                    field="sources",
                    message="external sources are disabled (allow_external_sources=False)",
                )
            )
        if destinations and not self.allow_write:
            for step in destinations:
                issues.append(
                    PipelineIssue(step=step, field="Output", message="destination steps require allow_write=True")
                )
        return PipelineValidation(
            valid=not issues,
            issues=issues,
            referenced_slugs=sorted(set(norm.slug_nodes.values())),
            has_raw_nodes=bool(norm.raw_nodes),
            has_external_sources=norm.has_files or norm.has_sources,
            destination_steps=destinations,
        )

    async def validate_pipeline(self, pipeline: dict[str, Any]) -> PipelineValidation:
        """Validate a MultiQuery pipeline without running it: structural rules (known step names, ≥1 source, Join/Merge
        arity) plus this toolkit's policy — every queries[*] slug must be one this instance may execute; raw SQL nodes,
        external sources and destination (write) steps are reported when the configuration forbids them."""
        result = await self._policy_check(pipeline)
        registry = _qs.get_component_registry()
        structural = await asyncio.to_thread(registry.validate_pipeline, dict(pipeline))  # registry.py:332
        for err in getattr(structural, "errors", []):
            result.issues.append(PipelineIssue(step=err.step, field=err.field, message=err.message))
        result.valid = not result.issues
        return result

    def _raise_for_issues(self, validation: PipelineValidation) -> None:
        """Map policy issues to the toolkit error hierarchy (raw -> RawSqlForbiddenError, Output -> WriteDisabledError,
        slug -> TenantDeniedError as a defense-in-depth fallback). In the normal call path a denied nested
        `queries[*]` slug is already raised with its real type by `_assert_pipeline_slugs_allowed` before this
        runs (spec §5 AC5); this branch only guards against a future caller that skips that pre-check."""
        if validation.valid:
            return
        fields = {i.field for i in validation.issues}
        msg = "; ".join(f"{i.step}.{i.field}: {i.message}" for i in validation.issues)
        if "slug" in fields:
            raise TenantDeniedError(f"pipeline rejected: {msg}")
        if "query" in fields:
            raise RawSqlForbiddenError(f"pipeline rejected: {msg}")
        if "Output" in fields:
            raise WriteDisabledError(f"pipeline rejected: {msg}")
        raise QuerysourceToolkitError(f"pipeline rejected: {msg}")

    async def _assert_filterable(
        self,
        record: Any,
        forced: Mapping[str, Any],
        conditions: Mapping[str, Any],
        tenant_keys: Collection[str] = (),
    ) -> None:
        """Refuse a forced filter that the rendered statement would not apply to every row."""
        if self.data_catalog is not TRUSTED_INTERNAL and forced:
            await assert_filters_applied(record, conditions, forced, tenant_keys=tenant_keys)

    async def _assert_steps_filterable(
        self,
        pipeline: dict[str, Any],
        payload: Mapping[str, Any],
        step_filters: Mapping[str, dict[str, Any]],
        outer: Mapping[str, Any],
        tenant: str | None,
    ) -> None:
        """Check every step with the conditions MultiQS will use for it."""
        for node, slug in normalize_pipeline(pipeline).slug_nodes.items():
            tenant_filter = _merge_forced(outer, step_filters.get(node, {}))
            forced = {**self.forced_conditions, **tenant_filter}
            if not forced:
                continue
            record = await self._catalog.get_allowed(slug, tenant=tenant)
            step = {key: value for key, value in pipeline["queries"][node].items() if key != "slug"}
            conditions = {**payload.get(node, {}), **step}
            await self._assert_filterable(record, forced, conditions, tenant_filter)

    async def _assert_pipeline_slugs_allowed(
        self, pipeline: dict[str, Any], *, tenant: str | None = None, outer: Mapping[str, Any] | None = None
    ) -> dict[str, dict[str, Any]]:
        """Re-verify every queries[*] slug node directly against the tenant guard, letting `TenantDeniedError`
        / `SlugNotFoundError` propagate with their real type — `_policy_check` collapses both into a single
        `PipelineIssue(field="slug")` for `validate_pipeline`'s report-only contract, which would otherwise
        surface a generic `QuerysourceToolkitError` from `run_multiquery`/`save_multiquery` (spec §5 AC5:
        a foreign slug must raise `TenantDeniedError`, the same as the top-level `slug=` argument)."""
        slug_nodes = normalize_pipeline(pipeline).slug_nodes
        by_slug: dict[str, dict[str, Any]] = {}
        for referenced_slug in sorted(set(slug_nodes.values())):
            record = await self._catalog.get_allowed(referenced_slug, tenant=tenant)
            if self.data_catalog is not TRUSTED_INTERNAL and getattr(record, "is_multiquery", False) is True:
                # The inner slugs of a nested multiquery would never be authorized.
                raise CatalogAccessDenied("Query slug denied by data catalog: nested multiquery steps are not allowed")
            by_slug[referenced_slug] = self._catalog.forced_tenant_conditions(referenced_slug, tenant=tenant)
            forced = {**self.forced_conditions, **(outer or {}), **by_slug[referenced_slug]}
            if forced and self.data_catalog is not TRUSTED_INTERNAL and not applies_filters(record):
                # The rendered check runs later, once the step's conditions are final.
                raise CatalogAccessDenied("Query slug denied by data catalog: it cannot apply the forced filter")
        return {node: by_slug[referenced] for node, referenced in slug_nodes.items()}

    def _assert_model_request(self, request: Mapping[str, Any], forced: Iterable[str]) -> None:
        """Apply :func:`check_model_conditions` unless the instance is trusted internal code."""
        if self.data_catalog is not TRUSTED_INTERNAL:
            check_model_conditions(request, forced)

    def _assert_model_pipeline(self, pipeline: Mapping[str, Any], forced: Iterable[str]) -> None:
        """Check every query step of a model-supplied pipeline."""
        columns = tuple(forced)
        for step in (pipeline.get("queries") or {}).values():
            if isinstance(step, Mapping):
                self._assert_model_request(step, columns)

    def _assert_pipeline_inspectable(self, pipeline: dict[str, Any] | None) -> None:
        """Refuse a stored multiquery whose steps cannot be authorized one by one."""
        if pipeline is None and self.data_catalog is not TRUSTED_INTERNAL:
            raise CatalogAccessDenied("Query slug denied by data catalog: multiquery steps cannot be inspected")

    def _assert_request_conditions(self, conditions: dict[str, Any], pipeline: dict[str, Any] | None) -> None:
        """Refuse request conditions that would redirect or rewrite an authorized step."""
        if self.data_catalog is TRUSTED_INTERNAL:
            return
        scopes: list[dict[str, Any]] = [conditions]
        if pipeline is not None:
            nodes = normalize_pipeline(pipeline).slug_nodes
            scopes.extend(conditions[node] for node in nodes if isinstance(conditions.get(node), dict))
        if any(key in scope for scope in scopes for key in _UNSAFE_REQUEST_KEYS):
            raise CatalogAccessDenied("Query slug denied by data catalog: conditions cannot override a query step")

    def _apply_step_filters(
        self,
        conditions: dict[str, Any],
        pipeline: dict[str, Any],
        step_filters: dict[str, dict[str, Any]],
        outer: dict[str, Any],
    ) -> dict[str, Any]:
        """Put each tenant filter under its step name, the only place MultiQS reads it from.

        Raises:
            CatalogAccessDenied: The step or its conditions already constrain the tenant column,
                which would win over (or compete with) the catalog filter.
        """
        payload = dict(conditions)
        queries = pipeline.get("queries", {})
        for node in normalize_pipeline(pipeline).slug_nodes:
            # MultiQS ignores top-level conditions, so operator filters go under each step too.
            forced = {**self.forced_conditions, **_merge_forced(outer, step_filters.get(node, {}))}
            if not forced:
                continue
            step = queries[node]
            extra = payload.get(node, {})
            if not isinstance(extra, dict) or any(
                key in step or _names_filter_column(step, key) or _names_filter_column(extra, key) for key in forced
            ):
                raise CatalogAccessDenied("Query slug denied by data catalog: a step overrides the tenant filter")
            payload[node] = {**extra, **forced}
        return payload

    async def run_multiquery(
        self,
        pipeline: dict[str, Any] | None = None,
        slug: str | None = None,
        conditions: dict[str, Any] | None = None,
        tenant: str | None = None,
    ) -> MultiQueryResult:
        """Run a MultiQuery pipeline inline (`pipeline`, the JSON with queries/Join/Concat/…/Output) or a saved
        multi-query slug (`slug`). Every referenced slug must be executable by this toolkit; raw SQL nodes, external
        sources and destination steps follow the instance configuration (see qs_validate_pipeline). `tenant` selects a
        QuerySource tenant store schema; omit it for public/legacy slugs. Routing, not security. Results are bounded
        per frame."""
        started = time.monotonic()
        if (pipeline is None) == (slug is None):
            raise QuerysourceToolkitError("pass exactly one of `pipeline` or `slug`")
        await self._open()
        request = dict(conditions or {})
        if slug is not None:
            rec = await self._catalog.get_allowed(slug, tenant=tenant)
            catalog_forced = self._catalog.forced_tenant_conditions(slug, tenant=tenant)
            stored: dict[str, Any] | None = None
            step_filters: dict[str, dict[str, Any]] = {}
            if rec.is_multiquery:
                self._assert_pipeline_inspectable(rec.pipeline)
                stored = rec.pipeline
                step_filters = await self._assert_pipeline_slugs_allowed(stored, tenant=tenant, outer=catalog_forced)
                self._raise_for_issues(await self._policy_check(stored, tenant=tenant))
            self._assert_request_conditions(request, stored)
            columns = {*self.forced_conditions, *catalog_forced, *(k for step in step_filters.values() for k in step)}
            self._assert_model_request(request, columns)
            payload = {**request, **self.forced_conditions, **catalog_forced}
            if stored is not None:
                payload = self._apply_step_filters(payload, stored, step_filters, catalog_forced)
                await self._assert_steps_filterable(stored, payload, step_filters, catalog_forced, tenant)
            else:
                await self._assert_filterable(
                    rec, {**self.forced_conditions, **catalog_forced}, payload, catalog_forced
                )
            mq = _qs.get_multiqs()(slug=slug, conditions=payload, tenant=tenant)  # multi/__init__.py:106-121
        else:
            step_filters = await self._assert_pipeline_slugs_allowed(pipeline, tenant=tenant)
            self._raise_for_issues(await self._policy_check(pipeline, tenant=tenant))
            self._assert_request_conditions(request, pipeline)
            columns = {*self.forced_conditions, *(k for step in step_filters.values() for k in step)}
            self._assert_model_request(request, columns)
            self._assert_model_pipeline(pipeline, columns)
            payload = self._apply_step_filters({**request, **self.forced_conditions}, pipeline, step_filters, {})
            await self._assert_steps_filterable(pipeline, payload, step_filters, {}, tenant)
            mq = _qs.get_multiqs()(
                query=copy.deepcopy(pipeline), conditions=payload, tenant=tenant
            )  # deepcopy: __init__ pops keys (:95-97)
        exc_mod = _qs.get_exceptions()
        self.logger.info("qs_run_multiquery slug=%s inline=%s", slug, pipeline is not None)
        try:
            result, _options = await asyncio.wait_for(
                mq.query(), timeout=self.multiquery_timeout
            )  # :166 ; §8 Q3 option a
        except exc_mod.DataNotFound:
            return multi_to_result(None, max_rows=self.max_rows, started=started)
        except asyncio.TimeoutError as exc:
            raise QuerysourceToolkitError(f"multiquery timed out after {self.multiquery_timeout}s") from exc
        except exc_mod.QueryException as exc:
            raise QuerysourceToolkitError(str(exc)) from exc
        return multi_to_result(result, max_rows=self.max_rows, started=started)

    async def save_multiquery(
        self, slug: str, pipeline: dict[str, Any], description: str, program: str | None = None, overwrite: bool = False
    ) -> SavedSlug:
        """Persist a validated MultiQuery pipeline as a query-slug owned by `program` (forced to the single allowed
        program when this toolkit is tenant-restricted). Requires operator opt-in (allow_write) and user confirmation.
        Refuses to overwrite a slug owned by another program; set overwrite=True to update your own."""
        if not self.allow_write:
            raise WriteDisabledError("save_multiquery is disabled for this toolkit (allow_write=False)")
        program_slug = self.guard.resolve_write_program(program)
        await self._open()
        step_filters = await self._assert_pipeline_slugs_allowed(pipeline)
        self._assert_model_pipeline(
            pipeline, {*self.forced_conditions, *(key for step in step_filters.values() for key in step)}
        )
        validation = await self.validate_pipeline(pipeline)
        self._raise_for_issues(validation)
        return await self._catalog.upsert(
            slug=slug, description=description, pipeline=pipeline, program_slug=program_slug, overwrite=overwrite
        )

    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Bind the request caller and block disabled writes before every tool execution."""
        bind_caller(kwargs.get("_permission_context"))
        if tool_name.endswith("save_multiquery") and not self.allow_write:
            raise WriteDisabledError("save_multiquery is disabled for this toolkit (allow_write=False)")
