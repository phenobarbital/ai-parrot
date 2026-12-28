# TASK-6647: Stale HITL timeout and OpenAI Responses-routing tests

**Feature**: FEAT-1051 — google-client tech debt
**Spec**: `sdd/specs/google-client-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3dd817d3ae2e`

---

## Context

Spec §1 P1/P2 and §2 M1. Two of the three tests that are red on `origin/dev` @ `548a164d2d` are stale, not the code:

- `test_ask_timeout_returns_none` asserts `None`, but `239ae189f5` made `HumanDecisionNode.ask()` return the full
  `InteractionResult` on `TIMEOUT` / `CANCELLED` on purpose (class docstring; `tests/test_human_manager.py` ~883-907
  already pins it).
- `test_responses_path_accumulates_usage` relies on `"o3"` being Responses-only; `1ec87ef39a` (TASK-4589) removed it, so
  `ask(model="o3")` reaches the non-awaitable chat-completions mock (`TypeError` at `openai_base.py:398`). Forcing the
  routing makes the unchanged assertions pass (probe 2026-12-19).

The third red (Google lifecycle contract) is a code fix in TASK-6649.

---

## Scope

**Ladder**: R6 · reuses the `InteractionResult` contract (`tests/test_human_manager.py:883-907`) and
`OpenAIBaseClient._is_responses_model` (`openai_base.py:255`) · est. 0 LOC (tests only)

- Rename `test_ask_timeout_returns_none` to `test_ask_timeout_returns_interaction_result` and assert the returned object
  is the manager's `InteractionResult` with `status == InteractionStatus.TIMEOUT` and `timed_out is True`.
- In `_make_responses_client`, pin the routing on the instance: `client._is_responses_model = lambda model: True`.
  Replace the stale comment at the `ask(...)` call with one saying the routing is pinned because the Responses-only model
  list changes over time. Keep `model="o3"` and every assertion as they are.

**NOT in scope**: `human/node.py` and any OpenAI client source (no production change); `RESPONSES_ONLY_MODELS`; the Google
lifecycle red (TASK-6649).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/test_human_node.py` | MODIFY | rename + re-assert the timeout test |
| `packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py` | MODIFY | pin Responses routing in `_make_responses_client` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# packages/ai-parrot/tests/test_human_node.py:7-8 (already present)
from parrot.human.node import HumanDecisionNode
from parrot.human.models import (...)  # InteractionResult, InteractionStatus, HumanInteraction, InteractionType used at :95-114
# packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py — OpenAIClient, AsyncMock, MagicMock already imported
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/human/node.py:275-277 — unchanged by this task
#         if result.status == InteractionStatus.TIMEOUT:
#             self.logger.warning("Node '%s' timed out.", self._name)
#             return result
# packages/ai-parrot/src/parrot/clients/openai_base.py:255
def _is_responses_model(self, model_str: str) -> bool: ...
# test_openai_multiround_usage.py:218  async def _make_responses_client(raw_responses):
#   :224  mock_client_instance.responses.create = AsyncMock(side_effect=raw_responses)
#   :225  client.get_client = AsyncMock(return_value=mock_client_instance)   (2 occurrences in the file: :91, :225)
#   :241  # "o3" is in RESPONSES_ONLY_MODELS, routing ask() through _responses_completion.
```

### Does NOT Exist
- No `test_ask_timeout_returns_interaction_result`.
- `"o3"` is no longer in `RESPONSES_ONLY_MODELS` (`tests/unit/openai/test_deprecations.py:249-250`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/test_human_node.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/test_human_node.py#TestHumanDecisionNodeExecution.test_ask_timeout_returns_none",
    "sym:packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py#_make_responses_client",
    "sym:packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py#TestOpenAIResponsesPathAccumulation.test_responses_path_accumulates_usage"
  ]
}
```

---

## Implementation Notes

- The instance attribute shadows the class method only for that client; no other test is affected.
- Do not touch `human/node.py`: the new contract is deliberate (spec P1).

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite the timeout test — *why*: it pins the pre-`239ae189f5` contract.
2. Pin the routing in `_make_responses_client` and fix the comment — *why*: the test must not depend on a model list.

### `packages/ai-parrot/tests/test_human_node.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def test_ask_timeout_returns_none(self, mock_manager):' test_human_node.py) — :95
# REPLACE the method name; keep the arrange block (:96-113) but bind the InteractionResult to timeout_result first;
# REPLACE ":114  assert result is None" with:
    async def test_ask_timeout_returns_interaction_result(self, mock_manager):
        # ... arrange block as before, with timeout_result bound to a name ...
        result = await node.ask()
        assert result is timeout_result
        assert result.status == InteractionStatus.TIMEOUT
        assert result.timed_out is True
```

### `packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    mock_client_instance.responses.create = AsyncMock(side_effect=raw_responses)') — :224
# AFTER the next line (:225 client.get_client = ...; that line also occurs at :91, so anchor on :224):
    # Pin Responses routing explicitly: the Responses-only model list changes over time (TASK-4589 removed o3).
    client._is_responses_model = lambda model: True
# occurrences: 1 — :241 REPLACE the comment with:
        # Routing is pinned by _make_responses_client; the model id is incidental.
```

---

## Acceptance Criteria

- [ ] AC1 (spec AC1) `test_ask_timeout_returns_interaction_result` passes; `human/node.py` is unchanged.
- [ ] AC2 (spec AC2) `test_responses_path_accumulates_usage` passes with its assertions unchanged.
- [ ] `git diff --stat` shows only the two test files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/test_human_node.py -q`
- `pytest packages/ai-parrot/tests/test_human_manager.py -q`
- `pytest packages/ai-parrot-client-openai/tests/unit/test_openai_multiround_usage.py -q`

---

## Test Specification

```python
# test_human_node.py — fails on dev before the edit (asserts None)
async def test_ask_timeout_returns_interaction_result(self, mock_manager):
    timeout_result = InteractionResult(interaction_id="test", status=InteractionStatus.TIMEOUT, timed_out=True)
    mock_manager.request_human_input = AsyncMock(return_value=timeout_result)
    # FILL IN: same HumanInteraction / HumanDecisionNode arrange as the old test
    result = await node.ask()
    assert result is timeout_result
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug google-client-tech-debt --feature-id FEAT-1051`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — every `Depends-on` task must be `"done"` in
   `sdd/tasks/index/google-client-tech-debt.json`
4. **Verify the Codebase Contract** before writing ANY code; if anything changed, update the contract first
5. **Update status** in the per-spec index → `"in-progress"` (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint, complete every `# FILL IN:` marker, never change a
   signature or path the blueprint fixes
7. **Verify** all acceptance criteria — run the Validation Commands with `PYTHONPATH` naming every changed
   `packages/*/src`; collect client-package tests from their package directory (spec §4 Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6647 google-client-tech-debt verified`
   (from a worktree: `scripts/sdd/close_task.sh`)
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6647
- Feature: google-client-tech-debt
- Implementation SHA: a52d2e5f1a3b3a656f232c28757e1168a8b4931e
- Closed at (UTC): 2026-12-20T18:14:00+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 239.5s · Tokens: n/a |
