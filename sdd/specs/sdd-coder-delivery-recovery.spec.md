---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd-coder, fidelity, recovery, worktrees, mcp]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
---

# Feature Specification: SDD Coder delivery recovery

**Feature ID**: FEAT-1039
**Date**: 2026-12-16
**Author**: Jesus Lara with Codex
**Status**: approved
**Target version**: next minor release

## 1. Motivation & Business Requirements

### Problem Statement

HOTFIX-sdd-sandbox-baseline-1 at 60a07edf0c listed probable files in prose. The parser recognized zero targets. After a reported 373-second Kimi-K3 attempt the worker recorded a fidelity rejection and reimplemented the task. The attempt branch still pointed at its fork. We cannot verify the rejected implementation or estimate reusable work from that branch.

### Goals

1. Reject invalid implementation contracts before paying for dispatch.
2. Preserve recoverable rejected work, including changes outside commit history.
3. Require an evidence-backed review before replacement or disposal.
4. Prefer repair and selective reuse, preserving the existing merge controls.
5. Enforce retention in the engine and measure outcomes separately from model faults.

### Non-Goals

No automatic scope expansion, manual merges, changes to sandbox permissions, automatic model blame, global patch archive, or reconstruction of deleted historical attempts.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:7658d7404e2512d8abd69a951b416ac68d2a1c55adf193e4f81ddf006c834aec evaluation_digest=sha256:ebf8fd26c8a7f716f77d3163e339823b69796fd99f1aed04671f4ed5180f3e27 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Keep the original attempt outcome for compatibility. Add a separate durable recovery state per attempt. A rejection stops integration. Only a recorded decision can release work for disposal or authorize a replacement. A successful transfer alone never means the task passed.

### Component Diagram

```text
plan → admission → native or MCP attempt → normal acceptance → existing cleanup
           ↓ invalid             ↓ rejected with work or unknown state
      correct task          recovery_review_required → inspect → resolve
                                    ↑                          ↓
                                    └── failure/stale ── transfer_pending → verified transfer
                                                               or documented discard
                                                                     ↓
                                                            cleanup eligible
```

### Integration Points

| Component | Responsibility |
|---|---|
| Scheduler and engine | Read the authoritative task, guard all dispatch and settlement paths. |
| Evidence store and inspection | Bind a bounded report to private content and existing validation references. |
| Worker and toolkit | Review each path, request one disposition and verify the resulting candidate. |
| Engine cleanup | Check durable eligibility before calling the existing worktree manager. |

### Data Models

Use strict Pydantic v2 request and receipt models in models.py. Extend TaskResult with optional recovery_state, attempt_uid and snapshot_digest. Preserve diagnostics, outcome and original failure classification. Key records by canonical repository/worktree, feature, execution_id, task_id and attempt_uid. Include fork and head SHA, contract digest, model/backend/seat, validation references or unknown, capture status, manifest digest, timestamps and revision. Never trust caller-supplied ownership, model identity, validation status or filesystem destinations.

### New Public Interfaces

Expose the two MCP tools in M3. Retain existing success shapes and add machine-readable error details. Older clients that ignore the new fields still encounter engine enforcement.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 | R2 | parse_task_files — verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:43 | AC1 | admission checks | 45 |
| M2 | R7 | ExecutionEvidenceStore metadata, gap A in §6 | AC2–3 | private snapshot and durable record | 210 |
| M3 | R7 | delivery_report, gap B in §6 | AC4 | review tools and receipts | 145 |
| M4 | R7 | check_fidelity, gap C in §6 | AC5–6 | selective transfer and verification | 150 |
| M5 | R7 | cleanup, gap D in §6 | AC7–8 | retention guard and workflow | 90 |

Totals: 5 modules, 1 R2, 4 R7, ~640 production lines excluding tests and guidance.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | shared parser, error and dispatch matrix below | — |
| M2 | no | immutable captures | requires review of crash consistency and confinement |
| M3 | yes | signatures and decision schema below after M2 | — |
| M4 | no | verified transfer | requires review of race and path handling |
| M5 | yes | explicit retention matrix after M2–4 | — |

### Module 1: Contract admission

**Files** engine.py, test_delivery_recovery.py. Use the same task lookup and parser for briefs and indexed tasks. Surface invalid tasks individually in plan. Re-read before run_chunk, prepare_native and retry reservations, including direct calls bypassing plan. Reject a mixed direct chunk before any launch, identifying offending IDs. Treat every implementation dispatch as requiring at least one concrete permitted path. Read-only inspection remains available. Require one backticked repo-relative file per table row or dash bullet. Reject ambiguous multiple targets, traversal, absolute paths, globs and protected paths. Return task path, section and a valid example. Never infer permissions from prose or from the attempted diff. Only the task owner may correct the declaration. Bind the normalized target set and task content digest to the attempt. A changed contract requires replanning and fresh checks.

#### Interface Skeletons

```python
def _require_contract(task_md: str) -> tuple[str, ...]:
    """Validate declared paths before allocation or raise invalid_task_contract without charging a seat."""
```

Reuse parse_task_files (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:43). No attempt, model suspension, feedback or retry charge on invalid input.

### Module 2: Preserve rejected deliveries

**Files** recovery.py, models.py, engine.py, test_delivery_recovery.py. Mark attempts held durably before first writes. On settlement inspect every unaccepted attempt, including early exits, interrupted validations and native deliveries. Any fidelity violation, changed delivery or uncertain inventory requires review. Only verified empty failures may use normal retries without review. Keep existing conflict protection independently.

#### Interface Skeletons

```python
async def capture_attempt(attempt_uid: str) -> RecoverySnapshot:
    """Resolve owned idle work, persist immutable files and hashes, retain originals on any capture error."""
```

Engine method backed by recovery.py. Under an attempt lock, capture fork-to-HEAD, HEAD-to-index, index-to-working-tree and untracked content separately. Use NUL-safe paths, binary-safe data, modes, deletions and both sides of renames. Include declared ignored deliverables. Preserve distinct staged and unstaged bytes for the same path. Do not follow symlinks, read outside the root, archive credentials or indiscriminately copy ignored files. Mark excluded, unsafe, large or unreadable items explicitly and keep originals held. Store private blobs outside Git and worker-controlled paths with owner-only permissions. Use bounded streaming, atomic publication and digest verification. Recheck inventory before and after capture. Persist metadata via ExecutionEvidenceStore (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:170), keeping raw bytes out of MCP logs and published artifacts. On storage failure return recovery_capture_failed and retain work. Missing state is never permission to delete.

### Module 3: Mandatory review

**Files** toolkit.py, models.py, engine.py, recovery.py, test_delivery_recovery.py. Register both tools alongside coder_delivery_report. Reuse execution ownership and evidence paging. Return changed paths, tracked layers, scope classification, original diagnostic, available checks, bounded redacted diff excerpts and a cursor. Include an explicit unavailable reason for non-previewable items. Bind the completed report receipt to its reviewer, attempt, revision and digest after all pages are retrieved. Require a disposition and rationale covering every path, including excluded paths. A receipt proves report retrieval, not human attention.

#### Interface Skeletons

```python
async def coder_recovery_report(self, feature: str, worktree: str, task_id: str, execution_id: str,
                                attempt_uid: str, cursor: str | None = None) -> CoderResult:
    """Inspect one authorized snapshot without executing content. Reject foreign or stale cursors."""

async def coder_resolve_recovery(self, feature: str, worktree: str, task_id: str, execution_id: str,
                                 attempt_uid: str, resolution: RecoveryResolution) -> CoderResult:
    """Validate complete review evidence and atomically record a decision. Never merge or erase on error."""
```

RecoveryResolution requires report_ref, snapshot_digest, revision, request_id, decision, reason, review_evidence and per-path records (path, layer, reuse or exclude, reason). Identical retries return the receipt. Reject conflicting replays, stale bytes, wrong ownership and missing review as recovery_conflict, recovery_stale, recovery_scope_mismatch and recovery_review_required respectively. Serialize competing decisions with compare-and-swap. Block replacement, automatic retry, fallback and worker self-implementation while review is pending. Surface pending IDs to plan and resume.

### Module 4: Prefer repair and reuse

**Files** engine.py, recovery.py, test_delivery_recovery.py. The worker first evaluates adoption, then partial reuse or repair before replacement. Record why a less disruptive option failed.

| Decision | Required behavior |
|---|---|
| adopt | Revalidate all changes against the corrected authoritative contract in a clean candidate. No direct merge. |
| salvage | Transfer selected safe file versions only. Document each omission and remaining work. |
| repair | Seed a fresh attempt for the same eligible seat with selected work, diagnostics and required corrections. |
| redispatch | Seed another eligible seat with the reviewed subset and evidence. Record why repair was unsuitable. |
| discard | Require no reusable work, path-specific reasons and evidence. Only then allow a clean restart under existing routing rules. |

#### Interface Skeletons

```python
async def _transfer_reviewed(self, attempt_uid: str, resolution: RecoveryResolution) -> RecoveryReceipt:
    """Materialize authorized versions into an owned fresh candidate and verify hashes before releasing originals."""
```

Recheck current base, scope, safe paths and protected configuration before writes. Do not execute captured hooks or restore private Git state. Refuse collisions, path aliases, symlink escapes, changed base or missing content. For a selected path with multiple versions require an explicit layer. Preserve the source while transfer_pending. Verify candidate bytes and durable ownership before allowing source cleanup. On failure retain source, return to review with cause and invalidate stale receipts. Recovered candidates inherit retention and normal seat eligibility, budget, fidelity, import, lint, test, review and merge gates. A failed candidate cannot erase the last copy. Never auto-approve a widened contract.

### Module 5: Cleanup, guidance and metrics

**Files** engine.py, recovery.py, worker and wiki files in §6, test_delivery_recovery.py.

#### Interface Skeletons

```python
async def _require_cleanup_clear(self, execution_id: str) -> None:
    """Check durable holds under lock before any removal. Raise recovery_pending for unresolved or unknown state."""
```

Preflight all owned managers before the first removal. Keep active-work, validation and conflict checks. Apply the hold regardless of keep_conflicted, including orphan cleanup and restart. Serialize cleanup with capture and resolution. A decision pending transfer cannot release the source. Prevent end_execution from abandoning a hold. Resume under the same authenticated ownership after restart, restoring reservations from durable evidence only after verifying inactivity. Unknown ownership or missing records require explicit operator reconciliation. Legacy clean accepted attempts remain compatible. Never silently delete orphaned dirty work.

After eligible cleanup remove private payloads and keep a minimal audit receipt. Derive counts per model, outcome, decision and cause from unique receipts, including selected versus excluded paths and failed transfers. Report pending and unknown separately. Distinguish invalid contract, infrastructure and verified implementation defects. Do not issue model feedback or suspension for a contract error alone. Update both hosts and packaged copies, including Claude tool permissions and the attempt-3 fallback instruction.

## 4. Test Specification

### Unit Tests

| Test | Module | Observable result |
|---|---|---|
| test_contract_admission | M1 | Prose-only hotfix, malformed and protected targets block before allocation. Valid table and bullet tasks pass on both entry points. |
| test_snapshot_roundtrip | M2 | Reconstruct mixed Git layers byte-for-byte, including binary, deletion, rename and paths with spaces. |
| test_review_binding | M3 | Incomplete, foreign, stale and competing decisions cannot release work. Exact replay has one receipt. |
| test_recovery_matrix | M4 | All five choices enforce scope, routing and verification. Failed transfer retains source. |
| test_cleanup_hold | M5 | Both conflict flags, restart, unknown state and cleanup racing capture preserve pending work. Metrics count each final decision once. |

### Integration Tests

Use real temporary Git repositories with linked worktrees, a fake dispatcher and native reservation fixtures. Exercise both brief and feature indexes. Reproduce the prose-only task with zero seat calls. Simulate a previously admitted rejection with no commits, useful untracked tests and a forbidden edit. Restart the engine, inspect the report, salvage only tests, repair the implementation and validate before merge. Verify no forbidden bytes enter the candidate, no premature deletion occurs and only the authorized original becomes removable. Repeat with failed disk writes, interrupted handoff, changed contract and an unrelated execution. Check worker asset parity and both MCP registrations. No network or provider required.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_dispatch.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_toolkit.py
markers: none

### Test Data / Fixtures

Use synthetic content only. Include a staged file edited again after staging, an ignored declared file, a symlink outside the fixture and a protected canary. Assert original hashes and zero leaked content in telemetry.

## 5. Acceptance Criteria

- [ ] AC1 Invalid implementation contracts produce invalid_task_contract before MCP or native launch, including retries. No seat charge or penalty.
- [ ] AC2 Rejected work survives without commits. Each layer, scope mismatch and validation reference is inspectable or explicitly unavailable.
- [ ] AC3 Capture failure, stale inventory and interrupted execution retain the original. No private payload appears in logs.
- [ ] AC4 Review is mandatory before a replacement. Both tools enforce identity, full coverage, stale detection, concurrency and replay.
- [ ] AC5 All five decisions produce auditable evidence. Discard without justification fails. Repair is considered before redispatch.
- [ ] AC6 Only reviewed, authorized bytes transfer. No handoff bypasses validation or merge rules. Failed transfer loses no work.
- [ ] AC7 Cleanup returns recovery_pending before deletion even after restart or with conflict protection disabled. Verified transfer or documented discard releases only the applicable hold.
- [ ] AC8 Host guidance and packaged assets agree. Counts distinguish recovery, discard, pending and contract errors from confirmed model defects.

## 6. Codebase Contract

Verified on dev at 1e26eda88e82fdd5d6d25f973feea1389a0fa7aa. Paths below are repository relative. SDD coder source prefix is packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/.

### Verified Imports

- parrot.flows.dev_loop.sdd_coder.fidelity — parse_task_files and check_fidelity at packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:43 and :70.
- parrot.flows.dev_loop.sdd_coder.models — TaskResult, CoderResult and CoderDeliveryReportArgs at models.py:494, :685 and :793.
- parrot.flows.dev_loop.sdd_coder.evidence — ExecutionEvidenceStore at evidence.py:154.

### Existing Class Signatures

- parse_task_files(task_md: str) -> List[str] reads the first backticked token per row or bullet.
- ExecutionEvidenceStore.put_artifact(self, execution_id: str, payload: BaseModel) -> EvidenceRef at evidence.py:170.
- cleanup(self, feature: str, worktree: str, keep_conflicted: bool = True, execution_id: Optional[str] = None) at engine.py:3545.

### Integration Points

| Change | Existing boundary | Verified at |
|---|---|---|
| Admission | plan, prepare_native, run_chunk | engine.py:1978, :2523, :4978 |
| Capture | undeclared leftovers and consolidation callers | engine.py:3221, :3497, :4704, :4777, :4962 |
| Review | dirty and untracked summary, toolkit argument map | inspection.py:320, toolkit.py:103 |
| Retention | end_execution and manager cleanup | engine.py:1039, :3574 and packages/ai-parrot/src/parrot/flows/dev_loop/worktree_manager.py:335 |

### Does NOT Exist (Anti-Hallucination)

Search in packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder returned zero matches for `rg 'coder_recovery_report|coder_resolve_recovery|recovery_review_required|invalid_task_contract'`. Existing inspection, artifact paging and Git history cannot enforce these missing behaviors. Standard Git diffs omit untracked bytes. Pydantic validates structure only. No added library needed.

- A (M2) recovery_review_required with durable layered capture.
- B (M3) coder_recovery_report and coder_resolve_recovery.
- C (M4) coder_resolve_recovery with verified selective transfer.
- D (M5) recovery_review_required enforced before manager cleanup.

### Edit Sites (Blueprint Anchors)

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `async def cleanup(` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:3545` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `class TaskResult(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:494` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py` | MODIFY | `async def coder_delivery_report(self, feature: str, worktree: str, task_id: str, execution_id: str) -> CoderResult:` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:448` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `name: sdd-worker` | `.claude/agents/sdd-worker.md:2` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `You are the SDD worker for this repository.` | `.codex/agents/sdd-worker.toml:5` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `name: sdd-worker` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:2` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `You are the SDD worker for this repository.` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:5` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `# sdd-worker as orchestrator of parallel sdd-coder seats (FEAT-549)` | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:5` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py` | CREATE | — | — | — |

The host owns edits to protected worker configuration. Split those edits from coder tasks. Every implementation task must enumerate concrete permitted files including tests under Files to Create / Modify.

## 7. Implementation Notes & Constraints

### Patterns to Follow

Use async bounded Git calls and existing Pydantic results. Treat repository content as untrusted data. Keep recovery separate from accepted handoff review and model feedback. Use one durable owner and monotonic revisions across retries.

### Worktree Strategy

Isolation: per-spec. Sequence M1 → M2 → M3 → M4 → M5 because engine.py and recovery tests overlap. Keep the hotfix independent. The host synchronizes worker guidance with packaged copies.

### Known Risks / Gotchas

Disk exhaustion, stale locks and unrecognized previous attempts can hold cleanup. Surface affected IDs and recovery instructions. A timeout alone cannot authorize deletion. Verify the source again immediately before cleanup. Avoid writing payloads into a tracked worktree.

### External Dependencies

None added.

### Known Shortcuts

Report receipt counts from stored decisions without a separate analytics service. Path counts do not estimate saved tokens.

## Consequences

<!-- decision-audit: input_digest=sha256:7658d7404e2512d8abd69a951b416ac68d2a1c55adf193e4f81ddf006c834aec evaluation_digest=sha256:ebf8fd26c8a7f716f77d3163e339823b69796fd99f1aed04671f4ed5180f3e27 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-delivery-recovery.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: fidelity, recovery, sdd-coder, worktrees
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "fidelity",
      "recovery",
      "sdd-coder",
      "worktrees"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/sdd-coder-delivery-recovery.spec.md"
    }
  ],
  "evaluation_digest": "sha256:ebf8fd26c8a7f716f77d3163e339823b69796fd99f1aed04671f4ed5180f3e27",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:7658d7404e2512d8abd69a951b416ac68d2a1c55adf193e4f81ddf006c834aec",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Can a fidelity rejection alone authorize disposal? No. Review and disposition are mandatory.
- [x] Can the seat grant itself new paths? No. The task owner must correct the contract.

## 9. Design Research Cross-Check

Model: GPT-6.3 Astra, independent read-only Codex reviewer. Status: completed.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Admission on both paths (architecture) | CONFIRM | Native reservations bypass chunk dispatch. | M1 |
| S2 | Preserve all Git layers (risk) | CONFIRM | A dirty flag cannot restore file bytes. | M2 |
| S3 | Restart and conflict flag (testing) | CONFIRM | Cleanup currently checks conflicts only after ownership checks. | M5, §4 |

## 10. Documentation

Update wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md with valid declarations, error recovery, tool arguments, disposition examples, ownership after restart and cleanup troubleshooting. Include the zero-commit scenario and distinguish contract defects from model feedback.

## Revision History

| Date | Change |
|---|---|
| 2026-12-16 | Initial draft based on the sandbox baseline incident and five accepted changes. |
