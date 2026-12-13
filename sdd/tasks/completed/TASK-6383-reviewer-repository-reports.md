# TASK-6383: Scheduled reports and weekly retries per repository

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6382
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: TASK-6382 must land first because both tasks modify packages/ai-parrot/src/parrot/bots/github_reviewer.py and packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py; serialize overlapping writers in ID order. Consumes repositories and watched lookup helpers created by TASK-6379 through that dependency path. Also preserves TASK-6381 wiki and TASK-6382 manager fixture edits in packages/ai-parrot/tests/bots/test_github_reviewer.py.

## Context

Implement module M5 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R7 · reuses `GitToolkit.list_pull_requests` / `get_contributor_stats` / `get_code_frequency` — verified: `gittoolkit.py:1842`, `:3019`, `:3106`; `_format_pr_digest` — verified: `github_reviewer.py:4593`. No per-repository retry state: Does NOT Exist `_weekly_retry_tasks` (query: `grep -cF '_weekly_retry_tasks' github_reviewer.py` → 0) · est. ~90 LOC

- Move the three report bodies into the declared _for helpers and iterate self.repositories in the decorated entry points — because each watched repository needs its own report while existing schedules remain attached once.
- Pass an optional repository keyword through digest/weekly-summary helpers, defaulting to the primary — because headings, metadata, logs and returns must describe the repository being reported.
- Preserve the primary result dictionary; add by_repository only when more than one repository is watched, with independent per-repository results — because legacy callers rely on existing top-level keys and the result must not contain itself.
- Replace retry scalar state with per-slug task/attempt dictionaries and have a deferred run call only _report_weekly_activity_for(repository) — because retrying one cold stats cache must not resend every report.
- Contain each ordinary report failure, preserve cancellation and current partial-stats/empty-report semantics, and cancel/await all retry tasks on shutdown — because best-effort reports must remain safely stoppable.
- Append the four M5 tests and migrate existing retry fixtures/assertions and stand-in helper bindings — because their old scalar assumptions would hide cross-repository interference.

**NOT in scope**: toolkit registry/HTTP changes, ToolManager changes, RepoWikiCache changes, new dependencies, shared webhook route changes, or deployment-owned agents/ files. Implement only this module and its declared test/doc edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | MODIFY | Module implementation |
| `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer.py` | MODIFY | Scoped tests and fixture migration |

## Codebase Contract (Anti-Hallucination)

Verified at `d1e013b1159b1ffcc9fc4633832d0d82bd1a931f`. Spec anchor counts were rerun with `grep -cF`; current locations below supersede old spec line numbers. Recheck after prerequisites land.

### Verified Imports

```python
from __future__ import annotations
import asyncio
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple
from parrot.scheduler import schedule_daily_report, schedule_weekly_report
from parrot_tools.gittoolkit import ContributorStats, StatsNotReadyError, WeeklyCodeFrequency
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4695` — `def _format_pr_digest(self, prs: List[Dict[str, Any]], *, heading: str, subtitle: str, detail: Callable[[Dict[str, Any]], str]) -> List[Tuple[str, int]]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4742` — `def _format_stale_prs_digest(self, stale: List[Dict[str, Any]]) -> List[Tuple[str, int]]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4752` — `def _format_today_prs_digest(self, prs: List[Dict[str, Any]], window_hours: int) -> List[Tuple[str, int]]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4763` — `async def report_stale_pull_requests(self) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4864` — `async def today_pr(self, window_hours: Optional[int]=None) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:6119` — `def _build_weekly_summary(self, contributors: List[ContributorStats], code_freq: List[WeeklyCodeFrequency], *, threshold_weeks: int, top_n: int=10, now: Optional[datetime]=None) -> WeeklyActivitySummary`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:6450` — `def _defer_weekly_report(self, exc: StatsNotReadyError) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:6525` — `async def report_weekly_activity(self) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1402` — `async def _shutdown_weekly_retry(self) -> None`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:1852` — `async def list_pull_requests(self, repository: Optional[str]=None, state: Literal['open', 'closed', 'all']='open', per_page: int=100) -> List[Dict[str, Any]]`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:3029` — `async def get_contributor_stats(self, repository: Optional[str]=None) -> List[ContributorStats]`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:3116` — `async def get_code_frequency(self, repository: Optional[str]=None) -> List[WeeklyCodeFrequency]`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:59` — `class _MinimalReviewer()`

Consumes self.repositories from TASK-6379 via TASK-6382 and preserves the wiki fixture migration from TASK-6381. Per-repository reports remain primary-first and sequential. Keep report decorators only on public entry points. Preserve Telegram chunking and silent empty stale/today reports; one message per repository means the existing layout/empty-data policy, not unconditional empty messages. A retry is named github-reviewer-weekly-retry:<lower-cased slug>. Never temporarily assign self.repository to retarget an operation. Scope amendment approved by Jesus Lara on 2026-12-12 after the task-time fixture audit: update test_github_reviewer_pr_review.py in M1/M3/M4 and assign existing test_github_reviewer.py fixture migration to the module that changes each contract. This explicitly extends the spec edit-site ownership for tests only; production scope is unchanged.

### Does NOT Exist

- `GitHubReviewer._weekly_retry_tasks` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._weekly_retry_attempts` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._report_stale_pull_requests_for` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._today_pr_for` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._report_weekly_activity_for` — absent at verification; introduced by this module or explicitly outside scope.
- `by_repository result key` — absent at verification; introduced by this module or explicitly outside scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/github_reviewer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._format_pr_digest",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._format_stale_prs_digest",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._format_today_prs_digest",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.report_stale_pull_requests",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.today_pr",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._build_weekly_summary",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._defer_weekly_report",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.report_weekly_activity",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._shutdown_weekly_retry",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.list_pull_requests",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.get_contributor_stats",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.get_code_frequency",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_MinimalReviewer"
  ]
}
```

## Implementation Notes

Use async I/O and self.logger. Preserve existing authentication changes and unrelated behavior. Retain the approved signatures and public surface. Fill blueprint gaps during implementation; completed files must contain no placeholders. No dependency manifest edits or global fixture changes. Format changed Python with black and lint with ruff.

## Implementation Blueprint

### Steps (in order)

1. Move the three report bodies into the declared _for helpers and iterate self.repositories in the decorated entry points — because each watched repository needs its own report while existing schedules remain attached once.
2. Pass an optional repository keyword through digest/weekly-summary helpers, defaulting to the primary — because headings, metadata, logs and returns must describe the repository being reported.
3. Preserve the primary result dictionary; add by_repository only when more than one repository is watched, with independent per-repository results — because legacy callers rely on existing top-level keys and the result must not contain itself.
4. Replace retry scalar state with per-slug task/attempt dictionaries and have a deferred run call only _report_weekly_activity_for(repository) — because retrying one cold stats cache must not resend every report.
5. Contain each ordinary report failure, preserve cancellation and current partial-stats/empty-report semantics, and cancel/await all retry tasks on shutdown — because best-effort reports must remain safely stoppable.
6. Append the four M5 tests and migrate existing retry fixtures/assertions and stand-in helper bindings — because their old scalar assumptions would hide cross-repository interference.

### `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `    async def report_stale_pull_requests(self) -> Dict[str, Any]:` | 4763 | 1 |
| `    async def today_pr(self, window_hours: Optional[int] = None) -> Dict[str, Any]:` | 4864 | 1 |
| `    async def report_weekly_activity(self) -> Dict[str, Any]:` | 6525 | 1 |
| `    def _defer_weekly_report(self, exc: StatsNotReadyError) -> Dict[str, Any]:` | 6450 | 1 |
| `    async def _shutdown_weekly_retry(self) -> None:` | 1402 | 1 |
| `    def _format_pr_digest(` | 4695 | 1 |
| `    def _build_weekly_summary(` | 6119 | 1 |

```python
# MODIFY at `    async def report_stale_pull_requests(self) -> Dict[str, Any]:`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/bots/github_reviewer.py:4763; grep -cF).
# REPLACE constructor retry scalar state:
self._weekly_retry_tasks: Dict[str, asyncio.Task[None]] = {}
self._weekly_retry_attempts: Dict[str, int] = {}

async def _report_stale_pull_requests_for(self, repository: str) -> Dict[str, Any]:
    """Run the existing stale-PR report body for one repository."""
    # FILL IN: preserve layout/filtering and pass repository to calls/formatters (AC18).
    ...

async def _today_pr_for(self, repository: str, window_hours: int) -> Dict[str, Any]:
    """Run the existing open-PR digest body for one repository and window."""
    # FILL IN: retain silent empty output, open-only filtering and chunking (AC18/19).
    ...

async def _report_weekly_activity_for(self, repository: str) -> Dict[str, Any]:
    """Run weekly statistics, deferral and rendering for one repository."""
    # FILL IN: preserve independent stats failures/partial data; key retries by slug (AC18/21).
    ...

@schedule_daily_report
async def report_stale_pull_requests(self) -> Dict[str, Any]:
    """Report watched repositories in order and return the primary result plus optional map."""
    # FILL IN: contain per-repository errors; add by_repository only for multi-repo (AC18-20).
    ...

@schedule_daily_report
async def today_pr(self, window_hours: Optional[int] = None) -> Dict[str, Any]:
    """Report each watched repository using the existing default window."""
    # FILL IN: resolve window and iterate _today_pr_for; preserve legacy result (AC18-20).
    ...

@schedule_weekly_report
async def report_weekly_activity(self) -> Dict[str, Any]:
    """Report weekly activity per watched repository with independent failures."""
    # FILL IN: iterate _report_weekly_activity_for; never retarget self.repository (AC18-20).
    ...

def _defer_weekly_report(
    self, exc: StatsNotReadyError, *, repository: Optional[str] = None
) -> Dict[str, Any]:
    """Schedule a bounded retry for one repository, defaulting to the primary."""
    # FILL IN: counters/tasks by lower-case slug; deferred run invokes only its _for helper (AC21).
    ...

async def _shutdown_weekly_retry(self) -> None:
    """Cancel and await all pending weekly retries and clear counters."""
    # FILL IN: preserve cancellation handling for every tracked task (AC21).
    ...

# ADD keyword-only repository: Optional[str] = None to _format_pr_digest,
# _format_stale_prs_digest, _format_today_prs_digest and _build_weekly_summary.
# Preserve all other parameters/return annotations from the verified signatures below.
# FILL IN: use repository or self.repository for headings, summary identity and call forwarding.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` (MODIFY)

This file does not exist on the current base: TASK-6379 creates it. Planned prerequisite anchor: `"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""` (one occurrence required after dependencies land). Verify that exact line and append the module tests without replacing earlier tests. It is not claimed as a current source anchor.

```python
# APPEND after verifying the TASK-6379 module docstring; retain all existing tests/imports.
@pytest.mark.asyncio
async def test_reports_send_one_message_per_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify reports send one message per repository."""
    # FILL IN: implement the exact test matrix below; bounded by M5 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_report_single_repository_shape_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify report single repository shape unchanged."""
    # FILL IN: implement the exact test matrix below; bounded by M5 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_report_failure_in_one_repository_does_not_stop_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify report failure in one repository does not stop others."""
    # FILL IN: implement the exact test matrix below; bounded by M5 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_weekly_retry_is_per_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify weekly retry is per repository."""
    # FILL IN: implement the exact test matrix below; bounded by M5 acceptance criteria.
    ...
```

**Why**: These are the spec-named regressions, colocated in its sole new test file. Complete bodies with fake I/O; no real GitHub, Jira, Telegram or LLM calls. Test execution must reach the production path under test, not only a stub that duplicates it.

### `packages/ai-parrot/tests/bots/test_github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `class _MinimalReviewer:` | 59 | 1 |
| `        self._wiki_warmup_task = None` | 104 | 1 |
| `    async def test_shutdown_cancels_the_armed_retry(self) -> None:` | 4606 | 1 |

```python
# MODIFY at `class _MinimalReviewer:`; occurrences: 1 (verified: packages/ai-parrot/tests/bots/test_github_reviewer.py:59; grep -cF).
# MODIFY _MinimalReviewer at the verified class anchor, preserving M3 wiki changes.
# FILL IN: initialize _weekly_retry_tasks/_weekly_retry_attempts and bind all three _for helpers,
# updated formatters and shutdown methods; preserve single-repository defaults (AC19/21).
# Migrate all scalar retry setup/assertions in the existing weekly stats tests to lower-case keys.

# RETAIN the verified test and its cancellation semantics:
async def test_shutdown_cancels_the_armed_retry(self) -> None:
    """Shutdown cancels and awaits every owned retry task."""
    # FILL IN: retain the existing one-repository case and cover multiple pending keys (AC21).
    ...

# FILL IN: tests of deferred execution observe _report_weekly_activity_for(repository),
# not the fan-out report_weekly_activity entry point (AC21).
# Preserve partial code-frequency fallback, spent-budget reset and management-chat routing checks.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Move the three report bodies into the declared _for helpers and iterate self.repositories in the decorated entry points — because each watched repository needs its own report while existing schedules remain attached once.
- [ ] Pass an optional repository keyword through digest/weekly-summary helpers, defaulting to the primary — because headings, metadata, logs and returns must describe the repository being reported.
- [ ] Preserve the primary result dictionary; add by_repository only when more than one repository is watched, with independent per-repository results — because legacy callers rely on existing top-level keys and the result must not contain itself.
- [ ] Replace retry scalar state with per-slug task/attempt dictionaries and have a deferred run call only _report_weekly_activity_for(repository) — because retrying one cold stats cache must not resend every report.
- [ ] Contain each ordinary report failure, preserve cancellation and current partial-stats/empty-report semantics, and cancel/await all retry tasks on shutdown — because best-effort reports must remain safely stoppable.
- [ ] Append the four M5 tests and migrate existing retry fixtures/assertions and stand-in helper bindings — because their old scalar assumptions would hide cross-repository interference.

## Acceptance Criteria

- [ ] **AC18** — `report_stale_pull_requests`, `today_pr` and `report_weekly_activity` send one message per watched repository, each headed with its repository.
- [ ] **AC19** — With one watched repository each report returns the same dict as today, without `by_repository`; with several it returns the primary's dict plus `by_repository`.
- [ ] **AC20** — A failure in one repository's report does not stop the other repositories.
- [ ] **AC21** — A deferred weekly retry re-runs only the repository whose stats were not ready, and shutdown cancels every pending retry.

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer.py -q`

## Test Specification

| Test | Required assertion / cases |
|---|---|
| `test_reports_send_one_message_per_repository` | each of the three reports sends per repository, with that repository in the header |
| `test_report_single_repository_shape_unchanged` | one watched repository → same dict as today, no `by_repository` key |
| `test_report_failure_in_one_repository_does_not_stop_others` | an error in one repository is recorded and the others still report |
| `test_weekly_retry_is_per_repository` | a deferred retry re-runs only the repository whose stats were not ready |

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6383
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: 77cd7a347ac5dc1b12f29d79cbe030d98dbec591
- Closed at (UTC): 2026-12-12T02:10:40+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
