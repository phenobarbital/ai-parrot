# TASK-5876: Export GeminiClient and register its provider entry point

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5874, TASK-5875
**Assigned-to**: unassigned

## Context

Implement §3 Module 4 of FEAT-937: Export GeminiClient and register its provider entry point.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R6 · reuses `parrot.clients.google.__all__` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:8-16`; `parrot.clients` entry points — verified: `packages/ai-parrot-client-google/pyproject.toml:47-50`; `GOOGLE_PROVIDER_KEYS` — verified: `packages/ai-parrot/src/parrot/bots/flows/crew/credentials.py:24` · est. ~20 LOC

- Export exactly the eight declared public names and retain GoogleClient = GoogleGenAIClient — preserve existing imports and compatibility.
- Add gemini entry point without changing dependencies or locks — provider_keys must resolve to the exact class.
- Extend entry-point tests and factory integration using the project manifest plus installed metadata in an isolated environment — a mocked invented entry point would hide packaging defects.
- Drive factory-created GeminiClient with mocked async interactions and real HistoryMessage/ToolManager for ask/stream — verify the public integration, not just imports.
- Refresh dist-info only in an isolated disposable test environment if needed; never reinstall the shared main-checkout venv from a worktree — entry-point registration mutates shared metadata otherwise.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5874 completes GeminiClient and its inherited dependency chain supplies all IO/enums; TASK-5875 supplies the gemini credential mapping consumed by factory/crew integration. Exclusive: edits pyproject.toml entry points and may refresh installed distribution metadata.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/pyproject.toml` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_entry_points.py` | MODIFY | Scoped tests for this deliverable |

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
from importlib.metadata import entry_points
import importlib
import tomllib
from parrot.clients.factory import LLMFactory
from parrot.memory.render import HistoryMessage
from parrot.tools.manager import ToolManager
from .gemini4 import GeminiClient
from .gemini4_io import EnvironmentConfig, EnvironmentSource, InteractionHandle, ManagedAgentConfig, MediaInput
from .models import Gemini4Model, ManagedAgent
from parrot.clients.google import GoogleClient, GoogleGenAIClient
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Blueprint-specific imports

Exact spellings below are verified declarations in this task or prerequisite blueprints;
new feature symbols become importable only after their owning task lands.

```python
from parrot.clients.google import GeminiClient, Gemini4Model, GoogleClient, GoogleGenAIClient
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/clients/factory.py:163` — `class LLMFactory()`.
- `packages/ai-parrot/src/parrot/clients/factory.py:257` — `def LLMFactory.create(llm: str, model_args: Optional[Dict[str, Any]]=None, tool_manager: Optional[Any]=None, **kwargs) -> AbstractClient`.
- `packages/ai-parrot/src/parrot/clients/factory.py:224` — `def LLMFactory.list_models(provider: str) -> Dict[str, list]`.
- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110` — `class GoogleGenAIClient(AbstractClient, GoogleGeneration, GoogleAnalysis)`.
- `packages/ai-parrot/src/parrot/memory/render.py:55` — `class HistoryMessage()`.
- `packages/ai-parrot/src/parrot/tools/manager.py:302` — `class ToolManager(MCPToolManagerMixin)`.

### Does NOT Exist

- The gemini entry point and new package exports do not exist on base; dependency tasks provide the imported classes before export.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/pyproject.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_entry_points.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory",
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory.create",
    "sym:packages/ai-parrot/src/parrot/clients/factory.py#LLMFactory.list_models",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient",
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager"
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

1. Export exactly the eight declared public names and retain GoogleClient = GoogleGenAIClient — preserve existing imports and compatibility.
2. Add gemini entry point without changing dependencies or locks — provider_keys must resolve to the exact class.
3. Extend entry-point tests and factory integration using the project manifest plus installed metadata in an isolated environment — a mocked invented entry point would hide packaging defects.
4. Drive factory-created GeminiClient with mocked async interactions and real HistoryMessage/ToolManager for ask/stream — verify the public integration, not just imports.
5. Refresh dist-info only in an isolated disposable test environment if needed; never reinstall the shared main-checkout venv from a worktree — entry-point registration mutates shared metadata otherwise.

### `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` (MODIFY)

```python
# Anchor: GoogleClient = GoogleGenAIClient
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:6
# Add these imports above the preserved alias.
from .gemini4 import GeminiClient
from .gemini4_io import EnvironmentConfig, EnvironmentSource, InteractionHandle, ManagedAgentConfig, MediaInput
from .models import Gemini4Model, ManagedAgent
# Anchor:     "GEMINI_OPENAI_BASE_URL",
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py:15
# Append GeminiClient, Gemini4Model, ManagedAgent, MediaInput, EnvironmentSource,
# EnvironmentConfig, ManagedAgentConfig and InteractionHandle to __all__.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/pyproject.toml` (MODIFY)

```toml
# Anchor: google-compat = "parrot.clients.google:GeminiOpenAICompatClient"
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/pyproject.toml:50
# AFTER: append in the same parrot.clients entry-point table.
gemini = "parrot.clients.google:GeminiClient"
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_entry_points.py` (MODIFY)

```python
# Anchor: def test_entry_points_cover_provider_keys():
# occurrences: 1; verified grep -Fxc at packages/ai-parrot-client-google/tests/unit/test_entry_points.py:10
# Preserve the invariant; add source-manifest and factory coverage below it.
import pytest
from parrot.clients.factory import LLMFactory
from parrot.clients.google import GeminiClient, Gemini4Model, GoogleClient, GoogleGenAIClient
def test_entry_points_and_crew_credentials_include_gemini() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
@pytest.mark.asyncio
async def test_gemini_client_bot_and_factory_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/__init__.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/pyproject.toml` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_entry_points.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] Package exports match §2/§3; GoogleClient is still GoogleGenAIClient.
- [ ] LLMFactory.create("gemini:gemini-4-carbon") returns GeminiClient, list_models("gemini") lists only the three active values, and provider_keys resolves to that exact class.
- [ ] Entry-point and crew integration tests pass with current metadata; no dependency or legacy provider changes.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_entry_points.py -q`

## Test Specification

Check source TOML entry point, installed discovery/class identity, exact factory model catalogue, preserved alias, credential recognition, and mocked factory ask/stream with a real tool and rendered history. Do not weaken existing entry-point coverage or skip gemini when metadata is stale.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5876` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note

Closed by the orchestrator with `close_task.sh`, not `parrot sdd task finalize`: finalize's fidelity check
rejects the recorded integration fix because it touches a file outside this task's list.

- Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 13569.7s · Tokens: n/a
- Task commit: 4cbaa1f3a3 (merge 52791e05a6). Merge-tier validation: 25 + 69 passed.
- Integration fix d77cf3a95071: added `gemini` to `PROVIDER_TO_GEN_AI_SYSTEM`
  (`packages/ai-parrot/src/parrot/observability/attributes.py`). The new export made
  `test_every_shipped_client_name_is_mapped` fail; the task's file list omitted this file (contract gap, not a
  model defect, so no model feedback recorded). Review: coder-review:66f2c3febed38c0021c09fef.
- Remaining failure outside this feature's changes: `test_folder_convention.py::test_client_class_attrs[google]`
  (`GeminiOpenAICompatClient` has no `provider_keys`; `openai_compat.py` is unchanged against `dev`).
- The shared venv's installed metadata predates the new entry point; `LLMFactory` discovers `gemini` outside the
  isolated-metadata tests only after a main-checkout operator reinstalls `ai-parrot-client-google`.
