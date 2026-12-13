# TASK-5787: Glossary operations, input models and the wiki_query preamble helper

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5784, TASK-5785, TASK-5786
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8. Transport-neutral glossary operations (same shape as `op_query` / `op_remember`), their
input models, the single description source both MCP transports read (`GLOSSARY_OPERATIONS`), and
`glossary_preamble`, which `wiki_query` and `wikitoolkit query` prepend (wired in TASK-5788 / TASK-5793).

---

## Scope

- Create `glossary/operations.py` with five input models, five `op_glossary_*` coroutines,
  `GLOSSARY_OPERATIONS` and `glossary_preamble`.
- Add the PEP 562 lazy public export map to `glossary/__init__.py` (created empty by TASK-5781) — this is the
  first task downstream of every exported module (models, matcher, bank, locations, store, service, view, render).
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py`.

**NOT in scope**: registering the operations (TASK-5788), framework wrappers (TASK-5789).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py` | CREATE | Operations + preamble |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py` | MODIFY | Lazy public export map |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.operations import OperationResult          # verified: parrot/knowledge/wiki/operations.py:35
from parrot.knowledge.wiki.glossary.service import GlossaryService    # TASK-5783 (+ gap methods, TASK-5785)
from parrot.knowledge.wiki.glossary.models import GlossaryTerm        # TASK-5780
from parrot.knowledge.wiki.glossary.view import GlossaryView          # TASK-5784
from parrot.knowledge.wiki.glossary.render import render_glossary_block   # TASK-5784
from parrot.knowledge.wiki.glossary.bank import load_bank             # TASK-5782
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher    # TASK-5781
from parrot.knowledge.wiki.glossary.markdown import write_through     # TASK-5786
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/operations.py:35
class OperationResult(BaseModel):
    text: str = ""
    data: dict[str, Any] | None = None
    is_error: bool = False
# Operation convention (operations.py:282): async def op_x(store, params, **context) -> OperationResult;
# input models are plain BaseModel with Field(description=...) on every field.

# GlossaryService (TASK-5783/5785): plane_dir, layer, source_dir, add_term, get_term, list_terms, list_gaps
# GlossaryView (TASK-5784): GlossaryView(layers, *, fuzzy=True, refresh_seconds=30.0); resolve; lookup; bank
# render_glossary_block(matches, bank, *, max_terms=12, max_tokens=600, max_expansion=3, tool_hint=...)
```

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.operations`~~ — created here.
- ~~Operation descriptions duplicated as string literals in the transport or in the wrappers~~ — both read
  `GLOSSARY_OPERATIONS`; the manifest test (`test_mcp_manifest_golden.py`) asserts they are identical.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/operations.py#OperationResult"
  ]
}
```

---

## Implementation Notes

### Decided behaviour
- Every operation returns `OperationResult`; failures (unknown term, validation error, `WikiStoreBusy`)
  return `is_error=True` with a one-line message. Operations never raise.
- `op_glossary_define`: entries from `GlossaryView([(service.layer, service.plane_dir)], refresh_seconds=0).lookup`;
  for each, the full term from `service.get_term(term_id)`; text = name, aliases, definition, body, related
  names; `data = {"terms": [term.model_dump() ...]}`. Not found → `is_error=True`, "unknown term: <ref>".
- `op_glossary_resolve`: the rendered block for `params.text` (`tool_hint="glossary_define"`,
  `max_tokens=params.budget_tokens`) and `data = {"matches": [{"surface", "alias", "lane", "term_ids"}]}`.
- `op_glossary_list`: one line per term `<id> — <name>: <definition>`; `data = {"terms": [...ids]}`.
- `op_glossary_add`: builds `GlossaryTerm`, `add_term`, and when `service.source_dir` is not None calls
  `write_through(term, service.source_dir)` (repository plane: tracked files are the shared source, spec §8 Q2).
- `op_glossary_gaps`: `list_gaps(limit=params.limit)`, one line per gap `<token> ×<count> (last <date>)`.
- `glossary_preamble(plane_dir, text, *, budget_tokens)`: synchronous, never raises; `""` when `plane_dir` is
  None, the bank is missing or nothing matched; otherwise the block with `max_tokens=min(600, budget_tokens // 4)`
  and `tool_hint="glossary_define"`.

### Descriptions (fixed text, used verbatim by both transports)
- `glossary_define` — "Define an internal term of this project's glossary (id, canonical name or alias): meaning, aliases, long explanation and related terms."
- `glossary_resolve` — "Find the glossary terms that appear in a text and return their short definitions."
- `glossary_list` — "List the terms of this project's glossary, optionally filtered by status (active or deprecated)."
- `glossary_add` — "Add or update a term in this project's glossary."
- `glossary_gaps` — "List jargon-looking tokens seen in questions that match no glossary term, most frequent first."

---

## Implementation Blueprint

### Steps (in order)
1. Write the input models and `GLOSSARY_OPERATIONS` — *why*: fixed contract for TASK-5788 / TASK-5789.
2. Write the five operations and `glossary_preamble`.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/operations.py` (CREATE)
```python
"""Transport-neutral glossary operations (FEAT-917)."""
from __future__ import annotations

import logging
from pathlib import Path

from pydantic import BaseModel, Field

from parrot.knowledge.wiki.glossary.bank import load_bank
from parrot.knowledge.wiki.glossary.markdown import write_through
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher
from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.render import render_glossary_block
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.knowledge.wiki.operations import OperationResult

logger = logging.getLogger(__name__)
PREAMBLE_MAX_TOKENS = 600


class GlossaryDefineInput(BaseModel):
    term: str = Field(..., description="Term id, canonical name or alias")


class GlossaryResolveInput(BaseModel):
    text: str = Field(..., description="Free text to scan for glossary terms")
    budget_tokens: int = Field(default=600, description="Token budget for the returned definitions")


class GlossaryListInput(BaseModel):
    status: str | None = Field(default=None, description="active|deprecated")


class GlossaryAddInput(BaseModel):
    name: str = Field(..., description="Canonical name")
    definition: str = Field(..., description="Short definition, one or two sentences")
    aliases: list[str] = Field(default_factory=list, description="Acronyms, variants, other languages")
    body: str = Field(default="", description="Long explanation (markdown)")
    sense: str | None = Field(default=None, description="Kebab-case sense key when the name has several senses")
    language: str | None = Field(default=None, description="BCP-47 language tag of the definition")
    case_sensitive: bool = Field(default=False, description="Match exactly, keeping case (acronyms)")


class GlossaryGapsInput(BaseModel):
    limit: int = Field(default=50, description="Maximum number of candidates")


GLOSSARY_OPERATIONS: dict[str, tuple[type[BaseModel], str]] = {
    # FILL IN: the five entries, descriptions verbatim from "Descriptions" above
}


async def op_glossary_define(service: GlossaryService, params: GlossaryDefineInput) -> OperationResult:
    raise NotImplementedError  # FILL IN: Decided behaviour


async def op_glossary_resolve(service: GlossaryService, params: GlossaryResolveInput) -> OperationResult:
    raise NotImplementedError  # FILL IN


async def op_glossary_list(service: GlossaryService, params: GlossaryListInput) -> OperationResult:
    raise NotImplementedError  # FILL IN


async def op_glossary_add(service: GlossaryService, params: GlossaryAddInput) -> OperationResult:
    raise NotImplementedError  # FILL IN: write_through when service.source_dir is not None


async def op_glossary_gaps(service: GlossaryService, params: GlossaryGapsInput) -> OperationResult:
    raise NotImplementedError  # FILL IN


def glossary_preamble(plane_dir: Path | None, text: str, *, budget_tokens: int) -> str:
    """Definitions block for ``text`` from the repository bank, or '' — never raises."""
    raise NotImplementedError  # FILL IN: load_bank + GlossaryMatcher + render_glossary_block
```
**Why this shape**: names and inputs are spec §3 Module 8; `GLOSSARY_OPERATIONS` is the single description source.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/__init__.py` (MODIFY — replace the docstring-only module from TASK-5781)
```python
"""parrot.knowledge.wiki.glossary — glossary of internal terms (FEAT-917).

Exports resolve lazily (PEP 562) so the prompt hook can import ``matcher`` / ``bank`` / ``render``
without loading pydantic models or the SQLite store.
"""
from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MODULES: dict[str, str] = {
    "GlossaryTerm": "parrot.knowledge.wiki.glossary.models",
    "BankEntry": "parrot.knowledge.wiki.glossary.models",
    "AliasBank": "parrot.knowledge.wiki.glossary.models",
    "TermMatch": "parrot.knowledge.wiki.glossary.models",
    "GlossaryBudget": "parrot.knowledge.wiki.glossary.models",
    "GapCandidate": "parrot.knowledge.wiki.glossary.models",
    "term_id_for": "parrot.knowledge.wiki.glossary.models",
    "GlossaryMatcher": "parrot.knowledge.wiki.glossary.matcher",
    "normalize_text": "parrot.knowledge.wiki.glossary.matcher",
    "load_bank": "parrot.knowledge.wiki.glossary.bank",
    "merge_banks": "parrot.knowledge.wiki.glossary.bank",
    "layer_dirs": "parrot.knowledge.wiki.glossary.locations",
    "GlossaryStore": "parrot.knowledge.wiki.glossary.store",
    "GlossaryService": "parrot.knowledge.wiki.glossary.service",
    "GlossaryView": "parrot.knowledge.wiki.glossary.view",
    "render_glossary_block": "parrot.knowledge.wiki.glossary.render",
}
__all__ = list(_EXPORT_MODULES)


def __getattr__(name: str) -> Any:
    """Resolve a public export lazily on first attribute access.

    Raises:
        AttributeError: If ``name`` is not a public glossary export.
    """
    module_path = _EXPORT_MODULES.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module_path), name)
    globals()[name] = value
    return value
```
**Why**: every module in the map exists once this task's dependencies are done (models 5780, matcher 5781,
bank/locations 5782, store/service 5783, view/render 5784), so the public API resolves for every name.

### FILL IN checklist
- [ ] `GLOSSARY_OPERATIONS` — five entries, exact descriptions
- [ ] five `op_glossary_*` — Decided behaviour, never raise
- [ ] `glossary_preamble` — never raises, budget cap
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `GLOSSARY_OPERATIONS` has exactly the five names, each mapped to its input model and fixed description.
- [ ] `from parrot.knowledge.wiki.glossary import GlossaryService, GlossaryView, GlossaryTerm` works, and a bare
      `import parrot.knowledge.wiki.glossary` imports neither pydantic models nor the store.
- [ ] `op_glossary_define` returns the long body for an alias; unknown term → `is_error=True`.
- [ ] `op_glossary_resolve` returns the block and the matched term ids.
- [ ] `op_glossary_add` stores the term and, for a service with `source_dir`, writes the term file.
- [ ] `glossary_preamble(None, ...)`, a missing bank or no match → `""`; a known term → a `<glossary>` block
      naming `glossary_define`.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_operations.py
import pytest

from parrot.knowledge.wiki.glossary.models import GlossaryTerm
from parrot.knowledge.wiki.glossary.operations import (
    GLOSSARY_OPERATIONS, GlossaryAddInput, GlossaryDefineInput, GlossaryResolveInput,
    glossary_preamble, op_glossary_add, op_glossary_define, op_glossary_resolve,
)
from parrot.knowledge.wiki.glossary.service import GlossaryService


@pytest.fixture
async def service(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    await svc.add_term(GlossaryTerm(name="Sábana", definition="Weekly report.", body="Long body.",
                                    aliases=["weekly sheet"]))
    return svc


def test_operation_registry():
    assert set(GLOSSARY_OPERATIONS) == {"glossary_define", "glossary_resolve", "glossary_list",
                                        "glossary_add", "glossary_gaps"}


async def test_define_and_unknown(service):
    result = await op_glossary_define(service, GlossaryDefineInput(term="weekly sheet"))
    assert "Long body." in result.text and not result.is_error
    assert (await op_glossary_define(service, GlossaryDefineInput(term="nope"))).is_error


async def test_resolve(service):
    result = await op_glossary_resolve(service, GlossaryResolveInput(text="send la sabana"))
    assert "<glossary>" in result.text and result.data["matches"][0]["term_ids"] == ["term:sabana"]


async def test_add_writes_through(tmp_path):
    svc = GlossaryService.from_dir(tmp_path / "plane", read_only=False)
    svc.source_dir = tmp_path / "wiki" / "glossary"
    await op_glossary_add(svc, GlossaryAddInput(name="Fast Lane", definition="Quick path."))
    assert (svc.source_dir / "fast-lane.md").exists()


async def test_preamble(service):
    assert glossary_preamble(None, "la sabana", budget_tokens=4000) == ""
    assert "glossary_define" in glossary_preamble(service.plane_dir, "la sabana", budget_tokens=4000)
    assert glossary_preamble(service.plane_dir, "nothing here", budget_tokens=4000) == ""
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5784, TASK-5785 and TASK-5786 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5787 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-terra
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 431s · Tokens: n/a. Merge-tier run: 133 passed. Review fix 3ba45f5db5: glossary_add records source_file.

**Deviations from spec**: none
