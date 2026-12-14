# TASK-6430: Source date, body, crossing models and corrected protocols

**Feature**: FEAT-1022 — GraphIndex: source-dated versions, queryable attributes, working vectors and entity crossing
**Spec**: `sdd/specs/graphindex-attributes-temporal-crossing.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Every other task of this feature, and FEAT-1016 (BigQuery), builds on the fields, models and protocol signatures fixed
here. Today the protocols describe signatures that no backend implements: the builder passes a `dict`, Postgres unpacks
pairs, and the error is swallowed (spec §1, probe A). Implements spec §3 Module 1 except the conformance cases (TASK-6431).

---

## Scope

**Ladder**: R7 · reuses `UniversalNode`/`UniversalEdge` (`knowledge/graphindex/schema.py:149`, `:184`) and the protocols (`knowledge/graphindex/protocols.py:172`, `:179`) · est. 130 LOC (shared with TASK-6431)

- Add `UniversalNode.body`, `UniversalNode.source_date` and `UniversalEdge.source_date`, all optional.
- Correct the signatures of `EmbeddingPersistence.upsert_embeddings` and `HybridRetrievalPersistence.hybrid_retrieve`.
- Add the `EntityCrossingPersistence` protocol.
- Create `crossing.py`: `AttributeValue`, `AttributeName`, `EntityCondition`, `EntityQuery`, `EntityHit`, `EntityPage`,
  `encode_cursor`, `decode_cursor`, `fts_document`.
- Write the unit tests, and add the two members missing in `TestEdgeKind::test_all_values` (`calls`, `implements`).

**NOT in scope**: any backend, the conformance cases (TASK-6431), the embedder and the builder (TASK-6432).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py` | MODIFY | `body` and `source_date` on nodes, `source_date` on edges |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py` | MODIFY | signatures of `EmbeddingPersistence` and `HybridRetrievalPersistence`; new `EntityCrossingPersistence` |
| `packages/ai-parrot/src/parrot/knowledge/graphindex/crossing.py` | CREATE | query and result models, cursor, text to index |
| `packages/ai-parrot/tests/knowledge/graphindex/test_schema.py` | MODIFY | new field tests; repair the outdated `TestEdgeKind::test_all_values` |
| `packages/ai-parrot/tests/knowledge/graphindex/test_protocols.py` | MODIFY | signature and export tests |
| `packages/ai-parrot/tests/knowledge/graphindex/test_crossing.py` | CREATE | unit tests of `crossing.py` |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `dev` @ `4bf2afef54`. Use these imports, names and signatures verbatim. Anything not
> listed here must be checked with `grep` or `read` before use. Lines in files that an earlier task of this feature also
> edits may have moved: search the quoted text, not the number.

### Verified Imports
```python
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator
from parrot.knowledge.graphindex.schema import EdgeKind, UniversalNode          # schema.py:64, :149
from parrot.knowledge.retrieval.lexicon import normalize_text                   # lexicon.py:33 — import INSIDE fts_document
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py
class UniversalNode(BaseModel):            # :149 — last fields: parent_id (:179), provenance, assertion
class UniversalEdge(BaseModel):            # :184 — fields source_id, target_id, kind, provenance, confidence, assertion, domain_tags (:214)

# packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py — runtime imports are stdlib-only (module docstring, :3; enforced by test_import_loads_no_framework_modules)
from typing import Any, Protocol, runtime_checkable                             # :8
class EmbeddingPersistence(Protocol):      # :172
    async def upsert_embeddings(self, ctx: Any, vectors: dict[str, Any], *, model: str = "") -> int: ...              # :175
class HybridRetrievalPersistence(Protocol):  # :179
    async def hybrid_retrieve(self, ctx: Any, query: str, *, top_k: int = 10, **options: Any) -> list[Any]: ...      # :182

# packages/ai-parrot/src/parrot/knowledge/retrieval/lexicon.py
def normalize_text(text: str) -> str: ...  # :33 — lower-cases AND removes accents
```

### Does NOT Exist
- ~~`parrot.knowledge.graphindex.crossing`~~ — created here.
- ~~`UniversalNode.body`~~, ~~`source_date`~~ — created here.
- ~~`NodeKind.PERSON`~~, ~~`NodeKind.EMAIL`~~, ~~`EdgeKind.SENT_BY`~~ — do not add enum members; meaning goes in attributes.
- ~~a helper that folds accents without lower-casing~~ — `normalize_text` is the only one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/graphindex/crossing.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_schema.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_protocols.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/graphindex/test_crossing.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalNode",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#UniversalEdge",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py#EdgeKind",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py#EmbeddingPersistence",
    "sym:packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py#HybridRetrievalPersistence",
    "sym:packages/ai-parrot/src/parrot/knowledge/retrieval/lexicon.py#normalize_text"
  ]
}
```

---

## Implementation Notes

- `protocols.py` must not import pydantic or `parrot` at runtime: name the crossing models under `TYPE_CHECKING`.
- Attribute names are restricted because TASK-6440 interpolates them in a SQLite JSON path. This is the only barrier, so it
  belongs to the model and not to a backend.
- `normalize_text` is imported inside the function: its package loads about 200 modules.
- Use Google-style docstrings with units and error conditions; they are the reference for FEAT-1016.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block to its declared path nearly verbatim, then complete
> every `# FILL IN:` marker. Never change a signature, class name or file path the blueprint fixes.

### Steps (in order)
1. Edit `schema.py` — *why*: the other files use the new fields.
2. Create `crossing.py` — *why*: the protocol names its models.
3. Edit `protocols.py` — *why*: the corrected contract is what every backend implements.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from pydantic import BaseModel, Field, model_validator' schema.py → :15)
# REPLACE that import with:
from pydantic import AwareDatetime, BaseModel, Field, model_validator

# occurrences: 1 (verified: grep -c '    assertion: Optional\[AssertionMeta\] = None' inside UniversalNode → :181; the
# same text also exists in UniversalEdge (:213), so anchor on the two lines below)
#     provenance: Provenance = Provenance.EXTRACTED
#     assertion: Optional[AssertionMeta] = None        <- UniversalNode (:180-:181)
# AFTER — insert:
    body: Optional[str] = None
    source_date: Optional[AwareDatetime] = None

# occurrences: 1 (verified: '    domain_tags: dict = Field(default_factory=dict)' followed by '@model_validator' → :214)
# AFTER — insert in UniversalEdge, before the validator:
    source_date: Optional[AwareDatetime] = None
```
**Why**: optional fields at the end keep every existing construction valid. Document them in the `Args:` of both classes:
`body` is "Full text stored inline. Use `content_ref` when the text lives elsewhere."; `source_date` is "Date of the
source. Decides which version is current; `None` means ingestion time." (for edges, "Date from which the relation holds").

### `packages/ai-parrot/src/parrot/knowledge/graphindex/crossing.py` (CREATE)
```python
"""Exhaustive entity crossing: request, result, cursor and the text that backends index (FEAT-1022)."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from typing import Annotated, Optional

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator

from parrot.knowledge.graphindex.schema import EdgeKind, UniversalNode

AttributeValue = str | int | float | bool
AttributeName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}$")]

#: Postgres rejects a tsvector over 1 MB. Text under this size never reaches it (spec probe H).
_FTS_MAX_BYTES = 500_000


class EntityCondition(BaseModel):
    """One AND condition: the result must be linked, in either direction, to one of these nodes.

    Args:
        any_of: Node ids; one match is enough.
        relation: Restrict to this edge kind.
        attributes: Attributes of the edge. A value matches an equal scalar or a list that contains it.
    """

    any_of: list[str] = Field(min_length=1, max_length=50)
    relation: Optional[EdgeKind] = None
    attributes: dict[AttributeName, AttributeValue] = Field(default_factory=dict)


class EntityQuery(BaseModel):
    """Validated crossing request. All parts are combined with AND and at least one is required.

    Args:
        entities: Conditions on the relations of the node.
        attributes: Attributes of the node itself.
        text: Every word must appear in title, summary or body, with or without accents.
        since: Source date, inclusive.
        until: Source date, exclusive.
        limit: Page size.
        cursor: ``next_cursor`` of the previous page.
    """

    entities: list[EntityCondition] = Field(default_factory=list, max_length=10)
    attributes: dict[AttributeName, AttributeValue] = Field(default_factory=dict)
    text: Optional[str] = None
    since: Optional[AwareDatetime] = None
    until: Optional[AwareDatetime] = None
    limit: int = Field(default=25, ge=1, le=200)
    cursor: Optional[str] = None

    @field_validator("text")
    @classmethod
    def _blank_text_is_absent(cls, value: Optional[str]) -> Optional[str]:
        """Treat blank text as no text condition."""
        return value.strip() or None if value else None

    @model_validator(mode="after")
    def _require_one_part(self) -> "EntityQuery":
        """Reject a request that would return the whole graph."""
        if not (self.entities or self.attributes or self.text or self.since or self.until):
            raise ValueError("EntityQuery needs at least one of: entities, attributes, text, since, until")
        return self
```
**Why this shape**: limits and names come from spec §2 Data Models. `AwareDatetime` rejects naive dates for free.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/crossing.py` (CREATE, continued)
```python
class EntityHit(BaseModel):
    """One match and the date it is sorted by (source date, or ingestion time when undated)."""

    node: UniversalNode
    date: datetime


class EntityPage(BaseModel):
    """One page of a crossing. ``total`` counts every match, not only this page."""

    total: int
    hits: list[EntityHit] = Field(default_factory=list)
    next_cursor: Optional[str] = None


def encode_cursor(date: datetime, node_id: str) -> str:
    """Return an opaque cursor for the last hit of a page."""
    return base64.urlsafe_b64encode(json.dumps([date.isoformat(), node_id]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """Return the ``(date, node_id)`` of :func:`encode_cursor`.

    Raises:
        ValueError: When ``cursor`` is anything else.
    """
    # FILL IN: decode, check it is a two-item list of strings and that the date carries a timezone; turn
    # binascii.Error, UnicodeDecodeError, TypeError and KeyError into ValueError("invalid cursor") — bounded by
    # test_cursor_round_trip_and_garbage (any other string raises ValueError)


def fts_document(*parts: str | None) -> str:
    """Return the text to index: the parts as written plus, when different, their accent-folded form.

    The result never exceeds 500,000 bytes and is always valid UTF-8.
    """
    from parrot.knowledge.retrieval.lexicon import normalize_text  # its package loads about 200 modules

    raw = " ".join(part for part in parts if part)
    folded = normalize_text(raw)
    if folded == raw.lower():
        return raw.encode()[:_FTS_MAX_BYTES].decode("utf-8", "ignore")
    both = f"{raw} {folded}"
    if len(both.encode()) <= _FTS_MAX_BYTES:
        return both
    half = raw.encode()[: _FTS_MAX_BYTES // 2].decode("utf-8", "ignore")
    return f"{half} {normalize_text(half)}".encode()[:_FTS_MAX_BYTES].decode("utf-8", "ignore")
```
**Why**: the comparison is against `raw.lower()` because `normalize_text` also lower-cases; comparing with `raw` would
double almost every text. When both forms do not fit, each keeps half, so an accented document stays searchable in both.

### `packages/ai-parrot/src/parrot/knowledge/graphindex/protocols.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'from typing import Any, Protocol, runtime_checkable' protocols.py → :8)
# REPLACE with:
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from datetime import datetime

    from parrot.knowledge.graphindex.crossing import EntityPage, EntityQuery

# occurrences: 1 — REPLACE the body of `class EmbeddingPersistence(Protocol):` (:172) method (:175) with:
    async def upsert_embeddings(
        self, ctx: Any, vectors: Mapping[str, Sequence[float]], *, model: str = "", nodes: Sequence[Any] | None = None
    ) -> int:
        """Attach vectors to the current version of each node id; return the rows written.

        With ``nodes``, a vector is stored only when the current version has the same title, summary and body as the
        node that was embedded. Ids without a current version are skipped.
        """
        ...

# occurrences: 1 — REPLACE the method of `class HybridRetrievalPersistence(Protocol):` (:182) with:
    async def hybrid_retrieve(
        self, ctx: Any, *, query_embedding: Sequence[float] | None = None, model: str | None = None,
        fts_terms: str | None = None, seeds: list[str] | None = None, as_of: datetime | None = None,
        weights: dict[str, float] | None = None, limit: int = 20, reranker: Any = None, rerank_top_k: int = 10,
    ) -> list[Any]:
        """Fuse graph, vector and text legs over one snapshot. ``model`` restricts the vector leg to that model."""
        ...

# occurrences: 1 — BEFORE `@runtime_checkable` + `class SourceCoherencePersistence(Protocol):` (:185-:186) insert:
@runtime_checkable
class EntityCrossingPersistence(Protocol):
    """Backends that answer an exhaustive entity crossing."""

    async def find_by_entities(self, ctx: Any, query: EntityQuery) -> EntityPage:
        """Return one page of every current node that satisfies ``query``, newest first, with the exact total.

        Raises ``ValueError`` on an invalid cursor. A tenant without data reads as an empty page.
        """
        ...
```
**Why**: the hybrid signature is the one Postgres already has (`persist_postgres.py:1501`) plus `model`; the old one was
never implemented. The annotations are strings at runtime, so the module stays stdlib-only.

### FILL IN checklist
- [ ] `crossing.py::decode_cursor` — parse and reject; bounded by `test_cursor_round_trip_and_garbage`
- [ ] test bodies below; bounded by the description of each test

---

## Acceptance Criteria

- [ ] A naive `source_date` is rejected on nodes and edges; every existing construction of both models still validates
- [ ] An empty `EntityQuery`, 51 ids, 11 conditions, `limit` 0 or 201, a naive date and an attribute name with quotes or
      brackets each raise `ValidationError`
- [ ] `fts_document("Pokémon")` contains "pokemon"; 3 MB of text stays under 500,000 bytes and is valid UTF-8
- [ ] `protocols.py` still loads no framework module (`test_import_loads_no_framework_modules`)
- [ ] `test_schema.py` is green, `TestEdgeKind::test_all_values` included
- [ ] `ruff check` is clean on the files of this task, and no file outside the table above changes
- [ ] No public symbol, file or dependency beyond the ones this task declares

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_schema.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_protocols.py -q`
- `pytest packages/ai-parrot/tests/knowledge/graphindex/test_crossing.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/graphindex/test_crossing.py — plain pytest, no database
def test_query_rejects_empty_and_out_of_limits(): ...   # each limit of the AC, one parametrized case per limit
def test_attribute_name_is_restricted(): ...            # 'a"b', "a[0]", "", "a" * 65 rejected on nodes AND edges
def test_cursor_round_trip_and_garbage(): ...           # round trip keeps microseconds; "", "abc", base64 of "{}" raise ValueError
def test_fts_document_folds_and_caps(): ...             # "Pokémon", plain ASCII not doubled, "é"-heavy 3 MB text under the cap
def test_blank_text_is_not_a_condition(): ...           # EntityQuery(text="  ") raises, with attributes it is None

# packages/ai-parrot/tests/knowledge/graphindex/test_schema.py
def test_source_date_requires_timezone(): ...           # on UniversalNode and UniversalEdge
def test_source_date_and_body_default_to_none(): ...

# packages/ai-parrot/tests/knowledge/graphindex/test_protocols.py
def test_embedding_contract_signature(): ...            # inspect.signature: vectors, model, nodes
def test_hybrid_contract_signature(): ...               # query_embedding, model, fts_terms, seeds, as_of, ... all keyword-only
def test_crossing_protocol_is_runtime_checkable(): ...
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
9. **Close the task** with `parrot sdd task close TASK-6430 graphindex-attributes-temporal-crossing verified`; never move the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6430
- Feature: graphindex-attributes-temporal-crossing
- Implementation SHA: b09cc73cbc61f314354341eb9ec93572cb37821f
- Closed at (UTC): 2026-12-14T18:44:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 168.53s · Tokens: 985436 in / 8831 out |
