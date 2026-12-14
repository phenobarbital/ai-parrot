# TASK-6432: Any embedding provider, and vectors that reach the backend

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6430
**Assigned-to**: unassigned

---

## Context

Vectors never reach Postgres through the builder, and the graph embedder only works with providers that return arrays:
OpenAI and Google return lists, so `vectors.ndim` fails and the whole batch is stored without a vector. Implements spec §3
Module 2 (goals G1 and G4).

---

## Scope

**Ladder**: R6 · reuses `EmbeddingRegistry.get_or_create_sync(model_name, model_type)` (`embeddings/registry.py:355`) and `GraphIndexBuilder.build` (`knowledge/graphindex/builder.py:252`) · est. 45 LOC

- `GraphIndexEmbedder`: add `model_type`, the `model_key` property, accept list vectors, embed title and body.
- `GraphIndexBuilder`: replace the two copies of the vector hand-off by `_persist_vectors`, which sends the model and only
  the nodes embedded in this run.
- `GraphIndexBuilder._extract_code` receives the tenant context and passes it to `is_stale`.
- Update the test doubles, whose `upsert_embeddings` does not accept `model` nor `nodes`.

**NOT in scope**: `PostgresPersistence.upsert_embeddings` (TASK-6435); the `GoogleEmbeddingModel` constructor (separate brief); choosing a
provider from `loaders/graphindex.py` or `flowtask.py`, which keep their two arguments.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/embeddings/graphindex.py` | MODIFY | `model_type`, `model_key`, list vectors, body text |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py` | MODIFY | `_persist_vectors`; real `ctx` for `is_stale` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_embed.py` | MODIFY | the fixture keeps building the embedder; body text test |
| `packages/ai-parrot/tests/knowledge/graphindex/test_embedder_adapter.py` | MODIFY | list vectors, provider and key |
| `packages/ai-parrot/tests/knowledge/graphindex/test_builder_protocols.py` | MODIFY | doubles with the new signature; new tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
import numpy as np                                                                        # already in embeddings/graphindex.py:14
from parrot.embeddings.registry import EmbeddingRegistry                                  # already at :16
from parrot.knowledge.graphindex.protocols import EmbeddingPersistence, IncrementalPersistence  # already in builder.py:40
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/embeddings/graphindex.py
class GraphIndexEmbedder:                                                                 # :26
    def __init__(self, model_name: str = "default", dimension: int = 384) -> None: ...     # :39
    async def embed_nodes(self, nodes, batch_size: int = 64) -> list[UniversalNode]: ...   # :55 — sets embedding_ref, None on failure
    async def search_similar(self, query_text: str, top_k: int = 10) -> list[tuple[str, float]]: ...  # :113
    def _get_embed_text(self, node: UniversalNode) -> str: ...                             # :167
    def vectors(self) -> dict[str, np.ndarray]: ...                                        # :178 — last position wins per id

# packages/ai-parrot/src/parrot/embeddings/registry.py
def get_or_create_sync(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any: ...   # :355

# packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py
class GraphIndexBuilder:
    self.persistence, self.embedder                                                       # instance attributes
    async def build(self, sources: SourceConfig, ctx: TenantContext) -> BuildResult: ...   # :152
    async def ingest_document(self, uri: str, ctx: TenantContext) -> IngestResult: ...     # :348
    async def _extract_code(self, sources: SourceConfig) -> tuple[list, list]: ...         # :477
```

### Does NOT Exist
- ~~`HashingGraphEmbedder.vectors`~~, ~~`HashingGraphEmbedder.model_key`~~ — the offline embedder never stores vectors.
- ~~`SourceConfig.ctx`~~ — not a field; that is why `is_stale` receives `None` today.
- ~~an `encode_query`/`to_list` helper in `EmbeddingModel`~~ — wrap the result of `encode` with `np.asarray`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/embeddings/graphindex.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_embed.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_embedder_adapter.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_builder_protocols.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/embeddings/graphindex.py#GraphIndexEmbedder",
    "sym:packages/ai-parrot/src/parrot/embeddings/registry.py#EmbeddingRegistry.get_or_create_sync",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py#GraphIndexBuilder",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py#EmbeddingPersistence"
  ]
}
```

---

## Implementation Notes

- `test_embed.py` builds the embedder with a patched `__init__`, so `_model_type` may be missing there: read it only in
  `model_key`.
- `_extract_code` is called without `ctx` by `test_builder_odoo.py`: keep the argument optional and keep calling
  `is_stale` in that case.
- `embed_nodes` sets `embedding_ref=None` when a batch fails, but `vectors()` still returns the vector that the same id had
  before. Without the filter on `embedding_ref`, that old vector would be stored on the new text.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Edit the embedder — *why*: `_persist_vectors` reads `model_key`.
2. Add `_persist_vectors` and use it in both places — *why*: two copies of the same block is how the fault stayed hidden.
3. Pass `ctx` to `_extract_code`.
4. Update the doubles and write the tests.

### `packages/ai-parrot/src/parrot/embeddings/graphindex.py` (MODIFY)
```python
# occurrences: 1 each — REPLACE __init__'s signature (:39-:43) and the line
# `        self.model = EmbeddingRegistry.instance().get_or_create_sync(model_name)` (:47)
    def __init__(self, model_name: str = "default", dimension: int = 384, *, model_type: str = "huggingface") -> None:
        self._model_name = model_name
        self._model_type = model_type
        self.dimension = dimension

        self.model = EmbeddingRegistry.instance().get_or_create_sync(model_name, model_type)

# AFTER __init__ — insert:
    @property
    def model_key(self) -> str:
        """``"<model_type>:<model_name>"`` — the ``model`` stored with each vector."""
        return f"{self._model_type}:{self._model_name}"

# occurrences: 1 — REPLACE `                vectors = await self.model.encode(texts)` (:78)
                vectors = np.asarray(await self.model.encode(texts), dtype=np.float32)

# occurrences: 1 — REPLACE `            query_vec = (await self.model.encode([query_text])).astype(np.float32)` (:130)
            query_vec = np.asarray(await self.model.encode([query_text]), dtype=np.float32)

# occurrences: 1 — REPLACE `        return node.summary or node.title` (:176)
        if node.body:
            return f"{node.title}\n{node.body}"[:_EMBED_TEXT_CHARS]
        return node.summary or node.title

# AFTER `logger = logging.getLogger(__name__)` (:23) — insert:
#: Characters of title and body that are embedded. Longer texts exceed the input of the supported models.
_EMBED_TEXT_CHARS = 8_000
```
**Why**: `np.asarray` accepts arrays and lists, so both kinds of provider follow the same path. Remove the later
`vectors.astype(np.float32)` (:85), which is now redundant. Document `model_type` in the class `Args:`.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/builder.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c 'await self.persistence.upsert_embeddings(ctx, self.embedder.vectors())' → :252, :399)
# REPLACE each whole block, from `if isinstance(self.persistence, EmbeddingPersistence) and hasattr(self.embedder, "vectors"):`
# to its last `errors.append(f"Embedding persistence failed: {exc}")`:
#   in build(), after "Persistence stage failed"        -> await self._persist_vectors(ctx, all_nodes, errors)
#   in ingest_document(), after "Replace slice failed"  -> await self._persist_vectors(ctx, nodes, errors)

# occurrences: 1 — BEFORE `    async def regenerate_report(self, ctx: TenantContext) -> Path:` (:413) insert:
    async def _persist_vectors(self, ctx: TenantContext, nodes: list[UniversalNode], errors: list[str]) -> None:
        """Hand the vectors of ``nodes`` to a backend that stores them.

        Sends only the nodes embedded in this run, with the model name, so the backend can refuse a vector whose text is
        not the current one.

        Args:
            ctx: Tenant context.
            nodes: Nodes of this run, after the embedding stage.
            errors: A failure is appended here; it never stops the run.
        """
        if not (isinstance(self.persistence, EmbeddingPersistence) and hasattr(self.embedder, "vectors")):
            return
        try:
            known = self.embedder.vectors()
            embedded = [node for node in nodes if node.embedding_ref and node.node_id in known]
            if not embedded:
                return
            stored = await self.persistence.upsert_embeddings(
                ctx,
                {node.node_id: known[node.node_id] for node in embedded},
                model=getattr(self.embedder, "model_key", ""),
                nodes=embedded,
            )
            logger.info("Stored %d vectors for %d embedded nodes", stored, len(embedded))
        except Exception as exc:
            logger.error("Embedding persistence failed: %s", exc)
            errors.append(f"Embedding persistence failed: {exc}")

# occurrences: 1 — `            self._extract_code(sources),` (:174)      -> `            self._extract_code(sources, ctx),`
# occurrences: 1 — the signature of _extract_code (:477) gains `, ctx: TenantContext | None = None`
# occurrences: 1 — `                                sources.ctx if hasattr(sources, "ctx") else None,` (:509) -> `                                ctx,`
```
**Why**: with the real context Postgres and SQLite answer `is_stale`, so unchanged files are skipped instead of failing
with `AttributeError` and being dropped.

### FILL IN checklist
- [ ] `test_builder_protocols.py` doubles — accept `model` and `nodes`, and set `embedding_ref` in `embed_nodes`; bounded
      by the new tests
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] A provider that returns lists works in `embed_nodes` and `search_similar`; one that returns arrays behaves as before
- [ ] `GraphIndexEmbedder("m", 3, model_type="openai").model_key == "openai:m"` and the provider reaches the registry
- [ ] A node with a body is embedded as title and body, cut at 8,000 characters; without a body nothing changes
- [ ] The backend receives only the nodes of the run, with the model; a node whose batch failed is not sent
- [ ] `is_stale` receives the tenant context given to `build`
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_embed.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_embedder_adapter.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_builder_protocols.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_builder.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_builder_odoo.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_embedder_adapter.py — patch EmbeddingRegistry.instance() with a fake whose encode is an AsyncMock
async def test_accepts_list_vectors(): ...        # encode returns [[...], [...]]: refs set, search_similar finds the node
def test_model_type_and_key(): ...                # get_or_create_sync called with ("m", "openai"); model_key "openai:m"
async def test_body_is_embedded(): ...            # texts passed to encode: "title\nbody", cut at 8,000 characters

# packages/ai-parrot/tests/knowledge/graphindex/test_builder_protocols.py
async def test_vectors_carry_model_and_nodes(tmp_path): ...   # one .py file; received ids == ids of the run; model passed
async def test_failed_batch_is_not_sent(tmp_path): ...        # embed_nodes leaves embedding_ref=None: upsert not called
async def test_is_stale_receives_ctx(tmp_path): ...           # double with is_stale records the context object
```
Replace `test_embedding_persistence_receives_vectors` by `test_vectors_carry_model_and_nodes`: it asserts the old
contract, where a vector of an unrelated node was sent.

---

## Agent Instructions

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug graphindex-attributes-temporal-crossing --feature-id FEAT-1022`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in `sdd/tasks/index/graphindex-attributes-temporal-crossing.json`
4. **Verify the Codebase Contract** before writing code; if something changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** — start from the blueprint blocks, complete every `# FILL IN:` marker
7. **Verify** the acceptance criteria — run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src` inside the worktree
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6432 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6432
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: f8b658392137e95a9f7e66a4d62748f38766cd39
- Closed at (UTC): 2026-12-14T23:00:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet (native) · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: 155993 total |
