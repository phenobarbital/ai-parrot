# TASK-6379: Watched repositories and command allowlists

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: No prerequisites: creates the shared multirepo tests and watched-set API; modifies reviewer, conf, the new multirepo test file and the two approved legacy fixture files. No shared external resource mutation.

## Context

Implement module M1 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R7 · reuses `_ensure_repository_allowed` — verified: `packages/ai-parrot/src/parrot/bots/github_reviewer.py:561`; `config.getlist` — verified: `packages/ai-parrot/src/parrot/conf.py:832`; cache key rule — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:159-160`. Nothing holds a watched set: Does NOT Exist `GitHubReviewer.repositories` · est. ~55 LOC

- Add the repositories keyword without changing the existing constructor keywords or authentication setup; validate all slugs, preserve primary-first configured spelling, and deduplicate by lower-cased slug — because legacy deployments must retain their defaults.
- Reject distinct watched slugs whose lower().replace("/", "-") keys collide before cache warm-up, listener registration or subscriptions, even with wiki disabled — because the existing disk layout is not injective.
- Add _watches, _canonical_repository and _command_allowlist; route both command preparation methods through the latter — because an explicit allowed_repositories attribute must override the watched set, including an explicit empty sequence.
- Add the list setting beside GITHUB_REVIEW_REPOSITORY, but do not read it inside the base reviewer — because deployment subclasses opt in independently.
- Create the declared multirepo test file with the eight M1 cases, exercising the real reviewer constructor with external initialization mocked — because a hand-populated stand-in would not test normalization or collision timing.
- Update the existing _MinimalReviewer and full-review _Reviewer stand-ins with single-repository watched state and real allowlist helper bindings — because their constructors bypass production initialization and command preparation now calls _command_allowlist.

**NOT in scope**: toolkit registry/HTTP changes, ToolManager changes, RepoWikiCache changes, new dependencies, shared webhook route changes, or deployment-owned agents/ files. Implement only this module and its declared test/doc edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | MODIFY | Module implementation |
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | Setting |
| `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` | CREATE | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py` | MODIFY | Scoped tests and fixture migration |

## Codebase Contract (Anti-Hallucination)

Verified at `d1e013b1159b1ffcc9fc4633832d0d82bd1a931f`. Spec anchor counts were rerun with `grep -cF`; current locations below supersede old spec line numbers. Recheck after prerequisites land.

### Verified Imports

```python
from __future__ import annotations
import re
from typing import Any, Optional, Sequence, Tuple
from navconfig import config
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot import conf
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1007` — `def __init__(self, repository: str, *, jira_project: str='NAV', sdd_feature_prefix: str='FEAT', enable_sdd_spec_fallback: bool=True, max_spec_scan_files: int=500, alert_chat_ids: Optional[List[ChatId]]=None, public_channel_id: Optional[ChatId]=None, management_chat_id: Optional[ChatId]=None, webhook_public_url: Optional[str]=None, webhook_secret: Optional[str]=None, stale_after_hours: int=24, max_diff_bytes: int=50000, max_ticket_bytes: int=20000, silent_weeks_threshold: int=3, top_n_contributors: int=10, use_llm_summary: bool=False, max_review_tool_calls: Optional[int]=None, min_check_pass_ratio: Optional[float]=None, require_checks: Optional[bool]=None, google_api_key: Optional[str]=None, **kwargs: Any) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:562` — `def _ensure_repository_allowed(repo: str, default: str, allowed: Optional[Sequence[str]]) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:3802` — `async def _prepare_review_pr(self, raw: str) -> PreparedCommand`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:3815` — `async def _prepare_pr_review(self, raw: str) -> PreparedCommand`
- `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py:138` — `def paths_for(self, repository: str) -> RepoCachePaths`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:59` — `class _MinimalReviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:268` — `def _wire_reviewer(**overrides: Any) -> _MinimalReviewer`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:45` — `class _Reviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:93` — `async def _wiki_review_lease(self)`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:235` — `class _DispatchReviewer()`

The constructor keeps _repository_lc as the lower-cased primary. _watched_list_configured is true only if the resulting set contains another slug. Bare string/non-string sequence entries must not be silently coerced. Reuse the spec regex; do not broaden the cache or toolkit contracts. Test stand-ins may reuse the patterns of _MinimalReviewer, but the constructor tests must invoke real GitHubReviewer.__init__. M1 owns watched-state and allowlist fixture changes; subsequent modules migrate their own contracts. Scope amendment approved by Jesus Lara on 2026-12-12 after the task-time fixture audit: update test_github_reviewer_pr_review.py in M1/M3/M4 and assign existing test_github_reviewer.py fixture migration to the module that changes each contract. This explicitly extends the spec edit-site ownership for tests only; production scope is unchanged.

### Does NOT Exist

- `GitHubReviewer.repositories` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._watches` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._canonical_repository` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._command_allowlist` — absent at verification; introduced by this module or explicitly outside scope.
- `GitHubReviewer._REPO_SLUG_RE` — absent at verification; introduced by this module or explicitly outside scope.
- `parrot.conf.GITHUB_REVIEW_REPOSITORIES` — absent at verification; introduced by this module or explicitly outside scope.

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
      "path": "packages/ai-parrot/src/parrot/conf.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#_ensure_repository_allowed",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._prepare_review_pr",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._prepare_pr_review",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py#RepoWikiCache.paths_for",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_MinimalReviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer.py#_wire_reviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_Reviewer",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_Reviewer._wiki_review_lease",
    "sym:packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py#_DispatchReviewer"
  ]
}
```

## Implementation Notes

Use async I/O and self.logger. Preserve existing authentication changes and unrelated behavior. Retain the approved signatures and public surface. Fill blueprint gaps during implementation; completed files must contain no placeholders. No dependency manifest edits or global fixture changes. Format changed Python with black and lint with ruff.

## Implementation Blueprint

### Steps (in order)

1. Add the repositories keyword without changing the existing constructor keywords or authentication setup; validate all slugs, preserve primary-first configured spelling, and deduplicate by lower-cased slug — because legacy deployments must retain their defaults.
2. Reject distinct watched slugs whose lower().replace("/", "-") keys collide before cache warm-up, listener registration or subscriptions, even with wiki disabled — because the existing disk layout is not injective.
3. Add _watches, _canonical_repository and _command_allowlist; route both command preparation methods through the latter — because an explicit allowed_repositories attribute must override the watched set, including an explicit empty sequence.
4. Add the list setting beside GITHUB_REVIEW_REPOSITORY, but do not read it inside the base reviewer — because deployment subclasses opt in independently.
5. Create the declared multirepo test file with the eight M1 cases, exercising the real reviewer constructor with external initialization mocked — because a hand-populated stand-in would not test normalization or collision timing.
6. Update the existing _MinimalReviewer and full-review _Reviewer stand-ins with single-repository watched state and real allowlist helper bindings — because their constructors bypass production initialization and command preparation now calls _command_allowlist.

### `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `        repository: str,` | 1009 | 1 |
| `        self._repository_lc = repository.lower()` | 1044 | 1 |
| `    allowed_repositories: Optional[Sequence[str]] = None` | 3800 | 1 |

```python
# MODIFY at `        repository: str,`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/bots/github_reviewer.py:1009; grep -cF).
# MODIFY existing GitHubReviewer; retain all unshown constructor options and body.
# At the verified repository argument, insert after the following *:
repositories: Optional[Sequence[str]] = None,
# Class-level additions:
_REPO_SLUG_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
# At constructor repository assignments, before startup work:
# FILL IN: normalize/deduplicate primary + extra slugs and reject cache-key collisions (AC1/2/27).
# Store self.repositories: Tuple[str, ...] and self._watched_list_configured.
# Keep self.repository and self._repository_lc as the primary, not the last iterated slug.

def _watches(self, repository: Any) -> bool:
    """Return whether a string names a watched repository, case-insensitively."""
    # FILL IN: delegate membership to canonical lookup (AC2).
    ...

def _canonical_repository(self, repository: Any) -> Optional[str]:
    """Return configured spelling for a watched slug, or None."""
    # FILL IN: reject non-string lookups without coercion (AC2).
    ...

def _command_allowlist(self) -> Optional[Sequence[str]]:
    """Use explicit class allowlist, then configured watched set, then unrestricted mode."""
    # FILL IN: distinguish None from an explicit empty allowlist (AC4).
    ...

# In both _prepare_review_pr and _prepare_pr_review replace the third argument:
_ensure_repository_allowed(repo, self.repository, self._command_allowlist())
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/src/parrot/conf.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `GITHUB_REVIEW_REPOSITORY: str \| None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)` | 856 | 1 |

```python
# MODIFY at `GITHUB_REVIEW_REPOSITORY: str | None = config.get("GITHUB_REVIEW_REPOSITORY", fallback=None)`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/conf.py:856; grep -cF).
# AFTER the verified GITHUB_REVIEW_REPOSITORY line:
# Further owner/name repositories watched beside the primary; empty means single-repository mode.
GITHUB_REVIEW_REPOSITORIES: list[str] = config.getlist("GITHUB_REVIEW_REPOSITORIES", fallback=[]) or []
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` (CREATE)

```python
"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""
from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer

WATCHED = ("acme/primary", "acme/second", "acme/third")

def test_single_repository_form_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify single repository form unchanged."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

def test_repositories_primary_first_and_deduped(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify repositories primary first and deduped."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

def test_malformed_slug_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify malformed slug rejected."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

def test_cache_key_collision_rejected_before_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify cache key collision rejected before startup."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

def test_cache_key_validation_preserves_case_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify cache key validation preserves case deduplication."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_command_allowlist_uses_watched_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify command allowlist uses watched list."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_command_allowlist_none_without_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify command allowlist none without list."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_explicit_allowed_repositories_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify explicit allowed repositories wins."""
    # FILL IN: implement the exact test matrix below; bounded by M1 acceptance criteria.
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
# MODIFY _MinimalReviewer.__init__ beside the existing repository assignments:
self.repositories = (self.repository,)
self._watched_list_configured = False
# Bind these real helpers on the existing stand-in class (provided by this task):
_watches = GitHubReviewer._watches
_canonical_repository = GitHubReviewer._canonical_repository
_command_allowlist = GitHubReviewer._command_allowlist
# FILL IN: keep existing explicit-allowlist tests and command preparation assertions (AC1/4).
# Do not replace assertions with mocked _command_allowlist results; exercise the real helper.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `class _Reviewer:` | 45 | 1 |
| `    async def _wiki_review_lease(self):  # noqa: ANN202 - test double` | 93 | 1 |
| `class _DispatchReviewer:` | 235 | 1 |

```python
# MODIFY at `class _Reviewer:`; occurrences: 1 (verified: packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:45; grep -cF).
# MODIFY _Reviewer.__init__ after self.repository = REPO:
self._repository_lc = self.repository.lower()
self.repositories = (self.repository,)
self._watched_list_configured = False
# Bind real M1 helpers alongside _prepare_pr_review on _Reviewer:
_watches = GitHubReviewer._watches
_canonical_repository = GitHubReviewer._canonical_repository
_command_allowlist = GitHubReviewer._command_allowlist
# FILL IN: preserve test_prepare_pr_review_grammar and its no-I/O assertions (AC4).
# Leave the lease stub signature for M3 and full-review dispatch setup for M4.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Add the repositories keyword without changing the existing constructor keywords or authentication setup; validate all slugs, preserve primary-first configured spelling, and deduplicate by lower-cased slug — because legacy deployments must retain their defaults.
- [ ] Reject distinct watched slugs whose lower().replace("/", "-") keys collide before cache warm-up, listener registration or subscriptions, even with wiki disabled — because the existing disk layout is not injective.
- [ ] Add _watches, _canonical_repository and _command_allowlist; route both command preparation methods through the latter — because an explicit allowed_repositories attribute must override the watched set, including an explicit empty sequence.
- [ ] Add the list setting beside GITHUB_REVIEW_REPOSITORY, but do not read it inside the base reviewer — because deployment subclasses opt in independently.
- [ ] Create the declared multirepo test file with the eight M1 cases, exercising the real reviewer constructor with external initialization mocked — because a hand-populated stand-in would not test normalization or collision timing.
- [ ] Update the existing _MinimalReviewer and full-review _Reviewer stand-ins with single-repository watched state and real allowlist helper bindings — because their constructors bypass production initialization and command preparation now calls _command_allowlist.

## Acceptance Criteria

- [ ] **AC1** — `GitHubReviewer(repository="o/a")` behaves as before: `repositories == ("o/a",)`, no watched list configured.
- [ ] **AC2** — `GitHubReviewer(repository="o/a", repositories=["o/b", "O/A"])` gives `repositories == ("o/a", "o/b")`; a malformed entry raises `ValueError`; distinct repositories with colliding cache keys are rejected as specified in AC27.
- [ ] **AC3** — `parrot.conf.GITHUB_REVIEW_REPOSITORIES` exists and is a list (empty by default); the base class does not read it.
- [ ] **AC4** — With a watched list, `/review_pr` and `/pr_review` refuse an unwatched repository with the existing "not enabled for this command" message; an explicit `allowed_repositories` wins; with neither, any repository is accepted.
- [ ] **AC27** — After case-insensitive deduplication, constructor validation rejects distinct watched repositories with the same `slug.lower().replace("/", "-")` cache key, naming both slugs in `ValueError`, before cache warm-up, listener registration or subscriptions. This holds with wiki enrichment enabled or disabled, and includes collisions between two additional repositories.

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py -q`

## Test Specification

| Test | Required assertion / cases |
|---|---|
| `test_single_repository_form_unchanged` | `repositories` omitted → `self.repositories == (repository,)`, no watched list configured |
| `test_repositories_primary_first_and_deduped` | primary first; case-insensitive duplicates dropped; configured spelling kept |
| `test_malformed_slug_rejected` | a non-`owner/name` entry or a non-string raises `ValueError` |
| `test_cache_key_collision_rejected_before_startup` | `acme-tools/service` and `acme/tools-service` raise `ValueError` naming both repositories before cache, listener or subscription work; parameterize wiki enabled/disabled and a primary/additional or additional/additional collision |
| `test_cache_key_validation_preserves_case_deduplication` | `acme/service` and `ACME/SERVICE` still deduplicate successfully; distinct non-colliding repositories remain valid |
| `test_command_allowlist_uses_watched_list` | with a watched list, `/review_pr` and `/pr_review` refuse an unwatched repository |
| `test_command_allowlist_none_without_list` | without a list and without `allowed_repositories`, any repository is accepted |
| `test_explicit_allowed_repositories_wins` | the class attribute overrides the watched list |

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6379
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: db3130f29847654a106b7b7f1b7ba50bc61ddc6b
- Closed at (UTC): 2026-12-12T00:52:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 354s · Tokens: 1773770 in / 9324 out |
