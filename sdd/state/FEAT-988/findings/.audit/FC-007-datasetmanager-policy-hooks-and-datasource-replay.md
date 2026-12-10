---
id: FC-007
query_id: Q010, Q011, Q012, Q022
type: read
intent: "DatasetManager policy hooks, the DatasourceSpec replay path (agent build and session contexts), and QuerySlugSource tenant/principal."
executed_at: 2026-12-08T00:45:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FC-007
---

# FC-007 — `DatasetManager` already has the full pattern: ContextVar-scoped context, guards that fail open without it, and one `DatasourceSpec` replay function used by both agent build and session contexts

## Summary

`DatasetManager` takes `policy_guard` and `dataplane_guard`; `_pre_execute` stores the per-call context in a
module ContextVar (`_pctx_var`) and does a Layer-2 `can_read_dataset` check. Every guard call site is written
`if self._policy_guard and pctx` — no guard or no context means no enforcement. `_make_source` wraps a source in
`AuthorizingDataSource` only when a data-plane guard is configured. `replay_datasources(datasources)` turns
`DatasourceSpec` descriptors into registered datasets and is called from the agent-build path
(`_register_dataset_manager` in `interfaces/tools.py`; enclosing class name not read) and from the session-context path
(`UserObjectsHandler._register_context_datasources`). `QuerySlugSource` already accepts `tenant` and a
`principal` that never enters the cache key.

## Citations

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 770-828
  symbol: `DatasetManager.__init__`
  excerpt: |
    policy_guard: Optional["DatasetPolicyGuard"] = None,
    dataplane_guard: Optional["DataPlanePolicyGuard"] = None,
    ...
    self.contexts: Dict[str, List[Any]] = dict(contexts or {})
    self._policy_hidden: Dict[str, DatasetEntry] = {}  # entries the access policy currently denies

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 867-901
  symbol: `DatasetManager._make_source`
  excerpt: |
    if self._dataplane_guard is None:
        ...
    return AuthorizingDataSource(
        ...
        guard=self._dataplane_guard,
        pctx_provider=lambda: _pctx_var.get(None),

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3144-3204
  symbol: `DatasetManager._pre_execute`
  excerpt: |
    pctx = kwargs.get("_permission_context")
    token = _pctx_var.set(pctx)
    ...
    if not self._policy_guard or not pctx:
        return
    ...
    allowed = await self._policy_guard.can_read_dataset(pctx, resolved)

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 3100-3142
  symbol: `DatasetManager.get_tools_filtered`
  excerpt: |
    tools = await super().get_tools_filtered(permission_context, resolver)
    if not self._policy_guard:
        return tools
    allowed_datasets: Set[str] = await self._policy_guard.filter_datasets(
        permission_context, list(self._datasets.keys()))

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 2444-2493
  symbol: `DatasetManager.replay_datasources`
  excerpt: |
    adapter = TypeAdapter(DatasourceSpec)
    for raw in datasources:
        ds = raw if isinstance(raw, BaseModel) else adapter.validate_python(raw)
        if ds.kind == "query_slug":
            await self.add_dataset(ds.name, query_slug=ds.slug, permanent_filter=ds.permanent_filter, ...)
        elif ds.kind == "sql":
            await self.add_dataset(ds.name, query=ds.sql, driver=ds.driver, dsn=ds.dsn, credentials=ds.credentials, ...)
        elif ds.kind == "table":
            await self.add_table_source(ds.name, ds.table, ds.driver, dsn=ds.dsn, credentials=ds.credentials, ...)

- path: `packages/ai-parrot/src/parrot/interfaces/tools.py`
  lines: 334-353
  symbol: `_register_dataset_manager`
  excerpt: |
    datasources = params.pop("datasources", [])
    contexts = params.pop("contexts", None) or {}
    ...
    if has_contexts:
        dataset_manager.contexts = dict(contexts)  # FEAT-949: activated per user session, not replayed here
    await dataset_manager.replay_datasources(datasources)

- path: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
  lines: 556-601
  symbol: `UserObjectsHandler._register_context_datasources`
  excerpt: |
    descriptor = raw if isinstance(raw, BaseModel) else adapter.validate_python(raw)
    if descriptor.kind == "query_slug":
        dataset_manager.add_query(descriptor.name, descriptor.slug, description=..., permanent_filter=...)
    else:
        replayed = await dataset_manager.replay_datasources([descriptor])

- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/sources/query_slug.py`
  lines: 84-130
  symbol: `QuerySlugSource`
  excerpt: |
    def __init__(self, slug, prefetch_schema_enabled=True, permanent_filter=None, *,
                 tenant=None, is_multiquery=False, multi_output=None, principal=None, definition=None)
    ...
    # cache_key: "qs:{slug}[:f={hash}][:t={tenant}]" — "The principal is NEVER part of the key."

## Notes

- Data-catalog meaning: **template and integration path**. A catalog entry whose payload is a `DatasourceSpec`
  can be materialized with the existing `replay_datasources` — no new registration code. The session-context
  builder (`_register_context_datasources`, FEAT-949) is the exact shape of "resolve the catalog for this caller
  and build a session catalog": a filtered catalog is a context whose profile is computed, not declared.
- `replay_datasources` passes `dsn` / `credentials` straight from the descriptor; decision 8 (named connection,
  no DSN in the entry) needs a resolution step before replay, or a catalog-specific descriptor variant.
- The replay path for `query_slug` (`add_dataset` / `add_query`) does not pass `tenant` to `QuerySlugSource`;
  `QuerySlugDatasource` in `config.py` has no `tenant` field. A global-template entry "run with the caller's
  tenant" (decision 5) needs the tenant threaded at materialization time. `QuerySlugSource.tenant` is part of
  the cache key, so per-tenant materialization is cache-safe.
- Fail-open by construction: with the hard cut applied to DatasetManager as well, every
  `if self._policy_guard and pctx` site is a place where a missing context currently means "allow".
  The owner's hard cut names DatabaseToolkit and QuerysourceToolkit; whether DatasetManager also flips to
  deny-without-context is not stated in the source.
- `get_tools_filtered` computes `allowed_datasets` but keeps every tool (all tools are generic); visibility of
  dataset names to the LLM is handled elsewhere (`list_datasets` filters at lines 3307-3327, and the server-side
  `filter_datasets_for_request`).
