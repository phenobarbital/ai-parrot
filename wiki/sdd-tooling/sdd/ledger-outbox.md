---
title: "Ledger outbox (FEAT 758)"
summary: Durable closure intentions, event delivery and recovery for ledger issues.
---

# Ledger outbox (FEAT-758)

## Purpose

Closure preparation records an intention and evidence; it does not close an issue. After integration is proved,
guarded ledger events are applied and delivered separately. Jira outcomes are advisory and do not determine ledger
closure. The closure store retains manifests, evidence snapshots, receipts and Git pins so a host can retry even
after the feature worktree is deleted. Pins and evidence consume disk space; v1 has no automatic retention cleanup.

## Public API

- [`IssueResolution`, `ClosureValidation`, `ClosureIntent` and `ClosureReceipt`](ref:parrot.knowledge.wiki.ledger.resolution_models) — assertions, evidence and durable operation state.
- [`ClosureStore`](ref:parrot.knowledge.wiki.ledger.closure_store) — durable intents, snapshots and receipts.
- [`prepare_closure`, `confirm_closure`, `retry_closures` and `supersede_closure`](ref:parrot.sdd.scripts.issue_closure) — host-side coordination.
- [`collect_resolution_plan` and `validate_closure_evidence`](ref:parrot.sdd.scripts.close_resolved_issues) — planning and evidence validation.
- [`audit_claims` and `release_claim`](ref:parrot.sdd.scripts.issue_claims) — conservative claim recovery.

## Configuration & Parameters

Closure data lives under `<ledger-dir>/closure/`, with Git refs under `refs/parrot/ledger-closure/` in the shared
repository. Receipt phases are `prepared`, `pending_merge`, `confirmed`, `applied`, `pending_delivery`, `complete`,
`blocked` and `superseded`. The closure CLI returns JSON and exits 0 for successful actions, 2 for invalid input,
3 for conflicts or blocked operations, and 4 for pending operations. A successful `prepare` can return 0 while the
operation is still prepared. With no `--action`, the legacy invocation is read-only preview, with a warning.
`--dry-run` previews supported mutations. These codes are distinct from the event outbox codes below.
Closure storage bounds each manifest to 2 MiB, each evidence artifact to 8 MiB, total evidence to 64 MiB and
enumeration to 10,000 entries.

## Usage Examples

On the host, finish deferred signing before reviewing and validating the final HEAD. If signing changes HEAD,
refresh validation and re-attest the resolution commits before preparation; old proof is refused even when the tree
is unchanged. After preparation, HEAD drift does not change the pinned operation. Supply real paths and evidence:

```bash
parrot sdd closeout resolve-issues --action plan --worktree "$WORKTREE_PATH" --index "$INDEX" --base "origin/$BASE_BRANCH"
parrot sdd closeout resolve-issues --action record-resolution --worktree "$WORKTREE_PATH" --index "$INDEX" --resolution-file "$RESOLUTION"
parrot sdd closeout resolve-issues --action prepare --worktree "$WORKTREE_PATH" --index "$INDEX" --base "origin/$BASE_BRANCH" --validation-file "$VALIDATION"
parrot sdd closeout resolve-issues --action confirm --root "$MAIN_ROOT" --operation "$OPERATION" --pr "$PR_NUMBER"
parrot sdd closeout resolve-issues --action retry --root "$MAIN_ROOT"
```

An open PR gives `pending_merge` (exit 4); retry after integration. For a reviewed abandoned operation, use
`--action supersede --root "$MAIN_ROOT" --operation "$OPERATION" --reason "abandoned"` (add `--pr` when a PR exists).
Only a `prepared` or `pending_merge` operation can be retired. It fetches the base first and refuses when the head or
PR is merged, the base already holds every checked file, or the remote cannot be read. It cannot detect a squash merge
whose files changed again if no PR number is known, so review that case yourself. No workflow runs it automatically.
Superseding a pending closure can permit a separately guarded claim release.

### Retry rows and exits

`--action retry` makes one bounded pass over every pending closure operation, or over the one named by
`--operation`, and prints one row per operation. A row carries the receipt `phase`. A row for an operation that
cannot be read has `phase: "error"` and the reason in `error`.

| Row `phase` | Meaning | Row exit |
| --- | --- | --- |
| `complete`, `superseded` | Finished or retired; nothing to do. | 0 |
| `prepared`, `pending_merge`, `confirmed`, `applied`, `pending_delivery` | In progress, waiting for the PR, the merge or delivery. Retry after integration. | 4 |
| `blocked` | Refused by a guard. Review it before any retry. | 3 |
| `error` from a failed retry | Decided by the error text. `conflict`, `stale`, `ambiguous`, `contradictory` or `already_terminal` gives 3. `busy`, `locked`, `pending`, `transient`, `network`, `lock`, `retry`, `incomplete`, `timed out`, `temporarily unavailable` or a timeout gives 4. Any other error gives 2. | 2, 3 or 4 |
| `error` for an unreadable record | The operation record is corrupt. The row also has `error_code: "unreadable_record"`, and a record whose file name holds no operation ID is listed under its path, for example `operations/<file>`. Retry never reads it; see Unreadable records. | 3 |

The command exit code is aggregated from the rows. It is 3 when any row is 3. Otherwise it is 4 when any row is 4.
Otherwise it is 2 when any row is 2, and in every other case, including no rows, it is 0. An invalid row
next to complete rows therefore exits 2; read each row's `error`. The `status` field follows the exit code:
`complete`, `invalid`, `conflict` or `pending`. `--dry-run` reports `would-retry` and exits 0 without changing anything.

### Unreadable records

A closure record that cannot be parsed or validated is isolated, never repaired. `status`, `audit-claims` and `retry`
list each one under `unreadable`, keyed by its path under `<ledger-dir>/closure/`, for example `operations/<file>`
or `claims/<file>`. Readable records stay available.

The scan reads at most 10,000 claim binding entries in total. Beyond that it stops reading claim bindings and adds
the key `limit:claims` to `unreadable`. That key is not a path and names no record: the bindings it did not read
are not reported as unreadable.

- `status` exits 4 while any record is unreadable.
- `retry` reports an unreadable operation with exit 3 and does not retry it.
- `audit-claims` exits 4. An unreadable operation may own any claim, so every claim carries `closure_storage_error`
  and none is release-eligible. An unreadable claim binding makes only that claim `unknown`, with `binding: unreadable`,
  and it is not release-eligible.

### Quarantine

`--action quarantine` sets one unreadable record aside. It repairs, closes, retries, releases and supersedes nothing.

```bash
parrot sdd closeout resolve-issues --action quarantine --root "$MAIN_ROOT" --entry "$ENTRY" --reason "<reason>" --dry-run
parrot sdd closeout resolve-issues --action quarantine --root "$MAIN_ROOT" --entry "$ENTRY" --reason "<reason>"
```

- `--entry` must be an exact key from `unreadable`. A readable or unknown entry is refused with exit 2. The reason
  follows the release reason rules: nonempty, trimmed, at most 4096 characters.
- The key `limit:claims` is refused with exit 2, also under `--dry-run`: it names no record to move.
- The move runs on the host only. A sandboxed run without `--dry-run` is refused with exit 2.
- The record moves to `<ledger-dir>/closure/quarantine/<UTC timestamp>-<uuid>-<name>/`. The directory keeps the
  original file name and holds a `note.json` with the entry, the reason and the time. Success exits 0 with
  `status: quarantined` and the new `path`. `--dry-run` checks the entry and reports `would-quarantine`.
- Quarantine removes the record from the scan, so `closure_storage_error` can disappear, and a claim that the record
  blocked can become release-eligible. Before any release, read the `note.json` and the moved file, then review the
  claim with `audit-claims`. Quarantining an operation does not supersede it.

## Event delivery

The local journal at `<ledger-dir>/events.jsonl` (resolved by `LedgerService.from_root`) is the source of pending events. `wikitoolkit ledger outbox prepare` seals a finite, complete prefix into `<ledger-dir>/outbox/pending/<uuid>/`; it does not alter a feature checkout. The integrator then uses a temporary checkout of `origin/dev` to merge the sealed events and regenerate the canonical snapshot. Only after remote content verification succeeds does it write `<ledger-dir>/outbox/receipts/<uuid>.json`.

Feature PRs contain code and task artifacts only. Canonical ledger data is delivered independently to `origin/dev`.

The destination branch comes from `sdd/config.json` (FEAT-633): `ledger_branch` when set, otherwise `base_branch`, which defaults to `dev`. This document says `origin/dev` for that default. A batch records its destination when sealed, so changing `ledger_branch` while a batch is pending leaves that batch for its original branch.

## Commands and exit codes

All commands require `--repo-root PATH`; `--ledger-dir PATH` explicitly selects the private local journal. Add `--json` for structured output.

| Command | Purpose |
| --- | --- |
| `wikitoolkit ledger outbox prepare --repo-root PATH [--ledger-dir PATH]` | Seal currently eligible local events. |
| `wikitoolkit ledger outbox status --repo-root PATH [--ledger-dir PATH]` | Show sealed batches, unsealed events, and legacy contamination without delivery. |
| `wikitoolkit ledger outbox integrate --repo-root PATH [--ledger-dir PATH] [--batch-id UUID]` | Deliver pending batches, or retry one named batch. |

| Exit code | Meaning |
| --- | --- |
| 0 | Prepared, delivered, already delivered, or no work remains. |
| 2 | Pending I/O, lock, or retry-exhaustion failure; retain the batch and retry. |
| 3 | Invalid content or semantic conflict requiring review. |
| 4 | Unsupported source/destination or legacy feature-diff contamination. |

`integrate` attempts every pending batch in preparation order. A `conflict` or `unsupported` batch does not stop later batches from being delivered: a batch that depends on one of its events reports its own `missing-predecessor` conflict. A `pending` result (I/O, lock, push) stops the run, since later batches would hit the same failure. With several batches, the exit code is the highest one reported. Text output lists each conflict as `conflict: <event> on <subject> (<reason>)`.

### Redundant closes (FEAT-771)

An `issue.closed` for an issue that is already closed or superseded on `origin/dev` is **set aside**: it is not appended, it is never a conflict, and the rest of its batch is delivered. The close already on `dev` is kept, because closing a closed issue changes no state, and appending a second close would overwrite the recorded resolution. The receipt lists set-aside events under `skipped_event_ids`, and `prepare` / `status` exclude those ids, so a set-aside close is never sealed again. The report shows them as `skipped`. The superseded close stays in the local journal.

The same applies to an `issue.unclaimed` for an issue that is already closed or superseded (on
`origin/dev` or earlier in the batch). It is routine: a session working from a stale local ledger
claims an issue that another session's `/sdd-done` already closed, then releases it. The unclaim is a
no-op, so it is set aside and receipted in `skipped_event_ids` rather than reported as an
`unclaim-terminal` conflict that would block the whole batch. The matching `issue.claimed` is still
delivered: it is not a conflict, and the reducer ignores a claim of a closed issue.

## Recovery and migration

### Migrate installed hooks

Run `parrot claude install` to upgrade the managed `parrot-ledger` block. Seal existing local events with `wikitoolkit ledger outbox prepare --repo-root <worktree>`, then deliver with `wikitoolkit ledger outbox integrate --repo-root <worktree>`. Verify the remote `origin/dev` ledger content before considering migration complete.

### Legacy feature diff

If `outbox status` exits 4 and reports `contaminated_paths`, first back up the branch's ledger files. Import any missing committed events into the local journal with `wikitoolkit ledger import-log --repo-root <worktree>`, then prepare and deliver the local journal. After review, clean up only the two canonical files and commit that scoped cleanup:

```bash
git restore --source "$(git merge-base origin/dev HEAD)" -- sdd/ledger/events.jsonl sdd/ledger/issues.jsonl
git commit -am "chore: remove legacy ledger diff"
```

Never restore the whole `sdd/ledger/` directory: ID allocation and archives are outside this cleanup. Never rewrite already-published history automatically.

### Retry after a crash

Retry the immutable batch with `wikitoolkit ledger outbox integrate --repo-root <worktree> --batch-id <id>`. Remote verification makes a push that succeeded before a crash idempotent and writes its receipt only after the content is confirmed.

### Push guard and the worker sandbox

`integrate` pushes, so it runs only on the host. Inside an SDD worker sandbox it refuses with `sandbox-host-only` (exit 2) before any git work and leaves the batch sealed for the host.

On the host, `--repo-root` may name a feature worktree that a sandboxed worker used. The temporary delivery checkout is created from the primary checkout, so it never inherits that worktree's `remote.origin.pushurl=no_push` guard (FEAT-813, issue:f35f51d21b25). If the guard sits in the shared git config or the primary checkout's `config.worktree`, delivery stops with `push-guarded` (exit 2) before it commits, and the text output prints the command that shows where the push URL is set. Where a push may run at all: `.claude/rules/worktree-management.md` § Where a push may run.

### Source machine unavailable

Undelivered events exist only in that machine's journal and outbox. Recover them from its backup of `<ledger-dir>/events.jsonl` and `<ledger-dir>/outbox/`; a feature PR is not a backup of unshipped ledger data.

## Gotchas

Partial or missing evidence never proves resolution. Unknown activity and stale ownership require review, not a
release. A completed local issue transition may still have pending event delivery; retry the closure and inspect the
event outbox independently. Upgrade all hosts that access the shared ledger together: older readers and writers do
not enforce these guards. There is no distributed lease, scheduler, TTL release, remote-only recovery or v1 pin
cleanup.

## Limits

The outbox does not provide distributed claims; conflicts require review. Rotation is explicit maintenance via `wikitoolkit ledger rotate-log --older-than-days N` and is no longer run by `/sdd-done`. Server policy that blocks a push to `dev` leaves delivery pending; there is no fallback to `main`. Remote-only MCP ledgers are unsupported by this local outbox workflow. Back up `<ledger-dir>/` regularly.

## Related

- [Ledger issue and fix-group identifiers](ledger-fix-groups.md) — assertions and issue association.
- [Delegated fix lane](delegated-fix-lane.md) — claim ownership and recovery.
