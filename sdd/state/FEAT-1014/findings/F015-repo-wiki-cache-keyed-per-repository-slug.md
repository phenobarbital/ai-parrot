---
id: F015
query_id: Q006
type: wiki_page
intent: "Prior design: local repo wiki cache for the reviewer — is it keyed per repository?"
executed_at: 2026-12-11T18:49:00Z
duration_ms: 2500
parent_id: null
depth: 0
merged_from: [FW-005]
---

# F015 — The reviewer's repo wiki cache is already keyed per repository slug

## Summary

The local-clone + wiki feature was designed multi-repo-ready: `RepoWikiCache` keeps clone, plane and lock
under `<cache>/{repos,planes,locks}/<slug>` where the slug is the canonical lowercased `owner-repo`, and
the spec's resolved open question says "cache entries and locks keyed by repository slug, never by agent
instance". `paths_for()` accepts only a canonical `owner/name` slug — a URL or a **registry alias is
rejected**, never mapped onto another entry. Disk use is bounded by one global cap with LRU eviction over
entries. A shared multi-reader cache service "at N repositories and M reader processes" was deferred as
premature. The authored wiki says the reviewer keeps a clone "of each watched repository" and uses the
toolkit's authentication for private repositories.

## Citations

- path: `sdd/specs/github-reviewer-local-repo-wiki.spec.md`
  lines: 852
  symbol: null
  wiki: `file:sdd/specs/github-reviewer-local-repo-wiki.spec.md`
  excerpt: |
    - [x] Multi-repo deployments — *Resolved*: cache entries and locks keyed by repository slug, never by agent instance (§3 M2).

- path: `sdd/specs/github-reviewer-local-repo-wiki.spec.md`
  lines: 68-71
  symbol: null
  excerpt: |
    - A shared wiki-cache sidecar / ArangoDB-backed multi-reader service —
      brainstorm Option D, the right architecture at N repositories and M reader
      processes, premature at one of each. The cache layout here stays compatible
      with it.

- path: `sdd/specs/github-reviewer-local-repo-wiki.spec.md`
  lines: 287
  symbol: `RepoWikiCache.paths_for`
  excerpt: |
    slug — a URL or registry alias is rejected here, never silently
    mapped onto another cache entry.
  note: spec text describing the planned `packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py`; the shipped code was not read in this lane

- path: `wiki/integrations/github-reviewer.md`
  lines: 292-316
  symbol: null
  excerpt: |
    When `GITHUB_REVIEW_WIKI_ENABLED=true` the reviewer keeps a local clone of each
    watched repository and a `wikitoolkit` graph built from it ...
    <cache>/repos/<slug>/   <cache>/planes/<slug>/   <cache>/locks/<slug>.lock
    Private repositories use the same authentication as the rest of the toolkit
    (GitHub App or token); the token is scrubbed from logs.

## Notes

- Multi-repo implications the docs imply but do not settle: (a) the cache settings are global scalars
  (`GITHUB_REVIEW_CLONE_BRANCH`, `GITHUB_REVIEW_CLONE_DEPTH`, `GITHUB_REVIEW_CACHE_MAX_BYTES` 5 GiB,
  `GITHUB_REVIEW_BUILD_TIMEOUT`), so one tracked branch name and one size cap would apply to all
  repositories; (b) because aliases are rejected by `paths_for`, a multi-repo reviewer must hand the cache
  the resolved `owner/name`, not a GitToolkit alias; (c) the wiki context describes the base-branch
  snapshot only (PR heads are not checked out).
- The spec's integration table names `GitHubReviewer.review_pull_request()` as the method that refreshes
  the cache before the LLM call (wiki page line 148) — whether it passes the PR's repository or
  `self.repository` is a code question.
- [cross-lane: type=read, intent=read packages/ai-parrot/src/parrot/knowledge/wiki/repo_cache.py and the reviewer's `_build_wiki_cache` (L1317-1340) / `ensure_fresh` call sites to confirm the cache is asked for the PR's repository and not only `self.repository`]
