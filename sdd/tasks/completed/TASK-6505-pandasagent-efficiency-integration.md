# TASK-6505: PandasAgent efficiency integration: round ceiling and host serialization

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6504
**Assigned-to**: unassigned

---

## Context

`PandasAgent.ask` calls `client.ask(**llm_kwargs)` directly (data.py:2696) instead of going through
`BaseBot.ask`, so TASK-6504's binding does not reach it. It also forwards its own `_max_iterations`
(DEFAULT_MAX_ITERATIONS = 10) and defaults `stop_tools` to `{"to_json"}`. The original Atlantic North trace spent
one extra model round on `to_json` after the complete calculation was already available (spec §1).

Resolved decisions (2026-12-15):
- The ceiling is the minimum of `max_tool_rounds` (or the profile default) and `max_iterations`.
- With `tool_efficiency=True` and a confirmed complete, schema-valid result, the host serializes locally and
  skips the `to_json` round. Nothing changes when the policy is disabled.

`PandasAgent.ask_stream` delegates to `BaseBot.ask_stream`, which is already scoped by TASK-6504.

---

## Scope

**Ladder**: R7 · reuses PromptBuilder.add verified builder.py:200 (M1 row) · est. part of M1's 120 LOC

- In `PandasAgent.ask`, bind the request scope with `self._bind_tool_efficiency(client, question, use_tools=use_tools, caller_max_rounds=<forwarded max_iterations>)` around `client.ask(**llm_kwargs)`, and reset it in `finally`.
- Pass `tool_efficiency_active=True` to the prompt build when the policy is on and tools are used (same rule as TASK-6504).
- With the policy on, leave `stop_tools` untouched, but when the client returned a final answer without `to_json` while the round was confirmed complete, serialize the structured payload on the host. If parsing fails, follow the existing repair rules and never fabricate a successful answer (spec §2 para 4).
- Add tests to `test_pandasagent_dataset_router_stream.py`.

**NOT in scope**: changing `stop_tools` defaults when the policy is off; any Google client change.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Scope binding around `client.ask`, ceiling, host serialization under the policy |
| `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` | MODIFY | PandasAgent policy tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.data import PandasAgent  # verified: bots/data.py:520
# Helpers from TASK-6504 on AbstractBot (inherited): _bind_tool_efficiency, _reset_tool_efficiency, _tool_efficiency_policy
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):  # line 520
    DEFAULT_MAX_ITERATIONS = 10  # line 539
    #   self._max_iterations = max_iterations if max_iterations is not None else self.DEFAULT_MAX_ITERATIONS  # line 660
    async def ask_stream(self, *args, **kwargs) -> AsyncIterator[Any]:  # line 1926 — delegates to super().ask_stream
    async def ask(self, question: str, ..., use_tools: bool = True, **kwargs) -> AIMessage:  # line 2285
    #   if use_tools and "max_iterations" in ask_params:
    #       llm_kwargs["max_iterations"] = kwargs.get("max_iterations", self._max_iterations)   # line 2626
    #   if use_tools and "stop_tools" in ask_params:
    #       llm_kwargs["stop_tools"] = kwargs.get("stop_tools", {"to_json"})                   # line 2628
    #   response: AIMessage = await client.ask(**llm_kwargs)                                  # line 2696
```

### Does NOT Exist
- ~~`PandasAgent.max_tool_rounds`~~ as a separate attribute: it is inherited from AbstractBot (TASK-6504).
- ~~`client.ask(..., efficiency=...)`~~: never forward efficiency kwargs.
- ~~`AIMessage.efficiency_complete`~~: no such field. Read completion from the guard you bound (`guard._efficiency` round state) or record it on a local variable.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.ask_stream"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Policy off means byte-identical behavior: same `llm_kwargs`, same `stop_tools`, same prompt (AC1).
- Host serialization happens only when every one of these holds: policy on, a confirmed complete round, structured output requested, and a short, schema-valid payload. Otherwise the existing path, including `to_json`, runs (spec §2 para 4).

---

## Implementation Blueprint

### Steps (in order)
1. Compute the forwarded `max_iterations` once and reuse it as `caller_max_rounds`. *Why*: the resolved decision is the minimum of both limits.
2. Wrap `client.ask` with the bind/reset helpers. *Why*: PandasAgent bypasses `BaseBot.ask`.
3. Add host serialization under the policy only.
4. Write the tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '                response: AIMessage = await client.ask(**llm_kwargs)' bots/data.py)
# REPLACE that line (verified: bots/data.py:2696) with:
                _eff_token = self._bind_tool_efficiency(
                    client,
                    question,
                    use_tools=use_tools,
                    caller_max_rounds=llm_kwargs.get("max_iterations", self._max_iterations),
                )
                try:
                    response: AIMessage = await client.ask(**llm_kwargs)
                finally:
                    self._reset_tool_efficiency(client, _eff_token)
                # FILL IN: when self._tool_efficiency_policy() is not None and the bound round was confirmed complete
                #          and structured output was requested, serialize the payload locally instead of relying on a
                #          to_json round; on parse failure keep the existing repair path — bounded by spec §2 para 4
                #          and resolved decision "Host serializes"
```
**Why**: `question` is the user's question, not `_skill_question`. The coverage hook must judge the whole user request (spec §2 para 4). Confirm that the local variable holding the raw question is still named `question` at that point.

### `packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py` (MODIFY)
```python
# APPEND at end of file (after TASK-6504's tests):


@pytest.mark.asyncio
async def test_pandasagent_policy_off_keeps_to_json_and_kwargs() -> None:
    """Without the policy, llm_kwargs (max_iterations, stop_tools) and prompt match the baseline."""
    # FILL IN — AC1


@pytest.mark.asyncio
async def test_pandasagent_policy_ceiling_is_min_of_limits() -> None:
    """max_tool_rounds=3 with max_iterations=10 -> guard ceiling 3; max_tool_rounds=None, fast, max_iterations=1 -> 1."""
    # FILL IN — resolved decision "min of both"
```

### FILL IN checklist
- [ ] host serialization branch: bounded by spec §2 para 4
- [ ] two test bodies

---

## Acceptance Criteria

- [ ] The policy-off path is unchanged (AC1).
- [ ] The effective ceiling is the minimum of the policy target and `max_iterations`.
- [ ] A failed parse never yields a fabricated successful answer.
- [ ] Existing tests in the file still pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/test_pandasagent_dataset_router_stream.py -q`

---

## Test Specification

Build a `PandasAgent` the way the file's existing PandasAgent tests do, with a recording client whose `ask` captures `_current_tool_loop_guard()` and `llm_kwargs`.

---

## Agent Instructions

1. Work in the feature worktree. Check that TASK-6504 is `done`.
2. Verify the Codebase Contract and set `in-progress`.
3. Implement and run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit the listed files; `parrot sdd task close TASK-6505 adaptive-tool-execution-efficiency verified`; Completion Note.

---

## Completion Note


- Task: TASK-6505
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: 082a698b90cebb96945d70c81b67cc42743693ee
- Closed at (UTC): 2026-12-16T03:03:05+00:00
- Fix commits: 082a698b90cebb96945d70c81b67cc42743693ee

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 579.6s · Tokens: 5958101 in / 24473 out; attempt 3 by orchestrator |
