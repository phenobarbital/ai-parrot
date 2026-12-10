---
id: F007
query_id: Q001
type: read
intent: "Wiki federation helpers: are fan-out, merge, skip and stale-plane handling reusable outside FederatedWikiStore?"
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F007 — Wiki federation: what is importable and what is bound to FederatedWikiStore

## Summary

`open_namespace_store` is a public module-level coroutine that opens ONE plane read-only from a
`WikiNamespaceConfig` and already runs the stale-schema probe; it needs no repository and no local
writable plane. M4 (`PlanePageResolver`) can reuse it as is. `NamespaceSkip` is a public Pydantic model
with almost the shape the spec gives `PlaneSkip`. The fan-out, merge and routing logic are *methods* of
`FederatedWikiStore` operating on wiki page rows and a module ContextVar; they are a pattern for M2,
not importable helpers. Skip classification (`_skip_for`) and the stale probe (`_assert_plane_readable`)
are private.

How a store turns a `TenantContext` into a physical location differs by backend. The SQLite ontology
store uses only `ctx.tenant_id` (file `sha256(tenant_id).sqlite` under its `root`) and never reads
`ctx.arango_db`; the ArangoDB store selects the database from `ctx.arango_db` and names the graph from
`ctx.tenant_id`. The database name is produced once, by a template in settings
(`ONTOLOGY_DB_TEMPLATE`). For connection details the codebase consistently stores the NAME of an
environment variable, never the value (`dsn_env`, `credentials_env`, `token_env`). Covers Q013 and
the indirection parts of Q005 and Q016.

`wiki/federation.py` holds every availability and composition primitive FEAT-1008 M3 describes for the wiki side: a typed skip record (`NamespaceSkip`, reasons `unbuilt` / `unreachable` / `invalid`), a stale-plane error raised at open time, a classifier that turns an open failure into a skip with a fix hint, a read-only-by-default opener for one namespace, a resolver for all of them, and `FederatedWikiStore` with `_fan_out` / `_merge`. Writes go only to the local plane (`_assert_local`). The helpers are module-level functions typed on `WikiNamespaceConfig` / `BaseWikiStore`, so they are reusable as is for the **wiki-kind** planes; for graph-kind planes only the *shape* (skip record, reasons) is reusable, not the code.

FEAT-566 M13 and FEAT-945 (approved) define how a page in another plane is named and routed: a qualified id `<namespace>::<kind>:<rest>`, or a bare id whose kind belongs to a mounted overlay's `overlay_prefixes` (`_route_bare_overlay_id` → `_prefix_to_namespace`), with neighbours of overlay seeds re-qualified by `_overlay_requalify_neighbors`. The SQL schema plane is mounted this way with `overlay_prefixes=["source", "schema", "table"]`. A `page` value in a graph document should therefore be a wiki page id in this existing grammar, read through `FederatedWikiStore.get_page`, which already resolves the plane from the id — the graph side needs no plane-selection logic of its own for wiki pages.

Opening a built plane from an explicit directory, without resolving a project checkout and read-only by default, already exists per plane service: `SchemaPlaneService.from_dir(plane_dir, *, config=None, read_only=True)`, `GlossaryService.from_dir(plane_dir, *, layer="repo", read_only=True)` (returns an *unbuilt* store instead of failing when the db is missing) and `LedgerService.from_dir(ledger_dir, ...)`; each has a sibling `from_root`. For the generic wiki plane the equivalent is `open_namespace_store(..., read_only=True)` in federation. FEAT-569 (wikitoolkit HTTP MCP) introduced the rootless seams (`read_repair=False`, `LedgerService.from_dir`, `build_wiki_tools()` / `WikiToolBundle`). FEAT-1008 M5 does not need its own plane opener.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 81-96
  symbol: `NamespaceSkip`
  excerpt: |
    class NamespaceSkip(BaseModel):
        name: str
        reason: Literal["unbuilt", "unreachable", "invalid"]
        detail: str = ""
        hint: str = ""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 139-148
  symbol: `StalePlaneError`
  excerpt: |
    class StalePlaneError(RuntimeError):
        """A foreign plane predates the current schema and needs a rebuild.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 149-190
  symbol: `_assert_plane_readable`
  excerpt: |
    async def _assert_plane_readable(store: BaseWikiStore) -> None:
        if not isinstance(store, SQLiteWikiStore) or not store.read_only:
            return

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 368-447
  symbol: `open_namespace_store`
  excerpt: |
    async def open_namespace_store(
        name: str, cfg: WikiNamespaceConfig, *, base_dir: Path,
        read_only: bool = True, arango_timeout: float = DEFAULT_ARANGO_TIMEOUT,
    ) -> tuple[BaseWikiStore, Path | None]:
        ...
        if kind == "store":
            ...
            store = _open_local_plane(storage_dir, wiki_name=name, backend=cfg.backend, read_only=read_only)
            await _assert_plane_readable(store)
            return store, storage_dir
    # Raises FileNotFoundError (plane missing), TimeoutError (ArangoDB), StalePlaneError, ValueError

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 449-468
  symbol: `_skip_for`
  excerpt: |
    def _skip_for(name: str, cfg: WikiNamespaceConfig, exc: BaseException) -> NamespaceSkip:
        if isinstance(exc, FileNotFoundError): ... reason="unbuilt", hint="wikitoolkit build --store ..."
        if isinstance(exc, (StalePlaneError, ValueError, TypeError)): ... reason="invalid"
        return NamespaceSkip(name=name, reason="unreachable", detail=str(exc))

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 785-835
  symbol: `FederatedWikiStore._fan_out`
  excerpt: |
    async def _fan_out(self, call: str, *args, **kwargs) -> list[tuple[str | None, float, list[dict[str, Any]]]]:
        skips: list[NamespaceSkip] = []
        _CALL_SKIPS.set(skips)
        tasks = [getattr(self._local, call)(*args, **kwargs)]
        tasks += [getattr(handle.store, call)(*args, **kwargs) for handle in handles]
        outcomes = await asyncio.gather(*tasks, return_exceptions=True)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 895-925
  symbol: `FederatedWikiStore._route`
  excerpt: |
    namespace, local_id = split_namespaced_id(page_id)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 970-984
  symbol: `FederatedWikiStore.get_page`
  excerpt: |
    try:
        row = await store.get_page(local_id, include_body=include_body)
    except Exception as exc:  # noqa: BLE001 — a broken namespace is a note
        return None

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/sqlite_store.py`
  lines: 205-232
  symbol: `SQLiteOntologyGraphStore._tenant_path`
  excerpt: |
    """ctx: Tenant context; only ``tenant_id`` is used."""
    digest = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()
    path = root / f"{digest}.sqlite"

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 83-110
  symbol: `ArangoOntologyGraphStore`
  excerpt: |
    await self._client.use(ctx.arango_db)
    ...
    await db.create_database(ctx.arango_db)

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py`
  lines: 171-171
  symbol: `ArangoOntologyGraphStore`
  excerpt: |
    graph_name = f"{ctx.tenant_id}_ontology_graph"

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 154-157
  symbol: `ONTOLOGY_DB_TEMPLATE`
  excerpt: |
    ONTOLOGY_DB_TEMPLATE = config.get("ONTOLOGY_DB_TEMPLATE", fallback="{tenant}_ontology")
    ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE = config.get("ONTOLOGY_PGVECTOR_SCHEMA_TEMPLATE", fallback="{tenant}")

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/schema.py`
  lines: 531-546
  symbol: `TenantContext`
  excerpt: |
    class TenantContext(BaseModel):
        tenant_id: str
        arango_db: str
        pgvector_schema: str
        ontology: MergedOntology

- path: `packages/ai-parrot/src/parrot/knowledge/graphindex/factory.py`
  lines: 45-72
  symbol: `make_stub_tenant_context`
  excerpt: |
    def make_stub_tenant_context(tenant_id: str) -> TenantContext:
        """Build a minimal TenantContext for local graph planes."""
        ontology = MergedOntology.model_construct(name="graphindex", ...)
        return TenantContext(tenant_id=tenant_id, arango_db=f"db_{tenant_id}", pgvector_schema=f"schema_{tenant_id}", ontology=ontology)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/models.py`
  lines: 17-26
  symbol: `SchemaPlaneConfig`
  excerpt: |
    dsn_env: str = Field(..., description="Environment variable NAME holding the DSN")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`
  lines: 72-102
  symbol: `SchemaPlaneService.from_dir`
  excerpt: |
    dsn = (dsn_resolver or _env_dsn)(cfg.dsn_env)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 471-477
  symbol: `resolve_namespaces`
  excerpt: |
    async def resolve_namespaces(
        ...
        read_only: bool = True,

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 632-632
  symbol: `FederatedWikiStore`
  excerpt: |
    class FederatedWikiStore(BaseWikiStore):

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 837-837
  symbol: `FederatedWikiStore._merge`
  excerpt: |
    def _merge(

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 1393-1393
  symbol: `FederatedWikiStore._assert_local`
  excerpt: |
    def _assert_local(self, page_id: str) -> str:

- path: `sdd/state/FEAT-566/findings/F004-federation-contract.md`
  lines: -
  wiki_page_id: file:sdd/state/FEAT-566/findings/F004-federation-contract.md (score 1.00, query "cross-plane edges federation qualified id namespace")
  excerpt: |
    opens namespace stores read-only by default, fans out reads ... sends writes only to the local plane

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 927-927
  symbol: `FederatedWikiStore._route_bare_overlay_id`
  wiki_page_id: file:sdd/specs/wiki-federation-fixes.spec.md
  excerpt: |
    def _route_bare_overlay_id(self, page_id: str) -> str | None:

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 1102-1102
  symbol: `FederatedWikiStore.neighbors`
  excerpt: |
    async def neighbors(

- path: `sdd/specs/wiki-federation-fixes.spec.md`
  lines: -
  symbol: `FEAT-945 §1-§3`
  excerpt: |
    FederatedWikiStore routes an unqualified page id to an overlay namespace when the id's kind is one of that overlay's overlay_prefixes (FEAT-566 M13)
    mcp_server.py:286 mounts the SQL schema plane with overlay_prefixes=["source", "schema", "table"]
    _BARE_ID_KIND_RE = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):(?!:)")  # federation.py:77

- path: `packages/ai-parrot/tests/knowledge/wiki/test_federation_overlay.py`
  lines: -
  wiki_page_id: file:tests/knowledge/wiki/test_federation_overlay.py (score 1.00)
  excerpt: |
    Tests for FEAT-566 Module 13: Federation overlay namespace routing.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`
  lines: 60-60
  symbol: `SchemaPlaneService.from_root`
  excerpt: |
    def from_root(cls, root: Optional[Path] = None) -> "SchemaPlaneService":

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py`
  lines: 198-212
  symbol: `GlossaryService.from_dir`
  excerpt: |
    """Open a plane at an explicit directory, creating it only when writable."""
    if read_only and not db_path.is_file():
        store = GlossaryStore.unbuilt(db_path)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 213-213
  symbol: `LedgerService.from_dir`
  excerpt: |
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy: SQLitePragmaPolicy | None = None) -> "LedgerService":

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/structural/service.py`
  lines: 144-144
  symbol: `StructuralService.__init__`
  excerpt: |
    self, store: BaseWikiStore, root: Path, config: WikiProjectConfig, *, read_repair: bool = True

- path: `sdd/state/FEAT-600/findings/F023-rootless-remote-wiki-in-flight.md`
  lines: -
  wiki_page_id: file:sdd/state/FEAT-600/findings/F023-rootless-remote-wiki-in-flight.md (score 0.75)
  excerpt: |
    TASK-3353 StructuralService(read_repair=False) rootless mode; TASK-3354 LedgerService.from_dir(); TASK-3358 build_wiki_tools()/WikiToolBundle extraction

## Notes

- Merged from lanes: FC-001, FC-009, FW-001, FW-005, FW-007.
- Reuse verdict, M4: `open_namespace_store` — reuse as is. It already distinguishes "unbuilt"
  (`FileNotFoundError`), "stale" (`StalePlaneError`) and unreachable, so `PlanePageResolver` only maps
  those exceptions to required/optional behaviour; it must not re-implement a readability probe.
- Reuse verdict, M2 `PlaneSkip`: the spec's `PlaneSkip(name, owner, detail)` duplicates `NamespaceSkip`
  minus `reason`/`hint`, plus `owner`. Either reuse `NamespaceSkip` (owner in `detail`) or keep a
  separate model deliberately because `schema.py`/`ontology` must not import `parrot.knowledge.wiki`
  (the spec's own rule, §7). That is a decision to state, not an accident to repeat.
- Reuse verdict, M2 fan-out: no counterpart to import. `_fan_out` gathers with `return_exceptions=True`
  and records skips in a ContextVar (`_CALL_SKIPS`) so `last_skipped` is per task — the exact mechanism
  the spec describes for `FederatedOntologyStore.last_skipped`. Model on it; it cannot be called.
- Behaviour difference to keep explicit: wiki `get_page` swallows every exception and returns `None`
  (a broken namespace is a note). The spec's fail-closed rule for policies is the opposite and has no
  existing implementation.
- `_skip_for` is private. If M4 wants the same build hints, FEAT-1008 either imports a private name or
  the amendment promotes it to public — say which.
- Reuse verdict, M2 ctx mapping: the spec's per-plane `ctx.model_copy(update={tenant_id: …,
  arango_db: …})` matches how both stores consume the context, and `TenantContext` is a plain
  Pydantic model, so `model_copy` works with no signature change — consistent with the claim that
  FEAT-1007's signatures are unaffected.
- Simplification: `PlaneDef.database` is meaningful only for ArangoDB planes (SQLite ignores
  `arango_db`), and the existing way to derive it is a `{tenant}` template. `PlaneDef.tenant` +
  `PlaneDef.database` therefore duplicate the pair (`tenant_id`, `ONTOLOGY_DB_TEMPLATE`) that
  `TenantOntologyManager.resolve` already applies. The spec should say the plane's `database` template
  defaults to the manager's `db_template`, not to "keep `ctx.arango_db`" — otherwise a remapped
  tenant (`tenant: shared`) keeps the ORIGINAL tenant's database name on ArangoDB and reads the
  wrong database.
- Second gotcha, same root: the ArangoDB graph name is `"{ctx.tenant_id}_ontology_graph"`, so
  remapping `tenant_id` also changes which named graph is traversed. Fine when intended, but it means
  a plane = (database, graph) on ArangoDB and = (root, tenant file) on SQLite; the spec's table
  should show both.
- Reuse verdict, Q2: adopt the `*_env` convention already used three times (`dsn_env`,
  `credentials_env`, `token_env` in wiki/project.py:563). For `kind: graph` planes that means an
  optional `options_env`-style field naming env vars, with `PlaneDef.options` kept for non-secret,
  non-environment values. No new mechanism: `resolve_setting` (wiki/project.py:883) already reads
  navconfig then the environment.
- `make_stub_tenant_context` is the existing way to get a `TenantContext` for a local graph plane
  outside the ontology pipeline — useful for M2 tests and fixtures instead of hand-building contexts.
- Q016 (graphindex composition): the only non-test `TenantContext(` construction outside the tenant
  manager under graphindex/contracts/manuals/bots is this stub; `create_ontology_graph_store` has no
  caller in those packages. GraphIndex does no multi-store routing — nothing to reuse.
- The wiki rule is *skip and warn* (observed live: `namespace 'experience' skipped: unbuilt` on every query in this lane). FEAT-1008's fail-closed rule for policy reads is therefore genuinely new behaviour; only the record type and the classifier are reusable.
- Memory `mem-4ef0fa02d26e` (score in query "cross-plane edges ...") states that FederatedWikiStore rejects cross-namespace edges on write via `_assert_local()`; its page body came back empty, so only the title is evidence. A second writer `_assert_local_or_foreign_destination` exists at federation.py:1435 and was not read.
- [cross-lane: type=read, intent=read federation.py:785-945 to decide whether _fan_out/_merge can be lifted into a store-agnostic helper or are bound to BaseWikiStore row shapes (concept_id, score)]
- The wiki page id indexed is `file:tests/knowledge/wiki/test_federation_overlay.py` (repo-root `tests/`), while the related test listed elsewhere lives under `packages/ai-parrot/tests/`; the exact path was not verified in source.
- The spec id in the research plan (FEAT-532) was not found; the federation-fix spec in the wiki is FEAT-945, and overlay routing is FEAT-566 M13.
- A wiki-kind plane in FEAT-1008 maps one-to-one to a `WikiNamespaceConfig` entry; declaring it again as a `PlaneDef` with its own location fields duplicates the namespace declaration.
- [cross-lane: type=read, intent=read WikiNamespaceConfig (wiki/project.py:188-330) and compare its fields with the spec's PlaneDef for kind=wiki]
- The F023 finding is dated 2026-09-24 and reports FEAT-569 as in progress; `from_dir` and `read_repair` are now present in source, so those tasks landed. `build_wiki_tools()` / `WikiToolBundle` was not confirmed in source in this lane.
- No query surfaced a `from_dir` for `ProcedurePlane`; not verified either way.
- [cross-lane: type=grep, intent=confirm build_wiki_tools / WikiToolBundle exist and whether they give an agent a page reader over a FederatedWikiStore without a repo root]
- [cross-lane: type=read, intent=wiki/procedure/plane.py opening path for a rootless procedure plane]
- [citation-check: stale] packages/ai-parrot/src/parrot/knowledge/ontology/graph_store.py:171 — `ArangoOntologyGraphStore` not in cited range; found at lines [46, 79]
