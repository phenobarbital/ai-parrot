---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
tags: [repl-worker, landlock, sandbox, security]
docs:
  policy: required
  pages: [wiki/tools/repl-worker-sandbox.md]
---

# Feature Specification — REPL worker filesystem isolation fixes (app root grants, unconfined native threads)

**Feature ID**: FEAT-1065
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:ce11575f

## 1. Problem

FEAT-1060 (PR #2449, merged 2026-12-20) confines agent-scope REPL workers with Linux Landlock
(`packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`). A worker restricts itself in `worker.serve()`
right before its ready frame. The FEAT-1060 review filed two major vulnerabilities against that module:

- **issue:c21bdf08449d: the app root is readable.** `worker_read_paths()` grants every existing `sys.path` directory
  except the worker's own directory and its ancestors. Measured on `dev`, the `sys.path` of an interpreter that imported
  `parrot.conf` holds:
  - `BASE_DIR/agents` and `BASE_DIR/plugins`, inserted by `parrot/conf.py` (209, 800);
  - the script or working-directory entry (for `python -m`, the spawn cwd, which is `BASE_DIR` after navconfig's chdir);
  - the interpreter directories;
  - one `packages/*/src` entry per editable install, 33 of them, all from `.pth` files in `site-packages`;
  - `BASE_DIR` and `BASE_DIR/settings`, appended by navconfig.

  When `STATIC_DIR` lies outside `BASE_DIR`, `BASE_DIR` is not an ancestor of the worker's directory, so it is granted,
  and `env/.env`, the sources and the settings become readable. The reviewer read the app root's `pyproject.toml`.
  Even with the default `BASE_DIR/static`, `settings/`, `agents/` and `plugins/` are granted today. The
  `repl_output_dir` test fixture already points `STATIC_DIR` at `tmp_path`, so the existing registry tests run in the
  vulnerable layout.

  Found while writing this spec (same function, same outcome): `/usr` is a system read root, and the interpreter
  prefixes are granted whole. An app root beneath `/usr` (the `/usr/src/app` convention of the official Python images)
  or beneath an interpreter prefix is readable whatever `sys.path` says. Landlock has no deny rules, so the only safe
  answer there is to refuse isolation.
- **issue:4ac999aa6abd: native threads stay unconfined.** `restrict_filesystem()` refuses only while another *Python*
  thread is alive (`threading.active_count()`). Called without flags, `landlock_restrict_self` confines the calling
  thread and the threads and processes it starts later. Measured: after `import numpy, pandas` the process has 25 tasks
  (the OpenBLAS pool, plus `jemalloc_bg_thd` from pyarrow), and none of them are confined. The reviewer read sibling
  files through a warmed polars pool at module level. That is unreachable through `execute()` (the code gate refuses
  `import polars`) but reachable from `setup_code` or the bootstrap.

  Kernel 7.0 (Landlock ABI 8 on this host) defines `LANDLOCK_RESTRICT_SELF_TSYNC` (`1U << 3`,
  `/usr/src/linux-headers-7.0.0-31-generic/include/uapi/linux/landlock.h:139`). The flag applies the new domain to every
  thread of the process and, when the caller runs with no_new_privs, sets no_new_privs on the sibling threads too.
  Older kernels lack it. Measured: with `OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1` and
  `JE_ARROW_MALLOC_CONF=background_thread:false` in the environment, the same imports leave exactly one task.

## 2. Scope and worktree

One worktree from `origin/dev`, two modules applied in order. M2 depends on M1 because both edit `fs_isolation.py`
and `test_fs_isolation.py`. Because `docs.policy` is `required`, one documentation task after both delivers the wiki
edits described under M1 and M2, together with a content check in `test_sandbox_docs.py`.

Unchanged: turn-scope workers (`fs_isolation=False`), the code gate, the Python-thread refusal in
`restrict_filesystem()` (it still runs first), the own-directory grant, the `/dev/shm` file rule and `/dev/null`.

Non-goals:
- The code-gate file-call gaps (`np.save`, `np.load`, `to_pickle`): tracked as issue:ebb0fe50bccb.
- Splitting `/usr`, `/lib` or `/etc` into narrower roots. An app root beneath a readable root is refused (M1)
  instead.
- Editable installs that put no directory on `sys.path` (setuptools strict-mode finders that map packages through
  an `import` line). They are not granted, as today. See Known Shortcuts.
- seccomp, other platforms, and the FEAT-1060 spec file (this spec supersedes its "existing sys.path directories"
  wording).

## 3. Module breakdown and interface skeletons

### M1 — Read roots by provenance and an app-root guard

issue:c21bdf08449d

- `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (stays standard-library only):
  - `worker_read_paths(own_dir, *, app_root=None)`. Candidates, in this order:
    1. `sys.prefix`, `sys.base_prefix`, `sys.exec_prefix`;
    2. each `sys.path` entry (a `str` naming an existing directory) that is equal to or beneath one of those prefixes;
    3. each operator-declared directory that is also on `sys.path` (both sides resolved): a directory from
       `_pth_directories()` (editable installs), or one named in the `PYTHONPATH` environment variable (split on
       `os.pathsep`). A child started with `python -I` has no `PYTHONPATH` entries on `sys.path`, so none are granted.
    4. `_SYSTEM_READ_ROOTS`.

    Any other `sys.path` entry is never granted: the cwd or script entry, `BASE_DIR`, `settings/`, `agents/`,
    `plugins/`. The existing rule still drops a candidate that is equal to or an ancestor of `own_dir`. New rule: when
    `app_root` is given, a category-3 candidate is dropped, with a debug log, when it is equal to or an ancestor of
    `app_root`, or equal to or beneath `app_root/env`, `app_root/settings`, `app_root/agents` or
    `app_root/plugins` (resolved, so a symlinked one is covered; `exposing_root` checks the same directories).
    Results stay resolved, existing, de-duplicated and in candidate order.
  - New `_pth_directories()`: for each directory in `site.getsitepackages()`, plus `site.getusersitepackages()` when
    `site.ENABLE_USER_SITE` is true, read every `*.pth` file in sorted order. Skip blank lines, lines starting with
    `#`, and lines starting with `import` followed by a space or tab. Resolve a relative line against the site
    directory and keep existing directories. An unreadable file or site directory is skipped with a debug log.
  - New `exposing_root(app_root, roots)`: the first root that is equal to or an ancestor of `app_root` (both
    resolved), else `None`.
  - `restrict_filesystem(own_dir, readable, *, app_root=None)`. When `app_root` is given and
    `exposing_root(app_root, readable)` is not `None`, raise `FilesystemIsolationError` naming both paths. The check
    runs after the existing thread and ABI checks and before `landlock_create_ruleset`.
- `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` `serve()`, isolation block (371-383): read the app root at
  call time (`from parrot import conf  # noqa: PLC0415`, `app_root = Path(conf.BASE_DIR).resolve()`; the namespace
  bootstrap has already imported it). Then call
  `restrict_filesystem(own_dir, worker_read_paths(own_dir, app_root=app_root), app_root=app_root)`.
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py`:
  - New `@staticmethod _output_parent() -> Path`, holding the `Path(STATIC_DIR).resolve() / "reports" / "repl_sessions"`
    expression that `_create_output_root()` (294-305) computes today. `_create_output_root()` uses it, so its
    behaviour is unchanged.
  - `register()`: right after the Landlock check (253) and before `async with self._lock`, a preflight. Read
    `app_root = Path(conf.BASE_DIR).resolve()` at call time (`from parrot import conf  # noqa: PLC0415`) and compute
    `exposed = fs_isolation.exposing_root(app_root, fs_isolation.worker_read_paths(self._output_parent(),
    app_root=app_root))`. When `exposed` is not `None`, raise `RuntimeError` naming both paths. BotManager
    (`packages/ai-parrot-server/src/parrot/manager/manager.py:1628-1629`) already catches `RuntimeError` and keeps the
    agent on turn scope. The docstring's `Raises:` section names the new case.
- `wiki/tools/repl-worker-sandbox.md`, §7.10: replace the first "Known limit" bullet (893-897). The replacement says
  what is readable (interpreter prefixes, editable-install source directories from `.pth` files, system roots), that
  `BASE_DIR`, `settings/`, `agents/`, `plugins/` and the cwd entry are not granted, and that agent scope is refused
  (the agent stays on turn scope) when the app root lies beneath a readable root, for example `/usr/src/app`.
  `test_sandbox_docs.py` stays green.

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py  (changed / new)
def worker_read_paths(own_dir: Path, *, app_root: Path | None = None) -> list[Path]: ...

def _pth_directories() -> list[Path]:
    """Directories named by path lines of this interpreter's site-directory .pth files."""

def exposing_root(app_root: Path, roots: Sequence[Path]) -> Path | None:
    """Return the first root that is app_root or one of its ancestors, else None."""

def restrict_filesystem(own_dir: Path, readable: Sequence[Path], *, app_root: Path | None = None) -> None: ...

# packages/ai-parrot/src/parrot/tools/repl_worker/registry.py  (new)
@staticmethod
def _output_parent() -> Path: ...
```

### M2 — Confine every thread of the worker

issue:4ac999aa6abd

- `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`:
  - New constants `_LANDLOCK_RESTRICT_SELF_TSYNC = 1 << 3` and `_TSYNC_MIN_ABI = 8`, with a comment citing the uapi
    header. Before relying on the number, the implementer confirms on the host that `landlock_abi()` returns 8 and that
    the kernel accepts the flag. Any other result is a spec gap to report, not to work around.
  - New `NATIVE_THREAD_CAPS: dict[str, str]` = `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS`,
    `NUMEXPR_MAX_THREADS`, `POLARS_MAX_THREADS` and `RAYON_NUM_THREADS`, each `"1"`, plus
    `JE_ARROW_MALLOC_CONF = "background_thread:false"`.
  - New `native_thread_caps(abi)`: `{}` when `abi >= _TSYNC_MIN_ABI`, otherwise a copy of `NATIVE_THREAD_CAPS`.
  - New `_foreign_tasks()`: the `(tid, comm)` pairs of `/proc/self/task` other than `threading.get_native_id()`.
    `comm` comes from `/proc/self/task/<tid>/comm`, or `"?"` when unreadable. A missing or unreadable
    `/proc/self/task` raises `FilesystemIsolationError`.
  - `restrict_filesystem()`: when `abi >= _TSYNC_MIN_ABI`, call
    `_syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, _LANDLOCK_RESTRICT_SELF_TSYNC)` (today the flag argument is 0, at
    213). Otherwise, before `landlock_create_ruleset`, raise `FilesystemIsolationError` when `_foreign_tasks()` is
    non-empty. The message says native threads would stay unrestricted, gives the ABI, and lists `tid:comm`. The
    final info log says whether TSYNC was used.
- `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`:
  - New module function `_spawn_env(config)`. It returns `None` when `config.fs_isolation` is false or
    `fs_isolation.native_thread_caps(fs_isolation.landlock_abi())` is empty. Otherwise it returns
    `{**os.environ, **caps}`: the caps win over values already in the environment, so an isolated worker can boot.
    Import with `from . import fs_isolation`.
  - `WorkerHandle.start()` (337): compute `env = _spawn_env(self._config)` before `_spawn`. The `subprocess.Popen`
    call (370) passes `env=env` only when `env` is not `None`, so the argv, `pass_fds` and inherited environment of
    every other worker stay as they are.
- `wiki/tools/repl-worker-sandbox.md`, §7.10: replace the second "Known limit" bullet (898-902). The replacement says
  that on Landlock ABI 8+ the restriction covers every thread (TSYNC). Below ABI 8, isolated workers start with the
  native-pool caps and refuse to serve while any other thread exists, so a `setup_code` that warms a native pool makes
  the worker fail closed (`WorkerBootstrapError`).

```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py  (new)
_LANDLOCK_RESTRICT_SELF_TSYNC = 1 << 3  # linux/landlock.h (7.0)
_TSYNC_MIN_ABI = 8
NATIVE_THREAD_CAPS: dict[str, str] = {...}

def native_thread_caps(abi: int) -> dict[str, str]: ...
def _foreign_tasks() -> list[tuple[int, str]]: ...

# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py  (new)
def _spawn_env(config: WorkerConfig) -> dict[str, str] | None: ...
```

Depends on M1 (same files).

## 4. Test specification

All new tests go in `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py`. Landlock is only ever applied to a
throwaway child interpreter or a real registry worker, never to the pytest process: extend `_RESTRICTED_CHILD` with new
modes, or add a second child script in the same style. `needs_landlock` skips without Landlock. A new
`needs_tsync = pytest.mark.skipif(fs_isolation.landlock_abi() < 8, ...)` skips the TSYNC case. A native thread is
simulated with `_thread.start_new_thread`: it is a real OS thread that `threading.active_count()` does not count.

| Test | Module | Checks |
|---|---|---|
| non-provenance entries dropped | M1 | with `sys.path` monkeypatched to hold `tmp/app`, `tmp/app/settings`, `tmp/app/agents`, `tmp/app/plugins` and `own = tmp/ext_static/w1`, `worker_read_paths(own, app_root=tmp/app)` grants none of them |
| .pth directories granted | M1 | `site.getsitepackages` monkeypatched to a tmp site directory with `ENABLE_USER_SITE` false. Its `.pth` holds an absolute directory, a relative one, an `import os` line and a comment. Both directories on `sys.path` are granted; a `.pth` directory that is not on `sys.path` is not |
| .pth app root dropped | M1 | a `.pth` directory equal to `app_root`, or an ancestor of it, is not granted |
| PYTHONPATH directories | M1 | with `PYTHONPATH` monkeypatched to name `tmp/src`, `tmp/app/settings` and `tmp/app/env/x`, all on `sys.path`, only `tmp/src` is granted (`app_root=tmp/app`); a `PYTHONPATH` directory that is not on `sys.path` is not granted |
| exposing_root | M1 | returns the covering root for an app beneath a root, and `None` otherwise |
| app root unreadable in a child | M1 | the child puts `tmp/app` (with `env/.env` and `settings/settings.py`) on its `sys.path`, restricts with `worker_read_paths(own, app_root=app)` and `app_root=app`, and reports `PermissionError` for both files while writing its own directory still works |
| exposed app root refused | M1 | in a child, `restrict_filesystem(own, [tmp], app_root=tmp/app)` raises `FilesystemIsolationError` |
| register refuses an exposed app root | M1 | with `conf.BASE_DIR` monkeypatched beneath a root that `fs_isolation.worker_read_paths` (monkeypatched) returns, `register` raises `RuntimeError` and creates no pool |
| real worker cannot read the app root | M1 | `needs_landlock`, `repl_output_dir` (external `STATIC_DIR`), `_PROBE_SETUP`: `probe(<conf.BASE_DIR>/pyproject.toml)` returns `"PermissionError"`; skip when the file does not exist |
| caps | M2 | `native_thread_caps(8) == {}`; `native_thread_caps(7)` holds the seven keys of `NATIVE_THREAD_CAPS` |
| TSYNC confines a native thread | M2 | `needs_tsync`: a child starts a `_thread` thread that waits on a lock, restricts, then the thread reads the sibling secret: `PermissionError` |
| old ABI refuses a native thread | M2 | `needs_landlock`: in a child with `landlock_abi` forced to 7 and the same `_thread` thread alive, `restrict_filesystem` raises `FilesystemIsolationError` naming native threads |
| old ABI without threads | M2 | `needs_landlock`: in a child with `landlock_abi` forced to 7 and no other thread, the restriction applies (own write ok, sibling read denied) |
| caps keep the bootstrap single-threaded | M2 | Linux only: a child interpreter with `NATIVE_THREAD_CAPS` in its environment (PYTHONPATH inherited) imports `numpy`, `pandas`, `pyarrow` (when installed), `parrot.tools.pythonrepl` and `parrot.tools.repl_worker.worker`, then finds exactly one entry in `/proc/self/task` |
| spawn env | M2 | `handle._spawn_env`: `None` for `fs_isolation=False`; `None` with `landlock_abi` monkeypatched to 8; with 7, an env that holds the caps and keeps an existing `os.environ` key |

Existing tests in `test_fs_isolation.py`, `test_handle.py`, `test_pool.py`, `test_worker.py`,
`test_transport.py` and `test_sandbox_docs.py` keep passing. The two real-registry isolation tests prove that the
narrower grants do not break execution.

### Validation Contract

tests:
- packages/ai-parrot/tests/repl_worker/test_fs_isolation.py
- packages/ai-parrot/tests/repl_worker/test_handle.py
- packages/ai-parrot/tests/repl_worker/test_pool.py
- packages/ai-parrot/tests/repl_worker/test_worker.py
- packages/ai-parrot/tests/repl_worker/test_transport.py
- packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py
markers: none

### Validation Notes

Run from the worktree with `PYTHONPATH=packages/ai-parrot/src`. In a sandboxed seat, `STATIC_DIR` resolves to the
main checkout's read-only `static/`. Tests that need an output directory therefore use the `repl_output_dir` fixture
(`tests/repl_worker/conftest.py`).

## 5. Acceptance criteria

- [ ] An agent-scope worker cannot read `BASE_DIR`, `BASE_DIR/settings`, `BASE_DIR/agents`, `BASE_DIR/plugins` or
  `BASE_DIR/env` when `STATIC_DIR` lies outside `BASE_DIR` (c21bdf08449d).
- [ ] Granted read roots are the interpreter prefixes, `sys.path` directories beneath them, `sys.path` directories
  declared by `.pth` files or named in `PYTHONPATH` (never the app root, an ancestor of it, or its `env/`,
  `settings/`, `agents/` or `plugins/` trees), and the system roots. No other `sys.path` entry is granted (c21bdf08449d).
- [ ] When the app root lies beneath a readable root, `register` raises `RuntimeError` (the agent stays on turn scope)
  and a worker refuses to restrict itself, before any Landlock syscall.
- [ ] On Landlock ABI 8+, every thread of the worker, including native threads started before the call, is confined
  (`LANDLOCK_RESTRICT_SELF_TSYNC`) (4ac999aa6abd).
- [ ] Below ABI 8, an isolated worker is spawned with `NATIVE_THREAD_CAPS` and refuses to serve while
  `/proc/self/task` lists any other thread (4ac999aa6abd).
- [ ] Turn-scope workers and every worker on ABI 8+ keep the spawn environment they inherit today.
- [ ] `wiki/tools/repl-worker-sandbox.md` §7.10 describes the new grants and thread handling; the two FEAT-1060
  "Known limit" bullets are gone.
- [ ] `fs_isolation.py` still imports only the standard library; no new dependency.

## 6. Codebase contract

Verified on origin/dev `d058b2a20b`:

- `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py`: `_SYS_LANDLOCK_RESTRICT_SELF = 446`,
  `_SYSTEM_READ_ROOTS` (49), `class FilesystemIsolationError(RuntimeError)` (52), `def landlock_abi() -> int` (98),
  `def _handled_access(abi: int) -> int` (113), `def worker_read_paths(own_dir: Path) -> list[Path]` (125),
  `def _add_rule(ruleset_fd: int, path: Path, access: int) -> None`,
  `def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None` (166; Python-thread check 180, `/dev/shm`
  rule 204, `_syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, 0)` 213). Imports: `ctypes`, `errno`, `functools`,
  `logging`, `os`, `platform`, `stat`, `sys`, `threading`, `pathlib.Path`, `typing.Any`, `typing.Sequence` (no
  `site` yet).
- `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py`: import of `FilesystemIsolationError`,
  `restrict_filesystem` and `worker_read_paths` (36); `def serve(config, in_stream, out_stream, output_dir=None,
  repl_kwargs=None, started_at=None)`; isolation block `if config.fs_isolation:` (371), `own_dir = Path(output_dir).resolve()`
  (378), `restrict_filesystem(own_dir, worker_read_paths(own_dir))` (383).
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py`: `from . import fs_isolation` (20),
  `ReplPoolRegistry._effective` (226), `async def register(self, agent, config, repl_kwargs=None) -> None` (236),
  `if fs_isolation.landlock_abi() < 1:` (253), `root = self._create_output_root()` (266),
  `@staticmethod def _create_output_root() -> Path` (294; `from ..abstract import STATIC_DIR` 296, parent expression 298).
- `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py`: stdlib imports `os`, `subprocess`, `sys` (28-32),
  `async def start(self) -> None` (337), argv `[sys.executable, "-m", "parrot.tools.repl_worker.worker", ...]` (356-361),
  `subprocess.Popen(argv, pass_fds=(to_worker_r, from_worker_w), stdout=subprocess.PIPE, stderr=subprocess.PIPE)` inside
  `_spawn()` (370-375); no `env=` today; no `fs_isolation` import.
- `packages/ai-parrot/src/parrot/conf.py`: `from navconfig import BASE_DIR, config` (6), `sys.path.insert(0, agents_dir_str)`
  (209, 800).
- `packages/ai-parrot-server/src/parrot/manager/manager.py`: `_register_repl_agent` catches `(RuntimeError, ValueError)`
  around `registry.register(...)` (1628-1629).
- `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py`: `needs_landlock`, `_RESTRICTED_CHILD` (modes
  `no-landlock`, `thread`, default), `_PROBE_SETUP`, fixture `process_budget`, helpers `_config`, `_key`,
  `_run_child(tmp_path, mode)`; real-registry tests `test_registry_worker_cannot_read_another_workers_directory`,
  `test_isolated_registry_worker_accepts_an_arrow_dataframe`, `test_register_refuses_agent_scope_without_landlock`.
- `packages/ai-parrot/tests/repl_worker/conftest.py`: fixture `repl_output_dir` (12).
- `wiki/tools/repl-worker-sandbox.md`: §7.10 "Known limit" bullets at 893 and 898.
- Does NOT exist: `_pth_directories`, `exposing_root`, `native_thread_caps`, `NATIVE_THREAD_CAPS`, `_foreign_tasks`,
  `_LANDLOCK_RESTRICT_SELF_TSYNC`, `_TSYNC_MIN_ABI` in `fs_isolation`; `_spawn_env` in `handle`;
  `ReplPoolRegistry._output_parent`; any `app_root` parameter.

## 7. External dependencies and risks

No new packages. Risks:
- A deployment whose app root lies beneath `/usr`, `/lib`, `/lib64`, `/etc` or an interpreter prefix loses agent
  scope (BotManager logs the refusal and keeps turn scope). That is the intended fail-closed outcome.
- Below ABI 8, isolated workers run single-threaded BLAS, and a `setup_code` that warms a native pool makes them fail
  to boot.
- Code that runs after the restriction and lazily imports from a directory that is no longer granted (`plugins/`,
  `agents/`, the app root) gets an `ImportError`/`PermissionError`. The real-registry tests cover the execute path.
- `LANDLOCK_RESTRICT_SELF_TSYNC` is new in kernel 7.0. If the kernel rejects it, `restrict_filesystem` fails closed with
  `FilesystemIsolationError`, as for any other syscall error.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M1 | grants follow `.pth` path lines only | an editable install that maps packages through an `import`-line finder is not granted (as today) | such an install is used with agent scope |
| M2 | below ABI 8, refuse instead of confining pre-existing threads | agent scope there depends on the caps keeping the bootstrap single-threaded | ABI 8 is the deployment floor |

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-20 | agent:sdd-fix:ce11575f | From issue:c21bdf08449d and issue:4ac999aa6abd (/sdd-fix, `fixgroup:50398db80817`); adds the app-root-beneath-a-readable-root case found while writing it |
| 0.2 | 2026-12-20 | agent:sdd-fix:ce11575f | Task decomposition: grant `PYTHONPATH` directories like `.pth` ones and drop `env/`/`settings/` beneath the app root; wiki edits move to one documentation task |
| 0.3 | 2026-12-20 | agent:sdd-worker | Review: `agents/` and `plugins/` are private like `env/` and `settings/`, resolving the conflict between the first two acceptance criteria |
