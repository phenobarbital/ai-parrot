# TASK-6034: Service — re-enrich on taxonomy/model/prompt change and host-only `annotate_table`

**Feature**: FEAT-962 — Schema graph — description provenance, taxonomy refresh and join alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6033
**Assigned-to**: unassigned
**Discovered-from**: `issue:970e8fd2ce95` `issue:cc0f01a75368`

---

## Context

Spec §3 Module 3 (rules R-S1…R-S3). `DatabaseGraphService._refresh` returns early when the physical
signature is unchanged, so a new taxonomy version, model or prompt version never re-enriches
(`issue:970e8fd2ce95`). There is also no way for a host to write a human table annotation
(`issue:cc0f01a75368`). This task fixes both; it reads the `llm` evidence format that TASK-6033 writes
(`detail=f"prompt={_PROMPT_VERSION}"`, `model`).

---

## Scope

**Ladder**: R7 · reuses `SchemaStore.publish_graph` (store.py:193), `_unchanged_report` (graph_service.py:296), `_can_retry_enrichment` (:277) · est. 90 LOC

- R-S1: add a private `_enrichment_current(snapshot)` and require it at BOTH early returns of `_refresh`
  (lines 131 and 140).
- R-S2/R-S3: add `async def annotate_table(...)` with the exact signature of spec §2 "New Public
  Interfaces"; validate, apply human evidence, recompute `enrichment_digest`, publish one revision.
- Write the three M3 tests of spec §4.

**NOT in scope**: enrichment rules (TASK-6033), retrieval (TASK-6035/6036), clearing an annotation
(spec Non-Goal `annotation-removal`), any agent-facing tool (the toolkit stays at five tools).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | R-S1 helper + early returns; `annotate_table` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | 3 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# graph_service.py line 8 today:
from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher  # verified: graph_service.py:8
# extend it to (all exist in graph_enrichment.py: :34, :36, :757 — private but same package; ruff does not select PLC):
from parrot.knowledge.wiki.schema.graph_enrichment import (
    _MAX_DESCRIPTION_CHARS,
    _PROMPT_VERSION,
    GraphEnricher,
    _snapshot_digest,
)
# add `Evidence` to the existing graph_models import block (graph_service.py:9-23; Evidence verified: graph_models.py:105)
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
class DatabaseGraphService:  # line 27; self.store, self.limits, self.enricher, self._connections
    async def close(self) -> None:  # line 95
    async def _refresh(self, connection, previous, targets, sample_policy, access, *, full: bool) -> RefreshReport  # line 110
        # :131  if unchanged and not self._can_retry_enrichment(previous):
        # :140  if unchanged and self._enriched_facts(enriched) == self._enriched_facts(previous):
    def _can_retry_enrichment(self, snapshot: GraphSnapshot) -> bool:  # line 277
    def _connection(self, connection_id: str) -> ConnectionSpec:  # line 343 — raises GraphError("invalid_config")
    def _assert_open(self) -> None:  # line 383
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py
    async def read_graph(self, connection_id: str) -> GraphSnapshot  # line 150 — GraphError("graph_not_built") if absent
    async def publish_graph(self, snapshot: GraphSnapshot, *, expected_revision: int) -> RefreshReport  # line 193
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
def _snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str  # line 757
# graph_models.py: encode_column_id (:657), GraphError(code, message, *, details=None) (:72)

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
class _Enricher:  # line 221 — taxonomy=SimpleNamespace(version="taxonomy-v1"), client=None, model=None, calls
class _BuildAdapter:  # line 242 — scan()/sample()/close(); built from a list of _scan(...) results
def _table(name, columns, *, structural_hash=None) -> TableNode  # line 74
def _scan(tables, relations=(), *, complete=("public",), failures=None) -> CatalogScan  # line 139
def _snapshot(tables, relations=(), *, revision=1, failures=None) -> GraphSnapshot  # line 158 — taxonomy_version "taxonomy-v1"
def _access(tables, *, policy_revision=..., subject_id=..., project=None, sample=None) -> GraphAccess  # line 180
def _sample_policy(*columns, enabled=False) -> SamplePolicy  # line 216
async def _publish(store, snapshot) -> None  # line 312
# service construction pattern (line 332-333):
#   service = DatabaseGraphService(store, (_connection(),), _limits(), enricher)  # type: ignore[arg-type]
#   service._adapters["warehouse"] = adapter  # type: ignore[assignment]
```

### Does NOT Exist

- ~~`DatabaseGraphService.annotate_table`~~ — added here.
- ~~`DatabaseGraphService.clear_annotation`~~ / ~~`remove_annotation`~~ — out of scope.
- ~~`GraphEnricher.prompt_version`~~ — use `_PROMPT_VERSION`.
- ~~`GraphError("invalid_request", ...)` helper~~ — just construct `GraphError("invalid_request", "<message>")`.
- ~~`SchemaStore.update_table()`~~ — publication is always a whole snapshot via `publish_graph`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._refresh",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._can_retry_enrichment",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_snapshot_digest",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.publish_graph",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/store.py#SchemaStore.read_graph"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- The fake `_Enricher` has `model = None` and a `SimpleNamespace` taxonomy without `categories`.
  `_enrichment_current` must treat "no llm evidence" as current and must not touch `taxonomy.categories`;
  `annotate_table` reads `self.enricher.taxonomy.categories`, so its tests set
  `enricher.taxonomy = SimpleNamespace(version="taxonomy-v1", categories=())` (or a real `Taxonomy`).
- Existing idempotence tests (`test_refresh_partial_failure_and_idempotence`,
  `test_identical_refresh_keeps_revision_with_pending_enrichment`) must keep passing: their snapshots use
  `taxonomy_version="taxonomy-v1"`, equal to the fake's version.
- At line 140, a taxonomy-version change must publish even when tables/categories come out identical,
  because `_enriched_facts` does not include `taxonomy_version` — otherwise every later refresh would
  re-enrich forever.
- `annotate_table` never calls the LLM and never echoes the description in error messages (R-S3).
- A generation mismatch between the published snapshot and the configured connection raises
  `GraphError("stale_context", "A new connection generation requires a full build.")` (same message as
  `refresh`).

---

## Implementation Blueprint

### Steps (in order)

1. Extend the imports — *why*: `annotate_table` reuses the enrichment digest and description limit.
2. Add `_enrichment_current` above `_can_retry_enrichment` and guard both early returns — *why*: R-S1.
3. Add `annotate_table` above `close` — *why*: public methods stay together; signature fixed by spec §2.
4. Write the three tests; run the validation commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` (MODIFY) — early returns

```python
# occurrences: 1 each (verified: grep -c on each exact line)
# REPLACE line 131:
        if unchanged and self._enrichment_current(previous) and not self._can_retry_enrichment(previous):
# REPLACE line 140:
        if (
            unchanged
            and self._enrichment_current(previous)
            and self._enriched_facts(enriched) == self._enriched_facts(previous)
        ):
```

### `graph_service.py` (MODIFY) — helper

```python
# occurrences: 1 (verified: grep -c '    def _can_retry_enrichment(self, snapshot: GraphSnapshot) -> bool:' graph_service.py)
# BEFORE — insert above that line (verified: graph_service.py:277)
    def _enrichment_current(self, snapshot: GraphSnapshot) -> bool:
        """Whether stored enrichment was produced under the configured taxonomy, model and prompt version."""
        if snapshot.taxonomy_version != self.enricher.taxonomy.version:
            return False
        prompt = f"prompt={_PROMPT_VERSION}"
        # FILL IN: return False when any table's description_evidence or category_evidence values contain an
        # item with kind == "llm" whose model != self.enricher.model or detail != prompt; True otherwise
        # (no llm evidence is current) — bounded by R-S1, AC6
```

### `graph_service.py` (MODIFY) — `annotate_table`

```python
# occurrences: 1 (verified: grep -c '    async def close(self) -> None:' graph_service.py)
# BEFORE — insert above `    async def close(self) -> None:` (verified: graph_service.py:95)
    async def annotate_table(
        self,
        connection_id: str,
        table_id: str,
        *,
        author: str,
        description: str | None = None,
        category_ids: tuple[str, ...] | None = None,
        support_refs: tuple[str, ...] | None = None,
    ) -> RefreshReport:
        """Publish one revision carrying a human description and/or category annotation.

        Host-only. Validates that the table exists in the published snapshot, that every category id
        exists in the snapshot categories or the taxonomy, that the description is a non-empty single
        paragraph of at most _MAX_DESCRIPTION_CHARS, and that every support ref names a table or column
        of the same partition (default: the table id plus all of its column ids). At least one of
        description/category_ids is required.

        Args:
            connection_id: Configured connection whose published graph is annotated.
            table_id: Canonical table node id inside that partition.
            author: Host-side author label recorded in the human evidence detail.
            description: New human description, or None to leave the description unchanged.
            category_ids: Categories to mark as human-assigned, or None to leave categories unchanged.
            support_refs: Table/column ids the description depends on; defaults to the whole table.

        Returns:
            The publication report of the new revision.

        Raises:
            GraphError: ``invalid_request`` on invalid input, ``stale_context`` on a generation mismatch,
                or the store's revision conflict when another publication won.
        """
        self._assert_open()
        connection = self._connection(connection_id)
        previous = await self.store.read_graph(connection_id)
        if previous.generation != connection.generation:
            raise GraphError("stale_context", "A new connection generation requires a full build.")
        # FILL IN: validation (R-S2/R-S3) — unknown table; neither description nor category_ids; description
        # normalised with " ".join(description.split()) empty or > _MAX_DESCRIPTION_CHARS; unknown category id
        # (snapshot categories ∪ self.enricher.taxonomy.categories); support ref not in {node ids} ∪
        # {encode_column_id(c.ref)} of the partition. Each raises GraphError("invalid_request", <generic message>).
        evidence = Evidence(
            kind="human",
            source_refs=tuple(sorted(refs)),  # FILL IN: `refs` = support_refs or (table_id, *column ids)
            detail=f"host annotation by {author}",
        )
        # FILL IN: updated table = model_copy(update=...) — description + description_evidence=(evidence,)
        # when description is given; when category_ids is given, category_ids = sorted(set(existing) | set(new))
        # and category_evidence = {**existing, **{cid: (evidence,) for cid in new}}.
        # snapshot = previous.model_copy(update={"tables": <sorted by node_id>, "revision": previous.revision + 1})
        # snapshot = snapshot.model_copy(update={"enrichment_digest": _snapshot_digest(snapshot, snapshot.communities)})
        # snapshot = GraphSnapshot.model_validate(snapshot.model_dump(mode="python"))
        # return await self.store.publish_graph(snapshot, expected_revision=previous.revision)
```

**Why this shape**: the signature and docstring are fixed by spec §2; evidence uses the `human` kind that
TASK-6033's enrichment always preserves (R-E1), so annotations survive later refreshes.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` (MODIFY)

```python
# APPEND at end of file — FILL IN the three M3 tests of spec §4 (names verbatim):
#   test_refresh_reenriches_on_taxonomy_or_model_change
#     publish _snapshot((table,)); refresh with an identical _BuildAdapter scan and the fake _Enricher whose
#     taxonomy.version is "taxonomy-v2" -> enricher.calls == 1 and a new revision; separately a snapshot whose
#     table carries Evidence(kind="llm", model="m-old", detail="prompt=enrichment-v3") with enricher.model="m-new".
#   test_annotate_table_publishes_human_evidence
#     revision + 1; description_evidence[0].kind == "human"; category_evidence for each id is human; calls == 0.
#   test_annotate_table_rejects_invalid_input
#     unknown table, unknown category, "" and 241-char description, foreign support ref -> GraphError with
#     code "invalid_request"; store revision unchanged after each.
# — bounded by AC6, AC7
```

### FILL IN checklist

- [ ] `_enrichment_current` llm-evidence check.
- [ ] `annotate_table` validation, refs default, table update, publish.
- [ ] Three tests.

---

## Acceptance Criteria

- [ ] Spec AC6 and AC7 hold, covered by the three tests.
- [ ] Existing `test_graph_runtime.py` tests pass unchanged.
- [ ] `ruff check` clean; `black --line-length 120` unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`

---

## Test Specification

The three M3 tests of spec §4 in `test_graph_runtime.py`, built with `_table`, `_scan`, `_snapshot`,
`_publish`, `_Enricher`, `_BuildAdapter`, `_access`, `_sample_policy`.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes --feature-id FEAT-962`)
2. **Read the spec** (§2 New Public Interfaces, §3 Module 3)
3. **Check dependencies** — TASK-6033 must be `done`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/schema-graph-enrichment-fixes.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6034 schema-graph-enrichment-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6034
- Feature: schema-graph-enrichment-fixes
- Implementation SHA: c6093ac3c9b772c8fc9ba34aae248e040fd7624c
- Closed at (UTC): 2026-12-04T11:37:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deferred | issue:c3652c8e1cec (empty support_refs accepted) |
| review | No corrections |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 601.0s · Tokens: n/a |
| validation | merge tier: 59 passed, exit 0 |
