---
id: FW-006
query_id: Q004
type: wiki_related
intent: "Who else references gittoolkit.py (other consumers a multi-repo change could affect)."
executed_at: 2026-12-11T18:47:45Z
duration_ms: 2500
parent_id: null
depth: 0
---

# FW-006 — `wiki_related` on gittoolkit.py lists only its own symbols; consumers come from symbol lookup

## Summary

`wikitoolkit related file:packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` returned only outgoing
`defines` edges (the first 50 rows are input models and `GitToolkit` methods); no inbound `references`
edges were shown, so the wiki does not answer "who uses GitToolkit" through this query. The symbol index
does name the builders: `GitHubReviewer._build_git_toolkit`, the dev-loop bootstrap `_build_git_toolkit`,
the dev-loop example server, and a `FakeGit` double in the repo wiki-cache tests. The same edge list shows
the toolkit's surface includes `_ensure_webhook_sync`, `_clone_slug`/`_clone_url`, PR read/write and
repository statistics methods, each a candidate for per-call `repository` routing.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  lines: 1567-1639
  symbol: `GitHubReviewer._build_git_toolkit`
  wiki: `sym:packages/ai-parrot/src/parrot/bots/github_reviewer.py#GitHubReviewer._build_git_toolkit` (symbol lookup; lines from the index, not read)
  excerpt: |
    (self) -> Optional[GitToolkit] — "Build a :class:`GitToolkit` for this reviewer."

- path: `packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py`
  lines: 491-512
  symbol: `_build_git_toolkit`
  wiki: `sym:packages/ai-parrot/src/parrot/cli/devloop/bootstrap.py#_build_git_toolkit` (symbol lookup; lines from the index, not read)
  excerpt: |
    "Build the ``GitToolkit`` for repo clone/pull operations."

- path: `examples/dev_loop/server.py`
  lines: 642-658
  symbol: `_build_git_toolkit`
  wiki: `sym:examples/dev_loop/server.py#_build_git_toolkit` (symbol lookup; lines from the index, not read)
  excerpt: |
    () -> GitToolkit — "Build a GitToolkit for repo clone/pull operations (FEAT-253)."

- path: `packages/ai-parrot/tests/knowledge/wiki/test_repo_cache.py`
  lines: 17-54
  symbol: `FakeGit`
  wiki: `sym:packages/ai-parrot/tests/knowledge/wiki/test_repo_cache.py#FakeGit` (symbol lookup; lines from the index, not read)
  excerpt: |
    "Hermetic GitToolkit double for repository cache lifecycle tests."

## Notes

- Line ranges in this finding come from the symbol index only; none was confirmed by a ranged read
  (lane read budget spent on FW-001..FW-005).
- [cross-lane: type=grep, intent=grep `GitToolkit\(` across packages/ to list every instantiation and whether any passes `repositories=`]
