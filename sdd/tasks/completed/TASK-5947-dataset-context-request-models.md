# TASK-5947: Request models for the dataset-context branch

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5946
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 2. The frontend activates a context with `{"dataset_context": "verizon"}` and may add query
slugs with `query_slugs` (G2, G4). This task adds the two Pydantic models that validate that client
payload — a trust boundary: only these two keys, bounded sizes, identifier-safe names.

---

## Scope

**Ladder**: R7 · reuses `pydantic.BaseModel`, sibling `DatasetPatchRequest` (`models/datasets.py:26`),
`CONTEXT_NAME_PATTERN` from TASK-5946 · est. 45 LOC

- Add `ExtraQuerySlug` (with the `dataset_name` property) and `DatasetContextRequest` (with the bare-string
  coercion validator and the `clears_context` property) to `parrot/models/datasets.py`; export both.
- Append the M2 unit tests to `test_dataset_contexts.py`.

**NOT in scope**: using the models in handlers (TASK-5948, TASK-5949); any change to the existing models.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/models/datasets.py` | MODIFY | `ExtraQuerySlug`, `DatasetContextRequest`, `__all__` |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py` | MODIFY | M2 unit tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: use these exact imports and signatures. Verify anything else before using it.

### Verified Imports
```python
import re  # stdlib
from enum import Enum  # models/datasets.py:13
from typing import Optional  # models/datasets.py:14 — extend to: from typing import Any, Optional
from pydantic import BaseModel, Field  # models/datasets.py:16 — extend to: BaseModel, ConfigDict, Field, field_validator
from parrot.tools.dataset_manager.config import CONTEXT_NAME_PATTERN  # created by TASK-5946 (config.py, below FILE_SUFFIXES)
from parrot.models.datasets import DatasetContextRequest, ExtraQuerySlug  # created here
```
Import safety (verified 2026-12-03): `parrot/tools/dataset_manager/tool.py` does not import
`parrot.models.datasets`, so importing the config module from the models module is not circular.
The only importer of `parrot.models.datasets` is `ai-parrot-server/.../handlers/datasets.py:24`.

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/models/datasets.py
class DatasetPatchRequest(BaseModel):   # :26 — sibling style (Field(..., description=...))
class DatasetQueryRequest(BaseModel):   # :38
class DatasetListResponse(BaseModel):   # :83  ← insert the new models above this class
__all__ = [                             # :128
    ...
    "DatasetErrorResponse",             # :136 (last entry)
]
```
Pydantic v2: `model_fields_set` holds the names the caller passed explicitly — that is how
`clears_context` tells `{"dataset_context": null}` from an absent key.

### Does NOT Exist
- ~~`DatasetContextRequest`~~, ~~`ExtraQuerySlug`~~ — created here
- ~~`parrot/models/datasets.py` in ai-parrot-server~~ — the module lives in the core distribution
- ~~a `context` field~~ — the request key is `dataset_context` (spec v0.2), never `context`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/models/datasets.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/models/datasets.py#DatasetPatchRequest",
    "sym:packages/ai-parrot/src/parrot/models/datasets.py#DatasetQueryRequest"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `extra="forbid"` on both models: an unknown key is a 400 at the handler (AC 4).
- `query_slugs` is capped at 20 items; a bare string item becomes `{"slug": <string>}`.
- `ExtraQuerySlug.dataset_name` must always be a valid identifier: it becomes a DataFrame variable in the
  agent's REPL. Replace every character outside `[A-Za-z0-9_]` with `_`; prefix `_` when it would start with
  a digit.
- Never put the raw slug or description in an exception message beyond what Pydantic already reports.

---

## Implementation Blueprint

### Steps (in order)
1. Extend the `typing` / `pydantic` imports and import `CONTEXT_NAME_PATTERN` — *why*: the context name rule
   is defined once, in the config module (TASK-5946).
2. Insert both models above `DatasetListResponse` — *why*: request models sit together, before responses.
3. Add both names to `__all__`.
4. Append the tests; run ruff and the Validation Commands.

### `packages/ai-parrot/src/parrot/models/datasets.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class DatasetListResponse(BaseModel):' models/datasets.py)
# BEFORE — insert above `class DatasetListResponse(BaseModel):` (verified: models/datasets.py:83)
class ExtraQuerySlug(BaseModel):
    """One client-supplied query slug to add to the active dataset catalog (FEAT-949)."""

    model_config = ConfigDict(extra="forbid")

    slug: str = Field(..., pattern=r"^[\w.:-]{1,128}$", description="QuerySource slug")
    name: Optional[str] = Field(
        default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", description="Dataset name; defaults to the slug"
    )
    description: Optional[str] = Field(default=None, max_length=500, description="Dataset description")

    @property
    def dataset_name(self) -> str:
        """``name`` when given, otherwise the slug turned into a valid identifier."""
        if self.name:
            return self.name
        # FILL IN: re.sub(r"\W", "_", self.slug); prefix "_" when the result starts with a digit — bounded by
        #   Key Constraints (valid identifier)
        raise NotImplementedError


class DatasetContextRequest(BaseModel):
    """Body of the dataset-context branch of PATCH /api/v1/agents/chat/{agent_id} (FEAT-949).

    Built only from the ``dataset_context`` and ``query_slugs`` keys of the request body.
    """

    model_config = ConfigDict(extra="forbid")

    dataset_context: Optional[str] = Field(
        default=None, pattern=CONTEXT_NAME_PATTERN, description="Context to activate; null clears it"
    )
    query_slugs: list[ExtraQuerySlug] = Field(
        default_factory=list, max_length=20, description="Query slugs added to the active catalog"
    )

    @field_validator("query_slugs", mode="before")
    @classmethod
    def _coerce_bare_slugs(cls, value: Any) -> Any:
        """Accept a bare string item as ``{"slug": <string>}``."""
        # FILL IN: when value is a list, map each str item to {"slug": item}; return everything else unchanged
        return value

    @property
    def clears_context(self) -> bool:
        """True when ``dataset_context`` was sent explicitly as null."""
        return "dataset_context" in self.model_fields_set and self.dataset_context is None
```
```python
# occurrences: 1 (verified: grep -c '    "DatasetErrorResponse",' models/datasets.py)
# AFTER — insert below `    "DatasetErrorResponse",` (verified: models/datasets.py:136)
    "ExtraQuerySlug",
    "DatasetContextRequest",
```
Also update the module docstring's endpoint list with one line:
`PATCH  /agents/chat/{agent_id} → DatasetContextRequest (FEAT-949)`.
**Why this shape**: fixed by the spec §3 M2 skeleton; the handlers in TASK-5948/5949 rely on
`dataset_name` and `clears_context` by name.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py` (MODIFY)
```python
# APPEND at the end of the file (created by TASK-5946); add the import next to the existing ones:
from parrot.models.datasets import DatasetContextRequest, ExtraQuerySlug


def test_context_request_coerces_bare_slug() -> None:
    # FILL IN: DatasetContextRequest(query_slugs=["vz_extra"]).query_slugs[0].slug == "vz_extra"
    ...


@pytest.mark.parametrize(
    "payload",
    [
        {"dataset_context": "Verizon"},
        {"query_slugs": ["bad slug!"]},
        {"query_slugs": [f"s{i}" for i in range(21)]},
        {"dataset_context": "verizon", "tools": []},
    ],
)
def test_context_request_rejects_invalid(payload: dict) -> None:
    # FILL IN: pytest.raises(ValidationError) — bounded by AC 4
    ...


def test_context_request_clears_context() -> None:
    # FILL IN: {"dataset_context": None} → clears_context True; {} and {"query_slugs": []} → False
    ...


def test_extra_slug_dataset_name() -> None:
    # FILL IN: "sales.daily-v2:eu" → "sales_daily_v2_eu"; "2024_kpis" → "_2024_kpis"; explicit name wins
    ...
```

### FILL IN checklist
- [ ] `ExtraQuerySlug.dataset_name` — identifier-safe fallback name
- [ ] `DatasetContextRequest._coerce_bare_slugs` — str items → `{"slug": ...}`
- [ ] four test bodies — AC 4

---

## Acceptance Criteria

- [ ] AC 4 (spec §5, model part): an invalid slug, more than 20 slugs or an unknown key fails validation.
- [ ] `from parrot.models.datasets import DatasetContextRequest, ExtraQuerySlug` works.
- [ ] `ruff check` clean on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py -q`

---

## Test Specification

Spec §4 Unit Tests, Module M2: `test_context_request_coerces_bare_slug`,
`test_context_request_rejects_invalid`, `test_context_request_clears_context`,
`test_extra_slug_dataset_name` (bodies in the blueprint above).

---

## Agent Instructions

1. Work in the feature worktree; TASK-5946 must be `done` in the per-spec index.
2. Verify the Codebase Contract (`CONTEXT_NAME_PATTERN` exists in `config.py`) before writing code.
3. Mark the task `in-progress`; implement from the blueprint; complete every `FILL IN`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
5. Commit only the listed files; close with `scripts/sdd/close_task.sh` from the worktree; fill in the Completion Note.

---

## Completion Note


- Task: TASK-5947
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: ad34d2c5d3a3305147325c3042aba194656ce814
- Closed at (UTC): 2026-12-03T18:22:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 193.4s · Tokens: n/a |
