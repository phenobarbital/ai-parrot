# TASK-6685: Count worker sessions rooted in any registered worktree

**Feature**: FEAT-1059 — dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)
**Spec**: `sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:4a3a57172fee`

---

## Context

Spec §3 Module 4, Goal G2, AC5, AC6, Decision `worker-sessions-counted-by-registered-worktrees`.
`issue:4a3a57172fee` (minor): `live_worker_sessions` (`feature_launcher.py:725`) counts a tmux session only when its
start directory is inside the primary checkout (`:757`). `sdd/config.py:221` accepts an absolute `WORKTREE_BASE_PATH`
outside the checkout, so every worker there is skipped. `parrot sdd launch workers --json` then reports every slot free
and `/sdd-fix` can exceed `fix_max_workers`. `_existing_session` (`:710`) uses the same test for legacy session names.

The fix compares against the primary checkout **plus the repository's registered worktrees** (`git worktree list`),
never against the configured worktree root: several repositories can share one exported absolute root, and their
registered worktrees cannot overlap.

---

## Scope

**Ladder**: M4 R2 · reuses `_worktree_paths` (`feature_launcher.py:464`) · est. 12 LOC

- Add the private helper `_repository_roots(primary) -> tuple[Path, ...]` right after `_worktree_paths`.
- `live_worker_sessions`: compute the roots once per call and count a session whose start directory is inside any root.
- `_existing_session`: reuse a live legacy `sdd-<FEAT-ID>` session under the same rule. Compute the roots only inside
  the legacy branch, so the common path runs no extra Git command.
- Update both docstrings.
- Tests: update `test_live_worker_sessions_filters_repo_and_dead` (its fake runner must answer
  `git worktree list --porcelain`), and add `test_live_worker_sessions_counts_registered_worktrees` and
  `test_existing_session_reuses_legacy_session_in_registered_worktree`.

**NOT in scope**: reading `WORKTREE_BASE_PATH` or `sdd/config.py`; changing `launch_cli.workers`; anything in
`_launch` (TASK-6686, TASK-6687).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `_repository_roots`; two membership checks |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | one updated and two new tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` at `c353d2879a` (2026-12-20).

### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher as launcher  # verified: packages/ai-parrot/tests/sdd/test_sdd_launch.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
class FeatureRef:  # line 39 — frozen dataclass (feature_id, slug, spec, index, worktree=None)
def resolve_feature(primary: Path, key: str) -> FeatureRef:  # line 435
def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:  # line 249 (raises LaunchError on OSError)
def _worktree_paths(primary: Path) -> list[Path]:  # line 464 — ["git", "worktree", "list", "--porcelain"]; [] on LaunchError or non-zero; last line 472
def _session_path(name: str) -> Path | None:  # line 688
def _existing_session(primary: Path, ref: FeatureRef) -> str:  # line 698; legacy check at line 710:
    #     if path is not None and path.resolve().is_relative_to(primary.resolve()):
def tmux_session_exists(name: str) -> bool:  # line 715
def live_worker_sessions(primary: Path) -> list[str]:  # line 725; "    primary = primary.resolve()" at 747;
    #     in_primary = session_path.resolve().is_relative_to(primary)   at 757 (inside try/except OSError)
    #     if in_primary and _dead_worker_status(name) is None:          at 760
def _dead_worker_status(name: str) -> str | None:  # line 772

# packages/ai-parrot/tests/sdd/test_sdd_launch.py
def _result(argv: list[str], code: int = 0, stdout: str = "", stderr: str = "") -> subprocess.CompletedProcess[str]:  # line 43
def _primary(tmp_path: Path) -> Path:  # line 48 — creates <tmp>/primary/.git and a FEAT-768 index (feature "sandbox")
def _legacy_session(monkeypatch: pytest.MonkeyPatch, session_path: Path) -> list[list[str]]:  # line 810
    # its fake _run answers every non-session_path command with _result(argv) (rc 0, empty stdout), so
    # _worktree_paths returns [] there and the three legacy tests at 825-880 keep passing unchanged
def test_live_worker_sessions_filters_repo_and_dead(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # line 1107
    # its fake_run raises AssertionError on any command it does not know (line ~1131) -> must answer git worktree list
def test_launch_workers_json_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # line 1154
```

### Does NOT Exist
- ~~`feature_launcher._repository_roots`~~ — this task creates it (private).
- ~~`feature_launcher.worktree_root`~~ / ~~`worktree_environment.worktree_root`~~ — only the private `worktree_environment._worktree_root` exists (`worktree_environment.py:203`); do NOT use it (sandbox control file, and the decision rejects root comparison).
- ~~`sdd.config.WORKTREE_BASE_PATH` lookup in the launcher~~ — not used by this fix.
- ~~`Path.is_relative_to` raising for unrelated paths~~ — it returns `False`; only `resolve()` can raise `OSError`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_worktree_paths",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_existing_session",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#live_worker_sessions",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_live_worker_sessions_filters_repo_and_dead"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Read-only: `live_worker_sessions` never runs a mutating command (the existing test asserts no `kill-session` /
  `new-session`).
- One `git worktree list` per `live_worker_sessions` call, after `tmux list-sessions` succeeded — because the tmux-less
  and no-server paths must stay free of Git calls.
- When Git fails, the roots are `(primary.resolve(),)`: exactly today's behaviour.
- `feature_launcher.py` is standard library only (the tmux child runs it under `python -S`): add no import.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_repository_roots` after `_worktree_paths` — *why*: both call sites need the same set of roots.
2. Switch the `_existing_session` legacy check to the roots — *why*: AC6.
3. Switch `live_worker_sessions` to the roots and update its docstring — *why*: AC5.
4. Update the existing test's fake runner, add the two tests, run the validation commands.

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'return \[Path(line\[len("worktree ") :\])' feature_launcher.py) — :472
# AFTER — insert below the last line of _worktree_paths (line 472), keeping two blank lines around it:
def _repository_roots(primary: Path) -> tuple[Path, ...]:
    """Resolved primary checkout plus every registered worktree of its repository.

    Calls _worktree_paths once; a path that cannot be resolved is skipped. When Git fails, _worktree_paths
    returns [] and the result is (primary.resolve(),), which is today's behaviour.
    """
    roots: list[Path] = [primary.resolve()]
    for path in _worktree_paths(primary):
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in roots:
            roots.append(resolved)
    return tuple(roots)
```
```python
# occurrences: 1 (verified: grep -c 'if path is not None and path.resolve().is_relative_to(primary.resolve()):' feature_launcher.py) — :710
# REPLACE that line with:
        if path is not None and any(path.resolve().is_relative_to(root) for root in _repository_roots(primary)):
# and in the docstring of _existing_session (lines 699-703) replace "started inside primary (the feature
# worktrees live under it)" with "started inside primary or one of its registered worktrees".
```
```python
# occurrences: 1 each (verified: grep -c) — :747, :757, :760 inside live_worker_sessions
# REPLACE "    primary = primary.resolve()" (747) with:
    roots = _repository_roots(primary)
# REPLACE "            in_primary = session_path.resolve().is_relative_to(primary)" (757) with:
            in_repository = any(session_path.resolve().is_relative_to(root) for root in roots)
# REPLACE "        if in_primary and _dead_worker_status(name) is None:" (760) with:
        if in_repository and _dead_worker_status(name) is None:
# Docstring (lines 726-737): "its start directory is inside primary" becomes "its start directory is inside
# primary or one of the repository's registered worktrees (git worktree list)".
```
**Why**: the roots are computed after the early returns, so no tmux or no server still returns `[]` without a Git
call. The `try/except OSError` around the membership test stays, because `resolve()` can still raise.

### `packages/ai-parrot/tests/sdd/test_sdd_launch.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_live_worker_sessions_filters_repo_and_dead(' test_sdd_launch.py) — :1107
# In its fake_run, BEFORE the line "name = argv[argv.index("-t") + 1][1:-1]", insert:
        if argv[:3] == ["git", "worktree", "list"]:
            return _result(argv, stdout=f"worktree {primary}\n")
```
```python
# AFTER — insert below test_live_worker_sessions_filters_repo_and_dead (before test_launch_workers_json_shape, :1154):
def test_live_worker_sessions_counts_registered_worktrees(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A live session in a registered worktree outside the primary checkout takes a slot (issue:4a3a57172fee)."""
    primary = tmp_path / "primary"
    outside = tmp_path / "worktrees" / "feat-FEAT-1-x"
    foreign = tmp_path / "foreign"
    for path in (primary, outside, foreign):
        path.mkdir(parents=True)
    # FILL IN: fake _run answering "git worktree list --porcelain" with "worktree <primary>\nworktree <outside>\n",
    #   tmux list-sessions with sdd-out, sdd-dead, sdd-foreign, session paths outside/outside/foreign, and a dead
    #   pane only for sdd-dead; assert live_worker_sessions(primary) == ["sdd-out"] — bounded by AC5.


def test_existing_session_reuses_legacy_session_in_registered_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live legacy sdd-FEAT-768 session rooted in a registered outside worktree is reused."""
    # FILL IN: primary = _primary(tmp_path); outside worktree under tmp_path; tmux_session_exists true only for
    #   "sdd-FEAT-768"; fake _run returns the session path = outside and the porcelain list naming primary and
    #   outside; assert launcher._existing_session(primary, launcher.resolve_feature(primary, "FEAT-768")) ==
    #   "sdd-FEAT-768" — bounded by AC6.
```
**Why**: the old test's runner raised on an unknown command, so it must answer the new Git call. The new tests pin
the two regressions the issue reports.

### FILL IN checklist
- [ ] `test_live_worker_sessions_counts_registered_worktrees` body; bounded by AC5
- [ ] `test_existing_session_reuses_legacy_session_in_registered_worktree` body; bounded by AC6 (use the verified `resolve_feature` / `FeatureRef` path the test file already uses elsewhere, or construct `launcher.FeatureRef(feature_id="FEAT-768", slug="sandbox", spec="sdd/specs/sandbox.md", index="sdd/tasks/index/sandbox.json")`)

---

## Acceptance Criteria

- [ ] AC5: `live_worker_sessions` counts a live `sdd-` session whose start directory is a registered worktree outside the primary checkout, and still skips other repositories' sessions and dead panes.
- [ ] AC6: `_existing_session` reuses a live legacy `sdd-<FEAT-ID>` session rooted in such a worktree.
- [ ] The three legacy-session tests (`test_sdd_launch.py:825-880`) and `test_launch_workers_json_shape` still pass unchanged.
- [ ] `ruff check` is clean on both files.

---

## Validation Commands

> From the worktree, prefix with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`

---

## Test Specification

See the blueprint; test names are fixed by spec §4 (rows M4).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dev-loop-feature-launcher-fixes-2 --feature-id FEAT-1059`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none for this task
4. **Verify the Codebase Contract** before writing any code; if anything moved, update the contract first
5. **Implement** exactly the files above; commit `feat(dev-loop-feature-launcher-fixes-2): TASK-6685 — <title>`
6. **Close** the task with the SDD close script and fill in the Completion Note

---

## Completion Note


- Task: TASK-6685
- Feature: dev-loop-feature-launcher-fixes-2
- Implementation SHA: 45d85092ab9e9d37d2ddc62fa2c8195900fc1dba
- Closed at (UTC): 2026-12-20T00:46:43+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi · Backend: nova · Model: moonshotai.kimi-k2.5 · Attempts: 1 · Duration: 148s · Tokens: 541k/6k |
