# TASK-6474: Wire closure and claim contracts across all workflow hosts

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6473
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M6. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R2 · reuses Existing fix/done/brief/worker workflows; verified: `.claude/commands/sdd-done.md:6` and §6 edit sites · serves G6, AC22–AC24 · est. 100 LOC for M6 (shared across its subtasks).

- Update done/fix/brief on Claude, Codex and Antigravity plus packaged copies, and both worker instruction copies.
- Use revision-bound bindings, explicit assertions, prepare/confirm/retry and guarded release consistently.
- Remove automatic force/pre-push closes and old actor-only release recipes from automatic paths; preserve explicit manual guidance where applicable.
- Keep required review/E2E/hotfix/outbox/cleanup policies and host-only publishing intact.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-done.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | Scoped update described in its blueprint |
| `.claude/commands/sdd-fix.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | Scoped update described in its blueprint |
| `.claude/commands/sdd-brief.md` | MODIFY | Scoped update described in its blueprint |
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
| `.claude/agents/sdd-worker.md` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Scoped update described in its blueprint |
| `.codex/agents/sdd-worker.toml` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Scoped update described in its blueprint |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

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
      "path": ".claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".claude/commands/sdd-brief.md",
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
      "path": ".claude/agents/sdd-worker.md",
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
    }
  ],
  "contract_symbols": []
}
```

## Implementation Notes

Consumes the complete nine-action CLI from TASK-6473 (packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py) and its dependency APIs; owns only the 22 workflow/worker documents and packaged twins.

Validate this task with the existing installed-helper smoke suite and a focused review of the declared command snippets. The next task adds executable source/asset and wheel regression coverage; do not modify that future test here.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Update the canonical workflow procedures — ownership and closure must use the same commands across every lane.
2. Update host adaptations and packaged twins in the same commit — installed workers otherwise retain the defect.
3. Preserve host-specific frontmatter and TOML quoting — semantic parity does not require byte-identical host syntax.
4. Review every automatic close/release and cleanup location — remove unsafe fallbacks without weakening unrelated gates.

### `.claude/commands/sdd-done.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` (verified: .claude/commands/sdd-done.md:6)
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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

### `.claude/commands/sdd-fix.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-fix — Ledger-Driven Fix Lane` (verified: .claude/commands/sdd-fix.md:1)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.claude/commands/sdd-brief.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` (verified: .claude/commands/sdd-brief.md:1)
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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
At host entry, run one bounded retry pass for already prepared operations:
parrot sdd closeout resolve-issues --action retry --root <root>
After existing validation/review/E2E gates, plan and prepare immutable evidence:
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
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
Use a session-specific actor for claims and immediately persist its execution binding:
parrot sdd closeout resolve-issues --action bind-claim --root <root> --binding-file <binding.json>
Before delegation, persist launch_pending; after successful launch, bind the child for the same lifecycle.
Record one explicit assertion per issue, including partial/deferred outcomes:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Use the common prepare/confirm path for both inline and delegated work; an opened PR never closes an issue.
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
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
For aborted/incomplete work, audit the exact ownership and use guarded explicit release only when eligible:
parrot sdd closeout resolve-issues --action audit-claims --root <root>
parrot sdd closeout resolve-issues --action release-claim --root <root> --issue <issue> --expected-revision <event> --reason <reason>
Never automatically supply --reviewed-orphan, release across a live handoff, or bypass active-owner checks.
# FILL IN: replace old actor-only close/release snippets and preserve research/launch/review rules, AC18–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Completion` (verified: .claude/agents/sdd-worker.md:666)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to implementing commits/files and the checked review/test evidence.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:666)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to implementing commits/files and the checked review/test evidence.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `.codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Deterministic task inspection and closure (FEAT-584)` (verified: .codex/agents/sdd-worker.toml:125)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to implementing commits/files and the checked review/test evidence.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `## Deterministic task inspection and closure (FEAT-584)` (verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:125)
Record one explicit resolved/partial/deferred assertion per owned issue using:
parrot sdd closeout resolve-issues --action record-resolution --worktree <worktree> --index <index> --resolution-file <resolution.json>
Bind the assertion to implementing commits/files and the checked review/test evidence.
Report required host binding, prepare, confirm and retry actions with the exact IDs.
Never confirm a merge or publish ledger events from the worker sandbox.
Keep task completion evidence/finalization and index ownership rules intact.
# FILL IN: attach these instructions to completion and handoff; preserve host-specific configuration, AC22–AC23.
```

**Why**: Apply the same coordinator contract to this host and its packaged counterpart; retain its existing frontmatter, permissions and adaptation syntax.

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

## Acceptance Criteria

- [ ] AC22: all 22 documents use the nine-action contract appropriate to their lane; packaged/source pairs remain consistent.
- [ ] Workers record assertions and host handoffs without confirming integration or delivering events inside sandboxes.
- [ ] Features, briefs and inline fixes prepare before cleanup and confirm only after observed integration.
- [ ] AC23: existing review/E2E/hotfix/outbox gates remain intact; no generic force flag bypasses proof or ownership.
- [ ] All modified Markdown/TOML remains parseable; import/help compatibility smoke checks pass.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py -q`

## Test Specification

Run the declared existing checker/smoke suite and verify each changed document against the acceptance criteria. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

Pending implementation; populated by the deterministic finalizer after evidence validation.
