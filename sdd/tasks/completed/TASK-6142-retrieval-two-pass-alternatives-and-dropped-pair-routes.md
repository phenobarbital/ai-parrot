# TASK-6142: Retrieval — fit alternatives after the tables (two passes) and withhold a dropped pair's route

**Feature**: FEAT-976 — Schema graph — FEAT-962 follow-ups: annotation path, category support, table-cap alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6139 (done)
**Assigned-to**: unassigned

**Discovered-from**: `issue:eec3b04db7d9`
**Discovered-from**: `issue:e64ab8f3b335`

---

## Context

The final review of this feature found two gaps in TASK-6139's table-cap narrowing (spec §1 problem 9, rev 0.2):

- `issue:eec3b04db7d9` (major): `GraphRetriever._build_context` fits each candidate's alternatives as the candidate
  is accepted, so an earlier pair's bridge tables crowd out a later candidate. With explicit `alpha, omega, gamma`
  (`alpha`–`omega` over `zz_left`/`zz_right`, plus `alpha-gamma`) the result is `needs_clarification` at
  `max_context_tables=3`, **`empty` at 4**, `needs_clarification` at 5.
- `issue:e64ab8f3b335` (major): once a pair's alternatives are dropped, a candidate lying on one of its paths still
  brings its unambiguous joins. Lexical `alpha omega` (cap 3, `max_candidates_per_table=1`) returns `alpha`,
  `omega`, `zz_left` with join paths `('alpha-left',)` and `('left-omega',)` — one complete route, shown as resolved.

The user decided (2026-12-05): **two passes** (tables and unambiguous joins first, then alternatives with one
ladder across all pairs) and **withhold a dropped pair's route**. A host-side prototype of exactly this design
passed all 25 existing tests of `test_graph_retrieval.py` and the three new cases below; on `a236e0169e` the new
cases fail as described above.

Implements spec §3 Module 3, rules **R-R2** (rev 0.2) and **R-R3**; acceptance criteria AC8 and AC12.

---

## Scope

**Ladder**: R2 · reuses `_alternative_budgets` (`graph_retrieval.py:324`), `_pack_context` (`:223`), `_Path` (`:67`) · est. ~70 LOC + 3 tests

- Rewrite the selection part of `_build_context` (`:170-221`) as pass 1 / shown-route loop / pass 2.
- Two private module-level helpers: `_path_tables` and `_accepted_pairs`.
- Three new tests in `test_graph_retrieval.py`.

**NOT in scope**: `_alternative_budgets`, `_pack_context`, `_fit_context`, `_clarification` and its wording,
`_shortest_path(s)`, `_with_columns`; candidate ranking; offering a route as a free alternative (rejected, spec §7);
any enrichment change (`graph_enrichment.py` belongs to TASK-6141).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_build_context` selection; two helpers |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | three new tests appended |

---

## Codebase Contract (Anti-Hallucination)

Verified on the FEAT-976 branch at `a236e0169e`.

### Verified Imports
```python
# graph_retrieval.py: no new import — TableRef (:30) and Iterable/Iterator (:9) are already imported.
# test_graph_retrieval.py already imports pytest (:9), RetrievalRequest (:24), GraphRetriever (:30), SchemaStore (:31).
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
_OMITTED_CLARIFICATION = "The ambiguous join options do not fit the context budget; request fewer tables."  # :41
@dataclass(frozen=True)
class _Path:  # :67 — relation_ids: tuple[str, ...] (:70); node_ids: tuple[str, ...] (:71); ambiguous flag
class GraphRetriever:  # :75
    def _build_context(self, view: _View, candidates: tuple[str, ...], access: GraphAccess, *, explicit: bool) -> GraphContext:  # :145
        # :149 cap; :150-153 explicit + too many candidates → empty; :155-168 adjacency, unverified, paths, ambiguous
        #   paths: dict[tuple[str, str], _Path]; ambiguous: dict[tuple[str, str], tuple[tuple[str, ...], ...]]
        #   keys come from itertools.combinations(candidates, 2): pair[0] precedes pair[1] in candidate order
        # :170-204 accepted / selected / join_paths / groups and the per-candidate rung loop  ← replaced
        # :206-221 pair_ends + the _alternative_budgets packing loop + final empty return     ← replaced
    def _pack_context(self, view, accepted, join_paths, offered, pair_ends, *, ambiguous: bool, explicit: bool, truncated: bool) -> GraphContext | None:  # :223
def _alternative_budgets(groups: list[tuple[tuple[str, ...], ...]]) -> Iterator[list[tuple[tuple[str, ...], ...]]]:  # :324
    # yields all groups, then two per pair (if different), then narrowed[:count] down to [] — always ends with []
def _empty_context(*, snapshot, truncated) -> GraphContext  # :830

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
def _limits(**overrides: int) -> GraphLimits  # :34
def _table(name, *, connection_id="warehouse", columns=("id",), description=None) -> TableNode  # :54
def _relation(relation_id, source, target, *, source_column=...) -> RelationRecord  # :96
def _snapshot(tables, relations=()) -> GraphSnapshot  # :134
def _access(tables, *, use_only=None) -> GraphAccess  # :156
async def _publish(store, snapshot) -> None  # :181
async def test_ambiguous_pair_over_the_table_cap_stays_needs_clarification(store)  # :426 — alpha/zz_left/zz_right/omega fixture
async def test_unambiguous_path_survives_when_an_ambiguous_pair_exceeds_the_table_cap(store)  # :830 — fixture plus gamma
# Tests are plain `async def` (asyncio auto mode); the `store` fixture comes from the module/conftest.
```

### Does NOT Exist
- ~~`GraphContext.omitted_alternatives`~~ — an empty `alternatives` plus `_OMITTED_CLARIFICATION` says it.
- ~~A one-path or "free route" rung~~ — rejected by the user (spec §7); the ladder stays all → two per pair → fewer pairs → none.
- ~~`GraphRetriever._fit_alternatives` / `_shown_routes` methods~~ — only the two module-level helpers below are new.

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
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._build_context"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Every existing test in `test_graph_retrieval.py` must stay green **without changing its assertions** (the
  prototype kept all 25). If one fails, stop and record it in the Completion Note instead of rewriting the test.
- Pass 1 never counts alternative paths. The "none" rung always fits because `selected` already fits the cap, so
  picking the first fitting rung never runs out.
- A join path that shares a relation with a dropped path without covering all of its relations is kept: in the
  `gamma` fixture, `gamma`–`omega` is also ambiguous through `alpha`, and `alpha-gamma` must stay a join path.
- Explicit requests never lose a requested table to R-R3; they lose only the join paths that complete a shown route.

### References in Codebase
- `graph_retrieval.py:145-221` — the function being changed; `:324-340` — the ladder reused as is.
- `test_graph_retrieval.py:426-449`, `:830-857` — the fixtures the new tests copy.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_path_tables` and `_accepted_pairs` right before `def _alternative_budgets(` (`:324`).
2. Replace `_build_context` from `        accepted: list[str] = []` (`:170`) through its last line
   `        return _empty_context(snapshot=view.snapshot, truncated=True)` (`:221`, the third occurrence in the file;
   the line right before `    def _pack_context(`) with the code below.
3. Append the three tests; run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def _alternative_budgets(' graph_retrieval.py)
# INSERT before `def _alternative_budgets(` (:324):
def _path_tables(view: _View, node_ids_by_ref: dict[TableRef, str], paths: list[tuple[str, ...]]) -> set[str]:
    """Return the node ids of every table the given relation paths touch.

    Args:
        view: The caller's filtered view.
        node_ids_by_ref: Node id of each visible table, by table reference.
        paths: Relation-id paths of the view.

    Returns:
        The node ids of both ends of every relation on the paths.
    """
    return {
        node_ids_by_ref[table_ref]
        for path in paths
        for relation_id in path
        for table_ref in (view.relations[relation_id].source, view.relations[relation_id].target)
    }


def _accepted_pairs(
    ambiguous: dict[tuple[str, str], tuple[tuple[str, ...], ...]], accepted: list[str]
) -> list[tuple[str, str]]:
    """Return the ambiguous pairs whose two ends were accepted, best-ranked first.

    Args:
        ambiguous: Alternative paths of each ambiguous candidate pair.
        accepted: Accepted candidates, in acceptance order.

    Returns:
        The pairs ordered by the acceptance index of their later end, then of their earlier end.
    """
    chosen = set(accepted)
    return sorted(
        (pair for pair in ambiguous if set(pair) <= chosen),
        key=lambda pair: (accepted.index(pair[1]), accepted.index(pair[0])),
    )
```
*(`TableRef` is already imported in `graph_retrieval.py` (:30, verified at `a236e0169e`); `Iterable`/`Iterator` too (:9).)*

```python
# REPLACE :170-221 (see step 2) with:
        accepted: list[str] = []
        selected: set[str] = set()
        join_paths: list[_Path] = []
        node_ids_by_ref = {table.ref: node_id for node_id, table in view.tables.items()}
        # Pass 1: the candidates and their unambiguous joins; alternative paths never count here (FEAT-976 R-R2).
        for candidate in candidates:
            linking = [paths[previous, candidate] for previous in accepted if (previous, candidate) in paths]
            found = [previous for previous in accepted if (previous, candidate) in ambiguous]
            nodes = {candidate}.union(*(path.node_ids for path in linking))
            if len(selected | nodes) > cap:
                # A join is returned whole or not at all.
                if explicit or ((linking or found) and len(accepted) < 2):
                    return _empty_context(snapshot=view.snapshot, truncated=True)
                truncated = True
                break
            accepted.append(candidate)
            selected |= nodes
            join_paths.extend(linking)

        pairs = _accepted_pairs(ambiguous, accepted)
        groups = [ambiguous[pair] for pair in pairs]
        # The none rung always fits: `selected` already fits the cap.
        first = next(
            offered
            for offered in _alternative_budgets(groups)
            if len(selected | _path_tables(view, node_ids_by_ref, [path for group in offered for path in group])) <= cap
        )
        # A route of a pair the chosen rung does not offer must never read as resolved joins (FEAT-976 R-R3).
        offered_paths = {path for group in first for path in group}
        while True:
            join_relations = {relation_id for path in join_paths for relation_id in path.relation_ids}
            shown = [
                (pair, path)
                for pair, group in zip(pairs, groups)
                for path in group
                if path not in offered_paths and set(path) <= join_relations
            ]
            if not shown:
                break
            truncated = True
            # FILL IN — bounded by spec R-R3:
            #   interior = {node for pair, path in shown for node in _path_tables(view, node_ids_by_ref, [path]) - set(pair)}
            #   removed = set() if explicit else {node for node in accepted if node in interior}
            #   if removed: accepted = [n for n in accepted if n not in removed];
            #               join_paths = [p for p in join_paths if not set(p.node_ids) & removed]
            #   else:       used = {rid for _pair, path in shown for rid in path};
            #               join_paths = [p for p in join_paths if not set(p.relation_ids) & used]
            #   selected = set(accepted).union(*(p.node_ids for p in join_paths))
            #   pairs = _accepted_pairs(ambiguous, accepted); groups = [ambiguous[pair] for pair in pairs]
            pass

        # Pass 2: the alternatives of every accepted pair take the tables that are left (FEAT-976 R-R2).
        pair_ends = {node_id for pair in pairs for node_id in pair}
        for offered in _alternative_budgets(groups):
            offered_tables = _path_tables(view, node_ids_by_ref, [path for group in offered for path in group])
            if len(selected | offered_tables) > cap:
                continue
            context = self._pack_context(
                view,
                accepted,
                join_paths,
                offered,
                pair_ends,
                ambiguous=bool(pair_ends),
                explicit=explicit,
                truncated=truncated or offered != groups,
            )
            if context is not None:
                return context
        return _empty_context(snapshot=view.snapshot, truncated=True)
```
**Why this shape**: pass 1 makes acceptance independent of alternatives, so a larger cap accepts the same or more
candidates and leaves the same or more room — the result can only improve (AC8). The shown-route loop runs on the
first rung that fits the table cap; each round removes a candidate or a join path, so it ends. Pass 2 is the
existing packing loop, now skipping rungs over the table cap.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` (MODIFY)
```python
# Append at the end of the file.


def _bridged(*, gamma: bool = False) -> tuple[list[TableNode], GraphSnapshot]:
    """Return alpha–omega over zz_left/zz_right, optionally with gamma joined to alpha."""
    alpha = _table("alpha", columns=("id", "left_id", "right_id", "gamma_id"))
    left = _table("zz_left", columns=("id", "omega_id"))
    right = _table("zz_right", columns=("id", "omega_id"))
    omega = _table("omega")
    tables = [alpha, left, right, omega]
    relations = [
        _relation("alpha-left", alpha, left, source_column=1),
        _relation("alpha-right", alpha, right, source_column=2),
        _relation("left-omega", left, omega, source_column=1),
        _relation("right-omega", right, omega, source_column=1),
    ]
    if gamma:
        tables.append(_table("gamma"))
        relations.append(_relation("alpha-gamma", alpha, tables[-1], source_column=3))
    return tables, _snapshot(tuple(tables), tuple(relations))


@pytest.mark.parametrize("cap", [3, 4, 5])
async def test_alternatives_fit_after_accepted_tables_at_every_cap(store: SchemaStore, cap: int) -> None:
    """A larger table cap never empties the context: tables and joins first, alternatives after."""
    tables, snapshot = _bridged(gamma=True)
    await _publish(store, snapshot)
    alpha, _left, _right, omega, gamma = tables

    result = await GraphRetriever(store, _limits(max_context_tables=cap)).retrieve(
        RetrievalRequest(
            question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, gamma.node_id)
        ),
        _access(snapshot.tables),
    )

    # FILL IN — bounded by AC8 (prototype values; on a236e0169e cap 4 returns "empty"):
    #   assert result.status == "needs_clarification" and ("alpha-gamma",) in result.join_paths
    #   cap 3 and 4: {t.ref.table for t in result.tables} == {"alpha", "omega", "gamma"}, result.alternatives == (),
    #                result.truncated is True
    #   cap 5: len(result.tables) == 5 and result.alternatives (non-empty)


async def test_lexical_bridge_of_a_dropped_pair_is_not_accepted(store: SchemaStore) -> None:
    """A lexical candidate whose joins would complete a dropped pair's route is not accepted."""
    _tables, snapshot = _bridged()
    await _publish(store, snapshot)

    result = await GraphRetriever(store, _limits(max_context_tables=3, max_candidates_per_table=1)).retrieve(
        RetrievalRequest(question="alpha omega", connection_id="warehouse"), _access(snapshot.tables)
    )

    # FILL IN — bounded by AC12 (on a236e0169e: tables include zz_left, join_paths alpha-left/left-omega):
    #   assert {t.ref.table for t in result.tables} == {"alpha", "omega"}
    #   assert result.join_paths == () and result.alternatives == ()
    #   assert (result.status, result.truncated) == ("needs_clarification", True)
    #   assert result.clarification == "The ambiguous join options do not fit the context budget; request fewer tables."


async def test_explicit_bridge_of_a_dropped_pair_shows_no_route(store: SchemaStore) -> None:
    """A requested bridge table stays, but the joins that would complete the dropped route are withheld."""
    tables, snapshot = _bridged()
    await _publish(store, snapshot)
    alpha, left, _right, omega = tables

    result = await GraphRetriever(store, _limits(max_context_tables=3)).retrieve(
        RetrievalRequest(question="", connection_id="warehouse", table_ids=(alpha.node_id, omega.node_id, left.node_id)),
        _access(snapshot.tables),
    )

    # FILL IN — bounded by AC12 (on a236e0169e: join_paths alpha-left/left-omega, both relations listed):
    #   assert {t.ref.table for t in result.tables} == {"alpha", "omega", "zz_left"}
    #   assert result.join_paths == () and result.alternatives == ()
    #   assert not {"alpha-left", "left-omega"} & {relation.relation_id for relation in result.relations}
    #   assert (result.status, result.truncated) == ("needs_clarification", True)
```
**Why**: the cap-4 case and both bridge cases fail on today's code; all three pass with the rewrite. Mutation-check:
drop the shown-route loop (both bridge tests fail) and restore per-candidate fitting (cap 4 fails).

### FILL IN checklist
- [ ] the shown-route loop body (replace the `pass`) — bounded by R-R3.
- [ ] assertions of the three tests — bounded by AC8, AC12.

---

## Acceptance Criteria

- [ ] Explicit `alpha, omega, gamma` returns `needs_clarification` with `("alpha-gamma",)` at caps 3, 4 and 5; never
      `empty` (spec AC8, G5).
- [ ] No context lists every relation of a non-offered alternative path as join paths: the lexical bridge is not
      accepted; the explicit bridge keeps its table with no route (AC12, G7).
- [ ] Every other test in `test_graph_retrieval.py` and `test_graph_runtime.py` still passes, unchanged.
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
# - test_alternatives_fit_after_accepted_tables_at_every_cap[3|4|5]
# - test_lexical_bridge_of_a_dropped_pair_is_not_accepted
# - test_explicit_bridge_of_a_dropped_pair_shows_no_route
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes-2 --feature-id FEAT-976`)
2. **Read the spec** at the path listed above for full context (rev 0.2: §1 problem 9, R-R2, R-R3)
3. **Check dependencies** — every `Depends-on` task must be `"done"` in the
   per-spec index `sdd/tasks/index/schema-graph-enrichment-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; update it first if anything moved
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that file
6. **Implement** from the Implementation Blueprint, completing every `# FILL IN:` marker
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `parrot sdd task close TASK-6142 schema-graph-enrichment-fixes-2 verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6142
- Feature: schema-graph-enrichment-fixes-2
- Implementation SHA: e0bafe8d80980d9bfebb805cf0dfda855b86c35a
- Closed at (UTC): 2026-12-05T17:49:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 270.1s · Tokens: n/a |

### Review fixes after closure (final feature review)

The delivery followed the blueprint; the defects came from spec R-R3 as written.

- Lexical retrieval raised `ValidationError` when routes ran through each other's ends and every accepted
  candidate was removed; a dropped ambiguity could also be reported `ready`.
- A rung narrowed by `max_context_chars` could show a non-offered path as join paths (AC12).
- ruff B905 on the `zip()` call.

Fix: new helper `_withhold_routes`, applied to the first rung that fits the table cap and again to each pass-2
rung; `ambiguous` is taken from the pairs accepted in pass 1.

**Deviations (spec owner to confirm):** R-R3 says to remove *every* interior candidate per round; the code removes
only the lowest-ranked one, then looks again. R-R2 derives `ambiguous` from `bool(pair_ends)`. The task allowed two
new helpers; this adds a third.

Verification: new regression cases failed before the fix; the five Validation Contract files then gave 159 passed
and ruff was clean on both retrieval files. No model feedback recorded (spec defect, execution already closed).

## Follow-up fixes (user request: "fix all issues first")

- Ledger f913f73cd7d5, 63bd58030ad7, 0b767bedf175, 35e34bf4817f, d5a53b360171, caece79632b8: addressed.
- An independent code-reviewer pass over the first follow-up found a character-budget regression to `empty`,
  claims in spec rev 0.3 that were too strong, and a stale Decisions entry. Fixed afterwards; those later fixes
  were not reviewed again. Its codex cross-check could not run, so there is no external second opinion.
- Verification: the five Validation Contract files, 164 passed; ruff and black clean on the changed files;
  randomized graphs with varied budgets showed no shown non-offered route and no non-empty context without the
  best-ranked table.
- Not verified: the spec decision audit is stale after the Decisions edit; it could not be regenerated in the
  sandbox (`wikitoolkit build` needs the main checkout's read-only wiki).
