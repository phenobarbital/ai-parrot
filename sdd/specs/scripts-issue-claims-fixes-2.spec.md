---
jira: NAV-11118
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, docs]
tags: [ledger, claims, closeout, recovery]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/delegated-fix-lane.md
---

# Feature Specification: Unbound Claim Conflict Reporting

**Feature ID**: FEAT-1111
**Date**: 2027-01-01
**Author**: Jesus Lara
**Status**: approved
**Target version**: Next release; version unassigned

---

## 1. Motivation & Business Requirements

### Problem Statement

When `parrot sdd closeout resolve-issues --action claim` succeeds in claiming an open issue in the ledger via
`LedgerService.claim()` but then fails while reading the claim expectation or persisting the first binding file,
`issue_claims.claim_and_bind()` raises a plain `RuntimeError("claim <id> exists but is unbound (revision <rev>): <exc>")`.
Because that message carries no conflict marker and `_claim_action()` lets it fall through to `_exception_report()`,
the CLI classifies the failure as `"status": "invalid"` with exit code `2` (unless the wrapped cause happened to
contain a pending/conflict token). Meanwhile, `/sdd-fix` and `/sdd-brief` say only that a non-zero exit drops the
issue or holds no usable claim, without making clear that the issue may remain claimed and unbound in the ledger at
the reported revision (`issue:67c78430847b`).

### Goals

- G1. Report a claimed-but-unbound outcome from `claim_and_bind()` through a typed exception carrying the issue ID,
  lifecycle revision (when known) and underlying detail, while remaining a `RuntimeError` subclass.
- G2. Return a distinct conflict report (`"status": "claimed_unbound"`, exit code `3`) containing the `"issue"` and
  `"revision"` fields from `--action claim`, while removing the unused local `--binding-file`.
- G3. Update `/sdd-fix`, `/sdd-brief`, their host twins, packaged `_assets` copies, and the delegated-fix-lane wiki
  page so operators and agents know a `"claimed_unbound"` outcome means the issue may remain claimed and unbound.

### Non-Goals (explicitly out of scope)

- Automatic unclaiming or rolling back a ledger claim when the binding write fails; unbound claims remain recoverable
  only through `audit-claims` and reviewed-orphan release.
- Changes to `LedgerService.claim()` or the ledger event schema.
- The five other group members of `fixgroup:cf0f03ea7997` already fixed and merged in FEAT-1031 (PR #2518, merge
  `5e24753790`, commits `7760c4a04e`, `d3d6220e4e`, `c49f4411e1`): `issue:47088ac7f341`, `issue:52deff6e986b`,
  `issue:5b8adf51723e`, `issue:916fadcfe056`, and `issue:a46484fc3106` (verified covered by existing regression tests
  in `packages/ai-parrot/tests/sdd/test_issue_claims.py` and `test_issue_closure.py`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:631d00bf390e44765e11349f0a9cc3bcfafb4d14b5ebab2199e12f267a74e532 evaluation_digest=sha256:901cfe6a212b3d0029aeaab94a1bde51bb972a4894e82267e510788811edf0f0 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Introduce `UnboundClaimError(RuntimeError)` in `parrot.sdd.scripts.issue_claims`. Its attributes expose
`issue_id: str`, `revision: str | None`, and `detail: str`, and its message begins with `"claim conflict:"` so both
direct callers catching `RuntimeError` and fallback `_exception_report()` paths classify it as a conflict (exit `3`)
rather than invalid input (exit `2`).

In `parrot.sdd.scripts.close_resolved_issues._claim_action()`, catch `UnboundClaimError` around `claim_and_bind()`,
remove the newly opened `--binding-file` (`path.unlink(missing_ok=True)`), and return:

```json
{
  "action": "claim",
  "status": "claimed_unbound",
  "issue": "<issue_id>",
  "revision": "<lifecycle_event_id or null>",
  "error": "<str(exc)>"
}
```

with exit code `3`.

Update the `/sdd-fix` and `/sdd-brief` workflow twins (and their packaged `_assets` copies) plus
`wiki/sdd-tooling/sdd/delegated-fix-lane.md` to explain that exit `3` with `status: "claimed_unbound"` means the
claim succeeded in the ledger while its first binding failed, so the issue may remain claimed and unbound at the
returned `revision` and must be reported for operator recovery (`audit-claims` / reviewed-orphan release) rather than
assumed open.

### Component Diagram

```
close_resolved_issues._claim_action() ──→ issue_claims.claim_and_bind()
         │                                          │
         │ catches UnboundClaimError                │ raises UnboundClaimError(issue_id, revision, detail)
         ▼                                          ▼
   JSON report (status="claimed_unbound",     RuntimeError subclass with
   revision=..., exit=3) + unlink file        "claim conflict:" message
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `issue_claims.claim_and_bind` | modifies | Raises `UnboundClaimError` instead of bare `RuntimeError` |
| `close_resolved_issues._claim_action` | modifies | Catches `UnboundClaimError`, unlinks binding file, returns exit 3 report |
| `close_resolved_issues._exception_report` | uses | Unchanged; `"claim conflict:"` message maps to `("conflict", 3)` if propagated |

### Data Models

No new Pydantic models are needed; the JSON output of `--action claim` adds `"status": "claimed_unbound"`,
`"issue": str`, and `"revision": str | None` on the unbound-claim conflict branch.

### New Public Interfaces

```python
class UnboundClaimError(RuntimeError):
    """Raised when a ledger claim succeeded but persisting its first binding failed."""

    issue_id: str
    revision: str | None
    detail: str
```

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Unbound claim conflict exception and CLI reporting | R7 | `claim_and_bind` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224`; `_claim_action` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886`. No typed unbound-claim error or distinct CLI status exists: Does NOT Exist `UnboundClaimError` or `claimed_unbound` (query: `grep -rn "UnboundClaimError\|claimed_unbound" packages/`) | G1, G2, AC1, AC2, AC3 | 1 exception subclass, 1 raise site, 1 except branch | ~30 |
| M2: Workflow twins unbound-claim guidance | R6 | `sdd-fix` claim step — verified: `.claude/commands/sdd-fix.md:73`; `sdd-brief` claim step — verified: `.claude/commands/sdd-brief.md:92` | G3, AC4 | text edits in existing workflow twins and `_assets` copies | ~18 |
| M3: Delegated fix lane wiki update | R6 | `delegated-fix-lane.md` claim section — verified: `wiki/sdd-tooling/sdd/delegated-fix-lane.md:63` | G3, AC5 | text edit in existing wiki page | ~7 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 1 · deferred 0 · est. new LOC 55

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: Unbound claim conflict exception and CLI reporting | no | `UnboundClaimError` signature and `claimed_unbound` JSON payload fixed below | Failure-path cleanup and test isolation merit full coder judgement |
| M2: Workflow twins unbound-claim guidance | no | Parity rules across 12 files | Prose must stay exact across host twins and satisfy parity tests |
| M3: Delegated fix lane wiki update | no | Single paragraph update | Prose must match CLI output contract |

### Module 1: Unbound Claim Conflict Exception and CLI Reporting
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: Define `UnboundClaimError(RuntimeError)` with structured `issue_id`, `revision`, and `detail`
  attributes and a `"claim conflict:"` message; raise it from `claim_and_bind()`; handle it in `_claim_action()` by
  removing the unused `--binding-file` and returning `{"action": "claim", "status": "claimed_unbound", "issue": ..., "revision": ..., "error": ...}` with exit code `3`.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224, :285
  class UnboundClaimError(RuntimeError):
      """Raised when claim_and_bind claimed an issue but failed to persist its first binding."""

      def __init__(self, *, issue_id: str, revision: str | None, detail: str) -> None:
          """Store the claimed issue ID, resolved revision (or None), and underlying detail."""

  async def claim_and_bind(  # verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224
      *, repo_root: Path, issue_id: str, actor: str, execution_key: str, supervisor_pid: int
  ) -> ClaimBinding | None:
      """Claim an open issue and write its first binding; raise UnboundClaimError if binding fails after claim."""

  # modifies packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886
  def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:  # verified: close_resolved_issues.py:886
      """Catch UnboundClaimError, unlink binding_file, and return status 'claimed_unbound' with revision and exit 3."""
  ```

### Module 2: Workflow Twins Unbound-Claim Guidance
- **Path**: `.claude/commands/sdd-fix.md`, `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md`,
  `.claude/commands/sdd-brief.md`, `.agent/workflows/sdd-brief.md`, `.agents/skills/sdd-brief/SKILL.md`, and their
  six packaged counterparts under `packages/ai-parrot/src/parrot/sdd/_assets/`
- **Responsibility**: Document that when `--action claim` exits `3` with `status: "claimed_unbound"`, the issue may
  remain claimed and unbound in the ledger at the reported `revision` (and must be reported as unbound for operator
  recovery rather than assumed open), while keeping `"a non-zero exit DROPS that issue and continues"` and exact twin
  parity intact.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```text
  # modifies .claude/commands/sdd-fix.md:73 (and .agent/workflows/, .agents/skills/, _assets/ twins)
  # modifies .claude/commands/sdd-brief.md:92 (and .agent/workflows/, .agents/skills/, _assets/ twins)
  # No new Python symbols; workflow prose update only.
  ```

### Module 3: Delegated Fix Lane Wiki Update
- **Path**: `wiki/sdd-tooling/sdd/delegated-fix-lane.md`
- **Responsibility**: Update the `--action claim` documentation to name `status: "claimed_unbound"` (exit `3`) and
  its `revision` field when persisting the first binding fails after the ledger claim.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```text
  # modifies wiki/sdd-tooling/sdd/delegated-fix-lane.md:63
  # No new Python symbols; documentation update only.
  ```

---

## Worktree Strategy

- **Isolation**: ONE feature worktree for `FEAT-1111` (`feat-FEAT-1111-scripts-issue-claims-fixes-2`), provisioned via
  `parrot sdd worktree ensure --slug scripts-issue-claims-fixes-2 --feature-id FEAT-1111`; `sdd-coder` gives each
  task its own sub-worktree inside it.
- **Module dependency graph**:
  - `M2 → M1`: M2 documents the `claimed_unbound` status and `revision` field introduced by M1 (`close_resolved_issues.py`).
  - `M3 → M1`: M3 documents the `claimed_unbound` status and `revision` field introduced by M1 (`close_resolved_issues.py`).
  - M2 and M3 have no edge between them and run concurrently once M1 is done.
- **Shared files**: None across M1, M2, and M3 (M1 touches Python code + Python unit tests; M2 touches workflow twins,
  `_assets/`, and workflow parity tests; M3 touches `wiki/sdd-tooling/sdd/delegated-fix-lane.md`).
- **Exclusive resources**: None.
- **Cross-feature dependencies**: None (builds on merged FEAT-1031 and FEAT-1101 on `dev`).

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_claim_and_bind_raises_unbound_claim_error_with_revision` | M1 | Verifies `claim_and_bind` raises `UnboundClaimError` (a `RuntimeError` subclass) with `issue_id`, `revision`, `detail`, and `"claim conflict:"` when binding write or expectation read fails after claiming (including `revision=None` when history lookup also fails) |
| `test_cli_claim_reports_claimed_unbound_conflict_with_revision` | M1 | Verifies `--action claim` returns exit `3`, `status == "claimed_unbound"`, `issue == issue_id`, `revision == lifecycle_event_id` (and `None` when unknown), and deletes the unused `--binding-file` |
| `test_exception_report_classifies_unbound_claim_error_as_conflict` | M1 | Verifies `_exception_report("claim", UnboundClaimError(...))` returns `("conflict", 3)` rather than `("invalid", 2)` |

### Integration Tests

| Test | Description |
|---|---|
| `test_issue_closure_workflows.py` | Verifies workflow twin and `_assets/` parity and `claimed_unbound` token coverage across `sdd-fix` and `sdd-brief` twins |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_issue_claims.py
- packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
- packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
- packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
- tests/sdd/test_ledger_workflow_twins.py
- tests/sdd/test_sdd_fix_docs.py
- tests/sdd_scripts/test_sdd_brief_command_contract.py
markers: none

---

## 5. Acceptance Criteria

- [ ] **AC1** When `claim_and_bind()` fails after `LedgerService.claim()` succeeds, it raises `UnboundClaimError`
      (subclass of `RuntimeError`) carrying `issue_id`, `revision` (12-hex `lifecycle_event_id` or `None`), and
      `detail`, with `"claim conflict:"` in its message.
- [ ] **AC2** When `--action claim` catches `UnboundClaimError`, it removes the newly created `--binding-file` and
      prints JSON with `"action": "claim"`, `"status": "claimed_unbound"`, `"issue"`, `"revision"`, and `"error"`
      and exits `3` (never `"invalid"` / exit `2`).
- [ ] **AC3** If `UnboundClaimError` reaches `_exception_report()`, it maps to `"status": "conflict"` and exit `3`.
- [ ] **AC4** The `/sdd-fix` and `/sdd-brief` workflow files (`.claude/commands/`, `.agent/workflows/`,
      `.agents/skills/` and their `packages/ai-parrot/src/parrot/sdd/_assets/` copies) state that a
      `"claimed_unbound"` (exit `3`) outcome means the issue may remain claimed and unbound at the reported revision,
      while preserving twin parity and all existing workflow contract tests.
- [ ] **AC5** `wiki/sdd-tooling/sdd/delegated-fix-lane.md` documents `status: "claimed_unbound"` (exit `3`) and its
      `revision` field and passes `parrot sdd techwiki check --spec sdd/specs/scripts-issue-claims-fixes-2.spec.md --root .`.
- [ ] **AC6** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies is added (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.sdd.scripts.issue_claims import claim_and_bind  # verified: packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:224
from parrot.sdd.scripts.close_resolved_issues import _claim_action, _exception_report, main  # verified: packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886, :779, :1170
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py
async def claim_and_bind(  # line 224
    *, repo_root: Path, issue_id: str, actor: str, execution_key: str, supervisor_pid: int
) -> ClaimBinding | None: ...

# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]: ...  # line 779
def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]: ...  # line 886
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `UnboundClaimError` | `claim_and_bind()` | raised on post-claim binding failure | `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:285` |
| `UnboundClaimError` | `_claim_action()` | caught and serialized as `claimed_unbound` / exit 3 | `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:886` |

Reused anchors: `.claude/commands/sdd-fix.md:73`, `.claude/commands/sdd-brief.md:92`,
`wiki/sdd-tooling/sdd/delegated-fix-lane.md:63`.

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot.sdd.scripts.issue_claims.UnboundClaimError`~~ — does not exist yet (created by Module 1)
- ~~`status == "claimed_unbound"`~~ in `close_resolved_issues.py` — does not exist yet (created by Module 1)
- ~~`LedgerService.unclaim()` rollback inside `claim_and_bind()`~~ — forbidden; unbound claims are recovered via `audit-claims` / reviewed-orphan release

### Edit Sites (Blueprint Anchors)

Verified against: cc697037d1

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | MODIFY | `async def claim_and_bind(` | `issue_claims.py:224` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `def _claim_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:` | `close_resolved_issues.py:886` | 1 |
| `.claude/commands/sdd-fix.md` | MODIFY | `   The claim is authoritative: a non-zero exit DROPS that issue and continues.` | `sdd-fix.md:73` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `The binding file must not exist yet. The action claims only an open issue, and a non-zero exit means this session` | `sdd-brief.md:92` | 1 |
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | `first binding fails after the claim, the issue stays claimed and unbound, and the error names the revision. That` | `delegated-fix-lane.md:63` | 1 |

Module 2 also edits the `.agent/workflows/`, `.agents/skills/`, and `packages/ai-parrot/src/parrot/sdd/_assets/`
copies of `sdd-fix` and `sdd-brief` so `test_host_and_asset_parity` and `TestFixTwins.test_complete_procedure_is_identical_across_hosts` pass. Test files are declared per task.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep `UnboundClaimError` a subclass of `RuntimeError` so existing callers expecting `RuntimeError` remain compatible.
- Include `"claim conflict:"` in the exception message so `_exception_report()` routes it to exit `3` (`"conflict"`).
- Always remove the newly created `--binding-file` (`path.unlink(missing_ok=True)`) on `UnboundClaimError` before returning.
- Preserve exact substring `"a non-zero exit DROPS that issue and continues"` in all `sdd-fix` twins (asserted by
  `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:41`).

### Known Risks / Gotchas
- `.claude/commands/*.md` files are write-protected in the worker sandbox. As in FEAT-1031 and FEAT-1101, if the
  sandbox blocks editing `.claude/commands/sdd-fix.md` and `.claude/commands/sdd-brief.md`, update the `.agent/`,
  `.agents/`, and `_assets/` copies and record the host copy step for `/sdd-done` on the host.
- `TestFixTwins.test_complete_procedure_is_identical_across_hosts` enforces byte-for-byte parity of the normalized
  procedure body across `.claude/commands/sdd-fix.md`, `.agent/workflows/sdd-fix.md`, and `.agents/skills/sdd-fix/SKILL.md`.
- `test_issue_closure_workflows.py::TestClosureWorkflowContract::test_host_and_asset_parity` enforces byte-for-byte
  equality between each workflow file and its `packages/ai-parrot/src/parrot/sdd/_assets/` copy.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:631d00bf390e44765e11349f0a9cc3bcfafb4d14b5ebab2199e12f267a74e532 evaluation_digest=sha256:901cfe6a212b3d0029aeaab94a1bde51bb972a4894e82267e510788811edf0f0 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/scripts-issue-claims-fixes-2.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: claims, closeout, ledger, recovery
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
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "claims",
      "closeout",
      "ledger",
      "recovery"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/scripts-issue-claims-fixes-2.spec.md"
    }
  ],
  "evaluation_digest": "sha256:901cfe6a212b3d0029aeaab94a1bde51bb972a4894e82267e510788811edf0f0",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:631d00bf390e44765e11349f0a9cc3bcfafb4d14b5ebab2199e12f267a74e532",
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

None.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; derived from ledger `fixgroup:cf0f03ea7997` / `issue:67c78430847b`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — update: document `status: "claimed_unbound"` (exit `3`) and its `revision` field on post-claim binding failure
- **API modules**:
  - `parrot.sdd.scripts.issue_claims`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Jesus Lara | Initial draft from `fixgroup:cf0f03ea7997` (`issue:67c78430847b`) |
