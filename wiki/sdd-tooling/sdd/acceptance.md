---
title: Acceptance and coverage at SDD closeout
summary: Trace requirements to task evidence and recover incomplete work before release.
---

# Acceptance and coverage at SDD closeout

## Purpose

A required feature (its index header sets `"acceptance_contract": "required"`) is checked against its spec's
section 5 acceptance criteria before the host closes it. For each criterion the check lists the tasks that own it,
the host's verification of those tasks, and the next action for any gap. `/sdd-done` runs it at Step 5.1, after the
task verification and the existing gates, and before confirmation. Step 6.1 repeats it immediately before the
feature timestamp is written.

Use this guide when you write a spec or its tasks, when `/sdd-done` stops on a criterion, or when an acceptance
round needs recovery.

Read the output with one limit in mind: the table shows which tasks are linked to a criterion and what ran for them.
It cannot prove the author chose the right tasks. Compare each criterion's text with its owners.

Legacy features (an index without the `acceptance_contract` key) get the same report as advisory warnings. The host
never blocks them on it, and `apply` refuses them.

## Public API

- [`parse_criteria`](ref:parrot.sdd.scripts.check_spec_criteria) reads section 5 of a spec. It is the
  `parrot sdd spec criteria` command.
- [`check_convergence`](ref:parrot.sdd.scripts.converge) builds the read-only report from the host input. It is the
  `parrot sdd converge check` command. The same module provides `parrot sdd converge apply`, the host-only writer,
  which delegates to `parrot.sdd.scripts.acceptance_actions`.

## Configuration & Parameters

**Policy.** The feature index header decides how the result is enforced:

- `"acceptance_contract": "required"` enforces the result. `/sdd-done` blocks on exits 1, 2 and 3.
- No `acceptance_contract` key means the feature is legacy and advisory.
- Any other value is invalid and blocks.

Required indexes also carry `acceptance_contract_sha`. It must equal the `digest` printed by
`parrot sdd spec criteria <spec> --json`. Closeout never rewrites it.

**Criteria (spec section 5).** Write one top-level checkbox per criterion, with a bold ID:

```markdown
- [ ] **AC1** Exporting an empty selection emits a CSV header.
```

- An ID is `AC` followed by a positive decimal. An optional hyphen and leading zeros are accepted, so `AC1`,
  `AC-1` and `AC01` name the same criterion. The canonical form is `AC1`.
- Zero, malformed IDs, IDs that collide after normalization, empty text, unnumbered bullets and template
  placeholders (`Criterion N`, angle-bracket tokens) are findings.
- Checkbox state, ID padding and order do not change the digest. Changed text does.
- Keep an ID stable across revisions. Retire a removed ID rather than renumbering the others.

**Tasks.** Each task file has exactly one `Covers: AC1, AC3` line in its Acceptance Criteria section. The index entry
lists the same IDs in `acceptance_criteria`. `parrot sdd task graph <index> --json` reports a missing, duplicate,
unknown or disagreeing reference, and reports `criterion-uncovered` for a criterion with no owner.

**Host input** (`parrot sdd converge check` and `apply`, schema 1, read from stdin). It needs one verdict for every
index task, including pending ones. Each verdict carries `verification` (`verified`, `partial`, `forced` or
`missing`), full local `commits[]`, declared `files[]`, `required_checks[]` and `runs[]`. A run names a declared
Validation Command by its `command_sha`. A `partial` verdict without a required check is invalid. No task can supply its
own host verdict.

**Exit codes.**

| Command | Exit 0 | Exit 1 | Exit 2 | Exit 3 |
|---|---|---|---|---|
| `parrot sdd spec criteria` | valid | content findings | unreadable or malformed | not applicable |
| `parrot sdd converge check` | clear or advisory | actionable gaps | invalid input or mapping | stale HEAD, index, mapping or dirty tracked files |
| `parrot sdd converge apply` | not used | paused, escalated or routed | invalid input or operational failure | stale |

`apply` never stamps feature completion.

## Usage Examples

### Read the criteria

```bash
parrot sdd spec criteria sdd/specs/sdd-acceptance.spec.md
```

Real output for the approved spec, abridged to two criteria (the text is shortened):

```text
AC1 [ ] line 489: The criteria CLI reads only §5, emits ordered IDs, text, checked state and source lines, ...
AC2 [ ] line 490: AC1, AC-1 and AC01 canonicalize identically. Collisions, zero, malformed IDs, ...
digest: b2abdbf9aa1ead4af17b317fe1d74b6afde0d5ec577d56cae830871576329d54
```

When a finding exists the line reads `digest: omitted` and each finding prints as
`finding <code> line <n>: <message>`. Exit 1 means findings and exit 2 means the file could not be read as UTF-8.

### The four-row walkthrough

The spec's section 2 example is reproduced by the lifecycle test in
`packages/ai-parrot/tests/sdd/test_acceptance_workflow.py` (`test_feature_acceptance_lifecycle`). The scenario has
four criteria:

- AC1 has a verified task (TASK-1) with three passing tests.
- AC2 has a verified task (TASK-2) but no attributable run in the input. The spec describes this as a temporary
  record that has since been removed.
- AC3 has no owning task.
- AC4 has two owners. TASK-3 passed. The original task, TASK-4, failed.

The input below is sanitized. Hashes, paths and commit IDs are placeholders. The structure, states, owners and actions
match what the test produces.

```json
{
  "schema_version": 1,
  "feature_id": "FEAT-123",
  "head_sha": "<40-hex HEAD>",
  "index_sha": "<64-hex index digest>",
  "tasks": [
    {"task_id": "TASK-1", "verification": "verified", "commits": ["<commit>"], "files": ["<declared path>"],
     "required_checks": [],
     "runs": [{"task_id": "TASK-1", "head_sha": "<HEAD>", "command_sha": "<64-hex>", "outcome": "passed",
               "passed": 3, "failed": 0, "errors": 0, "skipped": 0, "source": "host", "check_ids": []}]},
    {"task_id": "TASK-2", "verification": "verified", "commits": ["<commit>"], "files": ["<declared path>"],
     "required_checks": [], "runs": []},
    {"task_id": "TASK-3", "verification": "verified", "commits": ["<commit>"], "files": ["<declared path>"],
     "required_checks": [],
     "runs": [{"task_id": "TASK-3", "head_sha": "<HEAD>", "command_sha": "<64-hex>", "outcome": "passed",
               "passed": 1, "failed": 0, "errors": 0, "skipped": 0, "source": "host", "check_ids": []}]},
    {"task_id": "TASK-4", "verification": "verified", "commits": ["<commit>"], "files": ["<declared path>"],
     "required_checks": [],
     "runs": [{"task_id": "TASK-4", "head_sha": "<HEAD>", "command_sha": "<64-hex>", "outcome": "failed",
               "passed": 0, "failed": 1, "errors": 0, "skipped": 0, "source": "host", "check_ids": []}]}
  ]
}
```

The report (sanitized the same way) has exit code 1, because actions are proposed:

```json
{
  "schema_version": 1,
  "report_id": "<64-hex>",
  "feature_id": "FEAT-123",
  "policy": "required",
  "diagnostics": [{"code": "criterion-uncovered", "message": "Review the spec and task coverage mapping.",
                   "task_id": null, "criterion": null}],
  "rows": [
    {"criterion": "AC1", "state": "evidenced", "owners": ["TASK-1"],
     "reasons": ["Exporting the data succeeds.", "TASK-1 passed validation <command-sha>."]},
    {"criterion": "AC2", "state": "unevidenced", "owners": ["TASK-2"],
     "reasons": ["The values have labels.",
                 "TASK-2 lacks attributable passing evidence for every declared validation command."]},
    {"criterion": "AC3", "state": "uncovered", "owners": [],
     "reasons": ["The preview is available.", "No task owns this criterion.",
                 "Proposed plan_owner obligation <64-hex key>."]},
    {"criterion": "AC4", "state": "failed", "owners": ["TASK-3", "TASK-4"],
     "reasons": ["The original regression check passes.", "TASK-3 passed validation <command-sha>.",
                 "TASK-4 has a known unsuccessful validation.", "Proposed repair obligation <64-hex key>."]}
  ],
  "actions": [
    {"kind": "plan_owner", "obligation_key": "<64-hex>", "criterion": "AC3",
     "original_task_id": null, "check_id": null},
    {"kind": "repair", "obligation_key": "<64-hex>", "criterion": "AC4",
     "original_task_id": "TASK-4", "check_id": "<command-sha of the failed run>"}
  ],
  "exit_code": 1
}
```

Text mode (without `--json`) prints each diagnostic as `code: message`, then each row as
`AC4 | failed | TASK-3, TASK-4` followed by its reasons indented, then `Report <report_id>`.

Reading the four rows:

| Criterion | State | What it means | Action |
|---|---|---|---|
| AC1 | evidenced | The owner is verified and has an attributable passing run. | None. Show the reference and continue. |
| AC2 | unevidenced | The owner is verified, but its evidence does not cover every declared command. | Warning only. Not blocking. |
| AC3 | uncovered | No task owns the criterion. | `plan_owner`: a new task is needed. |
| AC4 | failed | The original owner, TASK-4, has a failed validation. | `repair`: a new task linked to TASK-4 and its failing check. |

**Apply the plan.** Write the packets for the actions. A packet is one new task per obligation, with
`obligation_key`, `title`, `task_markdown` and `depends_on`. The writer reuses open work by itself, so only missing
work needs a packet. Send `packets: []` first when unsure. A `missing` list then names the obligations that need
packets, and nothing is reserved.

```bash
FEAT_ID=FEAT-123
WORKTREE_PATH=/abs/path/to/.parrot/worktrees/feat-FEAT-123-demo
MAIN_ROOT=/abs/path/to/primary-checkout
ACCEPT_DIR="${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/$FEAT_ID"
mkdir -p "$ACCEPT_DIR"
# verification.json holds the host input shown above; apply.json is {"verification": <same input>, "packets": [...]}
parrot sdd converge check --feature "$FEAT_ID" --worktree "$WORKTREE_PATH" --json \
    < "$ACCEPT_DIR/verification.json" > "$ACCEPT_DIR/report.json"
REPORT_ID=$(jq -r '.report_id' "$ACCEPT_DIR/report.json")
parrot sdd converge apply --feature "$FEAT_ID" --worktree "$WORKTREE_PATH" \
    --base-checkout "$MAIN_ROOT" --report-id "$REPORT_ID" --json < "$ACCEPT_DIR/apply.json"
```

`--base-checkout` must be a clean checkout of the index's `base_branch`. ID reservation runs there, not in the
feature worktree. The `paused` result from the test reads:

```json
{"report_id": "<64-hex>", "disposition": "paused", "exit_code": 1,
 "message": "Implement the tasks with /sdd-start in feat-FEAT-123-demo, then run converge check again.",
 "task_ids": ["TASK-<NNN>", "TASK-<NNN>"], "created": ["TASK-<NNN>", "TASK-<NNN>"], "reused": [],
 "escalated": []}
```

The message names the worktree directory, and `/sdd-done` tells the operator to rerun `/sdd-done` instead.

**Implement and recheck.** Implement the new tasks with `/sdd-start`, then run the check again. In the test, the
recheck after the new AC3 task passes but the original AC4 failure is still present. A repair alone does not clear it.
TASK-4 must pass its own declared command at HEAD. Once every row is clear or warning-only, the check exits 0.
Step 6.1 repeats the check and compares report IDs before anything is stamped.

## Gotchas

### Checks are read-only; only apply records

- `parrot sdd converge check` writes nothing. It makes no index change, no journal, no ledger write and no round
  count. Identical inputs return the same report.
- A passed recheck is recorded only by `converge apply`. When the index still holds an unresolved round,
  Step 5.1 calls `apply` with `"packets": []` and the current report ID. That call commits only the recheck events
  and returns `paused` with an empty `task_ids`. The HEAD then moves, so rerun the declared commands, rebuild the input
  and check again.
- If `apply` answers `No blocked plan to apply.` (disposition `invalid`, exit 2), no recheck could be recorded. Keep it
  as a warning and continue.
- `--dry-run` is an `/sdd-done` option, not a `converge` option. It stops after the criterion table. No apply, ID
  allocation, issue filing or round increment happens.
- `--force` never clears an acceptance blocker. An exit of 1, 2 or 3 blocks the release. The blocked run does not push,
  open a PR, stamp completion or remove the worktree.

### Interpreting warnings

- **`unevidenced`** (exit 0 when it is the only finding). The reason names the missing source. Missing, stale,
  corrupt, cache-only, skipped-only and zero-test successes count as no passing evidence. The row warns and does not
  block. Required checks that are still pending or known failures do block.
- **`uncovered` / `criterion-uncovered`** (exit 1). No task owns the criterion. Add a `Covers:` line, or let apply
  plan a new task.
- **`failed`** (exit 1). An owner is unverified, partial, forced or missing, or it has a recorded unresolved failure.
- **Recorded test results.** A record from the test selection counts for a declared `pytest <file>` command when it
  ran that file once at HEAD with every test passing or skipped, and the file has no `integration`, `e2e` or
  `real_llm` marker. Records that hold several suites or were rerun do not count; add a fresh host run instead. A
  recorded failure inside the declared files clears once every declared command passes on the host. One outside
  them clears only when the recorded selection is rerun green.
- **Stale** (exit 3). HEAD changed, the index changed, or tracked files are dirty. Commit or revert, rebuild
  `verification.json` from a fresh verification, and rerun the check. A changed §5 digest also gives exit 3, with
  diagnostic `criteria-stale`. Review each affected criterion's owners first. Then set `acceptance_contract_sha` to
  the new digest from `parrot sdd spec criteria --json`.
- **Invalid** (exit 2). Malformed JSON gives `Invalid host verification JSON.`. Unknown fields, a partial verdict without
  a required check, or a run whose `command_sha` is not a declared Validation Command also make the input invalid.
  Correct the input and rerun. Never pad it with an attestation.
- **Legacy** features. Warnings only. `apply` refuses with `Legacy features have advisory findings only.`

### Retry limits and escalation

- A batch of new work is assigned as round 1. Round 2 is assigned only after its recheck fails.
- While the tasks of an assigned batch are not closed (`done` or `done-with-issues`), `apply` returns `paused` with
  those IDs in `task_ids`. Pending work does not consume a round.
- Identical observations do not consume a round, and neither do dry runs or invalid input.
- After the second unsuccessful recheck, `apply` returns `escalated` with the escalated obligation keys and
  `task_ids`. The message is `Two remediation rounds failed. No further tasks will be created.` No third batch is
  created. Later runs with unchanged inputs repeat the `escalated` answer without writing anything. A human decides.
- A successful recheck can still close the obligation.

### Recovery

If publication was interrupted (the journal has `files` and tracked files are dirty), run `apply` with the
journal's `report_id` and `"packets": []` directly; `check` would only answer stale.

Every recovery rerun uses the same feature, the same worktree and the same host input. Do not edit `acceptance_rounds`
by hand. The journal and lock live in the Git common directory, under `parrot-acceptance/`. Find that directory with
`git -C <base-checkout> rev-parse --path-format=absolute --git-common-dir`.

- **Stale report** (exit 3, `The report changed. Run the check again.`). Rerun `check` and then `apply` with the new
  report ID.
- **Lock held** (exit 2, `Another apply holds this feature.`). Wait until the other apply finishes, then rerun
  `check` first.
- **Missing packets** (`paused` with a `missing` list). Nothing was reserved. Supply the packets for the listed
  obligation keys and rerun with the same report ID.
- **Uncertain reservation** (exit 2, `An ID reservation has an uncertain outcome. Reconcile the ID ledger, then remove
  the journal.`). The journal state is `reserving`. Reconcile the ID ledger on the base branch by hand. Do not guess IDs
  and do not retry blindly. Remove `<feature>.json` from that directory only after the ledger is reconciled.
- **Reserved IDs, not yet published** (journal state `reserved`). Rerun `check`, then `apply` with the same report ID.
  The apply reuses the journaled IDs when the obligation keys match, and republishes the staged files. A mismatch
  returns exit 2 with `Reserved IDs belong to other obligations.`
- **Completed feature** (`routed`, exit 1). The feature is unchanged and `issue_ids` lists the ledger issues. Hand each
  one to `/sdd-fix <issue-id>`. The issue title carries the marker `[converge:<obligation key>]`, so a rerun reuses an
  open or claimed issue instead of filing a duplicate. If the lookup fails, the result is exit 2 with
  `The ledger lookup failed. Nothing was filed.`
- **Uncertain issue filing** (exit 2, `An earlier issue filing has an uncertain outcome. Reconcile the ledger, then
  remove the journal.`). Check `wikitoolkit ledger list --kind feature_gap --json` for the marker. If the issue exists,
  rerunning apply reuses it and clears the journal. If it is absent, remove the journal only after you confirm the
  ledger has no such issue.

### Safe retry

- Rehearse the whole flow in a scratch clone. The test fixture does this with a bare local `origin` and the `file`
  transport. Nothing in `verification.json`, the packets or the report needs credentials: they contain identifiers,
  digests and verdicts only.
- Use the operator's normal local session for `wikitoolkit` and the Git remote. Never paste tokens into the input or
  the packets.
- Never retry an uncertain reservation or an uncertain filing by hand. Reconcile first, as described above.

## Related

- [Closeout hooks](closeout-hooks.md) — the `on_failure` event that `/sdd-done` runs when a required gate blocks.
- [Delegated fix lane](delegated-fix-lane.md) — how `/sdd-fix` drains work for a completed feature.
- [Ledger issue and fix group identifiers](ledger-fix-groups.md) — finding the issue IDs that `routed` returns.
- [Ledger outbox](ledger-outbox.md) — how ledger writes reach the base branch.
- [Test selection and the Validation Contract](test-selection-validation-contract.md) — where declared validation
  commands and host-deferred checks come from.
- [Guide to using the SDD slash commands](GUIDE.md) — the command reference that `/sdd-done` and `/sdd-task` follow.
