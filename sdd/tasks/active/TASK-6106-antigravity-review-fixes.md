# TASK-6106: Antigravity seat review fixes — usage on failure, salvaged final_output, remote_sync prompt and listing, telemetry

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: in-progress
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6066, TASK-6067
**Assigned-to**: agent:sdd-fix:a4dd1580
**Discovered-from**: `issue:496382454e40`
**Discovered-from**: `issue:4f6d3d00b051`

---

## Context

The FEAT-966 final review deferred two findings to the ledger (both in
`dispatchers/google_antigravity.py`, which exists only on this feature branch):

- `issue:496382454e40` (major, from `review:TASK-6067`): when `run_managed_agent` raises (for example
  `max_iterations` exhausted in `gemini4_runtime._run_rounds`), the `InvokeError` carries no usage, so a billed
  attempt records unknown tokens and cost (AC-9). `_run_local_tools` also drops a valid `final_output` captured
  before that error.
- `issue:4f6d3d00b051` (minor, from `review:TASK-6066`): `remote_sync` reuses `_initial_messages`, which names
  `final_output`, `run_command` and the local cwd, none of which exist there; `__pycache__` / `.pytest_cache` under
  `project/` would be an `undeclared_change`; `_remote_manifest` requires a leading `project/` and the real listing
  path shape is not recorded; attempt `turns` is hard-coded to 1; `local_tools` publishes no
  `tool_use`/`tool_result` events; `test_no_duplicate_usage_event` only inspects `co_names`.

---

## Scope

- Client (`gemini4_runtime.py`): both iteration-limit raises carry the call usage (`_status_error`), and
  `_lifecycle` attaches the call usage to any other failure raised after a billed round and prices it with
  `_compute_call_cost` (`_attach_failure_usage`). An error carrying another call's usage is left alone.
- Dispatcher (`google_antigravity.py`):
  - `_dispatch_loop` reads usage from the response, a response billed before a later failure, or the failure's
    `exc.usage`; `turns` comes from the client's `extra_usage["rounds"]`.
  - `_run_local_tools` returns a validated `final_output` when the managed-agent call raises afterwards (as a
    `salvaged` attempt with the failure's usage); cancellation still propagates. Each adapter call is published as
    a `dispatch.tool_use` / `dispatch.tool_result` pair.
  - `_initial_messages` builds a remote-sandbox prompt for `remote_sync` (project/scratch roots, no tool names, no
    local path, JSON object as the final message); `local_tools` keeps the shared prompt.
  - `_remote_manifest` skips generated caches (`__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`,
    `*.pyc`), logs the first ignored paths (records the listing shape), and refuses a listing with no file under
    `project/` as `incomplete_listing`, quoting its first paths.
- Tests: replace the `co_names` check with a behavioral test; cover each fix.

**NOT in scope**: adapting `_remote_manifest` to a different listing shape (needs TASK-6072's live evidence; the
new error records the shape when it differs); `client.py`; the live suites.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_runtime.py` | MODIFY |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | MODIFY |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
- `from parrot.flows.dev_loop._subagent_defs import CONVENTIONS_PREAMBLE, load_project_conventions, load_subagent_definition`
- `from parrot.flows.dev_loop.dispatchers.antigravity_remote import PROJECT_ROOT, SCRATCH_ROOT, RemoteFidelityError`
- `from parrot.models.basic import CompletionUsage` (`estimated_cost`, `extra_usage`, `cache_read_tokens`, `cache_creation_tokens`)

### Existing Signatures
- `Gemini4RuntimeMixin._status_error(message: str, usage: CompletionUsage) -> InvokeError` (`gemini4_runtime.py`)
- `AbstractClient._compute_call_cost(client_name, model, input_tokens, output_tokens, *, cached_input_tokens=None, cache_creation_tokens=None) -> Optional[float]` (`clients/base.py`)
- `LLMCodeDispatcher._output_field_blocks(output_model)`, `_validate_final_tool(payload, output_model)`, `_publish_event(stream_key, *, kind, run_id, node_id, payload)` (`dispatchers/llm.py`)
- `AttemptTelemetry.terminal: Literal["completed", "failed", "salvaged"]` (`models/telemetry.py`)

### Does NOT Exist
- A `stop_tools` argument on `run_managed_agent` (only `_run_rounds` has one).

---

## Acceptance Criteria

- [x] An iteration-limit `InvokeError` carries the call's usage, priced (`estimated_cost`)
- [x] Any other failure after a billed round carries the call's usage; a nested call's usage is untouched
- [x] A failed attempt's telemetry reports the failure's tokens, cost and rounds
- [x] A validated `final_output` survives a later managed-agent error (`terminal="salvaged"`); cancellation does not
- [x] `local_tools` publishes a `tool_use` / `tool_result` pair per adapter call, failures included
- [x] The `remote_sync` prompt names no local tool and no local path
- [x] Generated cache files are never downloaded or keyed; a listing with nothing under `project/` is refused with its paths
- [x] `test_no_duplicate_usage_event` is behavioral
- [x] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`

---

## Test Specification

New in `test_google_antigravity_dispatcher.py`: `test_no_duplicate_usage_event` (rewritten),
`test_tool_loop_limit_error_carries_priced_usage`, `test_failure_after_a_billed_round_carries_the_call_usage`,
`test_local_tools_keeps_final_output_when_the_agent_raises_after_it`,
`test_local_tools_cancellation_after_final_output_still_fails`, `test_failed_attempt_reads_usage_from_the_error`,
`test_local_tools_publishes_tool_events`, `test_remote_sync_prompt_names_only_the_remote_layout`,
`test_remote_manifest_skips_generated_cache_files`, `test_remote_manifest_refuses_an_unrecognised_listing_shape`.

---

## Agent Instructions

Implemented by `/sdd-fix fixgroup:802536e65d8b` in a baseline tree at the feature HEAD, then fast-forwarded into
the feature worktree. Run the Validation Commands with every `packages/*/src` of the worktree on `PYTHONPATH`.

---

## Completion Note

