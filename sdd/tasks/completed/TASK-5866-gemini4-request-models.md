# TASK-5866: Gemini 4 media and managed-agent request models

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5865
**Assigned-to**: unassigned

## Context

Implement §3 Module 2 of FEAT-937: Gemini 4 media and managed-agent request models.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `HistoryMessage` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62`; `CompletionUsage` / `ToolCall` — verified: `packages/ai-parrot/src/parrot/models/basic.py:23,48`; `google-genai>=3.6.1` (`pyproject.toml:39`); stdlib `base64`, `mimetypes`. Nothing translates AI-Parrot inputs/tools/SSE events to Interactions API wire payloads: Does NOT Exist `parrot.clients.google.gemini4_io.build_interaction_input` (query: `rg -n "def build_interaction_input" packages/`) · est. ~220 LOC

- Create the four request models with the exact fields in §3 M2 — callers rely on those constructor shapes.
- Use Pydantic validators for one-of media source, data MIME, URI schemes and sandbox targets — reject invalid input before any SDK operation.
- Serialize enums to strings and omit None fields in both conversion methods — SDK calls receive JSON-serializable dictionaries.
- Validate ManagedAgentConfig.model directly against Gemini4Model until the next task adds the shared validator — do not import a future helper.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5865 supplies Gemini4Model and ManagedAgent in models.py.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` | CREATE | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` | CREATE | Scoped tests for this deliverable |

## Codebase Contract (Anti-Hallucination)

Verified against `4ce9b02b2ce4fc7b6d2501c7bb61971ff03ea9f3` after syncing dev on 2026-12-02. Existing-file anchors were re-counted
with `grep -Fxc`. Future MODIFY targets are explicitly dependency-produced, not claimed as present
on this base; re-read/re-count them after dependencies land and update stale task anchors first.

### Verified Imports

```python
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from enum import Enum
import asyncio
import base64
import contextlib
import json
import mimetypes
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import pytest
from pydantic import BaseModel, Field, model_validator
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from pydantic import BaseModel, Field, model_validator
from parrot.models.basic import CompletionUsage, ToolCall
from parrot.memory.render import HistoryMessage
from .models import Gemini4Model, ManagedAgent
# Same-module declarations/earlier-task exports: names are fixed by the §3 skeleton;
# verify dependency completion before importing them at implementation time.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Blueprint-specific imports

Exact spellings below are verified declarations in this task or prerequisite blueprints;
new feature symbols become importable only after their owning task lands.

```python
from parrot.clients.google.gemini4_io import MediaInput, EnvironmentSource, EnvironmentConfig, ManagedAgentConfig
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/memory/render.py:55` — `class HistoryMessage()`.
- `packages/ai-parrot/src/parrot/models/basic.py:48` — `class CompletionUsage(BaseModel)`.
- `packages/ai-parrot/src/parrot/models/basic.py:23` — `class ToolCall(BaseModel)`.

### Does NOT Exist

- gemini4_io.py and its tests do not exist on base; Gemini4Model and ManagedAgent are supplied by TASK-5865.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall"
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

1. Create the four request models with the exact fields in §3 M2 — callers rely on those constructor shapes.
2. Use Pydantic validators for one-of media source, data MIME, URI schemes and sandbox targets — reject invalid input before any SDK operation.
3. Serialize enums to strings and omit None fields in both conversion methods — SDK calls receive JSON-serializable dictionaries.
4. Validate ManagedAgentConfig.model directly against Gemini4Model until the next task adds the shared validator — do not import a future helper.

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` (CREATE)

```python
"""Typed Gemini 4 Interactions wire conversion helpers."""
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple, Union
from pydantic import BaseModel, Field, model_validator
from parrot.models.basic import CompletionUsage, ToolCall
from parrot.memory.render import HistoryMessage
from .models import Gemini4Model, ManagedAgent
class MediaInput(BaseModel):
    """Typed multimodal attachment for Gemini 4 Interactions API."""
    path: Optional[Path] = None
    data: Optional[bytes] = None
    uri: Optional[str] = None
    mime_type: Optional[str] = None
    resolution: Optional[Literal["low", "medium", "high", "ultra_high"]] = None
    @model_validator(mode="after")
    def _validate_source(self) -> "MediaInput":
        """Reject conflicting sources, invalid URI schemes and inline bytes without MIME."""
        # FILL IN: exactly-one source and MIME/scheme checks from AC 4; return self.
class EnvironmentSource(BaseModel):
    """Inline file mounted into a remote sandbox environment."""
    type: Literal["inline"] = "inline"
    target: str
    content: str
    @model_validator(mode="after")
    def _validate_target(self) -> "EnvironmentSource":
        """Reject an empty sandbox target or parent-traversal path components."""
        # FILL IN: target validation from AC 5; return self.
class EnvironmentConfig(BaseModel):
    """Remote sandbox environment specification for Interactions API."""
    type: Literal["remote"] = "remote"
    environment_id: Optional[str] = None
    mode: Optional[Literal["on_demand", "self_hosted"]] = None
    sources: List[EnvironmentSource] = Field(default_factory=list)
    env: Optional[Dict[str, str]] = None
    network: Optional[Dict[str, Any]] = None
    system_instruction: Optional[str] = None
    def to_wire_dict(self) -> Dict[str, Any]:
        """Serialize non-None fields to an Interactions API Environment dict."""
        # FILL IN: implement per task steps and AC 4, AC 5.
class ManagedAgentConfig(BaseModel):
    """Managed agent invocation settings (Antigravity / Deep Research / dynamic)."""
    agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
    agent_type: Literal["antigravity", "deep-research", "dynamic"] = "antigravity"
    model: Optional[Union[str, Gemini4Model]] = None
    max_total_tokens: Optional[int] = None
    thinking_summaries: Optional[Literal["auto", "none"]] = None
    def to_agent_config_dict(self) -> Dict[str, Any]:
        """Validate optional ``model`` against ``Gemini4Model`` and return ``agent_config`` dict."""
        # FILL IN: implement per task steps and AC 4, AC 5.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` (CREATE)

```python
"""FEAT-937 native Gemini 4 regression tests."""
import pytest
from parrot.clients.google.gemini4_io import MediaInput, EnvironmentSource, EnvironmentConfig, ManagedAgentConfig
def test_media_input_validation() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_environment_config_validation() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_managed_agent_config_validation() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] MediaInput accepts exactly one of path/data/uri, requires a MIME for data, and accepts only the URI schemes in §3.
- [ ] EnvironmentSource rejects empty targets and traversal; EnvironmentConfig.to_wire_dict omits None and preserves sources.
- [ ] ManagedAgentConfig.to_agent_config_dict emits type/model/max_total_tokens/thinking_summaries and rejects inactive model names.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py -q`

## Test Specification

Cover empty and conflicting media sources, missing data MIME, every allowed URI scheme, invalid scheme, empty/traversing targets, nested sources, enum/string model serialization, and optional fields.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5866` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note


- Task: TASK-5866
- Feature: gemini4-carbon-compat
- Implementation SHA: 6f33fe36d325d081fe7f9af9e559543122011cec
- Closed at (UTC): 2026-12-02T16:44:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 253.1s · Tokens: n/a |
