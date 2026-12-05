# TASK-6044: /sdd-fix delegates groups to detached workers (mini-brief, cap, hand-off)

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6038, TASK-6039, TASK-6040
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 8 (`fix-delegated-dispatch`), Goals G2/G3/G5/G7/G8, AC11–AC13. `/sdd-fix` stops building fixes in
the invoking session. Per claimed group it follows the plan's `execution` (TASK-6038): `inline` groups (lint-only
Fast-lane groups) and `--inline` runs keep today's behaviour; every other Fast-lane group gets a one-task
mini-brief and a detached worker; SDD-lane groups launch a worker after `/sdd-task`. Delegated issues stay
claimed and are handed off to `/sdd-done`. A cap (`parrot sdd launch workers --json`, TASK-6040) limits how many
workers one run leaves running.

**Host-applied task.** Worker seats cannot write `.claude/commands/` or `.agents/skills/`. Implement from a host
session inside the feature worktree.

---

## Scope

**Ladder**: R6 · reuses `/sdd-fix` steps 1, 5–7 (`.claude/commands/sdd-fix.md:44`, `:76`, `:90`, `:99`) and `/sdd-brief` steps 5–11 · prompt text only

- Usage: add `--inline`.
- Step 1: schema adds group keys `execution`, `execution_reason`; require `planner_version == "2"`.
- Step 3: cap gate before each delegated group's claims.
- Step 5: Fast lane split (inline vs delegated mini-brief); SDD lane launches a worker.
- Steps 6–7: delegated issues are never closed here; hand-off report with the unclaim command for a dead worker.
- Output: per delegated group, session name, attach command, closing command.
- Apply the identical body to all three twins; regenerate `_assets/`; update the pinned doc sentence and add twin assertions.

**NOT in scope**: `/sdd-brief` (TASK-6043); `/sdd-done` closing (TASK-6045); planner rules (TASK-6038).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-fix.md` | MODIFY | canonical procedure |
| `.agent/workflows/sdd-fix.md` | MODIFY | identical body (own frontmatter/title) |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | identical body with `$sdd-` prefix (keeps its "Full procedure and host adaptations" section) |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | regenerated |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | MODIFY | pinned version sentence (line 320) |
| `tests/sdd/test_ledger_workflow_twins.py` | MODIFY | `TestFixTwins` assertions for the delegated lane |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# tests only read the twins as text; no new imports
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.claude/commands/sdd-fix.md` | ``   Require a successful exit and `planner_version == "1"` before selecting or claiming anything.`` | 44 | 1 |
| `.claude/commands/sdd-fix.md` | ``   - **Fast lane** (`lane == "fast"`): one worktree and one PR per group.`` | 76 | 1 |
| `.claude/commands/sdd-fix.md` | ``   - **SDD lane** (`lane == "sdd"`): if any `group.parents[].open` is true, …`` (line start) | 90 | 1 |
| `.claude/commands/sdd-fix.md` | `6. **Close** — two keys, fail-closed: …` (line start) | 99 | 1 |
| `.claude/commands/sdd-fix.md` | `## Output` | 118 | 1 |
| `.agent/workflows/sdd-fix.md` | same four anchors | 48 / 80 / – / 103 | 1 each |
| `.agents/skills/sdd-fix/SKILL.md` | same four anchors | 55 / 87 / – / 110 | 1 each |

Pinned by tests:
- `tests/sdd/test_ledger_workflow_twins.py:218` — bodies identical across the three twins after removing frontmatter/title, mapping `$sdd-`→`/sdd-`, and dropping the codex "Full procedure and host adaptations" section.
- `tests/sdd/test_ledger_workflow_twins.py:242-302` — every twin keeps `wikitoolkit ledger plan-fix --json`, `Fast lane`, `SDD lane`, `--lane`, `ledger close`, `--resolved-by`, `two keys`, `ledger unclaim`, `ledger claim`, `gh pr create --base <base_branch>` (inline path), `parents`, `sdd ids reserve`, `sdd worktree ensure`, `shared ledger is read-only`, `ledger context`, `--max-tokens 3000`; never `git push origin dev`, `--no-pr`, `ledger acknowledge`.
- `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:290-330` — usage forms and the ordered guard list in steps 1–2, including the sentence ``Require a successful exit and `planner_version == "1"` before selecting or claiming anything.`` (line 320). Line 254 (runtime version) was already changed to `"2"` by TASK-6038.

Commands the new text calls (all exist after the dependencies land):
- `parrot sdd launch workers --json` → `{"live": [...], "cap": N, "available": N}` (TASK-6040)
- `parrot sdd launch worker <KEY|FEAT-NNN> --tmux --detach` (`launch_cli.py:31`)
- `parrot sdd brief write-index <brief.md> --tasks <tasks.json> --worktree-root <wt> --max-severity <s> --kind <k>…` (TASK-6039)
- `parrot sdd worktree ensure --json --slug <suggested_slug> --brief-key <issue-short-id> --base-branch <base_branch>` (already in step 5)

### Does NOT Exist
- ~~any mention of `sdd-worker`, `sdd-coder` or `launch worker` in the `/sdd-fix` twins~~ — added here
- ~~`--inline` on `/sdd-fix`~~ — added here
- ~~a `--max-workers` flag~~ — the cap is `fix_max_workers` in `sdd/config.json`
- ~~`/sdd-fix` closing a delegated issue~~ — `/sdd-done` does (TASK-6045)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".claude/commands/sdd-fix.md", "action": "MODIFY"},
    {"path": ".agent/workflows/sdd-fix.md", "action": "MODIFY"},
    {"path": ".agents/skills/sdd-fix/SKILL.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py", "action": "MODIFY"},
    {"path": "tests/sdd/test_ledger_workflow_twins.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- The claim stays authoritative and is never released across the hand-off; scope stays fixed at claim time.
- Claims stay "immediately before executing": read `parrot sdd launch workers --json` before claiming each delegated group; `available == 0` ⇒ claim nothing more and list the remaining groups as `not started (worker cap)`. Inline groups do not consume a slot.
- Delegated Fast lane follows `/sdd-brief` steps 5–11 in no-interview, light-research mode with `KEY = <issue-short-id>`, `slug = <suggested_slug>`, skipping step 4 (already claimed). Frontmatter: `ledger_issue` = first issue, `ledger_issues` = every claimed issue of the group, `claim_actor` = this session's `ACTOR`. Every task carries one `` **Discovered-from**: `issue:<id>` `` line per issue. `write-index` gets `--max-severity <group.max_severity>` and one `--kind` per issue kind. Research floor not met ⇒ no brief; unclaim with the reason.
- Launch failure (G8): no `tmux` ⇒ fall back to inline for that group with a notice; any other failure ⇒ keep brief and claim, print the exact launch command, report `launch pending`.
- Hand-off report per delegated issue: `handed off to /sdd-done <KEY|FEAT-ID> (tmux: <session>)` plus the recovery line `wikitoolkit ledger unclaim <id> --reason "<why>" --actor <ACTOR>` for a worker that dies.
- Keep the inline Fast lane text (edit, test, `gh pr create --base <base_branch>`, close at the PR commit, reap) intact — it is now the `execution == "inline"` / `--inline` path.
- No inline Python beyond the existing snippets; identical bodies across twins.
- After editing: `python scripts/sdd/check_asset_sync.py --write`; `--check` exits 0.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the Claude command — *why*: canonical text.
2. Copy the body into the two twins (title/prefix adaptations only) — *why*: `test_complete_procedure_is_identical_across_hosts`.
3. Update the version sentence and its pinned copy at `test_fix_group_selection_docs.py:320` in the same commit — *why*: the guard order test reads it.
4. Add `TestFixTwins` assertions; asset sync; tests.

### `.claude/commands/sdd-fix.md` (MODIFY)
```markdown
<!-- Usage block: add one line -->
/sdd-fix ... --inline             # build every selected group in this session (pre-FEAT-965 behaviour)

<!-- Step 1 schema sentence: append `execution`, `execution_reason` to the per-group key list.
     Line 44 (occurrences 1): "1" -> "2". -->

<!-- Step 3, after the actor/claim paragraph: -->
**Worker cap (FEAT-965)**: before claiming a group whose `execution` is `delegated` (and no `--inline`), run
`parrot sdd launch workers --json`. When `available` is `0`, claim nothing more and list every remaining group
as `not started (worker cap)`; the next run picks them up. Inline groups use no slot.

<!-- Step 5, Fast lane (line 76): keep the bullet, and open its body with: -->
     When `group.execution == "inline"` or `--inline` was given, build the fix in this session as below.
     Otherwise delegate: in the same `fix-<issue-short-id>-<suggested_slug>` worktree, write a one-task brief by
     following `/sdd-brief` steps 5–11 in no-interview, light-research mode (KEY = `<issue-short-id>`, slug =
     `<suggested_slug>`, step 4 skipped: the issues are already claimed) … [FILL IN: the remaining rules from
     Key Constraints — frontmatter fields, Discovered-from lines, write-index flags, research floor], then run
     `parrot sdd launch worker <issue-short-id> --tmux --detach`. Edit no source, open no PR, close nothing.

<!-- Step 5, SDD lane (line 90): append -->
     Unless `--inline`, after `/sdd-task` launch `parrot sdd launch worker FEAT-<NNN> --tmux --detach` instead of
     implementing here; the hand-off rule of step 7 applies.

<!-- Step 6 (line 99): prepend one sentence -->
   A delegated issue is never closed here — `/sdd-done` closes it after the worker's fix merges.

<!-- Step 7: add a "**Delegated hand-off**" paragraph: the issue STAYS claimed, reported as
     `handed off to /sdd-done <KEY|FEAT-ID> (tmux: <session>)` with the unclaim recovery command; plus the
     launch-failure rules (G8). -->

<!-- ## Output: add "- Delegated groups: tmux session, `tmux attach -t <session>`, `/sdd-done <KEY|FEAT-ID>`"
     and "- Groups not started (worker cap)". -->
```

### `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'Require a successful exit and `planner_version == "1"`' test_fix_group_selection_docs.py)
# line 320: "1" -> "2"
```

### `tests/sdd/test_ledger_workflow_twins.py` (MODIFY)
```python
# APPEND inside class TestFixTwins:
    def test_all_twins_delegate_to_a_detached_worker(self):
        """FEAT-965: delegated groups launch a detached worker and hand the claim off."""
        for path in self.ALL:
            content = read_workflow_file(path)
            # FILL IN: assert "parrot sdd launch worker" , "--tmux --detach", "parrot sdd launch workers --json",
            #          "not started (worker cap)", "--inline", "handed off to" and 'planner_version == "2"' in content
```

### FILL IN checklist
- [ ] Full delegated Fast-lane paragraph from Key Constraints.
- [ ] Step 7 delegated hand-off + launch-failure paragraph.
- [ ] Output lines.
- [ ] Twin assertion test.

---

## Acceptance Criteria

- [ ] `/sdd-fix` requires `planner_version == "2"`; a delegated Fast-lane group ends with a pushed mini-brief, a launched worker and a claimed issue reported as handed off — no source edit, no PR, no close (spec AC11).
- [ ] No delegated group is claimed when `available == 0`; such groups are listed as `not started (worker cap)` (spec AC12).
- [ ] `--inline` and `execution == "inline"` groups behave as before; without `tmux` a delegated group falls back to inline (spec AC13).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0.

---

## Validation Commands

- `pytest tests/sdd/test_ledger_workflow_twins.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py -q`
- `pytest tests/sdd_scripts/test_command_contracts.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See the blueprint test block.

---

## Agent Instructions

1. **Host session only**, inside the feature worktree; never on `dev`.
2. Confirm TASK-6038, TASK-6039 and TASK-6040 are `done`.
3. Mark `in-progress`, edit the Claude command, copy to the twins, run `check_asset_sync.py --write`, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`, commit only the listed files, close with `parrot sdd task close TASK-6044 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

Done from a host session (2026-12-05), commit d12a50bcee.

- The three twins share one body again (agy identical, Codex with the `$sdd-` prefix); they now require `planner_version == "2"` and read `execution` / `execution_reason`.
- Step 3 has the worker-cap gate (`parrot sdd launch workers --json`, `not started (worker cap)`).
- Step 5: a Fast-lane group builds inline only when `execution == "inline"` or `--inline`; otherwise a one-task mini-brief plus `parrot sdd launch worker <issue-short-id> --tmux --detach`. The SDD lane launches `parrot sdd launch worker FEAT-<NNN> --tmux --detach` after `/sdd-task`.
- Steps 6–7: delegated issues are never closed here; they stay claimed and are reported as handed off, with the unclaim recovery command and the launch-failure rules.
- Step 6 wording: the blueprint asked for a sentence prepended before "two keys"; it is folded into the opening of the step so the pinned `two keys` token and the step label stay intact.
- Validation: 97 passed across the four listed test files; `check_asset_sync.py --check` exits 0.
