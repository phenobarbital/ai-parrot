---
id: F016
query_id: Q024
type: read
intent: "Resolve the four code questions left open by the proposal: webhook-review tool binding, tool_prefix per instance, wiki-cache refresh and eviction, live deployment definition."
executed_at: 2026-12-11T20:30:00Z
duration_ms: 0
parent_id: F009
depth: 2
---

# F016 — Follow-up reads that close the proposal's code questions (read from origin/dev)

## Summary

(1) The webhook review and `/review_pr` both end in `_ask_llm_for_review`, which calls `self.ask(...)`
with the agent's own ToolManager: the whole GitToolkit, unpinned. The question text names
`<repository>#<pr>`, but the three context tools are documented without a `repository` argument, so a
model call that omits it reads the toolkit's default repository. For a `/review_pr` of a foreign
repository that is already wrong today. (2) `AbstractToolkit.__init__` never reads `tool_prefix` from
its kwargs; it is a class attribute. (3) `RepoWikiCache` takes an optional `clone_branch` (unset by
default, so each clone follows its repository's default branch), refreshes under a per-slug lock, and
evicts least-recently-used unlocked entries above one total cap while keeping the entry just refreshed.
(4) `/agents/*` is gitignored: the `ParrotReviewer` subclass in `agents/backup/git.py` is local
deployment code, outside the repository; `app.py` and `appauto.py` only register the webhook route.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 2622-2678
  symbol: `GitHubReviewer._ask_llm_for_review`
  excerpt: |
    question = (
        f"Review pull request {payload.get('repository')}#"
        f"{payload.get('pr_number')} against Jira ticket {ticket_key}.\n\n"
    ...
    response = await self.ask(
        question=question,
        structured_output=PRReviewResult,
        max_iterations=self.max_review_tool_calls + 1,
    )

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 3424-3424
  symbol: `GitHubReviewer.strict_review_pull_request (model call)`
  excerpt: |
    result = await self._ask_llm_for_review(

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 3684-3684
  symbol: `GitHubReviewer.review_pr (dispatch)`
  excerpt: |
    outcome = await self.strict_review_pull_request(payload)

- path: `packages/ai-parrot/src/parrot/tools/toolkit.py`
  lines: 366-413
  symbol: `AbstractToolkit.__init__ (full body)`
  excerpt: |
    self.return_direct = kwargs.get("return_direct", self.return_direct)
    self.base_url = kwargs.get("base_url", self.base_url)
    self.credential_provider = kwargs.get("credential_provider", self.credential_provider)
    ...
    self._init_kwargs = dict(kwargs)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`
  lines: 101-111
  symbol: `RepoWikiCache.__init__`
  excerpt: |
    max_bytes: int = 5 * 1024**3,
    clone_branch: Optional[str] = None,
    clone_depth: Optional[int] = None,

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`
  lines: 393-438
  symbol: `RepoWikiCache._evict_if_needed`
  excerpt: |
    """Evict unlocked least-recently-used cache entries above the size cap.
    ...
    for _last_used, slug, size in sorted(entries):
        if total <= self.max_bytes:
            break
        if slug == keep:
            continue

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 918-920
  symbol: `GITHUB_REVIEW_CLONE_BRANCH`
  excerpt: |
    GITHUB_REVIEW_CLONE_BRANCH: str | None = config.get("GITHUB_REVIEW_CLONE_BRANCH", fallback=None)
    GITHUB_REVIEW_CLONE_DEPTH: int | None = config.getint("GITHUB_REVIEW_CLONE_DEPTH", fallback=None)
    GITHUB_REVIEW_CACHE_MAX_BYTES: int = config.getint("GITHUB_REVIEW_CACHE_MAX_BYTES", fallback=5 * 1024**3)

- path: `.gitignore`
  lines: 297-297
  symbol: `/agents/*`
  excerpt: |
    /agents/*

- path: `app.py`
  lines: 290-293
  symbol: `GitHubReviewer.setup_webhook_route (call site)`
  excerpt: |
    GitHubReviewer.setup_webhook_route(self.app)
    if GitHubReviewer is not None else None

## Notes

- `tool_prefix` matches in `toolkit.py` are lines 276, 278, 285, 287, 579, 590, 592, 637, 744 — none
  inside `__init__`. An instance attribute could still be assigned after construction, before tools
  are generated; no code does that for GitToolkit.
- That each clone follows its repository's default branch when `clone_branch` is unset is inferred
  from the argument being passed straight to `clone_repo` / `pull_repo`; the git command line itself
  was not read.
- With `GITHUB_REVIEW_CLONE_BRANCH` set, every watched repository must have a branch of that name.
- The unpinned `self.ask` also exposes the toolkit's write tools to the review model. That predates
  this proposal and is not specific to multi-repo.
