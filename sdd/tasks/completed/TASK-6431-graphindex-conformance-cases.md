# TASK-6431: Conformance cases for dates, crossing and vectors

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6430
**Assigned-to**: unassigned

---

## Context

The cases freeze what "newest source date wins", "exhaustive crossing" and "vectors of the same text" mean, for every
backend: Postgres (TASK-6435, TASK-6436, TASK-6438), SQLite (TASK-6439, TASK-6440) and, later, FEAT-1016. They are written before the backends, so
no backend defines its own semantics. Implements the conformance part of spec §3 Module 1.

---

## Scope

**Ladder**: R7 · reuses `ALL_CASES` and its helpers (`persistence_conformance.py:136`) · part of the 130 LOC of Module 1

- Add three lists of cases to `persistence_conformance.py`, with the same shape as `ALL_CASES`.
- Do not connect them here: each backend task connects the lists it satisfies.

**NOT in scope**: changing the existing cases or lists; any test file that runs the new lists.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` | MODIFY | `DATED_CASES`, `CROSSING_CASES`, `EMBEDDING_CASES` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from datetime import datetime, timedelta, timezone
import numpy as np
from parrot.knowledge.graphindex.crossing import EntityCondition, EntityQuery   # created by TASK-6430
from parrot.knowledge.graphindex.schema import EdgeKind, GraphUpdate, NodeKind, UniversalEdge, UniversalNode  # already imported (:13)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py
Case = Callable[[Any, Any], Awaitable[None]]                                                         # :15
def _node(node_id: str, title: str = "", source_uri: str = "doc.py") -> UniversalNode: ...           # :18
def _edge(src: str, dst: str, kind: EdgeKind = EdgeKind.REFERENCES) -> UniversalEdge: ...            # :22
def _update(**kwargs: Any) -> GraphUpdate: ...                                                       # :26
async def _graph(persistence, ctx) -> tuple[dict[str, Any], list[tuple[str, str, str]]]: ...         # :32
ALL_CASES: list[Case] = [                                                                            # :136
STATELESS_CASES: list[Case] = [case_missing_store_reads_empty]                                       # :147

# packages/ai-parrot/src/parrot/knowledge/graphindex/pg_schema.py
def resolve_pg_settings(*, dsn=None, schema=None) -> PgSettings: ...   # :78 — .embedding_dim; import inside the helper
```

### Does NOT Exist
- ~~`DATED_CASES`~~, ~~`CROSSING_CASES`~~, ~~`EMBEDDING_CASES`~~ — created here.
- ~~a conformance run on Postgres~~ — TASK-6435 creates `test_postgres_conformance.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py#_node",
    "sym:packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py#_edge",
    "sym:packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py#_graph"
  ]
}
```

---

## Implementation Notes

- A case uses only protocol methods: no SQL and no private attribute of a backend.
- `EMBEDDING_CASES` must not use `body`: the first backend task that runs them (TASK-6435) lands before bodies are written.
- Postgres compares source dates with the server clock, so use dates in the past.
- The graph of `_mailbox` is the one of the reference question; the same data feeds every crossing case.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Extend the imports and add the helpers below `_graph` — *why*: the cases share one mailbox.
2. Add the cases and the three lists before `# Cases that need a backend that actually stores data.` (:135).

### `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` (MODIFY) — dated cases
```python
# occurrences: 1 (verified: grep -c '^# Cases that need a backend that actually stores data.' → :135)
# BEFORE that line — insert:
def _day(n: int) -> datetime:
    return datetime(2026, 1, 1, tzinfo=timezone.utc) + timedelta(days=n)


async def case_newest_source_date_wins(persistence: Any, ctx: Any) -> None:
    """Any load order leaves the newest source date as the current version."""
    for day, title in ((120, "may"), (0, "january"), (150, "june"), (31, "february")):
        await persistence.persist_graph(ctx, [_node("promo", title).model_copy(update={"source_date": _day(day)})], [])
        nodes, _ = await _graph(persistence, ctx)
        assert nodes["promo"].title == ("may" if day in (120, 0) else "june")
    assert nodes["promo"].source_date == _day(150)


async def case_equal_dates_last_ingestion_wins(persistence: Any, ctx: Any) -> None:
    """With the same source date, or without any, the last ingestion is current."""
    for title in ("one", "two"):
        dated = _node("dated", title).model_copy(update={"source_date": _day(10)})
        await persistence.persist_graph(ctx, [dated, _node("undated", title)], [])
    nodes, _ = await _graph(persistence, ctx)
    assert nodes["dated"].title == "two" and nodes["undated"].title == "two"


async def case_body_dates_and_edge_attributes_round_trip(persistence: Any, ctx: Any) -> None:
    """Body, dates and attributes of nodes and edges survive a save and a load."""
    node = _node("a").model_copy(update={"body": "full text", "source_date": _day(3), "domain_tags": {"to": ["x", "y"]}})
    edge = _edge("a", "b").model_copy(
        update={"source_date": _day(3), "domain_tags": {"roles": ["from", "cc"], "name": "Steven"}}
    )
    await persistence.persist_graph(ctx, [node, _node("b")], [edge])
    nodes, edges = await persistence.load_graph(ctx)
    stored = next(n for n in nodes if n.node_id == "a")
    assert (stored.body, stored.source_date, stored.domain_tags) == ("full text", _day(3), {"to": ["x", "y"]})
    assert (edges[0].source_date, edges[0].domain_tags) == (_day(3), edge.domain_tags)


async def case_late_edge_keeps_current_attributes(persistence: Any, ctx: Any) -> None:
    """An older edge never replaces the attributes of a newer one."""
    for day, role in ((20, "from"), (5, "cc")):
        edge = _edge("a", "b").model_copy(update={"source_date": _day(day), "domain_tags": {"roles": [role]}})
        await persistence.persist_graph(ctx, [_node("a"), _node("b")], [edge])
    _, edges = await persistence.load_graph(ctx)
    assert [e.domain_tags for e in edges] == [{"roles": ["from"]}]


async def case_slice_keeps_relations_of_other_documents(persistence: Any, ctx: Any) -> None:
    """Replacing a document keeps the relations that other documents have with the nodes that stay."""
    await persistence.replace_document_slice(ctx, "a.py", [_node("a1", source_uri="a.py")], [])
    await persistence.replace_document_slice(ctx, "b.py", [_node("b1", source_uri="b.py")], [_edge("b1", "a1")])
    await persistence.replace_document_slice(ctx, "a.py", [_node("a1", "changed", source_uri="a.py")], [])
    nodes, edges = await _graph(persistence, ctx)
    assert nodes["a1"].title == "changed" and edges == [("b1", "a1", EdgeKind.REFERENCES.value)]


DATED_CASES: list[Case] = [
    case_newest_source_date_wins,
    case_equal_dates_last_ingestion_wins,
    case_body_dates_and_edge_attributes_round_trip,
    case_late_edge_keeps_current_attributes,
    case_slice_keeps_relations_of_other_documents,
]
```
**Why this shape**: each case is one rule of spec §2. The backend may keep history or not; only the current state is asserted.

### `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` (MODIFY) — crossing cases, after `DATED_CASES`
```python
async def _mailbox(persistence: Any, ctx: Any) -> None:
    """Seven emails from Steven (one without the topic), one from Maria that names him, and the people."""
    people = [
        _node(f"person:{p}@x.com", f"{p}@x.com").model_copy(update={"domain_tags": {"entity_type": "person"}})
        for p in ("steven", "maria")
    ]
    nodes, edges = list(people), []
    for i in range(8):
        sender, other = ("steven", "maria") if i < 7 else ("maria", "steven")
        body = "Pikachu" if i == 3 else "hablamos de Pokémon"
        tags = {"entity_type": "email", "to": [f"{other}@x.com"], "size": i, "read": i % 2 == 0}
        nodes.append(
            _node(f"email:{i}", f"mail {i}").model_copy(
                update={"body": body, "source_date": _day(i // 2), "domain_tags": tags}
            )
        )
        for person, roles in ((sender, ["from"]), (other, ["to", "cc"] if i == 7 else ["to"])):
            edges.append(
                _edge(f"email:{i}", f"person:{person}@x.com").model_copy(
                    update={"source_date": _day(i // 2), "domain_tags": {"roles": roles}}
                )
            )
    await persistence.persist_graph(ctx, nodes, edges)


def _linked(person: str, **attributes: Any) -> EntityCondition:
    return EntityCondition(any_of=[f"person:{person}@x.com"], attributes=attributes)


async def _ids(persistence: Any, ctx: Any, **query: Any) -> list[str]:
    page = await persistence.find_by_entities(ctx, EntityQuery(limit=200, **query))
    assert page.total == len(page.hits) and page.next_cursor is None
    return sorted(hit.node.node_id.removeprefix("email:") for hit in page.hits)


async def case_crossing_reference_question(persistence: Any, ctx: Any) -> None:
    """Who wrote it, what it says and both people at once; the role decides, not the mention."""
    await _mailbox(persistence, ctx)
    sent = _linked("steven", roles="from")
    assert await _ids(persistence, ctx, entities=[sent], text="pokemon") == ["0", "1", "2", "4", "5", "6"]
    assert await _ids(persistence, ctx, entities=[sent], text="POKÉMON hablamos") == ["0", "1", "2", "4", "5", "6"]
    assert await _ids(persistence, ctx, entities=[_linked("steven", roles="cc")]) == ["7"]
    assert len(await _ids(persistence, ctx, entities=[sent, _linked("maria", roles="to")])) == 7
    other_kind = EntityCondition(any_of=["person:steven@x.com"], relation=EdgeKind.MENTIONS)
    assert await _ids(persistence, ctx, entities=[other_kind]) == []
    assert await _ids(persistence, ctx, entities=[sent], text="pokemon digimon") == []
```
**Why**: "every word must appear" is asserted with two words; the accented query and the plain one give the same result.

### `packages/ai-parrot/tests/knowledge/graphindex/persistence_conformance.py` (MODIFY) — rest of the crossing cases and the vector cases
```python
async def case_crossing_attributes_and_dates(persistence: Any, ctx: Any) -> None:
    """Scalars, list members, booleans and date limits (since inclusive, until exclusive)."""
    await _mailbox(persistence, ctx)
    assert await _ids(persistence, ctx, attributes={"to": "maria@x.com", "entity_type": "email"}) == list("0123456")
    assert await _ids(persistence, ctx, attributes={"size": 3}) == ["3"]
    assert await _ids(persistence, ctx, attributes={"read": True, "to": "maria@x.com"}) == list("0246")
    assert await _ids(persistence, ctx, attributes={"missing": "x"}) == []
    assert await _ids(persistence, ctx, attributes={"entity_type": "email"}, since=_day(1), until=_day(2)) == ["2", "3"]


async def case_crossing_pages_add_up(persistence: Any, ctx: Any) -> None:
    """Pages are ordered newest first, never repeat and add up to the total."""
    await _mailbox(persistence, ctx)
    seen, dates, cursor = [], [], None
    while True:
        query = EntityQuery(attributes={"entity_type": "email"}, limit=3, cursor=cursor)
        page = await persistence.find_by_entities(ctx, query)
        assert page.total == 8
        seen += [hit.node.node_id for hit in page.hits]
        dates += [hit.date for hit in page.hits]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 8 and dates == sorted(dates, reverse=True)


async def case_crossing_empty_and_bad_cursor(persistence: Any, ctx: Any) -> None:
    """A tenant without data gives an empty page; a bad cursor raises."""
    page = await persistence.find_by_entities(ctx, EntityQuery(text="pokemon"))
    assert (page.total, page.hits, page.next_cursor) == (0, [], None)
    try:
        await persistence.find_by_entities(ctx, EntityQuery(text="pokemon", cursor="garbage"))
    except ValueError:
        return
    raise AssertionError("an invalid cursor was accepted")


def _vector(position: int) -> Any:
    from parrot.knowledge.graphindex.pg_schema import resolve_pg_settings

    vector = np.zeros(resolve_pg_settings().embedding_dim, dtype=np.float32)
    vector[position] = 1.0
    return vector


async def case_vectors_follow_text_and_model(persistence: Any, ctx: Any) -> None:
    """A mapping of arrays is stored, a vector of another text is refused and models do not mix."""
    a, b = _node("a", "alpha"), _node("b", "beta")
    await persistence.persist_graph(ctx, [a, b], [])
    vectors = {"a": _vector(0), "b": _vector(1), "ghost": _vector(2)}
    assert await persistence.upsert_embeddings(ctx, vectors, model="m1", nodes=[a, b]) == 2
    stale = b.model_copy(update={"title": "old beta"})
    assert await persistence.upsert_embeddings(ctx, {"b": _vector(0)}, model="m1", nodes=[stale]) == 0
    assert await persistence.upsert_embeddings(ctx, {"b": _vector(0)}, model="m2") == 1
    hits = await persistence.hybrid_retrieve(ctx, query_embedding=_vector(0), model="m1", limit=1)
    assert [hit.concept_id for hit in hits] == ["a"]
    hits = await persistence.hybrid_retrieve(ctx, query_embedding=_vector(0), model="m2", limit=5)
    assert [hit.concept_id for hit in hits] == ["b"]


CROSSING_CASES: list[Case] = [
    case_crossing_reference_question,
    case_crossing_attributes_and_dates,
    case_crossing_pages_add_up,
    case_crossing_empty_and_bad_cursor,
]
EMBEDDING_CASES: list[Case] = [case_vectors_follow_text_and_model]
```
**Why**: `total` is checked on every query and every page, so a backend that cuts results cannot pass.

### FILL IN checklist
- [ ] Update the module docstring to name the three new lists; bounded by its current wording
- [ ] If a case contradicts spec §2, stop and report it: do not adapt the case to a backend

---

## Acceptance Criteria

- [ ] `persistence_conformance.py` imports without a database and without asyncpg
- [ ] `ALL_CASES`, `STATELESS_CASES` and the existing cases are unchanged; `test_graph_backends.py` stays green
- [ ] The three lists hold 5, 4 and 1 cases
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_graph_backends.py -q`

---

## Test Specification

The cases are tests themselves: the backend tasks execute them. Here it is enough that `test_graph_backends.py`, which
imports this module, collects and passes.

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
9. **Close the task** with `parrot sdd task close TASK-6431 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6431
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: 6c77e36aa164b0d33b662fb4dbfdd633481dbdb3
- Closed at (UTC): 2026-12-14T21:52:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 178.66s · Tokens: 766917 in / 6634 out |
