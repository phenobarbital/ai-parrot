---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
tags: [repl-worker, sandbox, security]
docs:
  policy: required
  pages:
    - wiki/tools/repl-worker-sandbox.md
---

# Feature Specification — REPL worker closed-loop lifecycle and stage B filesystem isolation

**Feature ID**: FEAT-1060
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:ad801468

## 1. Problem

FEAT-1046 (`repl-worker-pool-lifecycle-redesign`) shipped shared per-agent REPL pools (stage B, off by default) and a
process-wide worker budget. Its follow-up commits `fb2cd2c4c2` and `8da09b3930` fixed most review findings. Four
are still open:

- issue:0d6a736cd5cd (major) — `_reclaim_closed_loops()` frees the slots of pools whose event loop closed, but a slot
  reserved by `WorkerPool._reserve()` for a spawn still in flight when the loop closed is never returned, and a
  reclaimed handle keeps its host-side control pipes and executors open.
- issue:06a7086360d5 (minor) — a pool that started a worker on loop A and is shut down on loop B raises
  `RuntimeError('Event loop is closed')` from `WorkerHandle.kill()` → `_fail_ready()`, because the readiness future and
  the handle's tasks belong to loop A. The FEAT-1046 test works around it with `kill_now()`.
- issue:4195069b6453 (major, vulnerability) — every shared worker runs in its own 0700 directory under
  `STATIC_DIR/reports/repl_sessions/<token>/`, but with the server's full file permissions. One identity can read
  another identity's output when it knows the path; isolation is not enforced by the operating system.
- issue:3c894c96d7d1 (minor) — a worker that ran user code is replaced at turn end; FEAT-1046 AC4 expects warm reuse.
  The reviewer showed a reset cannot prove a process is clean (a patched `DataFrame` method survives). **Owner decision
  (2026-12-20): accept this behaviour and amend AC4; no reuse code.**

## 2. Scope and worktree

One worktree from origin/dev. Stage B stays off by default. Turn scope (stage A) behaviour, the code gate and the
default `WorkerConfig` are unchanged, except for the closed-loop fixes, which apply to every pool.

Non-goals:
- The code-gate deny list (`np.save`, `np.load`, `to_pickle`, …) — issue:ebb0fe50bccb is claimed by another
  `/sdd-fix` session (`agent:sdd-fix:37cdea1f`); this feature does not touch
  `packages/ai-parrot/src/parrot/security/python_sanitizer.py`.
- Warm reuse of a worker that ran code, by reset or by fork server (owner decision above).
- Filesystem isolation on non-Linux hosts. Agent scope is refused there; turn scope keeps working.
- Isolation of turn-scope (private) workers. `fs_isolation` is set only by the registry.
- Deferred: issue:c0ff66ad0b62 and issue:760557dc5e1d (`manager.py`) were fixed by `fb2cd2c4c2` but belong to
  another group; closing them is not this feature's job.

## 3. Module breakdown and interface skeletons

### M1 — Closed-loop-safe handle teardown

issue:06a7086360d5, issue:0d6a736cd5cd

- `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` (WorkerHandle._fail_ready, WorkerHandle.kill,
  WorkerHandle.retire, WorkerHandle._retire_once, WorkerHandle.kill_now). `_fail_ready()` returns without touching
  `self._ready` when that future's loop is closed. `kill()` and `retire()` succeed when called on a running loop
  other than the closed one the handle started on: futures and tasks bound to a closed loop are dropped (never
  cancelled, awaited or resolved), the process is killed and reaped, and no `RuntimeError` escapes. Behaviour on the
  handle's own live loop is unchanged.
- Add `WorkerHandle.close_now() -> bool`: loop-free teardown for a handle whose loop is closed. It kills and reaps the
  child like `kill_now()`, closes the host-side control pipe file objects (`self._to_worker`, `self._from_worker`)
  and shuts down the handle's executors without waiting. Idempotent. Returns `True` once no child is left.
- `packages/ai-parrot/tests/repl_worker/test_handle.py`. Add tests: `kill()` from a second loop after the first
  closed; `close_now()` closes both pipes and is idempotent.

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py  (modifies class WorkerHandle)
def close_now(self) -> bool:
    """Kill, reap and close the host side without an event loop (the owning loop is closed).

    Returns:
        True once no child process is left; the control pipes are closed either way.
    """
```

### M2 — Reclaim in-flight reservations of closed-loop pools

issue:0d6a736cd5cd

- `packages/ai-parrot/src/parrot/tools/repl_worker/pool.py` (WorkerPool._reserve, WorkerPool._unreserve,
  _reclaim_closed_loops, the two spawn paths that call `self._reserve()` and later record `self._slots[handle] = budget`).
  Every budget returned by `_reserve()` is tracked as pending until it is bound to a handle in `self._slots` or released
  on the existing failure paths. `_reclaim_closed_loops()` also releases the pending reservations of a pool whose loop is
  closed and which has no borrows, and tears reclaimed handles down with `close_now()` instead of `kill_now()`. A slot is
  released at most once, whichever path runs first. `WorkerPool.shutdown()` called on a running loop tolerates tasks
  bound to the pool's closed former loop (maintenance and background tasks): they are dropped, never cancelled or awaited.
- `packages/ai-parrot/tests/repl_worker/test_pool.py`
  (TestRegistryHardening.test_a_pool_that_moved_to_another_loop_is_not_reclaimed). Clean up with
  `WorkerPool.shutdown()` on the second loop instead of `kill_now()`, and assert it raises nothing and leaves no child.
- `packages/ai-parrot/tests/repl_worker/test_pool.py`. Add tests: a pool whose loop closes while a spawn is in flight
  gives its slot back on the next process-ceiling check; a reclaimed handle's pipes are closed; a pool that moved to a live
  loop or has borrows keeps its pending reservations.

Depends on M1 (`close_now`).

### M3 — Landlock filesystem isolation for agent-scope workers

issue:4195069b6453

- New `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`. Linux Landlock through `ctypes` (no new
  dependency): syscalls `landlock_create_ruleset` (444), `landlock_add_rule` (445), `landlock_restrict_self` (446),
  plus `prctl(PR_SET_NO_NEW_PRIVS)`. Handle every filesystem access right the running ABI knows (v1 rights, plus REFER
  from v2, TRUNCATE from v3 and IOCTL_DEV from v5 when the ABI has them).
- `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` (WorkerConfig). Add `fs_isolation: bool = False` next
  to `chdir_to_output`. It reaches the worker through the existing `WorkerConfig.model_validate_json(argv[0])`.
- `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` (serve). After `os.chdir(output_dir)` and before the
  ready frame, when `config.fs_isolation` is set: point `TMPDIR`, `tempfile.tempdir` and `MPLCONFIGDIR` at the
  worker's own directory, then call `restrict_filesystem()`. Any failure is fatal before the ready frame, so the host
  gets a `WorkerBootstrapError` (fail closed). `setup_code` and the namespace bootstrap run before the restriction.
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (ReplPoolRegistry._effective, ReplPoolRegistry.register).
  `_effective()` also sets `fs_isolation=True`. `register()` raises `RuntimeError` before creating a pool when
  `landlock_abi() < 1`; `BotManager._register_repl_agent` already catches it and keeps the agent on turn scope
  (`packages/ai-parrot-server/src/parrot/manager/manager.py:1628-1629`, unchanged).
- Arrow DataFrame injection attaches `/dev/shm/<name>` from the worker (`transport.py` `decode_dataframe_from_shm`), so
  the ruleset grants file-only access beneath `/dev/shm` (read and write, no listing, no create or remove), and
  `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py` (encode_dataframe) names each block
  `psm_` + `secrets.token_hex(12)` (96 random bits) instead of the default 32-bit name, so a confined worker cannot guess
  another worker's block.
- `restrict_filesystem()` fails closed when a Python thread other than the main thread exists, because threads started
  before the restriction stay unrestricted.
- `packages/ai-parrot/tests/repl_worker/test_pool.py`: registry test classes skip when `landlock_abi() < 1` (no other
  change), because `register()` now refuses agent scope on such hosts.
- New `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py`.

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py  (new)
class FilesystemIsolationError(RuntimeError):
    """Landlock is unavailable or refused the ruleset; the worker must not serve."""

def landlock_abi() -> int:
    """Return the kernel's Landlock ABI version, or 0 when Landlock is unavailable (non-Linux, ENOSYS, EOPNOTSUPP)."""

def worker_read_paths(own_dir: Path) -> list[Path]:
    """Read-only roots a worker needs: sys.prefix, sys.base_prefix, sys.exec_prefix, existing sys.path directories,
    /usr, /lib, /lib64, /etc, /dev/null, /dev/urandom. Any path equal to or an ancestor of own_dir is dropped,
    so no rule grants access to a sibling worker's directory."""

def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None:
    """Restrict the CURRENT process: read and write own_dir, read and execute readable, nothing else.

    Raises:
        FilesystemIsolationError: Landlock is unavailable or a syscall fails.
    """
```

### M4 — Amend FEAT-1046 AC4 and document the isolation

issue:3c894c96d7d1, issue:4195069b6453 (docs)

- `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md` (§5 AC4, Revision History). Amend AC4: a PID is reused only
  for a same-identity turn that ran no user code; a turn that ran code retires its worker, and the next turn takes the
  prewarmed spare. Cite issue:3c894c96d7d1 and the 2026-12-20 owner decision. Add revision row 0.3.
- `wiki/tools/repl-worker-sandbox.md` (§7.4, §7.10). §7.4 states that retiring after code is by design. §7.10 replaces
  the "not enforced by the operating system" bullet with the Landlock behaviour: what a worker can read and write, that
  agent scope is refused without Landlock, and that the code gate gap is tracked as issue:ebb0fe50bccb. The warm-reuse
  bullet leaves "Before enabling stage B". The "What this is not" note near the top says agent-scope workers are confined
  by Landlock to their own directory, while turn-scope workers keep the host's file permissions.
- New `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py`: the wiki §7.10 names Landlock, and the amended AC4
  says a worker that ran code is retired.

Depends on M3.

## 4. Test specification

Real worker processes where the module already uses them (`test_pool.py`, `test_handle.py`). Landlock tests restrict a
throwaway `python -c` subprocess or a registry worker, never the pytest process. Tests that need Landlock skip when
`landlock_abi() == 0`; the refusal path monkeypatches the probe.

| Test | Module | Checks |
|---|---|---|
| kill from a second loop | M1 | `kill()` on loop B for a handle started on closed loop A raises nothing and leaves no child |
| close_now | M1 | both pipes closed, child reaped, second call is a no-op |
| moved-pool shutdown | M2 | the FEAT-1046 loop-move test cleans up with `shutdown()` |
| in-flight reservation reclaim | M2 | loop closed mid-spawn → slot back on the next ceiling check, released once |
| reclaim closes pipes | M2 | a reclaimed handle's `_to_worker`/`_from_worker` are closed |
| live or borrowed pool untouched | M2 | pending reservations of a live-loop or borrowed pool are kept |
| abi probe | M3 | `landlock_abi()` returns an int ≥ 0 and never raises |
| read paths drop ancestors | M3 | no returned path equals or contains `own_dir` |
| restricted subprocess | M3 | can write its own dir and import a stdlib module; cannot read a sibling dir, write outside, or read `$HOME` |
| registry worker isolated | M3 | an agent-scope worker bootstraps with `fs_isolation=True` and cannot read another worker's directory |
| refusal without Landlock | M3 | `register()` raises `RuntimeError` and creates no pool when the probe returns 0 |
| docs | M4 | wiki §7.10 names Landlock; AC4 amended |

### Validation Contract

tests:
- packages/ai-parrot/tests/repl_worker/test_handle.py
- packages/ai-parrot/tests/repl_worker/test_pool.py
- packages/ai-parrot/tests/repl_worker/test_fs_isolation.py
- packages/ai-parrot/tests/repl_worker/test_worker.py
- packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py
- packages/ai-parrot/tests/repl_worker/test_transport.py
- packages/ai-parrot/tests/tools/working_memory/task_memory/test_strict_worker_transport.py
- packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py
markers: none

### Validation Notes

Run from the worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src`. `test_pool.py` spawns real
workers; it has run green on this host.

## 5. Acceptance criteria

- [ ] `WorkerPool.shutdown()` on a new loop succeeds for workers started on a closed loop and leaves no child (06a7086360d5).
- [ ] No `RuntimeError('Event loop is closed')` from `kill()`, `retire()` or `_fail_ready()` on that path.
- [ ] A slot reserved for a spawn in flight when its loop closed is returned on the next process-ceiling check, exactly once (0d6a736cd5cd).
- [ ] Reclaimed handles leave no open control pipe; live-loop and borrowed pools are never reclaimed.
- [ ] An agent-scope worker reads and writes only its own directory and reads the Python install and system libraries; it cannot read a sibling worker's directory (4195069b6453).
- [ ] A Landlock failure in the worker fails bootstrap; agent-scope registration without Landlock raises, and the manager keeps the agent on turn scope.
- [ ] Turn-scope workers and the default `WorkerConfig` behave as before.
- [ ] FEAT-1046 AC4 and the wiki say a worker that ran code is retired by design (3c894c96d7d1).
- [ ] `parrot sdd techwiki check` passes for `wiki/tools/repl-worker-sandbox.md`.
- [ ] A confined worker can attach an injected Arrow block but cannot list `/dev/shm`; block names carry 96 random bits.
- [ ] No new dependency, no change to `python_sanitizer.py` or `manager.py`.

## 6. Codebase contract

Verified on origin/dev `6a81cf4f07`:

- `pool.py:289` `_slot_owners`; `pool.py:292` `def _reclaim_closed_loops() -> None:` (uses `handle.kill_now()`);
  `pool.py:493` `def _reserve(self)`; `pool.py:523` `def _unreserve(self, budget)`; `pool.py:530` `def _release_slot`;
  spawn sites `budget = self._reserve()` at `pool.py:668` and `:1001`, bound by `self._slots[handle] = budget` at
  `:699` and `:1112`, failure releases at `:742`, `:1021`, `:1124`; `pool.py:1203` `async def shutdown(self, *, deadline=None)`.
- `handle.py:351-400` control pipes `self._to_worker` / `self._from_worker` (`os.fdopen`); `handle.py:278`
  `self._lifecycle_executor`; `handle.py:567` `def _fail_ready`; `handle.py:929` `def kill_now(self) -> bool:`;
  `handle.py:1343` `async def retire(self, *, deadline: float)`; `handle.py:1464` `async def kill(self)`.
- `worker.py:335` `def serve(`; `worker.py:366` `if config.chdir_to_output and output_dir:`; `worker.py:450`
  `config = WorkerConfig.model_validate_json(argv[0])`.
- `protocol.py:837` `class WorkerConfig(BaseModel)`; `chdir_to_output: bool = False` in it.
- `registry.py` `def _effective(config)`, `async def register(self, agent, config, repl_kwargs=None)`,
  `_create_output_root()` under `STATIC_DIR/reports/repl_sessions`.
- `manager.py:1628` `await registry.register(...)` inside `except (RuntimeError, ValueError)` (unchanged).
- Does NOT exist: `parrot.tools.repl_worker.fs_isolation`, `WorkerHandle.close_now`, `WorkerConfig.fs_isolation`, any
  `landlock` package in the venv.

## 7. External dependencies and risks

No new packages. Risks:
- Lazy imports from a path that is an ancestor of the output root (e.g. the app root is on `sys.path` and holds
  `STATIC_DIR`) fail after the restriction. That is fail-closed by design; the wiki says so.
- CI or container hosts without Landlock (kernel < 5.13, or a seccomp profile that blocks the syscalls): agent scope is
  refused there; Landlock-dependent tests skip.
- Native libraries may open files lazily (fonts, locale, zoneinfo). `/usr`, `/lib*` and `/etc` are readable for that.
- A child spawned by a `start()` still in flight when its loop closes is not reachable by the pool; only its slot is
  returned (M2). `PR_SET_PDEATHSIG` still kills it when the server process exits.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | file-only access beneath `/dev/shm` for Arrow injection | blocks have 96-bit random names and live only during injection; other same-uid segments with guessable names stay reachable | an fd-passing transport replaces named shared memory |

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.3 | 2026-12-20 | agent:sdd-fix:ad801468 | /sdd-task: M3 adds `/dev/shm` file access, 96-bit block names (`transport.py`), a thread guard and Landlock skips in `test_pool.py`; M4 adds the wiki "What this is not" note |
| 0.2 | 2026-12-20 | agent:sdd-fix:ad801468 | /sdd-task: the moved-loop `test_pool.py` cleanup and pool-level shutdown move to M2 (owner of `pool.py`) |
| 0.1 | 2026-12-20 | agent:sdd-fix:ad801468 | From `fixgroup:370261233cfd` after closing its four issues already fixed by `fb2cd2c4c2`/`8da09b3930`; owner decisions: amend AC4, Landlock |
