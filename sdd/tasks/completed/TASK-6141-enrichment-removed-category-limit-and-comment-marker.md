# TASK-6141: Enrichment — pin the removed-category limit, keep the comment marker on refresh, restore docstrings

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6138, TASK-6140 (both done)
**Assigned-to**: unassigned

**Discovered-from**: `issue:28a22c7530a8`
**Discovered-from**: `issue:304ef14b0cd8`
**Discovered-from**: `issue:4c46330f1068`

---

## Context

The final review of this feature (TASK-6137..6140) filed three enrichment follow-ups against the branch itself
(spec §1 problem 9, rev 0.2):

- `issue:28a22c7530a8` (major): R-E1's `blocked` set holds only while the removed record is in the snapshot.
  The user decided (2026-12-05) to **narrow AC4 and document the limit** — no schema change. This task pins the
  current behaviour with a test and states the limit in `_accept_proposals`' docstring. No logic change.
- `issue:304ef14b0cd8` (minor): when R-E2's pruning leaves no evidence item, the record takes the asserting table's
  model evidence, which has no `comment` item when that table has no comment. The label and description were
  written from a commented prompt, so partial callers now pass `_comment_prompted` (`graph_retrieval.py`). Fix:
  keep a comment marker (spec R-E2 *Comment marker*).
- `issue:4c46330f1068` (low): `_apply_llm_output`'s one-line docstring no longer explains how replies and refreshes
  apply (spec R-E5).

Implements spec §3 Module 2: R-E1 *Limit*, R-E2 *Comment marker*, R-E5; acceptance criteria AC4, AC5, AC13.

---

## Scope

**Ladder**: R1 · reuses `Evidence` (already imported, `graph_enrichment.py:25`) and the refresh branch at `:699-701` · est. ~25 LOC + 2 tests

- R-E2 comment marker in the refresh branch of `_apply_llm_output`.
- R-E5: Google-style docstrings for `_apply_llm_output` and `_accept_proposals` (the latter states the R-E1 limit).
- Two new tests in `test_graph_enrichment.py`.

**NOT in scope**: any change to `_accept_proposals`' matching logic or `_merge_categories` (the AC4 limit is accepted,
not fixed); a `Taxonomy` field; `_PROMPT_VERSION`; retrieval (`graph_retrieval.py` belongs to TASK-6142).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | refresh branch of `_apply_llm_output`; two docstrings |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | MODIFY | two new tests appended |

---

## Codebase Contract (Anti-Hallucination)

Verified on the FEAT-976 branch at `a236e0169e`.

### Verified Imports
```python
# graph_enrichment.py already imports Evidence from graph_models (:20-30, Evidence at :25). No new import.
# test_graph_enrichment.py already imports CategoryRecord (:17), Evidence (:28), encode_column_id (:29),
# GraphEnricher (from graph_enrichment, :10-15) and pytest (:8).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py
class Evidence(BaseModel):  # :105 — frozen; kind: Literal["catalog","name","type","constraint","comment","llm","human","sample"],
                            #   source_refs: tuple[str, ...], detail: str, model: str | None = None, prompt_digest: str | None = None

# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
def _comment_evidence(table: TableNode) -> tuple[Evidence, ...]  # :436 — (Evidence(kind="comment", source_refs=(table.node_id,), detail="table comment in prompt"),) or ()
def _is_llm_category(category: CategoryRecord, taxonomy: Taxonomy) -> bool  # :448
def _own_categories(table, existing, taxonomy) -> tuple[CategoryRecord, ...]  # :455 — every evidence item's refs ⊆ the table's refs
def _pruned_support(evidence: tuple[Evidence, ...], current_refs: set[str]) -> tuple[Evidence, ...]  # :601
def _apply_llm_output(tables, targets, replies, taxonomy, samples, existing, *, model) -> tuple[tuple[TableNode, ...], tuple[CategoryRecord, ...]]  # :624
    # :634 docstring: """Apply replies and return accepted proposals and refreshed model categories."""
    # :692 model_evidence = (_llm_evidence(table, model, prompt_digest), *_comment_evidence(table))
    # :693-701 the refresh loop; :699 pruned = _pruned_support(record.evidence, current_refs)
    # :700 if pruned != record.evidence:
    # :701     refreshed[category_id] = record.model_copy(update={"evidence": pruned or model_evidence})
def _accept_proposals(output, taxonomy, existing, model, prompt_digest, samples, *, source_refs, extra_evidence, capacity) -> tuple[dict[str, str], tuple[CategoryRecord, ...]]  # :726
    # :738 docstring: """Validate, deduplicate, and cap the categories one reply proposes."""
    # :750-757 blocked set (removed taxonomy categories still in `existing`)
def _merge_categories(existing, taxonomy, tables, proposed) -> tuple[CategoryRecord, ...]  # :1134 — keeps taxonomy + referenced records only

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
def _limits(**overrides: int) -> GraphLimits  # :34
def _taxonomy() -> Taxonomy  # :53 — includes "sales"; no "legacy"
def _table(name, columns, *, ..., comment: str | None = None, structural_hash: str | None = None) -> TableNode  # :68 — enrichment_state="new"
def _snapshot(tables, relations=()) -> GraphSnapshot  # :104
class _PerTableClient:  # :479 — __init__(self, outputs: dict[str, dict]); answers each prompt from outputs[table_id]
async def test_proposal_matching_a_removed_taxonomy_category_is_dropped() -> None  # :692 — legacy fixture to copy
async def test_reasserted_model_category_drops_stale_support() -> None  # :717
```

### Does NOT Exist
- ~~`Taxonomy.retired_category_ids`~~ / any retired-ids field — rejected by the user (spec §7).
- ~~A tombstone record kept by `_merge_categories`~~ — out of scope (spec Non-Goals).
- ~~`_comment_prompted` in `graph_enrichment.py`~~ — it lives in `graph_retrieval.py`; check `item.kind == "comment"` locally.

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
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Evidence stays deterministic: the marker is appended after the refreshed items, so an unaffected record compares
  equal (`_enriched_facts` compares by value).
- The marker cites only the asserting table (`table.node_id`), which is in `current_refs`, so `_depends_on_hidden`
  never treats it as stale, and `_own_categories` still sees the record as the asserting table's own.
- No marker when the record had no `comment` item, or when the refreshed evidence already has one (the asserting
  table's own comment, or a surviving pruned item).
- Never log descriptions, labels or prompt text.

### References in Codebase
- `graph_enrichment.py:624-723` — `_apply_llm_output`; `:726-807` — `_accept_proposals`.
- `graph_retrieval.py` `_comment_prompted` / category filter (`full_view or not _comment_prompted(...)`) — why the marker matters.

---

## Implementation Blueprint

### Steps (in order)
1. Comment marker in the refresh branch — *why*: R-E2, AC5, `304ef14b0cd8`.
2. The two docstrings — *why*: R-E5, AC13, `4c46330f1068`, and the AC4 limit statement.
3. Append the two tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'pruned or model_evidence' graph_enrichment.py)
# REPLACE line :701
#                 refreshed[category_id] = record.model_copy(update={"evidence": pruned or model_evidence})
# with:
                evidence = pruned or model_evidence
                # Text written from a commented prompt stays comment-derived (FEAT-976 R-E2 comment marker).
                if any(item.kind == "comment" for item in record.evidence) and all(
                    item.kind != "comment" for item in evidence
                ):
                    marker = Evidence(
                        kind="comment", source_refs=(table.node_id,), detail="record text from a commented prompt"
                    )
                    evidence = (*evidence, marker)
                refreshed[category_id] = record.model_copy(update={"evidence": evidence})
```
```python
# occurrences: 1 (verified: grep -cF '    """Apply replies and return accepted proposals and refreshed model categories."""' graph_enrichment.py)
# REPLACE the one-line docstring at :634 with a Google-style docstring.
# FILL IN — must state, in this order (bounded by spec R-E5 / AC13):
#   - each target is updated only from its own validated reply (`_answers`), with model evidence
#     (`_llm_evidence` plus `_comment_evidence` when the prompt showed a table comment); a target without one
#     stays `enrichment_pending`; human descriptions and categories are never replaced;
#   - proposals are accepted per reply through `_accept_proposals` (capped at `_MAX_NEW_CATEGORIES` per run);
#   - a model category record that an answering target asserts and whose evidence cites a removed table or column
#     is refreshed once, by the first asserting target: stale refs are pruned, the target's model evidence is used
#     only when nothing remains, and a comment marker on the target is kept when the record had comment provenance;
#   - Args (tables, targets, replies, taxonomy, samples, existing, model) and Returns (updated tables; accepted
#     proposals followed by refreshed records).
```
```python
# occurrences: 1 (verified: grep -cF '    """Validate, deduplicate, and cap the categories one reply proposes."""' graph_enrichment.py)
# REPLACE the one-line docstring at :738 with a Google-style docstring.
# FILL IN — must state (bounded by spec R-E1 and its limit / AC4, AC13):
#   - a proposal maps to a current taxonomy category or a model-created category it matches by normalized id,
#     label or alias; otherwise it is created, within `capacity`, with llm evidence on `source_refs` plus
#     `extra_evidence`;
#   - a proposal matching a category the taxonomy removed is dropped while that category's record is in
#     `existing`; once no table references the removed record it leaves the snapshot (`_merge_categories`), and a
#     later proposal with the same label creates a model category — an accepted limit (FEAT-976 AC4);
#   - Args and Returns (mapping from normalized proposal id to category id; accepted records).
```

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` (MODIFY)
```python
# Append at the end of the file.


@pytest.mark.asyncio
async def test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot() -> None:
    """The removed record is blocked while present; after it leaves the snapshot a proposal is model provenance."""
    orders = _table("orders", (("id", "integer"),))
    legacy = CategoryRecord(
        category_id="legacy",
        label="Legacy",
        aliases=(),
        description="Retired category",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    proposal = {"label": "Legacy", "description": "Legacy records", "aliases": ()}
    candidate = _snapshot((orders,)).model_copy(update={"categories": (*_taxonomy().categories, legacy)})
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient({orders.node_id: {"categories": {orders.node_id: ["Legacy"]}, "new_categories": [proposal]}}),
        "test-model",
    ).enrich(candidate, None)
    invoices = _table("invoices", (("id", "integer"),))
    later = _snapshot((*first.tables, invoices)).model_copy(update={"categories": first.categories, "revision": 2})

    second = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {invoices.node_id: {"categories": {invoices.node_id: ["Legacy"]}, "new_categories": [proposal]}}
        ),
        "test-model",
    ).enrich(later, first)

    # FILL IN — bounded by AC4 (verified on a236e0169e: run 1 drops it, run 2 publishes it with ["llm"] evidence):
    #   assert "legacy" not in {category.category_id for category in first.categories}
    #   assert "legacy" not in first.tables[0].category_ids
    #   record = next(category for category in second.categories if category.category_id == "legacy")
    #   assert [item.kind for item in record.evidence] == ["llm"]
    #   assert "legacy" in next(t for t in second.tables if t.node_id == invoices.node_id).category_ids


@pytest.mark.asyncio
async def test_reasserted_comment_derived_category_keeps_a_comment_marker() -> None:
    """A category written from a commented prompt stays comment-derived when another table re-asserts it."""
    memo = _table("memo", (("id", "integer"),), comment="Secret pipeline")
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {
                memo.node_id: {
                    "categories": {memo.node_id: ["Pipeline"]},
                    "new_categories": [{"label": "Pipeline", "description": "Pipeline records", "aliases": ()}],
                }
            }
        ),
        "test-model",
    ).enrich(_snapshot((memo,)), None)
    orders = _table("orders", (("id", "integer"),))
    later = _snapshot((orders,)).model_copy(update={"categories": first.categories, "revision": 2})

    second = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient(
            {orders.node_id: {"categories": {orders.node_id: ["pipeline"]}, "descriptions": {orders.node_id: "Orders"}}}
        ),
        "test-model",
    ).enrich(later, first)

    # FILL IN — bounded by AC5 / R-E2 comment marker (fails on a236e0169e: kinds == {"llm"}):
    #   record = next(category for category in second.categories if category.category_id == "pipeline")
    #   assert {"llm", "comment"} <= {item.kind for item in record.evidence}
    #   current = {orders.node_id, *(encode_column_id(column.ref) for column in orders.columns)}
    #   assert all(ref in current for item in record.evidence for ref in item.source_refs)
    #   assert (record.label, record.description) == ("Pipeline", "Pipeline records")
```
**Why**: the first test pins the accepted AC4 limit (it passes before and after this task — say so in the
Completion Note); the second fails on today's code and passes with the marker. Mutation-check the second: drop the
marker branch and confirm it fails.

### FILL IN checklist
- [ ] `_apply_llm_output` docstring — bounded by R-E5.
- [ ] `_accept_proposals` docstring — bounded by R-E1 limit.
- [ ] assertions of both tests — bounded by AC4, AC5.

---

## Acceptance Criteria

- [ ] A record with comment provenance that is refreshed with no surviving `comment` item gains a `comment` marker
      citing only the asserting table (spec AC5, R-E2).
- [ ] A removed category blocked in run 1 can return in a later run only as a model category with `llm` evidence
      (spec AC4 limit, pinned).
- [ ] `_apply_llm_output` and `_accept_proposals` have Google-style docstrings stating the rules above (AC13).
- [ ] Every other test in `test_graph_enrichment.py`, `test_graph_runtime.py`, `test_graph_retrieval.py` and
      `test_graph_models.py` still passes.
- [ ] `ruff check` is clean on both changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
# - test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot
# - test_reasserted_comment_derived_category_keeps_a_comment_marker
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes-2 --feature-id FEAT-976`)
2. **Read the spec** at the path listed above for full context (rev 0.2: §1 problem 9, R-E1 *Limit*, R-E2 *Comment marker*, R-E5)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-enrichment-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6141 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6141
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: e0bafe8d80980d9bfebb805cf0dfda855b86c35a
- Closed at (UTC): 2026-12-05T17:49:34+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| ac4_limit_test | test_removed_category_returns_only_as_a_model_category_after_leaving_the_snapshot pins the accepted AC4 limit; the task states it passes before and after this change. |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 310.6s · Tokens: n/a |
