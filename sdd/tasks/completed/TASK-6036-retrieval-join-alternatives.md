# TASK-6036: Retrieval — ambiguous join pairs return their authorized alternatives

**Feature**: FEAT-962 — Schema graph — description provenance, taxonomy refresh and join alternatives
**Spec**: `sdd/specs/schema-graph-enrichment-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6035, TASK-6034
**Assigned-to**: unassigned
**Discovered-from**: `issue:87b90bafb803`

---

## Context

Spec §3 Module 5 (rules R-J1…R-J4). With `documents.created_by_id` and `documents.updated_by_id` both
referencing `users`, `_build_context` returns `_clarification_context` with no tables and no relations,
so the caller cannot see the options it is asked to choose between, and one ambiguous pair blanks out
every other path. This task returns the pair's authorized alternatives in `GraphContext.alternatives`
(field from TASK-6032) and keeps every unambiguous path.

---

## Scope

**Ladder**: R7 · reuses `_adjacency` (graph_retrieval.py:487), `_shortest_path` (:498), `_PATH_CLARIFICATION` (:37) · est. 90 LOC

- R-J1: add `_shortest_paths(...)` returning up to `_MAX_ALTERNATIVE_PATHS = 4` shortest relation-id
  paths within `max_hops`, deterministic order (length, then relation ids).
- R-J2: in `_build_context`, record ambiguous pairs instead of returning early; assemble unambiguous paths
  as today; add each ambiguous pair's tables, alternative-path relations and nodes; ambiguous relations
  never enter `join_paths`.
- R-J3: when any pair is ambiguous, `_fit_context` emits `status="needs_clarification"`,
  `clarification=_PATH_CLARIFICATION`, `alternatives=...`; alternative paths are kept whole or dropped
  whole (their nodes are protected like `joined`, their columns like `join_columns`).
- Update the path half of `test_ambiguous_connection_and_paths` (the bridges are authorized there, so they
  are now returned as alternatives); keep its connection half unchanged.
- Write the two M5 retriever tests and the runtime-level variant of spec §4.

**NOT in scope**: describe_table relations (spec Non-Goal), connection ambiguity (unchanged), prose
(TASK-6035), any tool/toolkit change (alternatives flow through the existing `GraphContext` JSON).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` | MODIFY | `_shortest_paths`, `_build_context`, `_fit_context` |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` | MODIFY | 2 tests + update the path-ambiguity assertions |
| `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` | MODIFY | runtime-level variant |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# graph_retrieval.py already imports GraphContext, RelationRecord, TableNode, ... (verified: graph_retrieval.py:14-33).
# test_graph_runtime.py already imports GraphQueryRuntime and RetrievalRequest-adjacent models — verify the header
# and add `RetrievalRequest` from parrot.knowledge.wiki.schema.graph_models if it is not imported yet.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py
_PATH_CLARIFICATION = "Specify which authorized join path to use."  # line 37
@dataclass(frozen=True)
class _Path:  # line 62 — relation_ids: tuple[str, ...], node_ids: tuple[str, ...], ambiguous: bool
class GraphRetriever:  # line 70
    def _build_context(self, view: _View, candidates: tuple[str, ...], access: GraphAccess, *, explicit: bool) -> GraphContext  # line 140
        #  :152 for left, right in itertools.combinations(candidates, 2):
        #  :153     path = _shortest_path(adjacency, view.relations, left, right, self.limits.max_hops)
        #  :156     if path.ambiguous:
        #  :157         return _clarification_context(view.snapshot, _PATH_CLARIFICATION, truncated)
        #  :158     paths[left, right] = path
        #  :177 relation_ids = sorted({...path.relation_ids})   :179 join_columns = {...}
        #  :192 joined = {...}   :193 return self._fit_context(... explicit=explicit (:201), truncated=truncated)
    def _fit_context(self, view, tables, relations, communities, join_paths, join_columns, joined, *, explicit: bool, truncated: bool) -> GraphContext  # line 205
        #  :227 join_paths=join_paths,  :228 status="ready",  :229 clarification=None,
def _adjacency(view: _View) -> dict[str, list[tuple[str, str]]]  # line 487
def _shortest_path(adjacency, relations, source, target, max_hops) -> _Path | None  # line 498 — counts paths capped at 2
def _clarification_context(snapshot, clarification, truncated) -> GraphContext  # line 576 — keep for other callers

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py
def _relation(relation_id, source, target, *, source_column=0, target_column=0, state="eligible") -> RelationRecord  # line 95
async def test_ambiguous_connection_and_paths(store)  # line 262 — path half at lines 280-309 asserts tables == () today
async def test_caps_never_hide_a_join_or_an_ambiguity(store)  # line 392 — must keep passing

# packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py
def _pg_runtime(store, access, monkeypatch) -> tuple[GraphQueryRuntime, list[str]]  # line 499
class GraphQueryRuntime: async def context(self, request: RetrievalRequest) -> GraphContext  # graph_runtime.py:224 — passes the retriever result through
```

### Does NOT Exist

- ~~`_shortest_paths`~~, ~~`_MAX_ALTERNATIVE_PATHS`~~ — added here.
- ~~`GraphContext.candidates`~~ / ~~`GraphContext.options`~~ — the field is `alternatives` (TASK-6032).
- ~~`RelationRecord.alternative`~~ — alternatives are relation-id paths on the context, not a relation flag.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._build_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#GraphRetriever._fit_context",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_shortest_path",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py#_adjacency",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_models.py#GraphContext"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- Hidden tables/relations are already removed by `_build_view`; never re-read the raw snapshot (R-J4).
- A path with a non-`eligible` relation is still ambiguous (existing `_shortest_path` rule); such paths
  appear only in `alternatives`, never in `join_paths`.
- Determinism: alternatives sorted by `(len(path), path)`; enumeration bounded by `_MAX_ALTERNATIVE_PATHS`
  so a dense graph cannot explode.
- Caps: an explicit request whose tables + alternative nodes exceed `max_context_tables` returns the
  existing truncated empty context, as today for a too-large join.

---

## Implementation Blueprint

### Steps (in order)

1. Add `_MAX_ALTERNATIVE_PATHS` and `_shortest_paths` — *why*: R-J1; `_shortest_path` keeps counting for
   the ambiguity decision and its `_Path` shape stays.
2. Rework the pair loop in `_build_context` to collect `ambiguous: dict[tuple[str, str], tuple[tuple[str, ...], ...]]`
   — *why*: R-J2, one ambiguous pair must not discard the rest.
3. Extend `_fit_context` with `alternatives` — *why*: R-J3 status/clarification and whole-path trimming.
4. Update the existing path-ambiguity assertions, then add the new tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/schema/graph_retrieval.py` (MODIFY)

```python
# occurrences: 1 (verified: grep -c '_PATH_CLARIFICATION = "Specify which authorized join path to use."' graph_retrieval.py)
# AFTER — insert below that line (verified: graph_retrieval.py:37)
_MAX_ALTERNATIVE_PATHS = 4
```

```python
# occurrences: 1 (verified: grep -c 'def _shortest_path(' graph_retrieval.py)
# BEFORE — insert above `def _shortest_path(` (verified: graph_retrieval.py:498)
def _shortest_paths(
    adjacency: dict[str, list[tuple[str, str]]], source: str, target: str, max_hops: int, limit: int
) -> tuple[tuple[str, ...], ...]:
    """Enumerate up to ``limit`` shortest relation-id paths between two tables within ``max_hops``.

    Args:
        adjacency: Undirected join adjacency from ``_adjacency``.
        source: Left table node id.
        target: Right table node id.
        max_hops: Maximum path length in relations.
        limit: Maximum number of paths returned.

    Returns:
        Paths sorted by length then relation ids; empty when the tables are not connected.
    """
    # FILL IN: level-wise BFS recording ALL parents (node, relation_id) per node at its first level; stop at
    # the level that reaches target; backtrack every parent chain into relation-id paths; sort by
    # (len, path) and return at most `limit` — bounded by R-J1 and determinism
```

```python
# Pair loop in _build_context — REPLACE lines 151-158 (from `paths: dict[tuple[str, str], _Path] = {}` through
# `paths[left, right] = path`; each anchor occurrence: 1) with:
        paths: dict[tuple[str, str], _Path] = {}
        ambiguous: dict[tuple[str, str], tuple[tuple[str, ...], ...]] = {}
        for left, right in itertools.combinations(candidates, 2):
            path = _shortest_path(adjacency, view.relations, left, right, self.limits.max_hops)
            if path is None:
                continue
            if path.ambiguous:
                ambiguous[left, right] = _shortest_paths(
                    adjacency, left, right, self.limits.max_hops, _MAX_ALTERNATIVE_PATHS
                )
                continue
            paths[left, right] = path
# FILL IN (rest of _build_context): the accept loop counts each ambiguous pair's nodes (both tables + every
# alternative path's nodes) toward the cap like a linking path; relations = join-path relations ∪ every
# alternative relation; join_columns includes alternative relation columns; `joined` includes alternative
# nodes; pass alternatives=tuple(sorted(set(path for found in ambiguous.values() for path in found),
# key=lambda item: (len(item), item))) — a flat, sorted, de-duplicated tuple of relation-id paths.
# — bounded by R-J2, R-J3
```

```python
# _fit_context (line 205): add keyword-only `alternatives: tuple[tuple[str, ...], ...] = ()` and in the
# GraphContext(...) call REPLACE lines 228-229 (`status="ready",` / `clarification=None,`; occurrences 1 each):
                status="needs_clarification" if alternatives else "ready",
                clarification=_PATH_CLARIFICATION if alternatives else None,
                alternatives=alternatives,
# FILL IN: the trimming loop must never drop a relation referenced by `alternatives` (the GraphContext
# validator rejects it) — protect those relations/columns exactly like join paths — bounded by R-J3
```

**Why this shape**: the existing ready path is untouched when nothing is ambiguous; ambiguity becomes data
instead of an early return.

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py` (MODIFY)

```python
# UPDATE test_ambiguous_connection_and_paths, path half (lines 304-309). Replace the assertions after
# `path_result = ...` with:
    assert path_result.status == "needs_clarification"
    assert path_result.clarification == "Specify which authorized join path to use."
    assert {table.ref.table for table in path_result.tables} == {"left", "bridge_a", "bridge_b", "right"}
    assert path_result.alternatives == (("left-a", "a-right"), ("left-b", "b-right"))
    assert path_result.join_paths == ()
# (and update the docstring: equal paths now return their authorized alternatives)

# APPEND — FILL IN the two M5 tests (names verbatim):
#   test_two_valid_join_paths_return_alternatives — documents(id, created_by_id, updated_by_id) and users(id)
#     with two eligible relations (source_column=1 / 2, target_column=0): needs_clarification, both tables,
#     both relations, alternatives == (("<rel1>",), ("<rel2>",)).
#   test_unambiguous_paths_survive_an_ambiguous_pair — add a third table joined unambiguously to documents;
#     its relation stays in join_paths alongside the alternatives.
# — bounded by AC9, AC10
```

### `packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py` (MODIFY)

```python
# APPEND — FILL IN the runtime-level variant named test_two_valid_join_paths_return_alternatives (same name as
# spec §4 integration row): publish the documents/users snapshot, build `runtime, _ = _pg_runtime(store, access,
# monkeypatch)`, call `await runtime.context(RetrievalRequest(question="", connection_id="warehouse",
# table_ids=(documents.node_id, users.node_id)))` and assert status/alternatives as above. — bounded by AC9
```

### FILL IN checklist

- [ ] `_shortest_paths` enumeration.
- [ ] `_build_context` assembly with ambiguous pairs.
- [ ] `_fit_context` protection of alternative relations.
- [ ] Updated assertions + three new tests.

---

## Acceptance Criteria

- [ ] Spec AC9 and AC10 hold, covered by the tests.
- [ ] `test_caps_never_hide_a_join_or_an_ambiguity` and the connection half of
  `test_ambiguous_connection_and_paths` pass unchanged.
- [ ] `ruff check` clean; `black --line-length 120` unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_retrieval.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/schema/test_graph_runtime.py -q`
- `pytest packages/ai-parrot/tests/bots/database/test_graph_agent.py -q`

---

## Test Specification

Two retriever tests and one runtime-level test as named above, plus the updated path-ambiguity
assertions.

---

## Agent Instructions

When you pick up this task:
1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug schema-graph-enrichment-fixes --feature-id FEAT-962`)
2. **Read the spec** (§3 Module 5, `## Decisions` → `ambiguity-returns-alternatives`)
3. **Check dependencies** — TASK-6035 and TASK-6034 must be `done`
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/schema-graph-enrichment-fixes.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:`
7. **Verify** — run the Validation Commands
8. **Commit the code** — stage only the files listed above
9. **Close the task** with `parrot sdd task close TASK-6036 schema-graph-enrichment-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6036
- Feature: schema-graph-enrichment-fixes
- Implementation SHA: 633b248cf18ff719fa9f9f3788d28063a3be74c2
- Closed at (UTC): 2026-12-04T11:51:57+00:00
- Fix commits: 633b248cf18ff719fa9f9f3788d28063a3be74c2

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback_id | coder-feedback:966c1c6f93640f9220c0d101 |
| review | Fixed: ambiguous pair over the table cap was reported ready |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 566.2s · Tokens: n/a |
| validation | merge tier green before (73 passed) and after the review fix |
