# TASK-7000: Persist and show why a watcher stopped

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6999
**Assigned-to**: unassigned
**Discovered-from**: `issue:426c3c865a1c`

---

## Context

`issue:426c3c865a1c`: the watcher's stderr goes to a tmux pane that closes when the process
exits, and there is no log file. `arm` can only report "the watcher exited before watching", and
a report-write failure removes the state, so `status` shows only "not armed". Implements spec §2
item 7 and §3 Module 6.

Design (fixed by the spec):
- `_complain` also appends its text to a `ContextVar` sink while `watch` runs.
- A watcher whose environment carries `PARROT_SUPERVISION_RUN_ID` and that ends with a non-zero
  code writes `last-failure.json` (0600, atomic) in the state directory:
  `{"schema_version": 1, "run_id": …, "recorded_at": <UTC ISO-8601>, "message": …}`.
- `arm` prints the recorded message when its watcher died before `watching`; a launch that passes
  the launch check deletes an older record.
- Text `status` prints `Last watcher failure (<recorded_at>): <message>`. `status --json` is unchanged.

---

## Scope

**Ladder**: R7 · reuses `worker_notification.write_json` (created by TASK-6999; today `_write`, verified: `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py:71`) · est. 60 LOC

- Constants `_FAILURE_NAME`, `_FAILURE_LIMIT`; `ContextVar` `_FAILURE_SINK`.
- `_complain` feeds the sink.
- New private functions `_record_failure` and `_load_failure`.
- Wiring in `watch`, `_arm`, `_await_watching` and `_status`.
- Five tests.

**NOT in scope**:
- `status --json` (prints the state document or `null`, as today).
- `_cancel` (it never deletes the record).
- `state.json` and its schema.
- A log file, a `logging` handler or a new CLI option.
- The wiki page (TASK-7002 owns it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Failure sink, record writer/reader, wiring |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Five new tests |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; earlier tasks of this feature shift them.
TASK-6999 has already removed the gate lines from `watch` and renamed the JSON writer.

### Verified Imports
```python
from contextvars import ContextVar  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:6
from datetime import datetime, timezone  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:8
from parrot.sdd.scripts.worker_notification import write_json  # created by TASK-6999 (rename of _write, worker_notification.py:71); import it inside the function, as _save_state does
from collections.abc import Callable, Sequence  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:3
import json  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:4
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
_RUN_ERRORS = (OSError, subprocess.SubprocessError, UnicodeError)  # line 65
_RUN_ID_ENV = "PARROT_SUPERVISION_RUN_ID"  # line 68
_SCHEMA_VERSION = 1  # line 69
_STATE_NAME = "state.json"  # line 70
_LOCK_NAME = "control.lock"  # line 71
_DISCOVERY_CACHE: ContextVar[dict[Path, "list[WorktreeReport] | None"] | None] = ContextVar(
    "supervision_discovery_cache", default=None
)  # line 98 — the ContextVar pattern to copy (set → token, reset(token) in finally)
logger = logging.getLogger(__name__)  # line 102
def _complain(text: str) -> None:  # line 781
    """Write one operator diagnostic."""
    sys.stderr.write(f"supervision: {text}\n")
def state_dir(env: Mapping[str, str] | None = None) -> Path:  # line 795 — creates the directory; may raise OSError
def _load_state(directory: Path) -> dict[str, object] | None:  # line 875 — opens with os.O_RDONLY | os.O_NOFOLLOW
def _remove_state(directory: Path) -> None:  # line 917
def _arm(...) -> int:  # line 1121; inside `with _locked(directory):` (lines 1175-1183):
    #         refusal = _launch_refusal(directory, run, proc_root)
    #         if refusal is not None:
    #             _complain(refusal)
    #             return 2
    #         created = _create_session(run, argv)
def _await_watching(directory: Path, run_id: str, *, run, clock, wall_clock, sleep, proc_root) -> int:  # line 1212; lines 1246-1247:
    #     cause = "did not acknowledge in time" if expired else "exited before watching"
    #     _complain(f"the watcher {cause}")
def _claim(*, quiet_minutes, grace_seconds, dry_run, run=_run, wall_clock=time.time, proc_root=Path("/proc"),
           env=None, platform=sys.platform, pid=None) -> _Claim | None:  # line 1265 — complains and returns None on refusal
def _status(*, as_json: bool, run=_run, proc_root=Path("/proc"), env=None, platform=sys.platform) -> int:  # line 1402; lines 1443-1467:
    #     if problem is not None:
    #         _complain(problem)
    #     if as_json:
    #         if state is not None or problem is None:
    #             _say(json.dumps(state))
    #         return 1 if problem else 0
    #     if state is None:
    #         if problem is None:
    #             _say("Supervisor: not armed")
    #         report = _newest_report(directory)
    #         if report:
    #             _say(f"Newest report: {report}")
    #         return 1 if problem else 0
    #     ... (armed output) ...
    #     report = state.get("report_path") or _newest_report(directory)
    #     if report:
    #         _say(f"Report: {report}")
    #     return 1 if problem else 0
def watch(*, quiet_minutes: float, grace_seconds: float, dry_run: bool, run: Runner,
          clock: Callable[[], float] = time.monotonic, wall_clock: Callable[[], float] = time.time,
          sleep: Callable[[float], None] = time.sleep, proc_root: Path = Path("/proc"),
          env: Mapping[str, str] | None = None) -> int:  # line 1750; body after TASK-6999:
    #     values = os.environ if env is None else env
    #     try:
    #         claim = _claim(quiet_minutes=..., grace_seconds=..., dry_run=..., run=run, wall_clock=wall_clock,
    #                        proc_root=proc_root, env=values)
    #         if claim is None:
    #             return 2
    #         return _watch_claimed(claim, quiet_seconds=quiet_minutes * 60, grace_seconds=grace_seconds,
    #                               dry_run=dry_run, run=run, clock=clock, wall_clock=wall_clock, sleep=sleep,
    #                               proc_root=proc_root, env=values)
    #     except (OSError, ValueError) as exc:
    #         _complain(str(exc))
    #         return 1

# packages/ai-parrot/tests/sdd/test_supervision.py
class Host:  # line 884 — .env (has HOME, XDG_STATE_HOME, PATH, DISPLAY), .proc, .directory (creates the state dir!),
             #   .state(), .clock.events, .arm(**options) -> int, .watching() -> str (run id), .status(*, as_json=False) -> int,
             #   .end(session_id) (removes the session and its proc entry), .sessions
def host(tmp_path, monkeypatch) -> Host:  # line 1038 (fixture)
def watch_host(host, monkeypatch) -> Host:  # line 1420 (fixture)
def run_watch(host, monkeypatch, *, grace: float = 15.0, dry_run: bool = False, cli: bool = False) -> int:  # line 1426
    # arms, then runs supervision.watch with env = {**host.env, _RUN_ID_ENV: <run id>} and
    # wall_clock = host.wall_offset + host.clock.now; the watcher session "$9" stays in host.sessions afterwards
def test_watch_failed_identity_probe_aborts_grace(watch_host: Host, monkeypatch: pytest.MonkeyPatch) -> None:  # line 1702 (no decorator)
```

### Does NOT Exist
- ~~`supervision._record_failure`, `supervision._load_failure`, `supervision._FAILURE_SINK`, `_FAILURE_NAME`, `_FAILURE_LIMIT`~~ — this task creates them
- ~~`last-failure.json` anywhere in the repository~~ — new file, written only by `_record_failure`
- ~~`worker_notification._read` as a public reader~~ — it is private and checks a fixed mode; `_load_failure` opens the file itself
- ~~`_claim` returning a reason string~~ — it returns `_Claim | None`; the reason is only complained, which is why the sink exists
- ~~a `"failure"` / `"last_failure"` key in `state.json`~~ — the record is a separate file
- ~~`except Exception: ... return 1` in `watch`~~ — an unexpected exception is recorded and **re-raised** (see Key Constraints)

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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_complain",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#watch",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_arm",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_await_watching",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_status",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#state_dir"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- **Record only an owned run.** `_record_failure` is called only when the environment has a
  non-empty `PARROT_SUPERVISION_RUN_ID`. A `watch` without it must not call `state_dir` after the
  refusal: `test_preflight_refuses_worker_markers` and `test_invalid_durations` assert that the
  state directory does not exist.
- **Never swallow an unexpected exception.** The tests' doubles raise `AssertionError` from inside
  the watcher (scripted events, unexpected argv). `watch` may append a message for such an
  exception, but it must re-raise it. Only `(*_RUN_ERRORS, ValueError)` become exit 1.
- **Best effort.** `_record_failure` and `_load_failure` never raise `OSError`/`ValueError` to their caller and never change an exit code.
- The sink is always reset in a `finally`.
- `status --json` output must stay byte-for-byte what it is today.

### References in Codebase
- `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:715` — `write_report` sets and resets `_DISCOVERY_CACHE`
- `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:875` — `_load_state`, the `O_NOFOLLOW` read to mirror

---

## Implementation Blueprint

### Steps (in order)
1. Constants and the sink; `_complain` — *why*: everything else depends on them.
2. `_record_failure` and `_load_failure`, placed directly below `_remove_state`.
3. `watch` — collect, record, return.
4. `_arm` (delete an older record) and `_await_watching` (print the reason).
5. `_status` (text line).
6. Tests; run the Validation Command and `ruff check`.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# AFTER `_LOCK_NAME = "control.lock"` insert:
_FAILURE_NAME = "last-failure.json"
_FAILURE_LIMIT = 2000  # characters of diagnostics kept

# AFTER the `_DISCOVERY_CACHE` definition (its closing parenthesis line) insert:

# Diagnostics printed by the running watcher, kept so a failed run can persist why it stopped.
_FAILURE_SINK: ContextVar[list[str] | None] = ContextVar("supervision_failure_sink", default=None)

# REPLACE the function `_complain` with:
def _complain(text: str) -> None:
    """Write one operator diagnostic and keep it for the running watcher's failure record."""
    sink = _FAILURE_SINK.get()
    if sink is not None:
        sink.append(text)
    sys.stderr.write(f"supervision: {text}\n")

# AFTER the function `_remove_state` insert:
def _record_failure(
    env: Mapping[str, str], run_id: str, messages: Sequence[str], wall_clock: Callable[[], float]
) -> None:
    """Persist why an owned watcher run stopped.

    Best effort: the pane that showed the diagnostics closes with the process, so this record is
    the only trace, but failing to write it never raises and never changes the exit code.

    Args:
        env: The watcher's environment, used to resolve the state directory.
        run_id: The run ID ``arm`` forwarded to this watcher.
        messages: Every diagnostic the watcher printed, in order.
        wall_clock: UTC epoch clock.
    """
    from parrot.sdd.scripts.worker_notification import write_json

    record = {
        "schema_version": _SCHEMA_VERSION,
        "run_id": run_id,
        "recorded_at": datetime.fromtimestamp(wall_clock(), tz=timezone.utc).isoformat(),
        "message": "; ".join(messages)[:_FAILURE_LIMIT],
    }
    try:
        written = write_json(state_dir(env) / _FAILURE_NAME, record)
    except OSError as exc:
        logger.warning("cannot record the watcher failure: %s", exc)
        return
    if not written:
        logger.warning("cannot record the watcher failure in %s", _FAILURE_NAME)


def _load_failure(directory: Path) -> dict[str, str] | None:
    """Return ``run_id``, ``recorded_at`` and ``message`` of the last watcher failure.

    Returns:
        The three fields, or ``None`` when there is no record or it is unreadable. Never raises.
    """
    try:
        descriptor = os.open(directory / _FAILURE_NAME, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
            record = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict):
        return None
    fields = {key: record.get(key) for key in ("run_id", "recorded_at", "message")}
    if not all(isinstance(value, str) for value in fields.values()):
        return None
    return fields
```

`watch` — keep the signature, replace the body (docstring included) with:
```python
    """Claim the matching arm launch and watch until disarm, dispatch or failure.

    A run started by ``arm`` that ends with a non-zero code records its diagnostics in
    ``last-failure.json``, because the pane that showed them closes with the process.
    """
    values = os.environ if env is None else env
    messages: list[str] = []
    token = _FAILURE_SINK.set(messages)
    code = 1  # an exception that escapes below is a failed run
    try:
        try:
            claim = _claim(
                quiet_minutes=quiet_minutes,
                grace_seconds=grace_seconds,
                dry_run=dry_run,
                run=run,
                wall_clock=wall_clock,
                proc_root=proc_root,
                env=values,
            )
            if claim is None:
                code = 2
            else:
                code = _watch_claimed(
                    claim,
                    quiet_seconds=quiet_minutes * 60,
                    grace_seconds=grace_seconds,
                    dry_run=dry_run,
                    run=run,
                    clock=clock,
                    wall_clock=wall_clock,
                    sleep=sleep,
                    proc_root=proc_root,
                    env=values,
                )
        except (*_RUN_ERRORS, ValueError) as exc:
            _complain(str(exc))
            code = 1
        except Exception as exc:
            messages.append(f"unexpected {type(exc).__name__}: {exc}")
            raise
    finally:
        _FAILURE_SINK.reset(token)
        run_id = values.get(_RUN_ID_ENV)
        if code != 0 and run_id and messages:
            _record_failure(values, run_id, messages, wall_clock)
    return code
```

`_arm` — inside `with _locked(directory):`, between the refusal check and `created = _create_session(run, argv)`:
```python
        # A record always belongs to this launch or to a run after it.
        (directory / _FAILURE_NAME).unlink(missing_ok=True)
```

`_await_watching` — replace the two lines `cause = …` / `_complain(f"the watcher {cause}")` with:
```python
    cause = "did not acknowledge in time" if expired else "exited before watching"
    record = _load_failure(directory)
    reason = f": {record['message']}" if record is not None and record["run_id"] == run_id else ""
    _complain(f"the watcher {cause}{reason}")
```

`_status` — text output only:
```python
# AFTER the `if as_json:` block (its `return 1 if problem else 0`), insert:
    failure = _load_failure(directory)
    failure_line = None if failure is None else f"Last watcher failure ({failure['recorded_at']}): {failure['message']}"

# In the `if state is None:` branch, directly before its `return 1 if problem else 0`, insert:
        if failure_line:
            _say(failure_line)

# At the end of the function, directly before the final `return 1 if problem else 0`, insert:
    if failure_line:
        _say(failure_line)
```

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# INSERT all five directly above `def test_watch_failed_identity_probe_aborts_grace(` (no decorator)
def test_watch_failure_is_recorded_and_shown(
    watch_host: Host, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A watcher that fails leaves its reason in the state directory and status shows it (issue:426c3c865a1c)."""
    host = watch_host

    def failed_report(*args: object, **kwargs: object) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(supervision, "write_report", failed_report)
    assert run_watch(host, monkeypatch) == 1
    host.end("$9")  # the pane closes with the process
    assert host.state() is None

    record_path = host.directory / "last-failure.json"
    assert record_path.stat().st_mode & 0o777 == 0o600
    record = json.loads(record_path.read_text())
    assert record["schema_version"] == 1
    assert len(record["run_id"]) == 32
    assert "disk full" in record["message"]
    assert record["recorded_at"].endswith("+00:00")

    capsys.readouterr()
    assert host.status() == 0
    out = capsys.readouterr().out
    assert "Supervisor: not armed" in out
    assert f"Last watcher failure ({record['recorded_at']}): " in out
    assert "disk full" in out
    assert host.status(as_json=True) == 0
    assert capsys.readouterr().out == "null\n"


def test_arm_reports_the_watcher_reason_and_rearm_clears_it(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """arm prints the reason of its own watcher only, and a new launch deletes an older record."""

    def die_with(run_id_of: Callable[[], str]) -> Callable[[], None]:
        def child() -> None:
            supervision._record_failure(host.env, run_id_of(), ["no live sdd- worker session to watch"], lambda: 0.0)
            host.end("$9")

        return child

    host.clock.events.append(die_with(lambda: host.state()["run_id"]))
    assert host.arm() == 1
    assert "the watcher exited before watching: no live sdd- worker session to watch" in capsys.readouterr().err

    host.clock.events.append(die_with(lambda: "another-run"))
    assert host.arm() == 1
    err = capsys.readouterr().err
    assert "the watcher exited before watching\n" in err
    assert "no live sdd-" not in err

    host.watching()
    assert not (host.directory / "last-failure.json").exists()


def test_direct_watch_records_nothing(host: Host) -> None:
    """A watch that no arm launched is refused and leaves no record and no state directory."""
    code = supervision.watch(
        quiet_minutes=30.0, grace_seconds=120.0, dry_run=True, run=host, proc_root=host.proc, env=dict(host.env)
    )
    assert code == 2
    assert not Path(host.env["XDG_STATE_HOME"]).exists()


def test_unreadable_failure_record_is_ignored(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """A malformed record never changes the status result."""
    record_path = host.directory / "last-failure.json"
    for content in ("{not json", json.dumps({"run_id": 1, "recorded_at": "x", "message": "y"}), "[]"):
        record_path.write_text(content)
        capsys.readouterr()
        assert host.status() == 0
        assert "Last watcher failure" not in capsys.readouterr().out


def test_status_shows_failure_while_armed(host: Host, capsys: pytest.CaptureFixture[str]) -> None:
    """The failure line is printed below the armed status as well."""
    host.watching()
    supervision._record_failure(host.env, "earlier-run", ["earlier trouble"], lambda: 0.0)
    capsys.readouterr()
    assert host.status() == 0
    out = capsys.readouterr().out
    assert "Supervisor: armed (phase watching)" in out
    assert "Last watcher failure (1970-01-01T00:00:00+00:00): earlier trouble" in out
    assert host.status(as_json=True) == 0
    assert "Last watcher failure" not in capsys.readouterr().out
```
**Why `host.end("$9")` in the first test**: `run_watch` leaves the watcher session in the fake
tmux. With no state and a `parrot-supervision` session still listed, `status` would report
`unknown` and exit 1. A real pane closes when the watcher exits.

---

## Acceptance Criteria

Covers: AC11, AC12, AC13, AC16

- [ ] An owned watcher that exits non-zero writes `last-failure.json` (0600) with `schema_version`, `run_id`, `recorded_at`, `message`
- [ ] A `watch` without a run id writes nothing and creates no state directory
- [ ] `arm` prints `the watcher exited before watching: <message>` only for a record of its own run
- [ ] A launch that passes the launch check deletes an older record
- [ ] Text `status` prints the failure line, armed or not; `status --json` is unchanged; a malformed record is ignored
- [ ] An unexpected exception inside `watch` is re-raised, not converted into an exit code
- [ ] No new public symbol; `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

---

## Test Specification

The five blueprint tests plus the whole existing file. Pay attention to
`test_preflight_refuses_worker_markers`, `test_invalid_durations` and `test_watch_requires_owned_launch`:
they call `_claim` directly and must see no state directory and no state change.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6999 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-7000 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-7000
- Feature: scripts-supervision-fixes
- Implementation SHA: 247c7ff6bceeb7d8fb9d1e691b4b48bd5acb2d3c
- Closed at (UTC): 2027-01-01T02:45:05+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 75s · Tokens: 93148 |
