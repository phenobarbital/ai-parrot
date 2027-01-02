# TASK-7002: Documentation — wiki/sdd-tooling/sdd/worker-supervision.md

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6996, TASK-6998, TASK-6999, TASK-7000, TASK-7001
**Assigned-to**: unassigned

---

## Context

The operator page `wiki/sdd-tooling/sdd/worker-supervision.md` describes behaviour that the code
tasks of FEAT-1108 change: the minimum sampling interval (TASK-6996), the watcher launch and the
`env` requirement (TASK-6998), the removed gate (TASK-6999), the failure record (TASK-7000) and
the closed-sessions block of `status` (TASK-7001). Implements spec §10 and §3 Module 8.

---

## Scope

**Ladder**: R6 · reuses the MODIFY rows of `wiki/sdd-tooling/sdd/worker-supervision.md` in spec §6 Edit Sites · est. 0 LOC

- Edit seven passages of the existing page, as the blueprint lists them.

**NOT in scope**:
- Any code or test file.
- `wiki/_index.yaml` (the page already exists and keeps its title and summary).
- `sdd/specs/sdd-supervision.spec.md` and `.claude/commands/sdd-supervision.md`.
- Sections of the page the blueprint does not name.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/worker-supervision.md` | MODIFY | Seven passages updated to the FEAT-1108 behaviour |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# none — documentation only
```

### Existing Signatures to Use
Behaviour to document (all created by earlier tasks of this feature; confirm each in
`packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` before writing about it):
```python
_MIN_SAMPLE_SECONDS = 5.0                      # TASK-6996 — floor of the delay before a poll in grace
_TOOLS = ("tmux", "systemctl", "busctl", "env")  # TASK-6998
# _arm starts the watcher as: env -u <each WORKER_MARKERS entry> <python> -m parrot.sdd.scripts.supervision watch …   (TASK-6998)
# _HOST_SUSPEND_ENABLED no longer exists          (TASK-6999)
_FAILURE_NAME = "last-failure.json"            # TASK-7000 — mode 0600; fields schema_version, run_id, recorded_at, message
# status (text) prints: Last watcher failure (<recorded_at>): <message>      (TASK-7000)
# arm prints: the watcher exited before watching: <message>                  (TASK-7000)
# status prints closed sessions under: Closed sessions (no longer watched):  (TASK-7001)
```
Current text of the page (verified at `24c1eed180`; these lines are the anchors):
```
line 41-42:  A dry run performs the full quiet window, grace and report, then disarms at the deadline without
             calling `systemctl suspend`. Zero grace still takes a final complete poll before any dispatch.
line 44-47:  There is no configuration key and no environment variable for these values. The following are fixed
             in this release: a poll every 30 seconds, a busy threshold of 5% of one core, 20 lines of pane output
             per surviving pane in a report, a 10-second wait for `arm` to reach `watching`, and a 5-second wait for
             a revoked watcher to exit.
line 51-52:  directory is created with mode 0700 and must be owned by you. `state.json`, `control.lock`, the
             temporary files and every `report-*.md` are mode 0600. `arm` forwards the resolved absolute state home
line 62:     - `tmux`, `systemctl` or `busctl` is missing;
line 66:     - the tmux probe is inconclusive.
line 94-96:  Inspect it with `parrot sdd supervision status`, and revoke it with `parrot sdd supervision cancel`.
             `status` prints `Supervisor: armed (phase <phase>)` or `Supervisor: not armed`, plus the quiet and grace
             values, each worker's presence, quiet time and last signal, any error, and the report path.
line 139-140: - **Report write failure.** If a report cannot be written, the watcher does not suspend, removes its own
               state and exits 1. Check the state directory, then arm again.
line 144-147: - **Real suspension has not been exercised.** This release has the real-suspend gate enabled, so `arm`
               without `--dry-run` will call `systemctl suspend`. Only dry runs have been measured on a host: the second
               one passed on 2026-12-31 (`sdd/specs/sdd-supervision.spec.md`, §8). Run a full dry run on the machine you
               intend to use before you arm for real.
```

### Does NOT Exist
- ~~A separate page for the failure record or for `status`~~ — everything goes into this one page
- ~~A configuration key or environment variable for the 5-second minimum~~ — it is fixed
- ~~The failure record in `status --json`~~ — only the text output shows it
- ~~A `cancel` that deletes `last-failure.json`~~ — only the next launch deletes it

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/sdd/worker-supervision.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the frontmatter (`title`, `summary`) and every heading as they are.
- Plain operator prose, wrapped at about 110 columns like the rest of the page.
- Do not describe behaviour you did not confirm in the merged code of this feature branch.

---

## Implementation Blueprint

### Steps (in order)
1. Confirm the seven behaviours in `supervision.py` (see the contract).
2. Apply the seven edits below, top to bottom.
3. Run the Validation Command.

### `wiki/sdd-tooling/sdd/worker-supervision.md` (MODIFY)

**Edit 1 — lines 41-42.** Replace the paragraph with:
```markdown
A dry run performs the full quiet window, grace and report, then disarms at the deadline without
calling `systemctl suspend`. Zero grace still takes a final complete poll before any dispatch. That
poll comes at least 5 seconds after the previous one, so a grace below 5 seconds behaves like 5 seconds.
```

**Edit 2 — lines 44-47.** Replace the paragraph with:
```markdown
There is no configuration key and no environment variable for these values. The following are fixed
in this release: a poll every 30 seconds, at least 5 seconds between two polls during grace (CPU use is
never judged over a shorter interval), a busy threshold of 5% of one core, 20 lines of pane output
per surviving pane in a report, a 10-second wait for `arm` to reach `watching`, and a 5-second wait for
a revoked watcher to exit.
```

**Edit 3 — line 51-52.** In the sentence that lists the 0600 files, replace
`` `state.json`, `control.lock`, the temporary files and every `report-*.md` are mode 0600. `` with:
```markdown
`state.json`, `control.lock`, `last-failure.json`, the temporary files and every `report-*.md` are mode 0600.
```

**Edit 4 — line 62 and after line 66.** Replace the bullet with:
```markdown
- `tmux`, `systemctl`, `busctl` or `env` is missing;
```
and add this paragraph after the refusal list (after the bullet `- the tmux probe is inconclusive.`,
separated by a blank line):
```markdown
The marker check looks at the environment of the process itself. `arm` starts the watcher through
`env -u` for each of the four variables, so markers that a worker launch left in the tmux server's
global environment do not reach it. A `watch` started from a worker session is still refused.
```

**Edit 5 — lines 95-96.** Replace the sentence that starts with `` `status` prints `` with:
```markdown
`status` prints `Supervisor: armed (phase <phase>)` or `Supervisor: not armed`, plus the quiet and grace
values, each watched worker's presence, quiet time and last signal, any error, and the report path.
Sessions that have closed follow under `Closed sessions (no longer watched):`, with name and session ID
only. When the last watcher run failed, a `Last watcher failure (<time>): <reason>` line ends the output.
`status --json` prints the state document only.
```

**Edit 6 — lines 139-140.** Replace the bullet with these two bullets:
```markdown
- **Report write failure.** If a report cannot be written, the watcher does not suspend, removes its own
  state and exits 1. Check the state directory, then arm again.
- **Watcher failed.** A watcher started by `arm` that exits with an error stores its diagnostics in
  `last-failure.json` in the state directory, because its tmux pane closes with it. `arm` prints that reason
  when the watcher dies before `watching`, and `status` shows it until the next launch, which deletes
  the record.
```

**Edit 7 — lines 144-147.** Replace the bullet with:
```markdown
- **Real suspension has not been exercised.** `arm` without `--dry-run` calls `systemctl suspend`; nothing
  in the code holds it back. Only dry runs have been measured on a host: the second one passed on
  2026-12-31 (`sdd/specs/sdd-supervision.spec.md`, §8). Run a full dry run on the machine you intend to
  use before you arm for real.
```

---

## Acceptance Criteria

Covers: AC15

- [ ] The page states the 5-second minimum between polls in grace
- [ ] The page lists `env` as a required tool and explains the marker-free watcher launch
- [ ] The page describes `last-failure.json`, the failure line of `status` and the reason `arm` prints
- [ ] The page describes the `Closed sessions (no longer watched):` block and no longer mentions a real-suspend gate

---

## Validation Commands

- `parrot sdd techwiki check --spec sdd/specs/scripts-supervision-fixes.spec.md --root .`

---

## Test Specification

No pytest file: the page is checked by the techwiki command above and by the four acceptance
bullets (`grep -n "last-failure.json\|Closed sessions\|env -u\|at least 5 seconds\|real-suspend gate" wiki/sdd-tooling/sdd/worker-supervision.md`
must show the first four phrases and no hit for the last).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6996, TASK-6998, TASK-6999, TASK-7000, TASK-7001 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7002 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7002
- Feature: scripts-supervision-fixes
- Implementation SHA: 1ae1048bdd73d8d8d81231d5cf48a8f188843fe3
- Closed at (UTC): 2027-01-01T02:51:26+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 1 · Duration: 84s · Tokens: 96966 |
