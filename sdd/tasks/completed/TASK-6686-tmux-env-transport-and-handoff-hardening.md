# TASK-6686: tmux env transport fixes and env-handoff hardening

**Feature**: FEAT-1059 — dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)
**Spec**: `sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6685
**Assigned-to**: unassigned
**Discovered-from**: `issue:db95496da0a5`
**Discovered-from**: `issue:0f4cefcec41d`

---

## Context

Spec §3 Modules 5 and 6, Goals G3 and G4, AC7–AC13, Decision `notification-desktop-keys-from-operator-snapshot`.

- `issue:db95496da0a5` (minor): in the tmux path of `_launch`, forwarded names are popped from `env` (`:1089`) before
  `PARROT_SDD_NOTIFY_DESKTOP` is built from `env` (`:1104`). So `--env DISPLAY=…` (or HOME, PATH, WAYLAND_DISPLAY,
  DBUS_SESSION_BUS_ADDRESS, XDG_RUNTIME_DIR) drops the operator's value from the notification metadata. The chained
  `set-environment -r NAME` (`:1129`) on PATH or HOME also leaves later windows of the session without PATH or HOME.
- `issue:0f4cefcec41d` (low): `read_env_handoff` (`:168`) does not check the parent directory; `_handoff_parent`
  (`:134`) reads `XDG_RUNTIME_DIR` from `os.environ` (may carry navconfig `.env` values) instead of the operator
  snapshot; the tmux minimum for `-E` is undocumented; a bare `--env VALUE` typo is echoed; the `except BaseException`
  cleanup (`:1139`) can delete the handoff while a slow child is still starting.

Depends on TASK-6685 only because both edit `feature_launcher.py` (no code edge).

---

## Scope

**Ladder**: M5 R7 · reuses `_dead_worker_status` (`feature_launcher.py:772`), `tmux_session_exists` (`:715`) · est. 25 LOC
**Ladder**: M6 R7 · reuses `_handoff_unreadable` (`feature_launcher.py:163`), `_discard_env_handoff` (`:225`) · est. 35 LOC

- M6: `_check_env_name(name, *, position=None)` positional message; `parse_env_assignments` passes the 1-based
  position of each bare argument; `_handoff_parent(extra_env, base_env)` reads `XDG_RUNTIME_DIR` from `base_env`;
  `write_env_handoff(extra_env, base_env=None)`; `read_env_handoff` checks the parent directory and works relative to
  its descriptor; `_attach_session` docstring gains the tmux minimum.
- M5: `_SESSION_RESTORED_NAMES = ("PATH", "HOME")`; in `_launch` keep the operator snapshot, build the desktop
  metadata before the forwarded names are popped, restore operator PATH/HOME in the session, pass the snapshot to
  `write_env_handoff`, and discard the handoff on an exception only when no live child can read it.
- Tests: update three existing tests and two cleanup tests' base env; add seven tests (names fixed by spec §4).

**NOT in scope**: `_defer_commit_signing` and its stubs (TASK-6687); `live_worker_sessions` (TASK-6685); the wiki
(TASK-6688); a `tmux -V` preflight; reading `TMPDIR`/`TEMP`/`TMP` from the snapshot (spec §1 Deferred).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | M5 + M6 edits below |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | 3 updated tests, 2 base-env updates, 7 new tests |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` at `c353d2879a` (2026-12-20). Line numbers are before TASK-6685, which inserts
> ~16 lines after line 472 — re-locate each anchor by its text (counts below stay valid).

### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher as launcher  # verified: packages/ai-parrot/tests/sdd/test_sdd_launch_env.py:14
# feature_launcher.py already imports json, os, stat, tempfile, Path, Mapping, Sequence (lines 8-26); add nothing
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
ENV_HANDOFF_NAME = "env.json"  # line 67
_HANDOFF_FALLBACK_DIR = "/tmp"  # line 68
_ENV_HANDOFF_MAX_BYTES = 1_048_576  # line 69
_ENV_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")  # line 70
class LaunchError(Exception):  # line 59 — LaunchError(exit_code, message); .exit_code
def _check_env_name(name: str) -> None:  # line 96 (body 97-103)
def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:  # line 106 (loop 120-130)
def _handoff_parent(extra_env: Mapping[str, str]) -> str:  # line 134 (runtime = os.environ.get("XDG_RUNTIME_DIR") at 136)
def write_env_handoff(extra_env: Mapping[str, str]) -> Path:  # line 144 (mkdtemp at 150)
def _handoff_unreadable() -> LaunchError:  # line 163
def read_env_handoff(path: Path) -> dict[str, str]:  # line 168 (ends 222)
def _discard_env_handoff(path: Path) -> None:  # line 225 — never raises; rmdir only a "parrot-sdd-env-" parent
def tmux_session_exists(name: str) -> bool:  # line 715 — False on LaunchError
def _dead_worker_status(name: str) -> str | None:  # line 772 — None for a live pane or a missing/unknown session
def _await_worker_start(name: str) -> None:  # line 816
def _attach_session(name: str) -> int:  # line 846
def launch(...)  # line 948
def _launch(...)  # line 981; "env = dict(os.environ if base_env is None else base_env)" at 1009 (3 occurrences in the
                  # file: 1009, 1160, 1282 — unique together with the next line "for key_to_clear in tuple(env):")
                  # tmux path 1085-1143: pop loop 1089-1090, handoff 1091-1093, desktop_keys 1094-1101,
                  # NOTIFY_DESKTOP 1104, set-environment loop 1126-1129, _require(_run(...)) 1134, except 1139-1142

# packages/ai-parrot/tests/sdd/test_sdd_launch_env.py
SECRET = "s3cr3t-sentinel-value"  # line 16
def handoff_dir(tmp_path, monkeypatch) -> Path:  # line 20 — sets os.environ XDG_RUNTIME_DIR = tmp_path
def test_parse_env_assignments_rejects_invalid_names(raw: str, shown: str) -> None:  # line 69; params at 66-68
def test_read_env_handoff_refuses_unsafe_files(handoff_dir, monkeypatch) -> None:  # line 183; make() at 189 writes in handoff_dir
def _host(tmp_path, monkeypatch, *, session: bool | None) -> Path:  # line 268
def _go(*, tmux=True, detach=True, host="claude", **kwargs) -> int:  # line 290
def _tmux_spy(monkeypatch, *, pane="0|||claude", new_session_code=0) -> list[tuple[list[str], dict | None]]:  # line 305
def _leftover_handoffs(root: Path) -> list[Path]:  # line 326
def test_tmux_launch_hands_off_env_without_argv_or_client_env(handoff_dir, monkeypatch) -> None:  # line 349
def test_tmux_new_session_failure_removes_handoff(handoff_dir, monkeypatch, capsys) -> None:  # line 427
def test_tmux_transport_context_restored(handoff_dir, monkeypatch, capsys) -> None:  # line 443
```

### Does NOT Exist
- ~~a parent-directory check in `read_env_handoff`~~ — `grep -n dir_fd feature_launcher.py` finds nothing; this task adds it (private helper `_open_handoff_parent` allowed).
- ~~`feature_launcher._SESSION_RESTORED_NAMES`~~ — this task creates it.
- ~~`write_env_handoff(..., base_env=...)`~~ / ~~`_handoff_parent(..., base_env)`~~ — this task adds the parameter.
- ~~a `snapshot` variable in `_launch`~~ — this task introduces it at line 1009.
- ~~`LaunchError.code`~~ — the attribute is `exit_code`.
- ~~a `tmux -V` version check~~ — documented only (spec §1 Deferred).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_check_env_name",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#parse_env_assignments",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_handoff_parent",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#write_env_handoff",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#read_env_handoff",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_attach_session",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_parse_env_assignments_rejects_invalid_names",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_read_env_handoff_refuses_unsafe_files",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_tmux_launch_hands_off_env_without_argv_or_client_env",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_tmux_new_session_failure_removes_handoff",
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_tmux_transport_context_restored"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **No value in any diagnostic**: the positional message never contains the argument text; `read_env_handoff` errors
  stay `_handoff_unreadable()` (value-free).
- **Nothing is deleted inside a parent that failed its check** — because an unverified directory may not be ours
  (symlink, foreign owner); deleting there could remove someone else's file.
- **Forwarded values never enter `PARROT_SDD_NOTIFY_DESKTOP` or the tmux argv** (FEAT-929 decision
  `worker-env-values-never-on-tmux-command-line`). The operator's PATH/HOME values may go on the argv: they are the
  operator's own, already sent as `-e` pairs when not forwarded.
- **Standard library only**, no new import: the tmux child runs this file under `python -S`.
- Keep `base_env=None` meaning `os.environ` for every existing `write_env_handoff` caller (tests call it bare).

---

## Implementation Blueprint

### Steps (in order)
1. M6 small edits: `_check_env_name`, `parse_env_assignments`, `_handoff_parent`, `write_env_handoff`, `_attach_session` docstring — *why*: independent, mechanical.
2. M6 `read_env_handoff` + `_open_handoff_parent` — *why*: AC10; the parent is checked before anything is opened.
3. M5 `_SESSION_RESTORED_NAMES` and the `_launch` edits — *why*: AC7, AC8, AC9, AC11.
4. Tests: update, then add; run the validation command.

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY) — M6 small edits
```python
# occurrences: 1 (verified: grep -c 'def _check_env_name(name: str) -> None:' feature_launcher.py) — :96
# REPLACE the signature, the docstring and the malformed-name branch with (the reserved-name branch is unchanged):
def _check_env_name(name: str, *, position: int | None = None) -> None:
    """Raise LaunchError(2) for a malformed or reserved name.

    With position (a bare argument that has no "="), a malformed argument is reported as
    "--env argument <position>: invalid variable name (not shown; use NAME=VALUE or NAME)" and its text never
    appears in the message. Reserved names are still named (they are valid names).
    """
    shown = name or "<empty>"
    if _ENV_NAME_RE.fullmatch(name) is None:
        if position is not None:  # a bare argument may be a mistyped value: never echo it
            raise LaunchError(
                2, f"--env argument {position}: invalid variable name (not shown; use NAME=VALUE or NAME)"
            )
        raise LaunchError(2, f"--env {shown}: invalid variable name")

# occurrences: 1 (verified: grep -c '    for raw in values:' feature_launcher.py) — :121, inside parse_env_assignments
# REPLACE lines 121-123 (the "for raw in values:" line, the partition line and "_check_env_name(name)") with:
    for position, raw in enumerate(values, start=1):
        name, separator, value = raw.partition("=")
        _check_env_name(name, position=None if separator else position)

# occurrences: 1 — :134. REPLACE the signature, docstring and the "runtime = ..." line of _handoff_parent with:
def _handoff_parent(extra_env: Mapping[str, str], base_env: Mapping[str, str]) -> str:
    """Pick a host-owned directory for the handoff that never embeds a forwarded value in its path.

    XDG_RUNTIME_DIR is read from base_env (the operator snapshot), never from os.environ, which may hold
    values navconfig loaded from a project .env.
    """
    runtime = base_env.get("XDG_RUNTIME_DIR")

# occurrences: 1 — :144. REPLACE the signature of write_env_handoff and its mkdtemp line with:
def write_env_handoff(extra_env: Mapping[str, str], base_env: Mapping[str, str] | None = None) -> Path:
    # docstring: keep it and add "base_env: operator snapshot for _handoff_parent; None means os.environ."
    parent = _handoff_parent(extra_env, os.environ if base_env is None else base_env)
    directory = tempfile.mkdtemp(prefix="parrot-sdd-env-", dir=parent)

# occurrences: 1 — :846. REPLACE the one-line docstring of _attach_session with:
    """Attach or switch to the requested tmux session.

    attach-session -E needs tmux >= 2.1 (tmux CHANGES, "CHANGES FROM 2.0 TO 2.1": "'update-environment'
    understands '-E' when attach-session is used on an already attached client"). CHANGES records no version
    for switch-client -E; it is verified on tmux 3.4.
    """
```
**Why**: `read_env_handoff` keeps calling `_check_env_name(name)` with no position, so payload diagnostics are unchanged.

### `feature_launcher.py` (MODIFY) — M6 parent check
```python
# AFTER — insert directly above "def read_env_handoff(path: Path) -> dict[str, str]:" (occurrences: 1, :168):
def _open_handoff_parent(path: Path) -> int:
    """Open the handoff's parent directory once it is proven ours; the caller closes the descriptor.

    Raises:
        LaunchError: _handoff_unreadable() when the parent's name lacks "parrot-sdd-env-", or it is a symlink or
            not a directory, not owned by this user, or has any group/other permission bit.
    """
    if not path.parent.name.startswith("parrot-sdd-env-"):
        raise _handoff_unreadable()
    uid = os.getuid() if hasattr(os, "getuid") else None
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        dir_fd = os.open(path.parent, flags)  # O_NOFOLLOW: a symlinked parent fails here
    except OSError:
        raise _handoff_unreadable() from None
    try:
        info = os.fstat(dir_fd)
    except OSError:
        os.close(dir_fd)
        raise _handoff_unreadable() from None
    if not stat.S_ISDIR(info.st_mode) or (uid is not None and info.st_uid != uid) or info.st_mode & 0o077:
        os.close(dir_fd)
        raise _handoff_unreadable()
    return dir_fd

# In read_env_handoff:
#  1. Docstring Raises: add "an unsafe parent directory (symlink, not a directory, foreign-owned, group/other
#     accessible or not parrot-sdd-env-); nothing inside such a parent is deleted".
#  2. First statement: dir_fd = _open_handoff_parent(path); wrap everything up to and including the unlink in
#     try: ... finally: os.close(dir_fd). The payload parsing after the unlink stays outside the try.
#  3. Open: fd = os.open(path.name, flags, dir_fd=dir_fd) if os.open in os.supports_dir_fd else os.open(path, flags)
#  4. Unlink: os.unlink(path.name, dir_fd=dir_fd) if os.unlink in os.supports_dir_fd else os.unlink(path)
# FILL IN: apply 1-4 to the existing body (lines 175-208) without changing any other branch — bounded by AC10.
```
**Why**: the parent check runs before any open or delete, so a failure leaves the directory untouched. Working
relative to the checked descriptor closes the gap between "checked" and "opened" (the spec's `dir_fd` rule).

### `feature_launcher.py` (MODIFY) — M5 in `_launch`
```python
# occurrences: 1 (verified: grep -c '^def launch(' feature_launcher.py) — :948
# AFTER — insert directly above "def launch(" (two blank lines around it):
_SESSION_RESTORED_NAMES: tuple[str, ...] = ("PATH", "HOME")
"""Forwarded names whose operator value is set in the new session instead of being removed (later windows)."""

# occurrences: 3; unique with the next line (verified: :1009-1010). REPLACE
#     env = dict(os.environ if base_env is None else base_env)
#     for key_to_clear in tuple(env):
# with:
    snapshot = dict(os.environ if base_env is None else base_env)  # operator values; never edited below
    env = dict(snapshot)
    for key_to_clear in tuple(env):

# occurrences: 1 — :1089. REPLACE lines 1089-1104 (pop loop .. NOTIFY_DESKTOP) with:
    desktop_keys = ("PATH", "HOME", "DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_RUNTIME_DIR")
    # Built before the forwarded names are popped: notifications need the operator's display values (AC7).
    desktop = {key: env[key] for key in desktop_keys if key in env}
    for forwarded in extra_env:  # never transmit a forwarded name through the tmux client or -e pairs
        env.pop(forwarded, None)
    handoff: Path | None = None
    started = False
    try:
        handoff = write_env_handoff(extra_env, base_env=snapshot) if extra_env else None
        env["PARROT_SDD_NOTIFY_FEATURE"] = ref.feature_id
        env["PARROT_SDD_NOTIFY_SLUG"] = ref.slug
        env["PARROT_SDD_NOTIFY_DESKTOP"] = json.dumps(desktop)

# occurrences: 1 — :1129. REPLACE the set-environment loop (1126-1129) with:
        for forwarded in sorted(extra_env):
            if forwarded in _SESSION_RESTORED_NAMES and forwarded in snapshot:
                # Later windows of the session keep the operator's PATH/HOME instead of none at all (AC8).
                command.extend((";", "set-environment", "-t", f"={name}:", forwarded, snapshot[forwarded]))
            else:  # name-only: mark the name removed in the new session (the child re-applies the value itself)
                command.extend((";", "set-environment", "-t", f"={name}:", "-r", forwarded))

# occurrences: 1 — :1134. AFTER "_require(_run(command, cwd=worktree, env=env))" insert:
        started = True  # from here on the child owns the handoff

# occurrences: 2; unique with the next line (verified: :1139-1140). REPLACE the except block with:
    except BaseException:
        # Remove the handoff only when no live child can read it; a starting child deletes it itself (AC9).
        if handoff is not None and (
            not started or not tmux_session_exists(name) or _dead_worker_status(name) is not None
        ):
            _discard_env_handoff(handoff)
        raise
```
**Why**: `snapshot` is taken before `PARROT_SDD_NOTIFY_*` keys are cleared, so both `write_env_handoff` and the
PATH/HOME restore see the operator's values. The cleanup keeps today's behaviour for every failure up to and including
`new-session`, and for a dead pane or a vanished session. Watch the name clash: in `_launch`, `name` is the tmux
session name, so use `key` in the desktop comprehension.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)
```python
# 1. :66-68 parametrization of test_parse_env_assignments_rejects_invalid_names: replace ("", "<empty>") with
#    ("", "argument 1") — a bare "" is now reported by position.
# 2. test_read_env_handoff_refuses_unsafe_files (:183): create private = handoff_dir / "parrot-sdd-env-test" with
#    private.mkdir(mode=0o700) and build every case (make, link, fifo, dir.json, missing.json) under private, so
#    the per-file checks still run behind a valid parent. Keep target.json in private for the whole test (it keeps
#    the directory non-empty, so _discard_env_handoff never removes it).
# 3. test_tmux_launch_hands_off_env_without_argv_or_client_env (:349): add "XDG_RUNTIME_DIR": str(handoff_dir) to
#    base; expect PARROT_SDD_NOTIFY_DESKTOP == {"PATH": "/usr/bin:/bin", "HOME": "/home/x", "DISPLAY": ":7",
#    "XDG_RUNTIME_DIR": str(handoff_dir)}; delete the "not any('DISPLAY' in item ...)" assertion; assert no
#    new-session item contains ":9".
# 4. test_tmux_new_session_failure_removes_handoff (:427) and test_tmux_transport_context_restored (:443): add
#    "XDG_RUNTIME_DIR": str(handoff_dir) to every base env dict — the handoff is now placed from the snapshot, and
#    without it _leftover_handoffs(handoff_dir) would check an empty directory.

# 5. New tests (names fixed by spec §4), placed after the test they extend:
def test_parse_env_assignments_bare_invalid_argument_not_echoed() -> None:
    """FILL IN: ["ok=1", "sk-secret-123"] -> exit 2; message has "argument 2", never "sk-secret-123" (AC12)."""


@posix_only
def test_read_env_handoff_refuses_unsafe_parent(handoff_dir: Path) -> None:
    """FILL IN: symlinked parrot-sdd-env- dir, a 0o750 one and an unprefixed 0o700 one -> exit 2, file kept,
    nothing applied (AC10)."""


def test_handoff_parent_reads_runtime_dir_from_snapshot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: os.environ XDG_RUNTIME_DIR=a, base_env XDG_RUNTIME_DIR=b -> handoff under b; base_env=None -> a
    (AC11)."""


def test_tmux_desktop_metadata_keeps_operator_values(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: operator DISPLAY=:7, --env DISPLAY=:9 -> metadata DISPLAY ":7"; no argv item contains ":9" (AC7)."""


def test_tmux_session_restores_operator_path_and_home(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: forward PATH, HOME, A -> "set-environment -t =<s>: PATH <operator PATH>" and HOME likewise, no
    "-r PATH"/"-r HOME", "-r A" kept; forwarded values absent from argv (AC8)."""


def test_detach_interrupt_keeps_handoff_for_live_child(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: stateful tmux_session_exists (False until new-session ran, then True); live pane; _await_worker_start
    raises KeyboardInterrupt -> the handoff file still exists (AC9)."""


def test_detach_dead_pane_discards_handoff(handoff_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """FILL IN: same setup, pane "1|1||python" -> LaunchError "exited"; no parrot-sdd-env-* left (AC9)."""
```
**Why**: with `_host(session=None)`, `tmux_session_exists` is real and `_tmux_spy` answers `has-session` with 1, so the
live-child test needs a stateful stub: otherwise "session gone" would discard the file and hide the regression.

### FILL IN checklist
- [ ] `read_env_handoff` body woven onto `dir_fd`; bounded by AC10 and "nothing deleted in a failed parent"
- [ ] seven new test bodies; bounded by AC7–AC12
- [ ] the four existing-test updates listed above; bounded by AC7, AC10, AC11, AC12

---

## Acceptance Criteria

- [ ] AC7: with `--env DISPLAY=:9` and operator `DISPLAY=:7`, `PARROT_SDD_NOTIFY_DESKTOP` contains `"DISPLAY": ":7"` and no `new-session` argument contains `:9`.
- [ ] AC8: forwarded PATH/HOME that the snapshot defines → `set-environment -t =<session>: PATH <operator value>` (HOME likewise), no `-r PATH`/`-r HOME`; other forwarded names keep `-r`.
- [ ] AC9: an exception after a successful `new-session` keeps the handoff while the pane is alive, removes it for a dead pane or a gone session; failures before or at `new-session` still remove it.
- [ ] AC10: `read_env_handoff` refuses (exit 2, value-free, nothing applied) a symlinked, foreign-owned, group/other-accessible or unprefixed parent.
- [ ] AC11: `write_env_handoff(..., base_env=...)` uses the snapshot's `XDG_RUNTIME_DIR`; `base_env=None` unchanged.
- [ ] AC12: `parse_env_assignments(["ok=1", "sk-secret-123"], {})` → exit 2, message names `argument 2`, never the text.
- [ ] AC13: the `_attach_session` docstring names tmux 2.1 for `attach-session -E` and cites CHANGES.
- [ ] Every test in `test_sdd_launch_env.py` passes; `ruff check` is clean on both files.

---

## Validation Commands

> From the worktree, prefix with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`

---

## Test Specification

See the blueprint; test names are fixed by spec §4 (rows M5, M6).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dev-loop-feature-launcher-fixes-2 --feature-id FEAT-1059`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6685 must be `done` in `sdd/tasks/index/dev-loop-feature-launcher-fixes-2.json`
4. **Verify the Codebase Contract** before writing any code; if anything moved, update the contract first
5. **Implement** exactly the files above; commit `feat(dev-loop-feature-launcher-fixes-2): TASK-6686 — <title>`
6. **Close** the task with the SDD close script and fill in the Completion Note

---

## Completion Note


- Task: TASK-6686
- Feature: dev-loop-feature-launcher-fixes-2
- Implementation SHA: f952258dc44af2b4349c77e410eeb8c4a276a47a
- Closed at (UTC): 2026-12-20T00:52:48+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 156s · Tokens: 2854k/15k |
