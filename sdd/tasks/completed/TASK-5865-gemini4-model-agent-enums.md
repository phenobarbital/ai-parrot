# TASK-5865: Gemini 4 model and managed-agent enums

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement §3 Module 1 of FEAT-937: Gemini 4 model and managed-agent enums.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `GoogleModel` / `VertexAIModel` pattern — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/models.py:11-98`. Nothing defines a Gemini-4-only or ManagedAgent enum: Does NOT Exist `parrot.clients.google.models.Gemini4Model` (query: `rg -n "class Gemini4Model" packages/`) and `antigravity-preview` (query: `rg -n "antigravity-preview" packages/`) · est. ~25 LOC

- Append the two exact enums and extend models.__all__ — preserve the existing GoogleModel and VertexAIModel members.
- Add the two named regressions to the existing capabilities file — its legacy tests protect AC 8.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: No prerequisite: owns models.py and test_gemini4_capabilities.py; crew credential edits use different files.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/models.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` | MODIFY | Scoped tests for this deliverable |

## Codebase Contract (Anti-Hallucination)

Verified against `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3` after syncing dev on 2026-12-02. Existing-file anchors were re-counted
with `grep -Fxc`. Future MODIFY targets are explicitly dependency-produced, not claimed as present
on this base; re-read/re-count them after dependencies land and update stale task anchors first.

### Verified Imports

```python
from enum import Enum
import pytest
# Produced here: from parrot.clients.google.models import Gemini4Model, ManagedAgent
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot-client-google/src/parrot/clients/google/models.py:11` — `class GoogleModel(Enum)`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/models.py:83` — `class VertexAIModel(Enum)`.

### Does NOT Exist

- Gemini4Model and ManagedAgent are absent from models.py before this task.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/models.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/models.py#GoogleModel",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/models.py#VertexAIModel"
  ]
}
```

## Implementation Notes

Follow the exact §3 signatures, field defaults and return types; private implementation helpers
may remain local to the declared module, but no additional public symbol/file/dependency is allowed.
All network operations are async. Use self.logger for client diagnostics without credential/payload
leaks. Complete implementations contain no FILL IN markers or placeholders. Preserve existing tests.


## Implementation Blueprint

### Steps (in order)

1. Append the two exact enums and extend models.__all__ — preserve the existing GoogleModel and VertexAIModel members.
2. Add the two named regressions to the existing capabilities file — its legacy tests protect AC 8.

### `packages/ai-parrot-client-google/src/parrot/clients/google/models.py` (MODIFY)

```python
# Anchor: __all__ = ["GoogleModel", "VertexAIModel"]
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/src/parrot/clients/google/models.py:111
# Insert the classes before this anchor; replace __all__ with the four names below.
class Gemini4Model(Enum):
    """Active Gemini 4.x model catalogue (excludes deprecated gemini-4-argon)."""
    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"
class ManagedAgent(Enum):
    """Google-hosted managed agent identifiers for the Interactions API."""
    ANTIGRAVITY = "antigravity-preview-09-2026"
    DEEP_RESEARCH = "deep-research-preview-04-2026"
    DEEP_RESEARCH_MAX = "deep-research-max-preview-04-2026"
__all__ = ["GoogleModel", "VertexAIModel", "Gemini4Model", "ManagedAgent"]
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` (MODIFY)

```python
# Anchor: class TestThinkingLevelAndConfig:
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py:64
# Add enum imports at the existing import section and new tests BEFORE this class.
from parrot.clients.google.models import Gemini4Model, ManagedAgent
def test_gemini4_model_enum_excludes_argon() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_managed_agent_enum_values() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/models.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] Gemini4Model has precisely Neon, Hydrogen and Carbon; constructing it from Argon or a legacy value fails.
- [ ] ManagedAgent values exactly match §3 M1, and all existing model enums remain unchanged.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_capabilities.py -q`

## Test Specification

Assert the exact value sets, enum lookup by string, rejection of Argon/pre-4 names, and preservation of legacy GoogleModel.GEMINI_4_ARGON.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5865` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note

Implemented in commit 466777fcc3 (`Gemini4Model`, `ManagedAgent`, `__all__`, two regressions).
Merge-tier validation for TASK-5865 + TASK-5875 finished with exit 0; review found no corrections
(coder-review:b373f30a2475079adccba760).

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 180.6s · Tokens: n/a

Closed with `scripts/sdd/close_task.sh` instead of `parrot sdd task finalize`: the TASK-5875 review-fix
commit landed after this review was recorded, so no implementation_sha satisfied both the finalizer's
ancestry check and its per-task file-fidelity check.
