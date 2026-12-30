# TASK-6890: Align native grants and verify sandbox boundaries

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6888, TASK-6889
**Assigned-to**: unassigned

## Context

The native filesystem policy and the shell-prefix inventory must consume the same validated paths as Bubblewrap.

## Scope

**Ladder**: R7 · reuses `experience_dirs` pattern — verified: `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:292`. Does NOT Exist `research_root` (query: `git grep -n research_root -- packages scripts`) · est. ~60 LOC

- Extend native_sandbox_settings and _prefix_writable_roots.
- Extend the exact linked bind list after experience.
- Check native grants, prefix roots and Bubblewrap together.
- Owner-approved extension: make experience_dirs refuse a redirected or non-directory component (.parrot or .parrot/experience), with no creation and no grant (issue:edc6dd089d47).

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | Extend native_sandbox_settings and _prefix_writable_roots |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | Owner-approved: validate components in experience_dirs only |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | Extend the exact linked bind list after experience |
| `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py` | MODIFY | Check native grants, prefix roots and Bubblewrap together |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Keep `from . import worktree_environment as _we` and the bare sibling fallback. Tests already import Path, pytest, policy and native.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:610` — `def native_sandbox_settings(cwd: Path, *, allowed_domains: Sequence[str]=(), include_sandbox: bool=True) -> dict[str, Any]`
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1127` — `def _prefix_writable_roots(cwd: Path) -> tuple[Path, ...]`
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:250` — `def _native_roots(cwd: Path) -> tuple[Path, Path, Path]`
- `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py:463` — `def test_linked_checkout_without_admin_dir_binds_nothing_extra(checkout: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, scratch_root: Path) -> None`
- `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py:48` — `def linked(tmp_path: Path) -> tuple[Path, Path]`
- `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py:87` — `def test_protected_argv_binds_experience(linked: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, scratch_root: Path) -> None`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:293` — `def experience_dirs(root: Path, git_dir: Path | None) -> tuple[Path, ...]`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:332` — `def _directory_components_valid(base: Path, path: Path, *, allow_missing: bool=False) -> bool`
- `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:439` — `def protected_argv(cwd: Path, argv: Sequence[str], *, derive_pythonpath: bool=False) -> list[str]`

### Does NOT Exist

- No separate native resolver is available. The dev-loop modules forward to the SDD implementations.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#experience_dirs",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#native_sandbox_settings",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#_prefix_writable_roots",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#_native_roots",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py#test_linked_checkout_without_admin_dir_binds_nothing_extra",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py#linked",
    "sym:packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py#test_protected_argv_binds_experience",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#protected_argv"
  ]
}
```

## Implementation Notes

TASK-6888 defines research_dirs and adds the worktree test cases. TASK-6889 adds the protected_argv bind asserted by both test suites.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Extend both lists through the existing _we import so neither caller reconstructs the grant.
2. Update exact bind expectations without loosening unrelated denials.
3. Redirect each component to a sibling, an external path and a dangling target. Check all three outputs and the target filesystem.

### `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` (MODIFY)

```python
# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:627 · occurrences: 1 (grep -Fc)
# Anchor: allow_paths.extend(_we.experience_dirs(root, git_dir))
# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1136 · occurrences: 1 (grep -Fc)
# Anchor: _canonical(primary / ".parrot" / "experience"),
# AFTER allow_paths.extend for experience
    allow_paths.extend(_we.research_dirs(root, git_dir))
# AFTER the experience tuple element in _prefix_writable_roots
        *_we.research_dirs(worktree, git_dir),
```

**Why** — The native filesystem policy and the shell-prefix inventory must consume the same validated paths as Bubblewrap.

### `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py:474 · occurrences: 1 (grep -Fc)
# Anchor: (env.parent / ".parrot" / "experience").resolve(),
# AFTER the experience entry in the existing valid common-directory fixture
        (env.parent / ".parrot" / "research").resolve(),
# FILL IN: AC2 distinguish a missing administration bind from missing Git metadata.
```

**Why** — An external worktree may lack an administration bind and still have a valid common Git directory.

### `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py` (MODIFY)

```python
# packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py:87 · occurrences: 1 (grep -Fc)
# Anchor: def test_protected_argv_binds_experience(
# Extend test_protected_argv_binds_experience after the experience entry
        (main / ".parrot" / "research").resolve(),

def test_native_settings_allow_research_root(linked: tuple[Path, Path]) -> None:
    """Only the validated path joins allowWrite."""
    feature, main = linked
    # FILL IN: AC2 inspect sandbox.filesystem.allowWrite and the prefix inventory delta.

def test_redirected_research_is_never_writable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirection cannot grant access or create a missing descendant."""
    # FILL IN: AC2 and AC18 build each unsafe layout before invoking any sandbox helper.
    # Compare exact --bind pairs, allowWrite and added prefix entries against the baseline.
```

**Why** — The linked fixture returns feature first. Existing prefix entries include primary for policy checks, so check the change in that inventory separately from actual write permissions.

### `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` (MODIFY, owner-approved)

In experience_dirs, check the literal path `primary / EXPERIENCE_PLANE_DIR` with `_directory_components_valid(primary, ..., allow_missing=True)` before resolving or creating it, and return `()` when it is unsafe or the check raises OSError. Never raise. Keep the existing normal-layout behaviour and test_experience_dirs_contract. Add tests for .parrot and .parrot/experience redirected to a sibling, an external path and a dangling target: no grant and nothing created at the target. Change no other function in this file.

### FILL IN checklist

- [ ] `test_worktree_environment.py` — Extend the exact linked bind list after experience. Check AC2, AC18 as applicable.
- [ ] `test_native_claude_sandbox.py` — Check native grants, prefix roots and Bubblewrap together. Check AC2, AC18 as applicable.

## Acceptance Criteria

Covers: AC2, AC18

- [ ] All three consumers agree on the validated grant.
- [ ] Unsafe components yield no additional grant or creation. Existing read-only and scratch policies are unchanged.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py -q`

## Test Specification

Redirect each component to a sibling, an external path and a dangling target. Check all three outputs and the target filesystem. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6890
- Feature: private-sdd-research
- Implementation SHA: 31943520d00031cbcaa12339e9b507fbb9a1ad90
- Closed at (UTC): 2026-12-30T10:22:27+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 232s · Tokens: n/a |
