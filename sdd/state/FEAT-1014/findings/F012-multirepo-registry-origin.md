---
id: F012
query_id: Q032
type: git_log
intent: "Origin commit and feature of the multi-repo test suite."
executed_at: 2026-12-11T18:59:00Z
duration_ms: 1200
parent_id: null
depth: 1
merged_from: [FG-003]
---

# F012 — GitToolkit's multi-repository credentials registry landed 2026-05-31, outside SDD (no FEAT id)

## Summary

The multi-repo layer was introduced by `e5f33b3fe0` (2026-05-31, "feat(gittoolkit): add multi-repository credentials registry") on branch `claude/gittoolkit-multi-repo-Dy6yB`, with a review-fix follow-up `c7cb27ecde` (2026-06-01). It carries no FEAT/TASK id — it was a direct Claude-session branch, not an SDD feature. Per its commit message, one `GitToolkit` operates across several repositories referenced by alias: a `repositories: Dict[str, RepositoryCredential | dict]` init argument, an internal `_RepoConnection` per repository (own PAT or own `_GitHubAppTokenProvider`), and `_resolve_connection(repository)` mapping None → default, alias → entry, `owner/name` → matching entry, unknown slug → cached ad-hoc connection on the global credentials; "all ~15 sync helpers + `_prepare_github_context`" resolve repo + token through it and the `repository` tool argument accepts an alias or slug. A pickaxe on `_RepoConnection` shows only one later change: `8b4c3f3837` (2026-07-06) removed the silent `GITHUB_*` env credential fallback, and its message names GitHubReviewer as "the sole production consumer", passing credentials explicitly.

## Citations

- path: `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py`
  commits:
    - sha: `e5f33b3fe0` · 2026-05-31 · Claude · feat(gittoolkit): add multi-repository credentials registry · files: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py` (+490/-79), `packages/ai-parrot-tools/tests/test_gittoolkit_multirepo.py` (+244, 13 tests)
    - sha: `c7cb27ecde` · 2026-06-01 · Jesus · fix(gittoolkit): address code review issues for multi-repo registry · files: same two (pat-mode validation on `RepositoryCredential`, slug scan under `_connections_lock`, extra tests)

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  symbol: `_RepoConnection`
  commits:
    - sha: `e5f33b3fe0` · 2026-05-31 · Claude · introduces `RepositoryCredential`, `_RepoConnection`, `_resolve_connection`, `repositories` init arg and `GitToolkitInput` field; legacy `_resolve_repository` / `_resolve_token` / `_bearer_token` kept as shims
    - sha: `8b4c3f3837` · 2026-07-06 · Jesus · fix(gittoolkit): remove silent env-var credential fallback · also touches `packages/ai-parrot-tools/tests/test_gittoolkit_github_app.py`; keeps non-auth env reads `GIT_DEFAULT_REPOSITORY` / `GITHUB_REPOSITORY`, `GIT_DEFAULT_BRANCH`

## Notes

- Commit-message claims (per-tool coverage, registry entries "explicit-config only, no GITHUB_* env inheritance", unknown slugs falling back to the global credentials) describe the state at 2026-05-31; they need confirming against the current source.
- The registry is ~6 months old and has had no functional follow-up, while the reviewer gained many toolkit tools afterwards (FG-001). History shows no commit wiring `repositories=` into `GitHubReviewer`.
- [cross-lane: type=grep, intent=confirm whether GitHubReviewer._build_git_toolkit passes repositories= to GitToolkit, or only a single default repository]
- [cross-lane: type=read, intent=verify in current gittoolkit.py that an unknown owner/name slug still resolves to an ad-hoc connection on the global credentials (relevant to a GitHub App installation covering several repos)]
