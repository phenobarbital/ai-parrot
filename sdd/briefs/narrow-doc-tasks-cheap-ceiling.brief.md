---
kind: brief
slug: narrow-doc-tasks-cheap-ceiling
key: narrow-doc-tasks-cheap-ceiling
base_branch: dev
source:
  type: text
  ref: session:cheap-routing-doc-tasks
  url: null
jira_issue_key: NAV-11048
ledger_issue: null
ledger_issues: []
claim_actor: null
created: "2026-12-29"
---

# Brief: Narrow documentation tasks and a one-point cheap ceiling

## Problem

Almost no sdd-coder task reaches a cheap seat. Source (owner request, verbatim intent): "/sdd-task should send the
creation of documentation, wiki pages, directories and the like to tasks that can route to trivial/cheap, and
`cheap_max_points` goes up to 1".

Observed on FEAT-1092: TASK-6861 "Página de wiki" bundles a new wiki page, an edit to `docs/sdd/WORKFLOW.md` and an
edit to a test. Under the default policy it scores `weighted_files` = 1 CREATE + 2×2 MODIFY = 5 → 1 point and
`modules` = 3 parent directories → 2 points, so it is `plain_only`.

## Root cause

Two independent causes:

1. `/sdd-task` never tells the author to keep creation-only work narrow. The documentation-task rule at
   `.claude/commands/sdd-task.md:132` asks for one task that "creates/updates the listed `wiki/` pages" but does not
   limit its targets, so authors attach `docs/` and test edits to it. Three parent directories score two points on
   `modules`, and `routing_band` sends any two-point component to `plain_only`
   (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:468`).
2. The shipped ceiling is zero: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:51` and
   `examples/sdd-coder-mcp.yaml:113` set `cheap_max_points: 0`, so only tasks scoring exactly 0 prefer a cheap seat.
   A wiki page plus its index entry in another directory already scores 1.

## Research findings

- Scoring (default `ComplexityPolicy`, `complexity_models.py`): `weighted_files` = CREATE + 2×MODIFY, 0 points up to 3,
  1 point for 4–7, 2 from 8; `modules` = distinct parent directories, 0 points for 1, 1 for 2, 2 from 3;
  `acceptance_criteria` 0 points up to 4, 1 for 5–7, 2 from 8.
- `routing_band`: 0 points → `trivial`; positive with no two-point component and total ≤ ceiling → `cheap_eligible`;
  otherwise `plain_only`.
- The rule lives in three twins (`.claude/commands/sdd-task.md:132`, `.agent/workflows/sdd-task.md:128`,
  `.agents/skills/sdd-task/SKILL.md:76`) and their packaged copies under `packages/ai-parrot/src/parrot/sdd/_assets/`, kept identical by
  `scripts/sdd/check_asset_sync.py`. `tests/sdd_scripts/test_techwiki_closeout_contract.py` pins the phrases
  "documentation task" and "parrot sdd techwiki check" in every twin.
- `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:356` and `:380` document the zero ceiling and quote the template.
- The `ComplexityPolicy.cheap_max_points` code default (0) is a separate thing from the shipped configuration.
- `.parrot/mcp-toolkits.yaml` is git-ignored; the owner's local copy was already raised to 1 on the host.

## Assumptions

- Base is `dev`: this is workflow tooling, not a production hotfix.
- The `ComplexityPolicy` code default stays 0; only the shipped template and example move to 1.
- The two-point veto in `routing_band` and the collector's metrics are not changed.
- The FEAT-801 documentation task stays a single task unless its pages span more than two directories.

## Fix plan

- HOTFIX-narrow-doc-tasks-cheap-ceiling-1 — add the narrow-creation-task rule to the three `/sdd-task` twins, tighten the documentation-task
  rule, pin it in the contract test, regenerate the packaged copies.
- HOTFIX-narrow-doc-tasks-cheap-ceiling-2 — raise `cheap_max_points` to 1 in the shipped template and example, and update the wiki page.

## Validation commands

- `pytest tests/sdd_scripts/test_techwiki_closeout_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_mcp_local.py -q`
