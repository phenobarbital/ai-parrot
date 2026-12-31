---
jira: NAV-11109
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, docs]
tags: [ledger, claims, closeout, concurrency, recovery]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/delegated-fix-lane.md
    - wiki/sdd-tooling/sdd/ledger-outbox.md
---

# Feature Specification: Ledger Claim Ownership and Closure Recovery Fixes

**Feature ID**: FEAT-1101
**Date**: 2026-12-30
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: Next release; version unassigned

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-1031 (merged as `5e24753790`) added claim bindings and prepared closures. Its reviews left eleven open
ledger issues in the same four modules. Two let a claim change hands wrongly:

- `issue:7b559f3f3fd8` (major): `bind_claim` accepts a first binding from any live process, so a stranger can bind
  an unbound claim to itself and then withdraw it.
- `issue:49cc338b4427` (major): `prepare_closure` reads ownership and publishes the operation later without holding
  the binding lock, so `release_claim` can free the issue in between.

The others: `issue:434362d826c3` (major, a worker started by hand after a failed launch can never be recorded),
`issue:8761c068db4e` (major, one failing retry hides every other result), `issue:3d91db11ea13` (transient history
error becomes terminal), `issue:53cc280c196d` (15 s limit on the proof fetch), `issue:baaaf6eb8d59` (no repair for
corrupt records), `issue:d6029c95ba10` (contradictory receipts and verdicts accepted), `issue:f9942ec169cc`
(malformed tmux data and claim-free audits read as clean), `issue:ac67579bfbb8` (duplicated helpers) and
`issue:9f283eb62d0a` (inconsistent workflow guidance).

### Goals

- G1. A first binding exists only when the same host action made the claim.
- G2. Releasing a claim and preparing its closure exclude each other.
- G3. A worker started by hand can be recorded for its own execution, and only for that one.
- G4. One failing or corrupt record never hides, ends or blocks healthy ones silently.
- G5. Contradictory evidence and malformed observations are refused or reported as unknown.
- G6. The three workflows, their twins and the wiki describe the resulting behaviour.

### Non-Goals (explicitly out of scope)

- Protection against a malicious process of the same Unix user, which can edit the ledger files directly.
- Changes to `wikitoolkit ledger claim`; a claim made with it stays unbound and is recovered as a reviewed orphan.
- Automatic takeover of any claim, and automatic quarantine of any record.
- The seven group members already fixed by FEAT-1031 (`issue:47088ac7f341`, `issue:52deff6e986b`,
  `issue:5b8adf51723e`, `issue:6e61209ffe6d`, `issue:916fadcfe056`, `issue:a46484fc3106`, `issue:d992b81fbdd3`).
- Deferred: a secret claim token stored in the ledger — only needed if claiming and binding must stay separate steps.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:7f900fe080a6e9213e908bead127737c1d20fedf46a70e25ef7a9194083945ed evaluation_digest=sha256:706d12bfedf31c00d0d0ec82b6f1cda049abba3d087cb493fd9b80c3b3e115d7 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Claim and bind in one step (owner decision, 2026-12-30).** A new host action `claim` checks that the supplied
supervisor PID is an ancestor of the calling process, builds the process identity itself, claims the issue and writes
the first binding for the revision it created. `bind_claim` keeps handling later transitions and refuses a claim that
has no binding. Requiring only the claimant's actor name was rejected: `audit-claims` prints it, so it proves nothing.
If the process dies between the claim and the write, the claim stays unbound; nobody else can bind it, and it goes
through `release-claim --reviewed-orphan`. The actor must be unique to the run, as the workflows already require.

**One lock for release and preparation.** `release_claim` already holds the binding lock and rechecks pending
closures under it. `prepare_closure` now takes the same lock for every eligible claimed issue, in sorted issue order,
re-reads each expectation under it, and keeps all locks until the operation is published. The lock never waits: a
busy one makes preparation pending (exit 4) with nothing published.

**Recording a manual worker.** The new action `adopt-worker` moves a `launch_pending` binding to `handed_off`. It
runs on the host, needs the exact claim revision and a reason, and derives the worker from tmux rather than from
caller input: the named session must be one of this repository's live worker sessions and its start directory must
be the registered worktree of the binding's own execution key. It can therefore only attach a claim to the worker
of that same execution. It refuses while the launcher is positively active, unless the caller is that launcher.

**Corrupt records.** The store gains one tolerant `scan()` that returns readable operations and a map of unreadable
entries. Retry, status and audit work from it, so healthy operations stay visible. Release stays blocked while any
operation is unreadable. The new action `quarantine` moves one entry that `scan()` reports as unreadable into
`closure/quarantine/`, unchanged, with a note of the reason and time. A readable entry is refused.

**Outcomes.** Retry returns one row per operation. An `unknown_revision` keeps the operation `confirmed` and
retryable. The proof fetch gets its own 300 s limit.

### Component Diagram
```
close_resolved_issues (CLI) ──→ issue_claims  (claim · adopt-worker · bind · audit · release)
          │                          │  binding lock
          └──→ issue_closure ────────┤  (prepare · confirm · retry)
                                     ▼
                               closure_store (scan · quarantine · Git helpers)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LedgerService.claim` / `issue_expectation` | uses | Unchanged; the atomic claim stays in the ledger |
| `ClosureStore._binding_lock` | uses | Same lock for release, bind, adopt and prepare |
| `feature_launcher.live_worker_sessions` | uses | Source of live worker identity |

### Data Models
```python
@dataclass(frozen=True)
class ClosureScan:
    operations: dict[str, tuple[ClosureIntent, ClosureReceipt]]
    unreadable: dict[str, str]  # path relative to the closure root -> reason
```

### New Public Interfaces

`parrot sdd closeout resolve-issues` gains `--action claim`, `--action adopt-worker` and `--action quarantine`.
Results stay JSON with exits 0 success, 2 invalid, 3 conflict, 4 pending.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Store scan, quarantine and shared Git helpers | R7 | `ClosureStore._load_visible` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:462`. No tolerant enumeration or repair: Does NOT Exist `ClosureStore.scan` (query: `grep -rn "def scan\|quarantine" packages/ai-parrot/src/parrot/knowledge/wiki/ledger/`) | G4, G5, AC8, AC9, AC10, AC11 | scan, quarantine, receipt validator, 3 moved helpers | ~150 |
| M2: Claim ownership | R7 | `_supervisor_owns` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:157`. No joint claim and bind: Does NOT Exist `claim_and_bind` (query: `grep -rn "claim_and_bind\|adopt_worker" packages/`) | G1, G3, AC1, AC2, AC5, AC6, AC12 | 2 functions, 1 refusal, probe checks | ~150 |
| M3: Closure coordination | R7 | `ClosureStore._binding_lock` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:577`. No per-operation retry result: Does NOT Exist `retry_report` (query: `grep -rn "retry_report" packages/`) | G2, G4, AC3, AC4, AC7, AC8 | locking, 1 function, 1 constant | ~80 |
| M4: Command line actions | R7 | `_dispatch_action` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:912`. No such actions: Does NOT Exist `--action quarantine` (query: `grep -n "adopt-worker\|quarantine" packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`) | G1, G3, G4, G5, AC1, AC5, AC7, AC9, AC10, AC11, AC12 | 3 actions, verdict checks | ~110 |
| M5: Workflow twins | R6 | `LANE_TOKENS` — verified: `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py:31` | G6, AC13 | text edits in existing files | ~60 |
| M6: Wiki pages | R6 | `bind_claim` section — verified: `wiki/sdd-tooling/sdd/delegated-fix-lane.md:39` | G6, AC14 | text edits in existing files | ~40 |

Totals: 6 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 4 · deferred 1 · est. new LOC 590

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1–M4 | no | Signatures fixed below | Locking and failure branches need judgement |
| M5, M6 | no | Passages listed in the tasks | Prose must be reconciled with code |

### Module 1: Store scan, quarantine and shared Git helpers
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py`
- **Responsibility**: Tolerant enumeration, guarded quarantine, phase-dependent receipt checks, one copy of the
  commit, repository and tree-entry helpers, and a caller-selected Git timeout.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies closure_store.py
  def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None,
           timeout: float = 15) -> str:  # verified: closure_store.py:157
      """Decode output with ``surrogateescape`` so a non-UTF-8 path name never aborts a read."""
  def repository_id(root: Path) -> Path:
      """Resolve the shared Git directory of all linked worktrees."""
  def commit_id(root: Path, ref: str) -> str:
      """Resolve a full SHA-1 commit; ValueError when the result is not one."""
  def tree_entry(root: Path, commit: str, path: str) -> tuple[str, str] | None:
      """Read one literal path's mode and blob, checking the blob exists; ValueError for a non-regular file."""
  class ClosureStore:
      async def scan(self) -> ClosureScan:
          """Read every operation and binding; unreadable entries are reported, never raised. Creates nothing."""
      async def quarantine(self, entry: str, *, reason: str) -> Path:
          """Move one entry that scan() reports unreadable, byte for byte, under its lock; ValueError otherwise."""
  # modifies resolution_models.py
  class ClosureReceipt(BaseModel):  # verified: resolution_models.py:236
      def _phase_evidence(self) -> "ClosureReceipt":
          """confirmed/applied/pending_delivery/complete need both SHAs; pending_delivery/complete need events."""
  ```

### Module 2: Claim ownership
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py`
- **Responsibility**: Joint claim and bind, refusal of a detached first binding, recording a manual worker, strict
  tmux parsing, scan-based audit and release checks, quoted recovery commands.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # modifies issue_claims.py
  async def claim_and_bind(*, repo_root: Path, issue_id: str, actor: str, execution_key: str,
                           supervisor_pid: int) -> ClaimBinding | None:
      """Claim an open issue for a verified ancestor process and write its first binding.
      None when the issue is not open. The supervisor is verified before anything is claimed."""
  async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:  # verified: issue_claims.py:207
      """Unchanged transitions; ValueError("claim binding conflict: ...") when the claim has no binding."""
  async def adopt_worker(*, repo_root: Path, issue_id: str, expected_revision: str, tmux_session: str,
                         reason: str) -> ClaimBinding:
      """Move launch_pending to handed_off for the live worker in the execution key's own worktree.
      ValueError containing "conflict" for a stale revision, wrong phase, foreign session or active launcher."""
  ```

### Module 3: Closure coordination
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`
- **Responsibility**: Hold claim locks through publication, one retry result per operation, retryable
  `unknown_revision`, longer proof fetch, shared Git helpers.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # modifies issue_closure.py
  _FETCH_TIMEOUT = 300
  async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:
      """One row per operation: the receipt fields, or operation_id/phase "error"/error for a failure.
      Unreadable operations found by scan() are included as error rows."""
  async def retry_closures(...) -> list[ClosureReceipt]:  # verified: issue_closure.py:627; contract unchanged
  ```

### Module 4: Command line actions
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: `claim`, `adopt-worker`, `quarantine`; per-operation retry rows and aggregate exit; unreadable
  entries in `status` and `audit-claims`; contradictory verdict and empty review refusal; removal of local copies.
- **Depends on**: Modules 1, 2 and 3
- **Interface Skeleton**:
  ```python
  # modifies close_resolved_issues.py — flags only, no new public function
  # --action claim         --root --issue --actor --execution-key --supervisor-pid --binding-file <new file>
  # --action adopt-worker  --root --issue --expected-revision --tmux-session --reason
  # --action quarantine    --root --entry --reason
  ```

### Module 5: Workflow twins
- **Path**: `.claude/commands/sdd-fix.md`, `.claude/commands/sdd-brief.md`, `.claude/commands/sdd-done.md`
  (and their `.agent/workflows/`, `.agents/skills/` and `_assets` copies)
- **Responsibility**: Use `claim`, describe `adopt-worker`, correct rerun, cleanup and blocked-receipt guidance.
- **Depends on**: Module 4

### Module 6: Wiki pages
- **Path**: `wiki/sdd-tooling/sdd/delegated-fix-lane.md`, `wiki/sdd-tooling/sdd/ledger-outbox.md`
- **Responsibility**: Document the actions and recovery paths.
- **Depends on**: Module 4

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_scan_reports_corrupt_entries_and_keeps_healthy_ones` | M1 | Corrupt manifest, receipt, stray name, binding |
| `test_quarantine_moves_only_unreadable_entries` | M1 | Bytes preserved; readable, unknown and traversal entries refused |
| `test_receipt_requires_phase_evidence` | M1 | Missing SHA or events refused on load |
| `test_claim_and_bind_records_the_caller` | M2 | Claim and binding share one revision |
| `test_foreign_supervisor_claims_nothing` | M2 | PID that is not an ancestor leaves the issue open |
| `test_unbound_claim_cannot_be_bound` | M2 | The reported takeover is refused |
| `test_adopt_worker_accepts_only_its_own_live_worktree` | M2 | Foreign, dead, stale and active-launcher cases refused |
| `test_malformed_tmux_data_is_unknown` | M2 | `%bogus`, unparseable listing |
| `test_release_cannot_run_between_ownership_and_publication` | M3 | Deterministic interleaving, both orders |
| `test_unknown_revision_stays_retryable` | M3 | Second pass completes the same operation |
| `test_retry_report_has_one_row_per_operation` | M3 | A failure keeps the other results |
| `test_proof_fetch_uses_its_own_timeout` | M3 | Only the fetch gets the longer limit |
| `test_cli_claim_adopt_and_quarantine` | M4 | Arguments, JSON and exits |
| `test_contradictory_verdict_and_empty_review_are_refused` | M4 | Baseline-red runs stay accepted |
| `test_audit_and_status_report_unreadable_entries_without_claims` | M4 | Exit 4, never clean |

### Integration Tests
| Test | Description |
|---|---|
| `test_issue_closure_workflows.py` | Workflow tokens, parity and the feature, brief and inline sequences |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py
- packages/ai-parrot/tests/sdd/test_issue_claims.py
- packages/ai-parrot/tests/sdd/test_issue_closure.py
- packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
- packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py
- packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
- packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
- tests/sdd/test_ledger_workflow_twins.py
- tests/sdd/test_sdd_fix_docs.py
- tests/sdd_scripts/test_sdd_brief_command_contract.py
markers: none

## 5. Acceptance Criteria

- [ ] **AC1** `--action claim` claims an open issue and writes a binding for the same lifecycle revision and the verified supervisor process.
- [ ] **AC2** `bind-claim` for a claim that has no binding is refused and writes nothing, whichever process calls it.
- [ ] **AC3** While `prepare` holds an issue's ownership, `release-claim` for that revision does not append `issue.unclaimed`.
- [ ] **AC4** While `release-claim` holds an issue, `prepare` publishes no operation and reports pending with exit 4.
- [ ] **AC5** `adopt-worker` moves a `launch_pending` claim to `handed_off` for the live worker session of its own execution key.
- [ ] **AC6** `adopt-worker` refuses a stale revision, another execution's session, a dead session and a positively active launcher.
- [ ] **AC7** `--action retry` prints one row per operation and an aggregate exit code even when some operations fail.
- [ ] **AC8** An `unknown_revision` result leaves the operation retryable, and the proof fetch has a 300 second limit.
- [ ] **AC9** Unreadable operations and bindings are reported by `status` and `audit-claims`, also when nothing is claimed, with exit 4.
- [ ] **AC10** `quarantine` preserves the original bytes of an unreadable entry with a reason, and refuses readable or unknown entries.
- [ ] **AC11** Receipts without the evidence of their phase, verdicts with an unexplained failed runner and empty reviews are refused.
- [ ] **AC12** A malformed pane ID or an unparseable tmux listing gives `unknown`, and printed recovery commands quote the root path.
- [ ] **AC13** The nine workflow files and their packaged copies use `--action claim` and agree on rerun, cleanup and blocked receipts.
- [ ] **AC14** The two wiki pages describe the three new actions and pass `parrot sdd techwiki check`.
- [ ] **AC15** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies is added.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.closure_store import ClosureStore, _git, _json_bytes  # verified: closure_store.py:274, :157, :59
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureReceipt  # verified: resolution_models.py:277, :236
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: issue_claims.py:17
from parrot.flows.dev_loop import feature_launcher  # verified: parrot/sdd/launch_cli.py:95
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
class ClosureStore:  # line 274
    def _load_visible(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:  # line 462
    async def pending(self) -> list[str]:  # raises on a malformed entry; keep that contract
    async def _binding_lock(self, issue_id: str, revision: str) -> AsyncIterator[None]:  # line 577, non-blocking flock
    def _read_binding(self, path: Path) -> tuple[ClaimBinding, str]:  # line 597
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py
    async def claim(self, issue_id: str, actor: str) -> bool:  # line 512
    async def issue_expectation(self, issue_id: str) -> IssueExpectation:  # line 554
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
def live_worker_sessions(primary: Path) -> list[str]:  # line 828
def _session_path(name: str) -> Path | None:  # line 791
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `claim_and_bind` | `LedgerService.claim()` | method call | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:512` |
| `adopt_worker` | `live_worker_sessions()` | function call | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:828` |
| `retry_report` | `ClosureStore.scan()` | method call | Module 1 |

Reused anchors: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py:157`,
`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:912`,
`packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py:31`, `wiki/sdd-tooling/sdd/delegated-fix-lane.md:39`.

### Does NOT Exist (Anti-Hallucination)
- ~~`ClosureStore.scan`~~ and ~~`ClosureStore.quarantine`~~ — created by Module 1
- ~~`claim_and_bind`~~ and ~~`adopt_worker`~~ — created by Module 2
- ~~`retry_report`~~ — created by Module 3
- ~~`--action quarantine`~~, ~~`--action adopt-worker`~~, ~~`--action claim`~~ — created by Module 4
- ~~`LedgerIndex.claim_issue` returning an event ID~~ — it returns `bool`; read the revision with `issue_expectation`

### Edit Sites (Blueprint Anchors)

Verified against: 5e24753790

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | MODIFY | `    def _pending(self) -> list[str]:` | `closure_store.py:482` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` | MODIFY | `class ClosureReceipt(BaseModel):` | `resolution_models.py:236` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | MODIFY | `async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:` | `issue_claims.py:207` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | MODIFY | `async def prepare_closure(` | `issue_closure.py:257` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `def _status_report(root: Path) -> tuple[dict, int]:` | `close_resolved_issues.py:890` | 1 |
| `.claude/commands/sdd-fix.md` | MODIFY | `**Bind each claim immediately (FEAT-1031)**` | `sdd-fix.md:70` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `**Bind the claim immediately (FEAT-1031).**` | `sdd-brief.md:84` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `3, blocked or conflict` | `sdd-done.md:1073` | 1 |
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | `Bind on the host immediately after claiming.` | `delegated-fix-lane.md:53` | 1 |
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | `An open PR gives pending_merge (exit 4)` | `ledger-outbox.md:48` | 1 |

The anchors of the last five rows omit Markdown code marks. Module 5 also edits the `.agent/workflows/`,
`.agents/skills/` and `packages/ai-parrot/src/parrot/sdd/_assets/` copies of its three files. Tests are listed per task.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Blocking file, Git and tmux work runs through `asyncio.to_thread`; every subprocess has a timeout.
- Durable writes use `_atomic_write_bytes` and `_fsync_directory`; new directories use `_mkdir_durable`.
- Errors keep the CLI exit mapping of `_exception_report`: put `conflict` in conflict messages.

### Known Risks / Gotchas
- `flock` on a second descriptor blocks inside one process too. `_expectation` takes the inline binding lock today;
  it must stop doing so once `prepare_closure` holds it, or inline preparation always reports busy.
- `retry_closures` runs inside `release_claim` while the binding lock is held, so `confirm_closure` must never take one.
- The stricter receipt check runs on load. Receipts written by the current code must still load, including `applied`
  without events, which `_confirm` saves just before `blocked`.
- Selector verdicts with `baseline_red` failures are valid. Refuse a failed runner only when no failure entry of that
  runner explains it.
- Git selector variables stay cleared; the moved helpers must keep `GIT_NO_LAZY_FETCH` and literal path handling.
- `.claude/` files are write-protected in the worker sandbox. The workflow task edits the other copies and hands the
  `.claude/commands` changes to the host, as FEAT-1031 did.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: scripts-issue-claims-fixes
entries:
  - id: claim-and-bind-together
    statement: The first binding of a ledger claim is written only by the host action that made the claim.
    relation: requires
    about: [sdd-tooling]
    targets: [file:packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py]
    contradicts: []
    supersedes: []
    rationale: The claimant's actor name is visible to every process, so a later first binding cannot prove ownership.
    rejected_alternatives: [Compare the actor name only, Return a secret token from the claim]
```

## Consequences

<!-- decision-audit: input_digest=sha256:7f900fe080a6e9213e908bead127737c1d20fedf46a70e25ef7a9194083945ed evaluation_digest=sha256:706d12bfedf31c00d0d0ec82b6f1cda049abba3d087cb493fd9b80c3b3e115d7 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: claims, closeout, concurrency, ledger, recovery
- Targets resolved: 1/1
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
    "targets_resolved": 1,
    "targets_total": 1,
    "unmapped_tags": [
      "claims",
      "closeout",
      "concurrency",
      "ledger",
      "recovery"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:706d12bfedf31c00d0d0ec82b6f1cda049abba3d087cb493fd9b80c3b3e115d7",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:7f900fe080a6e9213e908bead127737c1d20fedf46a70e25ef7a9194083945ed",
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
    "structural_revision": "sha256:860ac1be83638360f838c94c67147cf7cd7f3b380c618705fa4143be570ea92f",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] How does a first binding prove it belongs to the claimant? — *Resolved by the owner, 2026-12-30*: claim and bind in one step
- [x] Which lock covers preparation and release? — *Owner accepted the binding lock by starting this fix*: the existing one, held by `prepare` until publication

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the design comes from reproduced ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — update: claim, adopt-worker and recovery
  - `wiki/sdd-tooling/sdd/ledger-outbox.md` — update: retry rows, unreadable records and quarantine

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-30 | Jesus Lara (with Claude) | Initial draft from fixgroup:1e02a237f637 |
