# TASK-6639: Align worker observation and retry instructions across hosts

**Feature**: FEAT-1047 — SDD coder cheap routing and score telemetry
**Spec**: `sdd/specs/sdd-coder-cheap-tier-utility-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6637
**Assigned-to**: unassigned

## Context

Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap. See §3 M2 routing and §5 AC3–5.

## Scope

**Ladder**: R7 · reuses `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:276`, §6 gap `preferred_labels` (rg preferred_labels) · est. 245 LOC across M2 routing · policy, assignment, retry transitions · AC3–5

Update the native loop and explicit MCP allowlist where present. Send dispatched and finished observations using issued IDs and evidence before merge, including observable launch failures. Request coder_retry_native only after verified failure. Follow a returned native_retry preparation directly or resume the MCP job.

**NOT in scope**: Adding classifications, changing the shipped defaults or enabling utility operations.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/agents/sdd-worker.md` | MODIFY | Align worker observation and retry instructions across hosts |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | Align worker observation and retry instructions across hosts |
| `.agent/agents/sdd-worker/agent.md` | MODIFY | Align worker observation and retry instructions across hosts |
| `.codex/agents/sdd-worker.toml` | MODIFY | Align worker observation and retry instructions across hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | Align worker observation and retry instructions across hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | Align worker observation and retry instructions across hosts |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | Align worker observation and retry instructions across hosts |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

No imports. Preserve the existing file format.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:422` — `async def coder_record_native_observation( self, feature: str, worktree: str, execution_id: str, observation: Dict[str, Any] ) -> CoderResult:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:347` — `async def coder_prepare_native(self, feature: str, worktree: str, task_id: str, execution_id: str) -> CoderResult:`

### Does NOT Exist

No worker authority to fabricate a retry reservation or UID.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": ".codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_record_native_observation",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit.coder_prepare_native"
  ]
}
```

## Implementation Notes

TASK-6637 supplies coder_retry_native. Apply protected agent instructions on the host. Align repository and packaged copies without granting new shell capabilities.

## Implementation Blueprint

### Steps (in order)

1. Recheck the listed anchors and dependency interfaces to detect concurrent edits.
2. Update the native loop and explicit MCP allowlist where present. Send dispatched and finished observations using issued IDs and evidence before merge, including observable launch failures. Request coder_retry_native only after verified failure. Follow a returned native_retry preparation directly or resume the MCP job. Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.
3. Make the observation rule part of native dispatch before merge. A failed launch with no verifiable evidence must not authorize an extra attempt. Align the MCP tool names and preserve existing host-specific permissions.
4. Exercise the cases below to catch regressions in AC3–5.

### `.claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## Completion` .claude/agents/sdd-worker.md)
# MODIFY — `## Completion` (verified: .claude/agents/sdd-worker.md:740)
Before Completion, reconcile the dispatch instructions
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `.agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## Completion` .agents/agents/sdd-worker/agent.md)
# MODIFY — `## Completion` (verified: .agents/agents/sdd-worker/agent.md:709)
Before Completion, reconcile the dispatch instructions
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `.agent/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## Completion` .agent/agents/sdd-worker/agent.md)
# MODIFY — `## Completion` (verified: .agent/agents/sdd-worker/agent.md:368)
Before Completion, reconcile the dispatch instructions
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `.codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `developer_instructions = """` .codex/agents/sdd-worker.toml)
# MODIFY — `developer_instructions = """` (verified: .codex/agents/sdd-worker.toml:4)
Inside developer_instructions, preserve TOML quoting and update native handoff guidance.
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## Completion` packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md)
# MODIFY — `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:740)
Before Completion, reconcile the dispatch instructions
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `## Completion` packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md)
# MODIFY — `## Completion` (verified: packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:709)
Before Completion, reconcile the dispatch instructions
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` (MODIFY)

```text
# occurrences: 1 (verified: grep -Fxc `developer_instructions = """` packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml)
# MODIFY — `developer_instructions = """` (verified: packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:4)
Inside developer_instructions, preserve TOML quoting and update native handoff guidance.
Use coder_record_native_observation with the issued task and attempt UID on dispatch and finish.
On verified failure call coder_retry_native once with feature, worktree, task_id, execution_id and attempt_uid.
Use returned preparation directly. Merge remains authoritative. Never launch a fourth attempt.
# FILL IN: All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
```

**Why**: Workers own native launches. Inconsistent prompts would leave telemetry incomplete and bypass the retry cap.

### FILL IN checklist

- [ ] All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
- [ ] Verify every declared target and run the focused checks below.

## Acceptance Criteria

- [ ] All host and packaged copies agree. No duplicate preparation, local retry loop, fourth launch or observation-based acceptance. Keep non-MCP host behavior unchanged.
- [ ] All seven instruction files agree on the tool arguments and stop conditions.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_native_observations.py packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py -q`

## Test Specification

Compare all source and packaged variants and trace success, verified failure, native retry, MCP resume and cancellation.

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note

Applied on the host by the owner from `sdd/state/FEAT-1047/TASK-6639-host.patch` (the files are protected agent
configuration, so no coder or worker edited them). The patch adds one rule per copy covering observations, the
retry outcomes and stop conditions, plus `coder_retry_native` in the Claude tool allowlists; it is shorter than the
task blueprint. Verified: `test_native_observations.py` + `test_engine_dispatch.py` 100 passed,
`test_mcp_and_prompt_twins` passed, `check_asset_sync.py` clean.
