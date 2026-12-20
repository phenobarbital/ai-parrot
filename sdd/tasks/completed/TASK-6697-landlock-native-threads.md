# TASK-6697: Confine every thread of an isolated REPL worker

**Feature**: FEAT-1065 — REPL worker filesystem isolation fixes (app root grants, unconfined native threads)
**Spec**: `sdd/specs/repl-worker-fs-isolation-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6696
**Assigned-to**: unassigned
**Discovered-from**: `issue:4ac999aa6abd`

---

## Context

This task implements spec module M2. `restrict_filesystem()` refuses only while another *Python* thread is alive
(`threading.active_count()`). Called with flags 0, `landlock_restrict_self` confines the calling thread and what it starts
later. Native threads that already exist stay unconfined: after `import numpy, pandas` a process has 25 tasks
(OpenBLAS pool plus `jemalloc_bg_thd` from pyarrow). The reviewer read sibling files through a warmed polars pool
(issue:4ac999aa6abd, major vulnerability).

Kernel 7.0 (Landlock ABI 8) defines `LANDLOCK_RESTRICT_SELF_TSYNC = 1U << 3`
(`/usr/src/linux-headers-7.0.0-31-generic/include/uapi/linux/landlock.h:139`). It applies the domain to every thread
and propagates no_new_privs. Below ABI 8 the worker is spawned with native-pool caps (measured: with
`OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 JE_ARROW_MALLOC_CONF=background_thread:false` the same imports leave one
task) and refuses to restrict itself while any other thread exists.

---

## Scope

- Add `_LANDLOCK_RESTRICT_SELF_TSYNC`, `_TSYNC_MIN_ABI`, `NATIVE_THREAD_CAPS`, `native_thread_caps()` and
  `_foreign_tasks()` to `fs_isolation.py`.
- In `restrict_filesystem()`: pass TSYNC on ABI 8+; below ABI 8 refuse while `_foreign_tasks()` is non-empty; log
  whether TSYNC was used; update the docstring.
- Add `_spawn_env(config)` to `handle.py` and pass `env=` to `subprocess.Popen` only when it is not `None`.
- Add thread modes to `_ISOLATION_CHILD` (created by TASK-6696) and write the M2 tests of spec §4.

**NOT in scope**: app-root grants (TASK-6696); the wiki and `test_sandbox_docs.py` (TASK-6698); removing the
Python-thread refusal (it stays and runs first); seccomp; capping pools on ABI 8+.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` | MODIFY | TSYNC, foreign-thread refusal below ABI 8, caps |
| `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` | MODIFY | `_spawn_env` and the conditional `env=` in `start()` |
| `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` | MODIFY | M2 tests and child modes |

---

## Codebase Contract (Anti-Hallucination)

Verified on origin/dev `b43a52e127`. TASK-6696 lands first and inserts lines into `fs_isolation.py` and the test file,
so re-run `grep -n` for every anchor below before editing; the occurrence counts stay 1.

### Verified Imports
```python
# fs_isolation.py already imports os, threading, Path (stdlib only) — nothing new needed.
# handle.py already has: import os (28), import subprocess (31), from typing import Any, BinaryIO, Optional (36),
# and imports WorkerConfig from .protocol (58). It gains:
from . import fs_isolation  # insert above "from .observer import ..." (handle.py:38)
# tests: "from parrot.tools.repl_worker import handle as handle_module" is NEW in test_fs_isolation.py;
# handle.py is importable as parrot.tools.repl_worker.handle (registry.py:21 does "from .handle import WorkerHandle").
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py (pre-TASK-6696 line numbers)
_SYS_LANDLOCK_RESTRICT_SELF = 446
_PR_SET_NO_NEW_PRIVS = 38  # line 33
_SYSTEM_READ_ROOTS = ("/usr", "/lib", "/lib64", "/etc", "/dev/null", "/dev/urandom")  # line 49
def landlock_abi() -> int: ...  # line 98 — returns 8 on this host (kernel 7.0.0-31)
# after TASK-6696:
def restrict_filesystem(own_dir: Path, readable: Sequence[Path], *, app_root: Path | None = None) -> None:
    # docstring paragraph "Landlock binds the calling thread and every thread or process it starts afterwards, ..." (169-171)
    # 180-182: Python-thread refusal (keep, runs first)
    # 183-185: abi = landlock_abi(); if abi < 1: raise FilesystemIsolationError("Linux Landlock is unavailable on this host")
    # 213: _syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, 0)
    # 218: logger.info("fs_isolation: Landlock ABI %d enforced; %d readable roots", abi, len(roots))

# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py
class WorkerBootstrapError(RuntimeError): ...  # line 115 (preceded by two blank lines after a helper function)
class WorkerHandle:
    _config: WorkerConfig  # defaults to WorkerConfig() (189-198)
    async def start(self) -> None:  # line 337
        # 369-375:
        #     def _spawn() -> subprocess.Popen:
        #         return subprocess.Popen(  # noqa: S603 - trusted, fixed argv; spawn-only per spec
        #             argv, pass_fds=(to_worker_r, from_worker_w), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        #         )

# packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py:881
class WorkerConfig(BaseModel):
    fs_isolation: bool = False

# packages/ai-parrot/tests/repl_worker/test_fs_isolation.py — after TASK-6696:
_ISOLATION_CHILD = """..."""  # modes app-root / app-exposed; argv: fs_isolation path, own, app, mode
def _run_isolation_child(tmp_path: Path, mode: str) -> dict[str, object]  # layout own/ and apps/app/{env/.env, ...}
needs_landlock  # line 32
# packages/ai-parrot/tests/repl_worker/test_handle.py:683, 726, 755 monkeypatch subprocess.Popen with fakes;
# keep the Popen call's keyword set unchanged when env is None.
```

### Does NOT Exist
- ~~`fs_isolation.NATIVE_THREAD_CAPS`~~, ~~`native_thread_caps`~~, ~~`_foreign_tasks`~~, ~~`_LANDLOCK_RESTRICT_SELF_TSYNC`~~,
  ~~`_TSYNC_MIN_ABI`~~ — this task creates them
- ~~`handle._spawn_env`~~ — this task creates it
- ~~an `env=` argument on today's `subprocess.Popen` call~~ — the child inherits the host environment
- ~~`threading.active_count()` counting `_thread.start_new_thread` threads~~ — it does not; tests use that to simulate a native thread
- ~~a Python binding for `landlock_restrict_self` flags~~ — constants are hand-written from the uapi header

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/handle.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_fs_isolation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py#restrict_filesystem",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/handle.py#WorkerHandle.start"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Before relying on `_TSYNC_MIN_ABI = 8`, confirm on the host that `landlock_abi()` returns 8 and that the TSYNC child
  test passes. Any other result is a spec gap: write it in the Completion Note, do not work around it.
- If the kernel rejects the flag, `restrict_filesystem` already turns the `OSError` into `FilesystemIsolationError`
  (fail closed). Do not retry without the flag.
- `_foreign_tasks()` uses `threading.get_native_id()` (the calling thread's TID) and `/proc/self/task/<tid>/comm`; a
  thread that exits between the listing and the read still counts (comm `"?"`): refusing is the safe side.
- Caps win over values already in the environment: an operator's `OPENBLAS_NUM_THREADS=8` would otherwise make every
  isolated worker refuse to boot below ABI 8.
- `_spawn_env` returns `None` for every turn-scope worker and for every worker on ABI 8+, so their spawn is unchanged.
- Landlock is never applied to the pytest process: thread tests run in `_ISOLATION_CHILD`.

### References in Codebase
- `packages/ai-parrot/tests/repl_worker/conftest.py:12` — `repl_output_dir` sets `abstract_module.STATIC_DIR` and the
  `STATIC_DIR` env var; mirror both inside the bootstrap child (see the test blueprint).
- `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` `WorkerNamespace(output_dir=..., repl_kwargs=...)` — the
  bootstrap the caps must keep single-threaded.

---

## Implementation Blueprint

### Steps (in order)
1. Add the constants and `NATIVE_THREAD_CAPS` — *why*: one source for the flag, the minimum ABI and the caps.
2. Add `native_thread_caps` and `_foreign_tasks` above `restrict_filesystem` — *why*: the spawner and the worker share them.
3. Change `restrict_filesystem`: refusal below ABI 8, TSYNC flag, log line, docstring — *why*: AC-1, AC-2.
4. Add `_spawn_env` to `handle.py` and use it in `start()` — *why*: AC-3; caps must be set before the worker imports numpy.
5. Add the child modes and tests; run the Validation Commands; commit only the three files.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — constants
```python
# occurrences: 1 (verified: grep -c -x '_PR_SET_NO_NEW_PRIVS = 38' fs_isolation.py)
# AFTER — insert below that line (fs_isolation.py:33 before TASK-6696, 34 after)
#: landlock_restrict_self() flag (linux/landlock.h, kernel 7.0): apply the new domain to every thread of the process.
_LANDLOCK_RESTRICT_SELF_TSYNC = 1 << 3
#: First Landlock ABI that accepts _LANDLOCK_RESTRICT_SELF_TSYNC.
_TSYNC_MIN_ABI = 8

# occurrences: 1 (verified: grep -c -x on the _SYSTEM_READ_ROOTS tuple line, fs_isolation.py:49 before TASK-6696)
# AFTER — insert below the _SYSTEM_READ_ROOTS line
#: Environment an isolated worker gets at spawn below Landlock ABI 8, so its bootstrap starts no native thread pool
#: (OpenBLAS/OpenMP/MKL, numexpr, polars/rayon, Arrow's jemalloc background thread).
NATIVE_THREAD_CAPS: dict[str, str] = {
    "OPENBLAS_NUM_THREADS": "1",
    "OMP_NUM_THREADS": "1",
    "MKL_NUM_THREADS": "1",
    "NUMEXPR_MAX_THREADS": "1",
    "POLARS_MAX_THREADS": "1",
    "RAYON_NUM_THREADS": "1",
    "JE_ARROW_MALLOC_CONF": "background_thread:false",
}
```
**Why**: the seven names are the spec's (§3 M2); the jemalloc entry is the one that removes `jemalloc_bg_thd`.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — helpers
```python
# occurrences: 1 (verified after TASK-6696: grep -c '^def restrict_filesystem(' fs_isolation.py)
# BEFORE — insert above "def restrict_filesystem(" (two blank lines between top-level defs)
def native_thread_caps(abi: int) -> dict[str, str]:
    """Environment caps an isolated worker needs at spawn on a kernel without TSYNC.

    Args:
        abi: The kernel's Landlock ABI (:func:`landlock_abi`).

    Returns:
        ``{}`` when ``abi >= 8`` (TSYNC confines every thread); otherwise a copy of :data:`NATIVE_THREAD_CAPS`.
    """
    return {} if abi >= _TSYNC_MIN_ABI else dict(NATIVE_THREAD_CAPS)


def _foreign_tasks() -> list[tuple[int, str]]:
    """Return ``(tid, comm)`` for every thread of this process except the calling one.

    Raises:
        FilesystemIsolationError: /proc/self/task cannot be listed.
    """
    own_tid = threading.get_native_id()
    try:
        tids = sorted(int(name) for name in os.listdir("/proc/self/task"))
    except (OSError, ValueError) as exc:
        raise FilesystemIsolationError(f"cannot list this process' threads: {exc}") from exc
    tasks: list[tuple[int, str]] = []
    for tid in tids:
        if tid == own_tid:
            continue
        try:
            comm = Path(f"/proc/self/task/{tid}/comm").read_text(encoding="utf-8").strip()
        except OSError:
            comm = "?"
        tasks.append((tid, comm))
    return tasks
```
**Why**: `native_thread_caps` is the spawner's single decision point; `_foreign_tasks` sees native threads that
`threading` does not.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — `restrict_filesystem`
```python
# occurrences: 1 (verified: grep -c -x '        raise FilesystemIsolationError("Linux Landlock is unavailable on this host")' fs_isolation.py)
# AFTER — insert below that line (fs_isolation.py:185 before TASK-6696)
    tsync = abi >= _TSYNC_MIN_ABI
    if not tsync:
        foreign = _foreign_tasks()
        if foreign:
            listed = ", ".join(f"{tid}:{comm}" for tid, comm in foreign)
            raise FilesystemIsolationError(
                f"native threads would stay unrestricted (Landlock ABI {abi} has no TSYNC): {listed}"
            )

# occurrences: 1 (verified: grep -c -x '        _syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, 0)' fs_isolation.py)
# REPLACE that line (fs_isolation.py:213 before TASK-6696) with:
        _syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, _LANDLOCK_RESTRICT_SELF_TSYNC if tsync else 0)

# occurrences: 1 (verified: grep -c -x on the final logger.info line, fs_isolation.py:218 before TASK-6696)
# REPLACE that line with:
    logger.info("fs_isolation: Landlock ABI %d enforced (tsync=%s); %d readable roots", abi, tsync, len(roots))

# FILL IN: rewrite the docstring paragraph that starts "Landlock binds the calling thread and every thread or process
#          it starts afterwards" (3 lines, 169-171 before TASK-6696): on ABI 8+ the domain is applied to every thread
#          (TSYNC); below ABI 8 the call is refused while any other thread exists, native ones included; the
#          Python-thread refusal still runs first. Add "or another native thread exists below Landlock ABI 8" to Raises.
#          — bounded by spec §3 M2
```
**Why**: the refusal runs before `landlock_create_ruleset`, so nothing is applied when it fires.

### `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x 'from .observer import ProcessObserver, read_proc_cpu_seconds, read_proc_status, read_proc_wchan' handle.py)
# BEFORE — insert above that line (handle.py:38)
from . import fs_isolation

# occurrences: 1 (verified: grep -c -x 'class WorkerBootstrapError(RuntimeError):' handle.py)
# BEFORE — insert above that line (handle.py:115), keeping two blank lines on each side
def _spawn_env(config: WorkerConfig) -> dict[str, str] | None:
    """Return the environment for a Landlock-isolated worker that needs native-pool caps, else None.

    Below Landlock ABI 8 (no TSYNC) an isolated worker refuses to restrict itself while any other thread exists, so
    it is spawned with fs_isolation.NATIVE_THREAD_CAPS; the caps win over values already in the environment. None
    means "inherit the host environment unchanged" (every other worker).

    Args:
        config: The worker's configuration.

    Returns:
        The full child environment, or None.
    """
    if not config.fs_isolation:
        return None
    caps = fs_isolation.native_thread_caps(fs_isolation.landlock_abi())
    if not caps:
        return None
    return {**os.environ, **caps}

# occurrences: 1 (verified: grep -c -x '            def _spawn() -> subprocess.Popen:' handle.py)
# REPLACE lines 369-375 (from "def _spawn() -> subprocess.Popen:" to its closing ")") with:
            env = _spawn_env(self._config)
            env_kwargs: dict[str, Any] = {} if env is None else {"env": env}

            def _spawn() -> subprocess.Popen:
                return subprocess.Popen(  # noqa: S603 - trusted, fixed argv; spawn-only per spec
                    argv,
                    pass_fds=(to_worker_r, from_worker_w),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    **env_kwargs,
                )
```
**Why**: the caps must be in the environment before the worker process imports numpy, so the spawner sets them; the
keyword set of the Popen call is unchanged when `env` is `None`, which keeps the `test_handle.py` Popen fakes valid.

### `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` (MODIFY)
```python
# 1) Import: add next to the other parrot.tools.repl_worker imports (test_fs_isolation.py:25-28)
from parrot.tools.repl_worker import handle as handle_module

# 2) FILL IN: extend _ISOLATION_CHILD (from TASK-6696) with three modes, each printing one JSON object — bounded by
#    spec §4 M2. A "native" thread is started with _thread.start_new_thread(reader, ()) where reader waits on a
#    _thread lock, then tries (app / "env" / ".env").read_text() and records "ok" or the exception name, then releases a
#    second lock the main thread waits on. threading.active_count() stays 1, so only TSYNC / _foreign_tasks see it.
#    "tsync-native":  start the thread, restrict with worker_read_paths(own, app_root=app) and app_root=app, release
#                     the thread, report {"thread_read": ...}            (expected "PermissionError")
#    "old-abi-native": module.landlock_abi = lambda: 7; start the thread; restrict -> FilesystemIsolationError;
#                     report {"refused": ..., "names_native": "native threads" in str(exc)}; release the thread
#    "old-abi":       module.landlock_abi = lambda: 7; no extra thread; restrict; report {"write_own": ...,
#                     "read_env": ...}                                    (expected "ok", "PermissionError")

needs_tsync = pytest.mark.skipif(fs_isolation.landlock_abi() < 8, reason="Landlock TSYNC (ABI 8) is unavailable here")


def test_native_thread_caps_depend_on_the_abi() -> None:
    """ABI 8+ needs no caps; below it the caps are the seven NATIVE_THREAD_CAPS entries."""
    # FILL IN


@needs_tsync
def test_tsync_confines_a_pre_existing_native_thread(tmp_path: Path) -> None:
    """On ABI 8+, a thread started before the restriction cannot read outside the worker's paths."""
    # FILL IN: _run_isolation_child(tmp_path, "tsync-native") == {"thread_read": "PermissionError"}


@needs_landlock
def test_old_abi_refuses_while_a_native_thread_runs(tmp_path: Path) -> None:
    """Below ABI 8, a thread invisible to threading makes restrict_filesystem refuse, naming native threads."""
    # FILL IN: _run_isolation_child(tmp_path, "old-abi-native") == {"refused": "FilesystemIsolationError", "names_native": True}


@needs_landlock
def test_old_abi_restricts_a_single_threaded_process(tmp_path: Path) -> None:
    """Below ABI 8 with no other thread, the restriction applies as before."""
    # FILL IN: _run_isolation_child(tmp_path, "old-abi") == {"write_own": "ok", "read_env": "PermissionError"}


@pytest.mark.skipif(sys.platform != "linux", reason="/proc/self/task is Linux-only")
def test_caps_keep_the_worker_bootstrap_single_threaded(tmp_path: Path) -> None:
    """With NATIVE_THREAD_CAPS in its environment, a child that builds a WorkerNamespace has exactly one task."""
    # FILL IN: run [sys.executable, "-c", code] with env={**os.environ, **fs_isolation.NATIVE_THREAD_CAPS,
    #          "STATIC_DIR": str(tmp_path)} (PYTHONPATH inherited, NOT -I). The code patches
    #          parrot.tools.abstract.STATIC_DIR = Path(tmp_path) (mirror conftest.repl_output_dir), imports pandas and
    #          pyarrow (when installed), builds worker.WorkerNamespace(output_dir=str(tmp_path / "w"), repl_kwargs={})
    #          after mkdir, then prints len(os.listdir("/proc/self/task")). Assert it is 1.


def test_spawn_env_is_none_unless_isolated_below_abi_8(monkeypatch: pytest.MonkeyPatch) -> None:
    """_spawn_env: None for fs_isolation=False and for ABI 8; below ABI 8 the caps plus the inherited environment."""
    # FILL IN: monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 8 / 7); monkeypatch.setenv("FEAT_1065_KEEP", "1");
    #          handle_module._spawn_env(_config()) / _config(fs_isolation=True)
```
**Why**: each test maps to one spec §4 M2 row; the TSYNC test reproduces the reviewer's finding with a thread that
`threading` cannot see.

### FILL IN checklist
- [ ] `restrict_filesystem` docstring — TSYNC / below-ABI-8 behaviour; bounded by spec §3 M2
- [ ] `_ISOLATION_CHILD` — modes `tsync-native`, `old-abi-native`, `old-abi`; bounded by spec §4 M2
- [ ] the six test bodies; bounded by spec §4 M2 rows

---

## Acceptance Criteria

- [ ] AC-1. On Landlock ABI 8+, every thread of the worker, including a thread started before the call, is confined
  (`LANDLOCK_RESTRICT_SELF_TSYNC`); the TSYNC child test passes on this host.
- [ ] AC-2. Below ABI 8, `restrict_filesystem` raises `FilesystemIsolationError` naming native threads while
  `/proc/self/task` lists another thread, and restricts a single-threaded process as before.
- [ ] AC-3. An isolated worker below ABI 8 is spawned with `NATIVE_THREAD_CAPS`; turn-scope workers and every worker on
  ABI 8+ keep the inherited environment (no `env=` argument).
- [ ] AC-4. With the caps, a child that builds a `WorkerNamespace` has exactly one task.
- [ ] AC-5. Existing tests in `test_fs_isolation.py`, `test_handle.py` and `test_pool.py` still pass; `fs_isolation.py`
  stays standard-library only; `ruff check` is clean on the three files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_fs_isolation.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_handle.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint (names and docstrings are binding) and spec §4, M2 rows.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-fs-isolation-fixes --feature-id FEAT-1065`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6696 must be `"done"` in `sdd/tasks/index/repl-worker-fs-isolation-fixes.json`
4. **Verify the Codebase Contract** (re-grep the anchors after TASK-6696) before writing any code
5. **Update status** → `"in-progress"` and commit only the index file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** with the Validation Commands (`PYTHONPATH=packages/ai-parrot/src` in a worktree)
8. **Commit the code** — only the three files above
9. **Close the task** with `parrot sdd task close TASK-6697 repl-worker-fs-isolation-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6697
- Feature: repl-worker-fs-isolation-fixes
- Implementation SHA: be555816a9658500776451a322691aac5f3ba55f
- Closed at (UTC): 2026-12-20T11:49:50+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| lint_residual | 1 residual finding reported by the engine; no errors |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 670s · Tokens: n/a |
| validation | merge tier: 182 passed, 0 skipped, 2 targets cached, exit 0 |
