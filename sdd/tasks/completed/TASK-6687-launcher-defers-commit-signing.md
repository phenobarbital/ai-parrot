# TASK-6687: Defer commit signing in the worker worktree at launch

**Feature**: FEAT-1059 — dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)
**Spec**: `sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6684, TASK-6686
**Assigned-to**: unassigned
**Discovered-from**: `issue:debd8a961b52`

---

## Context

Spec §3 Module 3, Goal G1, AC2, Decision `worker-commit-signing-deferred-to-host`. TASK-6684 created
`parrot.sdd.scripts.worktree_signing.defer_signing`. This task calls it from `feature_launcher._launch` on the host,
right after the push guard is provisioned and before the worker starts, for both hosts (Claude, AGY) and for both
tmux and foreground launches.

A refused push guard is only reported, but a failed deferral is fatal (`LaunchError(2)`): a worker that cannot commit
must not start (`issue:debd8a961b52`: the worker failed on its very first commit).

Launch tests must never read the operator's real Git config, so every launch test file gets a stub, the way
`_enable_push_protection` is stubbed today.

---

## Scope

**Ladder**: M3 R6 · reuses the `_enable_push_protection` pattern (`feature_launcher.py:934`); call site `feature_launcher.py:1066` · est. 20 LOC

- Add the private helper `_defer_commit_signing(worktree) -> str | None` right after `_enable_push_protection`
  (lazy, host-only import of `worktree_signing`).
- In `_launch`, call it after `print(_enable_push_protection(worktree), file=sys.stderr)` and print its line on stderr
  when it is not `None`.
- Tests: an autouse stub in `test_sdd_launch.py` (+ `_REAL_DEFER_SIGNING` capture) and two new tests; one stub line in
  `_host` of `test_sdd_launch_env.py` and in `_launch_host` of `test_sdd_launch_coder_preflight.py`.

**NOT in scope**: `worktree_signing.py` itself (TASK-6684); `push-protection disable` (TASK-6684); the wiki (TASK-6688);
the attach-to-existing-session path (no new worktree, no deferral).

> Spec note: `test_sdd_launch_coder_preflight.py` is not in spec §6 Edit Sites, but its `_launch_host` helper also
> runs `_launch` and already stubs `_enable_push_protection` (line 133). Without the same stub for the new call, those
> tests would read the operator's Git config (spec §7 Known Risks). It is a test-only stub line; no public symbol.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `_defer_commit_signing` + call in `_launch` |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | autouse stub, two new tests |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | stub in `_host` |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py` | MODIFY | stub in `_launch_host` |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` at `c353d2879a` (2026-12-20). TASK-6685 and TASK-6686 insert lines above some
> anchors: re-locate each by its text (counts stay valid).

### Verified Imports
```python
from parrot.sdd.scripts import worktree_signing  # created by TASK-6684 (dependency); import it INSIDE the helper only
from parrot.sdd.scripts import worktree_push_protection  # verified: feature_launcher.py:940 (lazy) and test_sdd_launch.py:1536
from parrot.sdd.scripts import worktree_sync  # verified: test_sdd_launch.py:19
from parrot.flows.dev_loop import feature_launcher as launcher  # verified: test_sdd_launch.py:16
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_signing.py (TASK-6684)
def defer_signing(wt: Path) -> str | None:  # None | "commit signing deferred" | "commit signing already deferred"
    # raises SyncError (exit 2 target / exit 5 sandbox); worktree_signing.SyncError is worktree_sync.SyncError

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
class LaunchError(Exception):  # line 59 — LaunchError(exit_code, message)
def _enable_push_protection(worktree: Path) -> str:  # line 934; last line 945:
    #         return f"launch-worker: push protection skipped: {exc}"
    print(_enable_push_protection(worktree), file=sys.stderr)  # line 1066 inside _launch (occurrences: 1)

# packages/ai-parrot/tests/sdd/test_sdd_launch.py
_REAL_PREFLIGHT = launcher._preflight_sandbox  # line 20
@pytest.fixture(autouse=True)
def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:  # line 24 (fixture ends line 29)
def _advisory_launch(tmp_path, monkeypatch, events: list[str], summary: object, *, no_upstream: bool = False) -> None:  # line 430
    # non-tmux launch recording "upstream" and "worker" into events; asserts result == 0 at its end
def test_launch_enables_push_protection_before_worker(tmp_path, monkeypatch, capsys) -> None:  # line 1532
    # events == ["upstream", "summary", "protect", "worker"]
def test_launch_push_protection_refusal_is_not_fatal(tmp_path, monkeypatch, capsys) -> None:  # line 1552

# packages/ai-parrot/tests/sdd/test_sdd_launch_env.py
def _host(tmp_path, monkeypatch, *, session: bool | None) -> Path:  # line 268; the stub line at 286:
    monkeypatch.setattr(launcher, "_enable_push_protection", lambda worktree: "push protection stubbed")

# packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py
def _launch_host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:  # line 124; the stub line at 133:
    monkeypatch.setattr(launcher, "_enable_push_protection", lambda wt: "push protection stubbed")
```

### Does NOT Exist
- ~~`feature_launcher._defer_commit_signing`~~ — this task creates it (private).
- ~~a module-level `from parrot.sdd.scripts import worktree_signing` in `feature_launcher.py`~~ — forbidden: the tmux child runs this file under `python -S` (module docstring, lines 1-5).
- ~~`worktree_signing.LaunchError`~~ — the launcher converts `SyncError` into its own `LaunchError(2)`.
- ~~a conftest-level stub~~ — not used: no `conftest.py` is changed, so the task stays parallel-safe.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_enable_push_protection",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#_host",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py#_launch_host"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Lazy import inside the helper, exactly like `_enable_push_protection` — because the tmux child imports no `parrot`.
- Fatal on failure: `LaunchError(2, ...)` with the `SyncError` / `OSError` text — because a worker that cannot commit
  must not start (AC2).
- Print nothing when signing is not required (AC2).
- Order: upstream → stale-base summary → push protection → signing → worker (AC2 test).

---

## Implementation Blueprint

### Steps (in order)
1. Add `_defer_commit_signing` after `_enable_push_protection` — *why*: same host-only shape, kept together.
2. Call it in `_launch` right after the push-protection print — *why*: both run for every new worker, tmux or not.
3. Add the three test stubs, then the two new tests — *why*: unrelated launch tests must never read the real Git config.

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'return f"launch-worker: push protection skipped: {exc}"' feature_launcher.py) — :945
# AFTER — insert below that line (the end of _enable_push_protection), two blank lines around it:
def _defer_commit_signing(worktree: Path) -> str | None:
    """Defer commit signing in the worker worktree (worktree_signing.defer_signing), host only.

    Imports parrot.sdd.scripts.worktree_signing inside the function, like _enable_push_protection, because the
    tmux child runs this file under python -S.

    Returns:
        None when signing is not required; otherwise the operator line to print on stderr.

    Raises:
        LaunchError: exit 2 with the SyncError / OSError text when signing is required but could not be deferred.
    """
    # Host-only; imported here because the tmux child runs under python -S.
    from parrot.sdd.scripts import worktree_signing

    try:
        summary = worktree_signing.defer_signing(worktree)
    except (worktree_signing.SyncError, OSError, subprocess.SubprocessError) as exc:
        raise LaunchError(2, f"commit.gpgsign=true but signing could not be deferred: {exc}") from exc
    if summary is None:
        return None
    if summary == "commit signing deferred":
        return (
            "launch-worker: commit.gpgsign=true: signing deferred in this worktree (the sandbox cannot reach your "
            "key); 'parrot sdd worktree push-protection disable' re-signs the worker's commits before /sdd-done pushes"
        )
    return f"launch-worker: {summary}"
```
```python
# occurrences: 1 (verified: grep -c 'print(_enable_push_protection(worktree), file=sys.stderr)' feature_launcher.py) — :1066
# AFTER — insert below that line:
    signing = _defer_commit_signing(worktree)
    if signing is not None:
        print(signing, file=sys.stderr)
```
**Why**: the message text is fixed by spec §3 Module 3. `subprocess` is already imported by `feature_launcher.py` (line 22).

### `packages/ai-parrot/tests/sdd/test_sdd_launch.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '_REAL_PREFLIGHT = launcher._preflight_sandbox' test_sdd_launch.py) — :20
# AFTER — insert below it:
_REAL_DEFER_SIGNING = launcher._defer_commit_signing

# occurrences: 1 (verified: grep -c 'def _restore_sandbox_mode(monkeypatch: pytest.MonkeyPatch) -> None:' test_sdd_launch.py) — :24
# AFTER — insert below the end of that fixture (line 29), two blank lines around it:
@pytest.fixture(autouse=True)
def _no_real_commit_signing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Launch tests never read the operator's Git config; the signing tests restore the real helper."""
    monkeypatch.setattr(launcher, "_defer_commit_signing", lambda worktree: None)

# occurrences: 1 — AFTER test_launch_push_protection_refusal_is_not_fatal (:1552) insert:
def test_launch_defers_commit_signing_before_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """issue:debd8a961b52: signing is deferred after the push guard and before the worker; the line is printed."""
    from parrot.sdd.scripts import worktree_push_protection, worktree_signing

    monkeypatch.setattr(launcher, "_defer_commit_signing", _REAL_DEFER_SIGNING)
    events: list[str] = []
    # FILL IN: stub worktree_push_protection.enable (events "protect") and worktree_signing.defer_signing (events
    #   "signing", returns "commit signing deferred"); summary appends "summary"; _advisory_launch(...); assert
    #   events == ["upstream", "summary", "protect", "signing", "worker"] and the deferral line is in stderr (AC2).


def test_launch_refuses_worker_when_signing_cannot_be_deferred(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A required but failed deferral exits 2 and starts no worker."""
    from parrot.sdd.scripts import worktree_signing

    monkeypatch.setattr(launcher, "_defer_commit_signing", _REAL_DEFER_SIGNING)
    # FILL IN: defer_signing raises worktree_sync.SyncError(worktree_sync.EXIT_TARGET, "boom"); with
    #   pytest.raises(launcher.LaunchError) around _advisory_launch(...): exit_code == 2, "worker" not in events (AC2).
```
**Why**: `_advisory_launch` asserts success at its end, so in the refusal test the `LaunchError` escapes it before
those assertions; `pytest.raises` around the helper is enough.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'lambda worktree: "push protection stubbed"' test_sdd_launch_env.py) — :286 in _host
# AFTER — insert below it:
    monkeypatch.setattr(launcher, "_defer_commit_signing", lambda worktree: None)
```

### `packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'lambda wt: "push protection stubbed"' test_sdd_launch_coder_preflight.py) — :133 in _launch_host
# AFTER — insert below it:
    monkeypatch.setattr(launcher, "_defer_commit_signing", lambda wt: None)
```
**Why**: both helpers run the real `_launch`; without the stub a machine with `commit.gpgsign=true` would try to defer
signing in a non-repository temp directory and the launch would exit 2.

### FILL IN checklist
- [ ] `test_launch_defers_commit_signing_before_worker` body; bounded by AC2
- [ ] `test_launch_refuses_worker_when_signing_cannot_be_deferred` body; bounded by AC2

---

## Acceptance Criteria

- [ ] AC2: the deferral line is printed before the worker starts when signing is required, nothing about signing otherwise, and the launch exits 2 without starting a worker when signing is required but cannot be deferred.
- [ ] No `parrot` import at module level in `feature_launcher.py`.
- [ ] Every test in the three launch test files passes; `ruff check` is clean on all four files.

---

## Validation Commands

> From the worktree, prefix with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py -q`

---

## Test Specification

See the blueprint; test names are fixed by spec §4 (rows M3).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dev-loop-feature-launcher-fixes-2 --feature-id FEAT-1059`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6684 and TASK-6686 must be `done` in `sdd/tasks/index/dev-loop-feature-launcher-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; confirm `worktree_signing.defer_signing` exists
5. **Implement** exactly the files above; commit `feat(dev-loop-feature-launcher-fixes-2): TASK-6687 — <title>`
6. **Close** the task with the SDD close script and fill in the Completion Note

---

## Completion Note


- Task: TASK-6687
- Feature: dev-loop-feature-launcher-fixes-2
- Implementation SHA: 932158072885493b973538469dc3dd5e893732fe
- Closed at (UTC): 2026-12-20T00:56:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: ergo · Backend: nova · Model: us.amazon.ergo-1.0 · Attempts: 1 · Duration: 78s · Tokens: 646k/7k |
