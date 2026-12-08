---
id: FC-010
query_id: Q019
type: grep
intent: "Hard-cut blast radius: construction sites and subclasses of the affected toolkits in src."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 1
lane_id: FC-010
---

# FC-010 — In `packages/*/src` the hard cut touches three construction/subclass sites plus the six toolkit classes themselves

## Summary

Grep over `packages/*/src` for `QuerysourceToolkit(`, `PostgresToolkit(`, `SQLToolkit(`, `BigQueryToolkit(` and
subclasses: one internal construction of `QuerysourceToolkit` (`MetricsToolkit._get_querysource`), one private
`PostgresToolkit` (`PgGraphAdapter`, schema plane), one subclass (`NavigatorToolkit(PostgresToolkit)`), and the
class hierarchy `DatabaseToolkit → SQLToolkit → {PostgresToolkit, BigQueryToolkit}`, `DatabaseToolkit →
{InfluxDBToolkit, ElasticToolkit, DocumentDBToolkit}`. Agents built from stored specs construct toolkits through
`tool_manager.build_toolkit(cls, slug, params)`, so those need no code change, only configuration.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  lines: 43-73
  symbol: `MetricsToolkit._get_querysource`
  excerpt: |
    querysource: QuerysourceToolkit | None = None,
    pctx_provider: Callable[[], Any] | None = None,
    default_tenant: str | None = None,
    ...
    if self._querysource is None:
        self._querysource = QuerysourceToolkit(**self._querysource_kwargs)

- path: `packages/ai-parrot-tools/src/parrot_tools/metrics/toolkit.py`
  lines: 80-84
  symbol: `MetricsToolkit._pre_execute`
  excerpt: |
    """Resolve the effective tenant (D3) for this call and bind it to the current task.
    A tenant argument supplied by the model is never honoured: the tenant comes only from
    the request context, the request-local skill tenant, or the toolkit default."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_adapters.py`
  lines: 262-283
  symbol: `PgGraphAdapter.__init__`
  excerpt: |
    """Configure a read-only toolkit without connecting or exposing its tools."""
    dsn = os.environ.get(connection.credentials_env)
    self._toolkit = PostgresToolkit(dsn=dsn, allowed_schemas=list(connection.schemas),
        primary_schema=connection.schemas[0], read_only=True)

- path: `packages/ai-parrot-tools/src/parrot_tools/navigator/toolkit.py`
  lines: 42-42
  symbol: `NavigatorToolkit`
  excerpt: |
    class NavigatorToolkit(PostgresToolkit):

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/sql.py`
  lines: 46-46
  symbol: `SQLToolkit`
  excerpt: |
    class SQLToolkit(DatabaseToolkit):

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/bigquery.py`
  lines: 19-19
  symbol: `BigQueryToolkit`
  excerpt: |
    class BigQueryToolkit(SQLToolkit):

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/influx.py`
  lines: 15-15
  symbol: `InfluxDBToolkit`
  excerpt: |
    class InfluxDBToolkit(DatabaseToolkit):

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/elastic.py`
  lines: 15-15
  symbol: `ElasticToolkit`
  excerpt: |
    class ElasticToolkit(DatabaseToolkit):

- path: `packages/ai-parrot/src/parrot/bots/database/toolkits/documentdb.py`
  lines: 15-15
  symbol: `DocumentDBToolkit`
  excerpt: |
    class DocumentDBToolkit(DatabaseToolkit):

- path: `packages/ai-parrot/src/parrot/interfaces/tools.py`
  lines: 321-332
  symbol: `_strip_server_params`
  excerpt: |
    params = self._strip_server_params(cls, spec.slug, await hydrate_params(spec))
    if spec.slug.lower() == "dataset_manager":
        return await self._register_dataset_manager(spec, params)
    filtered = self._filter_ctor_params(spec.slug, cls.__init__, params)
    instance = self.tool_manager.build_toolkit(cls, spec.slug, {**filtered, **self._fill_server_params(cls)})

## Notes

- Data-catalog meaning: **blast radius, with three special cases**:
  1. `MetricsToolkit` executes metric sources through an internal `QuerysourceToolkit` by calling its methods
     directly (not through `ToolkitTool._execute`), so `_pre_execute` does not run and no `_permission_context`
     is injected on that path. A gate that lives only in `_pre_execute` is bypassed by in-process callers; the
     gate has to sit where the data is reached (`SlugCatalog.get_allowed`) and take the context from a
     ContextVar or an explicit argument. `MetricsToolkit` already has `pctx_provider`.
  2. `PgGraphAdapter` uses `PostgresToolkit` privately as infrastructure (schema-plane scans of configured
     schemas), never as LLM tools. It is a "trusted in-process consumer": it needs an explicit, code-only way to
     opt out of the catalog (constructor flag not settable from stored configuration), or it must stop using the
     toolkit class.
  3. `NavigatorToolkit` subclasses `PostgresToolkit` and pre-sets `exclude_tools` (postgres.py:89); it manages
     Navigator's own tables with its own rules. Whether it goes under the catalog or is exempt is a scope
     decision (`parrot_tools/navigator/toolkit.py` was not read beyond the class line).
- `_strip_server_params` / `_fill_server_params` in `interfaces/tools.py` (enclosing class name not read) are an existing mechanism for constructor
  parameters that stored (user-editable) specs may not set and the server injects. That is the mechanism for
  "`allow_uncataloged` only in server configuration" and for injecting the catalog service into a toolkit.
- The brainstorm's count of ~8 example scripts and ~26 test files was not re-measured in this lane (grep budget).
