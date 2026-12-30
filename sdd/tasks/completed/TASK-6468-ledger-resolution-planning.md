# TASK-6468: Complete associations, explicit assertions and evidence planning

**Feature**: FEAT-1031 — Reliable Ledger Issue Closure and Claim Recovery
**Spec**: `sdd/specs/ledger-issue-closure-reliability.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6467
**Assigned-to**: unassigned

## Context

Implement the bounded deliverable for spec §2–§4, modules M1. The incident involved claims remaining assigned after work completed; correctness requires explicit evidence, integration proof and safe ownership transitions.

## Scope

**Ladder**: R7 · reuses `collect_links`, close planner; verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131`; no complete collector/assertion schema exists (Does NOT Exist N1, query: `rg -g '*.py' -e ResolutionPlan -e IssueResolution -e issue_resolutions packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) · serves G1–G2, AC1–AC4 · est. 250 LOC for M1 (shared across its subtasks).

- Implement the three M1 functions and preserve all explicit association sources and provenance.
- Require explicit assertions and verified commit/file/review/validation evidence; keep index-only associations ineligible without the inline route.
- Preserve supplied discovered_from and issue_resolutions while writing brief task records; normalize per-task assertions into the top-level keyed map and reject contradictory duplicates without changing write_brief_index's public signature.
- Make the existing Python close_resolved_issues entry point a read-only planner with its existing parameters; preserve the CloseReport result shape and report eligibility without ledger mutation.
- Move and update the legacy suite; keep import-shim checks, JSON errors and regression coverage.

**NOT in scope**: any file outside the table, undeclared public APIs, dependencies, scheduler/TTL services, automatic source merges, or live ledger reconciliation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` | MODIFY | Scoped update described in its blueprint |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MODIFY | Scoped update described in its blueprint |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | CREATE | Declared implementation/test starting point |

## Codebase Contract (Anti-Hallucination)

Verified at `63075efdea7500ce75d87479afccf47b423aad55`; signatures, anchors and their line numbers re-verified on 2026-12-30 at `adab4527eb746ffc4eca9d1e5302fbd7941a8245`. Base-file anchors were re-read and counted with exact full-line matches. Dependency-created files are explicitly marked below: verify their produced interfaces/anchors after dependencies land; they are not claimed to exist at the base.

### Verified Imports

```python
from pathlib import Path
import pytest
from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json
from parrot.sdd.scripts.close_resolved_issues import close_resolved_issues, collect_links, main
# Dependency TASK-6467 provides:
from parrot.knowledge.wiki.ledger.resolution_models import IssueResolution, ResolutionPlan, ClosureValidation
# Additional blueprint/test imports (new modules come from this task or its named dependencies):
from parrot.sdd.scripts.close_resolved_issues import collect_resolution_plan, record_resolution, validate_closure_evidence
```

Imports from modules this task creates are test imports and become available during this task. Dependency module imports are supplied by the named dependencies; all other referenced project symbols below were read from current source. Standard library, pytest and Pydantic are already available; no dependency addition is permitted.

### Existing Signatures to Use

```python
# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131
def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:244
def close_resolved_issues(
    *,
    worktree: Path,
    index_path: Path,
    base: str,
    feature_id: str | None = None,
    actor: str = "agent:sdd-done",
    dry_run: bool = False,
    changed_files: set[str] | None = None,
    ledger: LedgerRunner = _default_runner,
) -> CloseReport:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349
def main(argv: list[str] | None = None) -> int:

# verified: packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:274
def write_brief_index(
    meta: BriefMeta,
    tasks: list[dict[str, Any]],
    worktree_root: Path,
    *,
    max_severity: str | None = None,
    kinds: Sequence[str] = (),
) -> Path:

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py:236
def verdict_from_json(payload: Mapping[str, object]) -> ValidationVerdict:

# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:196
    async def read_artifact(
        self, execution_id: str, artifact_id: str, offset: int = 0, limit: int = 8192
    ) -> dict[str, object]:
```

### Does NOT Exist

- N1: no complete collector/assertion API exists in the source roots; implement only the three spec functions.
- No passing validation is established by TaskCompletionEvidence hashes alone.
- The moved package suite does not exist until this task; the source suite must not remain duplicated.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_close_resolved_issues.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_close_resolved_issues.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#collect_links",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#close_resolved_issues",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py#write_brief_index",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py#verdict_from_json",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py#ExecutionEvidenceStore.read_artifact"
  ]
}
```

## Implementation Notes

**Owner decision (2026-12-30, spec 0.4 §2): verdict artifact.** `validate_closure_evidence` requires, for a
non-documentation change, exactly one artifact with `media_type` `application/vnd.parrot.closure-verdict+json`.
Resolve its `relative_path` under the worktree (reject symlinks and escapes), check size and SHA-256, and parse
`{"schema_version": 1, "head_sha": ..., "verdict": ...}`. Require its `head_sha` and `verdict` to equal
`validation.head_sha` and `validation.verdict`, then apply `verdict_from_json`. A documentation-only check with
`verdict: null` needs no such artifact. This task consumes the file and does not produce it (TASK-6474 does).
`ResolutionPlan.repository` is the symlink-resolved `git rev-parse --path-format=absolute --git-common-dir`.

**Inline and signed evidence (§2).** Recognize only the canonical worktree-relative
`sdd/state/.brief/<run_id>/closure.index.json` with `type: inline`, `feature_id: inline:<run_id>` (UUID),
`base_branch`, `claim_actor`, nonempty `ledger_issues`, `tasks: []` and `issue_resolutions`.
Check path and run identity at the file boundary before passing a parsed index to the pure collector.
Reject symlinks, mismatched keys, injected issue IDs and fabricated task links. Record only explicit
commit-backed assertions. Leave live binding verification to TASK-6471. A feature, brief or plan with
no attributed tasks stays ineligible even with a supplied assertion. Follow the plan lane's indexed document.
Reject commits outside the final base..head range and validation from a rewritten, non-ancestor HEAD even
if the tree is identical. Permit only checked bookkeeping descendants under §2. Cover both cases in
`test_issue_resolution_plan.py` and preserve CAS on re-attestation.

**Plan lane (FEAT-1092).** `BriefMeta.lane` (`brief` or `plan`) decides the document name: `brief_path` returns `sdd/briefs/<slug>.brief.md` or `<slug>.plan.md`. Collect frontmatter issue IDs from the document the index header names in `spec`, never from a hard-coded `.brief.md` path, and cover a plan document in the regression tests.

Consumes IssueResolution/ResolutionPlan/ClosureValidation from TASK-6467 (packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py); serializes its packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py writer.

The legacy source row is MODIFY for the complexity schema; its concrete action is the spec-authorized move. Test node names may change, behavior coverage may not. CLI action dispatch belongs to the later CLI task; do not import a coordinator that does not exist yet.

Use the shared activated environment and `PYTHONPATH=packages/ai-parrot/src` in the feature worktree. Do not run uv sync there. Async I/O must remain nonblocking; preserve project logging, Pydantic and formatting conventions. Use only temporary repositories/ledgers in tests; store validation logs under `artifacts/logs/FEAT-1031/`. Runtime edits must contain no blueprint placeholders.

## Implementation Blueprint

### Steps (in order)

1. Extend collection and brief preservation first — late follow-ups must become visible without being treated as resolved.
2. Implement assertion CAS and evidence validation — a file overlap or a verified string is insufficient proof.
3. Turn the legacy Python entry point into planning and relocate/update its suite — old callers must stop closing before integration.
4. Exercise each evidence rejection and both evidence routes — avoid vacuous success on empty task sets.

### `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:` (verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131)
from pathlib import Path
from parrot.knowledge.wiki.ledger.resolution_models import IssueResolution, ResolutionPlan, ClosureValidation
from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json

def collect_resolution_plan(worktree: Path, index: dict[str, object], *, base_sha: str, head_sha: str) -> ResolutionPlan:
    """Collect explicit associations; retain invalid/ineligible rows without inferring resolution."""
    # FILL IN: exact union, provenance, immutable commit/file checks; AC1–AC4.
    raise NotImplementedError

def record_resolution(worktree: Path, index_path: Path, resolution: IssueResolution, *, expected_index_hash: str) -> None:
    """CAS only issue_resolutions; never stamp verification or stage/commit files."""
    # FILL IN: confined path, existing content hash, validated assertions; AC3–AC4.
    raise NotImplementedError

def validate_closure_evidence(worktree: Path, plan: ResolutionPlan, validation: ClosureValidation) -> ResolutionPlan:
    """Verify report hashes, executed validation and checked file revisions."""
    # FILL IN: task-backed/inline routes, review refs, docs allowance, stale blobs; AC4.
    raise NotImplementedError
```

**Why**: Centralize association/evidence policy here so later CLI and coordinator call one implementation.

### `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def write_brief_index(` (verified: packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:274)
# verified: packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:274
def write_brief_index(
    meta: BriefMeta,
    tasks: list[dict[str, Any]],
    worktree_root: Path,
    *,
    max_severity: str | None = None,
    kinds: Sequence[str] = (),
) -> Path:
    # FILL IN: preserve supplied links/assertions, reject conflicting assertion keys; AC1–AC4.
```

**Why**: The brief writer currently discards task-level discovery fields; preserving them prevents orphan follow-ups.

### `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` (MODIFY)

```python
# AFTER class TestResolutionModels: from TASK-6467; expected one occurrence.
# Recount at execution; preserve its tests and append the new class.
"""FEAT-1031 regression coverage using temporary state only."""
from pathlib import Path
import pytest
from parrot.sdd.scripts.close_resolved_issues import collect_resolution_plan, record_resolution, validate_closure_evidence

class TestResolutionPlanning:
    """Exercise the acceptance boundaries owned by this task."""
    def test_complete_union(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """all explicit sources deduplicate with provenance and empty index-only attribution remains visible"""
        # FILL IN: construct controlled inputs and assert all explicit sources deduplicate with provenance and empty index-only attribution remains visible
        raise NotImplementedError

    def test_assertions_and_validation(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """partial, forced, missing, cached-only and stale evidence cannot close any issue"""
        # FILL IN: construct controlled inputs and assert partial, forced, missing, cached-only and stale evidence cannot close any issue
        raise NotImplementedError

    def test_followup_and_bookkeeping(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """explicit follow-up files outside about are supported and only unchanged checked blobs permit later metadata commits"""
        # FILL IN: construct controlled inputs and assert explicit follow-up files outside about are supported and only unchanged checked blobs permit later metadata commits
        raise NotImplementedError
```

**Why**: Test both the successful path and rejected transitions; use synthetic IDs and temporary repositories so no live claim is touched.

### `tests/sdd_scripts/test_close_resolved_issues.py` (MODIFY)

```python
# occurrences: 1 (verified with grep -Fxc, full-line match)
# MODIFY at `def test_closes_only_when_both_keys_hold(worktree: Path) -> None:` (verified: tests/sdd_scripts/test_close_resolved_issues.py:98)
# MOVE this suite to the package destination declared in this task.
# Remove this old tracked test file only after retaining and updating its cases there.
```

**Why**: One suite at the owning distribution prevents duplicate collection while retaining the legacy compatibility checks.

### `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` (CREATE)

```python
"""Package-owned planner compatibility regressions, moved from the legacy suite."""
from pathlib import Path
import pytest
from parrot.sdd.scripts.close_resolved_issues import close_resolved_issues, collect_links, main

# FILL IN: transfer legacy fixtures/cases, keep the scripts.sdd module-identity check.
# Replace expected force closes with a zero-mutation planner assertion, including dry_run=False.
# Add empty attribution, malformed index, brief verification and skipped-evidence regressions; AC1–AC4, AC12.
```

**Why**: The old suite expects unsafe force closes; its new location must assert planning and preserve coverage, not simply copy old expectations.

### FILL IN checklist

- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `tests/sdd_scripts/test_close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.
- [ ] `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` — complete only its declared blueprint, bounded by the criteria below; verify fresh anchors before editing.

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC12

- [ ] AC1–AC4: every explicit issue has one provenance-bearing row; malformed links are visible errors.
- [ ] Index-only links never inherit every task; partial/forced/unverified outcomes remain ineligible.
- [ ] CAS updates only assertions and rejects concurrent index edits; brief metadata survives serialization.
- [ ] The compatibility entry point, including dry_run=False, emits no close/unclaim/Jira call.
- [ ] The legacy suite is moved with coverage retained; passing executed tests and reviewed evidence are required for executable changes.
- [ ] Inline identity and signed ancestry tests reject forged indexes, vacuous feature attribution and stale same-tree evidence.
- [ ] Targeted validation passes; modified Python meets black/ruff project gates and no out-of-scope change remains.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py packages/ai-parrot/tests/sdd/test_close_resolved_issues.py -q`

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

- Task: TASK-6468
- Feature: ledger-issue-closure-reliability
- Implementation SHA: 7351a36752c8c38aa0d4f7e04a8a16c25943c7c2
- Closed at (UTC): 2026-12-30T01:11:18+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 722s · Tokens: n/a |
