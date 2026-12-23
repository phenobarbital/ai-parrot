# TASK-6768: Claim, deliver and reconcile published intents

**Feature**: FEAT-1081 - Automatic Jira tickets for new SDD work
**Spec**: `sdd/specs/sdd-jira-auto-create.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6767
**Assigned-to**: unassigned

## Context

Add dispatch and main to the module from the prerequisite. Expose python -m parrot.sdd.jira_auto prepare SOURCE --work-kind KIND and dispatch --ref REF [--identity ID]. Prepare prints only its returned path on stdout, diagnostics elsewhere. Resolve the pushed remote ref and discover only committed intents, reading source details at the immutable creation commit. Validate switch, project mapping and credentials before claim. Keep blocking I/O off the event loop.

## Scope

**Ladder**: | M1: Eligibility and delivery | R7 | JiraWriter at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:29`. Does NOT Exist: automatic publication or shared receipts (query: `rg -n 'sdd_jira_auto_create\|sdd-jira-receipts' packages/ai-parrot/src`) | G1–G4, AC1–AC6 | settings, intent, dispatch and reconciliation | ~260 |

TASK-6767 supplies prepare, the immutable intent format and its publication tests

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/jira_auto.py` | MODIFY | Claim, deliver and reconcile published intents |
| `packages/ai-parrot/tests/sdd/test_jira_auto.py` | MODIFY | Verify publication boundaries |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from collections.abc import Sequence
from pathlib import Path
from parrot.knowledge.wiki.ledger.jira_export import build_writer
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:516` — `def build_writer(settings: JiraSyncSettings) -> JiraWriter:` (build_writer).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:32` — `async def find_by_label(self, label: str) -> list[str]:` (JiraWriter.find_by_label).
- `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py:35` — `async def create(` (JiraWriter.create).
- `packages/ai-parrot/src/parrot/sdd/jira_auto.py#prepare` — supplied by TASK-6767, verify in the dependency commit.

### Does NOT Exist

Shared receipt branch and automatic dispatch CLI on the decomposition base.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/jira_auto.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_jira_auto.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#build_writer",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#JiraWriter.find_by_label",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/jira_export.py#JiraWriter.create",
    "sym:packages/ai-parrot/src/parrot/sdd/jira_auto.py#prepare"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add dispatch and main to the module from the prerequisite. Expose python -m parrot.sdd.jira_auto prepare SOURCE --work-kind KIND and dispatch --ref REF [--identity ID]. Prepare prints only its returned path on stdout, diagnostics elsewhere. Resolve the pushed remote ref and discover only committed intents, reading source details at the immutable creation commit. Validate switch, project mapping and credentials before claim. Keep blocking I/O off the event loop.
2. Search by a deterministic repository-, namespace- and identity-scoped label. Adopt an explicit key or unique match. A failed search or multiple results is a diagnostic. Obtain a fast-forward sending claim on sdd-jira-receipts before POST. Refetch on contention and inspect the winning record. Commit a confirmed key with the same CAS discipline, preserving concurrent identities.
3. Separate definitive pre-write/rejection from an uncertain POST. Preserve an ambiguous claim for search-only recovery, including after process death. Require explicit reconciliation before authorizing any replacement POST, never reset a claim merely on timeout. Report pending/conflict as 1, handled/skipped as 0. Sanitize receipt/output details, naming project and rejected type.
4. After confirmation independently retry a focused metadata commit on the source ref. Preserve concurrent edits, use jira for specs and jira_issue_key for standalone briefs, and link ledger repairs to their resolved group Bugs. Never record per-issue links for group creation. A failed link push cannot cause a second create.
5. Extend the local Git tests with two independent clones and a shared recording writer. Force overlapping claims, failure before push, search errors, multiple matches, rejected types, lost POST response, lost receipt update and a link-push race. Count actual POSTs and assert journal/remote artifact contents after retry.

### `packages/ai-parrot/src/parrot/sdd/jira_auto.py` (MODIFY)

Prerequisite anchor introduced by TASK-6767 (expected once; verify after landing): def prepare(root: Path, source: Path, *, work_kind: Literal["feature", "enhancement", "hotfix"]) -> Path | None:

```python
async def dispatch(root: Path, ref: str, *, identity: str | None = None) -> int:
    """Publish or reconcile eligible intents and return their recovery status."""
    # FILL IN: implement claim, search, create, confirmation and link recovery.

def main(argv: Sequence[str] | None = None) -> int:
    """Run prepare or dispatch in the publishing checkout."""
    # FILL IN: parse the two commands and propagate status.

if __name__ == "__main__":
    raise SystemExit(main())
```

### `packages/ai-parrot/tests/sdd/test_jira_auto.py` (MODIFY)

Prerequisite anchor introduced by TASK-6767 (expected once; verify after landing): def test_prepare_publication(tmp_path: Path) -> None:

```python
async def test_dispatch_ambiguous(tmp_path: Path) -> None:
    """Lose a POST response and verify search-only recovery from another clone."""
    # FILL IN: inspect create count, journal state and published link on each retry.
```

### FILL IN checklist

- [ ] A source push failure causes zero POSTs. Racing clones produce one POST and one durable key. Lost responses permit search and adoption, including zero-match pending, with zero extra POSTs.
- [ ] Standalone sources adopt or link the correct key and metadata is readable by manual export. Next successful publication and an identity-filtered retry recover outstanding work.

## Acceptance Criteria

- [ ] A source push failure causes zero POSTs. Racing clones produce one POST and one durable key. Lost responses permit search and adoption, including zero-match pending, with zero extra POSTs.
- [ ] Standalone sources adopt or link the correct key and metadata is readable by manual export. Next successful publication and an identity-filtered retry recover outstanding work.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_jira_auto.py -q`

## Test Specification

Extend the local Git tests with two independent clones and a shared recording writer. Force overlapping claims, failure before push, search errors, multiple matches, rejected types, lost POST response, lost receipt update and a link-push race. Count actual POSTs and assert journal/remote artifact contents after retry.

## Completion Note


- Task: TASK-6768
- Feature: sdd-jira-auto-create
- Implementation SHA: f2760d372089a2e0150707f14b3c2a036b22c025
- Closed at (UTC): 2026-12-23T01:12:08+00:00
- Fix commits: b96b6b8180e0fe1ba25962193f372bb165840bee

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:1a52984f4a997b2e91768f57 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 514s · Tokens: n/a |
