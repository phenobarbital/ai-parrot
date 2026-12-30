# TASK-6474: Wire closure and claim contracts across all workflow hosts

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6473
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M6. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

**Host-applied files.** `.claude/commands/sdd-done.md`, `.claude/commands/sdd-fix.md`, `.claude/commands/sdd-brief.md` and `.claude/agents/sdd-worker.md` are protected (`packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`), so they are not in the table below: a coder may not change them. The twins and packaged copies must match them and the tests compare them, so do the whole task from one host session (`/sdd-start TASK-6474`), not from a dispatched coder. A worker implementing the feature stops before this task and reports it as pending host work. Verification of the host edits: this task's Validation Commands.

## Scope

**Ladder**: R2 · reuses Existing fix/done/brief/worker workflows; verified: `.claude/commands/sdd-done.md:6` and §6 edit sites · serves G6, AC22–AC24 · est. 100 LOC for M6 (shared across its subtasks).

- Update done/fix/brief on Claude, Codex and Antigravity plus packaged copies, and both worker instruction copies.
- Use revision-bound bindings, explicit assertions, prepare/confirm/retry and guarded release consistently.
- Remove automatic force/pre-push closes and old actor-only release recipes from automatic paths; preserve explicit manual guidance where applicable.
- Keep required review/E2E/hotfix/outbox/cleanup policies and host-only publishing intact.
- Preserve the FEAT-1093 acceptance steps of `/sdd-done` (Steps 5.1, 6.1 and the Step 7 stamps): plan and prepare run after a clear acceptance check on the final HEAD, and never stamp or bypass acceptance.
- Apply the binding, assertion and closure rules to the FEAT-1092 plan lane (`/sdd-brief --plan`, delegated and inline), including voluntary withdrawal on *Cancel*.
- Update the four existing document-contract tests that pin the replaced text; keep their coverage and every unrelated assertion.

**NOT in scope**: any file outside the table and the four host-applied files, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | Scoped update described in its blueprint |
| `.agent/workflows/sdd-done.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | Scoped update described in its blueprint |
| `.agent/workflows/sdd-fix.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | Scoped update described in its blueprint |
| `.agent/workflows/sdd-brief.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | Scoped update described in its blueprint |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Scoped update described in its blueprint |
| `.codex/agents/sdd-worker.toml` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Scoped update described in its blueprint |
| `tests/sdd_scripts/test_sdd_done_brief_contract.py` | MODIFY | Pins the `--dry-run`, "Before any push", `ledger unclaim` and `--resolved-by` close text of /sdd-done |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | Pins `claim_actor: agent:sdd-brief` |
| `tests/sdd/test_ledger_workflow_twins.py` | MODIFY | Pins `ledger close`, `--resolved-by`, "two keys" and `ledger unclaim` in every /sdd-fix twin |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | MODIFY | Pins the two-key and `ledger unclaim <issue-id>` rules of /sdd-fix |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
# No Python imports: this task modifies existing workflow documents and TOML instruction text only.
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

No runtime symbols are imported. Existing document anchors and template usage are specified per file below.

### Does NOT Exist

- No automatic post_merge dispatcher exists; invoke the mandatory coordinator directly.
- No new skill, CLI mount, scheduler or workflow file is authorized; update the declared twins only.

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
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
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
      "path": ".agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_done_brief_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_sdd_brief_command_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd/test_ledger_workflow_twins.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

**From code review.** `bind-claim` and `release-claim` refuse when `PARROT_SDD_SANDBOX_BACKEND` is set. A workflow
must not wire either into a sandboxed worker, and changing a `running` or `launch_pending` binding requires the
stored supervisor (the launching process or its descendant).

**Produced by TASK-6473.** A binding with `tmux_session` must store `tmux_pane` as the pane ID
(`#{pane_id}`, for example `%3`); any other format reads as unknown.

**Produced by TASK-6468 and TASK-6469.** The validation file's `review` reference must point to a JSON object that
contains `head_sha` equal to the validated HEAD; planning and preparation reject any other review evidence.

**Owner decision (2026-12-30, spec 0.4 §2): the closeout step writes the verdict artifact.** Before `prepare`,
every host copy must: record `git rev-parse HEAD`; run `parrot sdd tests select ... --verdict --fresh` for the
tier the closeout already requires; stop if HEAD moved or a tracked file changed; write
`{"schema_version": 1, "head_sha": <HEAD>, "verdict": <that JSON>}` to an untracked file inside the worktree; and
reference it from the validation file's `artifacts` with `media_type`
`application/vnd.parrot.closure-verdict+json`, worktree-relative `relative_path`, size and SHA-256. Verify the
selector flags against the installed CLI. Never synthesize or edit a verdict.

**Required ordering for every source and installed copy (§2).**

- For an inline fast fix, choose a fresh UUID before binding, with execution key `inline:<run_id>`.
  Exclusively create the ignored worktree file `sdd/state/.brief/<run_id>/closure.index.json` under
  real directories with `type: inline`, `feature_id: inline:<run_id>`, `base_branch`, `claim_actor`,
  the exact claimed `ledger_issues`, `tasks: []` and `issue_resolutions: {}`. Never stage it.
  Pass the same path to record-resolution, plan and prepare. Run review and validation on the final
  implementation. A PR alone leaves the operation pending. Brief and plan lanes keep their own indexes.
- At the existing authorized pre-push step, compare HEAD around push-protection disable
  (`worktree_push_protection.py:157`, `worktree_signing.py:225`). Stop on signing failure or unresolved
  marker. If HEAD changed, require explicit re-attestation in the signed range, commit tracked assertion
  updates and refresh review, validation and applicable gates including acceptance checks on that HEAD.
  Preserve Step 7 stamps. Never rewrite an existing receipt. Prepare before pushing and compare HEAD again
  immediately before push. Stop on drift. Restore a previously enabled guard if handing an unpushed tree
  back to a worker. Dry runs skip mutation, including the entry retry.
- On Cancel or pre-delegation abort, the verified running supervisor requests voluntary withdrawal for
  each issue with the original binding. Preserve the staged plan. On refusal report the claim and blocker.
  Never fall back to unclaim, force or reviewed-orphan. Other recovery continues through audit and
  inactive-owner release. Do not release during launch, after handoff or over a pending closure.

Consumes the complete nine-action CLI from TASK-6473 (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py) and its dependency APIs; owns only the 22 workflow/worker documents and packaged twins (four of them host-applied) and the four document-contract tests that pin their text.

Validate this task with the existing installed-helper smoke suite and a focused review of the declared command snippets. The next task adds executable source/asset and wheel regression coverage; do not modify that future test here.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Update the canonical workflow procedures — ownership and closure must use the same commands across every lane.
2. Update host adaptations and packaged twins in the same commit — installed workers otherwise retain the defect.
3. Preserve host-specific frontmatter and TOML quoting — semantic parity does not require byte-identical host syntax.
4. Review every automatic close/release and cleanup location — remove unsafe fallbacks without weakening unrelated gates.

### `.claude/commands/sdd-done.md` (host-applied)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` (verified: .claude/commands/sdd-done.md:6)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:6)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.claude/commands/sdd-fix.md` (host-applied)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-fix — Ledger-Driven Fix Lane` (verified: .claude/commands/sdd-fix.md:1)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-fix — Ledger-Driven Fix Lane` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:1)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.claude/commands/sdd-brief.md` (host-applied)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` (verified: .claude/commands/sdd-brief.md:1)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md:1)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agent/workflows/sdd-done.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` (verified: .agent/workflows/sdd-done.md:5)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:5)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agent/workflows/sdd-fix.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-fix — Ledger-Driven Fix Lane` (verified: .agent/workflows/sdd-fix.md:5)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-fix — Ledger-Driven Fix Lane` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:5)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agent/workflows/sdd-brief.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` (verified: .agent/workflows/sdd-brief.md:5)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md:5)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agents/skills/sdd-done/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Done` (verified: .agents/skills/sdd-done/SKILL.md:6)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Done` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:6)
At host entry, skip mutation on dry-run. Otherwise retry already prepared operations once:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing gates and authorized signing, re-attest and revalidate any rewritten history.
Plan and prepare the final HEAD. Check it again before push and stop on drift.
parrot sdd closeout resolve-issues --action plan --worktree <worktree> --index <index> --base <base>
parrot sdd closeout resolve-issues --action prepare --worktree <worktree> --index <index> --base <base> --validation-file <validation.json>
Only after integration is observed:
parrot sdd closeout resolve-issues --action confirm --root <root> --operation <operation> --pr <number>
Apply the same procedure to feature, brief and inline fixes. PR-only completion reports pending.
Account for every excluded claim with explicit release, an active handoff or an unresolved blocker.
Keep pending/conflict/invalid outcomes visible; no blanket success or automatic force fallback.
Preserve advisory Jira behavior and required event-outbox/cleanup authorization gates.
# FILL IN: replace pre-push closes and ad hoc brief closes; retain clean/pushed/idle cleanup rules, AC12, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agents/skills/sdd-fix/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Fix` (verified: .agents/skills/sdd-fix/SKILL.md:6)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Fix` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:6)
For fast inline work use the ignored closure.index.json and inline:<run_id> key specified above.
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.agents/skills/sdd-brief/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Brief` (verified: .agents/skills/sdd-brief/SKILL.md:6)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# SDD Brief` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md:6)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For Cancel or abort before delegation, only the verified running supervisor may withdraw:
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason> --owner-binding <binding.json>
On refusal retain the claim and report the blocker. For separate recovery, any active match blocks release:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.claude/agents/sdd-worker.md` (host-applied)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Completion` (verified: .claude/agents/sdd-worker.md:790)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to checked commits/files and evidence. Flag deferred signing for host re-attestation.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:790)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to checked commits/files and evidence. Flag deferred signing for host re-attestation.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Deterministic task inspection and closure (FEAT-584)` (verified: .codex/agents/sdd-worker.toml:208)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to checked commits/files and evidence. Flag deferred signing for host re-attestation.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Deterministic task inspection and closure (FEAT-584)` (verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:208)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to checked commits/files and evidence. Flag deferred signing for host re-attestation.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `tests/sdd_scripts/test_sdd_done_brief_contract.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def test_fix_group_brief_closes_with_claim_actor() -> None:` (verified: tests/sdd_scripts/test_sdd_done_brief_contract.py:74)
# FILL IN: replace only the assertions on superseded closing/claiming text with the prepare/confirm,
# assertion, binding and guarded-release contract; keep every other assertion, AC12, AC22–AC23.
```

**Why**: Pins the `--dry-run`, "Before any push", `ledger unclaim` and `--resolved-by` close text of /sdd-done; the assertion must follow the new contract instead of blocking it.

### `tests/sdd_scripts/test_sdd_brief_command_contract.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def test_hand_off_launches_worker_by_default() -> None:` (verified: tests/sdd_scripts/test_sdd_brief_command_contract.py:48)
# FILL IN: replace only the assertions on superseded closing/claiming text with the prepare/confirm,
# assertion, binding and guarded-release contract; keep every other assertion, AC12, AC22–AC23.
```

**Why**: Pins `claim_actor: agent:sdd-brief`; the assertion must follow the new contract instead of blocking it.

### `tests/sdd/test_ledger_workflow_twins.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `class TestFixTwins:` (verified: tests/sdd/test_ledger_workflow_twins.py:219)
# FILL IN: replace only the assertions on superseded closing/claiming text with the prepare/confirm,
# assertion, binding and guarded-release contract; keep every other assertion, AC12, AC22–AC23.
```

**Why**: Pins `ledger close`, `--resolved-by`, "two keys" and `ledger unclaim` in every /sdd-fix twin; the assertion must follow the new contract instead of blocking it.

### `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `LIFECYCLE_RULES = (` (verified: packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:40)
# FILL IN: replace only the assertions on superseded closing/claiming text with the prepare/confirm,
# assertion, binding and guarded-release contract; keep every other assertion, AC12, AC22–AC23.
```

**Why**: Pins the two-key and `ledger unclaim <issue-id>` rules of /sdd-fix; the assertion must follow the new contract instead of blocking it.

### FILL IN checklist

- [ ] `.claude/commands/sdd-done.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.claude/commands/sdd-fix.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.claude/commands/sdd-brief.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agent/workflows/sdd-done.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agent/workflows/sdd-fix.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agent/workflows/sdd-brief.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agents/skills/sdd-done/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agents/skills/sdd-fix/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.agents/skills/sdd-brief/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.claude/agents/sdd-worker.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `.codex/agents/sdd-worker.toml` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `tests/sdd_scripts/test_sdd_done_brief_contract.py` — update only the superseded assertions; verify the fresh anchor before editing.
- [ ] `tests/sdd_scripts/test_sdd_brief_command_contract.py` — update only the superseded assertions; verify the fresh anchor before editing.
- [ ] `tests/sdd/test_ledger_workflow_twins.py` — update only the superseded assertions; verify the fresh anchor before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` — update only the superseded assertions; verify the fresh anchor before editing.

**Added after code review:** Document `--action supersede` (host-only, explicit, never automatic) with the retry guidance. Non-inline closeout needs a matching `claim_actor` or a binding whose `execution_key` equals the index `feature_id`: wire claim/bind steps so one of them exists.

## Acceptance Criteria

Covers: AC12, AC13, AC14, AC18, AC19, AC20, AC21, AC22, AC23

- [ ] AC22: all 22 documents (18 declared, 4 host-applied) use the nine-action contract appropriate to their lane; packaged/source pairs remain consistent.
- [ ] Workers record assertions and host handoffs without confirming integration or delivering events inside sandboxes.
- [ ] Features, briefs and inline fixes prepare before cleanup and confirm only after observed integration.
- [ ] AC23: existing review/E2E/hotfix/outbox gates remain intact; no generic force flag bypasses proof or ownership.
- [ ] The acceptance steps of `/sdd-done` and the plan lane of `/sdd-brief` keep their behaviour; the four document-contract tests assert the new contract without losing coverage.
- [ ] All modified Markdown/TOML remains parseable; import/help compatibility smoke checks pass.
- [ ] Each host documents final signing before prepare, the ignored inline index, and voluntary Cancel with refusal handling.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py packages/ai-parrot/tests/sdd/test_acceptance_workflow.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest tests/sdd/test_ledger_workflow_twins.py tests/sdd/test_sdd_fix_docs.py tests/sdd/test_codex_sdd_sync.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest tests/sdd_scripts/test_sdd_done_brief_contract.py tests/sdd_scripts/test_sdd_brief_command_contract.py tests/sdd_scripts/test_sdd_brief_twin_contract.py tests/sdd_scripts/test_sdd_worker_brief_contract.py tests/sdd_scripts/test_e2e_closeout_contract.py tests/sdd_scripts/test_check_asset_sync.py -q`

## Test Specification

Run the declared existing checker/smoke suite and verify each changed document against the acceptance criteria. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files and the four host-applied files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6474
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 1c7c63877d20031cce3ec77ba8c21422bf917ea4
- Closed at (UTC): 2026-12-30T11:30:24+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| limitation | A launch_pending claim binding has no automatic exit; a permanently failed launch needs a manual owner decision. |
| preexisting_reds | test_worker_notification_protocol: 2 tests expect a push step that sdd-worker.md no longer had before this task. |
| review | Self-review only, no independent reviewer. |
| seat_summary | Host session, Claude Sonnet 5.6, /sdd-start |
| validation | Task validation commands: 197 passed. Merge tier: 1 failed (test_wheel_only_foreign_repo, new argv placeholders, scenario owned by TASK-6475). Validation ran on the tree before the commit was split; the tree is identical. |
