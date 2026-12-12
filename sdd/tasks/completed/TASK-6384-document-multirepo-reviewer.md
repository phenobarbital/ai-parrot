# TASK-6384: Documentation — wiki/integrations/github-reviewer.md

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6379, TASK-6380, TASK-6381, TASK-6382, TASK-6383
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: TASK-6379 supplies documented repositories and allowlist; TASK-6380 supplies documented webhook object-identity claims; TASK-6381 supplies documented per-repository wiki planes; TASK-6382 supplies documented pinned and path-confined tools; TASK-6383 supplies documented reports and retry results; only the existing wiki page is modified.

## Context

Implement module M6 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R6 · reuses existing section "Watching multiple repositories" — verified: `wiki/integrations/github-reviewer.md:879` · est. 0 LOC

- Use sdd/templates/techwiki-page.md to retain Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections — because techwiki publishes those fields and links.
- Rewrite Watching multiple repositories with a complete subclass example passing GITHUB_REVIEW_REPOSITORIES explicitly; describe separate reviewers for distinct credentials, Jira projects or chats — because the base class intentionally does not read the setting.
- Update introduction, configuration, local wiki, tool-assisted review and report sections with the implemented behavior — because stale single-repository guidance would otherwise contradict the new API.
- Document first-attached object ownership even with equal agent ids, cache-key collision rejection, branch/cap constraints, primary-only wiki tools and file-name restrictions — because these affect deployment and review coverage.
- Link GitHubReviewer through ref:parrot.bots.github_reviewer and run the spec-scoped techwiki check — because API links must resolve through the supported generated reference contract.

**NOT in scope**: toolkit registry/HTTP changes, ToolManager changes, RepoWikiCache changes, new dependencies, shared webhook route changes, or deployment-owned agents/ files. Implement only this module and its declared test/doc edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/integrations/github-reviewer.md` | MODIFY | Existing technical wiki page |

## Codebase Contract (Anti-Hallucination)

Verified at `d1e013b1159b1ffcc9fc4633832d0d82bd1a931f`. Spec anchor counts were rerun with `grep -cF`; current locations below supersede old spec line numbers. Recheck after prerequisites land.

### Verified Imports

```python
from typing import Any
from parrot.bots.github_reviewer import GitHubReviewer
from parrot.conf import GITHUB_REVIEW_REPOSITORY
# Provided by TASK-6379, not present on the current base:
from parrot.conf import GITHUB_REVIEW_REPOSITORIES
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:1007` — `def __init__(self, repository: str, *, jira_project: str='NAV', sdd_feature_prefix: str='FEAT', enable_sdd_spec_fallback: bool=True, max_spec_scan_files: int=500, alert_chat_ids: Optional[List[ChatId]]=None, public_channel_id: Optional[ChatId]=None, management_chat_id: Optional[ChatId]=None, webhook_public_url: Optional[str]=None, webhook_secret: Optional[str]=None, stale_after_hours: int=24, max_diff_bytes: int=50000, max_ticket_bytes: int=20000, silent_weeks_threshold: int=3, top_n_contributors: int=10, use_llm_summary: bool=False, max_review_tool_calls: Optional[int]=None, min_check_pass_ratio: Optional[float]=None, require_checks: Optional[bool]=None, google_api_key: Optional[str]=None, **kwargs: Any) -> None`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4763` — `async def report_stale_pull_requests(self) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4864` — `async def today_pr(self, window_hours: Optional[int]=None) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:6525` — `async def report_weekly_activity(self) -> Dict[str, Any]`

Exactly one documentation task. Update the existing page; do not create a second page or edit the deployment-owned agents/ tree. GITHUB_REVIEW_REPOSITORIES is provided by TASK-6379. A copy-pasteable subclass can import the setting after that prerequisite lands. Preserve current authentication troubleshooting added since the spec was authored. The module reference uses ref:parrot.bots.github_reviewer, not a class-qualified ref target.

### Does NOT Exist

- `Automatic watched-list consumption by the GitHubReviewer base class` — absent at verification; introduced by this module or explicitly outside scope.
- `Per-repository credentials, Jira projects or chats in one reviewer` — absent at verification; introduced by this module or explicitly outside scope.
- `Secondary model-callable wiki toolkits` — absent at verification; introduced by this module or explicitly outside scope.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/integrations/github-reviewer.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.report_stale_pull_requests",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.today_pr",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer.report_weekly_activity"
  ]
}
```

## Implementation Notes

Use async I/O and self.logger. Preserve existing authentication changes and unrelated behavior. Retain the approved signatures and public surface. Fill blueprint gaps during implementation; completed files must contain no placeholders. No dependency manifest edits or global fixture changes. Format changed Python with black and lint with ruff.

## Implementation Blueprint

### Steps (in order)

1. Use sdd/templates/techwiki-page.md to retain Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections — because techwiki publishes those fields and links.
2. Rewrite Watching multiple repositories with a complete subclass example passing GITHUB_REVIEW_REPOSITORIES explicitly; describe separate reviewers for distinct credentials, Jira projects or chats — because the base class intentionally does not read the setting.
3. Update introduction, configuration, local wiki, tool-assisted review and report sections with the implemented behavior — because stale single-repository guidance would otherwise contradict the new API.
4. Document first-attached object ownership even with equal agent ids, cache-key collision rejection, branch/cap constraints, primary-only wiki tools and file-name restrictions — because these affect deployment and review coverage.
5. Link GitHubReviewer through ref:parrot.bots.github_reviewer and run the spec-scoped techwiki check — because API links must resolve through the supported generated reference contract.

### `wiki/integrations/github-reviewer.md` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `## Watching multiple repositories` | 879 | 1 |
| `The agent reads its configuration from environment variables (via` | 205 | 1 |
| `## Codebase context (local clone + wiki)` | 290 | 1 |
| `## Tool-Assisted Review` | 958 | 1 |
| `## Weekly activity report` | 1020 | 1 |
| `## Purpose` | 8 | 1 |
| `## Public API` | 16 | 1 |

```markdown
<!-- MODIFY at `## Watching multiple repositories`; occurrences: 1 (verified: wiki/integrations/github-reviewer.md:879; grep -cF). -->
## Watching multiple repositories

One reviewer can watch a primary repository plus additional repositories reachable
with the same credential. A deployment subclass passes the configured watched list.

Example to place in a Python code fence on the page:
    from typing import Any
    from parrot.bots.github_reviewer import GitHubReviewer
    from parrot.conf import GITHUB_REVIEW_REPOSITORY, GITHUB_REVIEW_REPOSITORIES

    class TeamReviewer(GitHubReviewer):
        """Review the repositories configured for one deployment."""

        def __init__(self, **kwargs: Any) -> None:
            if not GITHUB_REVIEW_REPOSITORY:
                raise ValueError("Set GITHUB_REVIEW_REPOSITORY to the primary owner/name")
            kwargs.setdefault("repository", GITHUB_REVIEW_REPOSITORY)
            kwargs.setdefault("repositories", GITHUB_REVIEW_REPOSITORIES)
            super().__init__(**kwargs)

FILL IN: explain deployment registration using the existing page's setup, and retain
separate reviewers for distinct credentials, Jira projects or chats. No deployment file changes.

FILL IN: document first-attached instance claims, identical-agent-id behavior,
case-insensitive deduplication and cache-key collision rejection, including
acme-tools/service versus acme/tools-service.

FILL IN: update the existing intro/configuration/wiki/tool/report sections:
- Shared cache capacity and optional shared clone branch name.
- Per-repository prompt context, primary-only model wiki/structural tools.
- Nine audited Git reads pinned to the PR repository in standard and full reviews.
- Both file tools reject traversal, URL delimiters, encoded paths and control characters;
  unsupported filenames containing percent, question/hash or backslash continue diff-only.
- Per-repository report messages, legacy single-repository return shape, by_repository
  only for several watched repositories, independent failures and repository-local retries.

FILL IN: retain template sections and resolve the public API link as
[GitHubReviewer](ref:parrot.bots.github_reviewer).
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Use sdd/templates/techwiki-page.md to retain Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related sections — because techwiki publishes those fields and links.
- [ ] Rewrite Watching multiple repositories with a complete subclass example passing GITHUB_REVIEW_REPOSITORIES explicitly; describe separate reviewers for distinct credentials, Jira projects or chats — because the base class intentionally does not read the setting.
- [ ] Update introduction, configuration, local wiki, tool-assisted review and report sections with the implemented behavior — because stale single-repository guidance would otherwise contradict the new API.
- [ ] Document first-attached object ownership even with equal agent ids, cache-key collision rejection, branch/cap constraints, primary-only wiki tools and file-name restrictions — because these affect deployment and review coverage.
- [ ] Link GitHubReviewer through ref:parrot.bots.github_reviewer and run the spec-scoped techwiki check — because API links must resolve through the supported generated reference contract.

## Acceptance Criteria

- [ ] **AC22** — `wiki/integrations/github-reviewer.md` documents the multi-repository mode (`parrot sdd techwiki check`).

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/multirepo-git-toolkit-agent.spec.md --root .`

## Test Specification

The spec-scoped techwiki validator must pass for the updated existing page. Check all six template sections, API module reference and coverage of spec §10. No new Python test file is needed.

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6384
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: f6fba2a14a7b0b258978a2c5ea8ab4a18cf1fec0
- Closed at (UTC): 2026-12-12T10:40:23+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
