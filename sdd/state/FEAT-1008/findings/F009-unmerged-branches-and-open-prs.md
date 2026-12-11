---
id: F009
query_id: Q021
type: git_log
intent: "Unmerged remote branches or open PRs touching ontology, planes or federation (work dev does not show)."
executed_at: 2026-12-10T12:44:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# F009 — No unmerged branch or open PR overlaps FEAT-1008

## Summary

`git branch -r` filtered on `ontolog|plane|federat|tenant` returns 25 branches; none carries plane,
federation or layered-store work for the ontology graph. `gh pr list --state open --search 'ontology OR
plane OR federation'` returned no rows. The three ontology fix/feature branches checked are 0 commits ahead
of `origin/dev` (already merged). The only branch ahead is `exp-lazy-ontology` (1 commit, 2026-09-03), an
import-footprint experiment unrelated to planes. FEAT-1008 has no competing in-flight implementation.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/ontology/__init__.py`
  lines: n/a (branch diff stat: 62 lines changed on `origin/exp-lazy-ontology`)
  symbol: `exp-lazy-ontology`
  excerpt: |
    exp(knowledge): lazy ontology/stores package roots — measure wikitoolkit cold-import footprint
    4 files changed, 139 insertions(+), 10 deletions(-)   # ahead of origin/dev by 1

- path: `git:origin/feat-FEAT-1003-ontology-intent-router-fixes`
  lines: n/a
  symbol: `FEAT-1003`
  excerpt: |
    ahead=0  last=2026-12-10  sdd: close tasks for FEAT-1003 — ontology-intent-router-fixes

- path: `git:origin/fix/ontology-agent-demo-recreate-stale-seed`
  lines: n/a
  symbol: `fix/ontology-agent-demo-recreate-stale-seed`
  excerpt: |
    ahead=0  last=2026-12-10  fix(ontology-agent): recreate a stale seed database in demo mode

- path: `git:origin/fix-969f9caf432c-ontology-agent-support-policy-fixes`
  lines: n/a
  symbol: `fix-969f9caf432c`
  excerpt: |
    ahead=0  last=2026-12-09  fix(ontology-agent): bound CompanyPolicyExecutor setup by the execution timeout

## Notes

- Merged from lanes: FG-001.
- Not checked for ahead-count (budget): the 10 `feat-FEAT-998-ontology-agent--TASK-62xx-*` and 9
  `feat-FEAT-1003-…--TASK-63xx-*` coder sub-branches. They are per-attempt coder branches of features
  already merged to dev; treated as non-overlapping by name, not verified.
- `git branch -r` was used instead of `git ls-remote` (no network). The clone was fast-forwarded to
  origin/dev minutes earlier by the parent; a branch pushed after that would not show.
- The empty `gh pr list` output is taken as "no open PR matches"; gh printed no error.
- `fix/ontology-agent-demo-recreate-stale-seed` is merged: demo-mode recreation of a stale seed database
  already exists in the example (relevant to FEAT-1007 M10's deferred "recreate stale database" item, not
  to FEAT-1008).
  [cross-lane: type=grep, intent=locate the merged stale-seed recreation in agents/ontology_agent_support/bootstrap.py and check whether FEAT-1007 §M10 still describes it as a private-method SQLite file delete]
