---
id: F007
query_id: Q022
type: read
intent: "Read the repository wiki cache: is the on-disk clone keyed per repository, and does it reuse the toolkit credentials? (plus webhook listener fan-out from Q017)"
executed_at: 2026-12-11T19:05:00Z
duration_ms: 0
parent_id: FC-006  # lane id
depth: 1
merged_from: [FC-007]
---

# F007 — Shared infrastructure is already multi-repo: webhook fan-out and RepoWikiCache

## Summary

Two pieces under the reviewer are repository-keyed already. (1) One `GitHubWebhookHook` route per
process fans each delivery out to every registered reviewer's `handle_hook_event`; the per-agent guard
(FC-006) does the filtering, so several reviewer instances can share a route today. (2)
`RepoWikiCache` "maintain[s] a local clone and wiki plane for each reviewed repository":
`paths_for(repository)`, `ensure_fresh(repository)` and `read_lease(repository)` all take the slug, and
eviction is size-bounded across entries. It is the reviewer wrapper (`_refresh_wiki_context`,
`_start_wiki_refresh`) that restricts it to `self.repository`.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 862-868
  symbol: `GitHubReviewer.setup_webhook_route`
  excerpt: |
    Idempotent: subsequent calls return the existing hook stored in
    ``app[WEBHOOK_APP_KEY]``. Multiple agent instances share one hook
    and one route; each agent appends its
    :meth:`handle_hook_event` as a listener during
    :meth:`post_configure`, and the dispatcher fans every delivery
    out to all listeners. ``handle_hook_event`` already filters by
    ``payload.repository``, so cross-repo noise is dropped per agent.

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1530-1536
  symbol: `GitHubReviewer._attach_webhook_listener`
  excerpt: |
    listeners = self.app.setdefault(self.WEBHOOK_LISTENERS_KEY, [])
    if self.handle_hook_event not in listeners:
        listeners.append(self.handle_hook_event)

    # Start the hook exactly once per process, even when several
    # GitHubReviewer instances share the same route.

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`
  lines: 98-99
  symbol: `RepoWikiCache`
  excerpt: |
    class RepoWikiCache:
        """Maintain a local clone and wiki plane for each reviewed repository."""

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`
  lines: 138-159
  symbol: `RepoWikiCache.paths_for`
  excerpt: |
    def paths_for(self, repository: str) -> RepoCachePaths:
        """Resolve a bare owner/name repository to paths confined below the cache.
        ...
            raise ValueError("repository must be a bare owner/name slug")

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`
  lines: 181-182
  symbol: `RepoWikiCache.ensure_fresh`
  excerpt: |
    async def ensure_fresh(self, repository: str) -> Optional[RepoCachePaths]:
        """Refresh a repository clone and its complete wiki plane.

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1317-1330
  symbol: `GitHubReviewer._build_wiki_cache`
  excerpt: |
    cache_dir = Path(conf.GITHUB_REVIEW_CACHE_DIR).expanduser().resolve()
    return RepoWikiCache(
        self.git_toolkit,
        cache_dir,
        max_bytes=conf.GITHUB_REVIEW_CACHE_MAX_BYTES,
        clone_branch=conf.GITHUB_REVIEW_CLONE_BRANCH,

## Notes

- `repo_cache.py` (470 lines) was outlined by grep, not read in full: the bodies of `ensure_fresh`,
  `_ensure_clone` and `_evict_if_needed` were not inspected, so behaviour under several large repos
  (default cap `GITHUB_REVIEW_CACHE_MAX_BYTES` = 5 GiB, `conf.py:920`) is unverified.
- `RepoWikiCache` takes ONE `clone_branch` (`GITHUB_REVIEW_CLONE_BRANCH`) for all repositories; the
  toolkit's per-repo `default_branch` (FC-001) is not consulted here as far as the constructor shows.
- `paths_for` requires a bare `owner/name` slug — a registry ALIAS would be rejected, so the reviewer
  must pass canonical slugs to the cache.
