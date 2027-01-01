# TASK-7014: One `<NNN>` predicate, one partition rule, one ignored-file discovery

**Feature**: FEAT-1107 — sdd-coder engine and SDD script fixes (ledger group 9)
**Spec**: `sdd/specs/sdd-coder-engine-fixes-9.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S
**Depends-on**: TASK-7010
**Assigned-to**: unassigned
**Discovered-from**: `issue:ff5470cf6f44`

## Context

FEAT-1085 left three duplications around the `<NNN>` placeholder (spec Module 5):

1. `_candidate_matches_pattern` repeats the body of `matches_declared_path`.
2. `match_declared_paths` treats an invalid placeholder (`m/<NNN>/x.sql`) as an **exact** path, while
   `partition_declared_paths` puts it in the **placeholder** list — its "parent directory" `m/<NNN>` would
   then be passed to git.
3. `engine._ignored_declared_paths` and `recovery._ignored_declared` are copies that differ only in the git
   runner they call.

## Scope

**Ladder**: R7 · reuses `is_declared_path` (`fidelity.py:191`) · est. 30 LOC

- `matches_declared_path` delegates to `_candidate_matches_pattern`.
- `partition_declared_paths` uses the same validity rule as `match_declared_paths`.
- New `fidelity.ignored_declared_paths(declared, list_ignored)`; the two existing functions become thin
  wrappers that supply their git runner. Their names, signatures and call sites do not change.

**NOT in scope**: limiting the listing of a root-level placeholder (deferred in the spec); `check_fidelity`;
`match_declared_paths`; any caller of the two wrappers.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | delegate, partition rule, shared discovery |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | MODIFY | `_ignored_declared_paths` becomes a wrapper |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py` | MODIFY | `_ignored_declared` becomes a wrapper |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py` | MODIFY | tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
# fidelity.py line 9 after TASK-7010: from typing import Collection, Dict, List, Optional, Sequence, Tuple
#   -> add Awaitable and Callable to that line. `posixpath` and `re` are already imported (lines 7-8).
# engine.py imports from fidelity in a multi-line block starting at line 99 (names include is_declared_path,
#   partition_declared_paths); `posixpath` is imported at module level.
# recovery.py:39: from parrot.flows.dev_loop.sdd_coder.fidelity import is_declared_path, partition_declared_paths
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:37` — `def has_path_placeholder(path: str) -> bool:`
- `fidelity.py:42` — `def validate_path_placeholder(path: str) -> Optional[str]:` (`None` when valid).
- `fidelity.py:60` — `def _compile_placeholder(declared: str) -> Optional[Tuple[str, re.Pattern[str]]]:` (`None` for a non-placeholder or an invalid placeholder; else `(parent_dir, filename_pattern)`).
- `fidelity.py:76` — `def matches_declared_path(declared: str, candidate: str) -> bool:`
- `fidelity.py:91` — `def _candidate_matches_pattern(candidate: str, parent: str, pattern: re.Pattern[str]) -> bool:`
- `fidelity.py:182` — `def partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]:` returns `(exact, placeholders)`.
- `fidelity.py:191` — `def is_declared_path(path: str, declared: Sequence[str]) -> bool:`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:355` — `async def _git(*args: str, cwd: str) -> Tuple[int, str, str]:`
- `engine.py:369` — `async def _ignored_declared_paths(declared: List[str], *, cwd: str) -> List[str]:` (callers: `engine.py:4845`, `engine.py:4951`). It runs `_git("ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *pathspecs, cwd=cwd)` and splits stdout on `"\0"`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py:128` — `async def _git_bytes(args: Sequence[str], cwd: str, *, cap: int = MAX_BLOB_BYTES, env_extra: Optional[Dict[str, str]] = None) -> bytes:`
- `recovery.py:54` — `_LITERAL_PATHSPECS: Dict[str, str] = {"GIT_LITERAL_PATHSPECS": "1"}`; `recovery.py:158` — `def _split_nul(raw: bytes) -> List[str]:`
- `recovery.py:181` — `async def _ignored_declared(path: str, declared: Sequence[str]) -> List[str]:` (callers: `recovery.py:235`, `recovery.py:589`). It runs `_git_bytes(["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *pathspecs], path, env_extra=_LITERAL_PATHSPECS)`.

### Does NOT Exist

- `fidelity.ignored_declared_paths` — this task creates it.
- A shared git runner in `fidelity.py` — the module must not run git for this; the caller passes the runner.
- `partition_declared_paths(..., strict=)` — no extra argument.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#matches_declared_path",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#_candidate_matches_pattern",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#partition_declared_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py#is_declared_path",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py#_ignored_declared_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py#_ignored_declared"
  ]
}
```

## Implementation Blueprint

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`

```python
# 1. typing import: add Awaitable, Callable.

# 2. matches_declared_path — keep the signature and docstring, replace the body with:
    compiled = _compile_placeholder(declared)
    if compiled is None:
        return declared == candidate
    return _candidate_matches_pattern(candidate, *compiled)
# `_candidate_matches_pattern` is defined below it in the file; that is fine (resolved at call time).

# 3. partition_declared_paths — anchor
#    `        (placeholders if has_path_placeholder(path) else exact).append(path)`
#    (verified: fidelity.py:187, occurrences: 1) becomes:
        valid = has_path_placeholder(path) and validate_path_placeholder(path) is None
        (placeholders if valid else exact).append(path)
#    and extend its docstring: "An invalid placeholder is exact, as in ``match_declared_paths``."

# 4. AFTER `is_declared_path` insert:
async def ignored_declared_paths(
    declared: Sequence[str], list_ignored: Callable[[List[str]], Awaitable[List[str]]]
) -> List[str]:
    """Ignored, untracked files matching ``declared`` — exact paths and ``<NNN>`` placeholders.

    ``list_ignored(pathspecs)`` runs the caller's ``git ls-files --others --ignored --exclude-standard`` and
    returns repo-relative paths. Exact paths are passed as given; a placeholder declaration never reaches
    git: only its concrete parent directory (``.`` at the repo root) is listed and the candidates are
    filtered through ``is_declared_path``. Every matching file is returned, excess ones included: the
    one-file-per-placeholder limit is the caller's to enforce.

    Args:
        declared: Repo-relative declared paths.
        list_ignored: Async callable listing ignored files under the given pathspecs.

    Returns:
        Concrete repo-relative ignored paths matching ``declared``, in listing order, without repeats.
    """
    exact, placeholders = partition_declared_paths(declared)
    candidates: List[str] = []
    if exact:
        candidates.extend(await list_ignored(list(exact)))
    if placeholders:
        candidates.extend(await list_ignored(sorted({posixpath.dirname(p) or "." for p in placeholders})))
    return [p for p in dict.fromkeys(candidates) if is_declared_path(p, declared)]
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`

```python
# anchor: `async def _ignored_declared_paths(declared: List[str], *, cwd: str) -> List[str]:`
# (verified: engine.py:369, occurrences: 1). Keep the signature; shorten the docstring to one line that
# points at `fidelity.ignored_declared_paths`; replace the whole body with:
    async def list_ignored(pathspecs: List[str]) -> List[str]:
        _rc, out, _err = await _git(
            "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", *pathspecs, cwd=cwd
        )
        return [p for p in out.split("\0") if p]

    return await ignored_declared_paths(declared, list_ignored)
# Add `ignored_declared_paths` to the fidelity import block (line 99). Remove from that block and from the
# module imports any name `ruff check` now reports as unused (likely `partition_declared_paths`).
```

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/recovery.py`

```python
# anchor: `async def _ignored_declared(path: str, declared: Sequence[str]) -> List[str]:`
# (verified: recovery.py:181, occurrences: 1). Same treatment; body:
    async def list_ignored(pathspecs: List[str]) -> List[str]:
        return _split_nul(
            await _git_bytes(
                ["ls-files", "-z", "--others", "--ignored", "--exclude-standard", "--", *pathspecs],
                path,
                env_extra=_LITERAL_PATHSPECS,
            )
        )

    return await ignored_declared_paths(declared, list_ignored)
# line 39 becomes: from parrot.flows.dev_loop.sdd_coder.fidelity import ignored_declared_paths
# plus whichever of `is_declared_path`, `partition_declared_paths` the module still uses elsewhere
# (grep before removing; drop `import posixpath` only if ruff reports it unused).
```

**Why**: the argument order of each `git ls-files` call is kept exactly, because existing tests record the
git arguments and assert that no literal `<NNN>` reaches git.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py`

Add `ignored_declared_paths` to the import block (line 6) and append:

```python
def test_partition_treats_invalid_placeholder_as_exact():
    """FEAT-1107 AC6: same validity rule as `match_declared_paths`."""
    exact, placeholders = partition_declared_paths(["a.py", "m/<NNN>/x.sql", "m/<NNN>_x.sql"])
    assert exact == ["a.py", "m/<NNN>/x.sql"]
    assert placeholders == ["m/<NNN>_x.sql"]


def test_matches_declared_path_delegates(monkeypatch):
    """FEAT-1107 AC6: one predicate decides a placeholder match."""
    from parrot.flows.dev_loop.sdd_coder import fidelity as fidelity_mod

    calls = []
    real = fidelity_mod._candidate_matches_pattern
    monkeypatch.setattr(
        fidelity_mod, "_candidate_matches_pattern", lambda *args: calls.append(args) or real(*args)
    )
    assert matches_declared_path("migrations/<NNN>_a.sql", "migrations/7_a.sql") is True
    assert len(calls) == 1


async def test_ignored_declared_paths_uses_runner():
    """FEAT-1107 AC6: exact paths are listed as given, a placeholder only through its parent directory."""
    seen = []

    async def list_ignored(pathspecs):
        seen.append(list(pathspecs))
        return ["build/out.bin", "migrations/201_a.sql", "migrations/notes.txt"]

    found = await ignored_declared_paths(["build/out.bin", "migrations/<NNN>_a.sql"], list_ignored)

    assert seen == [["build/out.bin"], ["migrations"]]
    assert found == ["build/out.bin", "migrations/201_a.sql"]
```

### Steps (in order)

1. `fidelity.py`; 2. `engine.py`; 3. `recovery.py`; 4. tests; 5. `ruff check` on the three source files and
   remove only imports it reports unused.

### FILL IN checklist

- [ ] The async test needs whatever marker the other async tests of the package use — check
  `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py` (its async tests carry no
  decorator, so asyncio auto mode is on); add `@pytest.mark.asyncio` only if the test is not collected.

## Acceptance Criteria

Covers: AC6

- [ ] `matches_declared_path` calls `_candidate_matches_pattern`; `partition_declared_paths` returns an invalid placeholder in the exact list.
- [ ] `engine._ignored_declared_paths` and `recovery._ignored_declared` both return `await ignored_declared_paths(...)`.
- [ ] Existing placeholder tests of the engine and recovery still pass.
- [ ] `ruff check` is clean on the four files.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_delivery_recovery.py -q`

## Test Specification

| Test | File | Asserts |
|---|---|---|
| `test_partition_treats_invalid_placeholder_as_exact` | `test_fidelity.py` | partition rule |
| `test_matches_declared_path_delegates` | `test_fidelity.py` | single predicate |
| `test_ignored_declared_paths_uses_runner` | `test_fidelity.py` | runner contract |

## Agent Instructions

Run tests with `PYTHONPATH=packages/ai-parrot/src`. Touch only the four listed files. Behaviour must not
change for valid declarations.

## Completion Note

*(filled at close)*
