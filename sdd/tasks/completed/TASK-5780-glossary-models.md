# TASK-5780: Glossary package, data models and term ids

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5781
**Assigned-to**: unassigned

---

## Context

Spec §2 Data Models and §3 Module 2. Creates the Pydantic models every other glossary module uses, the term-id rule and the term ↔ wiki-page mapping.

---

## Scope

- Create `glossary/models.py` with the type aliases, constants, models, `term_id_for`, `term_to_page`,
  `page_to_term` exactly as fixed below.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py`.

**NOT in scope**: storage (TASK-5783), matching (TASK-5781), bank files (TASK-5782).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/models.py` | CREATE | Models, constants, id rule, page mapping |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.store import WikiPageRecord, estimate_tokens  # verified: parrot/knowledge/wiki/operations.py:26
from parrot.knowledge.wiki.glossary.matcher import normalize_text       # created by TASK-5781
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/store.py:606
class WikiPageRecord(BaseModel):
    concept_id: str = Field(..., min_length=1); node_id: Optional[str] = None; title: str = ""
    category: str = "concept"; summary: str = ""; body: str = ""; source_id: Optional[str] = None
    token_count: int = Field(default=0, ge=0); origin: str = "ingest"; asserted_by: Optional[str] = None
    updated_at: Optional[str] = None; content_hash: Optional[str] = None
    attrs: dict[str, str] = Field(default_factory=dict)   # persisted to page_attrs; any key, string values
def estimate_tokens(text: str) -> int                      # store.py:479

# packages/ai-parrot/src/parrot/knowledge/wiki/__init__.py — lazy export pattern to copy:
#   _EXPORT_MODULES: dict[str, str] = {...}; __all__ = list(_EXPORT_MODULES)
#   def __getattr__(name): module_path = _EXPORT_MODULES.get(name); ... importlib.import_module(...)
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.models`~~ — created here (the package `__init__.py` is created by TASK-5781;
  its public export map is added by TASK-5787).
- ~~`WikiPageRecord.aliases`~~ — aliases go in `attrs["aliases"]` as a JSON array string.
- ~~A `term` category in `WikiPageCategory`~~ — the store category is an open string; do not edit the enum.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/models.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#WikiPageRecord",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/store.py#estimate_tokens"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `page_to_term(term_to_page(t).model_dump(), term_to_page(t).attrs) == t` must hold for every valid term
  (lossless round trip). That is why `related`, `defines` and `sense` are stored as attrs too — the
  service additionally writes them as edges (TASK-5783).

---

## Implementation Blueprint

### Steps (in order)
1. Create `models.py` from the block — *why*: fixed contract every other task imports.
2. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/models.py` (CREATE)
```python
"""Glossary data models, the term-id rule and the term <-> page mapping (FEAT-917)."""
from __future__ import annotations

import json
import re
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field

from parrot.knowledge.wiki.glossary.matcher import normalize_text
from parrot.knowledge.wiki.store import WikiPageRecord, estimate_tokens

TermStatus = Literal["active", "deprecated"]
MatchLane = Literal["exact", "fuzzy"]
GlossaryLayer = Literal["agent_tenant", "agent", "shared_tenant", "shared", "repo"]

TERM_CATEGORY = "term"
TERM_ID_PREFIX = "term:"
REL_RELATED = "related_term"
REL_DEFINES = "defines"
ATTR_ALIASES, ATTR_LANGUAGE, ATTR_STATUS = "aliases", "language", "status"
ATTR_CASE_SENSITIVE, ATTR_REPLACED_BY, ATTR_SENSE = "case_sensitive", "replaced_by", "sense"
ATTR_RELATED, ATTR_DEFINES, ATTR_SOURCE_FILE = "related", "defines", "source_file"
_SENSE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class GlossaryTerm(BaseModel):
    """One sense of one term."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1)
    sense: str | None = None
    definition: str = Field(..., min_length=1, max_length=400)
    body: str = ""
    aliases: list[str] = Field(default_factory=list)
    language: str | None = None
    status: TermStatus = "active"
    case_sensitive: bool = False
    replaced_by: str | None = None
    related: list[str] = Field(default_factory=list)
    defines: list[str] = Field(default_factory=list)


class BankEntry(BaseModel):
    """One sense as stored in bank.json and seen by the matcher."""

    term_id: str
    name: str
    definition: str
    aliases: list[str]
    case_sensitive: bool = False
    status: TermStatus = "active"
    replaced_by: str | None = None
    related: list[str] = Field(default_factory=list)
    layer: GlossaryLayer = "repo"


class AliasBank(BaseModel):
    schema_version: int = 1
    version: str
    entries: list[BankEntry]


class TermMatch(BaseModel):
    surface: str
    alias: str
    lane: MatchLane
    confidence: float
    senses: list[BankEntry]


class GlossaryBudget(BaseModel):
    max_terms: int = 12
    max_tokens: int = 600
    max_expansion: int = 3


class GapCandidate(BaseModel):
    token: str
    count: int
    first_seen: str
    last_seen: str
    status: Literal["open", "dismissed"] = "open"


def term_id_for(name: str, sense: str | None = None) -> str:
    """``term:<slug>`` or ``term:<slug>.<sense>``; slug = normalize_text(name) with '-' for spaces.

    Raises:
        ValueError: When the slug is empty or ``sense`` is not kebab-case.
    """
    # FILL IN: build slug, validate sense with _SENSE_RE — bounded by spec §2 "Term id rule"
    raise NotImplementedError


def term_to_page(term: GlossaryTerm, *, asserted_by: str | None = None,
                 extra_attrs: Mapping[str, str] | None = None) -> WikiPageRecord:
    """Map a term to its page: category 'term', origin 'authored', attrs as strings."""
    # FILL IN: concept_id=node_id=term_id_for(...); title=name; summary=definition; body=body or definition;
    #   token_count=estimate_tokens(body or definition); attrs: ATTR_* keys, lists as json.dumps,
    #   case_sensitive "0"/"1", omit None values; merge extra_attrs last — bounded by lossless round trip
    raise NotImplementedError


def page_to_term(page: Mapping[str, Any], attrs: Mapping[str, str]) -> GlossaryTerm:
    """Inverse of term_to_page.

    Raises:
        ValueError: When ``page`` is not a term page (category != 'term').
    """
    # FILL IN: ignore ATTR_SOURCE_FILE and unknown attrs; json.loads list attrs — bounded by lossless round trip
    raise NotImplementedError
```
**Why this shape**: fields, defaults and names are fixed by spec §2; `extra_attrs` lets the service store
`source_file` (TASK-5786) without widening `GlossaryTerm`, which forbids extra fields.

### FILL IN checklist
- [ ] `models.py::term_id_for` — slug + sense validation; bounded by spec §2 id rule
- [ ] `models.py::term_to_page` / `page_to_term` — lossless round trip; bounded by AC below
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `term_id_for("Fast Lane") == "term:fast-lane"`; `term_id_for("Lane", "sdd") == "term:lane.sdd"`;
      `term_id_for("Sábana") == "term:sabana"`; empty slug or `sense="Bad Sense"` raises `ValueError`.
- [ ] Term → page → term is lossless for a term with every field set.
- [ ] `page_to_term` raises `ValueError` for a page whose category is not `term`.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_models.py
import pytest

from parrot.knowledge.wiki.glossary.models import GlossaryTerm, page_to_term, term_id_for, term_to_page


def test_term_id_rule():
    assert term_id_for("Fast Lane") == "term:fast-lane"
    assert term_id_for("Lane", "sdd") == "term:lane.sdd"
    assert term_id_for("Sábana") == "term:sabana"
    with pytest.raises(ValueError):
        term_id_for("!!!")
    with pytest.raises(ValueError):
        term_id_for("Lane", "Bad Sense")


def test_term_page_roundtrip():
    term = GlossaryTerm(name="Lane", sense="sdd", definition="An SDD execution path.", body="Long.",
                        aliases=["lanes"], language="en", status="deprecated", case_sensitive=True,
                        replaced_by="term:fast-lane", related=["term:fast-lane"], defines=["file:a.py"])
    page = term_to_page(term, asserted_by="tester")
    assert page.category == "term" and page.concept_id == "term:lane.sdd"
    assert page_to_term(page.model_dump(), page.attrs) == term


def test_page_to_term_rejects_other_categories():
    with pytest.raises(ValueError):
        page_to_term({"concept_id": "x", "category": "concept", "title": "x", "summary": "x"}, {})
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5781 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5780 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-luna
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 2 (gpt-5.6-terra delivered nothing, citing a round-trip contradiction) · Duration: 442s · Tokens: n/a. Merge-tier run: 103 passed, 1 known unrelated failure (issue:1a14d2dda7dc).

**Deviations from spec**: none; a body identical to the definition round-trips as an empty body
