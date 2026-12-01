# TASK-5824: Executed tool attempts are recorded as tool episodes on the unified memory path (R8)

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-5822, TASK-5823
**Assigned-to**: unassigned
**Discovered-from**: `issue:7fcd5d52f2be`

## Context

Ledger follow-up `issue:7fcd5d52f2be` (major feature gap) from the FEAT-889 feature review: the spec's
incoming requirements R7 and R8 (§2 "Incoming requirements", owned by the unification spec FEAT-892,
already merged) were never delivered. This task delivers **R8**: "Tool and outcome episodes are recorded on
the unified path" — without them nothing but explicit lessons is eligible under rule 3 (spec §7).

Today `ToolManager._observed` captures every executed tool body as a `kind="tool"` `MemoryEvent`
(`capture_tool_attempt`), and `flush_tool_events()` hands the buffered events to
`UnifiedMemoryManager.record_event` after the provider answers. But `_record_tool_event` only applies a
failure review to memory the model cited; nothing calls `EpisodicMemoryStore.record_tool_episode`
anywhere in the workspace. The comments saying tool episodes are recorded by "their own hooks" (FEAT-571
M0) are stale.

## Scope

- `UnifiedMemoryManager._record_tool_event`: first record the attempt as a tool episode
  (`_record_tool_episode`), then run the existing cited-failure review (moved unchanged to
  `_review_tool_failure`). The receipt carries the episode id and the review ids; its status combines both.
- `_record_tool_episode`: only with `enable_episodic` and an episodic store. A `returned` attempt records its
  value; a `raised` one records an explicit `ToolResult(success=False, status="error", error=...)`; a
  `cancelled` one has no outcome and is skipped. Namespace = the request scope; situation = the turn's
  question; stable id `uuid5("parrot:agent-memory:tool-episode:<event_id>")`, so a retried turn writes once.
  The attempt does not carry the tool's arguments, so none are stored (`tool_args={}`).
- `EpisodicMemoryStore.record_tool_episode(..., episode_id=None)`: pass the id through to `record_episode`.
- `flush_tool_events(query=None)` attaches the turn's question to each tool event's payload;
  `AbstractBot._complete_agent_memory_unit` passes `question`.
- `record_event` docstring; `wiki/memory/agent-brain.md` gotcha on where tool episodes come from.

**NOT in scope**: recording tool arguments (would need a new parameter through every `ToolManager`
dispatch path), changing eligibility or importance scoring, R7 (TASK-5825).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | Tool episode before the cited-failure review |
| `packages/ai-parrot/src/parrot/memory/episodic/store.py` | MODIFY | `record_tool_episode(episode_id=)` |
| `packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py` | MODIFY | `flush_tool_events(query=)` |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Pass the question to the flush |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Tool episodes through the mixin |
| `wiki/memory/agent-brain.md` | MODIFY | Tool-episode gotcha |

## Codebase Contract (Anti-Hallucination)

Verified against `125e953745` on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.agent_memory.attribution import (
    ToolAttempt, bind_tool_event_capture, capture_tool_attempt, flush_tool_events, reset_tool_event_capture,
)
from parrot.memory.dream.eligibility import is_eligible
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome
from parrot.tools.abstract import ToolResult
```

### Existing Signatures to Use

- `EpisodicMemoryStore.record_tool_episode(self, namespace, tool_name, tool_args, tool_result, user_query=None)` — `memory/episodic/store.py:880`.
- `EpisodicMemoryStore.record_episode(..., episode_id: str | None = None)` — `memory/episodic/store.py:191`;
  the SQLite backend stores with `INSERT OR IGNORE` (idempotent by id).
- `ToolAttempt(tool_name, call_id, terminal, observed_at, first_attempt, correction_count, exception_class, exception_message, returned)` — `memory/agent_memory/attribution.py`.
- `UnifiedMemoryManager._record_tool_event(self, event)`, `_namespace_for_scope(scope)`, `_event_text(payload, *keys)`,
  `_receipt_status(statuses)` — `memory/unified/manager.py:347`, `:868`, `:907`, `:927`.
- `_tool_outcome(tool_result)` reads only explicitly set `success` / `status` fields — `memory/episodic/store.py:100`.

### Does NOT Exist

- Any caller of `record_tool_episode` before this task.
- Tool arguments on `ToolAttempt` or at `ToolManager._observed` (`tools/manager.py:1738`).

## Acceptance Criteria

- [x] **AC-1**: Through the mixin, a returned and a raised tool attempt each become one `tool_execution` episode
  under the request's tenant, user and session, with the turn's question as situation.
- [x] **AC-2**: The returned attempt's explicit success is recorded as `success`; the raised one as `failure` with
  the exception in `error_message`, and it is eligible for the brain.
- [x] **AC-3**: A cancelled attempt records nothing; flushing the same turn again records nothing new.
- [x] **AC-4**: The cited-failure review behaves as before (existing `memory/` suites pass).

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`

## Test Specification

`test_tool_attempts_become_tool_episodes_through_the_mixin` (AC-1–AC-3), against the mixin's real SQLite
manager. AC-4 by the existing suites under `packages/ai-parrot/tests/memory/` (`agent_memory`, `unified`,
`dynamics`), run as a regression check outside the Validation Contract.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:7fcd5d52f2be` (group `fixgroup:1e63b2b4c9ca`) in the feature worktree.
Close with `scripts/sdd/close_task.sh TASK-5824 agent-brain verified`.

## Completion Note

- Task: TASK-5824
- Feature: agent-brain
- Implementation SHA: 2fddeed8c1
- Closed at (UTC): 2026-12-01T13:13:13+00:00
- Fix commits: 657d7cd302, ed9c8e4a8d, 63fa2ebbf6
- Resolves: `issue:7fcd5d52f2be` (R8 half; claimed by `/sdd-fix`, closed with TASK-5825)

Implemented as specified. `_record_tool_event` records the tool episode first, then runs the unchanged
cited-failure review (`_review_tool_failure`); the receipt combines both statuses, so a tool event is now
`applied` when its episode was written even if no review applied. A plain (non-`ToolResult`) return value is
recorded as `partial` with `outcome_verified=False` by the existing `_tool_outcome`; at importance 5 it is
eligible for the brain, like a failure (importance 7). An explicit success scores 3 and is not, unless it has
a lesson. `flush_tool_events` skips every event when the exposure cannot be re-activated (unchanged), so tool
episodes of such a turn are not recorded either.

Validation:
- `pytest packages/ai-parrot/tests/memory/dream/test_service.py -q`: passed (TASK-5824 tree state: dream suite 51 passed).
- Regression: `packages/ai-parrot/tests/memory/{agent_memory,unified,dynamics,user,episodic}` + `tests/test_episodic_memory.py`:
  580 passed, 7 skipped, 1 failed — `test_cross_session_recall.py::test_user_knowledge_reaches_new_session`, which also fails
  with this task's files reverted to 125e953745 and passes on `dev` (fixed there by f5ec8fb561, TASK-5819).
- The new test fails against the pre-change `manager.py` (no tool episode is recorded).
- FEAT-889 Validation Contract (13 targets) at d15a3e65de: 124 passed. `ruff` clean; `black` clean on the changed lines
  (`bots/base.py` was already unformatted at HEAD and was not reformatted).
- Independent review: codex, two rounds (below).

Review fixes (codex review of 6bdb87be56..d15a3e65de):
- Finding 4 (CONFIRM): the episode id came from the tool event id alone, which hashes only turn id, attempt
  position and tool name, so two scopes reusing a turn id collided under `INSERT OR IGNORE`. It now hashes
  the full request scope too (657d7cd302); the test runs a second user on the same turn id.
- Finding 5, privacy (owner decision 2026-12-01, "drop the question"): tool episodes no longer store the
  user's question — the situation is `Tool execution: <tool>` — so no user text reaches the tenant brain
  through them. The query plumbing (`flush_tool_events(query=)`, `bots/base.py`) is reverted (ed9c8e4a8d).

Review round 2 (codex, on 439502f2fa..ed9c8e4a8d), finding 1: the result summary (first 200 characters) and
the error message are still recorded and can echo what the user supplied. The owner's decision kept the
tool's outcome and error, so this is REJECTED as a defect, but the docstring and the wiki claimed no user text
reaches tool episodes; that wording is corrected (63fa2ebbf6). Whether to also drop the result summary is an
open question for the owner.
