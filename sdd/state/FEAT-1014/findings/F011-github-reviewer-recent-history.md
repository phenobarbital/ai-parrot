---
id: F011
query_id: Q031
type: git_log
intent: "Recent history of GitHubReviewer — active work a multi-repo change would collide with."
executed_at: 2026-12-11T18:58:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-002]
---

# F011 — GitHubReviewer history, last 60 days: heavy churn in October/early November, quiet since

## Summary

The query hit its 30-commit cap inside the 60-day window (oldest returned: 2026-10-21), so the true count is higher. Activity clusters: Oct 21-22 a burst of ad-hoc reviewer commits (weekly report, resolved-tickets list, `/review_pr` gate, webhook answered before the review runs, `post_configure` adopting toolkits — FEAT double-configure-agents TASK-4599); Oct 27-29 FEAT-759 `github-reviewer-sdd-spec-acceptance` (TASK-4813/4815/4816) plus a fix resolving ticket/feature id from branch and title; Nov 9 FEAT-851 `queued-commands-integrations` (TASK-5404/5405/5406: full-review models, context gathering, report rendering). Since Nov 9 the only touch is one model-deprecation commit (Dec 2). No commit message in the window mentions multi-repo or a repository list.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/github_reviewer.py`
  symbol: `(history, 60 days)`
  commits:
    - sha: `723eb758bd` · 2026-12-02 · Jesus Lara · google deprecation models
    - sha: `831ed938d0` · 2026-11-09 · Jesus · fix(queued-commands-integrations): resolve deferred review findings
    - sha: `064f03c4cb` · 2026-11-09 · Jesus · feat(queued-commands-integrations): TASK-5406 — engine-committed coder deliverable
    - sha: `2f9fb7dc8a` · 2026-11-09 · Jesus · feat(queued-commands-integrations): TASK-5405 — engine-committed coder deliverable
    - sha: `009a2a07ae` · 2026-11-09 · Jesus · feat(queued-commands-integrations): TASK-5404 — full-review models, context gathering and report rendering
    - sha: `16f633264f` · 2026-10-29 · Jesus · fix(github-reviewer): resolve the ticket / feature id from the branch and title, never the PR body
    - sha: `c50477c0a4` · 2026-10-27 · Jesus · feat(github-reviewer-sdd-spec-acceptance): TASK-4816 — engine-committed coder deliverable
    - sha: `fbd2249eac` · 2026-10-27 · Jesus · feat(github-reviewer-sdd-spec-acceptance): TASK-4815 — engine-committed coder deliverable
    - sha: `321c15551a` · 2026-10-27 · Jesus · feat(github-reviewer-sdd-spec-acceptance): TASK-4813 — engine-committed coder deliverable
    - sha: `400faeb788` · 2026-10-22 · Jesus Lara · feat(double-configure-agents): TASK-4599 — GitHubReviewer.post_configure adopts toolkits
    - sha: `902803f101` · 2026-10-22 · Jesus Lara · fix(reviewer): answer a webhook delivery before running the review
    - sha: `2ab54ab5cc` · 2026-10-22 · Jesus Lara · feat(reviewer): own Google key, open-only today_pr, strict /review_pr gate
    - sha: `638da54962` · 2026-10-21 · Jesus Lara · feat(reviewer): list the tickets resolved or closed in the last 24h
    - sha: `bd35393001` · 2026-10-21 · Jesus Lara · fix(reviewer): defer the weekly report when GitHub's /stats cache is cold

## Notes

- Result truncated at 30 commits; commits between 2026-10-12 and 2026-10-21 (e.g. the FEAT-672 local-repo-wiki work seen in FG-001) are not listed here.
- `2ab54ab5cc` introduced a "strict /review_pr gate" — a likely place where a foreign repository is rejected.
- [cross-lane: type=read, intent=read the /review_pr gate added in 2ab54ab5cc (review_pr / _parse_pr_target) to see whether it rejects PR links from a repository other than the configured one]
