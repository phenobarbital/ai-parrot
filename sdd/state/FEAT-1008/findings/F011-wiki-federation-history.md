---
id: F011
query_id: Q020
type: git_log
intent: "History of wiki federation and overlay namespaces."
executed_at: 2026-12-10T12:45:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F011 — federation.py has grown by 20+ commits; several map one-to-one onto FEAT-1008 pieces

## Summary

`knowledge/wiki/federation.py` has 22 non-merge commits since 2026-08-23. Beyond the original
`FederatedWikiStore` + namespace resolver (TASK-2362), history shows: a pluggable wiki backend seam that
was introduced *for an ontology-backed wiki store* (`OntologyLegalWikiStore`, TASK-2498); a
`WikiBackendSpec` registry with backend-neutral namespace dispatch (TASK-4323); overlay namespace routing
(TASK-3234) and routing of bare overlay ids by configured `overlay_prefixes` (TASK-5940, FEAT-945,
2026-12-03); cross-namespace edges — local references to foreign destinations, external neighbours and
external reference health (TASK-2903/2904/2905); and a repository-relative namespace registration for the
experience plane (2026-12-08). Overlay precedence, cross-plane edges and backend-neutral plane dispatch
therefore all have a shipped precedent on the wiki side.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commit 4066e9b144, 2026-08-23)
  symbol: `FederatedWikiStore`
  excerpt: |
    sdd: TASK-2362 FederatedWikiStore + namespace resolver

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commit d479a305ae, 2026-08-27)
  symbol: `OntologyLegalWikiStore`
  excerpt: |
    feat(legal-librarian-answer-layer): TASK-2498 — OntologyLegalWikiStore + pluggable wiki backend seam

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commit 6791d81ce4, 2026-10-15)
  symbol: `WikiBackendSpec`
  excerpt: |
    feat(graphindex-core-seams): TASK-4323 — WikiBackendSpec registry and backend-neutral namespace dispatch

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commits 5394d603fa 2026-09-14, 17924a91f4 2026-12-03)
  symbol: `overlay_prefixes`
  excerpt: |
    feat(federation-overlay): TASK-3234 — Federated overlay namespace routing for ledger IDs
    feat(wiki-federation-fixes): TASK-5940 — route bare overlay ids by configured overlay_prefixes

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commits a02d78dcbb, 576476db7a, 5c441498a8, 2026-09-06)
  symbol: `external references`
  excerpt: |
    TASK-2903 — Allow local references to foreign destinations
    TASK-2904 — Route external neighbors and local incoming references
    TASK-2905 — Classify external reference health without weakening local lint

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commit d6e028b0f1, 2026-12-08)
  symbol: `experience namespace`
  excerpt: |
    fix(experience): register the experience namespace with a repository-relative store

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/federation.py`
  lines: n/a (commits 53c71b3a7d, 5b87ee2b97, bfe9f534bb)
  symbol: `federated meta / symbols / attrs`
  excerpt: |
    TASK-3822 — store meta API (base, sqlite, memory, federated)
    TASK-3829 — federated symbol queries and symbols --ns
    TASK-4025 — Federated attrs reads and namespace routing

## Notes

- Merged from lanes: FG-003.
- Strongest reuse lead of this lane: an ontology-backed store ALREADY plugs into the wiki federation
  (`OntologyLegalWikiStore`, TASK-2498) through a backend seam (`WikiBackendSpec`, TASK-4323). FEAT-1008's
  "wiki-kind plane" (M: `PlanePageResolver`) may be reachable by registering a namespace / backend on the
  existing federation rather than writing a new resolver — and the inverse direction (graph nodes exposed
  as wiki pages) is already built. The codebase lane must read the code to confirm; this lane read only
  commit subjects.
- FEAT-1008's cross-plane edges ("edges are unioned and may point at another plane's node") mirror
  TASK-2903..2905 on the wiki side; the id-namespacing and "health of an external reference" rules there
  are the precedent to align with rather than reinvent.
- FEAT-1008's "higher-precedence plane shadows lower, whole document" is not the same as the wiki overlay
  routing (which routes by id prefix, it does not shadow by `_id`); shadowing itself may still be new.
  Unverified from history alone.
- FEAT-945 (wiki-federation-fixes) merged 2026-12-03 — one week old; its spec is the most recent statement
  of the federation's rules.
  [cross-lane: type=read, intent=read WikiBackendSpec + register_wiki_backend and OntologyLegalWikiStore to decide whether M5 PlanePageResolver reduces to a namespace registration]
  [cross-lane: type=wiki_page, intent=file:sdd/specs/wiki-federation-fixes.spec.md — overlay_prefixes semantics vs FEAT-1008 precedence]
