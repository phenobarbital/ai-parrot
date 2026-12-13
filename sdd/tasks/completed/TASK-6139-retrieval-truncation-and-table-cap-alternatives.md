# TASK-6139: Retrieval — truncated views drop stored provenance; narrow alternatives before the table cap

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

**Discovered-from**: `issue:8831397e4ccf`
**Discovered-from**: `issue:3803d4472b92`

---

## Context

Two retrieval defects left by FEAT-962 (spec §1 problems 4 and 6):

- `_with_columns` (`graph_retrieval.py:554`) replaces a column-truncated table's description with generated
  visible text but keeps `description_evidence`, so generated text is reported as human/LLM prose
  (issue `3803d4472b92`, item 3).
- `GraphRetriever._build_context` (`:145`) counts the bridge tables of every alternative path against
  `max_context_tables` before any narrowing (`:180`–`:191`). Two 2-hop paths with `max_context_tables=3` return
  `status="empty"`, and the early return also drops unambiguous paths of later candidates — against FEAT-962
  AC9/AC10 (issue `8831397e4ccf`). The spec decided (§7) to narrow before the cap and stay
  `needs_clarification`; `test_ambiguous_pair_over_the_table_cap_is_never_reported_ready` is renamed and updated.

Implements spec §3 Module 3, rules **R-R1** and **R-R2**.

---

## Scope

**Ladder**: R2 · reuses the `_alternative_budgets` ladder (`graph_retrieval.py:317`), `_OMITTED_CLARIFICATION` (`:41`) · est. ~35 LOC

- R-R1: `_with_columns` sets `description_evidence=()`.
- R-R2: in `_build_context`, try the candidate's alternatives at three rungs (all, `group[:2]` per pair, none)
  before the table-cap decision; take the first that fits and mark the context truncated when narrowed.
- R-R2: `_pack_context` is called with `ambiguous=bool(pair_ends)` instead of `bool(groups)`.
- Rename and update the table-cap test; add three tests.

**NOT in scope**: `_alternative_budgets`, `_fit_context`, `_clarification` wording, `_shortest_paths` ordering,
`_filter_table`; offering a single path of a pair (spec Non-Goal); any enrichment or service change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_with_columns`, `_build_context` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | rename one test, add three |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# graph_retrieval.py needs no new import.
# test_graph_retrieval.py already imports Evidence, RetrievalRequest, TableNode, ... from graph_models (:11-29),
# GraphRetriever (:30) and SchemaStore (:31).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
_OMITTED_CLARIFICATION = "The ambiguous join options do not fit the context budget; request fewer tables."  # :41
class GraphRetriever:  # :75
    def _build_context(self, view: _View, candidates: tuple[str, ...], access: GraphAccess, *, explicit: bool) -> GraphContext:  # :145
        # :149 cap = self.limits.max_context_tables; :150-153 explicit + too many candidates → empty
        # :157-168 paths / ambiguous dicts; :170-174 accepted, selected, join_paths, groups, node_ids_by_ref
        # :175-197 the per-candidate loop (to be rewritten)
        # :200 pair_ends = {node_id for pair in ambiguous if set(pair) <= set(accepted) for node_id in pair}
        # :201-214 for offered in _alternative_budgets(groups): self._pack_context(..., ambiguous=bool(groups), ...)
    def _pack_context(self, view, accepted, join_paths, offered, pair_ends, *, ambiguous: bool, explicit: bool, truncated: bool) -> GraphContext | None:  # :216
def _alternative_budgets(groups) -> Iterator[list[tuple[tuple[str, ...], ...]]]  # :317 — all, group[:2], fewer whole pairs
def _clarification(view, alternatives) -> str  # :336 — _OMITTED_CLARIFICATION when no alternatives
def _with_columns(table: TableNode, columns: tuple[ColumnFact, ...]) -> TableNode:  # :554 — model_copy(update={...}) :559-568

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
def _limits(**overrides: int) -> GraphLimits  # :34 — max_context_tables=10, max_columns_per_table=10
def _table(name, *, connection_id="warehouse", columns=("id",), description=None) -> TableNode  # :54
def _relation(relation_id, source, target, *, source_column=...) -> RelationRecord  # :96
def _snapshot(tables, relations=()) -> GraphSnapshot  # :134
def _access(tables, *, use_only=None) -> GraphAccess  # :156 — full access by default
async def _publish(store, snapshot) -> None  # :181
async def test_ambiguous_pair_over_the_table_cap_is_never_reported_ready(store)  # :426 — to rename
```

### Does NOT Exist
- ~~`GraphRetriever._narrow_alternatives` / any ladder helper~~ — keep the rungs inline in `_build_context`.
- ~~`GraphContext.omitted_alternatives`~~ — not a field; an empty `alternatives` plus `_OMITTED_CLARIFICATION` says it.
- ~~A one-path rung~~ — the ladder is all → two per pair → none (spec R-R2, FEAT-962 R-J3).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._build_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._pack_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_with_columns"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Results must not change for requests whose alternatives already fit the cap:
  `test_two_valid_join_paths_return_alternatives`, `test_unambiguous_paths_survive_an_ambiguous_pair`,
  `test_alternatives_over_budget_are_dropped_without_losing_other_joins`, `test_eligible_alternative_survives_the_path_limit_and_narrowing` must stay green.
- Explicit requests narrow alternatives too (the requested tables are all kept; only bridge tables of alternative
  paths are dropped). If even the "none" rung does not fit, the existing whole-or-nothing rule applies unchanged.
- `ambiguous=bool(pair_ends)` is equivalent to `bool(groups)` for every case that does not narrow at the cap,
  because each accepted ambiguous pair contributes its group in the loop.

### References in Codebase
- `graph_retrieval.py:145-214` — the function being changed.
- `test_graph_retrieval.py:312-447` — alternative-path tests and fixtures to copy.

---

## Implementation Blueprint

### Steps (in order)
1. R-R1 in `_with_columns` — *why*: one line; independent of the rest.
2. Rewrite the per-candidate loop of `_build_context` with the three rungs — *why*: R-R2, AC8.
3. Switch the `_pack_context` call to `ambiguous=bool(pair_ends)` — *why*: a pair narrowed to its ends is still ambiguous.
4. Rename and update the table-cap test; add the three new tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF '            "description": _visible_description(table, columns),' graph_retrieval.py)
# AFTER — insert below that line (verified: graph_retrieval.py:566)
            # Generated visible prose has no stored provenance (FEAT-976 R-R1).
            "description_evidence": (),
```
```python
# occurrences: 1 (verified: grep -cF '        for candidate in candidates:' graph_retrieval.py)
# REPLACE the loop at :175-197 (from `        for candidate in candidates:` through `            groups.extend(alternatives)`) with:
        for candidate in candidates:
            linking = [paths[previous, candidate] for previous in accepted if (previous, candidate) in paths]
            found = [ambiguous[previous, candidate] for previous in accepted if (previous, candidate) in ambiguous]
            base = {candidate}.union(*(path.node_ids for path in linking))
            # Alternatives are narrowed whole — all, two per pair, none — before the table cap decides (FEAT-976 R-R2).
            rungs = [found, [group[:2] for group in found], []] if found else [found]
            fitted: list[tuple[tuple[str, ...], ...]] | None = None
            nodes: set[str] = base
            for alternatives in rungs:
                # FILL IN: nodes = base | {node_ids_by_ref[table_ref] for group in alternatives for path in group
                #          for relation_id in path for table_ref in (view.relations[relation_id].source,
                #          view.relations[relation_id].target)}; if len(selected | nodes) <= cap: fitted = alternatives;
                #          break — bounded by spec R-R2
                pass
            if fitted is None:
                # A join is returned whole or not at all.
                if explicit or ((linking or found) and len(accepted) < 2):
                    return _empty_context(snapshot=view.snapshot, truncated=True)
                truncated = True
                break
            truncated = truncated or fitted != found
            accepted.append(candidate)
            selected |= nodes
            join_paths.extend(linking)
            groups.extend(fitted)
```
```python
# occurrences: 1 (verified: grep -cF '                ambiguous=bool(groups),' graph_retrieval.py)
# REPLACE that line (verified: graph_retrieval.py:208) with:
                ambiguous=bool(pair_ends),
```
**Why this shape**: the rungs mirror `_alternative_budgets` (FEAT-962 R-J3) but apply to the table cap, which is
checked before packing. `pair_ends` (`:200`) already keeps both ends of an accepted ambiguous pair in the context,
so a pair narrowed to "none" stays `needs_clarification` with `_OMITTED_CLARIFICATION`. Remove the old
`alternative_nodes` set comprehension (`:180`–`:186`); the FILL IN computes the same set per rung.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'async def test_ambiguous_pair_over_the_table_cap_is_never_reported_ready(store: SchemaStore) -> None:' test_graph_retrieval.py)
# REPLACE the def line (:426) and its docstring with:
async def test_ambiguous_pair_over_the_table_cap_stays_needs_clarification(store: SchemaStore) -> None:
    """Alternatives that exceed the table cap are dropped whole; the pair still asks for clarification."""
# REPLACE the final assertion `    assert (result.status, result.truncated) == ("empty", True)` (:447) with:
    # FILL IN: assert (result.status, result.truncated) == ("needs_clarification", True);
    #          {t.ref.table for t in result.tables} == {"alpha", "omega"}; result.alternatives == ();
    #          result.clarification == "The ambiguous join options do not fit the context budget; request fewer tables."
    #          — bounded by AC8
```
```python
# Append at the end of the file.


async def test_column_truncated_table_drops_description_evidence(store: SchemaStore) -> None:
    """A column-capped table returns generated prose without the stored description's provenance."""
    base = _table("orders", columns=("id", "status", "total"))
    orders = base.model_copy(
        update={"description_evidence": (Evidence(kind="human", source_refs=(base.node_id,), detail="host"),)}
    )
    snapshot = _snapshot((orders,))
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_columns_per_table=2)).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(orders.node_id,)),
        _access(snapshot.tables),
    )

    # FILL IN: assert result.tables[0].description.startswith("Visible table") and
    #          result.tables[0].description_evidence == () — bounded by AC7


async def test_alternatives_narrow_to_two_paths_to_fit_the_table_cap(store: SchemaStore) -> None:
    """Three bridge paths over the table cap are narrowed to two whole paths."""
    alpha = _table("alpha", columns=("id", "b1_id", "b2_id", "b3_id"))
    bridges = [_table(name, columns=("id", "omega_id")) for name in ("b1", "b2", "b3")]
    omega = _table("omega")
    relations = (
        *(_relation(f"alpha-{b.ref.table}", alpha, b, source_column=i) for i, b in enumerate(bridges, start=1)),
        *(_relation(f"{b.ref.table}-omega", b, omega, source_column=1) for b in bridges),
    )
    snapshot = _snapshot((alpha, *bridges, omega), relations)
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=4)).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id)),
        _access(snapshot.tables),
    )

    # FILL IN: assert (result.status, result.truncated) == ("needs_clarification", True), len(result.alternatives) == 2,
    #          and len(result.tables) == 4 — bounded by AC8


async def test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap(store: SchemaStore) -> None:
    """An ambiguous pair narrowed to its ends keeps the unambiguous join of the same request."""
    alpha = _table("alpha", columns=("id", "left_id", "right_id", "gamma_id"))
    left = _table("zz_left", columns=("id", "omega_id"))
    right = _table("zz_right", columns=("id", "omega_id"))
    omega = _table("omega")
    gamma = _table("gamma")
    relations = (
        _relation("alpha-left", alpha, left, source_column=1),
        _relation("alpha-right", alpha, right, source_column=2),
        _relation("left-omega", left, omega, source_column=1),
        _relation("right-omega", right, omega, source_column=1),
        _relation("alpha-gamma", alpha, gamma, source_column=3),
    )
    snapshot = _snapshot((alpha, left, right, omega, gamma), relations)
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=3)).retrieve(
        RetrievalRequest(
            question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, gamma.node_id)
        ),
        _access(snapshot.tables),
    )

    # FILL IN: assert result.status == "needs_clarification", result.truncated, ("alpha-gamma",) in result.join_paths,
    #          and {t.ref.table for t in result.tables} == {"alpha", "omega", "gamma"} — bounded by AC8
```
**Why**: the renamed test and the two path tests fail on today's code (empty context); the truncation test fails
because `_with_columns` keeps the human evidence. Mutation-check each against its rule.

### FILL IN checklist
- [ ] rung loop body in `_build_context` (replace the `pass`) — bounded by R-R2.
- [ ] renamed test's assertions — bounded by AC8.
- [ ] three new tests' assertions — bounded by AC7, AC8.

---

## Acceptance Criteria

- [ ] A column-truncated table returns generated prose with empty `description_evidence` (spec AC7).
- [ ] An ambiguous pair over the table cap returns `needs_clarification` (two paths, or none with the omitted
      clarification), never `empty`; the unambiguous `alpha-gamma` path is kept (AC8).
- [ ] Every other test in `test_graph_retrieval.py` and `test_graph_runtime.py` still passes.
- [ ] `ruff check` is clean on both changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_models.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
# - test_ambiguous_pair_over_the_table_cap_stays_needs_clarification (renamed from ..._is_never_reported_ready)
# - test_column_truncated_table_drops_description_evidence
# - test_alternatives_narrow_to_two_paths_to_fit_the_table_cap
# - test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap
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
9. **Close the task** with `parrot sdd task close TASK-6139 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6139
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: 09be257b7aa9c2bceedfb71f172c51a75ac268e5
- Closed at (UTC): 2026-12-05T13:25:07+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviations | Deviation from the blueprint: the renamed table-cap test uses explicit table_ids. With the original lexical request zz_left is accepted as a third table, so the spec's expected tables (alpha, omega) only hold for the explicit request. |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 362.0s · Tokens: n/a |
