# TASK-6507: End-to-end efficiency integration tests (two-call fixture, compound, unsupported client)

**Feature**: FEAT-1036 — Adaptive Tool Execution Efficiency
**Spec**: `sdd/specs/adaptive-tool-execution-efficiency.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6504, TASK-6506
**Assigned-to**: unassigned

---

## Context

This task covers spec §4 "Integration Tests" and acceptance criterion AC4: the single-intent fixture must take
two primary generations and one domain call, while compound, failed and ambiguous requests cannot stop
prematurely. The tests exercise the whole chain together:
- the bot policy and coverage hook (TASK-6504);
- the ToolManager trusted records (TASK-6503);
- the Google loop decision (TASK-6506).

Everything stays synthetic and offline. The fixture uses fixed synthetic visits and a domain-neutral
"cluster traffic" read-only tool. No Verizon-specific code enters core (spec Non-Goals).

---

## Scope

**Ladder**: R7 · reuses the M3 Google loop (client.py:2850, 5188) · test-only

- Add `test_atlantic_north_two_calls`. A synthetic complete cluster result from a `read_only`, `deterministic`, `result_sufficient_for_answer` tool, together with an agent whose `tool_result_covers_request` checks region, period and every matched cluster, must produce one tool dispatch and one synthesis. There must be no skill lookup, no exploratory Python and no `to_json` round. Check this for both `ask` and `ask_stream`, and validate dates, rates, samples and clusters in both replies.
- Add `test_compound_request`. Ask for clusters plus a second, independent measure, and require both before synthesis. A misleading completion string in the tool text, or an alternative baseline, must leave further calls available.
- Add `test_unsupported_client`. A non-Google client gets the provider-neutral prompt guidance and no extra kwargs. With the feature off, behavior is unchanged.
- Include a negative control with different dates.
- Count provider requests separately from tool calls, chunks and retries.

**NOT in scope**: any source change. If a test exposes a defect, record it in the Completion Note and stop: the fix belongs in the owning task's files.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` | MODIFY | Three integration tests plus the synthetic fixture |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.clients.google import GoogleGenAIClient  # verified: test_google_tool_loop_guard.py:13
from parrot.clients.tool_loop_guard import ToolLoopGuard  # verified: tool_loop_guard.py:121
from parrot.tools.abstract import AbstractTool, ToolResult  # verified: tools/abstract.py:423,392
from parrot.bots.base import BaseBot  # verified: bots/base.py:249
from parrot.memory import InMemoryConversation  # verified: tests/bots/test_pandasagent_dataset_router_stream.py:25
# From earlier FEAT-1036 tasks: ToolEfficiencyPolicy (TASK-6502), AbstractTool.read_only/deterministic/
# result_sufficient_for_answer/evidence_scope (TASK-6503), AbstractBot.tool_result_covers_request (TASK-6504),
# GoogleGenAIClient._efficiency_stop (TASK-6506)
```

### Existing Signatures to Use
```python
# test_google_tool_loop_guard.py helpers: _fc_response(name, args) l.24, _text_response(text) l.48,
#   _tool_config(mode) l.88, _ScriptedChat l.283, _wire_stream_chat(client, chat) l.318, _usage(prompt, candidates) l.309
# packages/ai-parrot/src/parrot/bots/abstract.py
#   def tool_result_covers_request(self, question: str, round_results: Sequence[tuple[AbstractTool, ToolResult]]) -> bool  (TASK-6504)
```

### Does NOT Exist
- ~~`parrot.bots.verizon`~~ / any Verizon helper: the fixture is synthetic and defined in the test file.
- ~~`GoogleGenAIClient.request_count`~~: count sends with the scripted chat's own counter.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot-client-google/src/parrot/clients/google/client.py#GoogleGenAIClient",
    "sym:packages/ai-parrot/src/parrot/tools/abstract.py#AbstractTool",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Reference request: “which clusters show high store traffic but lower baseline visit scores in atlantic north?”
- The coverage hook is local code in a test agent subclass. It verifies region, period, definitions and deliverables, and fails closed otherwise.
- The tests run offline with no network: patch the Google chat with the scripted helpers.

---

## Implementation Blueprint

### Steps (in order)
1. Define the synthetic tool (`ClusterTrafficScores`) and a test agent subclass with the coverage hook. *Why*: trust must come from the server-side declarations.
2. Write the three tests and the negative control.
3. Run the Validation Commands.

### `packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py` (MODIFY)
```python
# APPEND at end of file (after TASK-6506's tests):

_REFERENCE_QUESTION = "which clusters show high store traffic but lower baseline visit scores in atlantic north?"


class _ClusterTrafficScores(AbstractTool):
    """Synthetic read-only domain calculation for the FEAT-1036 two-call fixture."""

    name = "cluster_traffic_scores"
    description = "Score clusters by store traffic against baseline visit scores for a region and period."
    read_only = True
    deterministic = True
    result_sufficient_for_answer = True

    def evidence_scope(self) -> str:
        return "synthetic-visits:v1"

    async def _execute(self, **kwargs) -> ToolResult:
        # FILL IN: return fixed clusters/dates/rates/samples for region "atlantic north"; other dates -> different data
        ...


@pytest.mark.asyncio
async def test_atlantic_north_two_calls() -> None:
    """One domain dispatch plus one synthesis in ask() and ask_stream(); no to_json/skill/python rounds."""
    # FILL IN — AC4


@pytest.mark.asyncio
async def test_compound_request() -> None:
    """Clusters + an independent second measure need both; misleading completion text keeps tools available."""
    # FILL IN — AC4


@pytest.mark.asyncio
async def test_unsupported_client() -> None:
    """Non-Google client: provider-neutral guidance, no extra kwargs; feature off -> unchanged behavior."""
    # FILL IN — AC1
```

### FILL IN checklist
- [ ] synthetic tool data, plus negative-control data for other dates
- [ ] three test bodies with separate counts for provider requests, tool calls, chunks and retries

---

## Acceptance Criteria

- [ ] AC4: two primary generations and one domain call for the single-intent fixture, in both `ask` and `ask_stream`.
- [ ] The compound and ambiguous cases keep tools available.
- [ ] The unsupported-client case sends no extra kwargs.

---

## Validation Commands

- `pytest packages/ai-parrot-client-google/tests/unit/test_google_tool_loop_guard.py -q`

---

## Test Specification

See the blueprint. Wire the bot's `_llm` to a `GoogleGenAIClient` whose chat is a `_ScriptedChat`, as in the existing stream tests.

---

## Agent Instructions

1. Work in the feature worktree. Check that TASK-6504 and TASK-6506 are `done` (TASK-6503 is transitively done).
2. Set `in-progress`. Write the tests and run them with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-client-google/src`.
3. Commit the test file; `parrot sdd task close TASK-6507 adaptive-tool-execution-efficiency verified`; Completion Note.

---

## Completion Note


- Task: TASK-6507
- Feature: adaptive-tool-execution-efficiency
- Implementation SHA: ca8136163eea78a8d18f531b08cab002fc9dc4c2
- Closed at (UTC): 2026-12-16T03:11:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
