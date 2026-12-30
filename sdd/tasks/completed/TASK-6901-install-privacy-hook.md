# TASK-6901: Install a fail-closed privacy pre-commit hook

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6899
**Assigned-to**: unassigned

## Context

The existing post-event pruner intentionally ignores errors. A pre-commit inspection must propagate failures and inspect the committing checkout.

## Scope

**Ladder**: R7 · reuses `install` / `uninstall` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:96`. Does NOT Exist `render_privacy_block` (query: `git grep -n render_privacy_block -- packages/ai-parrot/src/parrot/sdd`) · est. ~45 LOC

- Parameterize markers and wire install and uninstall for pre-commit.
- Exercise coexistence, bypass conditions and real Git commit status.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py` | MODIFY | Parameterize markers and wire install and uninstall for pre-commit |
| `tests/sdd_scripts/test_install_hooks.py` | MODIFY | Exercise coexistence, bypass conditions and real Git commit status |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Use existing sys, pathlib.Path and subprocess, stdlib shlex.quote for shell quoting. Tests import `from scripts.sdd import install_hooks as install_hooks_mod` via the compatibility shim. The hook runs `-m parrot.sdd.scripts.check_sdd_privacy --staged`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:75` — `def _strip_block(text: str) -> str`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:93` — `def install(hooks: Path, block: str, events: tuple[str, ...]=HOOK_EVENTS) -> list[Path]`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:121` — `def uninstall(hooks: Path, events: tuple[str, ...]=HOOK_EVENTS) -> list[Path]`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:143` — `def main(argv: list[str] | None=None) -> int`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:62` — `def render_block(python: str, repo_root: Path) -> str`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:24` — `def hooks_dir(repo_root: Path) -> Path`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:33` — `def primary_checkout(repo_root: Path) -> Path`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:20` — `HOOK_EVENTS`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:18` — `MARKER_BEGIN`
- `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:19` — `MARKER_END`
- `tests/sdd_scripts/test_install_hooks.py:31` — `def hooks(tmp_path: Path) -> Path`
- `tests/sdd_scripts/test_install_hooks.py:38` — `def block(tmp_path: Path) -> str`
- `tests/sdd_scripts/test_install_hooks.py:135` — `def _git(args: list[str], cwd: Path) -> None`
- `tests/sdd_scripts/test_install_hooks.py:139` — `def _init_repo(root: Path) -> None`
- `tests/sdd_scripts/test_install_hooks.py:73` — `def test_install_preserves_other_blocks(hooks: Path, block: str) -> None`

### Does NOT Exist

- No render_privacy_block exists. The tracked .githooks file is not the active installation target.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_install_hooks.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#_strip_block",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#install",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#uninstall",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#render_block",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#hooks_dir",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#primary_checkout",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#HOOK_EVENTS",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#MARKER_BEGIN",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py#MARKER_END",
    "sym:tests/sdd_scripts/test_install_hooks.py#hooks",
    "sym:tests/sdd_scripts/test_install_hooks.py#block",
    "sym:tests/sdd_scripts/test_install_hooks.py#_git",
    "sym:tests/sdd_scripts/test_install_hooks.py#_init_repo",
    "sym:tests/sdd_scripts/test_install_hooks.py#test_install_preserves_other_blocks"
  ]
}
```

## Implementation Notes

TASK-6899 provides the check_sdd_privacy module invoked with --staged.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Parameterize marker matching, installation and removal with current defaults so the prune hooks remain independent.
2. Render a POSIX shell prefilter using root-anchored Git pathspecs. Distinguish a successful empty check from a failed inspection before launching Python.
3. Install twice and remove in temporary repositories. Commit from both primary and linked checkouts with warning-only, blocking, interpreter-missing, Git-failure and unrelated changes.

### `packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:75 · occurrences: 1 (grep -Fc)
# Anchor: def _strip_block(text: str) -> str:
# packages/ai-parrot/src/parrot/sdd/scripts/install_hooks.py:170 · occurrences: 1 (grep -Fc)
# Anchor:         block = render_block(sys.executable, primary_checkout(repo_root))
PRIVACY_MARKER_BEGIN: str = "# >>> sdd-privacy >>>"
PRIVACY_MARKER_END: str = "# <<< sdd-privacy <<<"

def render_privacy_block(python: str) -> str:
    """Render a blocking staged inspection in the committing worktree."""
    # FILL IN: AC11 quote the interpreter safely. Check staged destinations under
    # sdd, .parrot/research, artifacts/private and the exact terms file, including
    # replacements, initial commits and rename targets. A Git error blocks.
    # On a relevant change, a missing interpreter must block with recovery text
    # parrot sdd hooks install. Propagate nonzero inspection status. Never cd away.

# Extend _strip_block, install and uninstall with keyword-only parameters
# begin: str = MARKER_BEGIN, end: str = MARKER_END. Pass through all marker tests.
# Preserve existing bytes and executable modes, including other independent blocks.
# In main keep the three prune events. Use these additional calls in their own branches:
privacy = {"begin": PRIVACY_MARKER_BEGIN, "end": PRIVACY_MARKER_END}
# install branch
install(hooks, render_privacy_block(sys.executable), ("pre-commit",), **privacy)
# uninstall branch
uninstall(hooks, ("pre-commit",), **privacy)
```

**Why** — The existing post-event pruner intentionally ignores errors. A pre-commit inspection must propagate failures and inspect the committing checkout.

### `tests/sdd_scripts/test_install_hooks.py` (MODIFY)

```python
# tests/sdd_scripts/test_install_hooks.py:73 · occurrences: 1 (grep -Fc)
# Anchor: def test_install_preserves_other_blocks(hooks: Path, block: str) -> None:
def test_privacy_block_coexists_with_other_blocks(hooks: Path) -> None:
    """Installing twice and uninstalling preserves unrelated bytes."""
    # FILL IN: AC11 verify both marker pairs and surrounding content.

def test_missing_interpreter_blocks_protected_paths(tmp_path: Path) -> None:
    """A missing interpreter blocks protected destinations only."""
    # FILL IN: AC16 verify recovery command and unrelated skip.

def test_commit_with_private_term_is_blocked(tmp_path: Path) -> None:
    """Exercise installed hooks in the primary and linked checkout."""
    # FILL IN: AC11 verify warning-only success and fail-closed Git errors too.

def test_private_path_only_commit_is_blocked(tmp_path: Path) -> None:
    """Force-stage one synthetic terms or scratch file at a time."""
    # FILL IN: AC16 and AC18 compare hook and direct staged results without echoes.
```

**Why** — The existing post-event pruner intentionally ignores errors. A pre-commit inspection must propagate failures and inspect the committing checkout.

### FILL IN checklist

- [ ] `install_hooks.py` — Parameterize markers and wire install and uninstall for pre-commit. Check AC11, AC16, AC18 as applicable.
- [ ] `test_install_hooks.py` — Exercise coexistence, bypass conditions and real Git commit status. Check AC11, AC16, AC18 as applicable.

## Acceptance Criteria

Covers: AC11, AC16, AC18

- [ ] Prune behavior survives repeat install and removal. Other hook content stays byte-identical.
- [ ] Only a successful empty prefilter skips the interpreter. Protected changes fail on missing Python or Git failure.
- [ ] Both checkout types reject private-only commits without leaking their content. Warnings alone pass.

## Validation Commands

- `pytest tests/sdd_scripts/test_install_hooks.py -q`

## Test Specification

Install twice and remove in temporary repositories. Commit from both primary and linked checkouts with warning-only, blocking, interpreter-missing, Git-failure and unrelated changes. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6901
- Feature: private-sdd-research
- Implementation SHA: 157a52b9d3e0666cc6eff416b6b1b1d729cb0f18
- Closed at (UTC): 2026-12-30T02:40:55+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=unsandboxed host shell and package index access |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 346s · Tokens: n/a |
