# TASK-5874: GeminiClient asynchronous sandbox environment helpers

**Feature**: FEAT-937 — Gemini 4 Native Client (GeminiClient)
**Spec**: `sdd/specs/gemini4-carbon-compat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5873
**Assigned-to**: unassigned

## Context

Implement §3 Module 3 of FEAT-937: GeminiClient asynchronous sandbox environment helpers.
This is one bounded slice of the approved feature. The complete feature remains gated by spec AC 1–AC 9.

## Scope

**Ladder**: R7 · reuses `GoogleGenAIClient` (`get_client`, `_ensure_client`, `close`, `_execute_tool`, `_prepare_tool_json_schema`, `_register_sanitized_name`, `OutputScrubber`, `GenerationBudget`) — verified: `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:110,851,886,1029,1105,1214,2370`; `AbstractClient` (`bind_request_tools`, `reset_request_tools`, `_current_request_tools`, `_get_structured_config`, `_parse_structured_output`, `_resolve_max_tokens`, `_resolve_invoke_model`, `_resolve_invoke_max_tokens`) — verified: `packages/ai-parrot/src/parrot/clients/base.py:1785,1790,1817,1974,2205,2266,2359,2768`; `google-genai>=3.6.1` (`pyproject.toml:39`). No Gemini-4-only Interactions/Managed-Agent client exists: Does NOT Exist `parrot.clients.google.GeminiClient` (query: `rg -n "class GeminiClient" packages/`), `run_managed_agent` (query: `rg -n "def run_managed_agent" packages/`), `aio.environments` (query: `rg -n "aio\.environments" packages/`) · est. ~340 LOC

- Resolve the loop-local SDK lazily inside each wrapper and await aio.environments/files methods — no constructor or ordinary ask access to experimental environments.
- Validate nonempty environment IDs and remote paths, reject parent-traversal path components before upload/download — remote filesystem access is a trust boundary.
- Convert EnvironmentConfig via to_wire_dict and pass upload path/file/environment_id/mime_type/overwrite as verified public keyword arguments — do not invent SDK wrapper signatures.
- Read local upload bytes off the event loop before SDK upload when necessary; preserve bytes and MIME — async network methods do not guarantee synchronous file preparation is harmless.
- Normalize environment and file response objects to plain dict/list values while returning downloaded bytes unchanged — callers must not depend on private SDK response classes.

**NOT in scope**: Changes to legacy GoogleGenAIClient or AbstractClient, legacy model migrations,
new dependencies, new public APIs beyond the spec skeletons, or files outside this task table.
Module LOC estimates above are for the whole module, not an allowance per slice.

**Parallelism**: TASK-5873 modifies gemini4.py and test_gemini4_client.py; serialize the final client-method additions after managed agents.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` | MODIFY | Scoped implementation for this deliverable |
| `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` | MODIFY | Scoped tests for this deliverable |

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
import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Literal, Optional, Sequence, Union
from google.genai import errors as genai_errors
from parrot.memory.render import HistoryMessage
from parrot.models import AIMessage, StructuredOutputConfig, CompletionUsage, ToolCall
from parrot.models.responses import InvokeResult
from parrot.exceptions import InvokeError
from parrot.core.exceptions import HumanInteractionInterrupt
from .client import GoogleGenAIClient
from .models import Gemini4Model, ManagedAgent
from .gemini4_io import EnvironmentConfig, InteractionHandle, ManagedAgentConfig, MediaInput
from . import gemini4_io
# Same-module declarations/earlier-task exports: names are fixed by the §3 skeleton;
# verify dependency completion before importing them at implementation time.
```

Standard-library imports are runtime-provided. pytest is declared in root pyproject.toml,
Pydantic v2 in packages/ai-parrot/pyproject.toml, and google-genai>=3.6.1 in the Google package
manifest. SDK 3.6.1 was inspected locally. Imports of symbols created by this feature are
prospective contracts from the named prerequisite tasks; they are not existing base symbols.

### Existing Signatures to Use

- `packages/ai-parrot-client-google/src/parrot/clients/google/client.py:886` — `async def GoogleGenAIClient.get_client(self, model: str=None, **kwargs) -> genai.Client`.

### Async SDK surface (locally inspected google-genai 3.6.1)

- `await sdk.aio.interactions.create(*, automatic_continuation=None, timeout=None, **body)` returns Interaction or AsyncStream.
- `await sdk.aio.interactions.get(id, *, include_input=None, stream=False, timeout=None)`; `cancel(id)` and `delete(id)` are async.
- `await sdk.aio.environments.create(**kwargs)` and `delete(**kwargs)` are async public wrappers.
- `await sdk.aio.environments.files.upload(*, path, file, environment_id=None, mime_type=None, overwrite=None)`.
- `await sdk.aio.environments.files.download(*, path, environment_id=None)` returns bytes; `files.list(**kwargs)` is async.
- `genai_errors.ContinuationInterruptedError(message, *, partial_interaction=None, continuation_token=None, interaction_id=None, continuation_ids=None)` preserves partial state.
- Pass public wire dictionaries; never import private `_gaos` or the SDK's internal HTTP implementation.

### Does NOT Exist

- No aio.environments wrappers exist in the legacy client; agent registry, triggers and webhooks are explicitly deferred.
- No changes to `parrot/` at repository root: source belongs under `packages/<dist>/src/`.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient.get_client"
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

1. Resolve the loop-local SDK lazily inside each wrapper and await aio.environments/files methods — no constructor or ordinary ask access to experimental environments.
2. Validate nonempty environment IDs and remote paths, reject parent-traversal path components before upload/download — remote filesystem access is a trust boundary.
3. Convert EnvironmentConfig via to_wire_dict and pass upload path/file/environment_id/mime_type/overwrite as verified public keyword arguments — do not invent SDK wrapper signatures.
4. Read local upload bytes off the event loop before SDK upload when necessary; preserve bytes and MIME — async network methods do not guarantee synchronous file preparation is harmless.
5. Normalize environment and file response objects to plain dict/list values while returning downloaded bytes unchanged — callers must not depend on private SDK response classes.

### `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` (MODIFY)

```python
# Planned anchor after TASK-5869: class GeminiClient(GoogleGenAIClient):
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Insert the five environment methods inside GeminiClient.
    async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]:
        """Provision a remote sandbox environment via ``client.aio.environments.create``."""
        # FILL IN: implement per task steps and AC 5.
    async def upload_environment_file(
        self,
        environment_id: str,
        remote_path: str,
        file: Union[str, Path, bytes],
        *,
        mime_type: Optional[str] = None,
        overwrite: bool = True
    ) -> Dict[str, Any]:
        """Upload a file into a remote sandbox via ``client.aio.environments.files.upload``."""
        # FILL IN: implement per task steps and AC 5.
    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes:
        """Download a file from a remote sandbox via ``client.aio.environments.files.download``."""
        # FILL IN: implement per task steps and AC 5.
    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:
        """List files in a remote sandbox via ``client.aio.environments.files.list``."""
        # FILL IN: implement per task steps and AC 5.
    async def delete_environment(self, environment_id: str) -> None:
        """Delete a remote sandbox via ``client.aio.environments.delete``."""
        # FILL IN: implement per task steps and AC 5.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` (MODIFY)

```python
# Planned anchor after TASK-5869: async def test_gemini_client_ask_multiturn_tools_and_structured(monkeypatch: pytest.MonkeyPatch) -> None:
# occurrences: expected 1 AFTER dependency; currently file absent on base.
# Re-read and grep -Fxc after dependency lands; refresh this anchor before editing.
# Append remote-environment validation and wrapper regressions.
@pytest.mark.asyncio
async def test_gemini_client_environment_file_helpers_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the task acceptance criteria with deterministic local fixtures."""
    # FILL IN: assertions and fixtures from Test Specification; no live provider calls.
```

**Why**: This block fixes the spec-declared shape and edit boundary. Complete only the task
behavior described above; preserve predecessor implementations and unrelated existing code.

### FILL IN checklist

- [ ] `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] `packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py` — complete the scoped behavior and assertions, bounded by the acceptance criteria below.
- [ ] Reverify dependency-produced symbols/anchors before edits; keep all §3 signature defaults unchanged.
- [ ] Remove all blueprint gaps from final code and run the task validation commands.

## Acceptance Criteria

- [ ] All five exact §3 wrappers are async and return their annotated dict/list/bytes/None values.
- [ ] Invalid environment IDs/traversal are rejected before SDK access; local uploads do not block the event loop.
- [ ] SDK environment access remains lazy and agent/client behavior remains unchanged.
- [ ] Task-specific validation passes; Python changes pass black (120 columns) and ruff check.
- [ ] Only declared files change; no unfinished placeholders or regressions to existing APIs (AC 8, AC 9).

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_gemini4_client.py -q`

## Test Specification

Mock and assert every public async SDK call. Exercise bytes/path uploads, overwrite/MIME forwarding, empty IDs, ../ and nested traversal paths, bytes download, list normalization, deletion, and absence of environment access during init/ask.

Run inside the feature worktree with the shared environment activated and
`PYTHONPATH=packages/ai-parrot-client-google/src:packages/ai-parrot/src` so imports select this branch.
Save logs in `artifacts/logs/FEAT-937/` as repository rules require. Never run uv sync in a worktree.
The feature-wide cached contract is separate from this task's own validation commands.

## Agent Instructions

1. Use `$sdd-start TASK-5874` to provision/use the implementation worktree; never implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/gemini4-carbon-compat.json`.
3. Verify imports/signatures/anchors, update the task contract if dependencies changed them, then implement only the declared files.
4. Run this task's validation commands and formatting/lint checks. Stage only scoped files and commit.
5. Finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD;
   inspect and commit the resulting SDD state. Do not manually move the task or write its Completion Note.

### Redaction and stream contract (added after TASK-5871 review)

- Redaction is opt-in: use `self._maybe_scrub(value, tool_name=...)`, never `self._scrubber.scrub` directly (spec: only when `enable_redaction` is True).
- The SDK stream is an `AsyncStream` with `close()` and no `aclose()`: close it with `async with self._closing_stream(stream)`.
- Shape test fakes after the installed SDK classes; read the class before relying on a method.

## Completion Note


- Task: TASK-5874
- Feature: gemini4-carbon-compat
- Implementation SHA: c283e4b327a886a4e9514f3828a718e84b78bc39
- Closed at (UTC): 2026-12-02T18:29:01+00:00
- Fix commits: c283e4b327a886a4e9514f3828a718e84b78bc39

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 491.7s · Tokens: n/a · Feedback: coder-feedback:1708e1ba0b06369d74c7765f (fixed in c283e4b327a8, 28 tests passed) |
