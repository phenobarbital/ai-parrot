# TASK-6467: Strict closure and claim-recovery models

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: none
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M1. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses `collect_links`, close planner; verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131`; no complete collector/assertion schema exists (Does NOT Exist N1, query: `rg -g '*.py' -e ResolutionPlan -e IssueResolution -e issue_resolutions packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G1–G2, AC1–AC4 · est. 250 LOC for M1 (shared across its subtasks).

- Create exactly the ten Pydantic v2 models from spec §2, including forward references and extra='forbid'.
- Validate IDs, Git SHAs, relative paths, enums and UTC timestamps; use private validators rather than a new public framework.
- Keep issue status vocabulary unchanged and preserve the declared receipt/operation distinction.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` | CREATE | Declared implementation/test starting point |
| `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from __future__ import annotations
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef

import pytest
from pathlib import Path
# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation, IssueResolution, ClosureIntent, ClaimAudit
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py:124
class EvidenceRef(OptimizationModel):
```

### Does NOT Exist

- N1/N2/N3/N5: resolution_models.py and its ten schema classes do not exist at the verified base.
- EvidenceRef already exists; do not create a second evidence-reference type.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py#EvidenceRef"
  ]
}
```

## Implementation Notes

Use the existing models for all three lanes. Accept `inline:<UUID>` as an execution and feature key.
An empty `IssueResolution.task_ids` is representable for inline work. Eligibility belongs to the planner
and coordinator, never the model alone. The optional CLI owner file uses the same strict `ClaimBinding`
as storage. A voluntary withdrawal needs a claimed expectation, actor and full local supervisor identity.
Legacy or incomplete bindings must remain representable for audit.

No dependencies: creates the common models and their schema tests; no shared external state.

Append the model fragments in the shown order to ONE file. Forward ResolutionPlan references must resolve after all classes are declared. Validators are implementation work; no Delegation Contract is signed.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Create the declared model file — all later tasks consume the same serialization contract.
2. Add bounded field/cross-field validation and resolve forward annotations — malformed persisted inputs must fail closed.
3. Add model-only tests under TestResolutionModels — these run before collection or ledger APIs exist.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` (CREATE)

Append these bounded fragments in order to the same file.

```python
"""Strict data contracts for closure operations and claim recovery."""
from __future__ import annotations
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef
class IssueExpectation(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    status: Literal["open", "claimed"]
    lifecycle_event_id: str
    claimed_by: str | None
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class IssueResolution(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    outcome: Literal["resolved", "partial", "deferred"]
    reason: str
    task_ids: list[str]
    commit_shas: list[str]
    resolution_files: list[str]
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ClosureValidation(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    head_sha: str
    checked_files: dict[str, str | None]
    verdict: dict[str, object] | None
    documentation_only: bool
    artifacts: list[EvidenceRef]
    review: EvidenceRef
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ClosureIntent(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    operation_id: str
    repository: str
    feature_key: str
    base_branch: str
    base_sha: str
    head_sha: str
    resolutions: list[IssueResolution]
    expectations: dict[str, IssueExpectation]
    validation: ClosureValidation
    file_manifest: dict[str, tuple[str, str] | None]
    plan: "ResolutionPlan"
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ClosureReceipt(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    operation_id: str
    phase: Literal["prepared", "pending_merge", "confirmed", "applied", "pending_delivery", "complete", "blocked", "superseded"]
    issue_results: dict[str, str]
    event_ids: dict[str, str]
    pr_number: int | None
    integration_sha: str | None
    observed_base_sha: str | None
    error_code: str | None
    detail: str
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.
```

```python
# Continue the same file.
class ClaimBinding(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    expectation: IssueExpectation
    execution_key: str
    host_id: str
    boot_id: str | None
    pid: int | None
    process_start: str | None
    tmux_session: str | None
    tmux_pane: str | None
    phase: Literal["running", "launch_pending", "handed_off", "finished"]
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class GuardedMutationResult(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    outcome: Literal["applied", "already_applied", "already_terminal", "conflict", "unknown_revision"]
    event_id: str | None
    detail: str
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ResolutionCandidate(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    sources: list[str]
    task_ids: list[str]
    resolution: IssueResolution | None
    eligible: bool
    reason_codes: list[str]
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ResolutionPlan(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    repository: str
    feature_key: str
    base_sha: str
    head_sha: str
    candidates: list[ResolutionCandidate]
    valid: bool
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.

# Continue the same file.
class ClaimAudit(BaseModel):
    """Validated closure contract; reject unknown fields and malformed identities."""
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    expectation: IssueExpectation | None
    binding: ClaimBinding | None
    state: Literal["active", "inactive", "unknown", "handoff_pending", "closure_pending"]
    observed_at: datetime
    observations: dict[str, str]
    release_eligible: bool
    # FILL IN: field/cross-field validation from spec §2; no additional public model names.
```

**Why**: Keep the exact spec schema and field names because store, ledger and coordinator exchange these records.

### `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` (CREATE)

```python
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.knowledge.wiki.ledger.resolution_models import IssueExpectation, IssueResolution, ClosureIntent, ClaimAudit

class TestResolutionModels:
    """Exercise the acceptance boundaries owned by this task."""
    def test_valid_roundtrip(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """all ten model schemas round-trip with the declared types"""
        # FILL IN: construct controlled inputs and assert all ten model schemas round-trip with the declared types
        raise NotImplementedError

    def test_reject_invalid_identity(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """malformed issue IDs, short SHAs and escaped paths fail validation"""
        # FILL IN: construct controlled inputs and assert malformed issue IDs, short SHAs and escaped paths fail validation
        raise NotImplementedError

    def test_reject_extra_and_inconsistent_fields(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """extra fields, naive audit timestamps and inconsistent claim expectations are rejected"""
        # FILL IN: construct controlled inputs and assert extra fields, naive audit timestamps and inconsistent claim expectations are rejected
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC6

- [ ] AC1–AC11, AC18: the exact ten model names and fields match spec §2.
- [ ] Unknown fields, invalid IDs/paths/SHAs and inconsistent status/claimant inputs are rejected.
- [ ] Round-trips preserve nested evidence refs, excluded candidates, file modes, deletion markers and optional identities.
- [ ] The binding schema supports voluntary owner verification and incomplete legacy observations without granting eligibility.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py::TestResolutionModels -q`

## Test Specification

Use the test scaffolds in the per-file blueprint. Complete the assertions and fixtures; test rejection and crash/race cases alongside success. The feature contract is cached once in the per-spec index; do not substitute the entire feature suite for this task's targeted commands. No production issue, active process or real provider request may be used as a fixture.

## Agent Instructions

1. Provision/reuse the feature worktree with `parrot sdd worktree ensure --slug ledger-issue-closure-reliability --feature-id FEAT-1031`; implement there.
2. Read the spec and verify dependencies are done in `sdd/tasks/index/ledger-issue-closure-reliability.json`.
3. Recheck the contract and attachment anchors before edits; stop on drift rather than inventing an API.
4. Implement only declared files, complete the bounded blueprint gaps, and run the Validation Commands.
5. Commit scoped implementation and finalize with `parrot sdd task finalize`, real TaskCompletionEvidence and the exact implementation HEAD. The finalizer owns the Completion Note and active-to-completed move; never manually stamp done or move this file.
6. Report pending host actions; no worker-side ledger publication or merge confirmation.

## Completion Note

- Task: TASK-6467
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 02d07c3a37569a02f38785936b72ad76592ffb76
- Closed at (UTC): 2026-12-30T00:21:06+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.1-terra · Backend: codex · Model: gpt-6.1-terra · Attempts: 1 · Duration: 184s · Tokens: n/a |
