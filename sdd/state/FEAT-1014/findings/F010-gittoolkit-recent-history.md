---
id: F010
query_id: Q030
type: git_log
intent: "Recent history of GitToolkit — when multi-repo connections landed and what followed."
executed_at: 2026-12-11T18:58:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F010 — GitToolkit history, last 120 days: reviewer-driven additions, no multi-repo work

## Summary

16 commits touched `gittoolkit.py` in the 120-day window (2026-08-20 → 2026-11-09), all by the repo owner. None of them concerns the multi-repo registry: that layer predates the window (see FG-003). The window's themes are (a) CodeQL security remediation (Aug), (b) FEAT-672 `github-reviewer-local-repo-wiki` — token-free git auth for private clone/pull (Oct 15), (c) ad-hoc reviewer work — weekly report / `/stats` cold-cache deferral (Oct 21-22), (d) FEAT-759 `github-reviewer-sdd-spec-acceptance` (Oct 27), (e) FEAT-851 `queued-commands-integrations` — paginated PR context reads (Nov 9). The file has been quiet for a month.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/gittoolkit.py`
  symbol: `(history, 120 days)`
  commits:
    - sha: `6702a641ba` · 2026-11-09 · Jesus · style(queued-commands-integrations): TASK-5403 — engine lint autofix
    - sha: `365b0387d2` · 2026-11-09 · Jesus · feat(queued-commands-integrations): TASK-5403 — GitToolkit paginated PR context reads
    - sha: `bbcad46a53` · 2026-10-27 · Jesus · style(github-reviewer-sdd-spec-acceptance): FEAT-759 — lint fixes
    - sha: `f5a0dcddc0` · 2026-10-27 · Jesus · feat(github-reviewer-sdd-spec-acceptance): TASK-4814 — engine-committed coder deliverable
    - sha: `cdba878f26` · 2026-10-22 · Jesus Lara · gh reviewer work
    - sha: `2ab54ab5cc` · 2026-10-22 · Jesus Lara · feat(reviewer): own Google key, open-only today_pr, strict /review_pr gate
    - sha: `bd35393001` · 2026-10-21 · Jesus Lara · fix(reviewer): defer the weekly report when GitHub's /stats cache is cold
    - sha: `d519133232` · 2026-10-15 · Jesus Lara · fix(github-reviewer-local-repo-wiki): TASK-4343..4346 review fixes (SIGKILL escalation, best-effort eviction, scrub header)
    - sha: `06808192a0` · 2026-10-15 · Jesus Lara · feat(github-reviewer-local-repo-wiki): TASK-4343 — token-free git auth for private clone/pull
    - sha: `e8572512bd` · 2026-10-15 · Jesus Lara · feat(github-reviewer-local-repo-wiki): TASK-4336 — engine-committed coder deliverable
    - sha: `fbc8f85d6c` · 2026-08-21 · Jesus · fix(security): remediate high-severity CodeQL alerts
    - sha: `f2c34cb44d` · 2026-08-20 · Jesus · fix(security): resolve 121 CodeQL code scanning alerts

## Notes

- Every toolkit feature added since the registry landed was driven by the reviewer (clone/pull auth, stats, PR context). Whether those later tools honour the per-call `repository` alias is not visible from history.
- [cross-lane: type=grep, intent=check that tools added after 2026-06 (clone_repo/pull_repo, repo stats, paginated PR context reads, list_repo_directory) route through _resolve_connection and accept a repository alias]
