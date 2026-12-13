# TASK-6066: GoogleAntigravityDispatcher with the remote_sync bridge

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6057, TASK-6063, TASK-6064, TASK-6065
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 6 (G1, G7, AC-3, AC-8, AC-12, AC-18). The API seat: `antigravity-preview-09-2026` runs in a remote
sandbox; the dispatcher uploads a baseline, runs the agent, lists the **complete** remote tree, validates the diff
with TASK-6064's gate **before** any download is selected, writes only declared CREATE/MODIFY results under `cwd`,
and always deletes the environment. The engine's existing commit/fidelity/lint/task-tier validation then gates the
merge as for any sandboxed seat. **Read the operator's verdict first** (`sdd/state/FEAT-966/probe-verdict.json`,
TASK-6063): `c2_listing_scope` and `c2_hash_source` decide how the remote manifest is built.

---

## Scope

**Ladder**: R7 (M6 part 2) · reuses `LLMCodeDispatcher.dispatch` / `_emit_attempt_telemetry` / `_create_client` (`llm.py:167,744,1065`), environment helpers (`gemini4_agents.py:349-430`), `parse_task_files` (`sdd_coder/fidelity.py:41`) · est. 215 LOC

- Create `dispatchers/google_antigravity.py` with `GoogleAntigravityDispatcher(LLMCodeDispatcher)`: `__init__`,
  `_create_gemini_client`, `_create_client`, `_dispatch_loop`, `_run_remote_sync`, `_cost_fields`.
- `bridge_mode="local_tools"` raises `DispatchExecutionError` here (TASK-6067 replaces that branch if C1 is supported).
- Extend `test_google_antigravity_dispatcher.py` with the M6 tests.

**NOT in scope**: `_run_local_tools` (TASK-6067); registration in `DevAgentBackend` / `build_dispatcher` /
`dispatchers/__init__.py` / roster / effort (TASK-6068); declared deletions (always rejected).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | CREATE | The dispatcher |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | MODIFY | M6 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.factory import LLMFactory                                  # used at dispatchers/google_compat.py:14
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher            # dispatchers/llm.py:89
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError   # dispatchers/_shared.py:418
from parrot.flows.dev_loop.dispatchers.antigravity_remote import (             # TASK-6064
    PROJECT_ROOT, RemoteEntry, RemoteManifest, build_baseline, diff_manifests, validate_remote_diff,
)
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile  # TASK-6065
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry            # models/telemetry.py:43 (+ cost, TASK-6057)
from parrot.flows.dev_loop.sdd_coder.fidelity import parse_task_files          # sdd_coder/fidelity.py:41
from parrot.observability.context import usage_attribution                     # used at dispatchers/llm.py:63
# LAZY — only inside _create_gemini_client / _run_remote_sync (FEAT-523, AC-8):
from parrot.clients.google import GeminiClient                                 # GC/gemini4.py:74
from parrot.clients.google.models import ManagedAgent                          # GC/models.py:124
from parrot.clients.google.gemini4_io import EnvironmentConfig                 # GC/gemini4_io.py:84
```

### Existing Signatures to Use
```python
# dispatchers/llm.py
class LLMCodeDispatcher:                                                        # :89
    def __init__(self, *, max_concurrent, redis_url, stream_ttl_seconds, client_factory=LLMFactory.create)  # :98
    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None) -> T  # :167
        # publishes queued/started/failed, semaphore, wall-clock cap, cwd containment, then calls _dispatch_loop
    async def _dispatch_loop(self, *, brief, profile, output_model, run_id, node_id, stream_key, cwd) -> T  # :302
    def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None      # :744
    def _create_client(self, profile, *, run_id=None) -> Any                    # :1065 — registry injection at :1083-1086:
        #   if run_id is not None and self._event_registry_resolver is not None:
        #       registry = self._event_registry_resolver(run_id)
        #       if registry is not None and hasattr(client, "_events_registry"): client._events_registry = registry
    def _initial_messages(self, profile, brief, output_model, *, cwd="") -> List[Dict[str, Any]]   # :1110 — system + user prompt
    def _validate_text_output(self, text: str, output_model: Type[T]) -> T      # :2373 — DispatchOutputValidationError on failure
    async def _publish_event(self, stream_key, *, kind, run_id, node_id, payload) -> None   # :2647

# dispatchers/google_compat.py:19-41 — the thin-subclass pattern (client_factory=self._create_..._client, lazy import,
#   LLMFactory.parse_llm_string(llm) -> (provider, model))

# GC/gemini4.py
GeminiClient.__init__(self, model=None, *, thinking_level=None, ...)     # :95 — invalid model or level -> ValueError (:117-121)
# GC/gemini4_agents.py
run_managed_agent(prompt, *, agent=ManagedAgent.ANTIGRAVITY, model=None, environment="remote", environment_id=None,
                  system_instruction=None, ..., timeout=None, max_iterations=15, ...) -> AIMessage   # :177
create_environment(config: EnvironmentConfig) -> Dict[str, Any]                                    # :349
upload_environment_file(environment_id, remote_path, file, *, mime_type=None, overwrite=True)     # :367
download_environment_file(environment_id, remote_path) -> bytes                                   # :397
list_environment_files(environment_id, *, strict=False) -> List[Dict[str, Any]]                   # :404 (+ strict, TASK-6065)
delete_environment(environment_id) -> None                                                        # :426
# GC/gemini4_runtime.py: _lifecycle :898 / _finish_call :924 already emit AfterClientCallEvent and set
#   usage.estimated_cost (:938, :947) — the dispatcher must NOT emit a second usage event (AC-8)

# models/base.py:480 — TaskScopedBrief: research: ResearchOutput (has spec_path); task_id: str; task_file: str (:501)
```

### Does NOT Exist
- ~~`GoogleAntigravityDispatcher`~~ / ~~`AntigravityAgentDispatcher`~~ — created here
- ~~any `run_managed_agent` caller under `parrot/flows/dev_loop/`~~ — this is the first
- ~~`GeminiClient(event_registry=...)`~~ — inject post-construction as `llm.py:1083-1086` does
- ~~`ManagedAgentConfig.thinking_level`~~ — pass the level to the `GeminiClient` constructor
- ~~a guaranteed hash field in listing items~~ — follow the verdict's `c2_hash_source` (`listing` | `download`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._dispatch_loop",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._create_client",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._emit_attempt_telemetry",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#parse_task_files",
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py#Gemini4AgentsMixin.run_managed_agent"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **AC-8**: no top-level import of `parrot.clients.google` or `google.genai`; no `AfterClientCallEvent` emitted by
  the dispatcher (the client's `_lifecycle` already does, on the injected registry).
- **AC-12**: order inside `_run_remote_sync`: build baseline → create env → upload baseline under `PROJECT_ROOT`
  (declared writable files that exist + read-only contract files) → `run_managed_agent(environment_id=…)` →
  `list_environment_files(env, strict=True)` → build the remote manifest (hash per verdict) →
  `diff_manifests` → `validate_remote_diff` → **only then** download the returned paths and write each under
  `cwd` after a second local containment check. A `RuntimeError` from the strict listing becomes
  `RemoteFidelityError("incomplete_listing", …)`; nothing is written.
- `delete_environment` in a `finally`, shielded (`asyncio.shield`) and bounded (`asyncio.wait_for`, 60 s); a
  cleanup failure is logged and never masks the primary exception.
- **AC-18**: `_create_client` passes `thinking_level=profile.thinking_level` to the factory; a `ValueError` from
  `GeminiClient.__init__` becomes `DispatchExecutionError` naming the model and level, before any agent call.
- `_dispatch_loop` under `usage_attribution(run_id, node_id)`; output validated with `_validate_text_output` on
  the final message text; publish `dispatch.completed`; `AttemptTelemetry` in `finally` on every exit path with
  tokens from the message usage and `total_cost_usd, cost_source, cost_coverage = self._cost_fields(message)`
  (`None, "unavailable", "unknown"` when there is no message).
- `writable = parse_task_files(Path(cwd, brief.task_file).read_text())`; `read_only = [brief.task_file,
  brief.research.spec_path]`. A brief without `task_file` → `DispatchExecutionError` (this seat runs
  task-scoped `sdd-coder` attempts only).
- The prompt: join `_initial_messages(...)`'s system content into `system_instruction=` and its user content
  into the prompt; append one paragraph telling the agent that the project lives under `project/`, scratch work
  under `scratch/`, and that it must finish with the JSON object for the output model.
- `bridge_mode == "local_tools"` → `DispatchExecutionError("local_tools bridge is not available …")` (AC-13).
- Cost (spec §7 rule 6): token-priced estimates are `pricing_table_estimate` / `model_tokens_only` — Google also
  bills tool usage, so it is never `total_reported`.

---

## Implementation Blueprint

### Steps (in order)
1. Read `sdd/state/FEAT-966/probe-verdict.json`; write `c2_hash_source` / `c2_listing_scope` into the module
   docstring as the facts the manifest builder relies on — *why*: spec §7 "remote listing semantics are unknown
   until the probe"; if the verdict says the listing cannot be shown complete, STOP and mark this task
   `done-with-issues` (escalate rather than weaken AC-12).
2. Write the class from the block below; complete the FILL INs.
3. Tests with a `FakeGeminiEnvironments` stand-in (spec §4 Test Data) injected through `client_factory`.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` (CREATE)
```python
"""GoogleAntigravityDispatcher — antigravity-preview-09-2026 as an sdd-coder seat (FEAT-966 M6).

Thin subclass of LLMCodeDispatcher (pattern: dispatchers/google_compat.py). Provider imports stay inside methods
(FEAT-523). Probe verdict facts (sdd/state/FEAT-966/probe-verdict.json): FILL IN c2_listing_scope / c2_hash_source.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple, Type

from pydantic import BaseModel

from parrot.clients.factory import LLMFactory
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError
from parrot.flows.dev_loop.dispatchers.antigravity_remote import (
    PROJECT_ROOT, RemoteEntry, RemoteManifest, build_baseline, diff_manifests, validate_remote_diff,
)
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.sdd_coder.fidelity import parse_task_files
from parrot.observability.context import usage_attribution

_CLEANUP_TIMEOUT_S = 60


class GoogleAntigravityDispatcher(LLMCodeDispatcher):
    """sdd-coder seat over GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)."""

    def __init__(self, *, max_concurrent: int, redis_url: str, stream_ttl_seconds: int) -> None:
        super().__init__(max_concurrent=max_concurrent, redis_url=redis_url,
                         stream_ttl_seconds=stream_ttl_seconds, client_factory=self._create_gemini_client)
        self.logger = logging.getLogger(__name__)

    def _create_gemini_client(self, llm: str, *, model_args: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:
        """Build GeminiClient(model=<model of llm>, thinking_level=kwargs.get('thinking_level')) — lazy import."""
        from parrot.clients.google import GeminiClient  # noqa: PLC0415 — provider import stays lazy (AC-8)

        _provider, model = LLMFactory.parse_llm_string(llm)
        # FILL IN: GeminiClient(model=model or None, thinking_level=kwargs.get("thinking_level")); ValueError ->
        #   DispatchExecutionError naming the valid Gemini4Model ids (and the level when one was given) — AC-18

    def _create_client(self, profile: GoogleAntigravityDispatchProfile, *, run_id: Optional[str] = None) -> Any:
        """Factory call with thinking_level + the registry injection of llm.py:1083-1086."""
        client = self._client_factory(profile.llm, thinking_level=profile.thinking_level)
        # FILL IN: copy llm.py:1083-1086 verbatim
        return client

    async def _dispatch_loop(self, *, brief, profile, output_model, run_id, node_id, stream_key, cwd):
        """Run the configured bridge, validate the output, emit AttemptTelemetry in `finally` (no usage event)."""
        with usage_attribution(run_id, node_id):
            # FILL IN: client = self._create_client(profile, run_id=run_id); bridge by profile.bridge_mode
            #   ("local_tools" -> DispatchExecutionError here); result = self._validate_text_output(message.content…);
            #   publish dispatch.completed; `finally`: self._emit_attempt_telemetry(AttemptTelemetry(...)) per
            #   Key Constraints — bounded by AC-8, AC-12, AC-17 (never abort on cost)
            ...

    async def _run_remote_sync(self, client: Any, *, prompt: str, profile: GoogleAntigravityDispatchProfile,
                               cwd: str, writable: Sequence[str], read_only: Sequence[str]) -> Any:
        """Baseline -> upload -> run -> strict list -> validate -> download declared paths; delete env in finally."""
        # FILL IN: the AC-12 order in "Key Constraints"; remote manifest via self._remote_manifest(...) (private
        #   helper, hash per verdict, scratch keys kept with their "scratch/" prefix as TASK-6064 documents)

    @staticmethod
    def _cost_fields(message: Any) -> Tuple[Optional[float], str, str]:
        """(usage.estimated_cost, 'pricing_table_estimate', 'model_tokens_only') when the client computed a cost;
        (None, 'unavailable', 'unknown') when usage is absent; coverage 'partial' when only one token counter
        was reported."""
        # FILL IN
```
**Why this shape**: the method set is fixed by spec §3 M6; only private helpers may be added.

### `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` (MODIFY — append)
```python
def test_remote_sync_incomplete_listing_blocks(...): ...    # FILL IN: strict listing raises -> nothing downloaded/written
def test_remote_sync_cleanup_on_failure(...): ...           # FILL IN: agent call raises -> env deleted; cleanup error does not mask it
def test_remote_sync_applies_only_declared(...): ...        # FILL IN: contract-file edit remotely -> nothing written (AC-12)
def test_no_duplicate_usage_event(...): ...                 # FILL IN: one client call -> one AfterClientCallEvent on the injected registry
def test_antigravity_cost_fields(): ...                     # FILL IN: estimate / absent usage / one counter -> partial
def test_provider_import_is_lazy(): ...                     # FILL IN: fresh subprocess `import parrot.flows.dev_loop.dispatchers`;
                                                            #   assert "parrot.clients.google" and "google.genai" not in sys.modules (AC-8)
def test_invalid_thinking_level_fails_dispatch(...): ...    # FILL IN: factory raises ValueError -> DispatchExecutionError, no agent call
def test_local_tools_mode_raises_until_built(...): ...      # FILL IN: bridge_mode="local_tools" -> DispatchExecutionError (AC-13)
```
Note: `test_provider_import_is_lazy` passes now only if `dispatchers/__init__.py` does not yet import this module
— that import is added by TASK-6068, and the test must keep passing then (top-level imports here are SDK-free).

### FILL IN checklist
- [ ] module docstring verdict facts — from TASK-6063's verdict
- [ ] `_create_gemini_client`, `_create_client` — AC-18
- [ ] `_dispatch_loop`, `_run_remote_sync`, `_cost_fields` — AC-8, AC-12, AC-17
- [ ] eight tests

---

## Acceptance Criteria

- [ ] AC-8: no duplicate usage event; importing `parrot.flows.dev_loop.dispatchers` imports neither `google.genai`
      nor `parrot.clients.google`
- [ ] AC-12: contract-file change, undeclared addition, unsafe link, exceeded limit or incomplete listing blocks
      all local application before download selection; the environment is deleted on every exit path
- [ ] AC-13 (part): `local_tools` raises a clear error until TASK-6067 builds it
- [ ] AC-18: an invalid thinking level fails before any agent call
- [ ] AC-17: no attempt is aborted because of cost; `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py -q`

---

## Test Specification

Eight tests in the MODIFY block (spec §4 M6 rows + applies-only-declared + local_tools guard).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6057, TASK-6063, TASK-6064, TASK-6065 are `done`; read the committed verdict file.
3. Verify the Codebase Contract before writing code.
4. Implement from the blueprint, complete every `# FILL IN:`.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`;
   commit only the listed files.
6. Close with `parrot sdd task close TASK-6066 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6066
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: b36492802ec00cc09e12e30a618bd00dd074f2b2
- Closed at (UTC): 2026-12-05T01:03:04+00:00
- Fix commits: b36492802ec00cc09e12e30a618bd00dd074f2b2

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 502.7s · Tokens: n/a |
