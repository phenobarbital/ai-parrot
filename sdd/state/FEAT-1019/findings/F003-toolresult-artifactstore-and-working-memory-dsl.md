---
id: F003
query_id: Q035
type: grep
intent: "Tool result envelope and artifact persistence in core: ToolResult class, artifact store, provenance/cache"
executed_at: 2026-12-12T02:14:00Z
duration_ms: 0
parent_id: null
depth: 2
merged_from: [FC-003, FW-006]
---

# F003 — `ToolResult` and two `ArtifactStore`s already exist; `Provenance` does not

## Summary

Both reference docs state that `ToolResult` / `ArtifactRef` / `ArtifactStore` "do not exist". At HEAD a core `ToolResult` Pydantic model exists in
`parrot/tools/abstract.py` (success/status/result/error/metadata/files/images/display_data) and is what the stats/forecast tools return. A
scoped, versioned, byte-bounded `ArtifactStore` **Protocol** exists in `parrot/interfaces/artifact_store.py` (put / get_current / get_version /
load_payload / invalidate / list / evict / drop_alias / transaction), and a concrete `ArtifactStore` class in `parrot/storage/artifacts.py`
is injected as `app["artifact_store"]` and used by the agent, infographic and ui-surfaces handlers. `DatasetManager.drain_artifacts()` already
moves per-turn artifacts onto the `AIMessage`. No class named `Provenance` and no `ArtifactRef` exists (0 `class Provenance` hits).

`WorkingMemoryToolkit` (core, `tool_prefix = "wm"`) states the report's "data by reference" rule as its design: "The agent NEVER sees raw DataFrames — only compact summaries (shape, dtypes, stats, small preview)". `compute_and_store(spec)` executes a declarative DSL — "never arbitrary code" — with operations `filter, aggregate, join, merge, correlate, pivot, rank, window, sort, select, rename, fillna, drop_duplicates, group_correlate, describe`; `merge_stored`, `summarize_stored`, `import_from_tool` and `list_tool_dataframes` bridge the REPL namespace. Separately, `parrot/interfaces/artifact_store.py` defines a scoped, versioned, byte-bounded `ArtifactStore` protocol (`put`, `get_version`, `load_payload`, `invalidate`, `list`, `evict`) and `working_memory/task_memory/blob.py` an immutable Parquet `ArtifactBlobStore` with checksums and content fingerprints. A wiki query for "ToolResult artifact store" returned no envelope class named `ToolResult` in the wiki results (only a docstring mention "ToolResult-shaped error dict" in DatasetManager).

## Citations

- path: `packages/ai-parrot/src/parrot/tools/abstract.py`
  lines: 392-419
  symbol: `ToolResult`
  excerpt: |
    class ToolResult(BaseModel):
        """Standardized tool result format."""
        success: bool = Field(default=True, ...)
        status: str = Field(default="success", ...)
        result: Any = Field(description="The actual result of the tool operation")
        error: Optional[str] = ...
        metadata: Dict[str, Any] = Field(default_factory=dict, ...)
        files: Optional[list] ...; images: Optional[list] ...
        voice_text: Optional[str] ...; display_data: Optional[Dict[str, Any]] ...


- path: `packages/ai-parrot/src/parrot/interfaces/artifact_store.py`
  lines: 152-403
  symbol: `ArtifactStore` (Protocol)
  excerpt: |
    ArtifactStore — class L152-403: Scoped, versioned, byte-bounded storage ...
    put L161-218: Register a value, allocating or incrementing i[ts version]
    get_current L220-240 · get_version L242-264 · load_payload L266-295 · invalidate L297-324
    list L326-358 · evict L360-375 · drop_alias L377-391 · transaction L393-399


- path: `packages/ai-parrot/src/parrot/interfaces/artifact_store.py`
  lines: 71-148
  symbol: `PayloadRefusal`, `PayloadResult`, `ArtifactPage`


- path: `packages/ai-parrot/src/parrot/storage/artifacts.py`
  lines: 54-54
  symbol: `ArtifactStore` (concrete)


- path: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
  lines: 4070-4152
  symbol: (artifact persistence on a turn)
  excerpt: |
    artifact_store = self.request.app.get("artifact_store")
    if artifact_store and user_id and session_id:
        ... artifact_store.save_artifact(


- path: `packages/ai-parrot-server/src/parrot/handlers/ui_surfaces.py`
  lines: 375-567
  symbol: `_artifact_store` / `artifact_store.get_artifact(`


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 945-953
  symbol: `DatasetManager.drain_artifacts`
  excerpt: |
    """Return accumulated artifacts and clear the internal list.
    Called by the owning agent after a completion round to transfer
    artifacts (e.g. executed SQL queries) onto the AIMessage."""


- path: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`
  lines: 132-156
  symbol: `_terminal_fetch_error`
  excerpt: |
    Build the ToolResult-shaped error dict ...


- path: `packages/ai-parrot-tools/src/parrot_tools/tool_optimizations/patches.py`
  lines: 599-599
  symbol: `ArtifactStore` (a third, unrelated class of the same name)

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

<!-- from FC-003 -->
- CONTRADICTS VizToolkit §6 "Does NOT Exist: ~~`ToolResult`, `ArtifactRef`, `ArtifactStore`~~" and DataAnalystAgent.md Fase 0
  ("`ToolResult`/`ArtifactStore`/`Provenance`" as new work). Only `ArtifactRef` and `Provenance` are truly absent.
- Reuse path for the doc's envelope: keep the existing `ToolResult`; carry `summary` in `result`, citable `metrics` / `warnings` /
  `provenance` inside `metadata` (already a free dict) or as a typed sub-model stored there — no new envelope class, no change to the
  ~hundreds of tools that return `ToolResult`. A NEW class with the same name `ToolResult` (as the doc sketches, different fields) would
  collide with `parrot.tools.abstract.ToolResult`.
- Three classes are named `ArtifactStore`; the spec must say which one it means. Their method vocabularies differ (`put/get_current`
  on the Protocol vs `save_artifact/get_artifact` at the handler call sites) — I did not read `storage/artifacts.py` beyond its class line,
  so whether the concrete class implements the Protocol is UNVERIFIED.
- [cross-lane: type=wiki_page, intent=parrot/interfaces/artifact_store.py — which feature introduced the Protocol, and is the working-memory task_memory `artifacts.py` its backend?]
<!-- from FW-006 -->
- **Reuse**: the report's `ArtifactStore` / `ArtifactRef` / `Provenance.input_hash` map onto `ArtifactStore` + `BlobRef.content_fingerprint`; the VizToolkit draft's "~~ArtifactStore~~ does not exist" line is **stale** (the Protocol exists since FEAT-538; verify with the codebase lane before the spec repeats it).
- **Extend instead of new StatsToolkit scaffolding**: the DSL already has `correlate`, `group_correlate`, `describe`, `window`, `rank`, `pivot`. Hypothesis tests / `compare_groups` could be new *operations* of this DSL (one executor each) rather than a new toolkit with a new handle system. Trade-off for the proposal: WM keys vs DatasetManager names are two handle namespaces today (bridged by `import_from_tool` / `_stage_missing_sources`).
- **Overlap to resolve**: three declarative transform layers now exist — WM `OperationSpecInput` DSL, A2UI `TransformSpec` DSL (FW-007), semantic `SemanticQuery`. A new DuckDB `QueryToolkit` would be a fourth.
- Prior research digests reached the same conclusion for other features: `sdd/state/FEAT-746/findings/.audit/FC-005-working-memory-toolkit.md`, `sdd/state/FEAT-747/findings/.audit/FW-004-working-memory-toolkit.md` ("no handle/descriptor/provenance type, no Arrow/Polars").
- [cross-lane: type=grep, intent=is there a `class ToolResult` in parrot/tools/abstract.py (envelope with status/result/metadata) and what fields it has — the report proposes a new `ToolResult`]
- [cross-lane: type=read, intent=list `OperationSpecInput` operation enum and whether `correlate` returns p-values]
