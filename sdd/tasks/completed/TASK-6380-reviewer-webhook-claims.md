# TASK-6380: Webhook admission, subscriptions and instance claims

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6379
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: TASK-6379 must land first because both tasks modify packages/ai-parrot/src/parrot/bots/github_reviewer.py and packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py; serialize overlapping writers in ID order. Consumes repositories and watched lookup helpers created by TASK-6379 through that dependency path.

## Context

Implement module M2 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R7 · reuses `GitToolkit.ensure_webhook` — verified: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:2476`; listener registry — verified: `github_reviewer.py:838`; same-class default agent ids — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1555-1574`. No claim registry: Does NOT Exist `WEBHOOK_REPOSITORIES_KEY` · est. ~55 LOC

- Add WEBHOOK_REPOSITORIES_KEY and claim watched slugs in _attach_webhook_listener before its first await — because two attached instances must not both acquire the same delivery.
- Store self as the registry value and compare owner is self; retain one listener on reattachment and log overlaps at ERROR with both agent ids — because equal agent ids do not imply equal objects.
- Implement _handles_webhook_for and replace only the repository guard in handle_hook_event — because events without a repository retain their existing handling and an absent app claim must fail closed.
- Move the current subscription body into _subscribe_webhook(repository), including the newly added _describe_webhook_denial diagnostics; iterate only owned watched repositories — because one failure must not stop other subscriptions.
- Append the seven M2 cases plus no-app and missing-repository coverage to the shared test file — because identity, idempotency and startup ordering need explicit assertions.
- Update existing webhook stand-ins with app=None or a real claim dictionary and the real admission helper — because bypassing the constructor must not bypass ownership checks.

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
from typing import Any, Dict, Optional
from parrot.core.hooks import HookEvent
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1614` — `async def _attach_webhook_listener(self) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1818` — `async def _ensure_webhook_subscription(self) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1868` — `async def handle_hook_event(self, event: HookEvent) -> Optional[Dict[str, Any]]`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:2486` — `async def ensure_webhook(self, webhook_url: str, repository: Optional[str]=None, secret: Optional[str]=None, events: Optional[List[str]]=None) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/abstract.py:1555` — `def _default_agent_id(self, name: Optional[str]=None) -> str`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:59` — `class _MinimalReviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:268` — `def _wire_reviewer(**overrides: Any) -> _MinimalReviewer`

Consumes self.repositories, _watches and _canonical_repository from TASK-6379. With no app, all watched repositories are handled. With an app, ownership is acquired only during attachment. Preserve hook startup and listener registration semantics. Do not edit the shared webhook route or navigator-eventbus. Claims govern webhook work only, not schedules. Scope amendment approved by Jesus Lara on 2026-12-12 after the task-time fixture audit: update test_github_reviewer_pr_review.py in M1/M3/M4 and assign existing test_github_reviewer.py fixture migration to the module that changes each contract. This explicitly extends the spec edit-site ownership for tests only; production scope is unchanged.

### Does NOT Exist

- `GitHubReviewer.WEBHOOK_REPOSITORIES_KEY` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._handles_webhook_for` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._subscribe_webhook` — absent at verification; introduced by this module or explicitly outside scope.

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
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._attach_webhook_listener",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._ensure_webhook_subscription",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.handle_hook_event",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.ensure_webhook",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot._default_agent_id",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_MinimalReviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_wire_reviewer"
  ]
}
```

## Implementation Notes

Use async I/O and self.logger. Preserve existing authentication changes and unrelated behavior. Retain the approved signatures and public surface. Fill blueprint gaps during implementation; completed files must contain no placeholders. No dependency manifest edits or global fixture changes. Format changed Python with black and lint with ruff.

## Implementation Blueprint

### Steps (in order)

1. Add WEBHOOK_REPOSITORIES_KEY and claim watched slugs in _attach_webhook_listener before its first await — because two attached instances must not both acquire the same delivery.
2. Store self as the registry value and compare owner is self; retain one listener on reattachment and log overlaps at ERROR with both agent ids — because equal agent ids do not imply equal objects.
3. Implement _handles_webhook_for and replace only the repository guard in handle_hook_event — because events without a repository retain their existing handling and an absent app claim must fail closed.
4. Move the current subscription body into _subscribe_webhook(repository), including the newly added _describe_webhook_denial diagnostics; iterate only owned watched repositories — because one failure must not stop other subscriptions.
5. Append the seven M2 cases plus no-app and missing-repository coverage to the shared test file — because identity, idempotency and startup ordering need explicit assertions.
6. Update existing webhook stand-ins with app=None or a real claim dictionary and the real admission helper — because bypassing the constructor must not bypass ownership checks.

### `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `    WEBHOOK_LISTENERS_KEY: str = "github_review_hook_listeners"` | 847 | 1 |
| `    async def _attach_webhook_listener(self) -> None:` | 1614 | 1 |
| `    async def _ensure_webhook_subscription(self) -> None:` | 1818 | 1 |
| `        if repo and repo.lower() != self._repository_lc:` | 1881 | 1 |

```python
# MODIFY at `    WEBHOOK_LISTENERS_KEY: str = "github_review_hook_listeners"`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/bots/github_reviewer.py:847; grep -cF).
# MODIFY GitHubReviewer beside WEBHOOK_LISTENERS_KEY:
WEBHOOK_REPOSITORIES_KEY: str = "github_review_hook_repositories"

async def _attach_webhook_listener(self) -> None:
    """Attach once and claim watched repositories by owning object identity before awaiting."""
    # FILL IN: preserve current hook lookup/start; claim lower-cased slugs with self (AC7/28).
    # Log competing objects at ERROR with both ids; identical-object reattachment is idempotent.
    ...

def _handles_webhook_for(self, repository: Any) -> bool:
    """Require watched membership and object-identity ownership; no app needs only membership."""
    # FILL IN: an absent app claim is not permission (AC28).
    ...

async def _ensure_webhook_subscription(self) -> None:
    """Subscribe every owned watched repository without blocking startup on one failure."""
    # FILL IN: preserve URL/toolkit no-op checks; iterate owned slugs (AC6).
    ...

async def _subscribe_webhook(self, repository: str) -> None:
    """Subscribe one repository with existing status and denial diagnostics."""
    # FILL IN: move current body, substitute repository in calls/logs, contain failure (AC6).
    ...

# REPLACE the verified handle_hook_event guard:
if repo and not self._handles_webhook_for(repo):
    return None
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` (MODIFY)

This file does not exist on the current base: TASK-6379 creates it. Planned prerequisite anchor: `"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""` (one occurrence required after dependencies land). Verify that exact line and append the module tests without replacing earlier tests. It is not claimed as a current source anchor.

```python
# APPEND after verifying the TASK-6379 module docstring; retain all existing tests/imports.
@pytest.mark.asyncio
async def test_hook_admits_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify hook admits watched repository."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_hook_drops_unwatched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify hook drops unwatched repository."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_subscription_covers_every_watched_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify subscription covers every watched repository."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_subscription_failure_does_not_stop_others(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify subscription failure does not stop others."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_overlap_first_instance_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify overlap first instance wins."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_overlap_same_agent_id_still_first_instance_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify overlap same agent id still first instance wins."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_same_instance_reattach_preserves_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify same instance reattach preserves claims."""
    # FILL IN: implement the exact test matrix below; bounded by M2 acceptance criteria.
    ...
```

**Why**: These are the spec-named regressions, colocated in its sole new test file. Complete bodies with fake I/O; no real GitHub, Jira, Telegram or LLM calls. Test execution must reach the production path under test, not only a stub that duplicates it.

### `packages/ai-parrot/tests/bots/test_github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `class _MinimalReviewer:` | 59 | 1 |
| `def _wire_reviewer(**overrides: Any) -> _MinimalReviewer:` | 268 | 1 |

```python
# MODIFY at `class _MinimalReviewer:`; occurrences: 1 (verified: packages/ai-parrot/tests/bots/test_github_reviewer.py:59; grep -cF).
# MODIFY existing _MinimalReviewer class and _wire_reviewer setup:
_handles_webhook_for = GitHubReviewer._handles_webhook_for
# Supply app=None for direct no-app tests; tests exercising attached routing use a real
# app mapping and acquire claims through _attach_webhook_listener, not fabricated agent ids.
# FILL IN: update only fixtures invoking the changed webhook methods (AC5-8/28).
# Preserve _StubEvent payload shape, single-repository admission and missing-repository behavior.
# When testing subscriptions, bind _subscribe_webhook as well as the public fan-out helper.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Add WEBHOOK_REPOSITORIES_KEY and claim watched slugs in _attach_webhook_listener before its first await — because two attached instances must not both acquire the same delivery.
- [ ] Store self as the registry value and compare owner is self; retain one listener on reattachment and log overlaps at ERROR with both agent ids — because equal agent ids do not imply equal objects.
- [ ] Implement _handles_webhook_for and replace only the repository guard in handle_hook_event — because events without a repository retain their existing handling and an absent app claim must fail closed.
- [ ] Move the current subscription body into _subscribe_webhook(repository), including the newly added _describe_webhook_denial diagnostics; iterate only owned watched repositories — because one failure must not stop other subscriptions.
- [ ] Append the seven M2 cases plus no-app and missing-repository coverage to the shared test file — because identity, idempotency and startup ordering need explicit assertions.
- [ ] Update existing webhook stand-ins with app=None or a real claim dictionary and the real admission helper — because bypassing the constructor must not bypass ownership checks.

## Acceptance Criteria

- [ ] **AC5** — A webhook delivery for any watched repository is reviewed; a delivery for an unwatched repository is dropped.
- [ ] **AC6** — The webhook is subscribed once per watched repository; a failing subscription does not stop the others and does not block startup.
- [ ] **AC7** — When two instances in one process watch the same repository, only the first to attach reviews and subscribes it; the later one logs an ERROR naming both agent ids and keeps its other repositories, including when both instances have identical agent ids (AC28).
- [ ] **AC8** — A delivery without a repository still passes the guard, as today.
- [ ] **AC28** — The claim registry stores the owning object and compares with `is self`, never `agent_id`. Two distinct instances sharing a default or explicit agent id do not share ownership; reattaching the identical object is idempotent. With an app, a missing claim does not permit webhook handling. Claim assignment occurs before an attachment await.

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer.py -q`

## Test Specification

| Test | Required assertion / cases |
|---|---|
| `test_hook_admits_watched_repository` | a delivery for a non-primary watched repository reaches `review_pull_request` |
| `test_hook_drops_unwatched_repository` | a delivery for any other repository returns `None` |
| `test_subscription_covers_every_watched_repository` | `ensure_webhook` is called once per watched repository |
| `test_subscription_failure_does_not_stop_others` | one failing repository is logged; the rest are subscribed |
| `test_overlap_first_instance_wins` | the later instance drops the shared repository, logs ERROR, and does not review or subscribe it |
| `test_overlap_same_agent_id_still_first_instance_wins` | two distinct instances with the same default or explicit `agent_id` share an app; only the first subscribes/reviews the overlapping repository; the second keeps non-overlapping claims |
| `test_same_instance_reattach_preserves_claims` | repeated attachment of the identical object preserves its claims and one listener registration without overlap errors; an unclaimed repository is not handled before attachment |

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6380
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: 0e133b8e5a1f0ccb9c441d3e2d9cf0264cc1ad3c
- Closed at (UTC): 2026-12-12T01:01:35+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 305s · Tokens: 2909986 in / 13268 out |
