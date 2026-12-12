# TASK-6382: Repository-pinned review tools and file-path confinement

**Feature**: FEAT-1014 - GitHubReviewer watches several repositories through its single multi-repo GitToolkit
**Spec**: `sdd/specs/multirepo-git-toolkit-agent.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6381
**Assigned-to**: unassigned
**Parallel**: true
**Parallelism notes**: TASK-6381 must land first because both tasks modify packages/ai-parrot/src/parrot/bots/github_reviewer.py and packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py; serialize overlapping writers in ID order.

## Context

Implement module M4 of the approved spec, retaining the legacy single-repository contract. See the module-specific acceptance criteria below.

## Scope

**Ladder**: R7 · reuses `ToolManager.clone` — verified: `packages/ai-parrot/src/parrot/tools/manager.py:3047`; `local_attributes` / `tool_manager_targets` — verified: `packages/ai-parrot/src/parrot/tools/context_bound.py:112`, `:94`; `pin_arguments` — verified: `github_reviewer.py:4277`; `_FULL_REVIEW_GIT_READ_TOOLS` — verified: `github_reviewer.py:146`. No argument pinning or file-path confinement API in the manager · est. ~90 LOC

- Lift the nested argument wrapper to module-level _pin_arguments and add _validate_review_file_path — because standard and full reviews must share exactly one pinning/path policy.
- Bind positional and keyword arguments against inspect.signature before forcing pins; validate effective path before invoking either Git file tool — because compare_pr_versions can fetch PR metadata before contents.
- Build _review_tool_manager by cloning, identifying tools by bound owner/method, removing all Git registrations in the copy and replacing only the nine audited reads with fresh pinned definitions — because clone shares original objects and in-place mutation would leak across reviews.
- Remove wiki/structural tools for non-primary repositories, then bind the cloned manager and all tool clients with local_attributes plus sync_tools around the existing self.ask call — because normal attribute assignment is not concurrency-safe.
- Apply the same wrapper to full-review audited Git file reads, skip attached wiki reads for non-primary reviews and preserve Jira-only pins — because the two review routes must enforce the same boundary.
- Update prompt guidance and add M4 unit cases plus both HTTP-mocked integration cases — because direct wrapper tests alone cannot prove real dispatch is confined and no HTTP request escapes.
- Update existing standard/full-review dispatch stand-ins with the primary repository and manager wiring needed by the production methods — because their old minimal state predates per-review isolation.

**NOT in scope**: toolkit registry/HTTP changes, ToolManager changes, RepoWikiCache changes, new dependencies, shared webhook route changes, or deployment-owned agents/ files. Implement only this module and its declared test/doc edits.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/github_reviewer.py` | MODIFY | Module implementation |
| `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer.py` | MODIFY | Scoped tests and fixture migration |
| `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py` | MODIFY | Scoped tests and fixture migration |

## Codebase Contract (Anti-Hallucination)

Verified at `d1e013b1159b1ffcc9fc4633832d0d82bd1a931f`. Spec anchor counts were rerun with `grep -cF`; current locations below supersede old spec line numbers. Recheck after prerequisites land.

### Verified Imports

```python
from __future__ import annotations
import asyncio
import functools
import inspect
from typing import Any, Dict
from parrot.tools.manager import ToolManager
from parrot.tools.context_bound import local_attributes, tool_manager_targets
from parrot.knowledge.wiki.structural.toolkit import CodeStructuralToolkit
from parrot.knowledge.wiki.toolkit import LLMWikiToolkit
from parrot_tools.gittoolkit import GitToolkit
import pytest
from unittest.mock import AsyncMock, MagicMock
from parrot.bots import github_reviewer
from parrot.bots.github_reviewer import GitHubReviewer
```

Production imports above are present in the reviewer/conf sources or their referenced definitions; standard-library imports are runtime-provided. pytest/unittest mocks are used by the existing reviewer tests; pytest, navconfig and Pydantic are declared in the workspace/package manifests. Imports of new symbols must wait for their owning prerequisite, not be treated as existing today.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:749` — `class GitHubReviewer(Agent)`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:2724` — `async def _ask_llm_for_review(self, *, payload: Dict[str, Any], ticket_key: str, ticket: Dict[str, Any], diff_text: str, diff_truncated: bool, diff_available: bool, use_wiki: bool=True) -> PRReviewResult`
- `packages/ai-parrot/src/parrot/bots/github_reviewer.py:4359` — `async def _ask_llm_for_full_review(self, context: 'FullReviewContext') -> FullPRReview`
- `packages/ai-parrot/src/parrot/tools/manager.py:3047` — `def clone(self, *, include_search_tool: bool=False) -> 'ToolManager'`
- `packages/ai-parrot/src/parrot/tools/manager.py:1529` — `def get_tools(self) -> Dict[str, Any]`
- `packages/ai-parrot/src/parrot/tools/manager.py:1560` — `def remove_tool(self, tool_name: str) -> None`
- `packages/ai-parrot/src/parrot/tools/manager.py:957` — `def register_tool(self, tool: Union[dict, ToolDefinition, AbstractTool]=None, name: str=None, description: str=None, input_schema: Dict[str, Any]=None, function: Callable=None) -> None`
- `packages/ai-parrot/src/parrot/tools/context_bound.py:112` — `def local_attributes(*targets: Tuple[Any, Tuple[str, ...]]) -> Iterator[None]`
- `packages/ai-parrot/src/parrot/tools/context_bound.py:94` — `def tool_manager_targets(bot: Any) -> List[Tuple[Any, Tuple[str, ...]]]`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:2672` — `async def get_file_content_at_ref(self, path: str, ref: str, repository: Optional[str]=None, start_line: Optional[int]=None, end_line: Optional[int]=None) -> 'FileContentResult'`
- `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py:2840` — `async def compare_pr_versions(self, pr_number: int, path: str, repository: Optional[str]=None) -> 'CompareVersionsResult'`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:59` — `class _MinimalReviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer.py:268` — `def _wire_reviewer(**overrides: Any) -> _MinimalReviewer`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:45` — `class _Reviewer()`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:93` — `async def _wiki_review_lease(self)`
- `packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py:235` — `class _DispatchReviewer()`

ToolManager.get_tools is annotated Dict but actually yields self._tools.values(); iterate it as an iterable, never call .values() on its result. ToolkitTool.bound_method.__self__ identifies ownership. remove_tool must precede register_tool(dict), which skips duplicate names. Copy schemas into fresh definitions; do not mutate a shared tool or its callable. ContextBoundAttribute exists on AbstractBot and AbstractClient; concurrency tests must use those real descriptors, not ordinary attributes on MagicMock. Pinned plain definitions retain clone-level guardrails/execution policy. Leave toolkit HTTP internals unchanged. Scope amendment approved by Jesus Lara on 2026-12-12 after the task-time fixture audit: update test_github_reviewer_pr_review.py in M1/M3/M4 and assign existing test_github_reviewer.py fixture migration to the module that changes each contract. This explicitly extends the spec edit-site ownership for tests only; production scope is unchanged.

### Does NOT Exist

- `GitHubReviewer._review_tool_manager` — absent at verification; introduced by this module or explicitly outside scope.
- `_pin_arguments (module-level)` — absent at verification; introduced by this module or explicitly outside scope.
- `_validate_review_file_path` — absent at verification; introduced by this module or explicitly outside scope.
- `confine_path argument` — absent at verification; introduced by this module or explicitly outside scope.
- `ToolManager argument-pinning API` — absent at verification; introduced by this module or explicitly outside scope.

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
    },
    {
      "path": "packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._ask_llm_for_review",
    "sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._ask_llm_for_full_review",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.clone",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.get_tools",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.remove_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_tool",
    "sym:packages/ai-parrot/src/parrot/tools/context_bound.py#local_attributes",
    "sym:packages/ai-parrot/src/parrot/tools/context_bound.py#tool_manager_targets",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.get_file_content_at_ref",
    "sym:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py#GitToolkit.compare_pr_versions",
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

1. Lift the nested argument wrapper to module-level _pin_arguments and add _validate_review_file_path — because standard and full reviews must share exactly one pinning/path policy.
2. Bind positional and keyword arguments against inspect.signature before forcing pins; validate effective path before invoking either Git file tool — because compare_pr_versions can fetch PR metadata before contents.
3. Build _review_tool_manager by cloning, identifying tools by bound owner/method, removing all Git registrations in the copy and replacing only the nine audited reads with fresh pinned definitions — because clone shares original objects and in-place mutation would leak across reviews.
4. Remove wiki/structural tools for non-primary repositories, then bind the cloned manager and all tool clients with local_attributes plus sync_tools around the existing self.ask call — because normal attribute assignment is not concurrency-safe.
5. Apply the same wrapper to full-review audited Git file reads, skip attached wiki reads for non-primary reviews and preserve Jira-only pins — because the two review routes must enforce the same boundary.
6. Update prompt guidance and add M4 unit cases plus both HTTP-mocked integration cases — because direct wrapper tests alone cannot prove real dispatch is confined and no HTTP request escapes.
7. Update existing standard/full-review dispatch stand-ins with the primary repository and manager wiring needed by the production methods — because their old minimal state predates per-review isolation.

The two `response = await self.ask(` occurrences are disambiguated by the enclosing method: change only `_ask_llm_for_review` at line 2724 (call at 2776), preserving `_llm_summarize_weekly` (call at 6410). Inside the selected call, the verified surrounding lines are `question=question`, `structured_output=PRReviewResult`, and `max_iterations=self.max_review_tool_calls + 1`.

### `packages/ai-parrot/src/parrot/bots/github_reviewer.py` (MODIFY)

| Verbatim anchor | Current lines | Occurrences (`grep -cF`) |
|---|---|---|
| `    async def _ask_llm_for_review(` | 2724 | 1 |
| `            response = await self.ask(` | 2776, 6410 | 2 |
| `        def pin_arguments(method: Any, pins: Dict[str, Any]) -> Any:` | 4379 | 1 |
| `        def register_audited_tools(` | 4391 | 1 |
| `        def register_attached_wiki_reads() -> None:` | 4429 | 1 |
| `When reviewing the PR diff, you have three tools to pull additional` | 702 | 1 |
| `from parrot.tools.manager import ToolManager` | 88 | 1 |

```python
# MODIFY at `    async def _ask_llm_for_review(`; occurrences: 1 (verified: packages/ai-parrot/src/parrot/bots/github_reviewer.py:2724; grep -cF).
# ADD beside the verified ToolManager import:
from parrot.tools.context_bound import local_attributes, tool_manager_targets

# ADD at module scope; remove the verified nested pin_arguments after wiring both callers.
def _validate_review_file_path(path: Any) -> str:
    """Return a safe repository-relative path unchanged, or raise ValueError."""
    # FILL IN: reject non-string/empty/absolute paths, empty/dot/dot-dot components,
    # backslash, percent, question/hash, ASCII controls and DEL; never normalize (AC29).
    ...

def _pin_arguments(method: Any, pins: Dict[str, Any], *, confine_path: bool = False) -> Any:
    """Force audited arguments and optionally validate the effective file path before dispatch."""
    signature = inspect.signature(method)
    forced = {name: value for name, value in pins.items() if name in signature.parameters}

    @functools.wraps(method)
    async def pinned(*args: Any, **kwargs: Any) -> Any:
        # FILL IN: bind positional/keyword inputs, force pins without duplicate arguments,
        # validate the bound path when requested, then await the method (AC13/17/29).
        ...

    return pinned

# ADD to GitHubReviewer:
def _review_tool_manager(self, repository: str) -> ToolManager:
    """Clone the manager, replace Git tools with pinned audited reads, and filter foreign wiki tools."""
    manager = self.tool_manager.clone()
    # FILL IN: identify toolkit owners, remove before registering fresh definitions (AC14/15/16).
    # File confinement is selected by audited Git method identity/name for both file-read tools.
    return manager

# MODIFY only the self.ask call within _ask_llm_for_review (not _llm_summarize_weekly):
repo = payload.get("repository") or self.repository
with local_attributes(*tool_manager_targets(self)):
    self.tool_manager = self._review_tool_manager(repo)
    self.sync_tools()
    response = await self.ask(
        question=question,
        structured_output=PRReviewResult,
        max_iterations=self.max_review_tool_calls + 1,
    )

# FILL IN: in full-review register_audited_tools call _pin_arguments with confine_path=True
# for Git get_file_content_at_ref / compare_pr_versions; keep Jira pins without path policy (AC29).
# FILL IN: guard register_attached_wiki_reads by context.repository being primary (AC15).
# FILL IN: extend Tool Use Guide with pinning, restricted filenames and diff-only continuation;
# add question guidance when primary wiki tools are unavailable to a non-primary review (AC13/15/29).
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### `packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py` (MODIFY)

This file does not exist on the current base: TASK-6379 creates it. Planned prerequisite anchor: `"""Multi-repository GitHubReviewer regression tests (FEAT-1014)."""` (one occurrence required after dependencies land). Verify that exact line and append the module tests without replacing earlier tests. It is not claimed as a current source anchor.

```python
# APPEND after verifying the TASK-6379 module docstring; retain all existing tests/imports.
@pytest.mark.asyncio
async def test_review_manager_pins_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager pins repository."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_review_file_paths_rejected_before_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review file paths rejected before dispatch."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_review_file_paths_preserve_safe_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review file paths preserve safe names."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_review_manager_drops_non_read_git_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager drops non read git tools."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_review_manager_drops_wiki_tools_for_non_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review manager drops wiki tools for non primary."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_ask_runs_on_review_manager_and_restores_shared(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify ask runs on review manager and restores shared."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_concurrent_reviews_keep_their_own_repository(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify concurrent reviews keep their own repository."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_full_review_skips_wiki_reads_for_non_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify full review skips wiki reads for non primary."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_webhook_review_of_second_repository_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify webhook review of second repository end to end."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
    ...

@pytest.mark.asyncio
async def test_review_file_request_confinement_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify review file request confinement end to end."""
    # FILL IN: implement the exact test matrix below; bounded by M4 acceptance criteria.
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
# MODIFY _MinimalReviewer / _wire_reviewer and specialized tool-loop fixtures.
_review_tool_manager = GitHubReviewer._review_tool_manager
# FILL IN: provide a real ToolManager(include_search_tool=False), controlled Git read tools,
# and a sync_tools stand-in that points the fake client at the active manager (AC13-16).
# Preserve max-iterations, cap telemetry, response extraction and failure-path assertions.
# Never stub _ask_llm_for_review in tests intended to exercise its production behavior.
# Use real ContextBoundAttribute owners for the new concurrency tests in the multirepo file;
# ordinary attributes on a MagicMock are only suitable for non-concurrent legacy fixtures.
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
# MODIFY _DispatchReviewer.__init__ at its verified class anchor:
self.repository = REPO
self._repository_lc = REPO.lower()
# FILL IN: adapt the existing isolated-dispatch fixture only where M4 now reads primary
# identity; retain its real ToolManager, _ReadToolkit and fake AbstractClient (AC15/17/29).
# Preserve sealed allowlist, cleanup, immutable shared-manager and provider-isolation assertions.
# Do not weaken dispatch tests by replacing _ask_llm_for_full_review with a stub.
```

**Why**: This block fixes the approved interface and wiring while leaving bounded behavior/test details to the executor. Modify only the selected methods/sections; preserve surrounding implementation.

### FILL IN checklist

- [ ] Lift the nested argument wrapper to module-level _pin_arguments and add _validate_review_file_path — because standard and full reviews must share exactly one pinning/path policy.
- [ ] Bind positional and keyword arguments against inspect.signature before forcing pins; validate effective path before invoking either Git file tool — because compare_pr_versions can fetch PR metadata before contents.
- [ ] Build _review_tool_manager by cloning, identifying tools by bound owner/method, removing all Git registrations in the copy and replacing only the nine audited reads with fresh pinned definitions — because clone shares original objects and in-place mutation would leak across reviews.
- [ ] Remove wiki/structural tools for non-primary repositories, then bind the cloned manager and all tool clients with local_attributes plus sync_tools around the existing self.ask call — because normal attribute assignment is not concurrency-safe.
- [ ] Apply the same wrapper to full-review audited Git file reads, skip attached wiki reads for non-primary reviews and preserve Jira-only pins — because the two review routes must enforce the same boundary.
- [ ] Update prompt guidance and add M4 unit cases plus both HTTP-mocked integration cases — because direct wrapper tests alone cannot prove real dispatch is confined and no HTTP request escapes.
- [ ] Update existing standard/full-review dispatch stand-ins with the primary repository and manager wiring needed by the production methods — because their old minimal state predates per-review isolation.

## Acceptance Criteria

- [ ] **AC13** — During a webhook review or `/review_pr`, a model tool call reaches `GitToolkit` with the PR's repository whatever `repository` the model sent or omitted. File-path confinement applies to standard and full reviews as specified in AC29.
- [ ] **AC14** — During those reviews the model sees only the nine tools of `_FULL_REVIEW_GIT_READ_TOOLS` from `GitToolkit`.
- [ ] **AC15** — In a review of a non-primary repository the model sees no wiki or code-structure tool, in both the standard and the full review.
- [ ] **AC16** — The shared tool manager is unchanged after a review, and two concurrent reviews of different repositories each keep their own pin.
- [ ] **AC17** — `_pin_arguments` has one definition used by both review paths.
- [ ] **AC29** — In standard and full reviews, both `get_file_content_at_ref` and `compare_pr_versions` use the shared path validator via `_pin_arguments(..., confine_path=True)`. Every input rejected by M4's path policy fails before invoking the toolkit, including positional calls and percent- encoded traversal. Safe paths remain unchanged. HTTP-mocked integration tests demonstrate that rejected inputs send no request and accepted requests stay under the pinned repository. Tool guidance documents the restricted filenames and never offers an unguarded retry.

- [ ] No changes beyond the declared files; preserve AC25/AC26 scope. Complete all blueprint gaps and run the task validation commands.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_multirepo.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer.py -q`
- `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src pytest packages/ai-parrot/tests/bots/test_github_reviewer_pr_review.py -q`

## Test Specification

| Test | Required assertion / cases |
|---|---|
| `test_review_manager_pins_repository` | a model call that omits or changes `repository` reaches the toolkit with the PR's repository |
| `test_review_file_paths_rejected_before_dispatch` | parameterize standard/full review, both file-read tools and positional/keyword wrapper calls; reject traversal, absolute paths, empty/dot components, backslashes, `%2e%2e`, `%252e%252e`, `%2f`, query/fragment delimiters and control characters before any toolkit invocation |
| `test_review_file_paths_preserve_safe_names` | both review paths and both file-read tools accept nested paths, dotfiles, spaces and Unicode unchanged while forcing the PR repository |
| `test_review_manager_drops_non_read_git_tools` | only the nine audited read tools of `GitToolkit` remain in the copy |
| `test_review_manager_drops_wiki_tools_for_non_primary` | wiki and structural tools are absent for a non-primary repository, present for the primary |
| `test_ask_runs_on_review_manager_and_restores_shared` | inside the call the bot and its client use the copy; afterwards the shared manager is unchanged |
| `test_concurrent_reviews_keep_their_own_repository` | two reviews of different repositories running concurrently each see their own pin |
| `test_full_review_skips_wiki_reads_for_non_primary` | the full review registers no wiki reads for a non-primary repository |
| `test_webhook_review_of_second_repository_end_to_end` | Delivery through the standard review uses the second repository for toolkit reads, model dispatch and posted comment; fake all external calls. |
| `test_review_file_request_confinement_end_to_end` | Real ToolManager dispatch and GitToolkit with HTTP mocked: invalid paths send zero requests; valid comparison reads remain below the pinned repository for both review modes. |

Path matrix: non-string, empty string, absolute path, empty component, `.`/`..`, backslash, `%2e%2e`, `%252e%252e`, `%2f`, `?`, `#`, U+0000–U+001F and DEL. Safe matrix: nested paths, dotfiles, spaces and Unicode, all unchanged. Cross product: standard/full review, both file tools, positional/keyword wrapper invocations. Assert zero toolkit calls for invalid paths and zero HTTP requests through real dispatch; valid compare requests must stay in the pinned repository for both base and head. Test manager restoration on success and exception and concurrent reviews with real context-bound attributes.

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug multirepo-git-toolkit-agent --feature-id FEAT-1014`, never directly on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/multirepo-git-toolkit-agent.json`.
3. Reverify this contract, including prerequisite-created test anchors, before implementation. Stop on undeclared scope or missing anchors.
4. Implement only declared files, complete every FILL IN item, and run narrow validation with both source roots on PYTHONPATH. Save logs under `artifacts/logs/FEAT-1014/`.
5. Commit only task implementation files. Finalize using `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD; let it own completion notes and the active-to-completed move.

## Completion Note


- Task: TASK-6382
- Feature: multirepo-git-toolkit-agent
- Implementation SHA: 2d5219ef8baae292bf2e695d83fd33b734ef02cc
- Closed at (UTC): 2026-12-12T01:54:57+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: n/a · Tokens: n/a |
