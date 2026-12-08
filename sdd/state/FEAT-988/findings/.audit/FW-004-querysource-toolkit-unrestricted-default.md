---
id: FW-004
query_id: Q035
type: wiki_query
intent: "QuerysourceToolkit design decisions (U4 unrestricted)."
executed_at: 2026-12-08T01:39:30Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-004 — FEAT-558 U4 made tenancy a static constructor allowlist with `None` = unrestricted; the mcp-local template ships unrestricted with write and raw SQL on

## Summary

The FEAT-558 proposal resolved U4 ("Where does the tenant come from at runtime?") as a static constructor
allowlist `programs=[...]` from the agent config, `None` meaning unrestricted, and deferred per-call derivation
from the session, noting that "the `_permission_context` seam stays available for a later increment". The
`parrot mcp-local` template for the toolkit sets `allow_write: true` and `allow_raw_sql: true` and leaves
`programs` commented out ("omit for unrestricted tenant access"). A recorded lesson states that QuerySource's
`tenant` (a per-schema store) and the toolkit's `programs` allowlist are different axes, and that in-process `QS`
with `request=None` runs no PBAC.

## Citations

- wiki: `file:sdd/proposals/querysource-toolkit-refactor.proposal.md` (Q035 score=28.00), `file:packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml` (score=25.76), `mem-073cac17d5e0` (Q036 score=32.37)

- path: `sdd/proposals/querysource-toolkit-refactor.proposal.md`
  lines: 188
  symbol: `U4`
  excerpt: |
    - [x] **U4 — Where does the tenant come from at runtime?** — *Resolved*: Static constructor allowlist
      `programs=[...]` from the agent config; `None` = unrestricted. *Resolves claims*: C8

- path: `sdd/proposals/querysource-toolkit-refactor.proposal.md`
  lines: 144
  symbol: `What's Untouched`
  excerpt: |
    - Per-call tenant derivation from `UserSession.tenant_id` (U4: constructor allowlist for v1; the
      `_permission_context` seam stays available for a later increment).

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/querysource.yaml`
  symbol: `querysource`
  excerpt: |
    kwargs:
      allow_write: true       # exposes qs_save_multiquery (requires confirmation)
      allow_raw_sql: true
      # programs: [<tenant-slug>, ...]   # omit for unrestricted tenant access

- path: `packages/ai-parrot-tools/src/parrot_tools/querysource/catalog.py`
  symbol: `TenantGuard`
  excerpt: |
    """Allowlist of program_slug values; None means unrestricted (proposal U4)."""

## Notes

- **Meaning for the data catalog — decision reversed.** Decisions 1 and 7 reverse U4: `programs=None` can no
  longer mean "everything". The data catalog is the "later increment" U4 pointed at.
- **File the hard cut must change.** `mcp/_toolkit_templates/querysource.yaml` is the default configuration of
  `parrot mcp-local querysource`; under decision 7 it is where `programs` (tenant for global templates) and
  `allow_uncataloged` are declared. Its current defaults (`allow_raw_sql: true`, `allow_write: true`) let a
  MultiQuery pipeline carry raw SQL nodes and save slugs; the proposal must say whether raw nodes are allowed at
  all for a session-less caller with `public` clearance.
- **Two tenant axes (constraint).** A QuerySource tenant store is a schema (`'{schema}'.queries`), selected by
  `tenant=`; `resolve(None)` falls back to `public.queries`, so a same-named public slug runs instead. A tenant
  definition's runtime `program_slug` equals its schema. A catalog entry of kind `query_slug` must record which
  store the slug lives in, separately from the catalog `tenant` column, or a global template may resolve to a
  different slug per caller.
- `save_multiquery` writes `public.queries`; a saved slug is uncatalogued by construction.
- [cross-lane: type=grep, intent=list every `_toolkit_templates/*.yaml` that configures a database or querysource toolkit, to size the mcp-local side of the hard cut]
