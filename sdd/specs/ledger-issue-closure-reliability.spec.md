---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, dev-loop, docs]
tags: [ledger, closeout, reconciliation, concurrency, recovery]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/ledger-outbox.md
    - wiki/sdd-tooling/sdd/delegated-fix-lane.md
    - wiki/sdd-tooling/sdd/ledger-fix-groups.md
---

# Feature Specification: Reliable Ledger Issue Closure and Claim Recovery

**Feature ID**: FEAT-1031
**Date**: 2026-12-15
**Author**: Jesus Lara (with Codex)
**Status**: approved
**Target version**: Next release; version unassigned

## 1. Motivation & Business Requirements

### Problem Statement

The 2026-12-15 reconciliation found 24 claimed issues without corresponding active workers. Twenty-three
already had implementing commits integrated into dev; one had only a partial fix and was released to open.
The incident exposed missing index-level links, missing follow-up resolution evidence, best-effort closure
that exits successfully on write failures, and durable claims without trustworthy execution ownership.
The observed cases are evidence for this design, not a hard-coded migration list.

The accepted conversation scope covers complete discovery, explicit resolution evidence, post-integration
closure, durable retry and conservative abandoned-claim recovery across features and briefs.

### Goals

- G1. Account for every explicitly associated issue, including index-only and post-review follow-ups.
- G2. Close only fully resolved issues with verified evidence and confirmed integration into the intended base.
- G3. Persist pending operations independently of a worktree and recover safely after interruption.
- G4. Prevent stale close/release operations from overriding reassignment, including reclaims by the same actor.
- G5. Diagnose abandoned claims without treating inaccessible processes or tmux as inactivity.
- G6. Make pending, blocked and completed outcomes explicit across workflow hosts and packaged assets.

### Non-Goals (explicitly out of scope)

- Automatic merges, source-code fixes, branch deletion, force pushes or changes to required review/E2E gates.
- Global distributed leases or automatic TTL-based claim release; timestamp age is diagnostic only.
- Semantic inference of resolution from a commit message, changed-file overlap, or feature completion alone.
- Deferred: a background scheduler or GitHub webhook service — explicit host retry and closeout invocations cover
  recovery; a continuously running service would require a separately agreed operational lifecycle.
- Deferred: remote-only ledger recovery — this feature reports unsupported storage rather than creating a
  competing local ledger. Existing event delivery remains responsible for publishing completed local events.

## Governing Decisions

<!-- decision-audit: input_digest=sha256:b6462f2b2b46efd8082d1cc20bcbcd6c65ae828f416fefbf95cc93edfba3bb13 evaluation_digest=sha256:686b962d418b8286bb062e04f0a375fe4769515dfc121ab99542fe14d4ad4cd4 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Separate issue discovery, resolution assertion, preparation, integration confirmation and ledger mutation.
All automatic paths use the same host coordinator, including an inline fast-lane fix. The issue status vocabulary
remains `open/claimed/closed/superseded`; pending closure is an operation state, not a fifth issue status.

The host prepares immutable evidence after existing review, lint, test and E2E gates. Preparation never closes
an issue. It captures exact base/head object IDs, explicit per-issue resolution assertions, verification evidence,
the observed ledger lifecycle revision, and repository/base identity in shared durable storage. A PR-only finish
leaves a visible pending operation. Confirmation proves integration into the intended base before writing a
guarded `issue.closed`. Retry can run from the primary checkout after the original worktree is removed.

### Association and evidence contract

1. Discover the union of index `ledger_issue`, `ledger_issues`, index/task `discovered_from`, task markdown
   `Discovered-from`, and issue IDs in spec/brief frontmatter. Preserve each source. Spec body, unrelated commit
   messages and `feature=` in ledger listings are never ownership or resolution evidence. Deduplicate IDs;
   reject malformed declared IDs and escaping paths with a visible error, never silently omit them.
2. Association creates a report row even when no task can be attributed. An index-only issue has an empty task
   set; do not attach it to every task just to satisfy the gate. Legacy spec-level links keep their conservative
   all-feature task scope, but still need an explicit resolution assertion.
3. Store explicit assertions in index `issue_resolutions`, keyed by issue ID. Each entry has
   `outcome: resolved|partial|deferred`, nonempty `reason`, `task_ids`, full `commit_shas`, and
   `resolution_files`. `record-resolution` validates and updates only that field under a file-content
   compare-and-swap; it never stamps tasks verified, commits, or stages. The user/implementer owns the semantic
   assertion; a parser cannot infer that an arbitrary patch fixes a bug.
4. A resolved assertion requires nonempty implementing commits inside the immutable `base_sha..head_sha`
   range and changed resolution files in those commits. All attributed tasks must be `done` and `verified`;
   `partial`, `forced`, `done-with-issues`, missing tasks and empty task sets fail the task-backed route.
   For an inline fix without tasks, the commit-backed route requires the existing closeout review and validation
   evidence bound to the implementation revision. Neither route allows a bare commit-message reference to close.
5. Explicit `resolution_files` permit a cause fixed outside the original `about` files, with a reason explaining
   the relationship. Preserve original `about` as diagnostic context. Require the asserted files to be changed
   by the asserted commits; overlap with unrelated changes in the feature is insufficient.
6. Normalize passing validation using the existing `verdict_from_json` contract, not a second runner. A stored
   `ClosureValidation` binds that verdict to `head_sha` and its checked file manifest, plus hashed review/test
   artifacts. Require `status == passed` and actual executed tests for executable changes; documentation-only
   changes may use an explicit reviewed documentation check. No-tests, unavailable and all-cached execution
   cannot silently stand in for testing executable changes. Existing baseline-red semantics stay authoritative.
   Later bookkeeping-only index/task commits may advance HEAD when every checked source/test blob is unchanged.
   **Verdict artifact (owner decision, 2026-12-30).** The host closeout step that runs validation writes the
   verdict and the tested commit into one file: read HEAD, run the existing selector with `--verdict --fresh`,
   require an unchanged HEAD and no tracked modification, then write
   `{"schema_version": 1, "head_sha": <HEAD>, "verdict": <selector verdict JSON>}`. `ClosureValidation.artifacts`
   holds exactly one reference to it, with `media_type` `application/vnd.parrot.closure-verdict+json`,
   a worktree-relative `relative_path`, and its size and SHA-256. Validation rejects a missing or repeated
   reference, a hash or size mismatch, and a `head_sha` or verdict that differs from the `ClosureValidation`.
   A documentation-only check has `verdict: null` and needs no verdict artifact.
7. Copy the required evidence into the durable operation before acknowledging preparation; `/tmp` paths and
   a `verification` string alone cannot become the sole surviving evidence. The commit/tree manifest includes
   file modes and absence for deletions; include both paths of a rename. Reject symlink/path traversal in inputs.

### Inline fixes without tasks

Only the fast inline lane creates an untracked `sdd/state/.brief/<run_id>/closure.index.json` in its worktree.
Use a fresh UUID per run and exclusive creation under real directories. Reuse this same path for
`record-resolution`, `plan` and `prepare`. The header contains `type: inline`, `feature_id: inline:<run_id>`,
the intended `base_branch`, the session's `claim_actor`, its nonempty `ledger_issues`, `tasks: []` and initially
`issue_resolutions: {}`. No spec or synthetic task is required. Never stage the file.
Only allow commit-backed eligibility for this confined path and matching run ID, with empty assertion task IDs,
an exact running binding per issue for this actor and execution key, and the same reviewed validation as above.
Use `inline:<run_id>` as the binding execution key. The host checks ownership at preparation.
A read-only plan reports any unverified prerequisite.
An empty task list in a feature, brief or plan cannot select this route. Persist the assertions and provenance
in the intent so confirmation and retry never need the temporary index.

### Final commit identity (FEAT-1059)

Worker assertions are provisional until the host finishes any deferred signing. Keep the existing authorization,
review, E2E, acceptance and hotfix gates. At the authorized pre-push step, run the existing
`parrot sdd worktree push-protection disable` where required. It can rewrite every unpushed commit.
Stop on failure, unreadable signing state or a true `parrot-sdd.signingDeferred` marker.
Compare HEAD before and after the command.
If rewritten, have the owner re-attest the implementing commits in the signed range with `record-resolution`.
Never substitute SHAs by subject or tree similarity. Commit tracked assertion changes as bookkeeping.
Refresh review and validation on the resulting HEAD and rerun applicable gates, including the required
acceptance check and recheck. Preserve original evidence and Step 7 stamps. Never synthesize a pass.
Only then plan and prepare. Require the validated HEAD to equal or be an ancestor of the prepared HEAD,
allowing only the bookkeeping exception above. Check HEAD again before push. A further rewrite invalidates
preparation and requires fresh evidence and a new operation. Never retarget an existing operation.
If the host stops after disabling a previously enabled guard and before pushing, restore that guard before
returning control to a worker. Dry runs never change signing or protection state.

### Durable operation and merge proof

Use `<resolved-ledger-dir>/closure/`, resolved from the same shared root/configuration as `LedgerService`.
Keep immutable manifests/evidence under `operations/<operation-id>/`, mutable receipts beside them, and claim
bindings under `claims/<issue-id-without-prefix>/<lifecycle-event-id>.json`. This directory is untracked and
outside linked worktrees. It is not `outbox/pending`: that outbox carries already-created ledger events.

`operation_id` is the SHA-256 of canonical immutable inputs, excluding clocks, retry counters and the eventual
PR number. Inputs include repository identity, feature/brief key, base branch, base/head SHA, sorted assertions,
expected lifecycle revisions and evidence hashes. **Repository identity (owner decision, 2026-12-30)** is the
symlink-resolved absolute path of `git rev-parse --path-format=absolute --git-common-dir`, so all linked worktrees
share it; a moved clone gets a new identity and its older operations are rejected. Planning records it,
`prepare` requires it to match the supplied repository, and confirm/retry require it to match the repository
they run in. `load` has no repository argument: it verifies that the stored identity is covered by the
operation ID. Repeated preparation of identical input returns the same
operation. Changed HEAD/evidence/ownership creates a new operation; supersession is recorded explicitly and
never silently erases the older pending operation. Retrying an older operation cannot bypass its expectation.

Publish files with write/fsync/atomic replacement and directory fsync, using the existing outbox primitive.
Use a bounded nonblocking POSIX `flock` around each operation's receipt; an unavailable lock yields pending,
not an unlocked fallback. Filesystem I/O runs off the event loop as in existing ledger storage. Reject symlinked
storage roots, wrong repository IDs, unsupported schemas, oversized records and hash mismatches. Manifest cap:
2 MiB; evidence artifact cap: 8 MiB each, 64 MiB total per operation. Over-budget preparation fails visibly and
does not report durability. No automatic deletion or journal truncation is introduced.

The host pins base/head objects in `refs/parrot/ledger-closure/<operation-id>/{base,head}` in the shared Git
repository before preparation succeeds. Writes are create-or-identical, never overwrite another value. Missing
pins after a crash are repairable from a valid manifest; missing objects block retry. Retain pins in v1 so a
removed feature branch/worktree and Git GC cannot destroy the evidence. No source checkout or staging changes.

Confirm against a freshly fetched configured remote base; fetch failure is pending. Do not recalculate the
original diff against a moving `origin/dev`. Supported proof routes:

- **Ancestry:** the prepared head is reachable from the fetched intended base. Verify the recorded implementation
  file manifest at the selected integration commit, so removal/replacement during conflict resolution blocks.
- **PR merge/squash/rebase:** use bounded `gh api` reads to verify repository, base ref, merged state, original PR
  head equal to the prepared head, and merge commit reachable from the fetched base. Compare every prepared
  implementation/test file blob and mode (including deletions) at that merge commit. A conflict-edited file,
  changed PR head, missing object or ambiguous proof is `blocked` and needs fresh reviewed evidence; patch-id
  similarity alone is insufficient. Other base changes outside those paths do not invalidate proof.

PR metadata is a locator/receipt field and cannot replace immutable evidence. An open or closed-unmerged PR
never closes an issue. A PR closed without merging remains blocked until a host explicitly releases its exact
inactive claim; release is never inferred from PR state alone. Direct ancestry proof works without GitHub API.
No new HTTP client or provider dependency is required; Git/gh subprocesses use argument arrays and timeouts.

### Atomic ownership and replay

Add an optional materialized `lifecycle_event_id` to each issue, advanced only by an applied
`opened/claimed/unclaimed/closed/superseded` transition. An ineffective competing claim does not advance it.
An expectation contains this ID, current status and claimant. Thus unclaim/reclaim by the same actor is an
observable change. Unrelated Jira links or acknowledgement do not invalidate the expectation.

`LedgerIndex.apply_guarded_resolution` strictly syncs, checks expectation and appends/reduces under one
`ledger_transaction`. Automatic callers do not call `close --force` or impersonate the original claimant.
The original claim binding authorizes a declared handoff to the closeout actor; a changed expectation returns
conflict and appends nothing. Open issues require an explicit resolution assertion and an open-state expectation.

Extend closed/unclaimed payloads with optional, all-or-none `operation_id` and `expected` fields. Legacy events
remain valid. Store the operation marker in the reduced result. The exact already-applied operation returns
`already_applied` even after a crash before its receipt; a different terminal result is reported as
`already_terminal` with the original evidence intact, not claimed as this operation's success. Guarded replay
checks the same expectation and leaves mismatched state unchanged. Delivery conflict checks detect mismatches
before publication; `drop_redundant_closes` must not discard a guarded conflict as ordinary redundant work.

For pre-upgrade materialized rows without a lifecycle ID, derive the last effective lifecycle transition from
strict local event replay under the transaction and cache it. Do not rebuild the whole live ledger to serve a
single mutation. If history is unavailable, return `unknown_revision`; never substitute a timestamp or global
cursor. Keep existing unguarded manual APIs and historical event semantics unchanged.

### Claim bindings and recovery

Bind each new claimed issue to its exact lifecycle event, actor and execution key immediately after claim.
A binding records local host/boot identity, process PID plus process start token when available, and optional
tmux session/pane identity. PID alone is insufficient. An inline session registers its supervising process;
delegation atomically changes the binding only for the same claim revision after launch succeeds. Failed launch
remains `launch_pending`, and a crash before binding leaves `unknown`; neither silently licenses release.
Before starting the delegated process, persist `launch_pending` under the binding lock. Binding handoff and
release share that lock (lock order: binding lock, then ledger transaction); release rechecks the binding hash
while holding it. This prevents a dead parent observation from releasing work being handed to a live child.

`audit-claims` reports `active`, `inactive`, `unknown`, `handoff_pending` or `closure_pending` per claim with
observations and a recovery command. Use direct, bounded host process/tmux observations. Do not use
`live_worker_sessions() == []` as inactivity: that function collapses inaccessible tmux into an empty list.
A positive matching process/session observation wins; permission errors, foreign hosts, unsupported process
identity, missing bindings or incomplete probes mean unknown. Boot/PID reuse must not match an old worker.
For a delegated binding, an absent matching pane plus an absent matching process can establish inactive;
an unobservable source cannot. Closure pending takes precedence over release: retry closure before re-offering
implemented work.

`release-claim` requires an explicit issue ID, expected lifecycle ID and reason, re-probes immediately, then
uses the guarded ledger transaction. Default release requires positively inactive binding. A separate
`--reviewed-orphan` operator assertion supports legacy/unobservable claims, records its reason, remains
per-issue, and cannot override a positive active observation. Workflows never supply this flag automatically.

Voluntary withdrawal is distinct from recovery. On Cancel or abort before delegation, the running owner may
pass its original `ClaimBinding` as `--owner-binding FILE`, mutually exclusive with `--reviewed-orphan`.
Under the binding lock require an exact stored binding match, a current claimed expectation and matching actor,
issue, revision and execution key. Independently verify the local supervisor as the invoking process or its
ancestor by host, boot, PID and start token with a bounded process walk. A file or actor string alone grants
no authority. Only the verified owner's own activity is expected.
Never replace a live binding to authorize withdrawal. Refuse unknown identity, another active
owner, pending launch, handoff, pending closure or a changed binding. Check the revision again inside the
ledger transaction and record the voluntary reason with one guarded unclaim. On refusal retain the claim and
report the blocker. Never select this mode during audit or unattended recovery.

No bulk force release, heartbeat daemon or time-based expiry is added.

### CLI and outcomes

Extend the existing command; no new top-level service or optional hook is responsible for correctness:

```text
parrot sdd closeout resolve-issues --action plan --worktree PATH --index PATH --base REF
parrot sdd closeout resolve-issues --action record-resolution --worktree PATH --index PATH --resolution-file JSON
parrot sdd closeout resolve-issues --action prepare --worktree PATH --index PATH --base REF --validation-file JSON
parrot sdd closeout resolve-issues --action confirm --root PATH --operation ID [--pr NUMBER]
parrot sdd closeout resolve-issues --action retry --root PATH [--operation ID]
parrot sdd closeout resolve-issues --action supersede --root PATH --operation ID --reason TEXT [--pr NUMBER]
parrot sdd closeout resolve-issues --action status --root PATH
parrot sdd closeout resolve-issues --action bind-claim --root PATH --binding-file JSON
parrot sdd closeout resolve-issues --action audit-claims --root PATH
parrot sdd closeout resolve-issues --action release-claim --root PATH --issue ID --expected-revision EVENT --reason TEXT [--reviewed-orphan | --owner-binding FILE]
```

**Added after code review (issue:916fadcfe056, issue:d992b81fbdd3).** `supersede` is a host-only tenth action
that retires a `prepared` or `pending_merge` operation that will never merge, records the reason and is terminal;
it fetches the intended base first and refuses when the head (or the PR given with `--pr`) is merged, when the base
already holds every checked file, or when the remote cannot be read. It cannot detect a squash merge whose files
changed again if no PR number is known. No workflow runs it automatically. A pending operation holds a claim only
for the exact lifecycle revision in its expectations. Preparation takes a claimed issue only with a claim binding
for that revision whose `execution_key` is the index `feature_id`; a `claim_actor`, when present, must also match
but is not proof on its own. An SDD-lane group binds with its session actor and the same supervisor then renames the running binding to
`FEAT-<NNN>`. `prepare` exits 3 and lists `unowned_claims` when any claim is left out for ownership (an unreadable claim record counts, as `claim_unverifiable`). A
`launch_pending` binding is released only with `--reviewed-orphan` when its supervisor is not seen alive, and no
owner is reported inactive from outside the initial PID namespace.

All actions produce one JSON report. Mutation actions accept `--dry-run`, which performs no writes, fetches,
pins, claims, Jira updates or outbox delivery; unavailable local proof is reported, not manufactured.
`plan/status/audit-claims` are read-only and never instantiate a create-on-read store.
Omitting `--action` maps to `plan` with a visible migration warning; it never retains the old pre-merge close.
Existing `--feature-id` and `--actor` remain accepted where meaningful. The Python compatibility entry point
`close_resolved_issues` retains its existing call signature but becomes a planner; callers needing mutations
must use the new coordinator. Update callers/tests together; do not silently preserve automatic `--force`.

| Exit | Meaning | Cleanup policy |
|---|---|---|
| 0 | Requested plan/read/record/prepare/apply completed; JSON distinguishes each phase | A prepared operation is not a closed issue |
| 2 | Invalid input, unsupported storage/platform, corrupt evidence | Keep worktree/evidence and report reason |
| 3 | Stale expectation, contradictory resolution or ambiguous merge proof | Block automatic close/release; preserve evidence |
| 4 | Pending merge, transient I/O/network/lock failure or incomplete required evidence | Show exact retry/repair command; no full-closeout success |

`retry` processes a bounded snapshot of pending operations once, in stable ID order; no sleep/retry loop.
It may continue independent operations, but its aggregate exit reflects pending/conflict/invalid rows
(precedence 2 > 3 > 4 > 0). A retry never changes original expectations to make a stale operation pass.

After local closure, call the existing event outbox preparation/delivery path and the existing configured
close-only Jira sync. Record their independent outcomes in the receipt. Delivery failure cannot cause a second
close event on retry; Jira failure remains advisory and does not undo a valid closure. Existing outbox cleanup
gates remain in force. A PR-only handoff may reap a clean/pushed idle worktree only after the closure operation
and evidence are durably prepared, and only where existing workflow cleanup rules already permit it.

### Component Diagram

```text
index / task / spec links + explicit assertion + checked evidence
                         |
                         v
                  plan -> durable prepare ----> status / retry on host
                         |                              |
                         +--> integration proof <-------+
                                      |
                                      v
claim binding -> activity audit -> guarded ledger transaction -> existing event outbox
                      |                        |
                      +-> explicit release     +-> close receipt / advisory Jira sync
```

### Integration Points

| Existing component | Use |
|---|---|
| `collect_links`, `close_resolved_issues`, `main` | Complete collection and compatibility planner; dispatch the new actions |
| `LedgerService.from_root`, configuration shared-root resolver | Resolve the one ledger storage root; never fork a worktree ledger |
| `LedgerIndex` transaction and reducer | Add compare-and-swap transitions and replayable operation identity |
| `LedgerOutbox` and `LedgerIntegrator` | Keep event publication separate; extend guarded-event conflict detection |
| `ExecutionEvidenceStore`, `EvidenceRef`, validation verdict parser | Reuse content hashes and validation vocabulary |
| `write_brief_index` | Preserve explicit task `discovered_from` and `issue_resolutions` inputs |
| Feature launcher session conventions | Read naming/identity only; existing empty-list probe is not a recovery authority |
| `sdd-done`, `sdd-fix`, `sdd-brief`, worker twins/assets | Record assertions/bindings and invoke prepare/confirm/retry consistently |

### Data Models and New Public Interfaces

All new structured models are Pydantic v2, `extra='forbid'`. IDs, full Git SHAs, relative paths, enums and UTC
timestamps are validated at entry. Explicit aliases are unnecessary. New types are scoped to this feature:

```python
# NEW: parrot.knowledge.wiki.ledger.resolution_models
class IssueExpectation(BaseModel):
    status: Literal["open", "claimed"]
    lifecycle_event_id: str
    claimed_by: str | None

class IssueResolution(BaseModel):
    issue_id: str
    outcome: Literal["resolved", "partial", "deferred"]
    reason: str
    task_ids: list[str]
    commit_shas: list[str]
    resolution_files: list[str]

class ClosureValidation(BaseModel):
    head_sha: str
    checked_files: dict[str, str | None]
    verdict: dict[str, object] | None
    documentation_only: bool
    artifacts: list[EvidenceRef]
    review: EvidenceRef

class ClosureIntent(BaseModel):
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

class ClosureReceipt(BaseModel):
    operation_id: str
    phase: Literal["prepared", "pending_merge", "confirmed", "applied", "pending_delivery", "complete", "blocked", "superseded"]
    issue_results: dict[str, str]
    event_ids: dict[str, str]
    pr_number: int | None
    integration_sha: str | None
    observed_base_sha: str | None
    error_code: str | None
    detail: str

class ClaimBinding(BaseModel):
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

class GuardedMutationResult(BaseModel):
    outcome: Literal["applied", "already_applied", "already_terminal", "conflict", "unknown_revision"]
    event_id: str | None
    detail: str

class ResolutionCandidate(BaseModel):
    issue_id: str
    sources: list[str]
    task_ids: list[str]
    resolution: IssueResolution | None
    eligible: bool
    reason_codes: list[str]

class ResolutionPlan(BaseModel):
    repository: str
    feature_key: str
    base_sha: str
    head_sha: str
    candidates: list[ResolutionCandidate]
    valid: bool

class ClaimAudit(BaseModel):
    issue_id: str
    expectation: IssueExpectation | None
    binding: ClaimBinding | None
    state: Literal["active", "inactive", "unknown", "handoff_pending", "closure_pending"]
    observed_at: datetime
    observations: dict[str, str]
    release_eligible: bool
```

The plan and audit models do not duplicate ledger issue bodies, credentials or full process command lines.
`ClosureValidation.checked_files` values are blob IDs or null for absence; the intent's `file_manifest` adds
Git file modes. `ClosureValidation.artifacts` includes the hashed normalized verdict, bound to the same HEAD;
its declared verdict must equal the referenced content, not an independently supplied pass/fail assertion.
Manifest storage records excluded candidates too: partial/deferred/missing evidence is visible in the plan,
but is never scheduled as a pending close. Receipt `complete` means all scheduled closures and their event
delivery are settled; it does not mark excluded candidates resolved. Full workflow completion still accounts
for each excluded owned claim by an explicit release, an active handoff, or a reported unresolved blocker.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1 Association and assertions | R7 | `collect_links`, close planner; verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131`; no complete collector/assertion schema exists (Does NOT Exist N1, query: `rg -g '*.py' -e ResolutionPlan -e IssueResolution -e issue_resolutions packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) | G1–G2, AC1–AC4 | Models, collector and evidence validation | 250 |
| M2 Durable intents | R7 | Outbox atomic writer at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py:163`; evidence store at `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/evidence.py:173`; no intention journal (Does NOT Exist N2, query: `rg -g '*.py' -e ClosureIntent -e ClosureStore packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) | G3, AC5–AC7 | Bounded manifest/receipt/binding store | 190 |
| M3 Guarded ledger transitions | R7 | Transactional close/unclaim at `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:593`; no lifecycle expectation API (Does NOT Exist N3, query: `rg -g '*.py' -e lifecycle_event_id -e apply_guarded_resolution -e IssueExpectation packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) | G4, AC8–AC11 | Optional event metadata, guarded apply and replay checks | 180 |
| M4 Confirmation and coordinator | R7 | Existing CLI at `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:349`; Git/gh pattern at `packages/ai-parrot/src/parrot/sdd/scripts/worktree_sync.py:438`; no closure merge-proof/retry coordinator (Does NOT Exist N4, query: `rg -g '*.py' -e confirm_closure -e retry_closures packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) | G2–G3, G6, AC12–AC17 | Merge proof, action dispatch, retry/report | 260 |
| M5 Claim recovery | R7 | Session naming at `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:765`; no tri-state ownership audit (Does NOT Exist N5, query: `rg -g '*.py' -e ClaimBinding -e audit_claims -e release_claim packages/ai-parrot/src/parrot/{sdd,knowledge/wiki/ledger}`) | G4–G5, AC18–AC21 | Binding/probe/audit/release policy | 160 |
| M6 Workflow integration | R2 | Existing fix/done/brief/worker workflows; verified: `.claude/commands/sdd-done.md:6` and §6 edit sites | G6, AC22–AC24 | Call sites, packaged twins, documentation | 100 |

Totals: 6 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 5 · deferred 2 · est. new LOC 1140

Models and parser branches are counted as new code even where existing
primitives are reused. No new framework, hook event or service is required. Estimates exclude regression tests.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not |
|---|---|---|---|
| M1 | yes | Sources, explicit assertions, fail-closed eligibility and model schema above | — |
| M2 | yes | Shared path, canonical ID, fsync/lock/limits, evidence snapshots and retained refs | — |
| M3 | yes | Lifecycle compare-and-swap, replay parity and legacy handling | — |
| M4 | yes | Proof routes, fixed revisions, action grammar and exit precedence | — |
| M5 | yes | Matching host/boot/process/pane identity, unknown blocks, explicit reviewed-orphan override | — |
| M6 | no | Shared commands and twin parity | TASK-6474 requires the host for protected Claude files. |

### Module 1: Association, assertions and validation

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py`,
  `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py`,
  `tests/sdd_scripts/test_close_resolved_issues.py`,
  `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py`
- **Depends on:** existing validation/evidence vocabulary. M2/M3 are not needed for pure planning.
- **Interface Skeleton** (new models above; existing collector anchor verified in §6):

```python
def collect_resolution_plan(worktree: Path, index: dict[str, object], *, base_sha: str, head_sha: str) -> ResolutionPlan:
    """Account for every explicit issue; reject malformed IDs/paths and never infer resolution."""

def record_resolution(worktree: Path, index_path: Path, resolution: IssueResolution, *, expected_index_hash: str) -> None:
    """Update only explicit assertions, rejecting concurrent edits and unverified implementing commits."""

def validate_closure_evidence(worktree: Path, plan: ResolutionPlan, validation: ClosureValidation) -> ResolutionPlan:
    """Verify report/artifact hashes and checked revisions; retain every ineligible row with its cause."""
```

Keep `collect_links(worktree, index)` as a compatibility projection of association-to-task sets, including empty
sets for index-only IDs. Brief index writing preserves supplied `discovered_from` and `issue_resolutions` instead
of dropping them. No task verification is manufactured. M1 moves and updates the legacy close-helper test suite
into `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py`; retain the import-shim checks in that suite.

### Module 2: Durable operation store

- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py`,
  `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py`
- **Depends on:** M1 models; existing shared-root resolver, evidence storage and atomic file primitive.
- **Interface Skeleton:**

```python
class ClosureStore:
    """Own pending closure and claim-binding records outside worktrees; no directory creation in __init__."""
    def __init__(self, ledger_dir: Path) -> None:
        """Bind one resolved local ledger directory; reject storage escape before writes."""
    async def prepare(self, intent: ClosureIntent, *, repo_root: Path) -> ClosureIntent:
        """Snapshot verified evidence, pin objects and durably publish; identical input is idempotent."""
    async def load(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:
        """Validate schemas, bounds, hashes and repository identity; never repair corruption silently."""
    async def pending(self) -> list[str]:
        """Read a bounded stable snapshot of nonterminal operation IDs without creating storage."""
    async def save_receipt(self, receipt: ClosureReceipt, *, expected_hash: str | None) -> None:
        """CAS a receipt under a nonblocking file lock and fsync; conflicts never overwrite progress."""
    async def bind_claim(self, binding: ClaimBinding, *, expected_binding_hash: str | None) -> None:
        """Persist a binding/handoff only against its exact current lifecycle expectation."""
    async def bindings(self) -> list[ClaimBinding]:
        """Read validated bindings without inventing owners for legacy claims."""
```

Use `ExecutionEvidenceStore.put_artifact` for normalized Pydantic evidence snapshots with a deterministic UUID5
execution key derived from the operation ID; reuse its content hash/size checks. Raw reports are normalized into
validated snapshots before persistence. `ClosureStore` adds only operation discoverability, mutable receipts,
claim bindings and Git pin orchestration; it does not duplicate the evidence store or event outbox.

### Module 3: Revision-guarded transitions

- **Path**: `packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`,
  `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- **Depends on:** M1 `IssueExpectation` and `GuardedMutationResult`.
- **Interface Skeleton** (new methods on verified existing classes):

```python
class LedgerIndex:
    async def issue_expectation(self, issue_id: str) -> IssueExpectation:
        """Strictly sync and return the effective lifecycle revision; unavailable history is an error."""
    async def apply_guarded_resolution(
        self, issue_id: str, *, expected: IssueExpectation, operation_id: str,
        action: Literal["close", "unclaim"], actor: str, reason: str, resolved_by: str | None = None,
    ) -> GuardedMutationResult:
        """Compare/apply atomically; identical retries append nothing; stale ownership never uses force."""

class LedgerService:
    async def issue_expectation(self, issue_id: str) -> IssueExpectation:
        """Delegate to strict ledger expectation reading, never best-effort stale reads."""
    async def apply_guarded_resolution(
        self, issue_id: str, *, expected: IssueExpectation, operation_id: str,
        action: Literal["close", "unclaim"], actor: str, reason: str, resolved_by: str | None = None,
    ) -> GuardedMutationResult:
        """Delegate one checked transition and expose its exact durable event identity."""
```

Reuse existing `ledger_transaction`, `_append_durably` and reducer ordering. The optional payload fields and
materialized lifecycle/operation IDs require no SQLite table migration. A guarded close of a superseded issue
must never reopen/overwrite it. Update both live and delivery replay, including guarded events hidden by the
current terminal-event redundancy filter. Retain lifecycle and operation IDs in compacted rows. Legacy unguarded payloads continue their existing semantics.

### Module 4: Integration proof, coordinator and CLI

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`,
  `packages/ai-parrot/tests/sdd/test_issue_closure.py`,
  `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`,
  `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`
- **Depends on:** M1 planning, M2 store and M3 guarded mutation.
- **Interface Skeleton:**

```python
async def prepare_closure(*, worktree: Path, index_path: Path, base: str, validation: ClosureValidation) -> ClosureReceipt:
    """Host-only: freeze checked inputs; return prepared only after evidence and refs survive cleanup."""

async def confirm_closure(*, repo_root: Path, operation_id: str, pr_number: int | None = None) -> ClosureReceipt:
    """Prove integration, perform guarded transitions, record receipts and preserve delivery failures."""

async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:
    """One bounded pass; reuse exact inputs and recover a crash after a durable event before its receipt."""

def main(argv: list[str] | None = None) -> int:
    """Existing close_resolved_issues CLI: validated actions, one JSON report and documented exit codes."""
```

Integration proof is private to the coordinator; no generic GitHub abstraction is added. Every subprocess has
a timeout; fetch/gh errors map to pending without shell interpolation. Ancestry and blob checks use the shared
repository, not the removed worktree. Preserve independent outbox/Jira outcomes so retry does not repeat local
closure. No automatic merge, push-protection override or remote mutation is introduced by proof collection.

### Module 5: Binding, activity audit and explicit recovery

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py`,
  `packages/ai-parrot/tests/sdd/test_issue_claims.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Depends on:** M1 models, M2 binding store, M3 expectation/mutation, M4 pending-closure classification.
- **Interface Skeleton:**

```python
async def bind_claim(*, repo_root: Path, binding: ClaimBinding) -> ClaimBinding:
    """Verify the current claim and observed process identity before recording a binding or handoff."""

async def audit_claims(*, repo_root: Path) -> list[ClaimAudit]:
    """Read-only host probes; distinguish inaccessible/foreign/legacy ownership from verified inactivity."""

async def release_claim(
    *, repo_root: Path, issue_id: str, expected_revision: str, reason: str, reviewed_orphan: bool = False,
    owner_binding: ClaimBinding | None = None,
) -> GuardedMutationResult:
    """Prioritize closure and guard recovery or verified voluntary withdrawal by revision."""
```

Linux process identity uses host/boot/PID/starttime with bounded `/proc` reads; unavailable equivalents on other
hosts return unknown. tmux is probed directly through argument-array subprocesses with a five-second timeout.
Do not modify the launcher's capacity semantics as part of this feature. No process is killed by these APIs.

### Module 6: Workflow and packaged-host parity

- **Path**: done/fix/brief workflow twins, Claude/Codex worker instructions and their packaged assets; three
  existing wiki pages listed in §10. Exact paths/anchors are listed in §6.
- **Depends on:** M1–M5 public commands. Existing test helpers validate installed-command scenarios.
- **Interface Skeleton:** workflow call sites only — invoke the action grammar in §2, with no independent
  reimplementation of eligibility, merge checks, liveness or retry rules.

`sdd-fix`/`sdd-brief` bind a session-specific actor after claim, preserve the binding at handoff and record a
resolution assertion for every owned issue; partial/deferred assertions are retained. The inline fast lane
uses the same prepare/confirm path rather than closing when a PR is merely opened. Workers record follow-up
assertions and report pending host actions; they never confirm merges or deliver ledger events from a sandbox.
`sdd-done` calls plan/prepare after gates, confirms only after observed integration and runs one retry pass on
host entry for already-pending operations. A nonexistent original worktree is not a blocker to this retry.
Remove automatic `close --force` and pre-push closure snippets in every host copy. Preserve review, required
E2E, hotfix-base, Jira advisory and event-outbox authorization/cleanup policies.

Four existing document-contract tests assert the text this module replaces (§6). M6 updates those assertions to the new
contract in the same task; it never deletes a test or weakens an unrelated assertion. The current workflows also carry
two later additions that must survive: the FEAT-1093 acceptance steps of `/sdd-done` and the FEAT-1092 plan lane
(`/sdd-brief --plan`), which claims, records assertions and closes under the same rules as a brief.

## 4. Test Specification

### Unit Tests

| Test behavior | Module | Required assertions |
|---|---|---|
| Index-only and all legacy association sources | M1 | Exact union, source provenance, empty attribution retained; body-only text ignored |
| Malformed IDs/escaping paths/duplicate assertions | M1 | Structured errors without silent omission or writes |
| Follow-up cause fixed outside `about` | M1 | Explicit file/commit evidence accepted; unrelated overlap rejected |
| Partial, forced, missing tasks and missing/empty validation | M1 | Ineligible with reason; no vacuous all-tasks success |
| Inline index | M1 | Only a confined inline run with explicit commit evidence may have zero tasks |
| Final metadata-only commit and changed implementation blob | M1 | First accepted, second invalidates evidence |
| Durable publication crash boundaries | M2 | No acknowledged partial manifest; evidence/refs remain recoverable |
| Concurrent prepare/receipt and corrupt/hash/symlink inputs | M2 | Idempotence or explicit conflict, never overwritten evidence |
| Bounds and unsupported locks/read-only storage | M2 | Fail explicitly; no competing local store or success receipt |
| Reclaim by same or different actor | M3 | Stale lifecycle revision rejected under transaction |
| Crash after append, terminal replay and retry | M3 | One effective event; original closure evidence preserved |
| Legacy state/event replay and guarded delivery conflict | M3 | Backward-compatible reads; strict revision reconstruction; live/delivery parity |
| Ancestry, merge, squash, rebase and changed PR head | M4 | Exact repo/base/head/blob proof; ambiguous cases remain blocked |
| Deferred signing | M4 | Reject pre-signing evidence even for identical trees and verify the final signed HEAD |
| API/fetch timeout, already-merged empty diff and deleted worktree | M4 | Durable pending or successful proof from pinned objects, never moving-base diff |
| Local close succeeds but receipt/delivery/Jira fails | M4 | Retry cannot duplicate close; each downstream state remains visible |
| CLI default, dry-run, JSON and aggregate exits | M4 | Default preview; no dry-run writes; documented 0/2/3/4 outcomes |
| PID reuse, reboot, foreign host, denied tmux and missing binding | M5 | Active/unknown/inactive remain distinct; no false release |
| Voluntary cancellation | M5 | Only the verified running supervisor can withdraw before handoff, with no pending closure |
| Launch failure/handoff, pending closure and explicit orphan override | M5 | Preserve ownership, prefer closure, operator override cannot bypass active owner |

### Integration Tests

Use temporary repositories, bare remotes, real local ledger transactions and fake bounded gh/process probes.
No production ledger, real Jira, live provider, network request or actual worker termination in tests.

- Feature and brief both prepare before merge, remain claimed while PR is open, close exactly once after merge.
- Run inline without a pre-existing index, then retry after removing it. An empty ordinary feature stays ineligible.
- Exercise a signing rewrite, refusal, refreshed assertions and post-prepare HEAD drift in a temporary repository.
- Cancel an inline plan from the verified owner. Reject a copied binding, a new claim and a concurrent handoff.
- Remove the feature worktree and branch, run Git GC, retry from primary; pins/evidence still prove the closure.
- Two host processes race one operation and a claim reassignment; only the valid lifecycle transition applies.
- Publish guarded close/unclaim through the existing outbox; conflicting remote lifecycle blocks delivery.
- Reproduce FEAT-1005 index-only follow-ups and FEAT-1004 wrapper-versus-cache paths with synthetic IDs.
- Reproduce the partial timing fix: it never closes and can be explicitly released after verified inactivity.
- Install packaged workflows in the wheel-only foreign repository fixture; every documented action is supported.

### Validation Contract

runners:
- kind: pytest
  tiers: [merge, feature]
  tests:
    - packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
    - packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py
    - packages/ai-parrot/tests/sdd/test_issue_closure.py
    - packages/ai-parrot/tests/sdd/test_issue_claims.py
    - packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
    - packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py
    - packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py
    - packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py
    - packages/ai-parrot/tests/sdd/test_scripts_closeout_helpers.py
    - packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
    - tests/sdd_scripts/test_sdd_done_brief_contract.py
    - tests/sdd_scripts/test_sdd_brief_command_contract.py
    - tests/sdd/test_ledger_workflow_twins.py
    - packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
    - packages/ai-parrot/tests/sdd/test_acceptance_workflow.py
    - tests/sdd/test_sdd_fix_docs.py
    - tests/sdd/test_codex_sdd_sync.py
    - tests/sdd_scripts/test_sdd_brief_twin_contract.py
    - tests/sdd_scripts/test_sdd_worker_brief_contract.py
    - tests/sdd_scripts/test_e2e_closeout_contract.py
    - tests/sdd_scripts/test_check_asset_sync.py
    - packages/ai-parrot/tests/sdd/test_worktree_signing.py
    - tests/sdd_scripts/test_worktree_push_protection.py
  markers: none

### Validation Scope

New test files are declared in §6; the first is the moved/updated legacy suite. The full contract runs at
merge/feature tiers. Task decomposition must give each task explicit validation commands selecting its owned
tests; the wheel-only suite belongs to workflow integration. Deterministic temporary-repo integration tests cover this feature without
adding a separate `parrot-e2e` plan or requiring external services.

### Test Data / Fixtures

Synthetic `issue:aaaaaaaaaaaa` IDs, fixed actor names and frozen timestamps; full commits created by temporary
Git fixtures; injected crash points at evidence publication, receipt update, ledger append and delivery.
Fixtures for merged/open/unmerged PR JSON must include repository/base/head/merge identities. No production
issue is reopened or closed by the suite. Store test logs under `artifacts/logs/FEAT-1031/`.

## 5. Acceptance Criteria

- [ ] **AC1** All explicit association sources produce exactly one report row per issue with provenance.
- [ ] **AC2** Index-only follow-ups are visible; no empty-task shortcut or feature-wide inference closes them.
- [ ] **AC3** Explicit follow-up commit/file evidence supports fixes outside `about`; accidental overlap does not.
- [ ] **AC4** Partial/deferred/forced/unverified outcomes and missing/stale validation cannot close an issue.
- [ ] **AC5** Identical preparation is idempotent; all acknowledged evidence and pinned objects survive cleanup/GC.
- [ ] **AC6** Corruption, escaped paths, unsupported schemas, storage limits and lock failure fail closed.
- [ ] **AC7** A crash at any durability boundary is resumable with visible pending state and no false success.
- [ ] **AC8** Closing/releasing checks the exact effective lifecycle revision inside the ledger write transaction.
- [ ] **AC9** Reassignment and same-actor ABA reclaim block stale operations; unrelated Jira links do not.
- [ ] **AC10** Replay/retry preserves terminal evidence and emits at most one effective transition per operation/issue.
- [ ] **AC11** Legacy events/materialized rows remain readable; guarded delivery rejects stale remote expectations.
- [ ] **AC12** No feature, brief or inline fast-lane issue closes merely because tasks finished or a PR opened.
- [ ] **AC13** Merge/squash/rebase proof checks intended repository/base/head and implementation file manifest.
- [ ] **AC14** Changed PR head, conflict-edited files, missing objects and network failure remain pending/blocked.
- [ ] **AC15** Confirmation after merge and worktree deletion uses pinned immutable evidence, never moving-base diff.
- [ ] **AC16** Retry after local close/receipt/delivery failures creates no duplicate close and keeps publication state visible.
- [ ] **AC17** CLI JSON, exit codes, dry-run and default-preview migration are implemented and documented.
- [ ] **AC18** New claims have revision-bound execution bindings; failed launches and unbound legacy claims are visible.
- [ ] **AC19** Unknown host/process/tmux activity never implies inactivity. A matching active owner blocks recovery, including reviewed-orphan requests.
- [ ] **AC20** Every release requires an issue, reason and exact revision. Only a verified running owner may voluntarily withdraw before delegation.
- [ ] **AC21** Pending closure is retried before a claim becomes available for duplicate work.
- [ ] **AC22** All workflow twins and packaged assets use the same contracts; automatic force/pre-push closes are removed.
- [ ] **AC23** Existing review/E2E/hotfix/outbox gates remain intact; Jira failure stays advisory after valid closure.
- [ ] **AC24** Regression and temporary-repo acceptance tests pass, declared wiki pages are updated, and no new dependency
  or public symbol/file beyond this contract is introduced without a spec revision.

## 6. Codebase Contract

### Verified Imports and Existing Signatures

Core source prefix below is `packages/ai-parrot/src/parrot/`. These are existing symbols, not proposed APIs:

```python
from parrot.knowledge.wiki.ledger.service import LedgerService  # verified: service.py:195
from parrot.knowledge.wiki.ledger.index import LedgerIndex  # verified: index.py:139
from parrot.knowledge.wiki.ledger.events import LedgerEvent  # verified: events.py:118
from parrot.knowledge.wiki.ledger.outbox import _atomic_write_bytes  # verified: outbox.py:163
from parrot.knowledge.wiki.project import find_shared_root, load_effective_config  # project.py:1602,1294
from parrot.flows.dev_loop.sdd_coder.evidence import ExecutionEvidenceStore  # evidence.py:173
from parrot.flows.dev_loop.sdd_coder.optimization_models import EvidenceRef  # optimization_models.py:124
from parrot.flows.dev_loop.test_scope.verdict import verdict_from_json  # verdict.py:236
```

The private atomic writer is reused internally within the ledger package; do not extract a general filesystem
framework. `LedgerService.from_root(root: Path | None = None)` resolves shared configuration and creates storage
(`service.py:213`), so read-only actions instead resolve configuration paths without constructing it.
`LedgerIndex.close_issue(self, issue_id, actor, reason, resolved_by=None, force=False) -> bool` and
`unclaim_issue(self, issue_id, actor, reason, force=False) -> bool` currently provide owner checks, not revision
CAS (`index.py:593,640`). `LedgerIndex._sync_locked` and `_append_durably` are the transaction seams
(`index.py:380,512`). `_apply_issue_claimed` only stores `claimed_by` today (`index.py:246`).

`ExecutionEvidenceStore(root: Path).put_artifact(execution_id: str, payload: BaseModel) -> EvidenceRef` is async
(`evidence.py:189`); `read_artifact(execution_id, artifact_id, offset=0, limit=8192)` is bounded (`:196`).
`verdict_from_json(payload: Mapping[str, object]) -> ValidationVerdict` restores existing runner verdicts.
`TaskCompletionEvidence`/`finalize_task._verify_evidence_refs` alone do NOT prove passing validation: the latter
explicitly validates raw references without inspecting whether they passed (`sdd/scripts/finalize_task.py:264`).
This feature must not mistake those hashes for a green result.

Existing `HookContext.merge_sha` is only a context field; hook events are `pre_pr/post_pr/on_failure`, with no
automatic `post_merge` dispatcher (`sdd/scripts/closeout_hooks_config.py:16,83`). Optional hooks cannot own
this feature's mandatory persistence/confirmation. No modification to the hook framework is needed.

### Does NOT Exist (Anti-Hallucination)

Verified searches at the base below:

- N1. A complete resolution collector/assertion schema: `rg -n 'ResolutionPlan|IssueResolution|issue_resolutions'
  packages/ai-parrot/src/parrot/sdd packages/ai-parrot/src/parrot/knowledge/wiki/ledger` found no implementation.
- N2. `ClosureIntent`/`ClosureStore`: `rg -n 'ClosureIntent|ClosureStore|close.*intent'` in the same roots is empty.
  The existing event outbox cannot represent a close that has not been written to the ledger.
- N3. Lifecycle CAS: `rg -n 'lifecycle_event_id|apply_guarded_resolution|IssueExpectation'` in those roots is empty.
  The global replay cursor is not an issue revision.
- N4. `confirm_closure`/`retry_closures`: the same symbol search is empty. `post_pr` is not proof of merge.
- N5. `ClaimBinding`/`audit_claims`/`release_claim`: the same symbol search is empty. Existing live-worker listing
  intentionally treats probe failures as an empty list and cannot authorize stale-claim recovery.

### Edit Sites (Blueprint Anchors)

Verified at `adab4527eb746ffc4eca9d1e5302fbd7941a8245` on 2026-12-30. Each source anchor matches one complete line.
The host signing step calls `resign_deferred_commits` at `sdd/scripts/worktree_push_protection.py:157`.
Its HEAD rewrite is in `sdd/scripts/worktree_signing.py:225`. Both files remain read-only dependencies.

The four `.claude/` paths below are host-protected (`parrot.flows.dev_loop.protected_paths`): a host session applies
those edits on the feature branch, and no task may declare them as coder write targets.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `def collect_links(worktree: Path, index: dict) -> dict[str, set[str]]:` | `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:131` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py` | MODIFY | `def write_brief_index(` | `packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py:274` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` | MODIFY | `class IssueClosedPayload(BaseModel):` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:70` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py` | MODIFY | `class LedgerIndex:` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py:139` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py` | MODIFY | `class LedgerService:` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py:195` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | `def find_transition_conflicts(` | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:101` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:448` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` | `.claude/commands/sdd-done.md:6` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:6` | 1 |
| `.claude/commands/sdd-fix.md` | MODIFY | `# /sdd-fix — Ledger-Driven Fix Lane` | `.claude/commands/sdd-fix.md:1` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | `# /sdd-fix — Ledger-Driven Fix Lane` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:1` | 1 |
| `.claude/commands/sdd-brief.md` | MODIFY | `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` | `.claude/commands/sdd-brief.md:1` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md:1` | 1 |
| `.agent/workflows/sdd-done.md` | MODIFY | `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` | `.agent/workflows/sdd-done.md:5` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | `# /sdd-done — Verify, Check Blockers, Snapshot, Push, and Cleanup a Feature` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:5` | 1 |
| `.agent/workflows/sdd-fix.md` | MODIFY | `# /sdd-fix — Ledger-Driven Fix Lane` | `.agent/workflows/sdd-fix.md:5` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | `# /sdd-fix — Ledger-Driven Fix Lane` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:5` | 1 |
| `.agent/workflows/sdd-brief.md` | MODIFY | `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` | `.agent/workflows/sdd-brief.md:5` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | `# /sdd-brief — Research-First Brief for a Hotfix or Single-Issue Fix` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md:5` | 1 |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | `# SDD Done` | `.agents/skills/sdd-done/SKILL.md:6` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | `# SDD Done` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:6` | 1 |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | `# SDD Fix` | `.agents/skills/sdd-fix/SKILL.md:6` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | `# SDD Fix` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:6` | 1 |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | `# SDD Brief` | `.agents/skills/sdd-brief/SKILL.md:6` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | `# SDD Brief` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md:6` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `.claude/agents/sdd-worker.md:790` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `## Completion` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:790` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `## Deterministic task inspection and closure (FEAT-584)` | `.codex/agents/sdd-worker.toml:208` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `## Deterministic task inspection and closure (FEAT-584)` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:208` | 1 |
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | `# Ledger outbox (FEAT-758)` | `wiki/sdd-tooling/sdd/ledger-outbox.md:5` | 1 |
| `wiki/sdd-tooling/sdd/ledger-fix-groups.md` | MODIFY | `# Ledger issue and fix-group identifiers (FEAT-934)` | `wiki/sdd-tooling/sdd/ledger-fix-groups.md:6` | 1 |
| `wiki/sdd-tooling/sdd/delegated-fix-lane.md` | MODIFY | `# Delegated fix lane (FEAT-965)` | `wiki/sdd-tooling/sdd/delegated-fix-lane.md:6` | 1 |
| `tests/sdd_scripts/test_sdd_done_brief_contract.py` | MODIFY | `def test_fix_group_brief_closes_with_claim_actor() -> None:` | `tests/sdd_scripts/test_sdd_done_brief_contract.py:74` | 1 |
| `tests/sdd_scripts/test_sdd_brief_command_contract.py` | MODIFY | `def test_hand_off_launches_worker_by_default() -> None:` | `tests/sdd_scripts/test_sdd_brief_command_contract.py:48` | 1 |
| `tests/sdd/test_ledger_workflow_twins.py` | MODIFY | `class TestFixTwins:` | `tests/sdd/test_ledger_workflow_twins.py:219` | 1 |
| `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py` | MODIFY | `LIFECYCLE_RULES = (` | `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:40` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/resolution_models.py` | CREATE | `` | — | — |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | CREATE | `` | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | CREATE | `` | — | — |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/sdd/test_issue_claims.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | CREATE | `` | — | — |
| `packages/ai-parrot/tests/knowledge/wiki/test_guarded_issue_resolution.py` | CREATE | `` | — | — |
| `tests/sdd_scripts/test_close_resolved_issues.py` | MOVE + UPDATE | `def test_closes_only_when_both_keys_hold(worktree: Path) -> None:` | `tests/sdd_scripts/test_close_resolved_issues.py:98` | 1 |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MOVE DESTINATION | `` | — | — |

MOVE + UPDATE transfers the legacy close-helper suite to its owning distribution and updates it for the
preview/confirmation contract; no test coverage is deleted. M4 owns the new workflow parity test. M6 creates
no files and calls the new coordinator through existing workflow documents. Packaged copies retain host-specific
frontmatter/adaptation rules; content parity is semantic where host syntax differs.

## 7. Implementation Notes & Constraints

### Patterns to Follow

- aiohttp/navigator remain the application stack; this host CLI work adds no web service or provider SDK call.
- Pydantic v2 models, typed functions, Google-style docstrings, async I/O and existing logging conventions.
- Bound blocking Git/filesystem/process probes off the event loop; no synchronous driver in async code.
- Reuse ledger transactions, evidence snapshots, event outbox and validation verdicts; preserve separation of
  prepared intentions from completed ledger events and their remote delivery.
- Mutations require the host. Sandboxed workers may write owned index assertions, but must report required
  shared-store actions as host pending when inaccessible; no broadened permissions or shadow ledger.
- The final feature review must exercise negative ownership and merge-proof cases, not only happy-path closure.

### Known Risks / Gotchas

- Older installed workflows would close before merge: deploy CLI default-preview behavior and all twins/assets
  together, with a migration warning and explicit command in the report.
- Guarded-event consumers must be upgraded with their writers: older reducers ignore unknown payload fields.
  Document coordinated host upgrades before enabling automated reconciliation; do not claim guarded semantics
  for an old offline reader. This feature does not introduce distributed leases across mixed-version hosts.
- Legacy indexes and late follow-ups may have no assertion/evidence: report `missing_resolution`, do not infer it
  from the historical reconciliation or automatically close the current backlog.
- A file modified during merge conflict resolution invalidates prepared proof even if the change seems harmless;
  fresh review/preparation is required. This is a conservative boundary, not a reason to compare commit subjects.
- Source feature IDs are provenance, not the fixing execution. Never use them alone to select a live worker.
- Best-effort ledger reads and empty worker listings are unsuitable for mutation authorization.
- Local storage survives worktree cleanup, not disk loss. Pending operations and Git pins have no automatic
  retention/garbage-collection policy in v1; report their count and disk usage in `status`.
- Host observations and mutation cannot atomically lock the OS process table. Revision-bound handoffs and a fresh
  probe immediately before the guarded transition minimize this window; no globally exclusive lease is claimed.

### External Dependencies

No new dependencies. Pydantic is declared in `packages/ai-parrot/pyproject.toml:54`; aiosqlite in `:209` supports
existing ledger transactions. Git and optional gh/tmux are already used by the referenced host workflows.
Use stdlib hashlib/json/uuid/pathlib/os/fcntl/asyncio for the bounded store/probe logic.

## Worktree Strategy

- **Isolation:** one feature worktree for FEAT-1031; implementation tasks get engine-managed task sub-worktrees.
- **Dependencies:** M2 and M3 depend on M1 models and can proceed independently; M4 consumes M1/M2/M3; M5
  consumes their models/state and M4 pending classification; M6 consumes all command contracts.
- **Shared files:** M1/M4/M5 modify `close_resolved_issues.py` dispatch, so those edits require serialized merge
  ownership or one designated integration task; do not manufacture a dependency chain for unrelated stores/tests.
- **Exclusive resources:** no production ledger, active worker sessions or live refs in tests. Temporary-repo
  fixtures isolate transaction and Git races; only the declared integration tests may deliberately share fixtures.
- **Cross-feature dependencies:** none beyond the verified base; reuse merged FEAT-758/584/965 behavior.

## Decisions

```yaml
schema_version: 1
document_id: ledger-issue-closure-reliability
entries:
  - id: closure-after-integration
    statement: Automatic issue closure requires explicit resolution evidence and confirmed integration into the intended base branch.
    relation: requires
    about: [sdd-tooling, knowledge-wiki]
    targets: [file:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py]
    contradicts: []
    supersedes: []
    rationale: Finished tasks and opened PRs do not establish that the fix reached the base branch.
    rejected_alternatives: [Close when a PR is opened, Infer resolution from changed-file overlap]
  - id: revision-guarded-recovery
    statement: Automated close and release operations must compare the observed issue lifecycle revision inside the ledger write transaction.
    relation: requires
    about: [knowledge-wiki, sdd-tooling]
    targets: [file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py]
    contradicts: []
    supersedes: []
    rationale: A stale operation must not overwrite reassignment or a same-actor reclaim.
    rejected_alternatives: [Automatic force close, Timestamp-only ownership checks]
  - id: unknown-activity-preserves-claim
    statement: Unknown execution activity is insufficient evidence for automatic claim release.
    relation: forbids
    about: [sdd-tooling, dev-loop]
    targets: [file:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py]
    contradicts: []
    supersedes: []
    rationale: Restricted process or tmux visibility can look identical to an empty worker pool.
    rejected_alternatives: [Release on age alone, Treat every failed tmux probe as inactivity]
```

## Consequences

<!-- decision-audit: input_digest=sha256:b6462f2b2b46efd8082d1cc20bcbcd6c65ae828f416fefbf95cc93edfba3bb13 evaluation_digest=sha256:686b962d418b8286bb062e04f0a375fe4769515dfc121ab99542fe14d4ad4cd4 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: closeout, concurrency, ledger, reconciliation, recovery
- Targets resolved: 3/3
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
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "closeout",
      "concurrency",
      "ledger",
      "reconciliation",
      "recovery"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:686b962d418b8286bb062e04f0a375fe4769515dfc121ab99542fe14d4ad4cd4",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:b6462f2b2b46efd8082d1cc20bcbcd6c65ae828f416fefbf95cc93edfba3bb13",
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
    "structural_revision": "sha256:495dca2e1f051dc53f47bddd0842411a33616c1381862cbfad75a09c1901ec93",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Scope — user requested a full spec covering linkage, evidence, integration confirmation, durable recovery
  and abandoned claims rather than only the `collect_links` fix.
- [x] Closure timing — accepted design: confirm integration for features, briefs and inline fixes alike.
- [x] Claim expiry — no automatic TTL release; unknown activity requires explicit host review.
- [x] Recovery trigger — bounded host retry at closeout entry or explicit CLI invocation; no scheduler/webhook service.
- [x] Spec status/version — approved for the next release, version unassigned.

No unresolved design blocker is delegated to implementation. Changing the proof policy, ownership guard or
storage contract requires revising this spec before task creation.

## 9. Design Research Cross-Check

Status: skipped (direct conversation scope; no accepted brainstorm/proposal document or completed intake artifact
exists for the optional independent research seat). No independent review is claimed. Codebase contracts and
the necessity ladder were checked in this authoring session.

## 10. Documentation

- **Policy:** required.
- `wiki/sdd-tooling/sdd/ledger-outbox.md` — update: intention store versus event outbox, pending states, durable
  receipts/pins, retry after worktree deletion and independent Jira/publication outcomes.
- `wiki/sdd-tooling/sdd/delegated-fix-lane.md` — update: claim bindings, handoff/launch failure, explicit assertions,
  the inline index, signing order, voluntary cancellation and conservative stale-claim recovery.
- `wiki/sdd-tooling/sdd/ledger-fix-groups.md` — update: association versus source feature, closure status report,
  partial resolution, legacy migration and per-issue reviewed recovery.
- **API modules:** `parrot.knowledge.wiki.ledger.resolution_models`, `parrot.knowledge.wiki.ledger.closure_store`,
  `parrot.sdd.scripts.issue_closure`, `parrot.sdd.scripts.issue_claims`, `parrot.sdd.scripts.close_resolved_issues`.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-15 | Jesus Lara / Codex | Initial draft from the 24-claim reconciliation and accepted full scope |
| 0.2 | 2026-12-30 | Jesus Lara / Claude | Review against current `dev`: criterion IDs in the FEAT-1093 format (statements unchanged), host-applied `.claude/` edits, four document-contract tests added to M6 and the Validation Contract |
| 0.3 | 2026-12-30 | Jesus Lara / Codex | Align the ladder, anchors and validation with dev. Define signed evidence, the inline index and voluntary owner withdrawal. Clarify AC19 and AC20 while retaining all 24 IDs. |
| 0.4 | 2026-12-30 | Jesus Lara / Claude | §2: define the verdict artifact that binds validation to its commit, and define repository identity as the shared Git directory path. §5 unchanged. |
