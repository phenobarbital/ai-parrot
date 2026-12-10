---
id: FG-003
query_id: Q031
type: git_log
intent: "Unmerged feature branches, open PRs and recent specs touching the data-catalog areas."
executed_at: 2026-12-08T00:47:00Z
duration_ms: 0
parent_id: null
depth: 0
lane_id: FG-003
---

# FG-003 — No unmerged branch, open PR or recent spec plans PBAC for the database toolkits or a multi-tenant RequestScope

## Summary

Of 150 remote branches not merged into `origin/dev`, only three differ from it on the affected paths, and all
three are stale OAuth branches from April–July 2026 that touch `parrot/auth` credential files only. No
unmerged branch touches `tools/dataset_manager`, `parrot_tools/querysource`, `bots/database`,
`handlers/scope.py`, `handlers/datasets.py` or `handlers/dataset_policy.py`. The 9 open PRs are 8 dependabot
bumps and one unrelated feature (FEAT-481). Among the ~140 specs added in the last 30 days, none is named for
a data catalog, toolkit PBAC or tenant scope; the ones that touch the same files are all completed.

## Citations

- branch: `origin/feat-107-jira-oauth2-3lo` — last commit 2026-04-17 "jira"
  files vs `origin/dev`: `packages/ai-parrot/src/parrot/auth/__init__.py`, `auth/credentials.py`, `auth/exceptions.py`, `auth/jira_oauth.py`, `auth/permission.py`, `auth/routes.py`
- branch: `origin/feat-144-cross-repository-jiratoolkit-oauth2-3lo` — last commit 2026-05-05
  files vs `origin/dev`: `packages/ai-parrot/src/parrot/auth/routes.py`, `auth/templates/web_oauth_error.html`, `auth/templates/web_oauth_success.html`
- branch: `origin/feat-FEAT-266-o365-auth-homologation` — last commit 2026-07-01
  files vs `origin/dev`: `packages/ai-parrot/src/parrot/auth/broker.py`, `auth/credentials.py`, `auth/o365_oauth.py`, `auth/oauth2/o365_devicecode_provider.py`
- open PRs (`gh pr list --state open`, 2026-12-08): #2226, #2225, #2197, #2196, #2193, #1983, #1926, #1923 (dependabot → dev); #1288 `feat-481-fireflies-wiki-knowledgebase-agent` → dev
- path: `sdd/tasks/index/agenttalk-dataset-context-profiles.json` — FEAT-949, `completed_at` 2026-12-04, 8 done
- path: `sdd/tasks/index/graph-databasetoolkit.json` — FEAT-938, `completed_at` 2026-12-04, 16 done
- path: `sdd/tasks/index/schema-graph-runtime-fixes.json` — FEAT-978, `completed_at` 2026-12-05, 5 done
- path: `sdd/tasks/index/agent-persist-turn-flag.json` — FEAT-975, `completed_at` 2026-12-05, 4 done
- path: `sdd/tasks/index/agenttalk-scoped-agent-instances.json` — FEAT-969, `completed_at` 2026-12-04, 5 done
- path: `sdd/tasks/index/dataset-manager-tool-tech-debt.json` — FEAT-924, `completed_at` 2026-12-01, 1 done
- path: `sdd/tasks/index/tools-abstract-tech-debt.json` — FEAT-932, `completed_at` 2026-12-02, 1 done
- path: `sdd/tasks/index/handlers-agent-fixes-4.json` — FEAT-960, `completed_at` 2026-12-04, 1 done

## Notes

- The three stale OAuth branches are months old and `auth/permission.py` has since been rewritten on `dev`
  (FEAT-975); they are not a live collision.
- The spec check is by file name over specs added to `origin/dev` in 30 days, plus the index headers of the
  eight that touch the same files. Spec bodies were not searched (this lane has no grep quota), so an older or
  differently named spec that plans toolkit PBAC or a multi-tenant `RequestScope` is not ruled out here.
- Locally only: a worker's unpushed worktree branch would not appear in `git branch -r`.
- [cross-lane: type=wiki_query, intent=search spec bodies in sdd/specs for "PermissionContext" + DatabaseToolkit/QuerysourceToolkit and for a multi-tenant RequestScope (tenants set), to close the body-level gap]
- [cross-lane: type=wiki_query, intent=open ledger issues on dataset_manager / querysource / bots/database authorization — FEAT-598 issue 176ec55ba7c3 is cited in resolver.py as a slug-authorization gap]
