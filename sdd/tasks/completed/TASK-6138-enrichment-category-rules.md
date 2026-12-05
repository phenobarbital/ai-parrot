# TASK-6138: Enrichment — no revival of removed categories, stale model-category support, proposals-only replies

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:3803d4472b92`
**Discovered-from**: `issue:2e8034c26b5a`
**Discovered-from**: `issue:3ece27bd37bc`

---

## Context

Three category defects in `graph_enrichment.py` left by FEAT-962 (spec §1 problems 3, 5 and 7):

- `_accept_proposals` (`:672`) matches proposals against every snapshot category, so a proposal can map onto a
  category the current taxonomy removed and republish it (issue `3803d4472b92`, item 2; FEAT-962 AC2).
- A model-created category whose record evidence cites a column that was removed keeps the stale reference;
  retrieval treats it as hidden, so the category vanishes for everyone, and re-proposing it keeps the stale
  record (issue `2e8034c26b5a`).
- `_parse_enrichment_response` (`:1009`) returns `None` for a reply carrying only `new_categories`, which spends
  the run's repair call and marks the run `llm_failed` (issue `3ece27bd37bc`).

Implements spec §3 Module 2, rules **R-E1**, **R-E2**, **R-E3** (R-E4 is TASK-6140).

---

## Scope

**Ladder**: R2 · reuses `_is_llm_category` (`graph_enrichment.py:448`), `_llm_evidence` (`:473`), `_comment_evidence` (`:436`), `_answers` (`:431`) · est. ~70 LOC (shared with TASK-6140)

- R-E1: build `_accept_proposals`' `known` lookup only from taxonomy and model-created categories; drop a proposal
  that matches any other existing category (a removed one).
- R-E2: in `_apply_llm_output`, refresh the record of a re-asserted model-created category whose evidence names
  objects no longer in the snapshot (prune stale refs; fall back to the asserting table's model evidence).
- R-E3: `_parse_enrichment_response` keeps a reply that carries only `new_categories`; `_apply_llm_output`
  accepts proposals only from replies that answer their table.
- Add three tests to `test_graph_enrichment.py`.

**NOT in scope**: renaming `_MAX_DESCRIPTION_CHARS` / `_snapshot_digest`, the new `snapshot_enrichment_current`
helper and the prompt wording (TASK-6140); `_PROMPT_VERSION` (stays `"enrichment-v3"`); refreshing stale
categories that no table asserts in the run (spec Non-Goal).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` | MODIFY | `_accept_proposals`, `_apply_llm_output`, `_parse_enrichment_response`, one private helper |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` | MODIFY | three new tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# graph_enrichment.py already imports (block :20-32): CategoryRecord, Evidence, GraphSnapshot, TableNode, Taxonomy,
# encode_column_id from parrot.knowledge.wiki.schema.graph_models — no new import is needed.
# test_graph_enrichment.py already imports GraphEnricher (:10) and CategoryRecord, Evidence, Taxonomy,
# encode_column_id, encode_table_id from graph_models (:11-26).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py
_PROMPT_VERSION = "enrichment-v3"  # :39
_MAX_NEW_CATEGORIES = 8  # :40
_REPAIR_PREFIX = "Repair the previous metadata-only response.\n"  # :43
class _EnrichmentOutput(BaseModel):  # :66 — descriptions: dict[str, str], categories: dict[str, tuple[str, ...]],
                                     #        new_categories: tuple[_ProposedCategory, ...]
def _answers(output: _EnrichmentOutput, table_id: str) -> bool  # :431 — table_id in descriptions or categories
def _comment_evidence(table: TableNode) -> tuple[Evidence, ...]  # :436
def _table_refs(table: TableNode) -> tuple[str, ...]  # :443 — sorted (node_id, *encoded column ids)
def _is_llm_category(category: CategoryRecord, taxonomy: Taxonomy) -> bool  # :448 — not a taxonomy id and has llm evidence
def _llm_evidence(table: TableNode, model: str | None, prompt_digest: str | None) -> Evidence  # :473
def _apply_llm_output(  # :584
    tables, targets, replies: dict[str, tuple[_EnrichmentOutput, str]], taxonomy, samples, existing, *, model,
) -> tuple[tuple[TableNode, ...], tuple[CategoryRecord, ...]]
    # :597-612 first loop calls _accept_proposals per replied target
    # :614-617 known_ids (taxonomy + llm existing + proposed); :641-645 llm_categories (mapped, intersected)
    # :647 model_evidence = (_llm_evidence(table, model, prompt_digest), *_comment_evidence(table))
    # :669 return tuple(result), tuple(proposed)
def _accept_proposals(  # :672
    output, taxonomy, existing, model, prompt_digest, samples, *, source_refs, extra_evidence, capacity,
) -> tuple[dict[str, str], tuple[CategoryRecord, ...]]
    # :685-693 records/known built from existing + taxonomy; :708-715 matches → mapping, continue
def _normalise(value: str) -> str  # :955
def _parse_enrichment_response(response: Any) -> _EnrichmentOutput | None  # :1009 — :1038 is the return line
def _merge_categories(existing, taxonomy, tables, proposed) -> tuple[CategoryRecord, ...]  # :1066 — :1075 proposed overrides existing

# GraphEnricher.enrich (:146) passes candidate.categories as `existing` to _apply_llm_output (:162-170) and
# reports failed_objects["enrichment"]: "llm_failed" if run.failed, "incomplete_response" for pending tables (:179-189).

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
def _limits(**overrides: int) -> GraphLimits  # :29 — max_llm_calls=2
def _taxonomy() -> Taxonomy  # :48 — version "tax-1", one category "sales" (aliases orders, revenue)
def _table(name, columns: tuple[tuple[str, str], ...], *, schema="public", primary_keys=("id",), comment=None, structural_hash=None) -> TableNode  # :63
def _snapshot(tables, relations=()) -> GraphSnapshot  # :99 — categories=_taxonomy().categories, taxonomy_version "tax-1"
class _ScriptedClient  # :133 — fixed output, records calls (kwargs incl. "prompt")
class _PerTableClient  # :474 — outputs keyed by the prompted table id; records prompts
```

### Does NOT Exist
- ~~`_EnrichmentOutput.answered` or any "unanswered" flag on the output~~ — use `_answers()`.
- ~~A `refreshed` return value or third tuple element of `_apply_llm_output`~~ — refreshed records go in the
  existing second element, after the new ones.
- ~~`CategoryRecord.with_evidence()`~~ — the model is frozen; use `model_copy(update={"evidence": ...})`.
- ~~A public stale-reference helper~~ — add a private `_pruned_support` only.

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
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_accept_proposals",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_apply_llm_output",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_parse_enrichment_response",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_is_llm_category",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_table_refs",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py#_answers"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Determinism: `_enriched_facts` compares snapshots by value. Keep evidence order; iterate `llm_categories` sorted.
- A stale reference is one that starts with `"table:"` or `"column:"` and is not in `current_refs`
  (the node ids and encoded column ids of every table in `tables`, i.e. `_table_refs` of each).
- Refreshed records never count against `_MAX_NEW_CATEGORIES`; a category created in this run is never "refreshed".
- The first asserting target (iteration order of `tables`, which preserves `targets` order) wins.
- Never log prompt text or category descriptions.

### References in Codebase
- `graph_enrichment.py:584-740` — the two functions being changed.
- `test_graph_enrichment.py:488-563` — the per-table client pattern to copy.

---

## Implementation Blueprint

### Steps (in order)
1. R-E3 parse condition — *why*: smallest change; makes the proposals-only test meaningful.
2. R-E3 skip non-answering replies in the first loop of `_apply_llm_output` — *why*: their proposals would be unreferenced.
3. R-E1 split `known` / `blocked` in `_accept_proposals` — *why*: FEAT-962 AC2.
4. R-E2 add `_pruned_support` and the refresh inside `_apply_llm_output` — *why*: stale refs hide the category from everyone.
5. Write the three tests, run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_enrichment.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '    return parsed if parsed.descriptions or parsed.categories else None' graph_enrichment.py)
# REPLACE that line (verified: graph_enrichment.py:1038) with:
    return parsed if parsed.descriptions or parsed.categories or parsed.new_categories else None
```
```python
# occurrences: 1 (verified: grep -cF '        if table.node_id not in replies:' graph_enrichment.py)
# REPLACE `        if table.node_id not in replies:` (verified: graph_enrichment.py:598) with:
        # A reply that does not answer its table leaves it pending; its proposals would be unreferenced.
        if table.node_id not in replies or not _answers(replies[table.node_id][0], table.node_id):
```
```python
# occurrences: 1 (verified: grep -cF '    records.update({category.category_id: category for category in taxonomy.categories})' graph_enrichment.py)
# The line ABOVE it, `    records = {category.category_id: category for category in existing}`, occurs twice (:685 and
# :1074 in _merge_categories) — edit only the :685 one, directly above the :686 anchor.
# REPLACE :685 with:
    # Only current taxonomy and model-created categories may absorb a proposal (FEAT-976 R-E1).
    records = {category.category_id: category for category in existing if _is_llm_category(category, taxonomy)}
# AFTER the `known` loop (ends at :693, `known.setdefault(normalized, category.category_id)`), insert:
    # Any other existing category was removed from the taxonomy: a proposal must never revive it.
    blocked = {
        normalized
        for category in existing
        if category.category_id not in records
        for value in (category.category_id, category.label, *category.aliases)
        if (normalized := _normalise(value).replace(" ", "_"))
    }
```
```python
# occurrences: 1 (verified: grep -cF '        if matches:' graph_enrichment.py)
# AFTER the `if matches:` block (:713-715, ending with `            continue`), insert:
        if any(
            _normalise(value).replace(" ", "_") in blocked for value in (category_id, proposal.label, *proposal.aliases)
        ):
            continue
```
```python
# New private helper — insert directly above `def _apply_llm_output(` (verified: graph_enrichment.py:584, occurrences: 1)
def _pruned_support(evidence: tuple[Evidence, ...], current_refs: set[str]) -> tuple[Evidence, ...]:
    """Drop support references to tables or columns that are no longer in the snapshot.

    Args:
        evidence: A category record's evidence.
        current_refs: Node ids and encoded column ids of every table in the snapshot.

    Returns:
        The evidence with stale physical references removed and emptied items dropped; unchanged items are
        returned as they are, so an unaffected record compares equal.
    """
    # FILL IN: for each item, kept = tuple(ref for ref in item.source_refs if not stale(ref)), where a ref is stale
    #          when it starts with ("table:", "column:") and is not in current_refs; keep `item` itself when nothing
    #          was removed, `item.model_copy(update={"source_refs": kept})` when some refs remain, and drop the item
    #          when none remain — bounded by spec R-E2
```
```python
# In _apply_llm_output, AFTER the first loop (after `        proposed.extend(accepted)`, :612) insert:
    current_refs = {ref for table in tables for ref in _table_refs(table)}
    existing_by_id = {category.category_id: category for category in existing}
    created = {category.category_id for category in proposed}
    refreshed: dict[str, CategoryRecord] = {}
```
```python
# occurrences: 1 (verified: grep -cF '        model_evidence = (_llm_evidence(table, model, prompt_digest), *_comment_evidence(table))' graph_enrichment.py)
# AFTER that line (verified: graph_enrichment.py:647) insert:
        for category_id in sorted(llm_categories):
            record = existing_by_id.get(category_id)
            if record is None or category_id in created or category_id in refreshed:
                continue
            if not _is_llm_category(record, taxonomy):
                continue
            pruned = _pruned_support(record.evidence, current_refs)
            if pruned != record.evidence:
                # FILL IN: refreshed[category_id] = record.model_copy(update={"evidence": pruned or model_evidence})
                #          — the asserting table's evidence only when nothing remains; bounded by spec R-E2
                pass
```
```python
# occurrences: 1 (verified: grep -cF '    return tuple(result), tuple(proposed)' graph_enrichment.py)
# REPLACE that line (verified: graph_enrichment.py:669) with:
    return tuple(result), (*proposed, *refreshed.values())
```
**Why this shape**: R-E1 changes only which records may absorb a proposal; direct assignments of a removed id are
already filtered by `valid_category_ids`. R-E2 prunes rather than replaces support, so prose written from another
table never becomes visible to callers who cannot see that table (spec §7). `_merge_categories` already lets the
second element override `existing`, so no change is needed there. Update `_apply_llm_output`'s docstring to say it
returns accepted proposed categories and refreshed model categories.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py` (MODIFY)
```python
# Append at the end of the file.


@pytest.mark.asyncio
async def test_proposal_matching_a_removed_taxonomy_category_is_dropped() -> None:
    """A proposal that names a category the new taxonomy removed is neither mapped nor created."""
    orders = _table("orders", (("id", "integer"),))
    legacy = CategoryRecord(
        category_id="legacy",
        label="Legacy",
        aliases=(),
        description="Retired category",
        evidence=(Evidence(kind="catalog", source_refs=("fixture",), detail="fixture"),),
    )
    candidate = _snapshot((orders,)).model_copy(update={"categories": (*_taxonomy().categories, legacy)})
    client = _ScriptedClient(
        {
            "categories": {orders.node_id: ["Legacy"]},
            "new_categories": [{"label": "Legacy", "description": "Legacy records", "aliases": ()}],
        }
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(candidate, None)

    # FILL IN: assert "legacy" not in result.tables[0].category_ids and
    #          "legacy" not in {c.category_id for c in result.categories} — bounded by AC4


@pytest.mark.asyncio
async def test_reasserted_model_category_drops_stale_support() -> None:
    """After a column is removed, re-proposing a model category publishes it with existing support only."""
    payroll = _table("payroll", (("id", "integer"), ("total", "integer")))
    proposal = {"label": "Layoffs", "description": "Layoff planning data", "aliases": ()}
    first = await GraphEnricher(
        _taxonomy(),
        _limits(),
        _PerTableClient({payroll.node_id: {"categories": {payroll.node_id: ["Layoffs"]}, "new_categories": [proposal]}}),
        "test-model",
    ).enrich(_snapshot((payroll,)), None)
    narrowed = _table("payroll", (("id", "integer"),), structural_hash="payroll-without-total")
    client = _PerTableClient({payroll.node_id: {"categories": {payroll.node_id: ["Layoffs"]}, "new_categories": [proposal]}})

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(
        _snapshot((narrowed,)).model_copy(update={"categories": first.categories}), first
    )

    record = next(category for category in result.categories if category.category_id == "layoffs")
    current = {narrowed.node_id, *(encode_column_id(column.ref) for column in narrowed.columns)}
    # FILL IN: assert every ref of every record.evidence item is in `current`, record.evidence is non-empty,
    #          record.label == "Layoffs", and result.tables[0].category_ids == ("layoffs",) — bounded by AC5


@pytest.mark.asyncio
async def test_reply_with_only_new_categories_is_unanswered_without_repair() -> None:
    """A reply that only proposes categories leaves the table pending without a repair call or a failure."""
    orders = _table("orders", (("id", "integer"),))
    client = _ScriptedClient(
        {"new_categories": [{"label": "Fulfilment", "description": "Fulfilment data", "aliases": ()}]}
    )

    result = await GraphEnricher(_taxonomy(), _limits(), client, "test-model").enrich(_snapshot((orders,)), None)

    # FILL IN: assert len(client.calls) == 1, no call prompt starts with "Repair the previous metadata-only response.",
    #          result.tables[0].enrichment_state == "enrichment_pending",
    #          result.failed_objects["enrichment"] == "incomplete_response",
    #          "fulfilment" not in {c.category_id for c in result.categories} — bounded by AC6
```
**Why**: each test reproduces its issue and fails without the corresponding rule (mutation-check it: revert the
rule, the test must go red). Wrap any line over 120 columns (the two `_PerTableClient(...)` lines above).

### FILL IN checklist
- [ ] `_pruned_support` body — bounded by R-E2.
- [ ] refresh assignment in `_apply_llm_output` (replace the `pass`) — bounded by R-E2.
- [ ] three test assertion blocks — bounded by AC4, AC5, AC6.

---

## Acceptance Criteria

- [ ] A proposal matching a removed taxonomy category is dropped; the removed id is never assigned (spec AC4).
- [ ] A re-asserted model category whose support named a removed column is published citing only current refs (AC5).
- [ ] A reply with only `new_categories` → one call, no repair, table `enrichment_pending`, `incomplete_response` (AC6).
- [ ] Existing tests in `test_graph_enrichment.py` still pass (proposal cap, own categories, unreferenced drop).
- [ ] `ruff check` is clean on both changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_enrichment.py
# - test_proposal_matching_a_removed_taxonomy_category_is_dropped
# - test_reasserted_model_category_drops_stale_support
# - test_reply_with_only_new_categories_is_unanswered_without_repair
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes-2 --feature-id FEAT-976`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-enrichment-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6138 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6138
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: 09be257b7aa9c2bceedfb71f172c51a75ac268e5
- Closed at (UTC): 2026-12-05T13:25:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 488.0s · Tokens: n/a |
