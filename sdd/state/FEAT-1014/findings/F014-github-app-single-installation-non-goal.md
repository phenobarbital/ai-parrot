---
id: F014
query_id: Q005
type: wiki_page
intent: "Prior design: the GitHub App auth spec, which is where per-repository connections were most likely introduced."
executed_at: 2026-12-11T18:48:30Z
duration_ms: 2500
parent_id: null
depth: 0
merged_from: [FW-004]
---

# F014 — GitHub App auth spec: one explicit installation per credential, no auto-discovery

## Summary

`sdd/specs/github-app-auth-gittoolkit.spec.md` added the `github_app` auth mode and explicitly kept
multi-installation out: a toolkit instance is bound to a single explicit `installation_id`, auto-discovery
of installation ids by repository (`/repos/{owner}/{repo}/installation`) is forbidden, and
"multi-installation support is deferred to a follow-up spec". The spec does not define the `repositories`
registry — the word does not appear in its design sections — so the registry of FW-001 came from later
work. Consequence for multi-repo: repositories in the same org/installation work with one credential;
repositories in another org need one registry entry each with their own `installation_id`.

## Citations

- path: `sdd/specs/github-app-auth-gittoolkit.spec.md`
  lines: 57-59
  symbol: null
  wiki: `file:sdd/specs/github-app-auth-gittoolkit.spec.md`
  excerpt: |
    - **Auto-discovery of installation IDs across orgs.** A toolkit instance is
      bound to a single explicit `installation_id`; multi-installation support
      is deferred to a follow-up spec.

- path: `sdd/specs/github-app-auth-gittoolkit.spec.md`
  lines: 498-500
  symbol: null
  excerpt: |
    - ~~Auto-discovery of installation id by repo~~ — explicitly out of scope
      (see §1 Non-Goals); do not introduce `/repos/{owner}/{repo}/installation`
      lookups.

- path: `sdd/specs/github-app-auth-gittoolkit.spec.md`
  lines: 60-62
  symbol: null
  excerpt: |
    - **OAuth User-to-Server (per-user) flows.** Out of scope — webhook events
      in `GitHubReviewer` have no caller identity, ...

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  lines: 1055-1068
  symbol: `GitToolkit.__init__ (github_app validation)`
  excerpt: |
    if self.auth_type == "github_app":
        if not self.app_id:
            raise GitToolkitError("auth_type='github_app' requires an explicit app_id.")
        if not self.installation_id:
            raise GitToolkitError("auth_type='github_app' requires an explicit installation_id.")
        # Explicit-only: no GITHUB_APP_PRIVATE_KEY / _PATH env fallback.

## Notes

- The registry partly delivers the deferred "multi-installation" item: each `RepositoryCredential` carries
  its own `app_id`/`installation_id`, and the multi-repo tests assert isolated App token providers
  (`test_app_mode_providers_are_isolated`, see FW-001). What stays out is *discovery* — ids must be listed.
- The spec text mentions env vars `GITHUB_APP_ID`, `GITHUB_APP_INSTALLATION_ID` (wiki page line 277), while
  the current code comments say credentials are explicit-only with no env fallback — the reading of env
  vars therefore happens in the caller (e.g. the reviewer's `_build_git_toolkit`), not in the toolkit.
- [cross-lane: type=read, intent=read `GitHubReviewer._build_git_toolkit` (L1567-1639) to see which env/conf values it passes and whether it ever passes `repositories=`]
