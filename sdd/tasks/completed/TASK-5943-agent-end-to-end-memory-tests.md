# TASK-5943: Agent-level end-to-end memory tests (episodic + user)

**Feature**: FEAT-947 — Agent memory test gaps — end-to-end ask, child-process crash, real review checks
**Spec**: `sdd/specs/agent-memory-test-lifecycle-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:cfd8fc592cad`

---

## Context

FEAT-892's feature review (`issue:cfd8fc592cad`, gap 1) found that no test drives a real
`BasicAgent.ask` through the real `AgentMemoryMixin` hooks. `test_lifecycle.py` replaces
`prepare_memory` / `complete_memory` with a recorder (`test_lifecycle.py:75`, `:93`), and
`test_cross_session_recall.py` calls the manager directly. This task adds the agent-level offline
proof for both memory planes (spec §3 Module 1, G1, G2).

---

## Scope

**Ladder**: R6 · reuses `_Client` pattern (`test_lifecycle.py:20`), `FakeExtractionClient` (`test_cross_session_recall.py:17`), `BasicAgent` construction (`test_agent_memory_live.py:_build_agent`) · est. 220 LOC

- Create `test_agent_end_to_end.py` with an offline `AbstractClient` double. It records every
  `ask()` call's prompt and kwargs, and can run one named tool through the real
  `AbstractClient._execute_tool`.
- Add `test_episodic_tool_failure_reaches_fresh_agent`. A tool that always raises runs during
  session A of a real `BasicAgent` (episodic memory on, SQLite `storage_path` under `tmp_path`).
  Assert one stored TOOL_EXECUTION failure episode for alice/session-a. Then `cleanup()`, build a
  fresh agent over the same file, run session B, and assert the failure warning (tool name) reaches
  the client's prompt. Assert an exposure carrying the delivered episode ref was committed during
  B's turn and released after it. Assert a second `configure()` leaves each episodic memory tool
  registered exactly once.
- Add `test_user_fact_reaches_fresh_agent_session`. With user memory on and a
  `memory_extraction_client_factory` returning a fresh `FakeExtractionClient`, session A says
  "Me gustan las respuestas cortas."; `cleanup()` drains extraction. A fresh agent in session B
  sends a prompt containing "respuestas cortas". A fresh agent for `user_id="bob"` does not.

**NOT in scope**: changing `test_lifecycle.py`, `test_facade.py` or any production module; the
crash test (TASK-5944); the coder review checks (TASK-5945). If a real defect surfaces, record it
in the Completion Note, open a ledger issue `--discovered-from spec:FEAT-947`, and mark the test
`xfail(strict=True, reason="issue:<id>")`. Never weaken the assertion.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py` | CREATE | offline agent-level end-to-end memory tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.bots.agent import BasicAgent  # verified: packages/ai-parrot/tests/e2e/test_agent_memory_live.py:15
from parrot.clients.base import AbstractClient  # verified: packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py:13
from parrot.models import AIMessage, CompletionUsage  # verified: packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py:17
from parrot.tools import tool  # verified: packages/ai-parrot/src/parrot/tools/__init__.py:152
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/agent.py:41
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):
# BasicAgent(name=..., llm=<client instance>, use_tools=..., memory_type=..., enable_user_memory=...,
#            enable_episodic_memory=..., agent_memory_config={...})  — as in tests/e2e/test_agent_memory_live.py:82-100
#   agent.memory_extraction_client_factory = <callable>  # test_agent_memory_live.py:101

# packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py
async def configure(self, app: Any = None) -> None  # :41
async def cleanup(self) -> None  # :159 — drains owned background writes
def _register_memory_tools(self, manager: UnifiedMemoryManager) -> None  # :202 — EpisodicMemoryToolkit tools, once
_memory_manager: UnifiedMemoryManager | None  # :34
_memory_tool_names: tuple[str, ...] = ()  # :39

# packages/ai-parrot/src/parrot/bots/base.py
async def _prepare_agent_memory(self, question: str, scope: MemoryRequestScope) -> tuple[str, Optional[str]]  # :213 — commits the exposure
async def _complete_agent_memory_unit(self, *, scope, question, response_text) -> None  # :265 — calls flush_tool_events()

# packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
async def capture_tool_attempt(tool_name, *, terminal, returned=None, exception=None) -> None  # :80
async def flush_tool_events() -> None  # :142 — activates, records, then deactivates the exposure

# packages/ai-parrot/src/parrot/memory/unified/manager.py
self._memory_exposures: dict[str, MemoryExposure]  # :137
self._active_memory_exposures: set[str]  # :138
def commit_memory_exposure(self, context: MemoryContext, *, scope: MemoryRequestScope) -> MemoryContext  # :260
def deactivate_memory_exposure(self, exposure_id: str) -> None  # :305 — pops the manifest
async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]  # :386
self.episodic  # EpisodicMemoryStore | None; its backend is `self.episodic._backend` (test_lifecycle.py:227)

# packages/ai-parrot/src/parrot/clients/base.py
async def _execute_tool(self, tool_name: str, parameters: Dict[str, Any], tool_context: Optional[Dict[str, Any]] = None) -> Any  # :1714
#   runs self.tool_manager.execute_tool(...)  # :1757 / :1761

# packages/ai-parrot/src/parrot/tools/manager.py
def register_tool(...)  # :956
def list_tools(self) -> List[str]  # :1515
#   capture_tool_attempt(...) around every executed body  # :1943-1958

# packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py
async def get_recent(...)  # :1009 — used as `get_recent({"agent_id": ...}, limit=10)` at test_lifecycle.py:227

# packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py:20 — `_Client(AbstractClient)` pattern:
#   client_type, supported_models, __init__ -> super().__init__(model="stub"), get_client, _ensure_client,
#   ask, ask_stream, invoke, resume
# packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py:17 — FakeExtractionClient pattern
```

### Does NOT Exist
- ~~an offline agent-level memory test fixture or helper~~ — this module builds its own.
- ~~`UnifiedMemoryManager.list_exposures()`~~ / ~~`get_exposure()`~~ — read `_memory_exposures` /
  `_active_memory_exposures` directly.
- ~~`BasicAgent(storage_path=...)`~~ — `storage_path` goes inside `agent_memory_config`.
- ~~`EpisodicMemoryToolkit` registration by the test~~ — the mixin registers it in `configure()`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin.configure",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin.cleanup",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py#AgentMemoryMixin._register_memory_tools",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._prepare_agent_memory",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot._complete_agent_memory_unit",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py#capture_tool_attempt",
    "sym:packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py#flush_tool_events",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager.commit_memory_exposure",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager._record_tool_episode",
    "sym:packages/ai-parrot/src/parrot/clients/base.py#AbstractClient._execute_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.list_tools",
    "sym:packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py#SQLiteEpisodeBackend.get_recent"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
- Client double: copy the shape of `_Client` (`test_lifecycle.py:20-72`). Its `ask()` appends
  `{"prompt": prompt, **kwargs}` to `self.calls`. If `self.tool_to_run` is set, it awaits
  `self._execute_tool(self.tool_to_run, {})` inside `try/except Exception` before answering,
  because the tool raises by design and the answer must still complete.
- Agent factory: copy `_build_agent` (`test_agent_memory_live.py:60-103`), offline:
  `memory_type="memory"`, no Redis, `llm=<client double>`, `use_tools=True` for the episodic
  test. Pass `use_vector_context=False` on every `ask`.
- Extraction double: copy `FakeExtractionClient` (`test_cross_session_recall.py:17-41`); the value
  must be a verbatim substring of the question ("respuestas cortas") with `provenance="explicit"`.

### Key Constraints
- Offline only: no network, Redis or live LLM.
- Always `await agent.cleanup()` in `finally`, which drains background extraction before you
  assert on user knowledge.
- Google-style docstrings on every helper and test; `@pytest.mark.asyncio` on async tests.

### References in Codebase
- `packages/ai-parrot/tests/memory/agent_memory/test_lifecycle.py` — client double + SQLite read-back
- `packages/ai-parrot/tests/e2e/test_agent_memory_live.py` — `BasicAgent` memory construction
- `packages/ai-parrot/tests/memory/unified/test_cross_session_recall.py` — extraction double

---

## Implementation Blueprint

### Steps (in order)
1. Write the module skeleton below — *why*: the client, extraction double and agent factory are
   mechanical copies of verified patterns.
2. Run the episodic test once and print what the client receives (`client.calls[-1]`) — *why*:
   it shows whether `BasicAgent` delivers the memory block in `system_prompt` or another kwarg;
   assert on whatever carries it (spec §3 M1 harness notes).
3. Fill the episodic assertions (episode row, prompt warning, exposure committed then released,
   tools registered once) — *why*: AC1, AC2.
4. Fill the user-plane test — *why*: AC3.
5. `ruff check` + `black` the file, then run the Validation Commands.

### `packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py` (CREATE)
```python
"""Offline end-to-end proof: a real BasicAgent.ask reaches durable memory and a fresh agent recalls it."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, AsyncIterator

import pytest

from parrot.bots.agent import BasicAgent
from parrot.clients.base import AbstractClient
from parrot.models import AIMessage, CompletionUsage
from parrot.tools import tool

AGENT_NAME = "memory-e2e-agent"


class _RecordingClient(AbstractClient):
    """Offline client that records every prompt and can run one registered tool."""

    client_type = "memory-e2e"
    supported_models = ["stub"]

    def __init__(self, tool_to_run: str | None = None) -> None:
        """Initialize the recorded-call list and the optional tool to run."""
        super().__init__(model="stub")
        self.tool_to_run = tool_to_run
        self.calls: list[dict[str, Any]] = []

    # FILL IN: get_client/_ensure_client/ask_stream/invoke/resume exactly as test_lifecycle.py:33-72
    # FILL IN: ask() records {"prompt": prompt, **kwargs}; runs self._execute_tool(self.tool_to_run, {})
    #          inside try/except Exception when set; returns an AIMessage like test_lifecycle.py:41-50


class _FakeExtractionClient:
    """Return one explicit, verbatim preference without network access."""

    model = "fixture"

    async def ask(self, prompt: str, **kwargs: Any) -> SimpleNamespace:
        """Return the fixed preference as the extraction JSON."""
        return SimpleNamespace(
            output=json.dumps(
                [
                    {
                        "kind": "preference",
                        "normalized_key": "response_length",
                        "value": "respuestas cortas",
                        "provenance": "explicit",
                    }
                ]
            )
        )


@tool
async def check_inventory() -> str:
    """Check the inventory service (always offline in this test)."""
    raise RuntimeError("inventory offline")


def _agent(client: _RecordingClient, storage: Path, *, episodic: bool, user: bool) -> BasicAgent:
    """Build one unconfigured agent with durable memory over a shared SQLite file."""
    # FILL IN: BasicAgent(...) per test_agent_memory_live.py:82-100, offline — memory_type="memory",
    #          use_tools=episodic, agent_memory_config={"storage_path": str(storage), "max_episodic_warnings": 3}
    # FILL IN: when user is set, agent.memory_extraction_client_factory = _FakeExtractionClient
    # FILL IN: register check_inventory on the agent when episodic is set (tool manager or tools=)
    raise NotImplementedError


@pytest.mark.asyncio
async def test_episodic_tool_failure_reaches_fresh_agent(tmp_path: Path) -> None:
    """A tool failure in session A is stored and warned about in a fresh agent's session B."""
    # FILL IN: session A — configure, ask as alice/session-a with tool_to_run="check_inventory",
    #          assert one TOOL_EXECUTION failure episode for alice/session-a (AC1), configure() again and
    #          assert each episodic tool name appears once in tool_manager.list_tools() (AC2), cleanup
    # FILL IN: session B — fresh agent + client over the same file, ask as alice/session-b; assert the
    #          prompt carries "check_inventory"; assert the exposure was committed with the episode ref
    #          during the turn and that _memory_exposures/_active_memory_exposures are empty after it (AC2)
    raise NotImplementedError


@pytest.mark.asyncio
async def test_user_fact_reaches_fresh_agent_session(tmp_path: Path) -> None:
    """An explicit preference from session A reaches a fresh agent in session B, never another user."""
    # FILL IN: session A as alice asks "Me gustan las respuestas cortas."; cleanup drains extraction
    # FILL IN: fresh agent, alice/session-b, unrelated question -> prompt contains "respuestas cortas" (AC3)
    # FILL IN: fresh agent, bob/session-c, same question -> prompt does not contain it (AC3)
    raise NotImplementedError
```
**Why this shape**: spec §3 M1 fixes two tests and an offline harness copied from verified
patterns. The tool raises so that `_record_tool_episode` stores a failure episode, which the
warnings lane recalls in a later session. Remove every `raise NotImplementedError` once its
`FILL IN` is done.

### FILL IN checklist
- [ ] `_RecordingClient` abstract methods + recording `ask()` — bounded by `test_lifecycle.py:33-72`
- [ ] `_agent()` construction and tool registration — bounded by `test_agent_memory_live.py:82-103`
- [ ] how to observe the committed exposure during B's turn (e.g. wrap `manager.commit_memory_exposure`
      to record the returned context's `exposure_id` and refs) — bounded by AC2, no production change
- [ ] episodic assertions — bounded by AC1, AC2
- [ ] user-plane assertions — bounded by AC3

---

## Acceptance Criteria

- [ ] AC1: a real `BasicAgent.ask` whose tool raises stores one TOOL_EXECUTION failure episode,
      and a fresh agent in a new session of the same user receives it in its prompt.
- [ ] AC2: the recall turn commits an exposure carrying the delivered ref, the exposure is released
      after the turn, and a second `configure()` leaves each memory tool registered once.
- [ ] AC3: an explicit preference from session A reaches a fresh agent's prompt in session B and
      never another user's.
- [ ] No production file changes; `ruff check` and `black --check` pass on the new file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py -q`

---

## Test Specification

The two tests above are the specification (spec §4): `test_episodic_tool_failure_reaches_fresh_agent`
and `test_user_fact_reaches_fresh_agent_session`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-memory-test-lifecycle-tech-debt --feature-id FEAT-947`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code
5. **Update status** in `sdd/tasks/index/agent-memory-test-lifecycle-tech-debt.json` → `"in-progress"`
6. **Implement** from the blueprint, completing every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=<worktree>/packages/ai-parrot/src`
8. **Commit the code** — stage only the file this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5943 agent-memory-test-lifecycle-tech-debt verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: Claude (`/sdd-fix fixgroup:bdef32bab214`, `agent:sdd-fix:987ded11`)
**Date**: 2026-12-03
**Notes**: New `test_agent_end_to_end.py` with an offline `_RecordingClient` (records each call's prompt and
kwargs; its `ask()` runs a registered tool through the real `AbstractClient._execute_tool`). The client double is
the only stand-in: the hooks, exposure commit, tool capture/flush and SQLite store are the production ones.
- `test_episodic_tool_failure_reaches_fresh_agent`: session A's failing `check_inventory` is stored as exactly one
  `tool_execution`/`failure` episode for alice/session-a. A second `configure()` keeps the same manager and the
  same memory tool names, each registered once. A fresh agent in session B receives `check_inventory` in its
  `system_prompt`. One exposure is committed carrying that episode's ref, and after the turn the manager holds no
  stored or active exposure.
- `test_user_fact_reaches_fresh_agent_session`: "respuestas cortas" from session A (extracted in the background,
  drained by `cleanup()`) is in a fresh agent's session-B `system_prompt`, never in its user prompt, and never in
  bob's.
Commit `3aa849349c`. All three Validation Contract modules together: 9 passed; ruff/black clean.

**Deviations from spec**: the agent sends the memory block in the `system_prompt` kwarg. The tests observe the
committed exposure by wrapping `manager.commit_memory_exposure` on the instance (it records and returns the
production result). Session B's question is the short "Retry check_inventory": episodic recall scores the share of
query terms an episode matches (≥ 0.5 keeps a hit). A long question that mentions "inventory" once scores 1/6 and
recalls no warning; this is relevance thresholding by design, not a defect.
