---
id: F008
query_id: Q012
type: grep
intent: "Agent-facing wiki page readers: toolkits in parrot_tools.wiki and tools under knowledge/wiki."
executed_at: 2026-12-10T00:00:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F008 — Rootless plane services exist per derived plane; no generic page reader; shadowing has a precedent

## Summary

Derived planes already open without a repository through a `from_dir` classmethod next to `from_root`
(`SchemaPlaneService`, `GlossaryService`, `LedgerService`), and the schema plane exposes a
`SchemaPlaneReader` Protocol. Agent-facing toolkits exist for decisions, glossary, procedure, schema
and code structure — none reads a generic wiki page by id, and nothing under `knowledge/ontology/` or
`knowledge/graphindex/` calls `get_page`. So `PlanePageResolver` has no existing counterpart, but it
should follow the `from_dir` shape. Separately, per-tenant shadowing with a lock on base items is
implemented once already, for skills (FEAT-707). Covers Q005, Q006, Q011, Q012; Q015 only located.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/schema/service.py`
  lines: 36-72
  symbol: `SchemaPlaneService`
  excerpt: |
    class SchemaPlaneReader(Protocol):          # :36
    def from_root(cls, root: Optional[Path] = None) -> "SchemaPlaneService":   # :60
    def from_dir(                                                              # :72

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/service.py`
  lines: 178-198
  symbol: `GlossaryService`
  excerpt: |
    def from_root(cls, root: Path | None = None) -> "GlossaryService":
    def from_dir(

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 183-213
  symbol: `LedgerService`
  excerpt: |
    def from_root(cls, root: Path | None = None) -> "LedgerService":
    def from_dir(cls, ledger_dir: Path, *, sqlite_policy: SQLitePragmaPolicy | None = None) -> "LedgerService":

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/procedure/plane.py`
  lines: 82-82
  symbol: `ProcedurePlane`
  excerpt: |
    class ProcedurePlane:

- path: `packages/ai-parrot-tools/src/parrot_tools/wiki/schema.py`
  lines: 38-128
  symbol: `SchemaPlaneToolkit`
  excerpt: |
    class WikiSchemaLookupTool(_SchemaTool):      # :38
    class WikiSchemaSearchTool(_SchemaTool):      # :63
    class SchemaPlaneToolkit(AbstractToolkit):    # :128

- path: `packages/ai-parrot-tools/src/parrot_tools/wiki/decisions.py`
  lines: 223-223
  symbol: `DecisionToolkit`
  excerpt: |
    class DecisionToolkit(AbstractToolkit):

- path: `packages/ai-parrot-tools/src/parrot_tools/wiki/structural.py`
  lines: 206-206
  symbol: `CodeStructuralToolkit`
  excerpt: |
    class CodeStructuralToolkit(AbstractToolkit):

- path: `packages/ai-parrot/src/parrot/skills/tenancy.py`
  lines: 186-216
  symbol: `SkillView.compose`
  excerpt: |
    def compose(self) -> "SkillView":
        """Recompute the effective indexes for collision cases C1 through C8."""
        ...
        locked_names = {skill.name: skill for skill in globals_ if skill.global_only}
        ...
        "Tenant skill %s (%s) conflicts with global_only skill (%s); dropping tenant skill"

- path: `packages/ai-parrot/src/parrot/skills/models.py`
  lines: 88-90
  symbol: `SkillDefinition.global_only`
  excerpt: |
    global_only: bool = Field(
        description="Tenant skill trees may not shadow this skill by name or trigger (FEAT-707).",

## Notes

- Merged from lanes: FC-010.
- Reuse verdict, M4: no existing generic "read wiki page by id for an agent" component — new code is
  justified. Smaller than specified, though: opening is `open_namespace_store` (FC-001), id parsing is
  `split_namespaced_id` (FC-008), the row shape is known (FC-006). What remains new is the hydrate
  loop, the per-plane store cache and the required/optional rule.
- Two wiki-plane kinds the spec's `kind: wiki` does NOT reach through `get_page`: the schema plane
  (`schema.db`, read through `SchemaPlaneService`/`SchemaPlaneReader`, not `BaseWikiStore`) and the
  procedure plane (`ProcedurePlane`). The user's request named these planes explicitly. Either the
  spec states that `kind: wiki` means "a `wiki.db`-shaped page plane only" and schema/procedure
  planes stay behind their existing toolkits (`SchemaPlaneToolkit`, `WikiProcedureNextTool`), or M4
  grows. Today the spec is silent, which is the kind of gap that produced duplicate code in FEAT-998.
- Reuse verdict, spec Q1 (override granularity): `SkillView.compose` is a shipped, tested answer to
  "tenant layer shadows the shared layer by name, whole item, with an opt-out lock on base items"
  (`global_only`), including a shadowing report. It is the same rule the spec gives graph documents
  (whole-document replacement). It cannot be imported (it is skill-typed), but it supplies (a) the
  precedent for whole-item replacement over field-level merge, and (b) a missing feature: a
  per-document or per-collection lock so a tenant plane cannot shadow a base policy. The spec's
  fail-closed rule covers an unavailable tenant plane; it does not cover a tenant plane that
  *loosens* a base policy.
- `ProcedurePlane` (plane.py:82) was located, not read — Q015 skipped for budget.
  [cross-lane: type=wiki_page, intent=FEAT-891 procedure plane and FEAT-569 rootless wiki — how an agent without a repo opens them]
- Not found in non-test code: any `get_page` / `BaseWikiStore` use under
  `packages/ai-parrot/src/parrot/knowledge/ontology` or `.../graphindex` (search returned only
  `resolve_setting`/project-config imports).
