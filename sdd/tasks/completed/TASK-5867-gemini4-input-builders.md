# TASK-5867: Gemini 4 input, generation config and tool builders

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-5866
**Assigned-to**: unassigned

## Context

Implement §3 Module 2 of FEAT-937: Gemini 4 input, generation config and tool builders.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `HistoryMessage` — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:62`; `CompletionUsage` / `ToolCall` — verified: `packages/ai-parrot/src/parrot/models/basic.py:23,48`; `google-genai>=3.6.1` (`pyproject.toml:39`); stdlib `base64`, `mimetypes`. Nothing translates AI-Parrot inputs/tools/SSE events to Interactions API wire payloads: Does NOT Exist `parrot.clients.google.gemini4_io.build_interaction_input` (query: `rg -n "def build_interaction_input" packages/`) · est. ~220 LOC

- Normalize enum/string model IDs and thinking levels before building payloads — Carbon must reject xhigh and all models reject minimal.
- Encode history as user_input/model_output before the current turn, preserving the caller-owned sequence — clients are memory-less.
- Classify local/inline/URI media into image/audio/video/document blocks, validate existence and MIME, preserve resolution, and base64-encode bytes — no lossy text extraction.
- Use explicit MIME mappings for PDF, CSV, doc/docx/dotx, xls/xlsx, ppt/pptx and odt/ods/odp — host MIME databases vary.
- Build function declarations with provided sanitize_name/prepare_schema callbacks plus native built-ins — do not use generate_content tool objects or private SDK imports.
- Keep the declared synchronous builder; async client callers must offload local file reads — AC 2 forbids blocking the event loop.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5866 creates MediaInput/EnvironmentConfig/ManagedAgentConfig and both gemini4_io.py and test_gemini4_io.py; serialize their writers.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` | MODIFY | Scoped tests for this deliverable |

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
from parrot.tools.manager import ToolDefinition
from parrot.tools.abstract import AbstractTool
# Same-module declarations/earlier-task exports: names are fixed by the §3 skeleton;
# verify dependency completion before importing them at implementation time.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/memory/render.py:55` — `class HistoryMessage()`.
- `packages/ai-parrot/src/parrot/models/basic.py:48` — `class CompletionUsage(BaseModel)`.
- `packages/ai-parrot/src/parrot/models/basic.py:23` — `class ToolCall(BaseModel)`.
- `packages/ai-parrot/src/parrot/tools/manager.py:44` — `class ToolDefinition()`.
- `packages/ai-parrot/src/parrot/tools/abstract.py:418` — `class AbstractTool(EventEmitterMixin, ABC)`.

### Does NOT Exist

- No pre-existing Interactions builder exists in GoogleGenAIClient; private google.genai._interactions.types is not a public API.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/render.py#HistoryMessage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#CompletionUsage",
    "sym:packages/ai-parrot/src/parrot/models/basic.py#ToolCall",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolDefinition",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool"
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

1. Normalize enum/string model IDs and thinking levels before building payloads — Carbon must reject xhigh and all models reject minimal.
2. Encode history as user_input/model_output before the current turn, preserving the caller-owned sequence — clients are memory-less.
3. Classify local/inline/URI media into image/audio/video/document blocks, validate existence and MIME, preserve resolution, and base64-encode bytes — no lossy text extraction.
4. Use explicit MIME mappings for PDF, CSV, doc/docx/dotx, xls/xlsx, ppt/pptx and odt/ods/odp — host MIME databases vary.
5. Build function declarations with provided sanitize_name/prepare_schema callbacks plus native built-ins — do not use generate_content tool objects or private SDK imports.
6. Keep the declared synchronous builder; async client callers must offload local file reads — AC 2 forbids blocking the event loop.

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` (MODIFY)

```python
# Planned anchor after TASK-5866: class MediaInput(BaseModel):
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Preserve request models; add these module-level declarations and helpers.
import base64
import mimetypes
GEMINI4_THINKING_LEVELS: Dict[str, Tuple[str, ...]] = {
    "gemini-4-neon": ("low", "medium", "high", "xhigh"),
    "gemini-4-hydrogen": ("low", "medium", "high", "xhigh"),
    "gemini-4-carbon": ("low", "medium", "high"),
}
SUPPORTED_DOCUMENT_MIME_TYPES: frozenset[str]
# FILL IN: assign the exact §2/§3 document MIME allowlist before any builder runs.
def validate_gemini4_model(model: Union[str, Gemini4Model, None], *, default: str) -> str:
    """Normalize and validate that ``model`` is an active ``Gemini4Model`` value."""
    # FILL IN: implement per task steps and AC 1, AC 2, AC 4.
def build_generation_config(
    *,
    model: str,
    thinking_level: Optional[Union[str, Any]] = None,
    thinking_summaries: Optional[Literal["auto", "none"]] = None,
    max_tokens: Optional[int] = None,
    top_p: Optional[float] = None,
    stop_sequences: Optional[Sequence[str]] = None,
    seed: Optional[int] = None
) -> Optional[Dict[str, Any]]:
    """Build an Interactions API ``generation_config`` dict for a Gemini 4 model."""
    # FILL IN: implement per task steps and AC 1, AC 2, AC 4.
def build_interaction_input(
    prompt: str,
    *,
    history: Optional[Sequence[HistoryMessage]] = None,
    files: Optional[Sequence[Union[str, Path]]] = None,
    media: Optional[Sequence[MediaInput]] = None
) -> Union[str, List[Dict[str, Any]]]:
    """Build ``InteractionsInputParam`` from prompt, history, local files, and media items."""
    # FILL IN: implement per task steps and AC 1, AC 2, AC 4.
def build_interaction_tools(
    tool_sources: Sequence[Any],
    *,
    sanitize_name: Callable[[str], str],
    prepare_schema: Callable[[Dict[str, Any]], Dict[str, Any]],
    google_search: bool = False,
    code_execution: bool = False,
    url_context: bool = False,
    file_search_store_names: Optional[Sequence[str]] = None,
    mcp_servers: Optional[Sequence[Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    """Convert AI-Parrot tools and native Gemini 4 built-in tools to Interactions tool dicts."""
    # FILL IN: implement per task steps and AC 1, AC 2, AC 4.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py` (MODIFY)

```python
# Planned anchor after TASK-5866: def test_media_input_validation() -> None:
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Append tests; import helpers from parrot.clients.google.gemini4_io.
def test_validate_gemini4_model_rejects_argon_and_legacy() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_build_generation_config_thinking_levels() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_build_interaction_input_multimodal_and_office() -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
def test_build_interaction_tools_and_builtins() -> None:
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

- [ ] All four helpers keep exact §3 M2 signatures; config never emits temperature or thinking_budget and is None when empty.
- [ ] Missing files and unsupported MIME types fail; URI and per-item resolution survive conversion.
- [ ] ToolDefinition, AbstractTool and configured built-ins produce native Interactions dictionaries; JSON Schema 2020-12 semantics survive.
- [ ] Existing request-model tests remain green.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_io.py -q`

## Test Specification

Use tmp_path and tiny representative bytes for each supported extension, explicit MIME overrides, URI-only inputs, missing paths, unsupported MIME, history ordering, enum thinking levels and all five built-ins. Assert helpers do not mutate history/tool schemas.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5867` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

## Completion Note


- Task: TASK-5867
- Feature: gemini4-carbon-compat
- Implementation SHA: 84a0ba28ce0214525cb0c0348f362e703cb4dcc6
- Closed at (UTC): 2026-12-02T16:54:22+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 445.5s · Tokens: n/a |
