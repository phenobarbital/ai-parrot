---
id: FC-006
query_id: Q008, Q009
type: grep
intent: "QuerysourceToolkit: every place the tenant guard is consulted, and the persisted configuration surface."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-006
---

# FC-006 — Every slug access in `QuerysourceToolkit` funnels through `SlugCatalog.get_allowed` / `SlugCatalog.list`; `_pre_execute` ignores the permission context

## Summary

`TenantGuard(self.programs)` is built once in `__init__` and handed to `SlugCatalog`. All slug reads go through
`self._catalog.get_allowed(slug, tenant=tenant)` (describe, execute, pipeline policy check, multiquery) or
`self._catalog.list(...)` (list_slugs); writes use `guard.resolve_write_program`. `_pre_execute` only blocks
`save_multiquery` when writes are disabled and never reads `_permission_context`. The persisted config model has
nine fields, `programs` being the only scope.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 113-132
  symbol: `QuerysourceToolkit.__init__`
  excerpt: |
    self.guard = TenantGuard(self.programs)
    ...
    self._catalog = SlugCatalog(self._dsn or _qs.default_dsn(), self.guard)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 170-176
  symbol: `QuerysourceToolkit.list_slugs`
  excerpt: |
    records = await self._catalog.list(

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 222-229
  symbol: `QuerysourceToolkit.describe_slug`
  excerpt: |
    rec = await self._catalog.get_allowed(slug, tenant=tenant)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 253-273
  symbol: `QuerysourceToolkit.execute_slug`
  excerpt: |
    rec = await self._catalog.get_allowed(slug, tenant=tenant)  # tenant check first (spec §2)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 713-720
  symbol: `QuerysourceToolkit._policy_check`
  excerpt: |
    await self._catalog.get_allowed(slug, tenant=tenant)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 790-797
  symbol: `QuerysourceToolkit._assert_pipeline_slugs_allowed`
  excerpt: |
    await self._catalog.get_allowed(referenced_slug, tenant=tenant)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 799-825
  symbol: `QuerysourceToolkit.run_multiquery`
  excerpt: |
    rec = await self._catalog.get_allowed(slug, tenant=tenant)
    ...
    await self._assert_pipeline_slugs_allowed(pipeline, tenant=tenant)
    self._raise_for_issues(await self._policy_check(pipeline, tenant=tenant))

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 843-858
  symbol: `QuerysourceToolkit.save_multiquery`
  excerpt: |
    program_slug = self.guard.resolve_write_program(program)
    await self._assert_pipeline_slugs_allowed(pipeline)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/toolkit.py`
  lines: 860-863
  symbol: `QuerysourceToolkit._pre_execute`
  excerpt: |
    async def _pre_execute(self, tool_name: str, /, **kwargs: Any) -> None:
        """Defence in depth: block the write tool even if it were exposed (toolkit.py:455 hook)."""
        if tool_name.endswith("save_multiquery") and not self.allow_write:
            raise WriteDisabledError(...)

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/config.py`
  lines: 10-22
  symbol: `QuerysourceToolkitConfig`
  excerpt: |
    model_config = ConfigDict(extra="forbid")
    programs: list[str] | None = Field(default=None, description="Allowed program slugs (tenants); empty = all")
    allow_write: bool = False
    allow_raw_sql: bool = False
    allow_external_sources: bool = True
    ...
    dsn: str | None = Field(default=None, json_schema_extra={"x-secret": True})

## Notes

- Data-catalog meaning: **seam, small**. One choke point: replace/compose `TenantGuard` inside
  `SlugCatalog.get_allowed` and `SlugCatalog.list` with a per-call catalog decision. Because the guard is
  instance state and the toolkit is shared, the decision needs the caller per call — the `_pre_execute` hook must
  stash the context (ContextVar, as `DatasetManager` does with `_pctx_var`, FC-007) for `get_allowed` to read.
- `tenant` is a tool argument the model supplies (list/describe/execute/run_multiquery). Under the catalog it
  must be checked against the caller's programs, or dropped from the tool schema and resolved by the server as
  `MetricsToolkit` does ("A tenant argument supplied by the model is never honoured", FC-010).
- Raw pipeline nodes (`allow_raw_sql`), external sources (`allow_external_sources`) and inline pipelines in
  `run_multiquery` / `build_linked_dashboard` reach data without a slug; a catalog keyed by slug does not cover
  them. With the hard cut they need an explicit rule (deny unless the entry kind allows it).
- `QuerysourceToolkitConfig` is `extra="forbid"`: a `data_catalog` / `allow_uncataloged` field must be added to
  the model, or stored Agent Studio configs carrying it are rejected.
- `build_linked_surface` / `build_linked_dashboard` (lines 351, 417) persist linked sources that are re-executed
  later by `outputs/a2ui/linked/executor.py` under another identity; the catalog decision must be re-evaluated
  at refresh time, not only at build time.
