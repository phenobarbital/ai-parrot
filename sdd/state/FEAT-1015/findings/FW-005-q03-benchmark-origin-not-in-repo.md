---
id: FW-005
query_id: Q006
type: wiki_query
intent: "Find the benchmark that produced the q03 observation (pageindex_read_segments loop, 240 s cut)."
executed_at: 2026-12-11T20:32:09Z
duration_ms: 0
parent_id: null
depth: 1
---

# FW-005 — The q03 / "promo de fiestas" report is not in the repository; only the tool itself is

## Summary

No matches found for the source report. The wiki query returns PageIndex read-tool tasks and tests,
not a benchmark with a `q03` case; a follow-up grep for `canje|promo de fiestas|pageindex_read_segments`
over text files in `benchmarks/`, `sdd/`, `wiki/`, `docs/`, `examples/`, `packages/*/src`,
`packages/*/tests` and `artifacts/logs` hits only this feature's own state files, the PageIndex
toolkit, its tests, its wiki pages and FEAT-840 tasks. `benchmarks/` holds no PageIndex agentic
benchmark (only `pageindex_embedding_latency/`). The ~100-call / 240 s observation is therefore
user-reported evidence from a run outside the tree (or from untracked/ignored output) and cannot be
re-read here. The tool the model looped on is `read_segments` of the PageIndex toolkit, exposed to
models as `pageindex_read_segments`.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/pageindex/toolkit.py`
  symbol: `read_segments` (tool name `pageindex_read_segments`)
  wiki_page_id: grep hit; related wiki task page file:sdd/tasks/completed/TASK-5309-read-tools.md (score 18.96)
  excerpt: |
    (file matched `pageindex_read_segments`; body not read by this lane)

- path: `sdd/tasks/completed/TASK-5309-read-tools.md`
  wiki_page_id: file:sdd/tasks/completed/TASK-5309-read-tools.md (score 18.96)
  excerpt: |
    TASK-5309: Read tools: list_documents, outline, read_pages, read_segments

- path: `packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py`
  wiki_page_id: file:packages/ai-parrot/tests/knowledge/pageindex/test_read_tools.py (score 18.24)
  excerpt: |
    Read tools: list_documents, outline, read_pages, read_segments (FEAT-840 / TASK-5309).

- path: `wiki/knowledge/pageindex-agentic-retrieval.md`
  excerpt: |
    (file matched `pageindex_read_segments`)

- path: `wiki/knowledge/pageindex-segment-store.md`
  excerpt: |
    (file matched `pageindex_read_segments`)

- path: `benchmarks/pageindex_embedding_latency/README.md`
  wiki_page_id: file:benchmarks/pageindex_embedding_latency/README.md (score 16.79)
  excerpt: |
    PageIndex Embedding Latency Benchmark   # the only PageIndex benchmark in benchmarks/; unrelated to q03

- path: `benchmarks/tool_surface_xclient`
  excerpt: |
    directory present in benchmarks/ (with google_roundtrip_verify/, tool_optimizations/, coder_seat_compare/, …)

## Notes

- Wiki memory `mem-a77cc79259bb`: "PageIndex public read_pages/read_segments reload _load_tree on
  every call" — each of the ~100 looped calls paid a tree reload.
- Absence is from 1 wiki query + 2 greps (one wasted on `artifacts/` binaries, the second restricted
  to text files); `artifacts/` outside `artifacts/logs` was not searched for text.
- [cross-lane: type=read, intent=read pageindex/toolkit.py read_segments: what an unknown doc_id returns (error envelope vs exception vs empty) — it decides whether FEAT-1013's classify_tool_outcome counts it as error/empty (plan Q021)]
- Unknown for the user: where the q03 run's raw output lives (needed to reproduce it as the live E2E "agent recovers" scenario).
