---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [memory, agent-memory, memory-dynamics, sdd-coder, tests, ledger-fix]
docs:
  policy: none
---

# Feature Specification: Agent memory test gaps — end-to-end ask, child-process crash, real review checks

**Feature ID**: FEAT-947
**Date**: 2026-12-03
**Author**: Claude (`/sdd-fix fixgroup:bdef32bab214`, `agent:sdd-fix:987ded11`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

> Ledger-driven fix (`/sdd-fix fixgroup:bdef32bab214`). Resolves `issue:cfd8fc592cad`
> (major, tech_debt): "Test gaps: no end-to-end ask->memory test, crash test is not a child
> process, lifecycle tests substitute the memory hooks". Discovered from `spec:FEAT-892`
> (feature review of `agent-memory-mixin`, deferred).

### Problem Statement

The FEAT-892 feature review listed four test gaps. Their state on `origin/dev` (`197f834053`):

1. **No agent-level end-to-end test (open).** `test_lifecycle.py` swaps `prepare_memory` /
   `complete_memory` for a `_MemoryRecorder` double (`test_lifecycle.py:75`, `:93`), and
   `test_facade.py` uses a fake manager. `test_retried_bot_turn_persists_one_real_episode`
   (`test_lifecycle.py:207`, added by TASK-5710) reaches a real SQLite manager, but only through a
   hand-wired `complete` wrapper. `test_cross_session_recall.py` drives the real manager directly
   and never calls `agent.ask`. So no test runs a real `BasicAgent.ask` through the real
   `AgentMemoryMixin` hooks, `commit_memory_exposure`, tool capture (`capture_tool_attempt`) and
   `flush_tool_events`, and a real SQLite store, then recalls in a fresh agent and session.
2. **The crash test is in-process (open).** `test_crash_before_and_after_commit`
   (`test_storage.py:211`) opens `BEGIN IMMEDIATE`, inserts a `memory_state` row, and calls
   `backend.close()` in the same process. That is not the isolated child process the FEAT-892 spec
   asks for, and the test never checks that the uncommitted `memory_state` row is gone after reopen.
3. **Review checks are seeded by hand (open).** Every test in `test_coder_evidence.py` assigns
   `engine._review_checks[...]` directly. No test drives the real merge path that fills it
   (`SddCoderEngine` merge, `engine.py:3360`) and then records a review against it.
4. **Restart-retry and cross-process cite/review (mostly closed).** `issue:53f6f3b17899` (closed,
   commit `42dbc86bed`, on dev) added `test_review_retry_through_new_store_instance_is_duplicate`
   and `test_citation_is_shared_across_store_instances` (`test_store_reviews.py:358`, `:410`).
   Both use two store instances in **one** process; no test cites in one OS process and reviews in
   another.

### Goals
- G1: one offline test proves the **episodic** plane end to end through `BasicAgent.ask`: a tool
  that raises during session A becomes a stored TOOL_EXECUTION failure episode in SQLite, and a
  fresh agent in session B receives it in its prompt. The test also checks that the exposure was
  committed and released, and that the agent's memory tools are registered exactly once.
- G2: one offline test proves the **user** plane end to end through `BasicAgent.ask`: an explicit
  preference from session A is extracted in the background, stored, and delivered to a fresh agent
  in session B, and never to another user.
- G3: the pre-commit crash runs in a spawned child process that is killed (`SIGKILL`) with its
  transaction open. After reopen, the uncommitted `memory_state` row is absent, the review applies
  once, and a replay after a lost acknowledgement is a `duplicate`.
- G4: an engine test fills `_review_checks` only through the real native `prepare_native` →
  `merge` path with a passing task-tier gate, then records a review whose checked-pattern claim
  cites that check. A red gate leaves no checks, and the claim is then rejected.
- G5: one test cites an exposure in a spawned child process and reviews it from the parent over
  the same SQLite file.

### Non-Goals (explicitly out of scope)
- No production code change. If a test exposes a real defect, the task records it in its
  Completion Note and files a ledger issue (`--discovered-from spec:FEAT-947`). It does not fix
  the defect here.
- No rewrite of the existing recorder-based lifecycle tests. They still cover boundary behaviour
  (cancelled streams, direct conversation, PandasAgent) that a real store does not need.
- No change to the existing hand-seeded rejection tests in `test_coder_evidence.py`. They stay as
  unit tests of `_verified_review_checks`.
- No live LLM, Redis or network: every new test runs offline in CI.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:49a6d3c953b75ea0af17cae6d0ec3d39efc16ae222d6167c28e141e0aa378f41 evaluation_digest=sha256:35380547d4847dee668faa195efa223c8883aaa386b0596fa24a2df5303ad64a rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Test-only. Three new or changed test modules, each built on harnesses that already exist:

- **M1**: a new `tests/memory/agent_memory/test_agent_end_to_end.py`. It holds an offline
  `AbstractClient` double, modelled on `_Client` (`test_lifecycle.py:20`), whose `ask()` records
  the prompt it receives and can run one registered tool through the real
  `AbstractClient._execute_tool` (`clients/base.py:1714`). The tool call goes through
  `ToolManager.execute_tool` and its `capture_tool_attempt` hook (`tools/manager.py:1943-1958`).
  The module also holds a `FakeExtractionClient` modelled on `test_cross_session_recall.py:17`.
  Each test builds a real `BasicAgent` with `enable_*_memory`,
  `agent_memory_config={"storage_path": <tmp>}` and `memory_type="memory"`, as
  `test_agent_memory_live.py:_build_agent` does but offline. It runs `ask`, `cleanup()`, then a
  fresh `BasicAgent` over the same SQLite file.
- **M2**: changes to `tests/memory/dynamics/test_storage.py`, reusing its `spawn` context and
  `_apply_in_child` / `_run_processes` pattern (`test_storage.py:98`, `:117`).
- **M3**: a new `tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py`. It reuses the
  `git_sandbox_feature` fixture (`conftest.py:141`), `noop_probe` (`conftest.py:210`), and the
  native flow of `test_prepare_native_carries_previous_red_verdict`
  (`test_engine_validation_gate.py:266`), with a gate double that returns
  `ValidationVerdict(evidence=(...))`.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `BasicAgent` (`bots/agent.py:41`) | exercised | real `AgentMemoryMixin.configure/prepare_memory/complete_memory/cleanup` |
| `BaseBot._prepare_agent_memory` / `_complete_agent_memory_unit` (`bots/base.py:213`, `:265`) | exercised | exposure commit + `flush_tool_events` |
| `UnifiedMemoryManager` (`memory/unified/manager.py`) | exercised | `commit_memory_exposure` `:260`, `record_event` `:323`, `_record_tool_episode` `:386` |
| `SQLiteEpisodeBackend` (`memory/episodic/backends/sqlite.py`) | exercised | `memory_state` table `:80`, `apply_review` `:382` |
| `EpisodicMemoryStore.cite/review` (`memory/episodic/store.py:575`, `:688`) | exercised | cross-process citation |
| `SddCoderEngine.prepare_native/merge/record_review` (`engine.py:2445`, `:3379`, `:2783`) | exercised | real `_review_checks` population `:3360` |

### New Public Interfaces

None (tests only).

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: agent end-to-end memory tests | R6 | `_Client` pattern (`test_lifecycle.py:20`), `FakeExtractionClient` (`test_cross_session_recall.py:17`), `BasicAgent` construction (`test_agent_memory_live.py:_build_agent`) | G1, G2, AC1–AC3 | one new test module | ~220 |
| M2: child-process crash + cross-process citation | R6 | spawn context + module-level child target (`test_storage.py:98-145`), cross-instance citation flow (`test_store_reviews.py:410`) | G3, G5, AC4, AC5 | one rewritten test + one new test + two module-level child helpers | ~110 |
| M3: review checks through the real merge path | R6 | `git_sandbox_feature` (`conftest.py:141`), native prepare→merge flow (`test_engine_validation_gate.py:266`), review recording (`test_feedback.py:291`) | G4, AC6 | one new test module | ~120 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 0 · new 3 (test-only) · deferred 0 · est. new LOC 450

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | — | needs judgement about how `BasicAgent` routes the system prompt and tool calls to an offline client; first discovery may need small harness adjustments |
| M2 | yes | child helpers at module level, `mp.get_context("spawn")`, `process.kill()` after a readiness signal | — |
| M3 | yes | flow fixed by `test_engine_validation_gate.py:266` + `test_feedback.py:291` | — |

### Module 1: Agent end-to-end memory tests
- **Path**: `packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py` (new)
- **Tests**:
  - `test_episodic_tool_failure_reaches_fresh_agent`: register one tool on the agent that always
    raises (for example `RuntimeError("inventory offline")`). Session A (`user_id="alice"`,
    `session_id="session-a"`): the offline client's `ask()` runs that tool once through
    `_execute_tool` and returns a normal answer. After `ask` returns, the SQLite store holds
    exactly one TOOL_EXECUTION failure episode for alice/session-a, read through the manager's
    episodic backend (`get_recent`, `sqlite.py:1009`), with the tool name as its situation. Then
    `await agent.cleanup()`. A fresh `BasicAgent` over the same file, session B: the prompt the
    client receives contains that failure warning (the tool name). During B's turn the manager has
    committed an exposure that carries the delivered episode ref; after the turn the exposure is
    released (the manager holds no active or stored exposures). Calling `configure()` a second time
    on one agent leaves each episodic memory tool registered exactly once.
  - `test_user_fact_reaches_fresh_agent_session`: `enable_user_memory=True` and a
    `memory_extraction_client_factory` that returns a fresh `FakeExtractionClient` (explicit
    provenance, a value copied word for word from the question, for example "respuestas cortas").
    Session A asks "Me gustan las respuestas cortas."; `cleanup()` drains the background extraction.
    A fresh agent in session B asks an unrelated question, and the prompt it sends contains
    "respuestas cortas". The same question from a third agent as `user_id="bob"` gets a prompt
    without it.
- **Harness notes**: `use_tools` must be on for the episodic test, so that the agent shares its
  `tool_manager` with the client (`bots/abstract.py:1207`). Set `max_episodic_warnings` above 0 for
  the episodic test, because warnings carry the failure. Use `memory_type="memory"`, so that
  conversation history stays in process. If `BasicAgent` delivers the memory block outside the
  `system_prompt` kwarg, assert on whatever the client receives (record every kwarg).

### Module 2: Child-process crash and cross-process citation
- **Path**: `packages/ai-parrot/tests/memory/dynamics/test_storage.py`
- **Changes**:
  - Rewrite `test_crash_before_and_after_commit` (`:211`). A module-level child
    (`_crash_inside_transaction`) opens `SQLiteEpisodeBackend`, runs `BEGIN IMMEDIATE`, inserts the
    `("uncommitted", 1, "{}", "now")` `memory_state` row, signals readiness through a spawn-context
    queue or event, then blocks. The parent waits for that signal, calls `process.kill()` and
    `join()`s (exit code `-SIGKILL`). It then reopens and asserts
    `SELECT COUNT(*) FROM memory_state WHERE ref_key = 'uncommitted'` is `0`, and
    `apply_review(command)` is `applied`. For the lost acknowledgement, a second child applies the
    same command and exits with `os._exit(0)` without reporting a receipt. The parent replays and
    gets `duplicate` with `apply_revision == 1`. The review row exists exactly once.
  - New `test_citation_crosses_process_boundary`. A module-level child (`_cite_in_child`) seeds
    nothing and cites `["episode-a"]` under exposure `"exposure-a"` through its own
    `EpisodicMemoryStore` over the file seeded by `_seed`, then exits. The parent, through a new
    backend and store, reviews `["episode-a"]` with that exposure and gets `applied`. Reviewing an
    episode the child never cited raises `ValueError` ("scope or delivered exposure is
    unavailable").

### Module 3: Review checks through the real merge path
- **Path**: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py` (new)
- **Tests**:
  - `test_merge_records_review_checks_for_verified_claim`: native roster, `begin_execution` with a
    fixed execution id, `prepare_native`, then a commit in the attempt worktree. The engine's
    `_validation_supervisor` is a gate double whose verdict is `passed` with
    `evidence=("validation-artifact",)`, and `merge` must return `merged`. Without touching
    `_review_checks`, `record_review` with a `CoderReview` carrying
    `checked_patterns=[CheckedPattern(exposure_id=prep.attempt_uid,
    evidence_refs=("validation-artifact",), ...)]` succeeds. The recorded
    `CoderReviewMeasurement.passed_check_ids == ("validation-artifact",)`, and a claim citing
    `"unrelated"` raises `CoderFailure` ("engine-owned passed check").
  - `test_red_gate_leaves_no_review_checks`: the same flow with a `failed` verdict. `merge` returns
    `validation_failed`, and the same claim raises `CoderFailure` ("validation receipt").
- **Harness notes**: `record_review` needs a feedback store and an evidence store. Use the same
  isolation as `test_feedback.py:291` and `test_coder_evidence.py:_engine_with_review_context`
  (`telemetry_dir=`, `CoderFeedbackStore.from_root` pointed at a tmp `LedgerLog`), but never
  assign `_review_checks` or `_feedback_sources`.

---

## Worktree Strategy

- Isolation: one feature worktree (`feat-FEAT-947-agent-memory-test-lifecycle-tech-debt`).
- Module dependency graph: none. M1, M2 and M3 touch disjoint files and can run in any order.
- Shared files: none.
- Exclusive resources: none (each test uses `tmp_path`; the child processes use spawn).
- Cross-feature dependencies: none.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_episodic_tool_failure_reaches_fresh_agent` (new) | M1 | see Module 1 |
| `test_user_fact_reaches_fresh_agent_session` (new) | M1 | see Module 1 |
| `test_crash_before_and_after_commit` (rewritten) | M2 | killed child, uncommitted row absent, applied then duplicate |
| `test_citation_crosses_process_boundary` (new) | M2 | child cites, parent reviews |
| `test_merge_records_review_checks_for_verified_claim` (new) | M3 | real merge fills checks, verified claim recorded |
| `test_red_gate_leaves_no_review_checks` (new) | M3 | red gate, claim rejected |
| all other tests in the touched modules (existing) | M1–M3 | unchanged, still pass |

### Integration Tests

None beyond the above. Each test is an offline integration test of real components.

### Validation Contract

tests:
- packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py
- packages/ai-parrot/tests/memory/dynamics/test_storage.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py
markers: none

### Test Data / Fixtures

- `git_sandbox_feature`, `noop_probe` (`packages/ai-parrot/tests/flows/dev_loop/sdd_coder/conftest.py:141`, `:210`).
- `_episode`, `_command`, `_seed` (`test_storage.py:23`, `:39`, `:87`).
- `tmp_path` SQLite files only; no Redis, no network.

---

## 5. Acceptance Criteria

- [ ] AC1: a real `BasicAgent.ask` whose tool raises stores one TOOL_EXECUTION failure episode
      in SQLite, and a fresh agent in a new session of the same user receives it in its prompt
      (G1).
- [ ] AC2: during that recall turn an exposure with the delivered ref is committed, and it is
      released after the turn. A second `configure()` leaves each memory tool registered once (G1).
- [ ] AC3: an explicit preference from session A reaches a fresh agent's prompt in session B and
      never another user's (G2).
- [ ] AC4: the pre-commit crash kills a child process with an open transaction. After reopen the
      `uncommitted` `memory_state` row is absent, and the review applies once, then replays as
      `duplicate` (G3).
- [ ] AC5: an exposure cited in a child process admits a review from the parent process (G5).
- [ ] AC6: a passing gate on the real merge path fills the review checks that `record_review`
      accepts, and a red gate leaves none (G4).
- [ ] AC7: no production file changes. `ruff check` and `black --check` pass on the changed test
      files, and the three Validation Contract modules pass.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.bots.agent import BasicAgent  # verified: tests/e2e/test_agent_memory_live.py:15
from parrot.clients.base import AbstractClient  # verified: tests/memory/agent_memory/test_lifecycle.py:13
from parrot.memory import InMemoryConversation  # verified: tests/memory/agent_memory/test_lifecycle.py:14
from parrot.models import AIMessage, CompletionUsage  # verified: tests/memory/agent_memory/test_lifecycle.py:17
from parrot.memory.dynamics.models import ReviewCommand, ReviewReceipt  # verified: tests/memory/dynamics/test_storage.py:17
from parrot.memory.episodic.backends.sqlite import SQLiteEpisodeBackend  # verified: tests/memory/dynamics/test_storage.py:18
from parrot.memory.episodic.models import EpisodicMemory, MemoryNamespace  # verified: tests/memory/dynamics/test_storage.py:19
from parrot.memory.episodic.store import EpisodicMemoryStore  # verified: tests/memory/dynamics/test_storage.py:20
from parrot.flows.dev_loop.sdd_coder.engine import CoderFailure, SddCoderEngine  # verified: tests/memory/dynamics/test_coder_evidence.py:12
from parrot.flows.dev_loop.sdd_coder.models import RosterConfig, RosterSeat  # verified: tests/memory/dynamics/test_coder_evidence.py:13
from parrot.flows.dev_loop.test_scope.datatypes import Failure, ValidationVerdict  # verified: tests/flows/dev_loop/sdd_coder/test_engine_validation_gate.py:15
from parrot.knowledge.wiki.ledger.coder_feedback import CoderFeedbackStore  # verified: tests/memory/dynamics/test_coder_evidence.py:14
from parrot.knowledge.wiki.ledger.coder_reviews import CoderReview, CoderReviewMeasurement  # verified: tests/memory/dynamics/test_coder_evidence.py:15
from parrot.knowledge.wiki.ledger.log import LedgerLog  # verified: tests/memory/dynamics/test_coder_evidence.py:16
from parrot.memory.dynamics.models import CheckedPattern, MemoryRef  # verified: tests/memory/dynamics/test_coder_evidence.py:17
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/bots/agent.py
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):  # :41
# packages/ai-parrot/src/parrot/memory/agent_memory/mixin.py
async def configure(self, app: Any = None) -> None  # :41
def _register_memory_tools(self, manager: UnifiedMemoryManager) -> None  # :202 — registers EpisodicMemoryToolkit tools once
# packages/ai-parrot/src/parrot/bots/base.py
async def _prepare_agent_memory(self, question: str, scope: MemoryRequestScope) -> tuple[str, Optional[str]]  # :213
async def _complete_agent_memory_unit(self, *, scope, question, response_text) -> None  # :265 — calls flush_tool_events()
# packages/ai-parrot/src/parrot/memory/agent_memory/attribution.py
async def capture_tool_attempt(tool_name, *, terminal, returned=None, exception=None) -> None  # :80
async def flush_tool_events() -> None  # :142
# packages/ai-parrot/src/parrot/memory/unified/manager.py
self._memory_exposures: dict[str, MemoryExposure]  # :137
self._active_memory_exposures: set[str]  # :138
async def prepare_context(self, query: str, *, scope: MemoryRequestScope) -> MemoryContext  # :230
def commit_memory_exposure(self, context: MemoryContext, *, scope: MemoryRequestScope) -> MemoryContext  # :260
async def record_event(self, event: MemoryEvent) -> MemoryWriteReceipt  # :323
async def _record_tool_episode(self, event: MemoryEvent) -> tuple[list[str], list[str], list[str]]  # :386
# packages/ai-parrot/src/parrot/clients/base.py
async def _execute_tool(...)  # :1714 — runs self.tool_manager.execute_tool (:1757/:1761)
# packages/ai-parrot/src/parrot/memory/episodic/backends/sqlite.py
CREATE TABLE IF NOT EXISTS memory_state (ref_key TEXT PRIMARY KEY, apply_revision INTEGER NOT NULL, state TEXT NOT NULL, updated_at TEXT NOT NULL)  # :80
async def configure(self) -> None  # :261
async def close(self) -> None  # :315
async def apply_review(...)  # :382
async def get_citation(self, exposure_id: str) -> MemoryCitation | None  # :654
async def get_recent(...)  # :1009
# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def cite(...)  # :575
async def review(...)  # :688
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py
self._review_checks: Dict[str, Tuple[str, Tuple[str, ...]]] = {}  # :546
async def begin_execution(...)  # :677
async def prepare_native(...)  # :2445
async def record_review(self, feature, worktree, review: CoderReview, execution_id: Optional[str] = None) -> CoderReviewReceipt  # :2783
def _verified_review_checks(self, review: CoderReview, execution_id: Optional[str]) -> Tuple[str, ...]  # :2869
#   merge path fills: self._review_checks[self._attempt_uid_for(task.task_id, branch)] = (review_execution_id, passed_check_ids)  # :3360
async def merge(self, feature: str, worktree: str, task_id: str, execution_id: Optional[str] = None) -> TaskResult  # :3379
# packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py
class ValidationVerdict:  # :206 — evidence: tuple[str, ...] = () at :216
```

### Does NOT Exist (Anti-Hallucination)
- ~~an offline agent-level memory test helper or fixture~~ — M1 builds its own client double
  (query: `grep -rln "BasicAgent" packages/ai-parrot/tests/memory/` → only the recorder-based and
  manager-level suites).
- ~~`EpisodicMemoryStore.get_exposure()`~~ / ~~`UnifiedMemoryManager.list_exposures()`~~ — read
  `manager._memory_exposures` / `_active_memory_exposures` (`manager.py:137-138`) in the test.
- ~~a public setter for `SddCoderEngine._review_checks`~~ — only the merge path (`engine.py:3360`)
  fills it, and M3 must not assign it.

### Edit Sites (Blueprint Anchors)

Verified against: 197f834053

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/tests/memory/agent_memory/test_agent_end_to_end.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/memory/dynamics/test_storage.py` | MODIFY | `async def test_crash_before_and_after_commit(tmp_path: Path) -> None:` | `:211` | 1 |
| `packages/ai-parrot/tests/memory/dynamics/test_storage.py` | MODIFY | `def _run_processes(path: Path, commands: list[ReviewCommand]) -> list[ReviewReceipt]:` | `:117` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_review_checks_merge.py` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Work only inside the worktree provisioned by
  `parrot sdd worktree ensure --slug agent-memory-test-lifecycle-tech-debt --feature-id FEAT-947`.
- Run tests with `PYTHONPATH=<worktree>/packages/ai-parrot/src` so the shared venv imports the
  worktree's sources; `ruff check` and `black` (line length 120) on the changed files.
- Child-process targets are module-level functions (spawn pickles them by reference), each
  running its own `asyncio.run(...)` and closing its backend in `finally`, as `_apply_in_child`
  does. Every `join()` has a timeout and the parent asserts the exit code.
- Async tests use `@pytest.mark.asyncio`, as their neighbours do. Google-style docstrings on every
  test and helper.

### Known Risks / Gotchas
- `BasicAgent` may call `configure()`-time hooks that need settings (vector store, Redis). Keep
  `use_vector_context=False` on every `ask` and `memory_type="memory"`. If construction still
  reaches a network resource, monkeypatch that single resource, document it in the test
  docstring, and keep the memory path real.
- Background extraction runs as an owned task. Always `await agent.cleanup()` (which drains it)
  before asserting on stored user knowledge.
- `SIGKILL` is POSIX-only. The repository's CI is Linux; mark the crash test
  `skipif(sys.platform == "win32")`.
- If any test shows that production behaviour differs from what the FEAT-892 spec promises, do
  not weaken the assertion. Record the defect as a ledger issue and leave the test `xfail(strict=True)`
  citing that issue id.

### External Dependencies
None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:49a6d3c953b75ea0af17cae6d0ec3d39efc16ae222d6167c28e141e0aa378f41 evaluation_digest=sha256:35380547d4847dee668faa195efa223c8883aaa386b0596fa24a2df5303ad64a rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-memory-test-lifecycle-tech-debt.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: agent-memory, ledger-fix, memory-dynamics, sdd-coder, tests
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agent-memory",
      "ledger-fix",
      "memory-dynamics",
      "sdd-coder",
      "tests"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-memory-test-lifecycle-tech-debt.spec.md"
    }
  ],
  "evaluation_digest": "sha256:35380547d4847dee668faa195efa223c8883aaa386b0596fa24a2df5303ad64a",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:49a6d3c953b75ea0af17cae6d0ec3d39efc16ae222d6167c28e141e0aa378f41",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None.

---

## 9. Design Research Cross-Check

Status: skipped (ledger-driven, test-only fix; every harness reused here was verified in the
source at `197f834053`).

---

## 10. Documentation

- **Policy**: `none`. Test-only; no wiki page documents these suites.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Claude (`agent:sdd-fix:987ded11`) | Initial spec for FEAT-947 resolving `issue:cfd8fc592cad` |
