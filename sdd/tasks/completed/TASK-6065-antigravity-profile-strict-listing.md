# TASK-6065: GoogleAntigravityDispatchProfile and strict environment listing

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6, first part (G1, G7, AC-12, AC-18). The API seat needs its own dispatch profile, and the
`remote_sync` bridge needs a listing that **fails** instead of silently returning a truncated list when the page
cap is hit (an incomplete manifest is a failed attempt). Both are independent of the probe verdict, so they land
first; the dispatcher itself is TASK-6066.

---

## Scope

**Ladder**: R7 (M6 part 1) · reuses `LLMCodeDispatchProfile` (`models/llm.py:10`), `list_environment_files` (`gemini4_agents.py:404`) · est. 30 LOC

- Create `models/google_antigravity.py` with `GoogleAntigravityDispatchProfile` exactly as the skeleton.
- Add the keyword-only `strict: bool = False` to `Gemini4AgentsMixin.list_environment_files`: with `strict=True`,
  reaching `_MAX_FILE_PAGES` raises `RuntimeError`; the default keeps today's log-and-return behaviour.
- Create `test_google_antigravity_dispatcher.py` with the profile and strict-listing tests.

**NOT in scope**: the dispatcher class (TASK-6066); exporting the profile from `models/__init__.py` (TASK-6068).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py` | CREATE | Dispatch profile |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` | MODIFY | `strict` keyword |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | CREATE | Profile + strict listing tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.models.llm import LLMCodeDispatchProfile   # models/llm.py:10
```

### Existing Signatures to Use
```python
# models/llm.py
class LLMCodeDispatchProfile(BaseModel):                               # :10
    subagent: Literal["sdd-worker", "sdd-coder"] = "sdd-worker"
    llm: str = "nvidia:minimaxai/minimax-m3"
    timeout_seconds: int = Field(default=1800, ge=60, le=7200)
    max_turns: int = Field(default=40, ge=1, le=100)
    max_tokens: int; temperature: float; command_timeout_seconds: int; ...

# packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py
_MAX_FILE_PAGES = 1000                                                 # :16
async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:   # :404
    # loops `for _ in range(_MAX_FILE_PAGES)`, returns when no next_page_token (or a repeated one);
    # after the loop: self.logger.warning("Gemini environment file listing stopped after %d pages.", ...); return files  (:423-424)

# packages/ai-parrot-client-google/tests/unit/test_gemini4_review_fixes.py:313-325 — how to fake the SDK:
#   client = _client(...); sdk = client.get_client.return_value
#   sdk.aio.environments.files.list = AsyncMock(side_effect=[{"files": [...], "next_page_token": "p2"}, ...])
```

### Does NOT Exist
- ~~`list_environment_files(..., strict=...)`~~ — added here
- ~~`GoogleAntigravityDispatchProfile`~~ — created here
- ~~`ManagedAgentConfig.thinking_level`~~ — none; the level goes through the `GeminiClient` constructor (TASK-6066)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py", "action": "CREATE"},
    {"path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/models/llm.py#LLMCodeDispatchProfile",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py#Gemini4AgentsMixin.list_environment_files"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `bridge_mode` default is `remote_sync` (owner decision); TASK-6067 flips it only on a `supported` C1 verdict.
- `thinking_level` stays a free `Optional[str]`: the per-model check happens in `GeminiClient` (AC-18).
- The `strict` change must not alter the default path — existing client-google tests keep passing.

---

## Implementation Blueprint

### Steps (in order)
1. Write the profile module — *why*: TASK-6066 and TASK-6068 import it by this exact path.
2. Add `strict` to the listing — *why*: AC-12 "incomplete listing blocks all local application".
3. Write the tests.

### `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py` (CREATE)
```python
"""Dispatch profile for the antigravity-preview-09-2026 managed-agent seat (FEAT-966 M6)."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import Field

from parrot.flows.dev_loop.models.llm import LLMCodeDispatchProfile


class GoogleAntigravityDispatchProfile(LLMCodeDispatchProfile):
    """Profile for the antigravity-preview-09-2026 managed-agent seat."""

    llm: str = "google_antigravity:gemini-4-carbon"
    bridge_mode: Literal["remote_sync", "local_tools"] = "remote_sync"
    thinking_level: Optional[str] = None  # roster effort; validated per model by GeminiClient
    max_remote_files: int = Field(default=2000, ge=1, le=20000)
    max_remote_bytes: int = Field(default=20_000_000, ge=1)
```

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:' gemini4_agents.py)
# REPLACE the signature line (verified: gemini4_agents.py:404) with
    async def list_environment_files(self, environment_id: str, *, strict: bool = False) -> List[Dict[str, Any]]:
        """List every file in a remote sandbox, following ``client.aio.environments.files.list`` pages.

        Args:
            environment_id: The sandbox id.
            strict: Raise ``RuntimeError`` when the page cap is reached instead of returning a truncated list.
        """

# REPLACE the two lines after the loop (verified: gemini4_agents.py:423-424)
        if strict:
            raise RuntimeError(f"Gemini environment file listing exceeded {_MAX_FILE_PAGES} pages; listing incomplete")
        self.logger.warning("Gemini environment file listing stopped after %d pages.", _MAX_FILE_PAGES)
        return files
```

### `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` (CREATE)
```python
"""FEAT-966 M6/M7: the google_antigravity seat (extended by TASK-6066 and TASK-6067)."""

from __future__ import annotations

import pytest

from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile


def test_profile_defaults() -> None:
    profile = GoogleAntigravityDispatchProfile()
    assert profile.bridge_mode == "remote_sync" and profile.thinking_level is None
    assert profile.llm == "google_antigravity:gemini-4-carbon"


async def test_list_environment_files_strict(monkeypatch) -> None:
    """Page cap reached -> raises with strict=True, returns with the default."""
    pytest.importorskip("parrot.clients.google")
    # FILL IN: build the client as packages/ai-parrot-client-google/tests/unit/test_gemini4_review_fixes.py does
    #   (copy its `_client` helper — do not import a test module); patch
    #   parrot.clients.google.gemini4_agents._MAX_FILE_PAGES to 2; files.list always returns a new next_page_token;
    #   strict=True -> RuntimeError; default -> returns the collected list
```

### FILL IN checklist
- [ ] `test_list_environment_files_strict` — bounded by the default-unchanged rule

---

## Acceptance Criteria

- [ ] Profile fields and defaults match spec §2 Data Models
- [ ] `strict=True` raises at the page cap; the default behaviour is unchanged (no breaking change)
- [ ] Existing client-google listing tests pass; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`
- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_review_fixes.py -q`

---

## Test Specification

`test_profile_defaults`, `test_list_environment_files_strict` (spec §4 M6 row).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Verify the Codebase Contract before writing code.
3. Implement from the blueprint, complete every `# FILL IN:`.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`;
   commit only the listed files.
5. Close with `parrot sdd task close TASK-6065 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6065
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: 2f42bfecdbf382873967a04a6ff9bb85a9e94864
- Closed at (UTC): 2026-12-04T21:11:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 211.3s · Tokens: n/a |

Post-close code review fix c28bd580d6: strict listing also raises on a repeated page token or a missing file list (coder-feedback:dfb5a326f23b2a9741dafc26).
