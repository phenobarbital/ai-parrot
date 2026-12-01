# TASK-5811: Runner — scoped eligibility, privacy rules and redaction

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5809
**Assigned-to**: unassigned

---

## Context

The dream-cycle runner distills whatever episodes it collects, so unverified conversation turns
and personal content end up in a brain injected for other users, and the no-LLM heuristic copies
raw `situation` / `action_taken` text into pages (spec §1, defects 2 and 3). This task implements
spec **Module 3**: collect with `is_eligible` (TASK-5809); forbid personal data in the distill
prompt and honour the model's `personal_data` flag; make the heuristic use lessons only; scrub
title and body with `redact_text` before archiving; stamp the report with the scope's tenant.

The runner's constructor is unchanged: it already receives the namespace and the store of ONE
scope (the service builds one runner per scope in TASK-5813).

---

## Scope

- `DISTILL_PROMPT`: add the personal-data clause and the `"personal_data"` response field.
- `run_cycle`: stamp `report.tenant_id`; treat a `None` distill result as skipped and a
  `personal_data=True` result as rejected — both leave the group pending (watermark rule);
  redact title and body before `self._brain.remember(...)`.
- `_collect`: use `is_eligible(ep, self._config)` instead of the inline predicate.
- `_distill` returns `DistilledKnowledge | None`; `_heuristic_distill` returns `None` when the
  group has no lesson and never copies `situation` / `action_taken`.
- Write `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py`.

**NOT in scope**:
- The promotion block (`runner.py:196`) — leave it in place; it becomes unreachable in Phase 1
  because `BrainService` never passes an `org_brain` (spec §3 M3). Do NOT delete it.
- Scheduler, lease, per-scope state (TASK-5810, TASK-5812).
- `_COLLECT_LIMIT` / pagination — unchanged (spec §7 known risk).
- Phase 2 dynamics, page versions, re-distillation (M8/M9 — gated, not decomposed).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/runner.py` | MODIFY | Prompt clause, eligibility, privacy handling, redaction, tenant stamp |
| `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` | CREATE | M3 tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `dev` at `663e5dbc65` (2026-12-01). `runner.py` is unchanged since `58ec71d179`.

### Verified Imports
```python
from parrot.memory.dream.eligibility import is_eligible           # created by TASK-5809 (memory/dream/eligibility.py)
from parrot.security.redaction import redact_text, REDACTION_MARKER  # security/redaction.py:49, :14 (REDACTION_MARKER == "[REDACTED]")
from parrot.memory.dream import BrainStore, DreamConfig, DreamCycleRunner, DreamState  # as tests/memory/dream/test_runner.py:14
from parrot.memory.episodic.backends.faiss import FAISSBackend     # as tests/memory/dream/test_runner.py:15 (get_recent honours the namespace filter)
from parrot.memory.episodic.store import EpisodicMemoryStore       # memory/episodic/store.py (ctor: EpisodicMemoryStore(backend=...))
from parrot.memory.episodic.models import EpisodicMemory, EpisodeOutcome, EpisodeCategory, MemoryNamespace
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/memory/dream/runner.py
from ..episodic.models import EpisodicMemory, MemoryNamespace                        # :14
from .brain import BrainStore                                                        # :16
from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState    # :17
DISTILL_PROMPT = """Analyze these related agent episodes ..."""                      # :22-34 (formatted with .format(episodes_block=...) — NO literal braces may be added)
_MAX_BODY_CHARS = 4000                                                               # :37
class DreamCycleRunner:                                                              # :71
    def __init__(self, episodic_store, brain, namespace, llm_client=None, org_brain=None, config=None)  # :88
    self._namespace: MemoryNamespace                                                 # :100
    self._config: DreamConfig                                                        # :103
    async def run_cycle(self, state: DreamState) -> DreamCycleReport                 # :105 (never raises)
        report = DreamCycleReport(started_at=datetime.now(UTC))                      # :117
        def _note_pending(pending_group)                                             # :138  (keeps the watermark strictly before a pending group)
        distilled = await self._distill(group)                                       # :149  (inside try/except -> groups_skipped, _note_pending, continue)
        category = distilled.category                                                # :160
        body = distilled.body[:_MAX_BODY_CHARS]                                       # :163
        result = await self._brain.remember(body, title=distilled.title, category=category)  # :166-168
        await self._episodic_store.mark_consolidated(episode_ids, page_id)           # :189 (writes metadata["consolidated_into"])
    async def _collect(self, state: DreamState) -> list[EpisodicMemory]              # :235
        backend = self._episodic_store._backend                                      # :252
        episodes = await backend.get_recent(namespace_filter=..., limit=_COLLECT_LIMIT, since=state.last_run)  # :253
        eligible = [ ... inline predicate ... ]                                      # :258-266  <- replace
    async def _distill(self, group) -> DistilledKnowledge                            # :360-362
    async def _llm_distill(self, group) -> DistilledKnowledge                        # :380 (raises ValueError on bad JSON; unchanged)
    @staticmethod def _heuristic_distill(group) -> DistilledKnowledge                # :473-511
        lessons = [ep.lesson_learned for ep in group if ep.lesson_learned]           # :485
        # :486-493 — the else-branch copies f"- {ep.situation}: {ep.action_taken}"  <- remove

# packages/ai-parrot/src/parrot/memory/dream/models.py (after TASK-5809)
class DistilledKnowledge: ... personal_data: bool = False
class DreamCycleReport: ... tenant_id: str | None = None; groups_rejected_privacy: int = 0

# packages/ai-parrot/src/parrot/security/redaction.py
def redact_text(text: str) -> str   # :49 — replaces secret assignments, Bearer tokens, JWTs, AWS keys, 32+ char hex runs with "[REDACTED]"
```

### Does NOT Exist
- ~~`EpisodicMemoryStore.get_recent`~~ — no passthrough; keep reaching `self._episodic_store._backend.get_recent` (`runner.py:253`).
- ~~a personal-data detector in `parrot.security`~~ — `redact_text` covers secrets only, NOT
  personal data (spec §7); the personal-data defence is the prompt clause + eligibility rules.
- ~~`DreamCycleReport.groups_rejected`~~ / ~~`groups_failed`~~ — the new counter is
  `groups_rejected_privacy`; a `None` heuristic result counts in the existing `groups_skipped`.
- ~~an `org_brain` passed by `BrainService`~~ — never in Phase 1; do not remove the promotion code.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/dream/runner.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/dream/test_runner_privacy.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner.run_cycle",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner._collect",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner._distill",
    "sym:packages/ai-parrot/src/parrot/memory/dream/runner.py#DreamCycleRunner._heuristic_distill",
    "sym:packages/ai-parrot/src/parrot/security/redaction.py#redact_text"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Watermark rule** (spec §3 M3): a `None` result and a `personal_data=True` result are treated
  like a failed distill — call `_note_pending(group)` and `continue`, so the group's episodes stay
  collectable next cycle and are NOT marked consolidated. Counters: `None` → `groups_skipped += 1`;
  `personal_data` → `groups_rejected_privacy += 1`.
- **Redact before truncating**: `redact_text(distilled.body)[:_MAX_BODY_CHARS]` — because
  truncating first can cut a token in half so the regex no longer matches it while half the secret
  is still stored. Redact the title too; always, regardless of the agent's `enable_redaction`
  (spec §8 Q3).
- `DISTILL_PROMPT` is used with `str.format` — adding a literal `{` or `}` breaks every distill.
- Accepted consequence (spec §7): with no LLM client, eligible groups without a lesson stay pending
  forever and cap the watermark; already-consolidated episodes are still filtered by metadata.
  Do not "fix" this here.

### References in Codebase
- `tests/memory/dream/test_runner.py` — fixtures and stubs to copy (`_make_episode`,
  `StubLLMClient`, `_FakeAIMessage`, FAISS backend + `EpisodicMemoryStore`, `BrainStore` over
  `tmp_path`). Copy what you need into the new file; do not import from that test module.

---

## Implementation Blueprint

### Steps (in order)
1. Add the two imports — *why*: `is_eligible` replaces the inline predicate; `redact_text` scrubs pages.
2. Extend `DISTILL_PROMPT` — *why*: the model must be told the rule and how to report a breach.
3. Edit `run_cycle` (tenant stamp, `None`/privacy handling, redaction) — *why*: AC "a group whose
   distillation reports personal data produces no page and its episodes remain collectable".
4. Replace the `_collect` predicate; change `_distill`'s annotation; rewrite `_heuristic_distill`.
5. Write `test_runner_privacy.py`; run the Validation Commands (the existing
   `tests/memory/dream/test_runner.py` must still pass unchanged).

### `packages/ai-parrot/src/parrot/memory/dream/runner.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cxF 'from ..episodic.models import EpisodicMemory, MemoryNamespace' runner.py)
# BEFORE — insert above `from ..episodic.models import EpisodicMemory, MemoryNamespace` (verified: runner.py:14)
from parrot.security.redaction import redact_text

# occurrences: 1 (verified: grep -cxF 'from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState' runner.py)
# AFTER — insert below `from .models import DistilledKnowledge, DreamConfig, DreamCycleReport, DreamState` (verified: runner.py:17)
from .eligibility import is_eligible
```
```python
# occurrences: 1 (verified: grep -cxF '- "confidence": 0.0-1.0 — how well-supported this knowledge is by the episodes' runner.py)
# AFTER — insert below that line (verified: runner.py:32), still INSIDE the triple-quoted DISTILL_PROMPT
- "personal_data": true when the knowledge cannot be written without personal data, otherwise false

## Privacy rules
Never include names of people, user or account identifiers, email addresses, phone numbers,
postal addresses, or anything about a specific person. Write operational knowledge that holds for
any user of this agent. If that is impossible, set "personal_data" to true.
```
```python
# occurrences: 1 (verified: grep -cxF '        report = DreamCycleReport(started_at=datetime.now(UTC))' runner.py)
# AFTER — insert below that line (verified: runner.py:117)
        report.tenant_id = self._namespace.tenant_id
```
```python
# occurrences: 1 (verified: grep -cxF '                category = distilled.category' runner.py)
# BEFORE — insert above `                category = distilled.category` (verified: runner.py:160)
                if distilled is None:
                    # FILL IN: report.groups_skipped += 1; DEBUG log; _note_pending(group); continue
                    #   — bounded by spec §3 M3 watermark rule.
                    pass
                if distilled.personal_data:
                    # FILL IN: report.groups_rejected_privacy += 1; INFO log with len(group) and the
                    #   tenant (never the group's text); _note_pending(group); continue
                    #   — bounded by spec §2 "Distillation without personal data".
                    pass
```
```python
# occurrences: 1 (verified: grep -cxF '                body = distilled.body[:_MAX_BODY_CHARS]' runner.py)
# REPLACE the line at runner.py:163 with:
                body = redact_text(distilled.body)[:_MAX_BODY_CHARS]
                title = redact_text(distilled.title)
# and in the remember(...) call just below (runner.py:166-168) pass `title=title` instead of
# `title=distilled.title`.
```
```python
# occurrences: 1 (verified: grep -cxF '        eligible = [' runner.py)
# REPLACE the comprehension at runner.py:258-266 (from `        eligible = [` through its closing `        ]`) with:
        eligible = [ep for ep in episodes if is_eligible(ep, self._config)]
```
```python
# occurrences: 1 (verified: grep -cxF '    async def _distill(' runner.py) — the 2-line signature tail
#   `    ) -> DistilledKnowledge:` occurs TWICE (runner.py:362, :382); edit only the one right after `_distill(`.
# REPLACE runner.py:360-362 with:
    async def _distill(
        self, group: list[EpisodicMemory]
    ) -> DistilledKnowledge | None:
# and add to its docstring Returns: "None when the heuristic path finds no lesson in the group."
```
```python
# occurrences: 1 (verified: grep -cxF '    def _heuristic_distill(group: list[EpisodicMemory]) -> DistilledKnowledge:' runner.py)
# REPLACE the signature (runner.py:474) with:
    def _heuristic_distill(group: list[EpisodicMemory]) -> DistilledKnowledge | None:
# and REPLACE the body lines runner.py:485-493 (`lessons = ...` through `category = "note"`) with:
        lessons = [ep.lesson_learned for ep in group if ep.lesson_learned]
        if not lessons:
            return None
        body = "\n".join(f"- {lesson}" for lesson in lessons)
        category = "lesson"
# Keep the dominant-category title logic and the final DistilledKnowledge(...) return unchanged.
# Update the docstring: "Lessons only. Returns None when the group carries no lesson; never copies
# situation or action_taken text."
```
**Why**: each edit is one spec §3 M3 bullet. The `pass` placeholders above are only there so the
block is syntactically valid — replace each with the FILL IN behaviour (the `continue` is what
keeps the group out of `remember`).

### `packages/ai-parrot/tests/memory/dream/test_runner_privacy.py` (CREATE)
```python
"""FEAT-889 M3 — runner eligibility, privacy and redaction."""
import json
from pathlib import Path
from typing import Any

import pytest

from parrot.memory.dream import BrainStore, DreamCycleRunner, DreamState
from parrot.memory.episodic.backends.faiss import FAISSBackend
from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, EpisodicMemory, MemoryNamespace
from parrot.memory.episodic.store import EpisodicMemoryStore
from parrot.security.redaction import REDACTION_MARKER

# FILL IN: local helpers copied from tests/memory/dream/test_runner.py — _episode(**overrides)
#   (tenant "acme", agent "test-agent", tool_execution/success, importance 8), a StubLLMClient
#   whose ask(**kwargs) returns an object with .response/.to_text set to a JSON string, and
#   fixtures: backend (FAISSBackend(dimension=4)), episodic_store, brain (BrainStore over tmp_path),
#   namespace (MemoryNamespace(tenant_id="acme", agent_id="test-agent")).


async def test_collect_uses_scope_namespace(episodic_store, brain, namespace) -> None:
    """The backend filter carries the scope's tenant."""
    # FILL IN: wrap episodic_store._backend.get_recent with a spy; run _collect; the recorded
    #   namespace_filter["tenant_id"] == "acme". Also: an episode of tenant "globex" is not collected.


async def test_privacy_flag_skips_group(...) -> None:
    """personal_data=True writes no page, marks no episode, increments the counter."""
    # FILL IN


async def test_heuristic_never_copies_situation(...) -> None:
    """A group without lessons produces no page (no LLM client)."""
    # FILL IN: episode importance 9, lesson None, situation "SECRET-SITUATION"; pages_written == [];
    #   groups_skipped == 1; no page body contains "SECRET-SITUATION".


async def test_watermark_holds_for_rejected_groups(...) -> None:
    """Rejected groups stay collectable next cycle."""
    # FILL IN: after a personal_data cycle, state.last_run is None or < the episode's created_at,
    #   and a second _collect returns the episode again.


async def test_distilled_text_is_redacted(...) -> None:
    """A token in a lesson is replaced by the redaction marker in the stored page."""
    # FILL IN: lesson contains a 40-char hex token; heuristic path; stored page body contains
    #   REDACTION_MARKER and not the token.


async def test_report_stamped_with_tenant(...) -> None:
    """report.tenant_id equals the namespace tenant."""
    # FILL IN


async def test_unverified_turn_and_preference_not_consolidated(...) -> None:
    """query_resolution/partial and user_preference episodes produce no page by default."""
    # FILL IN
```
Replace each `(...)` with the fixtures the test needs.

### FILL IN checklist
- [ ] `run_cycle` — `None` → skipped + pending; `personal_data` → rejected + pending; bounded by spec §3 M3
- [ ] prompt, imports, `_collect`, `_distill`, `_heuristic_distill` edits as specified
- [ ] `test_runner_privacy.py` — helpers + seven test bodies

---

## Acceptance Criteria

- [ ] A `query_resolution` / `partial` turn is not consolidated with the default configuration (spec §5).
- [ ] A `user_preference` episode is never consolidated with the default configuration (spec §5).
- [ ] A group whose distillation reports personal data produces no page and its episodes remain collectable (spec §5).
- [ ] With no LLM client, no page contains `situation` or `action_taken` text (spec §5).
- [ ] No page contains a value that `redact_text` would replace (spec §5).
- [ ] `DreamCycleReport.tenant_id` is the scope's tenant.
- [ ] `tests/memory/dream/test_runner.py` passes unchanged.
- [ ] `ruff check` passes on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_runner_privacy.py -q`
- `pytest tests/memory/dream/test_runner.py -q`

---

## Test Specification

See the `test_runner_privacy.py` block. Offline: FAISS episodic backend (no embedding provider →
category grouping), SQLite `BrainStore` in `tmp_path`, stubbed LLM client.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug agent-brain --feature-id FEAT-889`)
2. **Read the spec** at `sdd/specs/agent-brain.spec.md` (§2 Eligibility + Distillation, §3 Module 3, §7)
3. **Check dependencies** — TASK-5809 must be `done` in `sdd/tasks/index/agent-brain.json`
4. **Verify the Codebase Contract** before coding (TASK-5809's fields must exist in `models.py`)
5. **Update status** in `sdd/tasks/index/agent-brain.json` → `"in-progress"` (set `started_at`)
6. **Implement** — blueprint first, then every `# FILL IN:` marker
7. **Verify** — run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists
9. **Close the task** with `scripts/sdd/close_task.sh TASK-5811 agent-brain verified` from the worktree
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), execution 6395cce2-436a-43fe-b188-0d1d1158249c
**Date**: 2026-12-01
**Notes**: Runner uses is_eligible, forbids personal data, rejects personal_data groups, builds heuristic pages from lessons only and redacts title/body; no review fixes; 99 dream tests green. Closed with close_task.sh because finalize only checks the HEAD commit.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 247s · Tokens: n/a

**Deviations from spec**: none
