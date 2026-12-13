# TASK-6067: local_tools bridge for the Antigravity seat (conditional on the C1 verdict)

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6063, TASK-6066
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 7 (G1, AC-13). If the probe proved that the managed agent calls client-side function tools, the seat
can work directly in the local sub-worktree through the same cwd-confined tools the in-process seats use — no
remote sync. **This module is built only when `c1_local_tools == "supported"` in
`sdd/state/FEAT-966/probe-verdict.json`.** With any other verdict, close the task without code changes.

---

## Scope

**Ladder**: R7 · reuses `LLMCodeDispatcher._run_tool` (`llm.py:1525`), `_tool_schemas` (`llm.py:1343`), request-scoped tools (`clients/base.py:1785`) · est. 80 LOC

**Gate first** — read the verdict:
- `c1_local_tools != "supported"` → change nothing. Close with
  `parrot sdd task close TASK-6067 antigravity-agent-sdd-coder verified` and write in the Completion Note:
  "Not built: C1 verdict = <value>; bridge_mode keeps remote_sync as its only working value (AC-13)."
  TASK-6066 already raises a clear error for `local_tools`.
- `c1_local_tools == "supported"` → implement:
  - `GoogleAntigravityDispatcher._run_local_tools(client, *, prompt, profile, cwd, output_model)`.
  - Replace TASK-6066's `local_tools` `DispatchExecutionError` branch in `_dispatch_loop` with a call to it.
  - Flip `GoogleAntigravityDispatchProfile.bridge_mode`'s default to `"local_tools"` (owner decision: "the
    `local_tools` task flips the default when it lands").
  - Tests.

**NOT in scope**: any change to `_run_tool` or `_tool_schemas`; `agent_builder.py` (TASK-6068 passes `bridge_mode`
only when the env var is set, so the profile default governs).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | MODIFY | `_run_local_tools` + dispatch branch (only if supported) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py` | MODIFY | default `bridge_mode="local_tools"` (only if supported) |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` | MODIFY | `test_local_tools_delegate_to_run_tool` (only if supported) |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# nothing new at module level; the dispatcher already imports what it needs (TASK-6066)
```

### Existing Signatures to Use
```python
# dispatchers/llm.py
def _tool_schemas(self, output_model) -> List[Dict[str, Any]]                          # :1343 — OpenAI-style function schemas incl. final_output
async def _run_tool(self, *, tool_name: str, tool_args: Dict[str, Any], cwd: str, profile) -> Dict[str, Any]  # :1525
    # every cwd-confinement, allowed-command and path guard of the in-process seats lives here
# GC/gemini4_agents.py:177 — run_managed_agent(..., tools: Optional[List[Dict[str, Any]]] = None, background=False, ...)
#   "Foreground runs execute the local function tools the agent asks for" (docstring, :200); bind_request_tools(tools) at :205
# packages/ai-parrot/src/parrot/clients/base.py:1785 — request-scoped tool binding used by run_managed_agent
```

### Does NOT Exist
- ~~`GoogleAntigravityDispatcher._run_local_tools`~~ — added here, only on a `supported` verdict
- ~~a second implementation of file/command tools~~ — never; adapters delegate to `_run_tool`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._run_tool",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py#LLMCodeDispatcher._tool_schemas"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Foreground run only (`background=False`) — tools must execute in this process.
- Each adapter exposes exactly one schema from `_tool_schemas(output_model)` and delegates to
  `self._run_tool(tool_name=…, tool_args=…, cwd=cwd, profile=profile)`; the adapter format is the one the probe
  recorded as working (`enabled_tools` / C1 notes in the verdict).
- `final_output` is captured as the structured result rather than executed.

---

## Implementation Blueprint

### Steps (in order)
1. Read the verdict; apply the gate in Scope.
2. (supported only) Add the method below, wire the branch, flip the default, add the test.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` (MODIFY)
```python
# AFTER — insert below the `_run_remote_sync` method created by TASK-6066 (occurrences: 1 — grep -c '    async def _run_remote_sync(')
    async def _run_local_tools(self, client: Any, *, prompt: str, profile: GoogleAntigravityDispatchProfile,
                               cwd: str, output_model: Type[BaseModel]) -> Any:
        """run_managed_agent(prompt, tools=<adapters>) in foreground.

        Each adapter exposes one schema from _tool_schemas and delegates to self._run_tool(tool_name=…,
        tool_args=…, cwd=cwd, profile=profile), so every cwd-confinement and validation guard of the in-process
        seats applies unchanged.
        """
        # FILL IN: build adapters in the shape the probe verdict recorded; capture final_output; return the message
```
In `models/google_antigravity.py`: `bridge_mode: Literal["remote_sync", "local_tools"] = "local_tools"`.

### `packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py` (MODIFY)
```python
async def test_local_tools_delegate_to_run_tool(...) -> None:
    """Adapter calls reach _run_tool with the dispatch cwd."""
    # FILL IN: fake client whose run_managed_agent invokes one adapter; patch _run_tool to record (tool_name, cwd)
# Also REPLACE TASK-6066's `test_local_tools_mode_raises_until_built` and update `test_profile_defaults`
#   (default is now "local_tools").
```

### FILL IN checklist
- [ ] Gate decision recorded in the Completion Note
- [ ] (supported) adapter shape from the verdict; test

---

## Acceptance Criteria

- [ ] AC-13: `local_tools` exists only if the verdict records C1 as supported; otherwise requesting it raises a clear error
- [ ] (supported) adapter calls go through `_run_tool` with the dispatch `cwd`
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py -q`

---

## Test Specification

`test_local_tools_delegate_to_run_tool` (spec §4 M7 row) — only when the module is built.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Confirm TASK-6063 and TASK-6066 are `done`; read `sdd/state/FEAT-966/probe-verdict.json`.
3. Apply the gate. On a non-`supported` verdict commit nothing and close the task with the reason.
4. Otherwise implement from the blueprint, run the Validation Commands with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`, commit only the listed files.
5. Close with `parrot sdd task close TASK-6067 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6067
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: e4afa6b7ac1078eb3e4a97a4c66a78ca6c4cf97c
- Closed at (UTC): 2026-12-05T01:14:12+00:00
- Fix commits: e4afa6b7ac1078eb3e4a97a4c66a78ca6c4cf97c

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 374.4s · Tokens: n/a |
