---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, docs]
tags: [ledger, closeout, recovery, retry]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/ledger-outbox.md
---

# Feature Specification: Ledger Issue Closure Fixes

**Feature ID**: FEAT-1109
**Date**: 2027-01-01
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: Next release; version unassigned

---

## 1. Motivation & Business Requirements

### Problem Statement

FEAT-1031 and FEAT-1101 (both merged) built prepared ledger closures: `prepare` freezes evidence and ownership,
`confirm` closes the issues after the merge, `retry` finishes what an earlier run left pending. Their reviews left
seven ledger issues in three modules. Each was checked against `origin/dev` at `24c1eed180`:

| Issue | Severity | State on `origin/dev` | Handling here |
|---|---|---|---|
| `issue:db7511edc024` | minor | Present. `ClosureStore._scan` shares one entry budget across claim directories; once it is spent, a healthy directory is reported unreadable and `quarantine` accepts it | Fix (M1) |
| `issue:f7691ad40028` | minor | Present. `_retry_pass` does not catch `sqlite3.Error`, so one database error ends the whole pass | Fix (M2) |
| `issue:82e589f82612` | minor | Present. `--action retry` exits 0 when an invalid-input row sits next to a complete row | Fix (M3) |
| `issue:d84b6078a126` | low | Present. Two operation enumerators, an inlined repository lookup, locale-dependent Git decoding, and a second store scan in the retry action | Fix (M4, M5) |
| `issue:6e61209ffe6d` | major | Fixed by `7760c4a04e`: `prepare` exits 3 and lists `unowned_claims`; `/sdd-done` Step 8.1 reads `issue_results` | Regression test through the CLI (M6) |
| `issue:d992b81fbdd3` | major | Fixed by `d3d6220e4e` and `b7d89def14`: every claimed issue needs a binding for this execution, with or without `claim_actor` | Regression test through `confirm` (M6) |
| `issue:29fe77f92bdf` | minor | Present, and it needs an owner decision | Not covered: see Non-Goals and §8 |

### Goals

- G1. A spent enumeration budget never makes a healthy claim binding movable by `quarantine`.
- G2. One failing operation, whatever the exception, never removes the other rows of a retry pass.
- G3. A caller that reads only the exit code of `--action retry` learns that an operation was rejected.
- G4. The store reads operations through one enumerator, names the repository through one helper and decodes Git
  output the same way on every host; the retry action reads each record once.
- G5. The two ownership fixes already on `dev` are proven end to end, so their issues close with evidence.

### Non-Goals (explicitly out of scope)

- `issue:29fe77f92bdf`: an exit for an operation that stays `confirmed` with `revision_unavailable` for good. Its
  integration is proven and some of its issues may already be closed, so retiring it or freeing its claims is an
  owner decision. Nothing in this feature changes `confirm_closure`, `supersede_closure` or `ClosureStore._supersede`.
- Any edit to `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` (claim binding, release, `launch_pending`).
  A sibling fix group owns that module.
- An ownership check inside `prepare --dry-run`. The dry run stays read-only planning; the real `prepare` is the
  ownership gate (see §8).
- Edits to `.claude/`, `.agent/`, `.agents/` and the packaged `_assets` workflow copies. Worker sandboxes cannot write
  them; the follow-up text is listed in §7.
- Deferred: a limit for each claim directory instead of one shared budget — only needed if a ledger ever holds more
  than 10,000 bindings.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:96cd7632905dace27560f0f3638990c28874dbbba17e02a9195736542b9034c3 evaluation_digest=sha256:d80033047717e65d9c0e25a700c03679baa9cc5a447a1d7de33f386a242f22d6 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Entry limit (M1).** `_entries` raises a `ValueError` subclass when a directory exceeds its limit. In the claim
loop of `_scan` that subclass is caught on its own: the scan records one key, `limit:claims`, and stops reading claim
directories. The directory that hit the limit and the ones after it were not read, so none of them is reported as
unreadable. `limit:claims` is not a path under the closure root. `_quarantine` refuses it before it scans, and the
CLI dry run refuses it too. `status` and `audit-claims` still see a non-empty `unreadable` map and exit 4, so the
condition stays visible and nothing is released. Every other `ValueError` (symlink, invalid directory name) keeps
today's per-directory report.

**Retry pass (M2).** `_retry_pass` adds `sqlite3.Error` to the exceptions it turns into a failure row.
`retry_closures` still raises the first failure, now possibly a `sqlite3.Error`; the CLI already maps that type.

**Retry exit (M3).** The aggregate exit becomes: 3 when any row is 3, otherwise 4 when any row is 4, otherwise 2
when any row is 2, otherwise 0. Only the case "invalid row next to complete rows" changes, from 0 to 2. Rows, row
exits and the `status` words stay as they are.

**Store reuse (M4).** A private `_scan_operations` holds the single walk over `operations/`. `_scan` converts its
failures to text; `_pending` raises the first one (lowest path), which keeps the FEAT-1101 contract that `pending()`
raises on a malformed entry. `_prepare` calls `repository_id`. `_git` passes `encoding="utf-8"` beside the existing
`errors="surrogateescape"`.

**Retry rows (M5).** `retry_report` marks each row of a record the scan could not read with
`error_code: "unreadable_record"`, and also lists unreadable `operations/` entries whose name holds no operation ID,
keyed by their store path. `_retry_action` computes exits from those rows: it no longer scans the store a second
time and no longer imports `_unreadable_operation_id`.

**Regression evidence (M6).** One parametrized test drives `prepare`, a merge, `confirm` and `retry` through the CLI
for an index without `claim_actor` whose claimed issue has no binding, or a binding of another execution.

### Component Diagram
```
close_resolved_issues (_retry_action, quarantine dry run)
          │ rows with error_code
          ▼
issue_closure (_retry_pass, retry_report)
          │ scan()
          ▼
closure_store (_entries → _scan_operations → _scan / _pending, _quarantine, _git)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `ClosureStore.scan` | modifies | Same `ClosureScan` shape; one new possible key in `unreadable` |
| `ClosureStore.pending` | modifies | Same results and same raise-on-malformed contract, one enumerator |
| `retry_report` | modifies | Rows gain an optional `error_code` |
| `issue_claims._unreadable_operations` | unchanged | Filters on `operations/`, so `limit:claims` does not reach it |
| `_status_report`, `audit-claims` | unchanged | Already exit 4 for any `unreadable` key |

### Data Models
```python
CLAIMS_LIMIT_ENTRY = "limit:claims"        # closure_store: key in ClosureScan.unreadable
UNREADABLE_RECORD = "unreadable_record"    # issue_closure: error_code of a retry row
```

### New Public Interfaces

No new command or flag. `--action retry` exits 2 where it exited 0 for an invalid row beside complete rows.
`--action quarantine --entry limit:claims` exits 2.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Entry limit key | R7 | `_entries` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:128`. No key for a spent budget: Does NOT Exist `CLAIMS_LIMIT_ENTRY` (query: `grep -rn "CLAIMS_LIMIT_ENTRY\|_EntryLimitExceeded" packages/`) | G1, AC1, AC2 | 1 constant, 1 exception class, 2 guards | ~15 |
| M2: Retry pass isolation | R6 | `_retry_pass` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:643` | G2, AC3 | 1 import, 1 exception type | ~2 |
| M3: Retry exit | R6 | `_retry_action` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:921` | G3, AC4 | 1 expression | ~1 |
| M4: Store reuse | R7 | `repository_id` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:193`. No shared operation walk: Does NOT Exist `ClosureStore._scan_operations` (query: `grep -rn "_scan_operations" packages/`) | G4, AC7, AC8 | 1 private method extracted from `_scan` | ~10 |
| M5: Retry row marker | R7 | `retry_report` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:680`. No row marker: Does NOT Exist `UNREADABLE_RECORD` (query: `grep -rn "UNREADABLE_RECORD\|_UnreadableRecord\|unreadable_record" packages/`) | G4, AC9 | 1 constant, 1 exception class | ~12 |
| M6: Ownership regression evidence | R6 | `_require_claim_owner` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:194` | G5, AC5, AC6 | none outside tests | 0 |
| M7: Wiki page | R6 | `Retry rows and exits` section — verified: `wiki/sdd-tooling/sdd/ledger-outbox.md:55` | G1, G3, G4, AC10 | text edits in one page | ~10 |

Totals: 7 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 4 · new 3 · deferred 1 · est. new LOC 50

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1–M5 | no | Signatures and code fixed in the task blueprints | Edits inside long existing functions |
| M6 | no | Test body fixed in the task | Appends to a shared test file |
| M7 | no | Passages listed in the task | Prose must match the merged code |

### Module 1: Entry limit key
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: Report a spent claim budget under a key that `quarantine` refuses, with and without `--dry-run`.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies closure_store.py
  CLAIMS_LIMIT_ENTRY = "limit:claims"
  class _EntryLimitExceeded(ValueError):
      """A directory holds more entries than the caller may enumerate."""
  def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:  # verified: closure_store.py:128
      """Unchanged result; raises _EntryLimitExceeded (same message) instead of a bare ValueError."""
  class ClosureStore:
      def _scan(self) -> ClosureScan:  # verified: closure_store.py:518
          """On a spent claim budget: unreadable[CLAIMS_LIMIT_ENTRY], stop reading claims, report no directory."""
      def _quarantine(self, entry: str, reason: str) -> Path:  # verified: closure_store.py:586
          """ValueError for CLAIMS_LIMIT_ENTRY before any scan, lock or write."""
  # modifies close_resolved_issues.py — _dispatch_action, quarantine dry run  # verified: close_resolved_issues.py:1036
  #   CLAIMS_LIMIT_ENTRY is refused as "unknown or readable closure entry" (exit 2)
  ```

### Module 2: Retry pass isolation
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`
- **Responsibility**: A `sqlite3.Error` from one confirmation becomes that operation's failure row.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies issue_closure.py
  async def _retry_pass(*, repo_root: Path, operation_id: str | None = None
                        ) -> tuple[list[ClosureReceipt], list[tuple[str, Exception]]]:  # verified: issue_closure.py:643
      """Also records sqlite3.Error as a failure; signature unchanged."""
  ```

### Module 3: Retry exit
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: Aggregate exit 2 when any row is 2 and no row is 3 or 4.
- **Depends on**: Module 1 (same file)
- **Interface Skeleton**:
  ```python
  # modifies close_resolved_issues.py
  async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:  # verified: close_resolved_issues.py:921
      """Exit 3 > 4 > 2 > 0 over the row exits; status word follows the exit."""
  ```

### Module 4: Store reuse
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py`
- **Responsibility**: One operation enumerator for `_scan` and `_pending`, `repository_id` in `_prepare`, UTF-8 in `_git`.
- **Depends on**: Module 1 (same file)
- **Interface Skeleton**:
  ```python
  # modifies closure_store.py
  def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None,
           timeout: float = 15) -> str:  # verified: closure_store.py:167
      """Decode and encode as UTF-8 with surrogateescape, whatever the locale."""
  class ClosureStore:
      def _scan_operations(self) -> tuple[dict[str, tuple[ClosureIntent, ClosureReceipt]], dict[Path, Exception]]:
          """Walk operations/ once: readable operations by ID, and the exception of every other entry by path."""
      def _pending(self) -> list[str]:  # verified: closure_store.py:615
          """Nonterminal IDs from _scan_operations; raises the failure of the lowest path when any entry failed."""
      def _prepare(self, intent: ClosureIntent, repo_root: Path) -> ClosureIntent:  # verified: closure_store.py:434
          """Unchanged, except that the repository comes from repository_id(repo_root)."""
  ```

### Module 5: Retry row marker
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`,
  `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py`
- **Responsibility**: Unreadable rows carry a marker; the retry action stops scanning and drops the private import.
- **Depends on**: Modules 2 and 3 (same files)
- **Interface Skeleton**:
  ```python
  # modifies issue_closure.py
  UNREADABLE_RECORD = "unreadable_record"
  class _UnreadableRecord(ValueError):
      """A closure record that the store scan could not read."""
  async def retry_report(*, repo_root: Path, operation_id: str | None = None
                         ) -> list[dict[str, object]]:  # verified: issue_closure.py:680
      """Rows as before; an unreadable record's row also has error_code UNREADABLE_RECORD. An unreadable
      operations/ entry whose name holds no operation ID is listed under its store path."""
  # modifies close_resolved_issues.py — _retry_action  # verified: close_resolved_issues.py:921
  #   exit 3 for a row with error_code UNREADABLE_RECORD or phase "blocked"; no scan after retry_report
  ```

### Module 6: Ownership regression evidence
- **Path**: `packages/ai-parrot/tests/sdd/test_issue_closure.py`
- **Responsibility**: Prove through the CLI that a claim this execution cannot show as its own is reported by
  `prepare` (exit 3) and never closed by `confirm` or `retry` after the merge.
- **Depends on**: Module 2 (same test file)

### Module 7: Wiki page
- **Path**: `wiki/sdd-tooling/sdd/ledger-outbox.md`
- **Responsibility**: Describe the new aggregate exit, the row marker and the `limit:claims` key.
- **Depends on**: Modules 1, 3 and 5

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_scan_limit_is_reported_under_a_key_quarantine_refuses` | M1 | Two healthy claim directories, limit 1: one key, nothing movable |
| `test_quarantine_refuses_the_claim_limit_key` | M1 | CLI exit 2 with and without `--dry-run`; `status` exits 4 |
| `test_retry_pass_survives_a_sqlite_error` | M2 | Error row for the failing operation, the other row kept |
| `test_retry_exit_uses_every_row` | M3 | Invalid row beside a complete row exits 2, status `invalid` |
| `test_pending_raises_what_scan_reports` | M4 | `pending()` raises the reason `scan()` reports |
| `test_git_helper_decodes_utf8_and_prepare_uses_repository_id` | M4 | Encoding arguments and the single repository helper |
| `test_retry_report_has_one_row_per_operation` | M5 | Marker on the corrupt row only |
| `test_retry_exit_reads_the_unreadable_marker_not_the_error_text` | M5 | Exit 3 from the marker, no second scan |

### Integration Tests
| Test | Description |
|---|---|
| `test_claim_of_another_execution_is_never_closed` | `prepare` exit 3, merge, `confirm` and `retry` blocked, no `issue.closed` event |

The M2 and M3 rows test a line this feature changes, as their ledger issues ask; the ladder's
`test-for-reused-code` warnings for those two rows are accepted.

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py
- packages/ai-parrot/tests/sdd/test_issue_closure.py
- packages/ai-parrot/tests/sdd/test_close_resolved_issues.py
- packages/ai-parrot/tests/sdd/test_issue_claims.py
- packages/ai-parrot/tests/sdd/test_issue_resolution_plan.py
- packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
markers: none

## 5. Acceptance Criteria

- [ ] **AC1** When the shared claim entry limit is spent, `ClosureStore.scan()` reports the single key `limit:claims` and no claim directory or binding path that it did not read.
- [ ] **AC2** `quarantine` refuses `limit:claims` and a readable claim directory, with and without `--dry-run`, with exit 2 and without moving or creating anything.
- [ ] **AC3** A `sqlite3.Error` raised while one operation is confirmed gives that operation an error row in `retry_report` and leaves every other row in place.
- [ ] **AC4** `--action retry` exits 2 with status `invalid` when any row is an invalid-input error and no row is a conflict or pending; exits 3 and 4 keep their precedence.
- [ ] **AC5** For an index without `claim_actor`, a claimed issue with no binding, or with a binding of another execution, makes `--action prepare` exit 3 and appear in `unowned_claims`.
- [ ] **AC6** After the merge, `confirm` and `retry` of that operation return `blocked` with `no_eligible_issues` and exit 3, append no `issue.closed` event and leave the issue claimed.
- [ ] **AC7** `ClosureStore.pending()` and `scan()` read operations through one enumerator, and `pending()` still raises for a malformed entry, with the reason `scan()` reports.
- [ ] **AC8** `_git` decodes Git output as UTF-8 with `surrogateescape` whatever the locale, and `_prepare` resolves the repository through `repository_id`.
- [ ] **AC9** Rows of unreadable records in `retry_report` carry `error_code` `unreadable_record`, and the retry action derives its exit from the rows without a second store scan or a private import.
- [ ] **AC10** `wiki/sdd-tooling/sdd/ledger-outbox.md` describes the aggregate retry exit, the row marker and the `limit:claims` key, and `parrot sdd techwiki check --spec sdd/specs/scripts-issue-closure-fixes.spec.md --root .` passes.
- [ ] **AC11** No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External Dependencies is added, and `packages/ai-parrot/src/parrot/sdd/scripts/issue_claims.py` is unchanged.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.knowledge.wiki.ledger import closure_store  # verified: packages/ai-parrot/tests/sdd/test_issue_closure.py:14
from parrot.knowledge.wiki.ledger.closure_store import ClosureScan, ClosureStore, _git, commit_id, repository_id, tree_entry  # verified: close_resolved_issues.py:22
from parrot.knowledge.wiki.ledger.resolution_models import ClaimBinding, ClosureIntent, ClosureReceipt  # verified: closure_store.py:25
from parrot.sdd.scripts import close_resolved_issues, issue_claims, issue_closure  # verified: packages/ai-parrot/tests/sdd/test_issue_closure.py:27
from parrot.sdd.scripts.issue_closure import confirm_closure, prepare_closure, retry_closures, retry_report  # verified: packages/ai-parrot/tests/sdd/test_issue_closure.py:29
import sqlite3  # standard library; already imported at close_resolved_issues.py:11, not yet in issue_closure.py
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py
_ENUMERATION_LIMIT = 10_000  # line 35
@dataclass(frozen=True)
class ClosureScan:  # line 57
    operations: dict[str, tuple[ClosureIntent, ClosureReceipt]]
    unreadable: dict[str, str]
def _entries(path: Path, limit: int = _ENUMERATION_LIMIT) -> list[Path]:  # line 128
def _git(directory: Path, *args: str, git_dir: bool = False, input_text: str | None = None, timeout: float = 15) -> str:  # line 167
def repository_id(root: Path) -> Path:  # line 193
class ClosureStore:  # line 310
    def _prepare(self, intent: ClosureIntent, repo_root: Path) -> ClosureIntent:  # line 434
    def _load_visible(self, operation_id: str) -> tuple[ClosureIntent, ClosureReceipt]:  # line 498
    def _scan(self) -> ClosureScan:  # line 518
    async def scan(self) -> ClosureScan:  # line 582
    def _quarantine(self, entry: str, reason: str) -> Path:  # line 586
    def _pending(self) -> list[str]:  # line 615
    async def pending(self) -> list[str]:  # line 641
    def _claim_path(self, issue_id: str, revision: str) -> Path:  # line 697
    async def bind_claim(self, binding: ClaimBinding, *, expected_binding_hash: str | None) -> None:  # line 766
# packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py
_TERMINAL = {"complete", "blocked", "superseded"}  # line 55
OWNERSHIP_REASONS = frozenset({...})  # line 180
async def _require_claim_owner(store, intent, expected, issue_id, actor) -> None:  # line 194
async def confirm_closure(*, repo_root: Path, operation_id: str, pr_number: int | None = None) -> ClosureReceipt:  # line 456
def _unreadable_operation_id(entry: str) -> str | None:  # line 637
async def _retry_pass(*, repo_root: Path, operation_id: str | None = None) -> tuple[list[ClosureReceipt], list[tuple[str, Exception]]]:  # line 643
async def retry_report(*, repo_root: Path, operation_id: str | None = None) -> list[dict[str, object]]:  # line 680
async def retry_closures(*, repo_root: Path, operation_id: str | None = None) -> list[ClosureReceipt]:  # line 691
# packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py
_PENDING_PHASES = {"prepared", "pending_merge", "confirmed", "applied", "pending_delivery"}  # line 44
def _exception_report(action: str, exc: BaseException) -> tuple[dict, int]:  # line 779
def _receipt_report(action: str, receipt: object) -> tuple[dict, int]:  # line 806
async def _scan_for_cli(store: ClosureStore) -> ClosureScan:  # line 849
async def _retry_action(root: Path, args: argparse.Namespace) -> tuple[dict, int]:  # line 921
def _dispatch_action(args: argparse.Namespace, *, migration_warning: bool) -> tuple[dict, int]:  # line 960
def main(argv: list[str] | None = None) -> int:  # line 1169
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `CLAIMS_LIMIT_ENTRY` | `ClosureScan.unreadable` | dictionary key | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:61` |
| `_scan_operations` | `ClosureStore._load_visible()` | method call | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:498` |
| `UNREADABLE_RECORD` | `_retry_action` row loop | `row.get("error_code")` | `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:948` |

Reused anchors: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:128`,
`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py:193`,
`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:643`,
`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:680`,
`packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py:194`,
`packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py:921`, `wiki/sdd-tooling/sdd/ledger-outbox.md:55`.

### Does NOT Exist (Anti-Hallucination)
- ~~`CLAIMS_LIMIT_ENTRY`~~ and ~~`_EntryLimitExceeded`~~ — created by Module 1
- ~~`ClosureStore._scan_operations`~~ — created by Module 4
- ~~`UNREADABLE_RECORD`~~ and ~~`_UnreadableRecord`~~ — created by Module 5
- ~~`ClosureScan.truncated`~~ or any third `ClosureScan` field — the dataclass keeps its two fields
- ~~`ClosureStore.quarantinable`~~ — there is no predicate method; the refusals are inline
- ~~`sqlite3` import in `issue_closure.py`~~ — added by Module 2
- ~~`fakeredis`~~, ~~`pytest-mock`'s `mocker`~~ — tests use `monkeypatch` only

### Edit Sites (Blueprint Anchors)

Verified against: 24c1eed180

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/closure_store.py` | MODIFY | `                entries = _entries(directory, remaining)` | `closure_store.py:557` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py` | MODIFY | `        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:` | `issue_closure.py:674` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py` | MODIFY | `    code = 3 if 3 in codes else 4 if 4 in codes else 2 if codes == {2} else 0` | `close_resolved_issues.py:955` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_closure_store.py` | MODIFY | `def test_receipt_requires_phase_evidence() -> None:` | `test_closure_store.py:209` | 1 |
| `packages/ai-parrot/tests/sdd/test_issue_closure.py` | MODIFY | `        assert by_id[corrupt_id]["phase"] == "error"` | `test_issue_closure.py:409` | 1 |
| `packages/ai-parrot/tests/sdd/test_close_resolved_issues.py` | MODIFY | `        (["invalid input"], True, 0),` | `test_close_resolved_issues.py:423` | 1 |
| `wiki/sdd-tooling/sdd/ledger-outbox.md` | MODIFY | `Otherwise it is 2 only when every row is 2, and in every other case, including no rows, it is 0. An invalid row` | `ledger-outbox.md:70` | 1 |

The other anchors each task uses in these files are listed, with their counts, in that task's blueprint.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Blocking file and Git work stays behind `asyncio.to_thread`; every subprocess keeps its timeout.
- Conflict messages keep the `_exception_report` mapping. The `limit:claims` refusal must map to exit 2, so its text
  avoids the words `conflict`, `stale`, `pending`, `lock`, `retry` and `incomplete`.
- Tests use temporary repositories and `monkeypatch`; no test touches the real ledger.

### Known Risks / Gotchas
- `_entries` takes its default limit at definition time. A test that lowers `closure_store._ENUMERATION_LIMIT`
  changes only the claim budget read inside `_scan`, which is what the Module 1 test needs.
- `_pending` raised `FileNotFoundError` for a record that lost a file mid-read. Through the shared walk it raises
  `ValueError("closure record is incomplete")` when the entry still exists and skips an entry that vanished. Both are
  the scan's existing behaviour and keep the raise-on-malformed contract.
- With no `--operation`, a full `retry_closures` pass now also fails for an unreadable `operations/` entry whose name
  holds no operation ID. The only production caller, `release_claim`, always names one operation and already refuses
  while any operation entry is unreadable.
- `retry_report` rows are compared whole by existing tests that fake `retry_report`; the marker is added only to rows
  of unreadable records.
- Exit 2 from the host-entry retry of `/sdd-done` Step 1.1 is reported like exits 3 and 4 and must not stop a
  closeout. The workflow text names only 3 and 4 today.

### Follow-ups outside this feature (host-applied)

Worker sandboxes cannot write these files, so no task edits them:

- `.claude/commands/sdd-done.md` Step 1.1 and its `.agent/workflows/`, `.agents/skills/` and
  `packages/ai-parrot/src/parrot/sdd/_assets/` copies: say that exit 2 (an invalid row) is reported in Step 12 with
  its operation ID and, like exits 3 and 4, does not stop the closeout.
- The same files, Step 8.1: no change needed for `limit:claims`; `status` and `audit-claims` already exit 4 for it.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: scripts-issue-closure-fixes
entries:
  - id: retry-exit-reports-any-invalid-row
    statement: The closure retry action exits non-zero whenever any of its rows is an error.
    relation: requires
    about: [sdd-tooling]
    targets: [file:packages/ai-parrot/src/parrot/sdd/scripts/close_resolved_issues.py]
    contradicts: []
    supersedes: []
    rationale: A caller that reads only the exit code must not take a pass with a rejected operation for a clean one.
    rejected_alternatives: [Keep exit 0 and rely on callers reading every row]
```

## Consequences

<!-- decision-audit: input_digest=sha256:96cd7632905dace27560f0f3638990c28874dbbba17e02a9195736542b9034c3 evaluation_digest=sha256:d80033047717e65d9c0e25a700c03679baa9cc5a447a1d7de33f386a242f22d6 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: closeout, ledger, recovery, retry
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
      "closeout",
      "ledger",
      "recovery",
      "retry"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:d80033047717e65d9c0e25a700c03679baa9cc5a447a1d7de33f386a242f22d6",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:96cd7632905dace27560f0f3638990c28874dbbba17e02a9195736542b9034c3",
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
    "structural_revision": "sha256:58cf97931d666e11d75bec77c922636700217370bb542aa796e240c783779707",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Should `--action retry` exit non-zero for an invalid row beside complete rows (`issue:82e589f82612`)? — *Resolved with the conservative default, 2027-01-01*: yes, exit 2. FEAT-1101 AC7 only requires an aggregate exit; G4 there says a failing record is never hidden. Owner review welcome: the wiki documented exit 0 as intended.
- [x] How is a spent claim budget reported (`issue:db7511edc024`)? — *Resolved with the conservative default*: one non-path key, `limit:claims`; the unread directories are not listed, and `quarantine` moves nothing for it.
- [x] Does `prepare --dry-run` check ownership (`issue:6e61209ffe6d`, remaining remark)? — *Resolved with the conservative default*: no change. The dry run stays read-only planning, and `/sdd-done` Step 8.1 compares its eligible IDs with the real `prepare` result.
- [x] Is `pending()` kept beside `scan()` (`issue:d84b6078a126`)? — *Resolved with the conservative default*: kept, with its raise-on-malformed contract from FEAT-1101, on the shared enumerator.
- [ ] Which explicit exit does a permanently `revision_unavailable` operation get (`issue:29fe77f92bdf`)? — Owner decision. Not planned here; the conservative state is today's: the operation stays `confirmed`, nothing more closes and its claims stay held.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the design comes from verified ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/ledger-outbox.md` — update: aggregate retry exit, row marker, `limit:claims`

---

## Worktree Strategy

- **Isolation**: one feature worktree; the engine gives each task its own sub-worktree.
- **Module dependency graph**: M3 → M1 and M4 → M1 (same files). M6 → M2 (same test file). M5 → M2, M3 and M6 (same
  files). M7 → M1, M3 and M5 (documents their behaviour). M1 and M2 have no edge between them and run concurrently.
- **Shared files**: `closure_store.py` and `test_closure_store.py` (M1, M4); `close_resolved_issues.py` and
  `test_close_resolved_issues.py` (M1, M3, M5); `issue_closure.py` (M2, M5); `test_issue_closure.py` (M2, M5, M6).
- **Exclusive resources**: none.
- **Cross-feature dependencies**: none. The sibling fix group for `issue_claims.py` touches none of these files.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-01 | Jesus Lara (with Claude) | Initial draft from fixgroup:b10a35a0e0c1 |
