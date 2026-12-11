---
id: F018
query_id: Q007
type: wiki_page
intent: "helixdb-provider spec: how a sibling provider plans to register in the same four registries; shared pieces it defines."
executed_at: 2026-12-11T21:36:30Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-002]
---

# F018 — FEAT-670 (helixdb-provider) is superseded by FEAT-824 and "must not be started"; the brainstorm treats it as a live sibling

## Summary

`helixdb-provider.spec.md` (FEAT-670, 26 tasks all `pending`) planned a `helixdb` backend on every plane through the FEAT-540 registries. TASK-5251 (FEAT-824, done 2026-11-07) changed its status line to `superseded by FEAT-824` and ADR-0010 records HelixDB as rejected (single writer process, GPL-3.0 Python client). The brainstorm's Parallelism Assessment lists `helixdb-provider (26/26 open)` as an adjacent feature with "trivial additive merges" — that collision does not exist; the 26 tasks are dead weight in the index. Two FEAT-670 design ideas remain relevant as prior art: a backend-neutral `TraversalPattern.traversal_spec` compiled per dialect, and `wikitoolkit migrate --to <backend>` (copy a plane between any two registered wiki backends with a resumable checkpoint). FEAT-670 also decided **projection only** for PageIndex/BookStore, not relocation.

## Citations

- path: `sdd/specs/helixdb-provider.spec.md`
  lines: 14-14
  symbol: `**Status**`
  wiki_page_id: file:sdd/tasks/completed/TASK-5251-licence-adr-feat670-supersession.md (score 0.64, query "helixdb provider spec")
  excerpt: |
    # REPLACE line 14 `**Status**: approved` with:
    **Status**: superseded by FEAT-824 (sdd/specs/ontology-backend.spec.md)
    Completion Note: Completed by sdd-worker, 2026-11-07. Deviations from spec: none

- path: `sdd/specs/helixdb-provider.spec.md`
  symbol: `§1 Goals G4, G10, G11` / `§1 Non-Goals`
  wiki_page_id: file:sdd/state/FEAT-824/findings/F031-feat-670-helixdb-provider-is-approved-and-pending.md (score 0.92)
  excerpt: |
    G10 Ontology traversal patterns can be declared backend-neutrally: TraversalPattern.traversal_spec
        (start, hops, conditions, ordering, projection) compiles to AQL on ArangoDB and to the DSL op-tree on HelixDB
        through a per-dialect compiler registry
    G11 wikitoolkit migrate --to <backend> copies a plane between any two registered wiki backends
    Non-Goals: Full relocation of PageIndex / BookStore into HelixDB ... — projection only.

- path: `sdd/tasks/index/helixdb-provider.json`
  symbol: `FEAT-670`
  wiki_page_id: file:sdd/tasks/index/helixdb-provider.json (score 1.00)
  excerpt: |
    feature_id FEAT-670 · completed_at None · tasks: {pending: 26}

- path: `wiki/knowledge/ontology-backend-programme.md`
  symbol: `What is removed and what is not`
  wiki_page_id: file:wiki/knowledge/ontology-backend-programme.md
  excerpt: |
    The FEAT-670 HelixDB provider is superseded by FEAT-824 and must not be started.

## Notes

- The spec status line was not re-read from disk in this lane; it rests on TASK-5251's completion note.
  [cross-lane: type=grep, intent=confirm line 14 of sdd/specs/helixdb-provider.spec.md reads "superseded by FEAT-824"]
- [cross-lane: type=grep, intent=does TraversalPattern.traversal_spec exist in packages/ai-parrot/src/parrot/knowledge/ontology/schema.py, or only query_template / query_templates]
- A `migrate --to <backend>` tool between registered wiki backends does not appear in the brainstorm; without it a BigQuery plane only receives fresh ingests (the same limitation FEAT-520 accepted for Postgres).
