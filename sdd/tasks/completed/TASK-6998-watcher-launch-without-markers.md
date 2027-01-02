# TASK-6998: Start the watcher without the tmux server's worker markers

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6997
**Assigned-to**: unassigned
**Discovered-from**: `issue:48331d46c0c9`

---

## Context

`issue:48331d46c0c9`: the environment of the tmux client that starts a server seeds that server's
global environment (`feature_launcher.py:1276` says so). A worker launch with the sandbox or
unattended AGY therefore leaves `PARROT_SDD_SANDBOX_MODE`, `PARROT_SDD_SANDBOX_BACKEND`,
`PARROT_SDD_SANDBOX_ROOTS` or `PARROT_SDD_AGY_UNATTENDED` in the server. `arm` passes its own
`preflight` (the operator shell has no marker), but the watcher pane inherits the markers from
the server, `_claim` → `preflight` refuses, and `arm` fails with "the watcher exited before
watching" until the server restarts. Implements spec §2 item 5, §3 Module 4 and the spec decision
`watcher-launch-drops-server-markers`.

Fix: `arm` starts the watcher as `env -u <marker> … <python> -m parrot.sdd.scripts.supervision watch …`.
The watcher's own `preflight` is **not** changed: a `watch` started from a real worker session
still sees the markers of its own environment and exits 2.

---

## Scope

**Ladder**: R6 · reuses the MODIFY rows `supervision.py:72` and `supervision.py:1170` of spec §6 Edit Sites · est. 6 LOC

- Add `"env"` to `_TOOLS`.
- Prefix the watcher command in `_arm` with `env -u <marker>` for every entry of `WORKER_MARKERS`.
- Mention `env` in the `preflight` docstring.
- One new test; one parameter added to an existing parametrized test.

**NOT in scope**:
- `preflight` logic, `_claim`, `WORKER_MARKERS` — unchanged.
- `feature_launcher.py` — the launcher keeps seeding the server as it does.
- The `-e KEY=VALUE` options `arm` already forwards.
- The wiki page (TASK-7002 owns it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | `_TOOLS`, `preflight` docstring, watcher argv in `_arm` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | One new test; `"env"` added to `test_preflight_refusals` |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; earlier tasks of this feature shift them slightly.

### Verified Imports
```python
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
import sys  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:19 (tests reach it as supervision.sys)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
WORKER_MARKERS = (
    "PARROT_SDD_SANDBOX_MODE",
    "PARROT_SDD_SANDBOX_BACKEND",
    "PARROT_SDD_SANDBOX_ROOTS",
    "PARROT_SDD_AGY_UNATTENDED",
)  # line 30
_MODULE = "parrot.sdd.scripts.supervision"  # line 67
_TOOLS = ("tmux", "systemctl", "busctl")  # line 72
def preflight(run: Runner, *, env: Mapping[str, str], platform: str = sys.platform) -> str | None:  # line 825
    # missing = [tool for tool in _TOOLS if shutil.which(tool, path=env.get("PATH")) is None]
    # -> f"missing required tools: {', '.join(missing)}"
def _arm(*, quiet_minutes, grace_seconds, dry_run, run=_run, clock=time.monotonic, wall_clock=time.time,
         sleep=time.sleep, proc_root=Path("/proc"), env=None, platform=sys.platform) -> int:  # line 1121
    # lines 1167-1173:
    #     argv = [*_TMUX, "new-session", "-d", "-P", "-F", _CREATED_FORMAT, "-s", SESSION_NAME, "-c", str(directory)]
    #     for key, value in forwarded.items():
    #         argv.extend(("-e", f"{key}={value}"))
    #     argv.extend((sys.executable, "-m", _MODULE, "watch"))
    #     argv.extend(("--quiet-minutes", str(quiet_minutes), "--grace-seconds", str(grace_seconds)))
    #     if dry_run:
    #         argv.append("--dry-run")

# packages/ai-parrot/tests/sdd/test_supervision.py
class Host:  # line 884 — .created: list of new-session argv tuples; .watching() arms with an acknowledging child
def host(tmp_path, monkeypatch) -> Host:  # line 1038 — patches supervision.shutil.which to f"/usr/bin/{tool}"
@pytest.mark.parametrize("failure", ["platform", "tmux", "systemctl", "busctl", "logind", "probe"])  # line 1054
def test_preflight_refusals(host: Host, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:  # line 1055
    # its `which` double returns None when tool == failure, so a tool name in the list means "that tool is missing"
def test_preflight_refuses_worker_markers(host: Host, marker: str) -> None:  # line 1045 — keep unchanged, must still pass
def test_state_dir_fallback_and_symlink(tmp_path: Path) -> None:  # line 1394 (no decorator)
```
`Host.__call__` accepts any argv whose first five items are `tmux -u -L default new-session`.

### Does NOT Exist
- ~~a tmux `new-session` option that unsets a variable for the command~~ — `-e` only sets; the removal is done by `env -u`
- ~~`supervision._watcher_command()` / a helper that builds the watcher argv~~ — the argv is built inline in `_arm`; keep it inline
- ~~`preflight(..., ignore_markers=True)`~~ — `preflight` gets no new parameter
- ~~`os.unsetenv` / editing `os.environ` in the watcher~~ — the watcher must not clean its own environment

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/supervision.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_supervision.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#preflight"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `env` and its `-u` options come **after** every tmux `-e KEY=VALUE` option and **directly before** `sys.executable`.
- One `-u` per marker, in the order of `WORKER_MARKERS`. Iterate the tuple; do not retype the names.
- Do not weaken the watcher: `_claim` keeps calling `preflight` with the watcher's real environment.

### References in Codebase
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:1276` — the comment that explains how the markers reach the server
- `packages/ai-parrot/tests/sdd/test_supervision.py:1155` — `test_arm_handshake`, which reads `host.created[-1]`

---

## Implementation Blueprint

### Steps (in order)
1. Extend `_TOOLS` and the `preflight` docstring.
2. Insert the `env -u` prefix in `_arm`.
3. Add the test and the `"env"` parameter; run the Validation Command and `ruff check`.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^_TOOLS = ("tmux", "systemctl", "busctl")$' <file>)
# REPLACE line 72 with:
_TOOLS = ("tmux", "systemctl", "busctl", "env")

# occurrences: 1 (verified: grep -c '    argv.extend((sys.executable, "-m", _MODULE, "watch"))' <file>)
# BEFORE that line (line 1170) insert:
    # A tmux server started by a worker launch keeps the worker markers in its global environment,
    # which every new pane inherits. The operator environment passed preflight above, so the
    # watcher starts without them; its own preflight still refuses a real worker session.
    argv.append("env")
    for marker in WORKER_MARKERS:
        argv.extend(("-u", marker))
```
In the `preflight` docstring replace the sentence
`Refuse non-Linux, presence of any WORKER_MARKERS key (even empty), missing tmux,` /
`systemctl or busctl, and any CanSuspend result other than yes.` with:
```python
    Refuse non-Linux, presence of any WORKER_MARKERS key (even empty), missing tmux,
    systemctl, busctl or env, and any CanSuspend result other than yes.
```

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# occurrences: 1 — REPLACE the decorator line above `def test_preflight_refusals(` with:
@pytest.mark.parametrize("failure", ["platform", "tmux", "systemctl", "busctl", "env", "logind", "probe"])

# INSERT directly above `def test_state_dir_fallback_and_symlink(` (no decorator)
def test_arm_starts_watcher_without_worker_markers(host: Host) -> None:
    """The watcher command drops every worker marker the tmux server may hand down (issue:48331d46c0c9)."""
    host.watching()
    argv = host.created[-1]
    start = argv.index("env")
    expected = ["env"]
    for marker in supervision.WORKER_MARKERS:
        expected.extend(("-u", marker))
    expected.extend((supervision.sys.executable, "-m", "parrot.sdd.scripts.supervision", "watch"))

    assert list(argv[start : start + len(expected)]) == expected
    assert "-e" not in argv[start:]
```

---

## Acceptance Criteria

Covers: AC6, AC7

- [ ] The `new-session` argv contains `env -u <each marker> <python> -m parrot.sdd.scripts.supervision watch`, after all `-e` options
- [ ] `arm` exits 2 when `env` is missing (`test_preflight_refusals[env]`)
- [ ] `test_preflight_refuses_worker_markers` passes unchanged: a marker in the process's own environment still refuses `arm` and `watch`
- [ ] `test_arm_handshake` passes unchanged
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

---

## Test Specification

The blueprint test, the new `env` parameter, and the whole existing file. The inherited-marker
case needs a real tmux server and is not reproducible in pytest; the spec lists the operator
check (§7 Known Risks). Do not start tmux from a test: the autouse `host_processes` fixture fails
any test that starts a real process.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6997 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6998 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6998
- Feature: scripts-supervision-fixes
- Implementation SHA: a5ca66d4f064a604976b3b8e2f2639fc95013dc5
- Closed at (UTC): 2027-01-01T02:36:44+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 152s · Tokens: n/a |
