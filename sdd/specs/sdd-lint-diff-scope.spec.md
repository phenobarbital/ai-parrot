---
type: feature
base_branch: dev
projects: [ai-parrot, dev-loop]
tags: [sdd, lint, ruff, ratchet, diff-scope]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md]
  api_modules: [parrot.flows.dev_loop.sdd_coder.lint, parrot.sdd.scripts.lint_scope]
---

# Feature Specification: SDD autofix confined to the delivery diff

**Feature ID**: FEAT-1025
**Date**: 2026-12-14
**Author**: Codex, from Jesús Lara's request
**Status**: approved
**Target version**: next dev release

## 1. Motivation & Business Requirements

### Problem Statement

FieldSync's report `autofix-ruff-sdd-coder.html` (2026-12-14, FEAT-884 / TASK-5940)
describes a two-line enum addition that also modernized an unrelated datetime expression
and moved imports. The report cites its `ARCHITECTURE.md` ratchet: changing an old file
does not authorize incidental refactoring. The resulting PR noise and conflicts with
parallel branches are avoidable consequences of processing whole files.

Verified in ai-parrot at `0e67211920937e5e1f6b6084c7e8053823778182`:
`run_lint_pass` runs `ruff check --fix` over whole changed files without requiring
repository Ruff configuration. FEAT-702 scopes only formatting, computes ranges after
Ruff's edits, and falls back to whole-file formatting on missing/failed diff discovery.
Worker fallback instructions, the stop hook, and closeout can independently rewrite
whole files. FEAT-946 protects F401 but does not confine other fixes.

The upstream report's rule count/version is evidence from that environment, not a
constant this feature relies on. ai-parrot itself has `ruff.toml`; its installed SDD
tooling must also respect consuming repositories with no Ruff configuration.

### Goals

- G1: Default automated writes modify only code owned by the task/feature diff,
  leaving unrelated original bytes intact.
- G2: Ruff autofix requires explicit repository configuration; missing, invalid or
  externally inherited configuration never silently selects a broad write policy.
- G3: Missing scope, failed tools and dirty worktrees produce actionable reports
  without whole-file fallback, partial fixes or accidental commits.
- G4: Engine, standalone worker, stop hook and closeout share the same executable
  implementation; all distributed host assets carry the policy.
- G5: Preserve read-only diagnostics, F401/unfixable protection and existing validation
  gates. Files genuinely added by the delivery may be processed in full.

### Non-Goals (explicitly out of scope)

- Clean up FieldSync FEAT-884, change its CI or introduce its Ruff configuration.
- Adopt new lint rules, refactor old source, sort imports or migrate type annotations
  outside the delivery diff.
- Replace the existing QA lint gate or redefine how baseline correctness failures
  are triaged. Diagnostic scope and permission to edit are distinct.
- Deferred: a configurable lint plugin framework, non-Python formatters and a new
  baseline-analysis service; none is needed for G1–G5.
- Implementation and task decomposition in this authoring session.

## 2. Architectural Design

### Overview

Extend the existing engine-owned lint pass rather than building a second fixer.
Keep `LintConfig.autofix=True`, but make its default write permission conditional
on configuration and a verified pre-transform diff. Reuse `format_scope` for the
scope of **both** lint fixes and formatting: `changed-lines` remains the default;
`file` is an explicit legacy opt-in for already configured repositories, honoured
only by the engine path. No worker, hook or closeout invocation may select `file`:
the CLI always runs `changed-lines`, whatever the roster says (see "Policy source").

The contract is conservative: permission to fix a diagnostic is determined by
every edit in its fix, not by the diagnostic's first line or range intersection.
Diagnostics may still read the entire file. A finding outside the writable range
is reported, never an instruction to clean up unrelated code.

#### Configuration discovery

For each selected Python file, search from its parent to the checkout root,
inclusive, for Ruff configuration. In one directory prefer `.ruff.toml`, then
`ruff.toml`, then a valid `[tool.ruff]` table in `pyproject.toml`. A pyproject
without that table does not stop the search. Pin each Ruff invocation with the
resolved `--config` path so user-home and above-checkout configuration cannot
leak into policy. Preserve per-file ignores, fixable/unfixable selections, target
version and local `extend` chains. Reject malformed, cyclic or outside-checkout
extensions and symlink escapes with a report; never fall back to default fixes.

With `--config`, Ruff resolves the path-based settings of that file
(`per-file-ignores`, `exclude`, `extend-exclude`, `src`) against the process
working directory, not against the configuration's own directory (probed on Ruff
0.17.4: a nested `per-file-ignores` entry is honoured by plain discovery and
ignored by `--config` run from the checkout root). Therefore group the selected
files by resolved configuration and run every Ruff child (`check` and `format`,
stdin included) with its working directory set to that configuration's directory
and file arguments / `--stdin-filename` relative to it. Map the paths in Ruff's
output back to checkout-relative paths before using them as write authority or
report keys. Never run a pinned nested configuration from the checkout root.

Without Ruff configuration, skip Ruff autofix and configured-style diagnostics;
retain the existing explicit correctness selection through a read-only
`--isolated --select <error_select>` invocation. If that selection is empty,
skip this fallback rather than activating default rules. Configured Black is
independent: it may run with safe scope even when Ruff is absent/unconfigured.
Formatter selection still uses `detect_formatter`; an explicit formatter choice
counts as opt-in, while `auto` requires the existing repository declaration.

#### Immutable scope and candidate generation

1. Require a clean tracked worktree and empty index before an apply pass; refuse
   selected untracked paths. Snapshot HEAD, selected file bytes and configuration
   bytes. Resolve the supplied base to a commit before deriving any scope. The
   CLI resolves `merge-base <base> HEAD` once. The engine keeps passing its
   existing `_consolidate_diff_base` result, which stays the base of the fidelity
   and banned-import gates. For **write ownership**, the pass accepts that base
   only when it is an ancestor of HEAD (`git merge-base --is-ancestor`). In the
   re-merge case the function returns the pre-merge feature tip, which is not an
   ancestor of the attempt branch, and a two-tree diff against it would present
   sibling tasks' hunks as lines this task modified. For a non-ancestor base the
   pass derives ownership from `merge-base(<base>, HEAD)`; if that cannot be
   resolved it authorizes no writes and reports `scope_unavailable`.
2. Derive added/modified post-image ranges from Git against that snapshot, before
   Ruff or formatting. Empty ranges and deletion-only changes authorize no writes.
   A genuinely added file authorizes its whole content. Detect renames/copies
   before treating files as additions; conservatively skip detected renames and
   copies in this version. Use NUL-delimited path discovery and literal pathspecs.
   Reject absolute/traversal paths, directories and symlink targets outside the
   checkout. A missing base, failed command or unparseable scope authorizes no
   writes; there is no fallback to `HEAD~1`, another branch or whole-file mode.
3. Collect Ruff JSON with `--no-fix --no-fix-only --no-unsafe-fixes` and the explicit config.
   Preserve repository unfixable rules and `LintConfig.autofix_unfixable` (F401
   by default). Only safe, enabled fixes with valid coordinates are candidates.
   Validate every edit's entire replaced range and insertion point against the
   original allowed ranges. A fix with one out-of-scope edit is rejected atomically,
   including fixes which add an import elsewhere. Reject conflicting/overlapping
   fix groups; never apply half a fix. Apply accepted non-overlapping edits from
   the end of the source toward the start. Do not iterate autofix to a fixed point
   or enlarge scope to chase newly exposed findings in this version.
4. Format an in-memory candidate using Black/Ruff stdin with the original filename
   and pinned configuration, through the bounded subprocess runner. Preserve
   changed-range flags as an optimization, updating positions through accepted
   edits; their output is not proof of confinement. Validate the entire candidate
   diff against the original snapshot. Any replacement/deletion of an originally
   untouched line, or insertion outside an authorized range, rejects that
   formatter candidate as a unit. Retain independently accepted Ruff edits only
   if their own final diff still satisfies the same invariant. No slicing and
   recombining formatter hunks, which could break a compound syntax change.
5. Before any write, validate all candidates, recheck HEAD/index/file/config
   snapshots, and reject stale state without overwriting it. Write only accepted
   candidates, preserving file modes and unchanged bytes. Stage and commit only
   the paths this invocation actually wrote. On failure restore only bytes/index
   entries still demonstrably owned by this invocation; never reset unrelated
   staging or checkout a file another process changed. A repeated pass with no
   remaining eligible edits must be a no-op; residual findings never justify
   widening the original delivery scope.
6. The write phase must survive being killed (a hook timeout sends no catchable
   failure). Before the first write, record a journal in the worktree's own Git
   directory (`git rev-parse --git-dir`): the snapshot HEAD and, per path, the
   pre-image and candidate blob ids, both stored with `git hash-object -w`. Remove
   the journal only after the commit succeeds or the rollback completes. Every
   apply pass looks for a journal before its clean-tree check. If HEAD still
   equals the journaled HEAD and each journaled path holds exactly its pre-image
   or its candidate bytes, restore the pre-images (worktree and index entries of
   those paths only), delete the journal and continue with a fresh pass. Otherwise
   touch nothing, report `interrupted_pass` and authorize no writes.
7. An optional overall deadline bounds the whole pass. Each child's timeout is
   the smaller of `LINT_TIMEOUT_S` and the time left; the write phase starts only
   if the deadline has not passed. On expiry before the write phase the pass
   writes nothing and reports `deadline_exceeded`.

Ruff coordinates are 1-based with exclusive ends; an end at `(next_row, 1)`
does not consume that next row. Zero-width insertions at a boundary must be
attributed conservatively to the authorized side; an ambiguous location is
skipped. Final diff validation uses original-side ranges, not newly generated
line numbers, and disables heuristic matching which can broaden changes.
UTF-8, Unicode columns, CRLF and no-final-newline cases require byte-preservation
tests. Unsupported encodings or ambiguous edit coordinates produce a skip.
Validate candidate syntax without executing code; a candidate that introduces
a syntax error is rejected before writing and reported as a tool failure.

#### Reports and compatibility

Add `LintReport.skipped: List[str]` with an empty default. Each entry is
`<repo-relative-path>: <reason-code> <detail>` (use `.` for pass-level skips).
Reason codes: `ruff_not_configured`, `invalid_config`, `scope_unavailable`,
`out_of_scope`, `conflicting_fixes`, `unsupported_file`, `dirty_worktree`,
`stale_snapshot`, `tool_unavailable`, `tool_failed`, `interrupted_pass`,
`deadline_exceeded`. Scope skips are visible;
they do not imply a clean lint result. Actual tool/Git failures also populate
the existing `tool_error`. Existing `errors`, `residual`, `residual_count`,
`formatter`, `fixed_files` and `commit` retain their shapes and meaning.

`autofix=False` and CLI `check` perform no source/index/commit writes. Report
the original correctness findings even if their source lines are untouched;
line filtering must not hide an undefined-name regression caused by a deletion
elsewhere. This feature changes write policy, not the existing correctness,
banned-import or task-test gates. Manual repairs of reported debt remain subject
to the task contract; unrelated debt is deferred rather than silently fixed.

The historical `None` return from `changed_line_ranges` means a verified added
file only when its error string is empty. Callers must inspect the error first.
`diff_base=None` in default mode now skips writes, intentionally replacing the
unsafe fallback. Explicit `format_scope="file"` retains full-file behavior but
does not bypass configuration, dirty-tree, path or safe-fix checks. Existing
tests that omit the base must explicitly choose whether they test added-file
scope, no-base refusal or this legacy opt-in.

### Component Diagram

```text
engine merge (existing diff_base) ───────────────┐
                                               v
worker / stop hook / sdd-done → parrot sdd lint → run_lint_pass
                                               │
                config + original Git scope → safe candidates
                                               │
                final diff + snapshot check → owned commit + LintReport
```

### Integration Points

| Existing component | Integration | Contract |
|---|---|---|
| `run_lint_pass` | extend | Common write policy and reporting, existing call signature |
| `run_bounded` | extend | Optional explicit stdin payload; no inherited stdin, timeout/cancellation unchanged |
| `SddCoderEngine` | reuse unchanged | Already passes the task-specific `diff_base`; downstream gates stay in place |
| `parrot.sdd.cli.VERBS` | register | `lint check` and `lint apply` map to one packaged helper |
| Worker, hook, closeout | replace direct writes | Invoke the shared CLI with explicit base and owned paths |
| `check_asset_sync.py` | reuse | Regenerate shipped mirrors and verify parity |

### Data Models / New Public Interfaces

No new configuration model or independent service. Extend existing `LintReport`
with `skipped`; document broadened `format_scope` semantics. New CLI:

```text
parrot sdd lint check --worktree <path> --base <ref> [--path <relative.py>]...
parrot sdd lint apply --worktree <path> --base <ref> [--path <relative.py>]...
                     [--commit-message <message>]
(both verbs)         [--deadline-s <seconds>]
```

Paths are repeatable literal files; with no paths, derive changed Python files
from the resolved merge base. An explicit unchanged path grants no write scope.
Both verbs emit `LintReport` JSON. `apply` commits accepted changes through the
existing pass; default commit message is `style: apply diff-scoped SDD lint`.
`check` cannot accept a commit message. `--deadline-s` sets the overall deadline
of step 7; without it only the per-child timeout applies. No CLI flag to widen scope.

#### Policy source

The CLI builds its `LintConfig` from the same roster the engine reads
(`RosterConfig.lint`, `models.py:342`; the engine passes `self.roster.lint` at
`engine.py:3356`), loaded through the engine's existing roster-loading path. Task
generation must pin that loader symbol in the M2 Codebase Contract; the CLI must
not parse the roster by its own means.

| Field | CLI rule |
|---|---|
| `autofix` | From the roster. `false` makes `apply` behave as `check`: no source, index or commit writes |
| `autofix_unfixable` | From the roster, added to the repository's own unfixable rules |
| `formatter` | From the roster, resolved through `detect_formatter` |
| `error_select` | From the roster |
| `format_scope` | Always `changed-lines`. A roster value of `file` is ignored by the CLI and noted once as `.: out_of_scope format_scope=file is engine-only` |

No roster in the checkout: use `LintConfig()` defaults. A roster that exists but
cannot be loaded or validated: no writes, `.: invalid_config <detail>`.

#### Exit codes

| Exit | Condition |
|---|---|
| 1 | `errors` is non-empty (reported correctness errors), whatever else happened |
| 2 | No correctness errors, and either the invocation is invalid or the report carries a failure-class reason or a `tool_error` |
| 0 | Neither of the above; style residuals and policy-class skips may remain |

| Reason code | Class | Exit when alone |
|---|---|---|
| `ruff_not_configured`, `out_of_scope`, `conflicting_fixes`, `unsupported_file` | policy | 0 |
| `scope_unavailable`, `invalid_config`, `dirty_worktree`, `stale_snapshot`, `tool_unavailable`, `tool_failed`, `interrupted_pass`, `deadline_exceeded` | failure | 2 |

Precedence is 1, then 2, then 0, so a tool failure never hides a correctness
error. Exit 1 does not mean the pass completed: callers read `skipped` and
`tool_error` on every exit code. An argument error exits 2 without a report.
`tool_unavailable` applies only to a tool the repository configures; an
unconfigured tool is not a skip. On exit 2, or on exit 1 with a failure-class
reason, a caller must not record the lint pass as performed.

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: scoped engine pass | R7 | `lint.py:150,216`, `models.py:191,220`, `procs.py:92`; search N1 below | G1–G3, G5; AC1–AC9 | Config/safe-edit/confinement helpers and bounded stdin extension | ~320 |
| M2: packaged CLI | R7 | `cli.py:247,365` and M1; search N2 below | G4; AC10 | One argparse adapter, no second fixer | ~90 |
| M3: execution surfaces and parity | R7 | Existing hook and host assets in §6; search N3 below | G4; AC10–AC12 | Thin hook dispatch and cross-host contract regression | ~35 plus instruction edits |
| M4: operator documentation | R6 | Existing orchestrator page `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:7` | G1–G5; AC13 | Update existing page | 0 code |

Totals: 4 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 ·
new 3 · deferred 3 · est. new non-test code 445 LOC.

R2 covers subprocess lifetime, hunk parsing, report models, CLI mounting and asset
sync, but not atomic multi-edit confinement. R3 (`difflib`, `json`, `tomllib`,
`pathlib`) supplies primitives only. R4/R5 Ruff supplies edit metadata and
format-range hints, not the required final write guarantee. A flag-only R6
change cannot meet the acceptance criteria. No new dependency is justified.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | no | Contracts below; implementation requires review of edit boundaries, configuration and transaction behavior | Safety-critical implementation; do not reduce to a blind targeted replacement |
| M2 | yes, after M1 | Exact CLI and exit codes above; existing `VERBS` mount | — |
| M3 | yes, after M2 | Exact CLI replaces all listed direct writers; source-to-asset parity | — |
| M4 | yes | Document only accepted behavior and migration | — |

### Module 1: Scoped engine pass

- **Paths**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/{lint,models}.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py`, and their tests listed in §6.
- **Responsibility**: configuration discovery, immutable scope, atomic safe fixes,
  formatter candidate validation, snapshot/commit safety and reports.
- **Depends on**: existing Pydantic, bounded subprocess and Git helpers.
- **Interface Skeleton** (existing signatures unless marked new; no bodies):

```python
# lint.py — existing public entry, verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:216
async def run_lint_pass(
    cwd: str, changed: List[str], *, config: LintConfig,
    commit_message: str, diff_base: Optional[str] = None,
) -> LintReport:
    """Apply only verified owned edits; report skips/errors; never overwrite unrelated state."""

# lint.py — new private helpers; used only by the existing entry point.
def _ruff_config(cwd: str, path: str) -> Tuple[Optional[str], str]:
    """Resolve in-repository configuration; return path/error, rejecting unsafe inheritance."""

def _apply_scoped_fixes(
    source: str, findings: List[dict], ranges: Optional[List[Tuple[int, int]]],
) -> Tuple[str, List[str]]:
    """Apply complete safe non-overlapping fix groups; return candidate and skip reasons."""

def _changes_within_scope(
    before: str, after: str, ranges: Optional[List[Tuple[int, int]]],
) -> bool:
    """Verify all candidate edits; None is reserved for explicitly authorized whole-file scope."""

# models.py — existing report, verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:220
class LintReport(BaseModel):
    """Existing fields retained; add a default-empty skipped: List[str] field."""

# procs.py — optional argument added; verified existing entry: packages/ai-parrot/src/parrot/flows/dev_loop/procs.py:92
async def run_bounded(
    argv: Sequence[str], *, cwd: Optional[str] = None,
    timeout_s: float = DEFAULT_SUBPROCESS_TIMEOUT_S,
    env: Optional[Mapping[str, str]] = None, input_text: Optional[str] = None,
) -> Tuple[int, str, str]:
    """Send explicit UTF-8 input through a private pipe; otherwise DEVNULL; retain bounded lifetime."""
```

Update private `_run` to forward the optional input, and `_format_files` to
produce/validate candidates against the frozen scope instead of formatting
live files. Private implementation helpers may be factored inside these files;
no additional public API, package or general-purpose transaction abstraction.
Synchronous parsing/file operations run through `asyncio.to_thread` as in the
existing lint pass; subprocess I/O remains asynchronous.

### Module 2: Packaged lint CLI

- **Paths**: create `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py`;
  modify `packages/ai-parrot/src/parrot/sdd/cli.py`; create
  `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` (shared M2/M3 tests);
  modify `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` to add a
  `lint_scope` entry to `SCENARIOS`. That test (line 745) fails for any helper
  behind a documented `parrot sdd <noun> <verb>` invocation that has no scenario,
  and M3 documents `parrot sdd lint` in installed assets. The scenario lands with
  M2, before M3 documents the verbs.
- **Responsibility**: resolve checkout/base/paths, build the `LintConfig` per
  "Policy source", dispatch the single lint pass, serialize its report and apply
  the exit-code table. No Git fetch or branch switch.
- **Depends on**: M1, existing lazy `VERBS` registration.
- **Interface Skeleton**:

```python
# New packaged helper; registered using the existing cli.py:247 VERBS mapping.
def main(argv: list[str] | None = None) -> int:
    """Parse check/apply, reject unsafe paths/state, emit report JSON; return 0/1/2."""
```

The adapter lazily imports the engine lint module during invocation so registering
the SDD CLI does not import provider SDKs. CLI stdout uses the established CLI
output convention; no logging of source content or environment secrets.

### Module 3: Worker, stop hook, closeout and shipped mirrors

- **Paths**: all host instructions, hook and their exact shipped twins in §6;
  `test_sdd_worker_format_hook.py` and M2's contract test file.
- **Responsibility**: route every listed SDD write path through M2. Remove the
  instruction that pre-existing violations in a touched file are deliberate
  cleanup targets. Read-only diagnostics and unrelated closeout stages stay intact.
- **Depends on**: M2.
- **Interface Skeleton** (command/protocol contracts, no new Python public API):

```text
sdd-worker standalone:
  capture task-base SHA before implementation; commit task implementation;
  parrot sdd lint apply --worktree <wt> --base <task-base-sha>
                       --path <each-task-owned-python-path>
  validate final source and finalize against the final implementation HEAD.

sdd-worker engine path / sdd-coder:
  engine owns lint; consume skipped/errors/residual; do not rerun direct fixers.

sdd-worker-format.sh:
  stdin: existing JSON {agent_type, cwd}; other agents remain no-op.
  base: the flow's own base_branch, read from the per-spec or per-brief index
    header that belongs to this worktree's branch (exactly one match by feature
    id / brief key / slug); use origin/<base_branch>. Never the repo-wide
    sdd/config.json value, never origin/HEAD, never HEAD~1. No single match, or
    an unresolvable ref: report and skip.
  parrot: PATH first, then the hook's existing venv chain ($CWD/.venv/bin,
    $CLAUDE_PROJECT_DIR/.venv/bin, <git-common-dir>/../.venv/bin). A worktree has
    no .venv and a worker PATH often lacks the shared one.
  parrot sdd lint apply --worktree <cwd> --base origin/<base_branch> --deadline-s 120.
  missing CLI/base, dirty tree, tool error, exit 2: report and skip; never direct
    Black fallback.
  time budget: 120 s lint deadline + the retained 150 s pylint cap stay under the
    300 s hook timeout registered in .claude/settings.json; do not raise either.
  retain PARROT_SKIP_SDD_FORMAT, protected-branch and in-progress-Git-operation guards;
  retain advisory exit 0 and read-only pylint behavior.

sdd-done Step 4.5 (all hosts):
  normal: parrot sdd lint apply --worktree <wt> --base origin/<base_branch>.
  dry-run: parrot sdd lint check with the same worktree and base.
  base_branch is the feature's own, from its index (as the step already does).
  exit 2, or a failure-class reason on exit 1: show the reasons and do not report
    the lint pass as performed; keep the step's existing tool-failure handling.
  preserve existing correctness-error issue path and validation/checkpoint refresh.

sdd-fix Fast lane, inline build (all hosts):
  replace "`ruff check --fix` only when it configures ruff" with: commit the fix,
  then parrot sdd lint apply --worktree <wt> --base origin/<base_branch>.

docs/sdd/WORKFLOW.md, "Implementing a task by hand":
  step 7: parrot sdd lint check --worktree <wt> --base origin/<base_branch>
          --path <files> replaces `ruff check --fix <files>`.
  step 8: after the code commit, parrot sdd lint apply with the same arguments.
```

The hook/closeout owns the cumulative feature diff, while each standalone task
owns its task-base diff. Neither may infer ownership merely because a path was
touched. Remove hook-owned staging/commit code; the shared pass is the only writer.
On missing base skip, never substitute `HEAD~1`. After any applied changes,
existing feature validation/review invalidation rules continue to apply.

Regenerate assets with the existing sync script; change only declared mirrors.
No manifest mapping changes are required because no installed asset is added.

### Module 4: Operator documentation

- **Path**: update the existing orchestrator wiki page declared in frontmatter.
- **Responsibility**: explain scoped writes, explicit configuration, skip reports,
  CLI examples, protected F401, migration from no-base fallback, and `file` opt-in.
- **Depends on**: M1–M3.
- **Interface Skeleton**: documentation only; existing `## What it does` section
  and a scoped-lint subsection on that same page. No executable/public interface.

### Worktree Strategy

**Isolation**: per-spec. Implement FEAT-1025 in one feature worktree based on `dev`.
Order M1 → M2 → M3 → M4. M1 and M2 share report/API assumptions; M2/M3 share a
test file, so keep those tasks sequential. No parallel file ownership is needed.

## 4. Test Specification

### Unit Tests

Names below describe planned regressions, not existing pytest nodes.

| Planned test / behavior | Module | Required assertion |
|---|---|---|
| Config discovery matrix | M1 | Root/nested config, precedence, no table, local extend, malformed/cyclic/external inheritance, per-file ignore; no default fix leakage |
| Atomic multi-edit fixes | M1 | Fix touching a changed expression and an untouched import is wholly rejected; independent in-scope fix survives |
| Boundary and conflict cases | M1 | Exclusive end, zero-width insertion, adjacent/disjoint ranges, conflicting edits, Unicode columns, CRLF and no-final-newline |
| Unfixable and unsafe metadata | M1 | F401 default and repository unfixable remain protected; unsafe/malformed fixes never applied |
| Formatter expansion | M1 | Formatter touching an unrelated line is rejected; authorized Ruff candidate may survive; no partial formatter patch |
| Missing/invalid diff | M1 | Missing base, invalid ref, failed Git and malformed diff cause zero writes/commits; replace old whole-file fallback test |
| Owned file classification | M1 | New file may be fully fixed; unchanged/deletion-only file untouched; rename/copy skipped; traversal/symlink rejected |
| Snapshot and commit failures | M1 | Dirty/staged input refused; stale HEAD/file/config preserves external edits; failed add/commit restores only owned state |
| Bounded explicit stdin | M1 | Input round trip; default DEVNULL unchanged; timeout/cancellation still kill owned children with a pending pipe |
| Nested config from the root | M1 | `sub/ruff.toml` with a `per-file-ignores` glob; pass invoked with the checkout root as `cwd`: the ignored rule is neither reported as fixable nor fixed; report paths are checkout-relative |
| Re-merge ownership | M1 | Non-ancestor `diff_base` holding a sibling task's edits to the same file: those lines get no Ruff or formatter writes; unresolvable merge base yields `scope_unavailable` and zero writes |
| Interrupted pass | M1 | Process killed after some candidates are written and before the commit: the next apply restores the pre-images, removes the journal and proceeds; a journaled path with foreign bytes or a moved HEAD yields `interrupted_pass` and zero writes |
| Deadline | M1 | Expired deadline before the write phase writes nothing and reports `deadline_exceeded`; child timeouts never exceed the time left |
| CLI check/apply | M2 | Literal paths including spaces; base resolution; check has no mutations; apply stages only its changes |
| CLI policy source | M2 | Roster `autofix: false` and `autofix_unfixable` are honoured; roster `format_scope: file` never produces a whole-file write; missing roster uses defaults; malformed roster yields `invalid_config` and zero writes |
| CLI exit codes | M2 | One case per reason code against the exit table; correctness errors plus a tool failure exit 1 with both in the report |
| Foreign-repo scenario | M2 | `lint_scope` has a `SCENARIOS` entry; `test_install_then_every_documented_helper_invocation` passes with the `parrot sdd lint` invocations M3 documents |
| Hook policy | M3 | Shared CLI invoked once with `--deadline-s`; missing CLI/base and dirty tree never invoke Black or stage changes |
| Hook base | M3 | Feature index with `base_branch: staging` while `sdd/config.json` says `dev`: the hook passes `origin/staging`; no matching index means skip, never `origin/dev` or `HEAD~1` |
| Hook CLI lookup | M3 | `parrot` absent from PATH and present in the shared venv is found and invoked; absent everywhere reports and skips |

### Integration Tests

| Planned test / behavior | Required assertion |
|---|---|
| TASK-5940 reproduction | Base file contains old datetime/import style; two enum lines are added. With UP/I enabled, original imports/expression remain byte-identical; only authorized edits may appear |
| No-config repository | No autofix or style commit, even with a broad user/parent Ruff config; isolated correctness diagnostics remain visible |
| In-scope fix retained | Safe configured fix entirely inside a changed line is applied and committed; unrelated debt remains |
| Configured Black without Ruff | Scoped formatting works independently of Ruff binary/config availability |
| Added file, legacy opt-in, disabled mode | Verified added file supports full processing; explicit file scope documented; autofix=False writes nothing |
| Multiple passes | Engine apply followed by hook and closeout does not expand beyond the delivery diff; a pass with no eligible edits creates no commit |
| Cross-host distribution | Source and shipped worker/coder/hook/closeout/sdd-fix instructions and `docs/sdd/WORKFLOW.md` use the shared command; no `ruff check --fix` instruction, whole-file fallback or blanket legacy cleanup directive remains in any file of §6 |
| Engine merge | Existing native merge tests still pass; lint does not bypass banned-import or task-validation gates |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py
- packages/ai-parrot/tests/flows/dev_loop/test_procs.py
- packages/ai-parrot/tests/sdd/test_lint_scope_contract.py
- packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py
- packages/ai-parrot/tests/sdd/test_sdd_cli.py
- packages/ai-parrot/tests/sdd/test_sdd_cli_import_light.py
- packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
markers: none

### Test Data / Fixtures

Reuse existing temporary Git repositories and `git_sandbox_feature` in the lint
tests. Use real installed Ruff/Black for integration coverage and controlled
fake tool output for malformed JSON, range expansion, failure and timeout cases.
No provider credentials or live LLM calls. Test new CLI and hook behavior against
temporary repositories, including a hostile parent/home Ruff config.

Run the declared contract with `PYTHONPATH=packages/ai-parrot/src` in the feature
worktree using the shared venv. Keep logs under `artifacts/logs/FEAT-1025/`.
Also run `python scripts/sdd/check_asset_sync.py --check` and `git diff --check`.
Do not run a whole-file autofix over implementation files as a validation shortcut.

## 5. Acceptance Criteria

- [ ] AC1: A two-line addition to an old Python file preserves every unrelated
  original byte under default SDD execution, including imports and datetime usage.
- [ ] AC2: Ruff autofix never runs without a valid in-repository configuration;
  parent/home settings cannot activate writes. Nested configs and safe local extends work.
- [ ] AC3: All edits of every applied fix lie within original authorized ranges;
  multi-location fixes are atomic and unsafe/conflicting fixes are skipped.
- [ ] AC4: Formatter output is checked against the original scope. Range expansion
  cannot write unrelated code; no partially applied formatter result is committed.
- [ ] AC5: Missing base, scope failure, malformed config, missing tool and unsupported
  file shapes produce reports without whole-file fallback or accidental commits.
- [ ] AC6: New-file full processing and explicit `format_scope="file"` remain
  available under their stated safeguards; no default path selects whole-file mode.
- [ ] AC7: Dirty index/worktree and concurrent changes are preserved. Commits contain
  only accepted edits owned by this invocation; failure handling cannot erase other work.
- [ ] AC8: F401/unfixable protection and all existing correctness/test/security gates
  remain intact. Out-of-scope diagnostics are reported without authorizing cleanup.
- [ ] AC9: Read-only/disabled modes never change source, index or commits; apply
  with no eligible edits creates no commit. Explicit stdin retains subprocess timeout/cancellation guarantees.
- [ ] AC10: Engine, standalone worker, hook, all closeout hosts, the `/sdd-fix`
  Fast lane and the hand-implementation steps of `docs/sdd/WORKFLOW.md` use the
  same executable policy and the same roster-derived `LintConfig`; task and
  feature bases are selected as specified, and the CLI never runs `file` scope.
- [ ] AC11: Hook absence/error paths never execute direct Black/Ruff writes or use
  a guessed base; its existing advisory and protected-branch behavior is retained.
  The hook takes its base from the flow's own index, finds `parrot` in the shared
  venv when PATH lacks it, and bounds the lint call under the hook timeout.
- [ ] AC14: Nested Ruff configuration keeps its path-based settings when the pass
  starts from the checkout root; a non-ancestor engine base never authorizes writes
  to lines the task did not change.
- [ ] AC15: A pass killed mid-write is restored by the next apply or reported as
  `interrupted_pass`; it never leaves a permanently dirty tree that later passes
  silently skip. Exit codes follow the reason-code table, with 1 over 2 over 0.
- [ ] AC12: Declared source/shipped assets pass parity and installation contract checks;
  `sdd-done` no longer authorizes incidental cleanup of old findings.
- [ ] AC13: All declared tests and asset checks pass; the wiki page explains behavior,
  compatibility changes and skips. No files/public APIs/dependencies beyond §3/§6/§7.

## 6. Codebase Contract

### Verified Imports

```python
from parrot.flows.dev_loop.procs import run_bounded
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/procs.py:92
from parrot.flows.dev_loop.sdd_coder.lint import run_lint_pass, changed_line_ranges, parse_unified_hunks
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:216,150,129
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport
# verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:191,220
```

### Existing Class Signatures / Integration Points

- `LintConfig`: `autofix: bool=True`, `formatter: LintFormatter="auto"`,
  `error_select` defaults to E9/F63/F7/F82, `format_scope` is changed-lines/file,
  `autofix_unfixable` defaults to F401 (`models.py:213–217`).
- `LintReport`: formatter, fixed_files, commit, errors, residual, residual_count,
  tool_error (`models.py:223–229`); `skipped` does not yet exist.
- `changed_line_ranges(cwd: str, diff_base: str, path: str)` returns
  `Tuple[Optional[List[Tuple[int, int]]], str]` (`lint.py:150`).
- `detect_formatter(cwd: str, configured: str) -> str` (`lint.py:70`) and
  `_ruff_findings(ruff, cwd, files, select)` (`lint.py:94`) are existing helpers.
- Engine import at `engine.py:84`; consolidation resolves diff base at `3318`
  and calls `run_lint_pass(..., diff_base=diff_base)` at `3353`. No new engine call
  site is required. Existing downstream gates must remain in their current order.
- `VERBS` (`cli.py:247`) mounts packaged module `main(argv)` through `_mount`
  (`cli.py:365`); add only the two lint verbs.
- `scripts/sdd/check_asset_sync.py:35` defines `ASSET_SOURCES`; `asset_source_for`
  maps host sources to package mirrors. Use the existing `--write`/`--check` flow;
  do not hand-maintain a new asset-copy mechanism.

### Does NOT Exist (Anti-Hallucination)

- N1: no reusable atomic scoped autofix/candidate validator in the engine or SDD
  package: `rg -n 'scoped_lint|apply_scoped|lint_scope' packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder packages/ai-parrot/src/parrot/sdd`
  returned no matches. Existing `scripts/sdd/lint_new.py:121` only filters diagnostic
  range intersection; it does not validate all fix edits and is not a packaged
  engine API. Reusing its permission test would violate AC3.
- N2: no `parrot sdd lint` entry in `VERBS` and no packaged `scripts/lint_scope.py`;
  verified by reading `cli.py` and the package file list. This spec creates it.
- N3: no hook dispatch to a shared scoped linter: the current hook invokes Black
  directly at `.claude/hooks/sdd-worker-format.sh:119` and commits independently.
- `ruff check --fix --range` is not an available interface; `--range` belongs to
  `ruff format`. The former is not the implementation strategy.
- `run_bounded` currently has no stdin payload argument; it always uses DEVNULL.
  Do not invent an existing `input=` API. This spec adds `input_text` explicitly.
- No root `parrot/` source tree, no shared autofix service, no `LintReport.skipped`
  field until this feature implements them (the service remains a non-goal).

### Edit Sites (Blueprint Anchors)

Verified against `2c7ee160c4b525503b44606602f62959933dbda1`; the `sdd-fix`,
`docs/sdd/WORKFLOW.md` and `test_wheel_only_foreign_repo.py` rows were added in
review and verified against `ac732bc115d42b15c4d700c1fc6aa8c441d00784`. Exact line counts
were checked on 2026-12-14; task generation must recheck anchors. Paths below
are the complete implementation file allowlist. M1 owns core/procs tests; M2
owns CLI/contract tests; M3 owns instructions, hook, mirrors and hook tests;
M4 owns the wiki page. M3 extends M2's contract test sequentially.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py` | MODIFY | `async def run_lint_pass(` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:216` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | MODIFY | `class LintConfig(BaseModel):` | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py:191` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py` | MODIFY | `async def run_bounded(` | `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py:92` | 1 |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | `VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]] = {` | `packages/ai-parrot/src/parrot/sdd/cli.py:247` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py` | MODIFY | `async def test_unusable_diff_base_falls_back_to_whole_file(tmp_path):` | `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_lint.py:246` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_procs.py` | MODIFY | `async def test_run_bounded_child_cannot_read_our_stdin() -> None:` | `packages/ai-parrot/tests/flows/dev_loop/test_procs.py:80` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py` | MODIFY | `def test_black_runs_and_commits_when_repository_configures_it(tmp_path: Path) -> None:` | `packages/ai-parrot/tests/sdd/test_sdd_worker_format_hook.py:86` | 1 |
| `.claude/agents/sdd-worker.md` | MODIFY | `### e) Validate (in worktree)` | `.claude/agents/sdd-worker.md:599` | 1 |
| `.agents/agents/sdd-worker/agent.md` | MODIFY | `### e) Validate (in worktree)` | `.agents/agents/sdd-worker/agent.md:601` | 1 |
| `.codex/agents/sdd-worker.toml` | MODIFY | `Per-task execution:` | `.codex/agents/sdd-worker.toml:92` | 1 |
| `.claude/agents/sdd-coder.md` | MODIFY | ``- Do NOT run `ruff`/`black` or spend turns on style: the engine runs `ruff check --fix` plus the`` | `.claude/agents/sdd-coder.md:178` | 1 |
| `.claude/hooks/sdd-worker-format.sh` | MODIFY | `# SubagentStop / Stop hook — run black + pylint after an sdd-worker finishes.` | `.claude/hooks/sdd-worker-format.sh:2` | 1 |
| `.claude/commands/sdd-done.md` | MODIFY | `### 4.5. Full Lint Pass (once per feature)` | `.claude/commands/sdd-done.md:172` | 1 |
| `.agent/workflows/sdd-done.md` | MODIFY | `### 4.5. Full Lint Pass (once per feature)` | `.agent/workflows/sdd-done.md:171` | 1 |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | ``4.5. Full lint pass, once per feature, only when the repository configures ruff (`ruff.toml`,`` | `.agents/skills/sdd-done/SKILL.md:91` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `## What it does` | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md:7` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY | `### e) Validate (in worktree)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:599` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md` | MODIFY | `### e) Validate (in worktree)` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-worker/agent.md:601` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml` | MODIFY | `Per-task execution:` | `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml:92` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | ``- Do NOT run `ruff`/`black` or spend turns on style: the engine runs `ruff check --fix` plus the`` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md:178` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh` | MODIFY | `# SubagentStop / Stop hook — run black + pylint after an sdd-worker finishes.` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh:2` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | `### 4.5. Full Lint Pass (once per feature)` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md:172` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | `### 4.5. Full Lint Pass (once per feature)` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md:171` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | ``4.5. Full lint pass, once per feature, only when the repository configures ruff (`ruff.toml`,`` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md:91` | 1 |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `SCENARIOS: dict[str, Scenario] = {` | `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:424` | 1 |
| `docs/sdd/WORKFLOW.md` | MODIFY | ``7. **Validate**: `ruff check --fix <files>`; run the task's`` | `docs/sdd/WORKFLOW.md:78` | 1 |
| `.claude/commands/sdd-fix.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `.claude/commands/sdd-fix.md:99` | 1 |
| `.agent/workflows/sdd-fix.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `.agent/workflows/sdd-fix.md:103` | 1 |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `.agents/skills/sdd-fix/SKILL.md:110` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md:99` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md:103` | 1 |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | ``     the linters the repository configures (`ruff check --fix` only when it configures ruff), `git -C <wt> commit`,`` | `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md:110` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/lint_scope.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/sdd/test_lint_scope_contract.py` | CREATE | — | — | — |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Extend the existing lint pass, Pydantic report and CLI mount; no duplicate fixer
  in shell hooks or prompt examples. Existing models remain the serialized API.
- Keep subprocesses bounded/headless and filesystem I/O off the async loop. The
  explicit stdin extension must never inherit the MCP server's input channel.
- Preserve raw source bytes outside accepted edits. Do not normalize entire-file
  encoding or newline style as a side effect of reading/writing a candidate.
- Validate subprocess JSON shape, coordinates, paths and Git return codes before
  using them as write authority. Treat malformed output as an operational failure.
- F401 protection is intentional; a supposedly safe import deletion may remove an
  external re-export. Preserve FEAT-946 and repository unfixable settings.
- Use explicit argument arrays and NUL-delimited Git paths. No shell evaluation of
  filenames, config strings, commit messages or branch names.
- Write no caller worktree changes during planning/check. The mutation pass owns
  only accepted candidate paths and must stop on changed snapshots or staged work.
- Do not alter unrelated SDD workflows, test selection breadth, global Ruff rules,
  agent models, permissions or push behavior while updating the listed assets.

### Known Risks / Gotchas

| Risk | Required mitigation |
|---|---|
| Ruff edit schema/rules vary by installed version | Validate JSON and safe-fix metadata; skip unsupported capabilities; never fall back to whole-file fixing |
| Range-limited formatter expands a syntax unit | Validate whole candidate against original bytes; skip formatting when it cannot remain confined |
| A fix changes line counts before formatting | Map ranges through accepted edits; final original-snapshot validation remains authoritative |
| Unsafe changes exposed by rule configuration | Explicitly disable unsafe fixes and reject unsafe edit metadata |
| File deletion creates a diagnostic on an unchanged line | Keep whole-file correctness reporting; write confinement must not suppress such findings |
| Git diff recognizes a rename/copy as a new file | Inspect rename/copy-aware status first; skip detected moves/copies; exercise near-identical copies in tests |
| Dirty/concurrent work or a failed commit | Clean-state precondition and pre-write snapshot check; exact-path rollback only when ownership is provable |
| Parent/user config or `extend` leaves checkout | Resolve and pin configs inside root, detect cycles and symlink escape |
| Stop hook runs after task validation | Preserve review/checkpoint invalidation and final feature validation after edits; never claim an old HEAD was tested |
| Existing tests encode unsafe fallback | Replace those expectations deliberately; keep explicit file-mode coverage separate |
| Distributed prompts drift | Edit declared host sources then regenerate mirrors and run asset/contract checks |
| `--config` re-anchors path-based settings to the working directory | Run each Ruff child from its configuration's directory; nested per-file-ignore test started from the root |
| Hook killed at its 300 s timeout mid-write | `--deadline-s 120` in the hook; journal plus restore on the next apply; kill-mid-write test |
| Engine re-merge base is not an ancestor of HEAD | Ownership from `merge-base` or `scope_unavailable`; gates keep the engine base |
| CLI and engine drift onto different lint policy | One roster-derived `LintConfig`; `format_scope` forced to `changed-lines` in the CLI |

### External Dependencies

No new dependency or version bump. Reuse:

| Package / tool | Existing declaration | Purpose |
|---|---|---|
| Ruff | `packages/ai-parrot/pyproject.toml:903`, `ruff>=0.4` | JSON diagnostics/edit metadata and configured optional formatting |
| Black | `packages/ai-parrot/pyproject.toml:905`, `black>=24.0` | Repository-declared formatting |
| Click | `packages/ai-parrot/pyproject.toml:149`, `click>=8.1.7` | Existing SDD command mounting |
| Python standard library | Existing runtime | argparse, asyncio, difflib, json, pathlib, tomllib; no patch-application dependency |

The installed tools' help was inspected locally (Ruff 0.17.4); this is not a
minimum-version promise. Unsupported range/stdin/config capabilities must fail
closed with a skip and tool error. A version bump requires separate authorization.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | One Ruff fix batch; no iterative cleanup | Newly exposed findings remain reported | A separate requirement justifies bounded iterative fixing without widening ownership |
| M1 | Skip detected renamed/copied files and unsupported encodings | Some safe fixes are intentionally deferred | Proven source-path/encoding support is requested with its own tests |

Implement these limitations as adjacent explanatory comments; neither may trigger
a whole-file fallback. These are conservative limits, not hidden successful fixes.

## 8. Open Questions

- [x] Correct only the engine or all SDD write paths? — Carry-forward: cover engine,
  worker fallback, stop hook and closeout; otherwise the same churn returns later.
- [x] Is adding `ruff.toml` sufficient? — Carry-forward: no; require configuration
  and independently enforce edit confinement.
- [x] What happens when scope is unavailable? — Carry-forward: skip writes and
  report; never expand to the whole file.
- [x] How to handle fixes that also modify imports? — Carry-forward: reject the
  entire fix if any edit is outside the authorized original ranges.
- [x] Compatibility of explicit whole-file mode? — Design decision: preserve
  `format_scope="file"` as opt-in, apply it consistently to fixes and formatting,
  and keep it out of automatic CLI/worker/hook/closeout invocation.
- [x] Does this task change baseline QA policy? — Design decision: no; retain
  diagnostic/gate behavior and prevent unrelated automatic or prompted cleanup.
- No unresolved design blockers. The document remains draft for review.

## 9. Design Research Cross-Check

Status: skipped (direct user request with accepted conversation context; no accepted
brainstorm/proposal document or completed intake exists, so the optional independent
research precondition is not met). No independent design review is claimed.

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Lean Review: L1–L10 checked against the declared modules, source anchors, dependency
manifest and acceptance criteria. No new dependency, speculative service or
unowned implementation file; all R7 logic has regression coverage specified.

Authoring validation: frontmatter, all 24 MODIFY anchors (exact line and `grep -Fxc`
count), section/module coverage, and the repository's validation-contract parser
passed. The governing-decision query returned no governing entries. The consequence
render command timed out after 90 seconds without output; the read-only check also
timed out after 30 seconds (both exit 124). The gate is **not verified**.
Keep this spec in draft and rerun the consequence gate before approval. Local logs:
`artifacts/logs/FEAT-1025/spec-validation.log` and
`artifacts/logs/FEAT-1025-consequences-render.log` and
`artifacts/logs/FEAT-1025-consequences-check.log`.

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update with
  default diff confinement, config discovery, skipped reasons, shared CLI usage,
  whole-file opt-in, no-base migration and unchanged diagnostics/gate behavior.
- **API modules**: `parrot.flows.dev_loop.sdd_coder.lint`,
  `parrot.sdd.scripts.lint_scope`; document the explicit input extension on
  `parrot.flows.dev_loop.procs.run_bounded` alongside its existing contract.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-14 | Codex | Initial draft from the FieldSync report and verified SDD write paths |
