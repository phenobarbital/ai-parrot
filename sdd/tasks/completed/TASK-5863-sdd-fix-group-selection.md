# TASK-5863: Accept copied fix-group IDs in all SDD fix workflows

**Feature**: FEAT-934 — Ledger Issue Group Visibility
**Spec**: `sdd/specs/featgroup-ledger-issue.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5860
**Assigned-to**: unassigned

## Context

Implement spec §3 M4. A displayed fixgroup ID must be accepted by every host workflow without being mistaken for an issue ID or being recomputed from a filtered subset.

## Scope

- Add `fixgroup:<12 lowercase hex>` to usage and exact group selection to the planning/selection steps in all three workflows.
- Reject group-target combinations with `--kind`, `--severity`, `--top` or `--lane` before claims.
- Validate a fresh unfiltered supported FixPlan; use exact `group_id` equality; missing means a refresh/no-op, duplicate or malformed means error.
- Preserve existing issue-target/picker/top forms and all claim, scope, lane, close, release and handoff rules.
- Synchronize only the three declared packaged counterparts using `packaged_bytes`.
- Test the published selection expression over groups derived from M1's listing fixture, plus workflow guards and source/package parity.

**NOT in scope**: a new Python selection API, new planner options, changing FixPlan version/rules, live issue claims or broad asset regeneration.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-fix.md` | MODIFY | Exact group-target workflow usage and guards |
| `.agent/workflows/sdd-fix.md` | MODIFY | Exact group-target workflow usage and guards |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | Exact group-target workflow usage and guards |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | Synchronize corresponding packaged workflow |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | Synchronize corresponding packaged workflow |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | Synchronize corresponding packaged workflow |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | CREATE | Executable selection example and workflow/asset contract tests |

## Codebase Contract (Anti-Hallucination)

Reverified on 2026-12-02 against `b902eb1cf35f4fc93c3051bd958a191b90e8ac4d`. Existing anchors and counts were
checked from source; predecessor-created imports are explicitly labeled below.

### Verified Imports

```python
from __future__ import annotations
import ast
import importlib.util
import re
from pathlib import Path
from typing import Any
import pytest
from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
# verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing
# Dependency contract: TASK-5860 creates this import.

# For targeted asset synchronization/testing, load scripts/sdd/check_asset_sync.py
# with importlib.util and call its packaged_bytes(data: bytes) -> bytes (:184).
# It is a repository utility, not a production parrot import.
```

### Existing Signatures to Use

- Three usage anchors are `.claude/commands/sdd-fix.md:13`, `.agent/workflows/sdd-fix.md:17`, and `.agents/skills/sdd-fix/SKILL.md:24`; each exact `## Usage` line occurs once.
- Current selection is issue-only at the Plan/Select steps. `planner_version == "1"` is required; malformed plans cannot reach Claim.
- The six source/asset files use the corresponding same unique Usage anchors. Preserve each host's prefix and frontmatter.
- `packaged_bytes(data: bytes) -> bytes` is verified at `scripts/sdd/check_asset_sync.py:184`; source-to-asset directory mapping is at :110.
- `plan_fix_batch` and `FixGroup.group_id` at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py:230,58` define selection identity; `TASK-5860` supplies the display projection.

### Does NOT Exist

A current fixgroup positional target in sdd-fix; a feature-ID selector; a ledger bulk-claim/bulk-close authorization; any need to change the asset manifest for existing paths.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#plan_fix_batch",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/fix_planner.py#FixGroup",
    "sym:scripts/sdd/check_asset_sync.py#packaged_bytes"
  ]
}
```

## Implementation Notes

- Follow spec §2 and the task's acceptance criteria; preserve the fixed signatures and file ownership.
- Use only existing dependencies. Python changes use strict type hints, Google-style docstrings, black and ruff.
- Blueprint gaps are planning instructions only: remove every FILL IN and unimplemented stub from completed files.
- Parallelism: Tests consume enrich_issue_listing created by TASK-5860 to prove copied IDs select the canonical plan group. Owns three workflow sources, their three packaged counterparts and one test file; it does not consume TASK-5861 service or TASK-5862 transport changes.
- No Delegation Contract is emitted: implementation and test bodies remain bounded blueprint work for the normal implementer.
- Keep validation logs in `artifacts/logs/FEAT-934/TASK-5863/`; do not commit logs.

## Implementation Blueprint

### Steps (in order)

1. Update usage and Plan/Select only in all three host sources — because group identity and claims must retain their current authoritative boundaries.
2. Publish the exact selection expression in a clearly identifiable Python example and guard its match count — because tests must exercise the documented selector, not a separately retyped substitute.
3. Synchronize only each named packaged twin with packaged_bytes — because full regeneration could capture unrelated concurrent source changes.
4. Build synthetic multi-group and stale-ID tests using M1's actual copied identifiers — because grouping/filtering mistakes must be caught before a user claims work.

### `.claude/commands/sdd-fix.md` (MODIFY)

````markdown
<!-- Anchor: ## Usage; verified .claude/commands/sdd-fix.md:13; occurrences: 1 (grep -c -F). -->
<!-- INSERT an additional usage form in the existing Usage section. -->
/sdd-fix fixgroup:<12 lowercase hex>  # non-interactive: the exact whole open group

<!-- FILL IN: edit existing Plan/Select steps, bounded by AC1–AC4:
- Group targets forbid --kind/--severity/--top/--lane before any claims.
- Obtain fresh unfiltered plan-fix --json, require successful exit and version 1.
- Validate full group syntax and plan structure before evaluating the selector.
- Publish the exact expression below in a Python example:
  matches = [g for g in plan["groups"] if g["group_id"] == target]
- Zero matches: explain stale/unavailable group and refresh ledger list; no claims.
- More than one match: malformed/ambiguous plan error; no claims.
- Exactly one: select every member; retain per-issue claim failure handling.
- Keep existing issue/picker/top modes and all later lifecycle steps unchanged.
-->
````

**Why**: This is a workflow-document edit, not a new CLI callback. Keep each host's existing frontmatter and invocation prefix.

### `.agent/workflows/sdd-fix.md` (MODIFY)

````markdown
<!-- Anchor: ## Usage; verified .agent/workflows/sdd-fix.md:17; occurrences: 1 (grep -c -F). -->
<!-- INSERT an additional usage form in the existing Usage section. -->
/sdd-fix fixgroup:<12 lowercase hex>  # non-interactive: the exact whole open group

<!-- FILL IN: edit existing Plan/Select steps, bounded by AC1–AC4:
- Group targets forbid --kind/--severity/--top/--lane before any claims.
- Obtain fresh unfiltered plan-fix --json, require successful exit and version 1.
- Validate full group syntax and plan structure before evaluating the selector.
- Publish the exact expression below in a Python example:
  matches = [g for g in plan["groups"] if g["group_id"] == target]
- Zero matches: explain stale/unavailable group and refresh ledger list; no claims.
- More than one match: malformed/ambiguous plan error; no claims.
- Exactly one: select every member; retain per-issue claim failure handling.
- Keep existing issue/picker/top modes and all later lifecycle steps unchanged.
-->
````

**Why**: This is a workflow-document edit, not a new CLI callback. Keep each host's existing frontmatter and invocation prefix.

### `.agents/skills/sdd-fix/SKILL.md` (MODIFY)

````markdown
<!-- Anchor: ## Usage; verified .agents/skills/sdd-fix/SKILL.md:24; occurrences: 1 (grep -c -F). -->
<!-- INSERT an additional usage form in the existing Usage section. -->
$sdd-fix fixgroup:<12 lowercase hex>  # non-interactive: the exact whole open group

<!-- FILL IN: edit existing Plan/Select steps, bounded by AC1–AC4:
- Group targets forbid --kind/--severity/--top/--lane before any claims.
- Obtain fresh unfiltered plan-fix --json, require successful exit and version 1.
- Validate full group syntax and plan structure before evaluating the selector.
- Publish the exact expression below in a Python example:
  matches = [g for g in plan["groups"] if g["group_id"] == target]
- Zero matches: explain stale/unavailable group and refresh ledger list; no claims.
- More than one match: malformed/ambiguous plan error; no claims.
- Exactly one: select every member; retain per-issue claim failure handling.
- Keep existing issue/picker/top modes and all later lifecycle steps unchanged.
-->
````

**Why**: This is a workflow-document edit, not a new CLI callback. Keep each host's existing frontmatter and invocation prefix.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` (MODIFY)

```text
Anchor: ## Usage
Verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:13
Occurrences: 1 (grep -c -F).
Source: .claude/commands/sdd-fix.md
FILL IN: replace this one asset's bytes with packaged_bytes(updated source bytes).
Preserve source-specific frontmatter and the canonical selection contract.
Do not regenerate unrelated assets or modify manifest.json.
```

**Why**: The packaged file must reflect its own source through the verified packaging transformation, not a manually divergent variant.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` (MODIFY)

```text
Anchor: ## Usage
Verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:17
Occurrences: 1 (grep -c -F).
Source: .agent/workflows/sdd-fix.md
FILL IN: replace this one asset's bytes with packaged_bytes(updated source bytes).
Preserve source-specific frontmatter and the canonical selection contract.
Do not regenerate unrelated assets or modify manifest.json.
```

**Why**: The packaged file must reflect its own source through the verified packaging transformation, not a manually divergent variant.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` (MODIFY)

```text
Anchor: ## Usage
Verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:24
Occurrences: 1 (grep -c -F).
Source: .agents/skills/sdd-fix/SKILL.md
FILL IN: replace this one asset's bytes with packaged_bytes(updated source bytes).
Preserve source-specific frontmatter and the canonical selection contract.
Do not regenerate unrelated assets or modify manifest.json.
```

**Why**: The packaged file must reflect its own source through the verified packaging transformation, not a manually divergent variant.

### `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` (CREATE)

```python
"""FEAT-934 copy-to-fix selection and workflow distribution contracts."""
from __future__ import annotations

import ast
import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.wiki.ledger.fix_planner import plan_fix_batch
from parrot.knowledge.wiki.ledger.listing import enrich_issue_listing

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOWS = (
    ".claude/commands/sdd-fix.md",
    ".agent/workflows/sdd-fix.md",
    ".agents/skills/sdd-fix/SKILL.md",
)


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_copied_group_selects_all_members(relative: str) -> None:
    """Evaluate the documented selector using a canonical copied listing ID."""
    # FILL IN: synthetic mixed group + unrelated singleton; extract expression,
    # verify its AST/equality shape, then evaluate only with controlled plan/target.
    raise NotImplementedError


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_group_selection_guards(relative: str) -> None:
    """Keep version, argument, missing/duplicate-match and claim guards explicit."""
    # FILL IN: require guard ordering before Claim and all forbidden combinations.
    raise NotImplementedError


@pytest.mark.parametrize("relative", WORKFLOWS)
def test_packaged_group_selection_matches_source(relative: str) -> None:
    """Require the corresponding packaged bytes and preserved lifecycle protocol."""
    # FILL IN: load verified packaging utility; compare full bytes and lifecycle text.
    raise NotImplementedError
```

**Why**: The selector must be extracted from the workflow under test and AST-checked before controlled evaluation. No test may claim real ledger issues.

### FILL IN checklist

- [ ] Host usage and Plan/Select guards (AC1–AC4).
- [ ] Three targeted packaged copies (AC5).
- [ ] Extracted-example, stale/duplicate selection and lifecycle/parity tests (AC6).

## Acceptance Criteria

- [ ] AC1: Every host accepts a full copied fixgroup ID and uses a fresh unfiltered supported plan.
- [ ] AC2: Exact equality selects all and only the matched group's issues; no issue normalization, prefix, slug or feature-ID fallback.
- [ ] AC3: Group-target combinations with kind/severity/top/lane are rejected before claims; zero matches is a refresh/no-op; duplicate or malformed plans stop before claims.
- [ ] AC4: Existing issue/picker/top forms and per-issue claim, scope, lane, close/release/handoff rules remain intact.
- [ ] AC5: Three packaged counterparts equal packaged_bytes of their sources; no unrelated asset changes.
- [ ] AC6: Selection-contract pytest passes, asset sync check passes, and the new Python test file passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py -q`

## Test Specification

Use a deterministic synthetic plan containing a transitive mixed-feature group and unrelated singleton. Obtain the target from enrich_issue_listing; simulate display filtering after enrichment. Extract and AST-check the exact published expression from each source, evaluate only with controlled plan and target, and assert all members, no unrelated members, no matches for a stale/prefix ID and duplicate matches requiring the documented error. Assert Plan/Select guards precede Claim and preserve lifecycle prohibitions. Load the repository packaging helper safely and compare full source/transformed asset bytes.

### Packaged-asset validation

Run `python scripts/sdd/check_asset_sync.py --check` from the implementation worktree after synchronizing the three targets. Treat unrelated pre-existing drift as a reported blocker, never as authorization to overwrite other assets.

## Agent Instructions

1. Work in the feature worktree provisioned by `parrot sdd worktree ensure --slug featgroup-ledger-issue --feature-id FEAT-934`; do not implement on dev.
2. Read the spec and confirm dependencies are done in `sdd/tasks/index/featgroup-ledger-issue.json`.
3. Reverify existing anchors and predecessor-created imports before editing. Report scope/contract drift before expanding files.
4. Implement only declared targets from the blueprints; preserve unrelated changes.
5. Activate the shared environment and set `PYTHONPATH=packages/ai-parrot/src` when testing from a worktree so imports resolve to that branch.
6. Run the Validation Commands and the task's additional content/asset checks; apply black and ruff to changed Python files.
7. Commit only task implementation files. Complete via `parrot sdd task finalize` with real TaskCompletionEvidence and the exact implementation HEAD.
8. Let finalization own the Completion Note and active-to-completed move; inspect and commit the resulting SDD state. Never manually move this task or use legacy close_task.sh.

## Completion Note


- Task: TASK-5863
- Feature: featgroup-ledger-issue
- Implementation SHA: 27d7c47a9c46699516ddff07c394995df183af70
- Closed at (UTC): 2026-12-02T21:55:54+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| asset_sync_check | exit 0 |
| implementation_commit | 27d7c47a9c |
| merge_tier | green (execution 9b18ace8, outcome completed) |
| related_fix | cc7758de82 TASK-5862 follow-up: op_ledger_list test needed a complete row (merge-tier red) |
| seat_summary | Seat: host (Claude Opus 5.5, unsandboxed) · Backend: native · Model: claude-opus-5-5 · Attempts: 1 (after 2 empty sandboxed coder deliveries) · Duration: n/a · Tokens: n/a |
| task_tests | test_fix_group_selection_docs.py 9 passed; twin/codex/asset-sync tests 60 passed |
| unblocked_by | host session: .claude/ and .agents/ writable outside the worker sandbox |
