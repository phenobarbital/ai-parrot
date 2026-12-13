---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [sdd, agy, pythonpath, worktrees, permissions]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/agy-compatibility.md
  api_modules:
    - parrot.sdd.scripts.worktree_environment
    - parrot.sdd.scripts.agy_permissions
---

# Feature Specification: Scoped Python Source Overrides for AGY

**Feature ID**: FEAT-927
**Date**: 2026-12-01
**Author**: Jesus Lara / Codex
**Status**: approved
**Target version**: Next development release; release number unassigned

## 1. Motivation & Business Requirements

### Problem Statement

The interactive AGY SDD hook prefixes every eligible shell command with an absolute,
sorted list of all `packages/*/src` directories. This turns routine SDD permission
prompts into several kilobytes of paths and obscures the actual executable and arguments.
The rewrite applies even to commands that do not import repository Python code.

The source override exists for a valid reason: shared editable installations resolve
to the primary checkout, so worktree execution needs an explicit choice of source tree.
However, CLI discovery uses `PATH`; adding a distribution's source directory to
`PYTHONPATH` neither installs its console scripts nor means that command needs it.
Source selection must describe Python imports, including dependencies, rather than
enumerating every distribution that might expose a CLI.

The permission checker separately evaluates the original command. A `$WT` path is
opaque to it, and `cd "$WT"` can make the working directory unknown. The resulting
prompt can show the expanded source prefix alongside a warning about the original
variable, and can incorrectly describe an unknown directory as outside the workspace.

### Goals

- Avoid automatic source overrides for positively identified commands that do not
  execute repository Python code.
- Give audited SDD metadata commands only the core source override they need.
- Honor explicit per-command `PYTHONPATH` as the caller's source scope, without
  silently adding every package or changing assignment precedence.
- Preserve a conservative workspace-wide fallback for unscoped Python execution
  whose runtime imports cannot be determined safely.
- Preserve permission decisions, shared-environment protections and worktree correctness.
- Distinguish unresolved paths from paths known to be outside the workspace.

### Non-Goals (explicitly out of scope)

- Installing dependencies, creating console scripts, editing `.pth` files or running `uv sync`.
- Static import-graph inference, Git-diff-based dependency selection or runtime import tracing.
- Changing the environment owned by the SDD test runner, unattended Bubblewrap execution,
  Claude/Codex hooks, or the managed AGY allow-rule list.
- Evaluating arbitrary shell variables or substitutions to obtain permission approval.
- Guaranteeing whole-worktree imports when the caller deliberately requests a partial scope.

## 2. Architectural Design

### Overview

Replace the unconditional interactive prefix with a bounded source-scope decision in
`worktree_environment.py`. Keep source selection separate from authorization: a
`core` or `none` selection never implies permission to execute a command.

The first release uses explicit scope rather than guessing dependencies from the
test filename or changed files. Unchanged dependencies are still available through
the installed environment. A caller selecting only one package accepts that other
packages may resolve to the primary checkout; validation needing all worktree
sources uses the workspace fallback or the SDD test runner.

#### Scope policy, in precedence order

| Condition | Scope | Interactive behavior |
|---|---|---|
| A supported simple command has a leading `PYTHONPATH=...`, including `env PYTHONPATH=...` | `explicit` | Preserve command bytes; no automatic prefix. The permission checker still validates it. |
| A supported simple command, or a supported compound consisting entirely of non-repository commands, is in the table below | `none` | Preserve command bytes and inherited environment. |
| A supported simple command matches an audited core CLI prefix below | `core` | Prepend only `<checkout>/packages/ai-parrot/src`, when present. |
| Other supported simple commands, including generic Python/pytest and unknown executables | `workspace` | Retain the current sorted `packages/*/src` fallback. |
| Compound or unsupported shell syntax whose execution environment cannot be scoped safely | `opaque` | No automatic rewrite; retain policy denials and require interactive confirmation with an actionable explanation. |

`explicit` means a syntactic per-invocation assignment, not a value inherited by
the hook process. The hook launcher itself sets `PYTHONPATH` to load its code;
that environment must never be mistaken for the user's declared command scope.
Empty explicit assignments are preserved too: they intentionally disable the
override. Existing permission classification of their values remains separate.

The initial `none` table is exactly: `git`, `gh`, `rg`, `grep`, `cat`, `ls`, `pwd`,
`head`, `tail`, `wc`, `find`, `sed`, `jq`, `sort`, `uniq`, `cut`, `tr`, `diff`,
`file`, `stat`, `tree`, `echo`, `printf`, `basename`, `dirname`, `realpath`,
`readlink`, `test`, `which`, `nl`, `comm`, `du`, `date`, `mkdir`, `black`, `ruff`.
This describes the direct tool's import needs, not every subprocess it might
launch: Git hooks and `find -exec`, for example, retain their own execution
contracts and existing permission checks. Arbitrary executable names and future
tools are not assumed to be non-Python.

The initial `core` prefixes are exactly:

- `parrot sdd status`
- `parrot sdd docs parse`, `parrot sdd docs taxonomy`, `parrot sdd docs resolve-flow`
- `parrot sdd spec existing-feature-id`
- `parrot sdd ids reserve`, `parrot sdd ids check`, `parrot sdd ids ledger`
- `parrot sdd tests select` (only its CLI bootstrap; the runner owns child environments)

Prefix matching is on complete argv tokens. Options/arguments after the prefix
do not grant additional permission; `_policy` remains authoritative. Other
`parrot sdd` verbs, `parrot agent`, `wikitoolkit`, provider CLIs, `python -c`,
scripts, `python -m ...`, `pytest`, and custom executables take the workspace
fallback unless explicitly scoped. Do not blanket-classify `parrot sdd` as core:
dispatch, launch and extension-loading verbs can execute code in other packages.

Both primary and linked checkouts use this policy. A primary checkout is not
proof that its active environment has editable installs pointing to it. Missing
core/source directories produce no rewrite, preserving foreign-repository use.

#### Supported shell boundary

The classifier uses stdlib lexical parsing and never executes shell text. It
supports one simple command, leading assignments, ordinary quoted words, literal
executable paths (classify by basename), and trailing file-descriptor redirections.
It also recognizes `env` followed only by assignments before that simple command.
Leading `env` options, wrappers such as `timeout`/`uv run`, command substitutions,
backticks, heredocs, shell control operators, functions, multiline input and
malformed quoting are `opaque` in v1. Quoted punctuation is data, not an operator.
Do not use the guard's permissive recovery lexer to prove a command is simple.

One bounded compound exception avoids new prompts for routine shell work: a chain
of literal commands from the `none` table separated only by `&&`, `||` or `;`
also selects `none`, provided it contains no assignments, substitutions, shell
state changes or other control syntax. Preserve it unchanged and let the existing
policy check each command. For example, `git status && rg pattern packages` needs
neither an import override nor an additional scope-confirmation reason.

All original bytes remain intact. For `core`/`workspace`, attach a literal
assignment before the command (or immediately after a leading literal `env`
token); never reconstruct its argv, redirects or quoted strings. A rewrite must
affect the executable rather than only an earlier assignment, `cd`, or activation
command. `source ... && pytest ...` is intentionally opaque: guidance recommends
one invocation with a literal `Cwd` and the installed executable's absolute path.

An opaque command receives `force_ask` with the reason:
`automatic Python source scope is unresolved; use one command with a literal Cwd and explicit PYTHONPATH`.
The user may still authorize its exact unmodified shell semantics interactively.
This is not a claim that the command executes Python or escapes the workspace.
Existing destructive-command denials always take precedence.

#### Source rendering and scope ownership

- Automatic roots are canonical existing directories under the selected checkout;
  reject symlink escapes rather than injecting external code. Sort and deduplicate
  automatic roots deterministically. Keep the existing inherited `PYTHONPATH`
  suffix after automatic roots, with no additional empty path component.
- Preserve an explicit assignment exactly, including order and duplicates. Never
  silently widen it, normalize away a meaningful entry, or append another assignment.
- A repeated hook invocation over a rewritten simple command sees its explicit
  assignment and returns no further rewrite.
- No setting is added to `settings.json`, no persisted allow-rule is generated
  from the path prefix, and no new environment-variable configuration is introduced.
- Do not infer the effective checkout from `$WT`, a test operand, or an external
  `--worktree` flag. The active AGY workspace remains the environment guard's
  boundary. Other worktrees must use an appropriate workspace and literal `Cwd`.
- `select_tests._worktree_env()` continues to construct the full test child's
  environment from its selected worktree. A short core CLI prefix must not narrow
  its child environment or weaken validation against changed satellite packages.

#### Permission diagnostics

`_resolve()` continues treating arbitrary variables as opaque. `_segment_risk()`
must report `the working directory is unresolved; use a literal Cwd` when
`ctx.cwd is None`, and reserve `outside the workspace` for a resolved external path.
The original-command path warning retains the offending token, such as
`PYTHONPATH entry $WT/packages/ai-parrot/src is built from a shell variable`.
Do not resolve `$WT` from the hook environment or authorize it through substitution.

Preserve `deny > force_ask > ask` merging and original-command checking. The
environment guard may add its opaque-scope explanation but never replace a
stronger permission reason. A generated prefix is not evidence that the original
command's unresolved path has become safe.

### Component Diagram

```text
AGY payload ──→ original-command permission policy ────────────────┐
            └→ shared-environment / workspace guard              │
                 └→ interactive scope classifier → rewrite ─────┤
                                            merged verdict ←────┘
```

### Integration Points

| Existing component | Integration | Contract |
|---|---|---|
| `agy_verdict` | Replace final interactive rewrite branch | File tools and unattended Bubblewrap branch retain their behavior. |
| `_literal_pythonpath` | Add optional selected roots | Existing no-selection behavior remains workspace-wide. |
| `agy_permissions._merge` | Accept guard `force_ask` | Existing priority and overwrite rules remain intact. |
| `_segment_risk` | Separate unknown and external Cwd | Same permission strength, more accurate reason. |
| `select_tests._worktree_env` | Regression coverage only | Child test execution remains workspace-wide. |

### Data Models and New Public Interfaces

No persisted data model or public CLI is added. Private helpers return a `Literal`
scope and immutable path tuples. These hook modules remain stdlib-only; no new
Pydantic dependency or heavyweight runtime import is introduced into their bootstrap.
The AGY verdict's decision type expands to include its already-supported hook
decision `force_ask`.

## 3. Module Breakdown

### Delegation-eligible modules

| Module | Eligible? | Decided contracts | Why not |
|---|---|---|---|
| M1: scoped interactive rewriting | no | Scope table and helper signatures below | Shell token boundaries and preservation require principal review. |
| M2: permission diagnostics | yes | Unknown Cwd reason; unchanged decision precedence | — |
| M3: regression tests and guidance | yes | Explicit test matrix and documented scope limits | — |

### Module 1: Interactive source selection

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py`
- **Responsibility**: Classify supported shell invocations, render selected roots,
  preserve explicit assignments, and leave opaque commands unmodified.
- **Depends on**: Existing `repository_paths`, `_agy_checkout`, `_agy_command_policy`.
- **Interface Skeleton** (new unless marked verified; signatures and docstrings only):

```python
def _agy_pythonpath_scope(command: str) -> Literal["none", "core", "workspace", "explicit", "opaque"]:
    """Classify one invocation without evaluating shell text or authorizing execution."""

def _agy_source_roots(checkout: Path, scope: Literal["core", "workspace"]) -> tuple[Path, ...]:
    """Return sorted contained source roots; raise ValueError on a symlink escape."""

# Extends existing signature; verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:1093
def _literal_pythonpath(checkout: Path, *, sources: Sequence[Path] | None = None) -> str | None:
    """Render selected source roots; None selects the existing workspace-wide behavior."""

# Existing parameters preserved; verified: packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:1133
def agy_verdict(
    payload: dict[str, Any], *, root: Path, backend: str, unattended: bool
) -> tuple[Literal["deny", "force_ask", "ask"], str, dict[str, str] | None]:
    """Apply existing guards, then bounded interactive source selection or unattended wrapping."""
```

### Module 2: Accurate permission explanations

- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py`
- **Responsibility**: Distinguish unknown Cwd from confirmed escape; preserve
  original path warnings and merge precedence with the new guard decision.
- **Depends on**: M1's `agy_verdict` decision vocabulary.
- **Interface Skeleton**:

```python
# verified: packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py:1227
def _segment_risk(ctx: _Context, segment: _Segment) -> str | None:
    """Report original-command risk, distinguishing unresolved and external directories."""

# verified: packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py:1394
def _merge(policy: Decision, verdict: Decision) -> Decision:
    """Keep deny > force_ask > ask and retain the strongest original permission reason."""
```

### Module 3: Regression evidence and guidance

- **Paths**: `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py`,
  `packages/ai-parrot/tests/sdd/test_agy_permissions.py`,
  `docs/sdd/AGY.md`, `wiki/sdd-tooling/sdd/agy-compatibility.md`.
- **Responsibility**: Exercise source provenance and real subprocess environment
  behavior; document supported invocations and fallback limits.
- **Depends on**: M1 and M2 for final assertions; fixture preparation is independent.
- **Interface Skeleton** (new test entry points; documentation has no runtime API):

```python
def test_agy_source_scope_matrix(tmp_path: Path) -> None:
    """Cover explicit, none, core, workspace and opaque scopes with many package roots."""

def test_agy_scoped_import_provenance(tmp_path: Path) -> None:
    """Execute a child interpreter against distinct primary/worktree module sentinels."""

def test_agy_unknown_cwd_is_not_reported_as_outside(ws: Path) -> None:
    """Keep force_ask while distinguishing unresolved variables from proven escapes."""
```

## 4. Test Specification

### Unit Tests

| Case | Expected evidence |
|---|---|
| `git status`, `rg ...`, `ruff check ...`, `black ...` | No overwrite, even with 30 source roots. |
| `git status && rg pattern packages` | No overwrite or new scope-related confirmation; original permission checks still run. |
| Audited core CLI prefixes | Only the core source directory is prepended. |
| `parrot sdd launch ...`, `python -c ...`, `pytest ...`, custom executable | Workspace fallback, not an invented minimal dependency set. |
| Literal explicit single/multiple/empty `PYTHONPATH` | Byte-for-byte preservation, including `env` form and order. |
| `env OTHER=value parrot sdd docs resolve-flow` | Generated assignment reaches the CLI; existing env and quoting preserved. |
| Root directories containing spaces or shell metacharacters | Literal safe quoting; no expansion/execution of path contents. |
| Rewritten command passed through the hook again | No duplicate prefix. |
| Main vs linked checkout; foreign repo without package roots | Same scope rules; missing source roots cause no rewrite. |
| `$WT`, `${WT}`, command substitution, heredoc, wrappers, compound activation/CD | Opaque text never evaluated or blindly rewritten; confirmation reason is actionable. |
| `echo 'pytest; python -c x'` | Quoted contents do not classify as a Python invocation or compound. |
| Unknown Cwd vs literal external Cwd | Distinct reasons with existing permission strength. |
| Symlink source root escaping checkout | Denied, no rewrite. |
| Shared-env mutation, destructive command, external file write | Existing deny behavior retained regardless of scope. |
| Unattended/non-AGY paths | Existing wrapper and file-containment behavior retained. |

### Integration Tests

1. Use distinct primary/worktree fixtures with a core package and two satellites;
   launch a real child interpreter with controlled search paths. Explicit scope
   selects the requested worktree package while another installed dependency
   remains importable. Workspace scope selects both worktree satellites. Check
   module `__file__` and sentinel values, not just generated strings.
2. Exercise a regular package extended with `pkgutil.extend_path` and an implicit
   namespace contribution, matching the repository's mixed namespace structure.
3. Execute a fake core console script through the rewritten command, verifying
   the executable remains discoverable through `PATH`, selected imports come from
   core, exit status is preserved, and redirections retain their semantics.
4. Feed a complete AGY payload through `evaluate` and `_render`: verify the
   original risky command still yields `force_ask`/`deny` after source selection;
   do not test only the lower-level classifier.
5. Call `select_tests._worktree_env` with a core-only inherited prefix and verify
   it still prepends all selected worktree sources for its child, including a
   changed satellite. No modification of that runner is authorized by this spec.

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py
- packages/ai-parrot/tests/sdd/test_agy_permissions.py
markers: none

### Test Data / Fixtures

Reuse the existing pool-worktree `checkout` fixture and AGY `_agy` / `_payload`
helpers. Add temporary source trees and subprocess sentinels; no real providers,
network access, package installs or mutation of the shared `.venv` are required.
Store test logs in `artifacts/logs/FEAT-927/`.

## 5. Acceptance Criteria

- [ ] Every `none` invocation receives no automatic source prefix.
- [ ] Every audited metadata invocation uses only core, irrespective of satellite count.
- [ ] An explicit per-command scope is never widened or reordered by the hook.
- [ ] Unscoped arbitrary Python execution retains a documented workspace fallback.
- [ ] No scope is inferred solely from a test operand or changed-package list.
- [ ] Executed subprocess tests demonstrate the declared import provenance.
- [ ] Opaque shell text is never evaluated or rewritten as if it were a simple command.
- [ ] Unknown directories are not described as confirmed workspace escapes.
- [ ] Source classification never auto-approves a command or weakens a denial.
- [ ] Unattended Bubblewrap, shared-env protections, Claude hooks and runner-owned
  workspace-wide child environments retain regression coverage and behavior.
- [ ] Both validation files pass; the changed Python files pass Black and Ruff.
- [ ] Documentation declared in §10 describes scope ownership and the fallback.
- [ ] With 30 fixture packages, core commands contain exactly one automatic source
  root and non-repository commands contain zero; tests use counts rather than timing.

## 6. Codebase Contract

Verified against base commit `70709cbbf5a7208794fb431dfbbe5363953c5c86`.
Line anchors must be rechecked during task decomposition.

### Verified Imports

```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:9-19
import os
from pathlib import Path
import shlex
from typing import Any, Literal, Sequence

# packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py:40-41
from parrot.sdd.scripts import dangerous_actions
from parrot.sdd.scripts import worktree_environment

# packages/ai-parrot/tests/sdd/test_agy_permissions.py:20
from parrot.sdd.scripts import agy_permissions
```

### Existing Signatures and Integration Points

| Symbol / resource | Verified location | Relevant contract |
|---|---|---|
| `repository_paths(cwd: Path) -> tuple[Path, Path \| None]` | `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:55` | Checkout and common Git directory discovery. |
| `_agy_checkout(payload: dict[str, Any], root: Path) -> Path` | Same file:1003 | Exactly one workspace, belonging to the expected checkout. |
| `_agy_command_policy(cwd: Path, command: str) -> None` | Same file:1033 | Shared-environment mutation guard, retained before classification. |
| `_literal_pythonpath(checkout: Path) -> str \| None` | Same file:1093 | Current full-source prefix plus inherited suffix. |
| `agy_verdict(...)` | Same file:1133 | Current return is `tuple[Literal["deny", "ask"], str, dict[str, str] \| None]`; §3 extends it. |
| `_Segment` | `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py:157` | `argv: list[str]`, `env: list[str]`, `redirects: list[tuple[str, str]]`. |
| `_segments(text: str) -> list[_Segment]` | Same file:339 | Policy lexer; does not preserve spans for rewriting. |
| `_resolve(ctx: _Context, token: str) -> tuple[str \| None, str \| None]` | Same file:573 | Arbitrary variables are opaque. |
| `evaluate(payload: dict[str, Any], *, root: Path \| None) -> Decision` | Same file:1363 | Original-command policy then environment verdict merge. |
| `_merge(policy: Decision, verdict: Decision) -> Decision` | Same file:1394 | Rank precedence and overwrite retention. |
| `_worktree_env(worktree: Path) -> dict[str, str]` | `packages/ai-parrot/src/parrot/sdd/scripts/select_tests.py:203` | Full-source child environment; regression reference, no edit. |
| Console entry points | `packages/ai-parrot/pyproject.toml:213` | `parrot = "parrot.launcher:main_parrot"`; `wikitoolkit` has its own entry. |
| Lazy CLI routing | `packages/ai-parrot/src/parrot/cli/__init__.py:19` | `LazyGroup` loads selected command modules on demand. |
| SDD metadata mounts | `packages/ai-parrot/src/parrot/sdd/cli.py:295` | IDs/spec/docs/tests routes map to core packaged helpers. |
| Namespace extension | `packages/ai-parrot/src/parrot/__init__.py:13` | Core uses `pkgutil.extend_path`; do not assume all roots are implicit namespaces. |

### Does NOT Exist (Anti-Hallucination)

- `_agy_pythonpath_scope` and `_agy_source_roots` are proposed helpers, not existing APIs.
- No per-command source-scope field exists in the AGY payload; do not invent one.
- `PYTHONPATH` does not expose console commands; installed scripts use `PATH`.
- The existing permission parser does not resolve arbitrary `$WT` assignments.
- There is no source-span-preserving command rewriter in the inspected guard.

### Edit Sites (Blueprint Anchors)

Only these six files are implementation targets. Occurrences below were checked
against the base commit; tests may append after the named fixture/test area.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | `def _literal_pythonpath(checkout: Path) -> str \| None:` | same path:1093 | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py` | MODIFY | `def _segment_risk(ctx: _Context, segment: _Segment) -> str \| None:` | same path:1227 | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | `def test_worktree_env_agy_verdict_rewrite(tmp_path: Path) -> None:` | same path:1791 | 1 |
| `packages/ai-parrot/tests/sdd/test_agy_permissions.py` | MODIFY | `def test_cwd_argument_outside_workspace(ws: Path, tmp_path: Path) -> None:` | same path:384 | 1 |
| `docs/sdd/AGY.md` | MODIFY | `### 2. Worktree commands across fresh shells` | same path:26 | 1 |
| `wiki/sdd-tooling/sdd/agy-compatibility.md` | MODIFY | `## Gotchas` | same path:56 | 1 |

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Preserve stdlib-only hook bootstrap and existing pure decision tuples.
- Keep scope classification private to `worktree_environment`; do not import
  `agy_permissions` back into it and introduce a circular import.
- Classification may inspect tokens, but rewriting must retain the original
  command text. Add only the required environment assignment at a verified boundary.
- Keep `_policy` and shared-environment mutation checks independent of scope.
- No dependencies or lockfile changes. Use installed Black, Ruff and pytest.

### Known Risks / Gotchas

- A partial source scope can mix branches. This is explicit behavior, not a claim
  of full isolation; use the fallback or runner-owned environment for full validation.
- An entry point can load plugins or invoke other commands. Only the finite audited
  metadata table receives automatic core scope; extending it requires provenance tests.
- Installed distribution metadata, entry points and compiled extensions are not
  rebuilt by `PYTHONPATH`. This feature cannot repair missing dependencies or stale binaries.
- `python -I`/`-E` can ignore `PYTHONPATH`; the scope policy must not claim import
  isolation in those modes. Document that callers must avoid them when requiring overrides.
- Existing explicit assignment semantics may intentionally override inherited
  values. Preserve them; do not append another assignment after the caller's value.
- Compound commands will require confirmation until expressed as supported single
  invocations. This bounded first release avoids incorrect environment propagation.
- AGY UI rendering is external. Deterministic acceptance verifies hook payloads
  and real shell execution, without claiming a particular CLI version's UI was tested.

### Specification Validation Status

Frontmatter, taxonomy, all six edit anchors and referenced validation paths were
checked during authoring. The wiki service's read-only consequence evaluation
reported no conflicts. Both CLI render entry points exceeded a 60-second bound
without output; generated-section freshness remains unverified. Keep this spec
in draft and rerun the render/check gate before approving it. This is a tooling
limitation, not a passed publication/approval gate.

### External Dependencies

None added. Existing stdlib guard utilities and installed project test tools suffice.

## Worktree Strategy

- **Isolation**: One feature worktree for this spec; task sub-worktrees are managed
  by the SDD engine.
- **Dependency graph**: M2 integrates M1's expanded verdict vocabulary; M3 final
  validation depends on both. Test fixtures and documentation drafting can proceed
  independently of implementation.
- **Shared files**: Each production module has one owner. M3 owns both test files
  and documentation; tasks touching the same file must be coordinated.
- **Exclusive resources**: None; no shared environment, lockfile or database mutation.
- **Cross-feature dependencies**: FEAT-847's existing AGY guard is already on `dev`.

## 8. Open Questions

- [x] Does every CLI invocation need every package source root? — No; CLI discovery
  uses `PATH`, while source overrides govern Python imports.
- [x] How is a minimal scope chosen? — Explicit caller scope or the finite audited
  core metadata table; arbitrary Python execution uses a conservative fallback.
- [x] Should this release infer imported dependencies from changed files? — No;
  this does not prove runtime imports, plugins or test fixture requirements.
- [x] Are unknown variables trusted? — No; preserve confirmation and improve wording.
- [x] Are unattended and test-runner environments narrowed? — No; retain their
  existing full-worktree execution contracts.
- [ ] Release version assignment — Owner: maintainer; scheduling only, does not block design.

## 9. Design Research Cross-Check

Status: skipped (direct conversation input; no accepted brainstorm/proposal or
completed intake artifact exists, so the optional independent-research prerequisites
are not met). No independent reviewer result is claimed.

| # | Suggestion | Disposition | Reason | Landed in |
|---|---|---|---|---|

## 10. Documentation

- **Policy**: required.
- **Pages**: `wiki/sdd-tooling/sdd/agy-compatibility.md` — update with scope examples,
  fallback behavior, the distinction between `PATH` and `PYTHONPATH`, and branch-mixing limits.
- **Host guide**: `docs/sdd/AGY.md` — update the fresh-shell guidance to prefer literal
  `Cwd` and one executable invocation; show explicit source scopes and explain why
  `$WT` and compound commands can still require confirmation.
- **API modules**: `parrot.sdd.scripts.worktree_environment`,
  `parrot.sdd.scripts.agy_permissions`; document helper contracts and decision semantics.
- Examples must show literal illustrative paths and clarify that adding sources
  does not install a CLI or its third-party dependencies. Do not recommend persisting
  a workspace-sized `PYTHONPATH` prefix as an allow-rule.

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara / Codex | Initial draft from the AGY PYTHONPATH investigation. |
