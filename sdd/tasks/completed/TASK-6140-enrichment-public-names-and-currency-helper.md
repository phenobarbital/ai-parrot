# TASK-6140: Public enrichment names, one enrichment-currency check, proposal prompt wording

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6137, TASK-6138
**Assigned-to**: unassigned

**Discovered-from**: `issue:567ab3db914c`

---

## Context

Tidy-ups from the FEAT-962 review (issue `567ab3db914c`, spec §1 problem 8):
`DatabaseGraphService._enrichment_current` (`graph_service.py:393`) repeats `graph_enrichment._enrichment_current`
(`:484`); `graph_service.py` imports three private names from the enricher (`_MAX_DESCRIPTION_CHARS`,
`_PROMPT_VERSION`, `_snapshot_digest`); and the enrichment prompt asks for new categories "by their label" while
FEAT-962 R-E6 says by the label's normalized id. Implements spec §3 rule **R-S3** (Module 1) and **R-E4**
(Module 2). Runs after TASK-6137 (same `graph_service.py`) and TASK-6138 (same `graph_enrichment.py` and
`test_graph_enrichment.py`).

---

## Scope

**Ladder**: R2 · reuses `_enrichment_current` (`graph_enrichment.py:484`) · est. ~30 LOC (shared with TASK-6137/6138)

- Rename `_MAX_DESCRIPTION_CHARS` → `MAX_DESCRIPTION_CHARS` and `_snapshot_digest` → `snapshot_digest` in
  `graph_enrichment.py` and every reference in `graph_service.py` (no aliases).
- Add `snapshot_enrichment_current(snapshot, taxonomy, model)` next to `_enrichment_current`.
- In `graph_service.py`: import only `GraphEnricher, MAX_DESCRIPTION_CHARS, snapshot_digest,
  snapshot_enrichment_current` from the enricher; call the helper at both `_refresh` early returns; delete
  `DatabaseGraphService._enrichment_current`.
- Reword the proposal line of `_enrichment_prompt` (R-E4); keep `_PROMPT_VERSION = "enrichment-v3"`.
- Add two tests to `test_graph_enrichment.py`.

**NOT in scope**: any behavior change of the currency check; `_PROMPT_VERSION` bump (spec §7 decision);
adding a currency method to `GraphEnricher` (the runtime test fake `_Enricher` has none); TASK-6137/6138 logic.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | renames, `snapshot_enrichment_current`, prompt line |
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` | MODIFY | public imports, helper calls, delete duplicate method |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | MODIFY | two new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# after this task (new public names, created here):
from parrot.knowledge.wiki.schema.graph_enrichment import (
    MAX_DESCRIPTION_CHARS, GraphEnricher, snapshot_digest, snapshot_enrichment_current,
)
# graph_enrichment.py already imports GraphSnapshot, Taxonomy, TableNode, CommunityRecord from graph_models (:20-32).
# test_graph_enrichment.py already imports GraphEnricher from graph_enrichment (:10) and Evidence, Taxonomy (:11-26).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
_MAX_DESCRIPTION_CHARS = 240  # :37 — used at :37, :991 (_clean_description)
_PROMPT_VERSION = "enrichment-v3"  # :39 — stays
def _enrichment_current(prior: TableNode, taxonomy: Taxonomy, previous: GraphSnapshot, model: str | None) -> bool:  # :484-494
    # previous.taxonomy_version != taxonomy.version → False; every "llm" evidence item needs model == model and
    # detail == f"prompt={_PROMPT_VERSION}". Reads only taxonomy.version.
def _enrichment_prompt(table, taxonomy, own, samples, limit) -> str | None  # :1041 — proposal line at :1057-1058
def _snapshot_digest(snapshot: GraphSnapshot, communities: tuple[CommunityRecord, ...]) -> str  # :1104 — used at :202

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py
# :8-13 graph_enrichment import block: _MAX_DESCRIPTION_CHARS, _PROMPT_VERSION, GraphEnricher, _snapshot_digest
# _MAX_DESCRIPTION_CHARS also used in annotate_table's docstring (:113) and description check (:147) — TASK-6137
#   rewrote that block, so re-grep before renaming.
# :206 snapshot.model_copy(update={"enrichment_digest": _snapshot_digest(snapshot, snapshot.communities)})
class DatabaseGraphService:  # :31
    async def _refresh(...)  # :225 — early returns:
        # :244 if unchanged and self._enrichment_current(previous) and not self._can_retry_enrichment(previous):
        # :254             and self._enrichment_current(previous)
    def _enrichment_current(self, snapshot: GraphSnapshot) -> bool  # :393-407 — delete
    def _can_retry_enrichment(self, snapshot: GraphSnapshot) -> bool  # :409 — keep
    # self.enricher.taxonomy (has .version) and self.enricher.model are read today by the method being deleted.

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
def _limits(**overrides) -> GraphLimits  # :29;  def _taxonomy() -> Taxonomy  # :48 (version "tax-1")
def _table(...)  # :63;  def _snapshot(tables, relations=()) -> GraphSnapshot  # :99 (taxonomy_version "tax-1")
class _Client  # :123 — answers every prompted table with a description; records calls (kwargs incl. "prompt")
```

### Does NOT Exist
- ~~`GraphEnricher.enrichment_current` / `GraphEnricher.is_current`~~ — do not add; `test_graph_runtime.py`'s
  `_Enricher` fake (`:222`, `_PendingEnricher` `:905`) exposes only `taxonomy`, `model`, `client`, `enrich`.
- ~~`MAX_DESCRIPTION_CHARS`, `snapshot_digest`, `snapshot_enrichment_current`~~ before this task — created here.
- ~~Private aliases (`_snapshot_digest = snapshot_digest`)~~ — the spec forbids them (AC10).
- ~~Other importers of the private names~~ — `git grep` over `packages/` finds only `graph_service.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_enrichment_current",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_snapshot_digest",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_enrichment_prompt",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._refresh",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py#DatabaseGraphService._enrichment_current"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `snapshot_enrichment_current` must return `False` for an empty snapshot whose taxonomy version differs — the
  deleted service method did, and `all()` over zero tables would not. Check the version first.
- Wrap the `_refresh` lines that grow past 120 columns.
- After the renames, `git grep -n -E '_MAX_DESCRIPTION_CHARS|_snapshot_digest' -- packages/ai-parrot/src/parrot/knowledge/wiki/`
  must print nothing (other modules have their own unrelated `_MAX_DESCRIPTION_CHARS`; leave those alone).

---

## Implementation Blueprint

### Steps (in order)
1. Rename the two names in `graph_enrichment.py` — *why*: R-E4, public API for the service.
2. Add `snapshot_enrichment_current` — *why*: one shared currency rule (R-S3).
3. Reword the prompt line — *why*: R-E6 says "normalized id"; keep the version (spec §7).
4. Update `graph_service.py` imports, call sites, and delete the duplicate method — *why*: AC3.
5. Add the two tests; run `ruff check --fix` on the three files and the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '_MAX_DESCRIPTION_CHARS = 240' graph_enrichment.py)
# REPLACE `_MAX_DESCRIPTION_CHARS = 240` (:37) with:
MAX_DESCRIPTION_CHARS = 240
# and the one use in _clean_description (:991): `len(value) > _MAX_DESCRIPTION_CHARS` → `len(value) > MAX_DESCRIPTION_CHARS`
```
```python
# occurrences: 2 (verified: grep -cF '_snapshot_digest' graph_enrichment.py) — :202 (call in enrich) and :1104 (def)
# Rename both: `def _snapshot_digest(` → `def snapshot_digest(`; `_snapshot_digest(base, communities)` → `snapshot_digest(base, communities)`
```
```python
# occurrences: 1 (verified: grep -cF 'def _enrichment_current(prior: TableNode, taxonomy: Taxonomy, previous: GraphSnapshot, model: str | None) -> bool:' graph_enrichment.py)
# AFTER the end of `_enrichment_current` (its body ends at :494 with the closing `)` of `return all(...)`), insert:


def snapshot_enrichment_current(snapshot: GraphSnapshot, taxonomy: Taxonomy, model: str | None) -> bool:
    """Whether a published snapshot's enrichment was produced under this taxonomy version, model and prompt version.

    Args:
        snapshot: The published graph snapshot.
        taxonomy: The configured taxonomy; only its ``version`` is read.
        model: The configured enrichment model.

    Returns:
        False when the snapshot's taxonomy version differs (even with no tables), otherwise whether every table's
        LLM evidence names this model and the current prompt version.
    """
    # FILL IN: return snapshot.taxonomy_version == taxonomy.version and all(
    #          _enrichment_current(table, taxonomy, snapshot, model) for table in snapshot.tables) — bounded by R-S3
```
```python
# occurrences: 1 each (verified: grep -cF on both lines, graph_enrichment.py:1057-1058)
# REPLACE
#             "You may propose new categories in new_categories (label, description, aliases); "
#             "reference them in categories by their label.",
# with:
            "You may propose new categories in new_categories (label, description, aliases); a proposal is kept "
            "only when categories references it by its label's normalized id (lowercase letters and digits, other "
            "characters replaced by underscores).",
```
**Why**: the helper reuses the per-table rule so the service and the enricher can never disagree; the prompt text
now matches what `_apply_llm_output` already maps (`_normalise(...).replace(" ", "_")`).

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_service.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    _MAX_DESCRIPTION_CHARS,' graph_service.py)
# REPLACE the import block :8-13 with:
from parrot.knowledge.wiki.schema.graph_enrichment import (
    MAX_DESCRIPTION_CHARS,
    GraphEnricher,
    snapshot_digest,
    snapshot_enrichment_current,
)
# FILL IN: rename every remaining `_MAX_DESCRIPTION_CHARS` (docstring + description check, as left by TASK-6137) to
#          `MAX_DESCRIPTION_CHARS`, and `_snapshot_digest(` (:206) to `snapshot_digest(` — bounded by AC10
```
```python
# occurrences: 1 (verified: grep -cF 'if unchanged and self._enrichment_current(previous) and not self._can_retry_enrichment(previous):' graph_service.py)
# REPLACE (:244) with:
        current = snapshot_enrichment_current(previous, self.enricher.taxonomy, self.enricher.model)
        if unchanged and current and not self._can_retry_enrichment(previous):
# occurrences: 1 (verified: grep -cF '            and self._enrichment_current(previous)' graph_service.py)
# REPLACE (:254) with:
            and current
# FILL IN: `previous` may be None at :244 — guard: compute `current` only when previous is not None
#          (e.g. `current = previous is not None and snapshot_enrichment_current(...)`) — bounded by R-S3, unchanged behavior
```
```python
# occurrences: 1 (verified: grep -cF '    def _enrichment_current(self, snapshot: GraphSnapshot) -> bool:' graph_service.py)
# DELETE the whole method (:393-407, up to the blank line before `    def _can_retry_enrichment(`).
```
**Why**: R-S3 — one rule, public names only. `previous` is re-read after enrichment at :254 but not reassigned, so
the value computed at :244 is still valid there.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.knowledge.wiki.schema.graph_enrichment import GraphEnricher, build_communities, infer_relations' test_graph_enrichment.py)
# REPLACE that import (:10) with (wrap to 120 columns):
from parrot.knowledge.wiki.schema.graph_enrichment import (
    GraphEnricher,
    build_communities,
    infer_relations,
    snapshot_enrichment_current,
)
```
```python
# Append at the end of the file.


@pytest.mark.asyncio
async def test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version() -> None:
    """The shared currency rule tracks the taxonomy version, the model and the prompt version."""
    orders = _table("orders", (("id", "integer"),))
    enriched = await GraphEnricher(_taxonomy(), _limits(), _Client(), "test-model").enrich(_snapshot((orders,)), None)
    other_taxonomy = Taxonomy(version="tax-2", categories=())

    assert snapshot_enrichment_current(enriched, _taxonomy(), "test-model")
    # FILL IN: assert False for other_taxonomy, for model "other-model", for an empty snapshot
    #          (_snapshot(()) with other_taxonomy), and for a copy whose table description_evidence detail reads
    #          "prompt=enrichment-v2" (model_copy on the table) — bounded by AC3


@pytest.mark.asyncio
async def test_prompt_asks_for_proposals_by_normalized_id() -> None:
    """The prompt tells the model to reference proposals by the normalized id of their label."""
    orders = _table("orders", (("id", "integer"),))
    client = _Client()

    await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    # FILL IN: assert "by its label's normalized id" in client.calls[0]["prompt"] — bounded by AC9
```
**Why**: the first test pins the behavior the service relied on (including the empty-snapshot case); the second
pins the R-E4 wording.

### FILL IN checklist
- [ ] `snapshot_enrichment_current` body — bounded by R-S3.
- [ ] remaining `_MAX_DESCRIPTION_CHARS` / `_snapshot_digest` renames in `graph_service.py` — bounded by AC10.
- [ ] `previous is None` guard at `_refresh` :244 — bounded by R-S3.
- [ ] two test assertion blocks — bounded by AC3, AC9.

---

## Acceptance Criteria

- [ ] `graph_service.py` imports no underscore name from `graph_enrichment`; `DatabaseGraphService._enrichment_current` is gone (spec AC3).
- [ ] `snapshot_enrichment_current` behaves exactly like the deleted method (AC3); `test_refresh_reenriches_on_taxonomy_or_model_change` passes.
- [ ] The prompt asks for proposals by the label's normalized id; `_PROMPT_VERSION == "enrichment-v3"` (AC9).
- [ ] `git grep -n -E '_MAX_DESCRIPTION_CHARS|_snapshot_digest' -- packages/ai-parrot/src/parrot/knowledge/wiki/ packages/ai-parrot/tests/knowledge/wiki/` prints nothing (AC10).
- [ ] `ruff check` is clean on the three changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`
- `pytest packages/ai-parrot/tests/bots/database/test_graph_agent.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
# - test_snapshot_enrichment_current_checks_taxonomy_model_and_prompt_version
# - test_prompt_asks_for_proposals_by_normalized_id
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes-2 --feature-id FEAT-976`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6137 and TASK-6138 must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-enrichment-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; line numbers moved after TASK-6137/6138 — re-grep
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6140 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6140
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: 953f4976f72648184a4db9a3706b60b0272d8649
- Closed at (UTC): 2026-12-05T13:35:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 411.2s · Tokens: n/a |
