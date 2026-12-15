# TASK-6435: Postgres vectors and hybrid query follow the protocol

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6430, TASK-6431, TASK-6434
**Assigned-to**: unassigned

---

## Context

The builder hands over a mapping of numpy vectors and Postgres unpacks pairs, so every vector is lost and the error is
swallowed (spec §1, probe A). The hybrid query only follows edges from source to target, so a person never reaches the emails
that point at them, and it mixes vectors of different models. Implements spec §3 Module 4 (goals G1 and G4).

---

## Scope

**Ladder**: R6 · reuses `upsert_embeddings` and `hybrid_retrieve` (`knowledge/graphindex/persist_postgres.py:1348`, `:1501`), `normalize_text` (`knowledge/retrieval/lexicon.py:33`) · est. 60 LOC

- `upsert_embeddings`: accept the mapping of the protocol, keep accepting pairs, and refuse a vector whose text is not the
  current one when `nodes` is given.
- `hybrid_retrieve`: numpy query vectors, `model` filter, incoming edges on the first hop, accents, body for the reranker
  and a `snippet` for the reader.
- Create `test_postgres_conformance.py` with `ALL_CASES` and `EMBEDDING_CASES`.

**NOT in scope**: writing bodies and source dates (TASK-6436); `find_by_entities` (TASK-6438); the toolkit (TASK-6441); the fusion weights.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` | MODIFY | `upsert_embeddings`, `_apply_hybrid_reranker`, `hybrid_retrieve`, `HybridCandidate.snippet` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py` | CREATE | the conformance suite on Postgres |
| `packages/ai-parrot/tests/knowledge/graphindex/test_embeddings_postgres.py` | MODIFY | mapping, numpy vectors, late text |
| `packages/ai-parrot/tests/knowledge/graphindex/test_hybrid_retrieve.py` | MODIFY | person to emails, model filter, accents |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from collections.abc import Mapping, Sequence                              # new in persist_postgres.py
from parrot.knowledge.graphindex.pg_schema import validate_embedding_dim   # already imported by the module
from parrot.knowledge.retrieval.lexicon import normalize_text              # import INSIDE hybrid_retrieve
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py
class HybridCandidate(BaseModel):                                                                # :145
    body_ref: Optional[str] = None
    evidence: list[dict] = Field(default_factory=list)
async def upsert_embeddings(self, ctx, items: list[tuple[str, list[float]]], *, model="") -> int: ...    # :1348
async def _apply_hybrid_reranker(self, reranker, query, candidates, top_n) -> list[HybridCandidate]: ... # :1440
async def _read_body_ref(self, body_ref) -> str: ...                                             # used by the reranker
async def hybrid_retrieve(self, ctx, *, query_embedding=None, fts_terms=None, seeds=None, as_of=None, weights=None,
                          limit=20, reranker=None, rerank_top_k=10) -> list[HybridCandidate]: ...       # :1501
# inside hybrid_retrieve: `ph(value)` appends a parameter and returns its placeholder; `graph_leg`, `knn_leg` and
# `fts_leg` are the CTEs that are fused.
```

### Does NOT Exist
- ~~`HybridCandidate.body`~~ — only a 300 character `snippet` leaves the method; the whole body goes to the reranker.
- ~~an operator `<->`~~ — vectors are compared with `<=>` (cosine distance), so nothing is normalised here.
- ~~`nv.model`~~ — the model is a column of `embeddings`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_embeddings_postgres.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_hybrid_retrieve.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.upsert_embeddings",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence._apply_hybrid_reranker",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#PostgresPersistence.hybrid_retrieve",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py#HybridCandidate"
  ]
}
```

---

## Implementation Notes

- A vector belongs to a text. `nodes` holds the nodes that were embedded; when the current version has another title,
  summary or body, the vector is skipped and logged: a late load must never put an old vector on newer content.
- `float(value)` for each number: the pgvector codec rejects numpy scalars in a plain list.
- Both directions only on the first hop. Following incoming edges at every hop would return every email of every
  recipient of the seed.
- Without `as_of` the filter is `upper_inf(validity)`, not `validity @> now()`: a version that starts at the `now()` of a
  later transaction would be invisible, and the partial indexes cover the first form.
- `getattr(node, "body", None)` is on purpose: the method also receives nodes of older callers.
- Postgres tests: see `GRAPHINDEX_PG_DSN` in TASK-6433. Read only that variable, and skip without it.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. `upsert_embeddings` — *why*: TASK-6432 already sends the mapping, and the conformance case checks it end to end.
2. `hybrid_retrieve` and the reranker, hunk by hunk.
3. The conformance file, then the tests of both methods.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — vectors
```python
# occurrences: 1 (verified: grep -c '    async def upsert_embeddings(' → :1348). REPLACE the whole method with:
    async def upsert_embeddings(
        self,
        ctx: TenantContext,
        vectors: Mapping[str, Sequence[float]] | Sequence[tuple[str, Sequence[float]]],
        *,
        model: str = "",
        nodes: Optional[Sequence[UniversalNode]] = None,
    ) -> int:
        """Attach vectors to the CURRENT version of each concept.

        Raises:
            ValueError: When a vector does not have ``GRAPHINDEX_EMBEDDING_DIM`` numbers.
        """
        items = dict(vectors)
        for vector in items.values():
            validate_embedding_dim(vector)
        embedded = {node.node_id: node for node in nodes} if nodes is not None else None

        pool = await self._ensure_pool(ctx)
        written = 0
        async with pool.acquire() as conn, conn.transaction():
            for concept_id in sorted(items):
                current = await conn.fetchrow(
                    f"""
                    SELECT version_id, title, coalesce(summary, '') AS summary, coalesce(body, '') AS body
                    FROM {self._schema}.node_versions WHERE concept_id = $1 AND upper_inf(validity)
                    """,
                    concept_id,
                )
                node = embedded.get(concept_id) if embedded is not None else None
                if current is None or (
                    embedded is not None
                    and (
                        node is None
                        or (current["title"], current["summary"], current["body"])
                        != (node.title, node.summary or "", getattr(node, "body", None) or "")
                    )
                ):
                    logger.warning("upsert_embeddings: %r has no current version with that text, skipped", concept_id)
                    continue
                await conn.execute(
                    f"""
                    INSERT INTO {self._schema}.embeddings (concept_id, version_id, model, embedding)
                    VALUES ($1, $2, $3, $4)
                    ON CONFLICT (version_id, model) DO UPDATE SET embedding = EXCLUDED.embedding
                    """,
                    concept_id,
                    current["version_id"],
                    model,
                    [float(value) for value in items[concept_id]],
                )
                written += 1
        return written
```
**Why**: `dict(vectors)` accepts a mapping and a list of pairs, so no caller breaks. Ids are written in order, like every
other write of this feature, so two loads cannot wait for each other.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — reranker and hybrid query, first half
```diff
# in HybridCandidate (:145), AFTER `    evidence: list[dict] = Field(default_factory=list)` (occurrences: 1) add:
+    snippet: str = ""

# _apply_hybrid_reranker (:1440) — each hunk occurs once
@@
         candidates: list[HybridCandidate],
         top_n: int,
+        bodies: Mapping[str, str],
     ) -> list[HybridCandidate]:
         """Re-rank fused candidates, falling back to fused order on failure/NaN.
@@
         docs: list[SearchResult] = []
         for cand in candidates:
-            body = await self._read_body_ref(cand.body_ref)
+            body = bodies.get(cand.concept_id) or await self._read_body_ref(cand.body_ref)
             content = "\n".join(part for part in (cand.title, body) if part)
             docs.append(

# hybrid_retrieve (:1501) — each hunk occurs once
@@
         ctx: TenantContext,
         *,
-        query_embedding: Optional[list[float]] = None,
+        query_embedding: Optional[Sequence[float]] = None,
+        model: Optional[str] = None,
         fts_terms: Optional[str] = None,
         seeds: Optional[list[str]] = None,
@@
                 ``seeds`` is given, or ``as_of`` is a naive datetime.
         """
+        if query_embedding is not None:
+            query_embedding = [float(value) for value in query_embedding]
         if not (query_embedding or fts_terms or seeds):
             raise ValueError("hybrid_retrieve: at least one of query_embedding / fts_terms / seeds must be provided")
         if as_of is not None:
             self._require_aware(as_of)
-        as_of_t = as_of or datetime.now(tz=timezone.utc)
+        from parrot.knowledge.retrieval.lexicon import normalize_text  # its package loads about 200 modules
+
         w = {**_DEFAULT_HYBRID_WEIGHTS, **(weights or {})}
         max_depth = 5
@@
             return f"${len(params)}"
 
-        as_of_ph = ph(as_of_t)
+        as_of_ph = ph(as_of) if as_of is not None else None
+
+        def valid(alias: str) -> str:
+            return f"{alias}.validity @> {as_of_ph}::timestamptz" if as_of_ph else f"upper_inf({alias}.validity)"
+
         cte_parts: list[str] = []
         candidate_sources: list[str] = []
@@
                     FROM unnest({seeds_ph}::text[]) AS s
                     UNION
-                    SELECT e.dst, h.depth + 1, e.evidence_ref
+                    SELECT CASE WHEN e.src = h.concept_id THEN e.dst ELSE e.src END, h.depth + 1, e.evidence_ref
                     FROM hood h
                     JOIN {self._schema}.edges e
-                        ON e.src = h.concept_id AND e.validity @> {as_of_ph}::timestamptz
+                        ON (e.src = h.concept_id OR (h.depth = 0 AND e.dst = h.concept_id)) AND {valid("e")}
                     WHERE h.depth < {max_depth_ph}::int
                 ),
```
**Why**: `valid("nv")` writes the date filter in one place, so the three legs and the final join always look at the same
snapshot.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/persist_postgres.py` (MODIFY) — hybrid query, second half
```diff
# each hunk occurs once
@@
             knn_limit_ph = ph(max(limit * 5, 50))
             hood_filter = "AND nv.concept_id IN (SELECT concept_id FROM graph_leg)" if seeds else ""
+            model_filter = f"AND emb.model = {ph(model)}" if model is not None else ""
             cte_parts.append(f"""
                 knn_leg AS (
@@
                     FROM {self._schema}.embeddings emb
                     JOIN {self._schema}.node_versions nv ON nv.version_id = emb.version_id
-                    WHERE nv.validity @> {as_of_ph}::timestamptz
+                    WHERE {valid("nv")}
                     {hood_filter}
+                    {model_filter}
                     ORDER BY dist LIMIT {knn_limit_ph}::int
                 )
@@
             reg_ph = ph(regconfig)
             terms_ph = ph(fts_terms)
+            folded_ph = ph(normalize_text(fts_terms))
+            tsquery = (
+                f"(websearch_to_tsquery({reg_ph}::regconfig, {terms_ph})"
+                f" || websearch_to_tsquery({reg_ph}::regconfig, {folded_ph}))"
+            )
             fts_limit_ph = ph(max(limit * 5, 50))
             cte_parts.append(f"""
                 fts_leg AS (
                     SELECT nv.concept_id,
-                           ts_rank_cd(nv.fts, websearch_to_tsquery({reg_ph}::regconfig, {terms_ph})) AS raw_score,
-                           row_number() OVER (
-                               ORDER BY ts_rank_cd(nv.fts, websearch_to_tsquery({reg_ph}::regconfig, {terms_ph})) DESC
-                           ) AS rnk
+                           ts_rank_cd(nv.fts, {tsquery}) AS raw_score,
+                           row_number() OVER (ORDER BY ts_rank_cd(nv.fts, {tsquery}) DESC) AS rnk
                     FROM {self._schema}.node_versions nv
-                    WHERE nv.validity @> {as_of_ph}::timestamptz
-                      AND nv.fts 
@@
+                    WHERE {valid("nv")} AND nv.fts 
@@
                     ORDER BY raw_score DESC LIMIT {fts_limit_ph}::int
                 )
@@
             {",".join(cte_parts)},
             candidates AS ({candidates_sql})
-            SELECT c.concept_id, nv.version_id, nv.title, nv.body_ref,
+            SELECT c.concept_id, nv.version_id, nv.title, nv.body_ref, {"nv.body" if reranker else "NULL"} AS body,
+                   left(coalesce(nullif(nv.body, ''), nv.summary, ''), 300) AS snippet,
                    ({score_expr}) AS score,
                    {", ".join(select_extra)}
             FROM candidates c
             JOIN {self._schema}.node_versions nv
-                ON nv.concept_id = c.concept_id AND nv.validity @> {as_of_ph}::timestamptz
+                ON nv.concept_id = c.concept_id AND {valid("nv")}
             {join_graph}
             {join_knn}
@@
                     body_ref=row["body_ref"],
                     evidence=evidence,
+                    snippet=row["snippet"],
                 )
             )
 
         if reranker is not None and fts_terms and candidates:
-            candidates = await self._apply_hybrid_reranker(reranker, fts_terms, candidates, rerank_top_k)
+            bodies = {row["concept_id"]: row["body"] for row in rows if row["body"]}
+            candidates = await self._apply_hybrid_reranker(reranker, fts_terms, candidates, rerank_top_k, bodies)
 
         return candidates
```
**Why**: the query searches the words as written and without accents, because the index holds both forms (TASK-6436). The body
is only fetched when a reranker will read it.

### `packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py` (CREATE)
```python
"""The conformance suite of GraphIndex on Postgres (FEAT-1022). Needs a disposable pgvector in GRAPHINDEX_PG_DSN."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest

from parrot.knowledge.graphindex.factory import make_stub_tenant_context
from parrot.knowledge.graphindex.persist_postgres import PostgresPersistence

from .persistence_conformance import ALL_CASES, EMBEDDING_CASES

PG_DSN = os.environ.get("GRAPHINDEX_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="needs a disposable pgvector database in GRAPHINDEX_PG_DSN")

CASES = [*ALL_CASES, *EMBEDDING_CASES]


@pytest.fixture
async def persistence() -> AsyncIterator[PostgresPersistence]:
    """A persistence in its own schema, dropped at the end."""
    schema = f"gi_conf_{uuid.uuid4().hex[:12]}"
    backend = PostgresPersistence(PG_DSN, schema=schema)
    yield backend
    pool = await backend._ensure_pool()
    async with pool.acquire() as conn:
        await conn.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
    await backend.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.__name__)
async def test_conformance(case: Any, persistence: PostgresPersistence) -> None:
    await case(persistence, make_stub_tenant_context("conformance"))
```
**Why**: `CASES` is one list, so TASK-6436 and TASK-6438 add a name each and nothing else.

### FILL IN checklist
- [ ] Docstrings of `upsert_embeddings` (`ctx`, `vectors`, `model`, `nodes`, returns) and of the new `model` argument
- [ ] The body of `_apply_hybrid_reranker` documents `bodies`
- [ ] test bodies below

---

## Acceptance Criteria

- [ ] `ALL_CASES` and `EMBEDDING_CASES` pass on Postgres
- [ ] A mapping of numpy vectors and a list of pairs store the same rows; a wrong size raises `ValueError` and writes nothing
- [ ] A vector whose node text is not the current one is skipped with a warning
- [ ] Seeding with a person returns the emails that point at them; a person two hops away through another email is not
      reached by incoming edges
- [ ] With two models in the table, `model="a"` never returns a candidate found only by a vector of `"b"`
- [ ] Every existing test of `test_hybrid_retrieve.py` and `test_embeddings_postgres.py` passes unchanged
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_postgres_conformance.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_embeddings_postgres.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_hybrid_retrieve.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_embeddings_postgres.py — reuse the fixtures pg_persistence and ctx
async def test_mapping_of_numpy_vectors(pg_persistence, ctx): ...      # AC2
async def test_vector_of_old_text_is_skipped(pg_persistence, ctx): ... # nodes=[node with another summary] -> 0 rows

# packages/ai-parrot/tests/knowledge/graphindex/test_hybrid_retrieve.py
async def test_person_reaches_emails(pg_persistence, ctx): ...         # email -> person edges, seeds=[person]
async def test_model_filter_and_numpy_query(pg_persistence, ctx): ...  # two models, np.array query
async def test_accents_do_not_matter(pg_persistence, ctx): ...         # title "Pokemon", query "Pokémon"
async def test_reranker_reads_the_body(pg_persistence, ctx): ...       # UPDATE node_versions SET body = ... with SQL
```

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
9. **Close the task** with `parrot sdd task close TASK-6435 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6435
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: c2533a25846c022b54d11408c0338462f3ec46dd
- Closed at (UTC): 2026-12-14T22:14:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 459.28s · Tokens: n/a |
