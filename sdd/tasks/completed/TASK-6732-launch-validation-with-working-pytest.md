# TASK-6732: Launch validation through a pytest that starts

**Feature**: FEAT-1074 — Restart-safe native recovery and reviewed handoff routing
**Spec**: `sdd/specs/sdd-coder-engine-fixes-8.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:67ce408b3a5f`

## Context

Spec §3 Module 4. The validation plan launches a bare `pytest`, resolved on the engine's inherited `PATH`. The FEAT-1074 worker was started from a shell whose `PATH` had `~/.local/bin` but not the project `.venv/bin`; `~/.local/bin/pytest` dies with `ModuleNotFoundError: No module named 'pytest'`. Every gate then reported `no_report`, exit 1, which reads as a red delivery. `baseline.classify_failures` already runs `sys.executable -m pytest`, so the engine's interpreter is an established fallback.

## Scope

- Probe the pytest launchers with `--version`, in this order: `pytest` from `PATH`, then `sys.executable -m pytest`. Use the first that exits 0. The order keeps today's behaviour whenever the `PATH` pytest works, including foreign repositories whose own venv is on `PATH`.
- Launch every invocation whose `argv[0]` is `pytest` through that launcher (first and chained ones). `Invocation.argv` stays bare: reports, green cache and plan output read it.
- When no launcher starts, spawn nothing and settle the request with a `blocked` verdict made of `environment_error` pytest reports whose diagnostic names each launcher and its error.
- Add `declares_pytest` so TASK-6733 can ask whether a set of tasks needs pytest at all.

**NOT in scope**: engine handling of the blocked verdict and pre-dispatch refusal (TASK-6733); `select_tests.py`; vitest, cargo and extension runners; `PATH` handling in the launcher.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py` | MODIFY | Launcher probe, launch substitution, blocked settlement |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py` | MODIFY | Regression coverage |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Already imported in `background.py`: `asyncio`, `os`, `shlex`, `subprocess`, `Path`, `Dict`, `Optional`, `Sequence`, `Tuple`, `RunReport`, `build_verdict`, `test_report`. Add the stdlib imports `sys` and `tempfile`. No dependencies added.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:504` — `ValidationSupervisor.start` (`async def start(`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:1110` — `ValidationSupervisor._prepare_invocation` returns `(prepared, argv, report_path)`; called by `start` and `_supervise`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:1247` — `ValidationSupervisor._persist_verdict_and_settle(*, execution_id, handle, log_path, verdict, outcome, exit_code)`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:895` — `ValidationSupervisor._load_declared_commands(index_path, worktree, task_ids) -> list[list[str]]` (static; raises `ValueError` on a malformed index)
- `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/datatypes.py:152` — `RunReport(runner, suite, tests, passed, failed, errors, skipped, duration_s, exit_code, status, ..., diagnostic="")`
- `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/verdict.py` — `build_verdict` maps any `environment_error` report to status `blocked` and copies `diagnostic` into the notes
- `packages/ai-parrot/src/parrot/flows/dev_loop/test_scope/report.py` — `suite_name(invocation)`

### Does NOT Exist

- ~~`BackgroundRunner`~~ — the issue names it, the class is `ValidationSupervisor`
- ~~a `python` or `runner_path` setting in `RunnerConfig` or `.parrot/test_runners.toml`~~
- ~~a project-venv resolver in `parrot.sdd`~~ — do not add one

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py#ValidationSupervisor.__init__",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py#ValidationSupervisor.start",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py#ValidationSupervisor._prepare_invocation"
  ]
}
```

## Implementation Blueprint

### Steps (in order)

1. Add the module-level probe, because it must run in a thread and be patchable by tests.
2. Store the launcher on the supervisor and substitute it in `_prepare_invocation`, because both launch sites go through that method.
3. Settle as blocked in `start` before anything is spawned.
4. Add the tests.

### MODIFY `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py`

```python
# AFTER — insert below `_TERMINATE_GRACE_SECONDS = 5.0` (occurrences: 1)
#: Bound on one `pytest --version` launcher probe.
_PYTEST_PROBE_TIMEOUT_S = 20


def _probe_pytest_launchers() -> Tuple[Optional[Tuple[str, ...]], str]:
    """Return the first pytest launcher that starts, or ``None`` plus why each one failed.

    The ``PATH`` pytest comes first (a foreign repository's own venv), then the engine's interpreter, which
    ``baseline.classify_failures`` already uses. Probed outside the worktree so that a delivered ``conftest.py``
    can never look like a broken runner.
    """
    problems: list[str] = []
    for launcher in (("pytest",), (sys.executable, "-m", "pytest")):
        try:
            done = subprocess.run(
                [*launcher, "--version"],
                cwd=tempfile.gettempdir(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=_PYTEST_PROBE_TIMEOUT_S,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            problems.append(f"{shlex.join(launcher)}: {exc}")
            continue
        if done.returncode == 0:
            return launcher, ""
        # FILL IN: append launcher, exit code and the last non-empty stderr/stdout line — bounded by AC-3
    return None, "; ".join(problems)
```

```python
# AFTER — insert below `self._verdict_refs: Dict[Tuple[str, str], EvidenceRef] = {}` (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:502, occurrences: 1)
        # Last launcher that passed the probe; the probe runs again on every request that needs pytest.
        self._pytest_launcher: Tuple[str, ...] = ("pytest",)

    async def resolve_pytest_launcher(self) -> Tuple[Optional[Tuple[str, ...]], str]:
        """Probe the pytest launchers and remember the healthy one; ``None`` plus a diagnostic when none starts."""
        launcher, diagnostic = await asyncio.to_thread(_probe_pytest_launchers)
        if launcher is not None:
            self._pytest_launcher = launcher
        return launcher, diagnostic

    def declares_pytest(self, index_path: Path, worktree: Path, task_ids: Sequence[str]) -> bool:
        """Return whether any of the tasks' declared validation commands is a pytest command."""
        return any(command[:1] == ["pytest"] for command in self._load_declared_commands(index_path, worktree, task_ids))
```

```python
# BEFORE — insert above `launched_keys = await asyncio.to_thread(green_cache.target_keys, worktree, plan)` in `start`
# (verified: packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/background.py:663, occurrences: 1)
            pytest_invocations = [item for item in plan.invocations if item.argv[:1] == ("pytest",)]
            if pytest_invocations:
                launcher, diagnostic = await self.resolve_pytest_launcher()
                if launcher is None:
                    # FILL IN: append the selection header and the diagnostic to log_path, build one
                    # RunReport(status="environment_error", exit_code=127, diagnostic=diagnostic) per pytest
                    # invocation, settle through _persist_verdict_and_settle(outcome="failed", exit_code=127)
                    # and return registration — bounded by AC-3; mirror the empty-plan branch above
                    ...
                if launcher != ("pytest",):
                    self.logger.warning("PATH pytest does not start; validating with %s", shlex.join(launcher))
```

```python
# BEFORE — insert above `return prepared, argv, report_path` in `_prepare_invocation` (occurrences: 1)
        if argv[:1] == ["pytest"]:
            argv = [*self._pytest_launcher, *argv[1:]]
```

**Why**: `argv` is what gets executed, `prepared.argv` is what gets recorded; only the first changes. Use `subprocess.run` in a thread for the probe, not `asyncio.create_subprocess_exec`: existing tests replace that function on the shared `asyncio` module. Probe on every request, because the host can be repaired or broken while the engine lives.

### MODIFY `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py`

Insert before `async def test_exit_signal_and_deadline_receipts` (occurrences: 1). Put executable stub scripts named `pytest` in a `tmp_path` directory and prepend it to `PATH` with `monkeypatch.setenv`; patch `protected_argv` to an identity function as the neighbouring tests do.

### FILL IN checklist

- [ ] Probe failure line (launcher, exit code, last output line)
- [ ] Blocked settlement in `start`
- [ ] Tests for AC-1 to AC-5

## Acceptance Criteria

- [ ] AC-1: with a `PATH` pytest that exits 1 on `--version`, the child is started as `sys.executable -m pytest ...`, for the first and for a chained invocation.
- [ ] AC-2: with a healthy `PATH` pytest the executed argv is unchanged, and recorded `Invocation.argv` starts with `pytest` in both cases.
- [ ] AC-3: when no launcher starts, no test process is spawned, the handle settles, and `wait_verdict` returns status `blocked` with an `environment_error` pytest runner and a note naming both launchers and their errors.
- [ ] AC-4: a plan without pytest invocations never probes.
- [ ] AC-5: a `conftest.py` in the worktree that raises on import does not affect the probe.

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_validation.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_contract.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_task_tier.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_background_mcp.py -q`

## Completion Note

- Task: TASK-6732
- Feature: sdd-coder-engine-fixes-8
- Implementation SHA: ba1c355ac30e6659e72d7600a5aaaaac19435ba7
- Closed at (UTC): 2026-12-21T22:57:17+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 350s · Tokens: n/a |

### Review fixes (feature review)
- aa30d007b4: private probe directory (critical) and prefixed pytest commands. Feedback coder-feedback:cfdb319396856e3dfc44b6e7.
