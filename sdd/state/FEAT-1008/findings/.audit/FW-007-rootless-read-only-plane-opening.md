---
id: FW-007
query_id: Q029
type: wiki_query
intent: "Orient: rootless wiki plane for an agent without a repository (FEAT-569)."
executed_at: 2026-12-10T12:49:57Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-007 — Rootless, read-only plane opening is an established pattern: from_dir on three plane services plus open_namespace_store

## Summary

Opening a built plane from an explicit directory, without resolving a project checkout and read-only by default, already exists per plane service: `SchemaPlaneService.from_dir(plane_dir, *, config=None, read_only=True)`, `GlossaryService.from_dir(plane_dir, *, layer="repo", read_only=True)` (returns an *unbuilt* store instead of failing when the db is missing) and `LedgerService.from_dir(ledger_dir, ...)`; each has a sibling `from_root`. For the generic wiki plane the equivalent is `open_namespace_store(..., read_only=True)` in federation. FEAT-569 (wikitoolkit HTTP MCP) introduced the rootless seams (`read_repair=False`, `LedgerService.from_dir`, `build_wiki_tools()` / `WikiToolBundle`). FEAT-1008 M5 does not need its own plane opener.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`
  lines: 72-83
  symbol: `SchemaPlaneService.from_dir`
  wiki_page_id: sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py#SchemaPlaneService.from_dir (score 1.00, query "rootless wiki plane agent without repository from_dir")
  excerpt: |
    def from_dir(cls, plane_dir: Path, *, config: Optional[SchemaPlaneConfig] = None, read_only: bool = True) -> "SchemaPlaneService":
        """Open a rootless schema plane without resolving a project checkout."""
        store = SchemaStore(plane_dir / "schema.db", wiki_name="schema", read_only=read_only)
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
- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: 368-373
  symbol: `open_namespace_store`
  excerpt: |
    async def open_namespace_store( ... read_only: bool = True,
- path: `sdd/state/FEAT-600/findings/F023-rootless-remote-wiki-in-flight.md`
  lines: -
  wiki_page_id: file:sdd/state/FEAT-600/findings/F023-rootless-remote-wiki-in-flight.md (score 0.75)
  excerpt: |
    TASK-3353 StructuralService(read_repair=False) rootless mode; TASK-3354 LedgerService.from_dir(); TASK-3358 build_wiki_tools()/WikiToolBundle extraction

## Notes

- The F023 finding is dated 2026-09-24 and reports FEAT-569 as in progress; `from_dir` and `read_repair` are now present in source, so those tasks landed. `build_wiki_tools()` / `WikiToolBundle` was not confirmed in source in this lane.
- No query surfaced a `from_dir` for `ProcedurePlane`; not verified either way.
- [cross-lane: type=grep, intent=confirm build_wiki_tools / WikiToolBundle exist and whether they give an agent a page reader over a FederatedWikiStore without a repo root]
- [cross-lane: type=read, intent=wiki/procedure/plane.py opening path for a rootless procedure plane]
