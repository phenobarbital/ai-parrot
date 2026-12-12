---
id: FW-006
query_id: Q014
type: wiki_page
intent: "Working-memory toolkit as an existing deterministic operator layer; existing artifact store / tool-result envelope (Q014, Q019)."
executed_at: 2026-12-12T01:17:00Z
duration_ms: 0
parent_id: null
depth: 2
---

# FW-006 — `WorkingMemoryToolkit` is already a typed, code-free operator layer with data-by-reference, and a versioned `ArtifactStore` contract exists (FEAT-538)

## Summary

`WorkingMemoryToolkit` (core, `tool_prefix = "wm"`) states the report's "data by reference" rule as its design: "The agent NEVER sees raw DataFrames — only compact summaries (shape, dtypes, stats, small preview)". `compute_and_store(spec)` executes a declarative DSL — "never arbitrary code" — with operations `filter, aggregate, join, merge, correlate, pivot, rank, window, sort, select, rename, fillna, drop_duplicates, group_correlate, describe`; `merge_stored`, `summarize_stored`, `import_from_tool` and `list_tool_dataframes` bridge the REPL namespace. Separately, `parrot/interfaces/artifact_store.py` defines a scoped, versioned, byte-bounded `ArtifactStore` protocol (`put`, `get_version`, `load_payload`, `invalidate`, `list`, `evict`) and `working_memory/task_memory/blob.py` an immutable Parquet `ArtifactBlobStore` with checksums and content fingerprints. A wiki query for "ToolResult artifact store" returned no envelope class named `ToolResult` in the wiki results (only a docstring mention "ToolResult-shaped error dict" in DatasetManager).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py`
  symbol: `WorkingMemoryToolkit`
  lines: 47-1031
  wiki_page_id: sym:packages/ai-parrot/src/parrot/tools/working_memory/tool.py#WorkingMemoryToolkit (score 1.00)
  excerpt: |
    class WorkingMemoryToolkit(TaskMemoryToolsMixin, AbstractToolkit):
        The agent NEVER sees raw DataFrames — only compact summaries (shape, dtypes, stats, small preview).
        name: str = "working_memory";  tool_prefix: str = "wm"

- path: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py`
  symbol: `WorkingMemoryToolkit.compute_and_store`
  lines: 653-714
  wiki_page_id: sym:…/tool.py#WorkingMemoryToolkit.compute_and_store (score 0.16)
  excerpt: |
    async def compute_and_store(self, spec: Union[OperationSpecInput, dict], turn_id=None, description="") -> dict:
        """Execute a declarative data operation (DSL) and store the result.
        The agent sends a structured spec — never arbitrary code.
        Operations: filter, aggregate, join, merge, correlate, pivot, rank, window, sort, select, rename,
        fillna, drop_duplicates, group_correlate, describe."""

- path: `packages/ai-parrot/src/parrot/tools/working_memory/tool.py`
  symbol: `WorkingMemoryToolkit.summarize_stored`
  wiki_page_id: sym:…/tool.py#WorkingMemoryToolkit.summarize_stored (score 0.31)
  excerpt: |
    Merge + aggregate stored DataFrames in one step.

- path: `packages/ai-parrot/src/parrot/interfaces/artifact_store.py`
  symbol: `ArtifactStore`
  wiki_page_id: file:packages/ai-parrot/src/parrot/interfaces/artifact_store.py
  excerpt: |
    class ArtifactStore: Scoped, versioned, byte-bounded storage behind the catalog (D1).
        def put(self, scope, key, value): Register a value, allocating or incrementing its version.
        def load_payload(self, scope, ref): Materialize a version's payload under a hard byte ceiling.
        def invalidate(self, scope, ref): Mark one version's content as no longer valid evidence.

- path: `packages/ai-parrot/src/parrot/tools/working_memory/task_memory/blob.py`
  symbol: `ArtifactBlobStore`
  wiki_page_id: file:sdd/state/FEAT-746/findings/.audit/FW-005-working-memory-task-memory-blob.md (score 0.52) — second-hand digest
  excerpt: |
    class BlobRef(BaseModel, frozen): key, blob_format, checksum (ck_), byte_size, content_fingerprint (fp_), kind, row_count
    class ArtifactBlobStore: publish(scope, ref, value) -> BlobRef  # immutable per version

## Notes

- **Reuse**: the report's `ArtifactStore` / `ArtifactRef` / `Provenance.input_hash` map onto `ArtifactStore` + `BlobRef.content_fingerprint`; the VizToolkit draft's "~~ArtifactStore~~ does not exist" line is **stale** (the Protocol exists since FEAT-538; verify with the codebase lane before the spec repeats it).
- **Extend instead of new StatsToolkit scaffolding**: the DSL already has `correlate`, `group_correlate`, `describe`, `window`, `rank`, `pivot`. Hypothesis tests / `compare_groups` could be new *operations* of this DSL (one executor each) rather than a new toolkit with a new handle system. Trade-off for the proposal: WM keys vs DatasetManager names are two handle namespaces today (bridged by `import_from_tool` / `_stage_missing_sources`).
- **Overlap to resolve**: three declarative transform layers now exist — WM `OperationSpecInput` DSL, A2UI `TransformSpec` DSL (FW-007), semantic `SemanticQuery`. A new DuckDB `QueryToolkit` would be a fourth.
- Prior research digests reached the same conclusion for other features: `sdd/state/FEAT-746/findings/.audit/FC-005-working-memory-toolkit.md`, `sdd/state/FEAT-747/findings/.audit/FW-004-working-memory-toolkit.md` ("no handle/descriptor/provenance type, no Arrow/Polars").
- [cross-lane: type=grep, intent=is there a `class ToolResult` in parrot/tools/abstract.py (envelope with status/result/metadata) and what fields it has — the report proposes a new `ToolResult`]
- [cross-lane: type=read, intent=list `OperationSpecInput` operation enum and whether `correlate` returns p-values]
