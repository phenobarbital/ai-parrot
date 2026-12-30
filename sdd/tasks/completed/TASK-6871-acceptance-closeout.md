# TASK-6871: Integrate host verification, remediation and the PR table

**Feature**: FEAT-1093 — Acceptance and coverage for sdd-done
**Spec**: `sdd/specs/sdd-acceptance.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6863, TASK-6868
**Assigned-to**: unassigned

---

## Context

The host is the only actor that sees current verification, reconciled tests and the release decision together. See §2 and §3 M5 of the approved spec.

## Scope

**Ladder**: R7 · reuses Dispatch at `packages/ai-parrot/src/parrot/sdd/cli.py:299`. Does NOT Exist D5 (query: `rg 'converge check' .claude/commands .agent/workflows .agents/skills`) · est. 190 LOC for M5 across all its tasks.

- Ship the Claude verification and repair flow.
- Update Antigravity closeout.
- Ship the Antigravity host checks.
- Update Codex host verification.
- Ship the Codex closeout flow.

**NOT in scope** — No new reviewer or worker behavior. Never instruct a delegated coder to edit a protected source.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | Ship the Claude verification and repair flow. |
| `.agent/workflows/sdd-done.md` | MODIFY | Update Antigravity closeout. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | Ship the Antigravity host checks. |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | Update Codex host verification. |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | Ship the Codex closeout flow. |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No new Python imports required for these edits.

### Existing Signatures to Use

- `def load_records(feature_id: str) -> tuple[dict[str, TaskTestRecord], list[str]]` — `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py:487`.
- `def is_protected_agent_config(path: str) -> bool` — `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22`.

Match the ordering in `.claude/commands/sdd-done.md:281-324,372-429,475-478` and `.agents/skills/sdd-done/SKILL.md:158-192`. Keep non-acceptance gates authoritative.

### Does NOT Exist

- No criterion gate exists in host closeout. A pre-PR hook alone cannot supply reconciled host verdicts.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py#load_records",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py#is_protected_agent_config"
  ]
}
```

## Implementation Notes

### Pattern to Follow

Building the check input (as `converge` from TASK-6866 enforces it):

- Every `runs[]` entry must use a declared Validation Command; any other `command_sha` makes the whole input
  invalid. To prove a deferred test or suite, run the declared command with per-test output and list the
  `check_id` in that run's `check_ids[]` only when the output shows it ran and passed.
- Digests, keys and shapes follow spec §2 (Encoding and report shape).
- Do not call `converge` for briefs or hotfixes.

Needs the new feature timestamp ownership rule from TASK-6863. Needs mounted converge check and apply verbs from TASK-6868.

### Key Constraints

Preserve unrelated instructions and host-specific differences. Match installed behavior and avoid overwriting whole procedures from another host.

### References in Codebase

- Approved contract at `sdd/specs/sdd-acceptance.spec.md:369` and §6. Base checked at `ecbe0f8d46`.
- `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:372` — one exact anchor.
- `.agent/workflows/sdd-done.md:371` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:371` — one exact anchor.
- `.agents/skills/sdd-done/SKILL.md:158` — one exact anchor.
- `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:158` — one exact anchor.

## Implementation Blueprint

### Steps (in order)

1. After existing tests and pre-PR hooks, compute fresh task verdicts and form the §2 host envelope. Print every criterion, owner, evidence reason and action before writing state. A dry run ends at the report.
2. Bind the check to the worktree and local HEAD. Explain each exit. For 1, build only complete scoped packets and invoke apply with the expected digest and clean base checkout. Show IDs, pause for implementation or escalation and stop before release. Exit 2 or 3 requires correction without allocation.
3. Require rechecking after confirmation and comparing report IDs immediately before the existing stamp. Preserve an earlier timestamp. Reject force bypass, retain earlier hard stops and include rows, warnings and evaluated HEAD in the PR.
4. Keep the legacy flow advisory and brief/hotfix handling unchanged. Verify host-owned text against shipped assets and test all host variants.

### Host-applied verification only

The host owns the protected sources. Do not write, stage or claim them as coder targets. Before dispatch the host must apply the corresponding contract from the paired block below. Verify each anchor and compare the affected behavior after application. Record missing host work as outstanding.

- `.claude/commands/sdd-done.md:372` — anchor `### 5. Build Verification Report` (one exact occurrence). Verify against `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md`.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:372)
# occurrences: 1 (verified: grep -Fxc -- '### 5. Build Verification Report' packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md)
### 5. Build Verification Report
After host verification and existing gates, supply §2 schema-1 input on stdin to
parrot sdd converge check --feature <FEAT> --worktree <worktree> --json
Present criterion rows before writes. Dry run ends here. Legacy warnings never create work.
Exit 1 on a required feature blocks even under force. Build only scoped packets and run
parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json
Pause after application. Show assigned IDs or ledger issue and the retry command. Escalate after two unsuccessful attempts.
On invalid or stale input stop without writes. On clear, confirm and recheck identical inputs before the first feature stamp.
Keep every existing release check. Include evaluated HEAD, outcomes, warnings and evidence references in the PR.
# FILL IN: Integrate the table and recheck into this host’s actual order, including force and timestamp handling — bounded by AC15
```

**Why** — Host classification is available only after reconciliation. Snapshot it before any completion edits.

### `.agent/workflows/sdd-done.md` (MODIFY)

```text
# Anchor (verified: .agent/workflows/sdd-done.md:371)
# occurrences: 1 (verified: grep -Fxc -- '### 5. Build Verification Report' .agent/workflows/sdd-done.md)
### 5. Build Verification Report
After host verification and existing gates, supply §2 schema-1 input on stdin to
parrot sdd converge check --feature <FEAT> --worktree <worktree> --json
Present criterion rows before writes. Dry run ends here. Legacy warnings never create work.
Exit 1 on a required feature blocks even under force. Build only scoped packets and run
parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json
Pause after application. Show assigned IDs or ledger issue and the retry command. Escalate after two unsuccessful attempts.
On invalid or stale input stop without writes. On clear, confirm and recheck identical inputs before the first feature stamp.
Keep every existing release check. Include evaluated HEAD, outcomes, warnings and evidence references in the PR.
# FILL IN: Integrate the table and recheck into this host’s actual order, including force and timestamp handling — bounded by AC15
```

**Why** — Host classification is available only after reconciliation. Snapshot it before any completion edits.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:371)
# occurrences: 1 (verified: grep -Fxc -- '### 5. Build Verification Report' packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md)
### 5. Build Verification Report
After host verification and existing gates, supply §2 schema-1 input on stdin to
parrot sdd converge check --feature <FEAT> --worktree <worktree> --json
Present criterion rows before writes. Dry run ends here. Legacy warnings never create work.
Exit 1 on a required feature blocks even under force. Build only scoped packets and run
parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json
Pause after application. Show assigned IDs or ledger issue and the retry command. Escalate after two unsuccessful attempts.
On invalid or stale input stop without writes. On clear, confirm and recheck identical inputs before the first feature stamp.
Keep every existing release check. Include evaluated HEAD, outcomes, warnings and evidence references in the PR.
# FILL IN: Integrate the table and recheck into this host’s actual order, including force and timestamp handling — bounded by AC15
```

**Why** — Host classification is available only after reconciliation. Snapshot it before any completion edits.

### `.agents/skills/sdd-done/SKILL.md` (MODIFY)

```text
# Anchor (verified: .agents/skills/sdd-done/SKILL.md:158)
# occurrences: 1 (verified: grep -Fxc -- '6. Present verification report:' .agents/skills/sdd-done/SKILL.md)
6. Present verification report:
After host verification and existing gates, supply §2 schema-1 input on stdin to
parrot sdd converge check --feature <FEAT> --worktree <worktree> --json
Present criterion rows before writes. Dry run ends here. Legacy warnings never create work.
Exit 1 on a required feature blocks even under force. Build only scoped packets and run
parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json
Pause after application. Show assigned IDs or ledger issue and the retry command. Escalate after two unsuccessful attempts.
On invalid or stale input stop without writes. On clear, confirm and recheck identical inputs before the first feature stamp.
Keep every existing release check. Include evaluated HEAD, outcomes, warnings and evidence references in the PR.
# FILL IN: Integrate the table and recheck into this host’s actual order, including force and timestamp handling — bounded by AC15
```

**Why** — Host classification is available only after reconciliation. Snapshot it before any completion edits.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` (MODIFY)

```text
# Anchor (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:158)
# occurrences: 1 (verified: grep -Fxc -- '6. Present verification report:' packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md)
6. Present verification report:
After host verification and existing gates, supply §2 schema-1 input on stdin to
parrot sdd converge check --feature <FEAT> --worktree <worktree> --json
Present criterion rows before writes. Dry run ends here. Legacy warnings never create work.
Exit 1 on a required feature blocks even under force. Build only scoped packets and run
parrot sdd converge apply --feature <FEAT> --worktree <worktree> --base-checkout <base-checkout> --report-id <digest> --json
Pause after application. Show assigned IDs or ledger issue and the retry command. Escalate after two unsuccessful attempts.
On invalid or stale input stop without writes. On clear, confirm and recheck identical inputs before the first feature stamp.
Keep every existing release check. Include evaluated HEAD, outcomes, warnings and evidence references in the PR.
# FILL IN: Integrate the table and recheck into this host’s actual order, including force and timestamp handling — bounded by AC15
```

**Why** — Host classification is available only after reconciliation. Snapshot it before any completion edits.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` — Integrate the table and recheck into this host’s actual order, including force and timestamp handling (AC15).
- [ ] `.agent/workflows/sdd-done.md` — Integrate the table and recheck into this host’s actual order, including force and timestamp handling (AC15).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` — Integrate the table and recheck into this host’s actual order, including force and timestamp handling (AC15).
- [ ] `.agents/skills/sdd-done/SKILL.md` — Integrate the table and recheck into this host’s actual order, including force and timestamp handling (AC15).
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` — Integrate the table and recheck into this host’s actual order, including force and timestamp handling (AC15).

## Acceptance Criteria

Covers: AC5, AC6, AC7, AC8, AC9, AC10, AC12, AC13, AC14, AC15, AC16

Verify the portions of these feature criteria assigned in Scope. Record the checks performed on this task's own files.

- [ ] **AC5** Finalizing the last required task preserves its note and stamp while leaving feature completion unset. Status distinguishes ready from closed. A confirmed fresh host pass stamps once.
- [ ] **AC6** The host presents every criterion and all covering tasks with reasons and proposed actions before writes. An unowned criterion and any failed or unverified owner block even under force.
- [ ] **AC7** Only verified owners with attributable passing checks yield evidenced. Missing, stale, corrupt, cache-only, skipped-only and zero-test successes warn as unevidenced. Required pending checks and known failures still block.
- [ ] **AC8** Same inputs yield the same report. Invalid, stale or unsafe inputs return 2 or 3 without tasks or completion. A changed HEAD, mapping or evidence invalidates prior confirmation.
- [ ] **AC9** A dry run and the check verb perform no acceptance mutations, reservations, issue writes or retry increments. No extra reviewer, provider or worker check runs.
- [ ] **AC10** Open gaps automatically reuse existing work or allocate only missing IDs, commit valid pending tasks and provenance with the index and pause before release.
- [ ] **AC12** Rechecking the same attempt consumes no round. Two unsuccessful implementation rounds trigger one escalation and no third batch.
- [ ] **AC13** A green repair alone leaves an original failure open. Fresh positive revalidation of all failed obligations permits recovery and keeps failure history.
- [ ] **AC14** Completed features retain their timestamp and task set. One open or claimed ledger issue per obligation routes to sdd-fix using the spec parent. Ledger errors stay visible.
- [ ] **AC15** Existing test selection, E2E, lint, documentation, hook, Jira, approval and release gates are preserved. The PR contains the criterion table, warnings and evaluated HEAD.
- [ ] **AC16** All three source and installed workflows agree on the new contracts. CLI help, §4 tests and the isolated wheel scenario pass with no added dependency or undeclared public surface.

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_done_hooks_contract.py -q`
- `pytest tests/sdd_scripts/test_sdd_done_brief_contract.py -q`

## Test Specification

Exercise the targeted regression commands and the following observable case. Keep the legacy flow advisory and brief/hotfix handling unchanged. Verify host-owned text against shipped assets and test all host variants.

## Agent Instructions

1. Work in the FEAT-1093 feature worktree. Check dependencies in `sdd/tasks/index/sdd-acceptance.json` before starting and record in-progress status through the normal SDD lane.
2. Recheck the approved spec and contract against the dependency tip. Stop on missing anchors or unsupported scope. Complete every bounded FILL IN before submission.
3. Run the validation commands with the worktree sources first on PYTHONPATH. Capture results under artifacts/logs/ and keep any unexecuted required checks explicit.
4. Commit only declared deliverables. Use `parrot sdd task finalize` with real TaskCompletionEvidence for the implementation HEAD. Let it own the Completion Note and active-to-completed move.

## Completion Note


- Task: TASK-6871
- Feature: sdd-acceptance
- Implementation SHA: 3c621768b229b6e1d77190e32a5357ddfc1a08da
- Closed at (UTC): 2026-12-29T15:00:15+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 · Duration: 317s · Tokens: 196712 |
