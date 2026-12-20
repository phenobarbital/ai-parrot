# TASK-6681: Landlock filesystem isolation for agent-scope REPL workers

**Feature**: FEAT-1060 — REPL worker closed-loop lifecycle and stage B filesystem isolation
**Spec**: `sdd/specs/repl-worker-registry-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: TASK-6680
**Assigned-to**: unassigned
**Discovered-from**: `issue:4195069b6453`

---

## Context

FEAT-1046 stage B runs shared, agent-scope REPL workers from `ReplPoolRegistry`. Each worker gets a private 0700
directory under `STATIC_DIR/reports/repl_sessions/<root>/<token>/` (`_RegistryPool._new_handle`, registry.py:141), but
the process keeps the server's full file permissions. User code that learns another worker's path can read that
identity's output. issue:4195069b6453 (major, vulnerability) asks for isolation enforced by the operating system.

This task implements spec §3 M3. It adds a standard-library `ctypes` wrapper over Linux Landlock (`fs_isolation.py`),
a `WorkerConfig.fs_isolation` flag, the restriction in `serve()` right before the ready frame, and the registry wiring:
the flag is always on for agent scope, and registration is refused on a host without Landlock.

Spec-author decisions (2026-12-20): registry tests in `test_pool.py` skip on hosts without Landlock; Arrow
shared-memory blocks get 96-bit random names, because a confined worker may open `/dev/shm` files; and
`restrict_filesystem()` refuses to run while another Python thread is alive.

It depends on TASK-6680, which edits `test_pool.py` first (closed-loop tests in `TestRegistryHardening`); this task
only adds Landlock skip markers there. It does not touch TASK-6679's `handle.py`. TASK-6682 documents this behaviour
in the wiki and depends on this task.

---

## Scope

- Create `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` with `FilesystemIsolationError`,
  `landlock_abi()`, `worker_read_paths()` and `restrict_filesystem()`, exactly as the spec skeleton declares them.
- Add `fs_isolation: bool = False` to `WorkerConfig`, right after `chdir_to_output`.
- In `serve()`, when `config.fs_isolation` is set: point `TMPDIR`, `tempfile.tempdir` and `MPLCONFIGDIR` at the
  worker's own directory, then restrict the process. Fail closed: no ready frame on any error.
- Make `ReplPoolRegistry._effective()` set `fs_isolation=True`.
- Make `ReplPoolRegistry.register()` raise `RuntimeError` naming Landlock, before any pool or output root exists,
  when `fs_isolation.landlock_abi() < 1`.
- Make `restrict_filesystem()` fail closed while any other Python thread is alive.
- Name every Arrow shared-memory block `"psm_" + secrets.token_hex(12)` in `encode_dataframe()` (96 random bits).
- Add a Landlock skip marker to every `test_pool.py` test that registers agents with `ReplPoolRegistry`. Nothing else
  in that file changes.
- Write `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py`.

**NOT in scope**:
- `handle.py`, `pool.py` and the closed-loop fixes (TASK-6679, TASK-6680).
- The wiki page, the FEAT-1046 AC4 amendment and `parrot sdd techwiki check` (TASK-6682).
- The code gate in `python_sanitizer.py` (issue:ebb0fe50bccb, claimed by another session).
- `packages/ai-parrot-server/src/parrot/manager/manager.py`: it already catches the `RuntimeError` (lines 1628-1629).
- Any `test_pool.py` change other than the import, the `needs_landlock` marker and its decorators; any `conftest.py`
  change.
- Skip markers in other suites, for example `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`.
- Replacing named shared memory with an fd-passing transport (see Known Shortcuts).
- Isolating turn-scope (private) workers, isolation on non-Linux hosts, Landlock network or IPC scoping.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` | CREATE | Landlock through `ctypes`: ABI probe, read roots, self-restriction |
| `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` | MODIFY | `WorkerConfig.fs_isolation: bool = False` |
| `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` | MODIFY | `serve()` restricts the filesystem before the ready frame |
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | MODIFY | `_effective()` sets the flag; `register()` refuses without Landlock |
| `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py` | MODIFY | `encode_dataframe()` names Arrow blocks `psm_` + 24 random hex characters |
| `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` | CREATE | Probe, read paths, restricted child, thread guard, registry worker, refusal, block name |
| `packages/ai-parrot/tests/repl_worker/test_pool.py` | MODIFY | Landlock skip markers on the tests that register agents; nothing else |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Verified on origin/dev `4cf7b98908`.

### Verified Imports
```python
# registry.py (existing, relative)
from .handle import WorkerHandle  # verified: packages/ai-parrot/src/parrot/tools/repl_worker/registry.py:20
from .protocol import WorkerConfig  # verified: packages/ai-parrot/src/parrot/tools/repl_worker/registry.py:22
# worker.py (existing)
from .protocol import (  # verified: packages/ai-parrot/src/parrot/tools/repl_worker/worker.py:34 (… WorkerConfig, … write_frame)
# tests
from parrot import conf  # verified: packages/ai-parrot/tests/repl_worker/test_pool.py:25; conf.PYTHON_REPL_MAX_WORKERS at packages/ai-parrot/src/parrot/conf.py:438
from parrot.tools.repl_worker import registry as registry_module  # verified: packages/ai-parrot/tests/repl_worker/test_pool.py:27
from parrot.tools.repl_worker.handle import WorkerBootstrapError, WorkerHandle  # verified: handle.py:115, handle.py:184
from parrot.tools.repl_worker.protocol import WorkerConfig  # verified: protocol.py:837
from parrot.tools.repl_worker.registry import ReplPoolRegistry, ReplSessionKey, ReplWorkerBudget  # verified: registry.py:198, :31, :46
from parrot.tools.repl_worker.transport import encode_dataframe, unlink_shm  # verified: transport.py:83, transport.py:300
# created by THIS task (stdlib only)
from parrot.tools.repl_worker import fs_isolation
from parrot.tools.repl_worker.fs_isolation import FilesystemIsolationError, restrict_filesystem, worker_read_paths
from parrot.tools.repl_worker.fs_isolation import landlock_abi  # the test_pool.py marker
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py:837
class WorkerConfig(BaseModel):
    #: FEAT-1046: run the worker inside its own output directory, so relative writes by user code stay private.  # line 877
    chdir_to_output: bool = False  # line 878 — the new field goes right below it

# packages/ai-parrot/src/parrot/tools/repl_worker/handle.py:356-367 — the WHOLE config crosses as argv[0] JSON,
# so a new WorkerConfig field reaches the worker with no handle.py change:
#     argv = [sys.executable, "-m", "parrot.tools.repl_worker.worker", self._config.model_dump_json(), ...]
class WorkerBootstrapError(RuntimeError): ...  # handle.py:115 — raised by wait_ready() when no ready frame arrives
class WorkerHandle:  # handle.py:184
    def __init__(self, config=None, output_dir=None, repl_kwargs=None, executor=None): ...  # line 187
    self._output_dir = output_dir  # line 218
    async def start(self) -> None: ...  # line 337
    async def wait_ready(self, timeout_s: float | None = None) -> ReadyResponse: ...  # line 649
    async def execute(self, code: str, debug: bool = False) -> str | dict: ...  # line 1076
    async def inject_dataframe(self, name: str, df: Any, *, strict: bool = False, envelope=None, max_bytes=None) -> None: ...  # line 1165
    async def get_var(self, name: str) -> Any: ...  # line 1273
    async def list_vars(self) -> list[str]: ...  # line 1302
    async def kill(self) -> None: ...  # line 1464

# packages/ai-parrot/src/parrot/tools/repl_worker/worker.py
logger = logging.getLogger(__name__)  # line 58
def _stage(message: str) -> None: ...  # line 61 — unbuffered stderr progress line, quoted in WorkerBootstrapError
def set_parent_death_signal() -> None: ...  # line 82 — ctypes/prctl pattern; libc = ctypes.CDLL("libc.so.6", use_errno=True) at :98
def serve(config: WorkerConfig, in_stream: BinaryIO, out_stream: BinaryIO, output_dir: Optional[str] = None,
          repl_kwargs: Optional[dict[str, Any]] = None, started_at: float | None = None) -> None:  # line 335
    namespace = WorkerNamespace(output_dir=output_dir, repl_kwargs=repl_kwargs)  # line 365 — setup_code runs here
    if config.chdir_to_output and output_dir:  # line 366
        os.chdir(output_dir)  # line 367
    write_frame(out_stream, ReadyResponse(pid=os.getpid(), bootstrap_ms=bootstrap_ms))  # line 374
def main(argv: Optional[list[str]] = None) -> None: ...  # line 412; config = WorkerConfig.model_validate_json(argv[0]) at :450

# packages/ai-parrot/src/parrot/tools/repl_worker/registry.py
_PROCESS_BUDGET = ReplWorkerBudget()  # line 80
class _RegistryPool(WorkerPool):  # line 108
    def _new_handle(self) -> WorkerHandle: ...  # line 141 — directory = self.root / secrets.token_hex(16); mkdir(mode=0o700)
class ReplPoolRegistry:  # line 198
    self._pools: dict[str, _RegistryPool] = {}  # line 204
    self._configs: dict[str, WorkerConfig] = {}  # line 205
    @staticmethod
    def _effective(config: WorkerConfig) -> WorkerConfig: ...  # lines 224-229
    async def register(self, agent: str, config: WorkerConfig, repl_kwargs: Optional[dict[str, Any]] = None) -> None:  # line 231
        effective = self._effective(config)  # line 248
        root = self._create_output_root()  # line 257
    @staticmethod
    def _create_output_root() -> Path: ...  # line 285 — Path(STATIC_DIR).resolve() / "reports" / "repl_sessions" / <token>
    def _is_registered(self, agent: str) -> bool: ...  # line 298
    def lease(self, key: ReplSessionKey, access_revision: str, ticket: Optional[int] = None
              ) -> AsyncContextManager[WorkerHandle]: ...  # line 319
    async def shutdown(self) -> None: ...  # line 616

# packages/ai-parrot/src/parrot/tools/repl_worker/transport.py
import pickle  # line 31 — stdlib imports at :29-33; no `secrets` import yet
class EncodedDataFrame(NamedTuple): ...  # line 74 — shm_name: Optional[str] at :78
def encode_dataframe(df: pd.DataFrame, name: str, *, strict: bool = False, max_bytes: Optional[int] = None
                     ) -> EncodedDataFrame: ...  # line 83, runs ON THE HOST
    shm = shared_memory.SharedMemory(create=True, size=max(size, 1))  # line 153 — CPython default name: 32 random bits
    return EncodedDataFrame(format="arrow", shm_name=shm.name, size=size, payload=None)  # line 167
def unlink_shm(shm_name: str) -> None: ...  # line 300 — host side, after the worker's ACK
def decode_dataframe_from_shm(shm_name: str, size: int) -> pd.DataFrame: ...  # line 266, runs IN THE WORKER
    shm = shared_memory.SharedMemory(name=shm_name)  # line 276 — opens /dev/shm/<name> with O_RDWR

# packages/ai-parrot/src/parrot/tools/pythonrepl.py:564 — setup_code is trusted and ungated:
#     result = self._execute_code(self.setup_code, enforce_security=False)
# packages/ai-parrot/src/parrot/security/python_sanitizer.py:220 — _DATA_IO_NAMES = frozenset({"open", "file"}):
#     user code cannot call open(); pandas readers are denied too (:198 "read_csv"); :476-487 user-defined names pass.
# packages/ai-parrot-server/src/parrot/manager/manager.py:1617 async def _register_repl_agent(...)
#     :1628 await registry.register(...)   :1629 except (RuntimeError, ValueError):  -> agent stays on turn scope (DO NOT EDIT)

# packages/ai-parrot/tests/repl_worker/conftest.py:12
def repl_output_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path: ...  # patches STATIC_DIR (module + env) to tmp_path
# packages/ai-parrot/tests/repl_worker/test_pool.py — origin/dev line numbers, before TASK-6680 lands; anchor on text
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError  # line 29 — the new import goes above it
abstract_module = importlib.import_module("parrot.tools.abstract")  # line 33 — the marker goes below it
def report_dir(tmp_path, monkeypatch): ...  # line 37
def process_budget(monkeypatch): ...  # line 52 — fresh ReplWorkerBudget + conf.PYTHON_REPL_MAX_WORKERS = 16
async def _registry(clock=time.monotonic, **overrides) -> ReplPoolRegistry: ...  # line 1510 — max_workers 6, prewarm 0, idle TTL 600
class TestReplPoolRegistry: ...  # line 1518 — all 10 tests call _registry()
class TestRegistryHardening: ...  # line 1740 — lease pattern at :1743-1749. Registering tests: :1743, :1751, :1765,
    # :1779, :1796. WorkerPool-only tests: :1811, :1844, plus 4 that TASK-6680 adds — they must keep running.
class TestLeaseRetirement: ...  # line 1875 — all 8 tests register (_registry() or ReplPoolRegistry())
class TestReplPoolTelemetry: ...  # line 2089 — registers nothing (patches registry_module._telemetry only)
async def test_same_identity_reuses_pid_other_identities_never_do(self, report_dir): ...  # line 1556 (TestReplPoolRegistry)
    # :1563 await handle.inject_dataframe("sales", pd.DataFrame(...)) — the only registry test that injects via Arrow/shm
```

### Does NOT Exist
- ~~`parrot.tools.repl_worker.fs_isolation`~~ — no such module yet; this task creates it.
- ~~`WorkerConfig.fs_isolation`~~ — not a field yet.
- ~~`FilesystemIsolationError`, `landlock_abi`, `worker_read_paths`, `restrict_filesystem`~~ — defined nowhere under `packages/`.
- ~~a `landlock` / `pylandlock` package~~ — not in `.venv`; do not add one (spec: no new dependency).
- ~~`os.prctl`, `os.landlock_*`~~ — the standard library has no wrappers; use `ctypes`. No `PR_SET_NO_NEW_PRIVS`
  constant exists in the repo either: define it locally (38).
- ~~`WorkerHandle.close_now`~~ — TASK-6679 adds it; this task does not use it.
- ~~a `report_dir` or `process_budget` fixture in `conftest.py`~~ — both live only in `test_pool.py`. Use conftest's
  `repl_output_dir` and define `process_budget` locally.
- ~~a gate-allowed file reader for user code~~ — `open` and pandas readers are denied by the code gate. The registry
  test reads through a trusted `setup_code` helper instead.
- ~~any Landlock, `TMPDIR`, `MPLCONFIGDIR` or `tempfile` handling in `worker.py`~~ — none today.
- ~~`secrets` in `transport.py`, or an explicit `name=` on its `SharedMemory(create=True, ...)` call~~ — today the
  block takes CPython's default name (`psm_` + 8 hex characters, 32 bits).
- ~~a Landlock import, marker or skip in `test_pool.py`~~ — none today.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/worker.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/tools/repl_worker/transport.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_fs_isolation.py",
      "action": "CREATE"
    },
    {
      "path": "packages/ai-parrot/tests/repl_worker/test_pool.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py#WorkerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/worker.py#serve",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/registry.py#ReplPoolRegistry._effective",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/registry.py#ReplPoolRegistry.register",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/transport.py#encode_dataframe",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestReplPoolRegistry",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestLeaseRetirement",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_shared_workers_run_in_their_private_directory",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_logout_refuses_a_turn_that_has_not_leased_yet",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_known_expiry_invalidates_and_renewal_replaces_it",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_setup_code_reaches_shared_workers_and_must_match",
    "sym:packages/ai-parrot/tests/repl_worker/test_pool.py#TestRegistryHardening.test_drain_uses_one_budget"
  ]
}
```

---

## Implementation Notes

### Pattern to Follow
```python
# ctypes + errno + prctl, as worker.py:82-106 (set_parent_death_signal) already does:
libc = ctypes.CDLL("libc.so.6", use_errno=True)
if libc.prctl(pr_set_pdeathsig, signal.SIGKILL) != 0:
    errno = ctypes.get_errno()
# Registry tests: mirror test_pool.py:51-57 (process_budget) and :1743-1749 (lease a handle, read handle._output_dir).
# Bootstrap failure: mirror test_handle.py:495-502 (start(), then pytest.raises(WorkerBootstrapError) on wait_ready()).
```

### Key Constraints
- `fs_isolation.py` imports only the standard library. A test child loads it by file path.
- Kernel facts (Linux uapi `linux/landlock.h`; numbers identical on x86_64 and aarch64): `landlock_create_ruleset`
  = 444, `landlock_add_rule` = 445, `landlock_restrict_self` = 446. `create_ruleset(NULL, 0,
  LANDLOCK_CREATE_RULESET_VERSION=1)` returns the ABI; `ENOSYS` or `EOPNOTSUPP` means 0.
  `struct landlock_ruleset_attr` starts with `u64 handled_access_fs`; pass size 8 to use only that field.
  `struct landlock_path_beneath_attr` is packed `{u64 allowed_access; s32 parent_fd}` (12 bytes).
  `LANDLOCK_RULE_PATH_BENEATH` = 1. Open rule paths with `os.O_PATH | os.O_CLOEXEC`. Call
  `prctl(PR_SET_NO_NEW_PRIVS=38, 1, 0, 0, 0)` before `landlock_restrict_self(ruleset_fd, 0)`.
- Access rights: EXECUTE 1<<0, WRITE_FILE 1<<1, READ_FILE 1<<2, READ_DIR 1<<3, REMOVE_DIR 1<<4, REMOVE_FILE 1<<5,
  MAKE_CHAR 1<<6, MAKE_DIR 1<<7, MAKE_REG 1<<8, MAKE_SOCK 1<<9, MAKE_FIFO 1<<10, MAKE_BLOCK 1<<11, MAKE_SYM 1<<12,
  REFER 1<<13 (ABI 2+), TRUNCATE 1<<14 (ABI 3+), IOCTL_DEV 1<<15 (ABI 5+). Handle every right the running ABI knows.
- A rule on a non-directory may only carry file rights (EXECUTE, WRITE_FILE, READ_FILE, TRUNCATE, IOCTL_DEV), or the
  kernel returns `EINVAL`. A rule's rights must be a non-empty subset of the handled rights.
- Grants: readable roots get READ_FILE, READ_DIR and EXECUTE; `own_dir` gets every handled right; `/dev/null` gets
  READ_FILE and WRITE_FILE, plus TRUNCATE when handled (ABI 3+ checks TRUNCATE on an `O_TRUNC` open, which is what
  `open(os.devnull, "w")` does); `/dev/shm`, when it is a directory, gets READ_FILE and WRITE_FILE beneath it — no
  READ_DIR (names cannot be listed) and no make or remove rights. The worker attaches Arrow blocks there with
  `O_RDWR` (transport.py:276).
- `encode_dataframe()` runs on the host and names each Arrow block `"psm_" + secrets.token_hex(12)`: 96 random bits,
  28 characters, under the 31-character macOS limit. Everything else in that function stays as it is.
- `syscall(2)` and `prctl(2)` are variadic in libc: pass every integer as `ctypes.c_long` / `ctypes.c_ulong` and
  set `syscall.restype = ctypes.c_long`. Use `ctypes.CDLL(None, use_errno=True)`.
- `landlock_abi()` never raises. Non-Linux or an unknown machine returns 0.
- Landlock and `PR_SET_NO_NEW_PRIVS` bind the calling thread and what it starts later. A Python thread started during
  bootstrap would stay unrestricted, so `restrict_filesystem()` raises `FilesystemIsolationError` when
  `threading.active_count() > 1`, before it probes Landlock. `serve()` runs every request on the main thread; call
  `restrict_filesystem()` there and nowhere else.
- In `test_pool.py`, add only the import, the `needs_landlock` marker and the `@needs_landlock` decorators.
- Order in `serve()`: namespace bootstrap (`setup_code`) → chdir → environment → restrict → ready frame. Fail closed:
  never catch the exception; the host gets `WorkerBootstrapError`.
- `registry.py` calls `fs_isolation.landlock_abi()` through the module object, so tests can monkeypatch it.
- Never call `restrict_filesystem()` inside the pytest process. Only a `python -I -c` child or a real worker may run it.
- Module-level `logger = logging.getLogger(__name__)`, never `print`. Google docstrings, type hints, 120 columns.

### Known Shortcuts
- `/dev/shm` file access without listing; blocks have 96-bit random names and live only during injection; upgrade
  when an fd-passing transport replaces named shared memory.

### References in Codebase
- `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` — `set_parent_death_signal` (ctypes pattern), `serve`.
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` — `_RegistryPool._new_handle`, `_create_output_root`.
- `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py:266-283` — the worker attaches shared memory.
- `packages/ai-parrot/tests/repl_worker/test_pool.py:1740-1749` — registry lease and private-directory test.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)
1. Create `fs_isolation.py` from blocks A–D — *why*: the worker and the registry share one probe and one restriction
   routine, and a stdlib-only module can be loaded by path in a throwaway child.
2. Add `WorkerConfig.fs_isolation` — *why*: the whole config already crosses to the worker as argv[0] JSON
   (handle.py:356-367), so no new argv slot and no `handle.py` change are needed.
3. Restrict the filesystem in `serve()` after the chdir and before the ready frame — *why*: `setup_code` and the
   namespace bootstrap need the wide view, user code must never run unconfined, and a failure must stop the worker
   before it reports ready.
4. Wire the registry: `_effective()` sets the flag, `register()` refuses without Landlock — *why*: stage B must
   never serve a shared worker the kernel does not confine; BotManager catches `RuntimeError` and keeps turn scope.
5. Name Arrow blocks `psm_` + 24 random hex characters in `encode_dataframe()` — *why*: a confined worker may open
   `/dev/shm` files, so a block name must not be guessable (96 bits instead of CPython's default 32).
6. Add the Landlock skip markers to `test_pool.py` — *why*: `register()` now raises without Landlock, so those tests
   skip instead of failing, while the WorkerPool-only tests of `TestRegistryHardening` keep running everywhere.
7. Write `test_fs_isolation.py` — *why*: prove the confinement in a child and in a real registry worker, never in
   the pytest process.
8. Run the Validation Commands. Fix a red registry test in `fs_isolation.py` (read paths, an extra rule), never by
   editing `test_pool.py` beyond the markers — *why*: the existing registry tests now run isolated workers and are
   the regression net.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (CREATE) — block A: header and constants
```python
"""Linux Landlock filesystem isolation for agent-scope REPL workers (FEAT-1060 M3, issue:4195069b6453).

A shared (agent-scope) worker restricts ITSELF right before it reports ready. It keeps read and write access to its
own output directory and read/execute access to the Python install and system libraries. Every other path, a sibling
worker's directory included, is denied by the kernel. Linux only, through ``ctypes``: no new dependency.

This module imports only the standard library, so a test can load it by file path in a throwaway interpreter.
"""

from __future__ import annotations

import ctypes
import errno
import functools
import logging
import os
import platform
import stat
import sys
import threading
from pathlib import Path
from typing import Any, Sequence

logger = logging.getLogger(__name__)

# Syscall numbers from the Linux uapi; identical on x86_64 and aarch64.
_SYS_LANDLOCK_CREATE_RULESET = 444
_SYS_LANDLOCK_ADD_RULE = 445
_SYS_LANDLOCK_RESTRICT_SELF = 446
_SUPPORTED_MACHINES = frozenset({"x86_64", "aarch64"})
_LANDLOCK_CREATE_RULESET_VERSION = 1
_LANDLOCK_RULE_PATH_BENEATH = 1
_PR_SET_NO_NEW_PRIVS = 38

# Filesystem access rights (linux/landlock.h).
_EXECUTE = 1 << 0
_WRITE_FILE = 1 << 1
_READ_FILE = 1 << 2
_READ_DIR = 1 << 3
_REFER = 1 << 13  # ABI 2+
_TRUNCATE = 1 << 14  # ABI 3+
_IOCTL_DEV = 1 << 15  # ABI 5+
#: ABI 1: EXECUTE (1 << 0) through MAKE_SYM (1 << 12).
_ACCESS_FS_V1 = (1 << 13) - 1
#: The only rights a rule on a non-directory may carry; anything else is EINVAL.
_FILE_RIGHTS = _EXECUTE | _WRITE_FILE | _READ_FILE | _TRUNCATE | _IOCTL_DEV
_READ_RIGHTS = _READ_FILE | _READ_DIR | _EXECUTE
#: Readable system roots, on top of the interpreter prefixes and sys.path.
_SYSTEM_READ_ROOTS = ("/usr", "/lib", "/lib64", "/etc", "/dev/null", "/dev/urandom")
```
**Why this shape**: the spec fixes the syscalls and the rights per ABI. Only the rights the code names get a
constant; the v1 block is one mask. Keep the numbers exactly as listed in Key Constraints.

### `fs_isolation.py` (CREATE) — block B: error type and ctypes plumbing
```python
class FilesystemIsolationError(RuntimeError):
    """Landlock is unavailable or refused the ruleset; the worker must not serve."""


class _RulesetAttr(ctypes.Structure):
    """``struct landlock_ruleset_attr``, first field only (the kernel accepts a size of 8)."""

    _fields_ = [("handled_access_fs", ctypes.c_uint64)]


class _PathBeneathAttr(ctypes.Structure):
    """Packed ``struct landlock_path_beneath_attr`` (12 bytes)."""

    _pack_ = 1
    _fields_ = [("allowed_access", ctypes.c_uint64), ("parent_fd", ctypes.c_int32)]


@functools.lru_cache(maxsize=1)
def _libc() -> ctypes.CDLL:
    """Return this process' C library with ``errno`` capture and a ``long`` ``syscall`` result."""
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def _syscall(number: int, *args: Any) -> int:
    """Call ``syscall(2)``. The libc wrapper is variadic, so every integer argument goes as a C ``long``.

    Args:
        number: The syscall number.
        *args: Integers, or ctypes pointers such as ``ctypes.byref(...)`` / ``ctypes.c_void_p(None)``.

    Returns:
        The syscall's non-negative result.

    Raises:
        OSError: The syscall failed; ``errno`` is preserved.
    """
    converted = [ctypes.c_long(arg) if isinstance(arg, int) else arg for arg in args]
    result = _libc().syscall(ctypes.c_long(number), *converted)
    if result < 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return int(result)
```
**Why this shape**: `ctypes.CDLL(None)` reaches libc without a hard-coded soname. Passing `c_long` avoids garbage in
the upper half of 64-bit registers. `ctypes.sizeof(_PathBeneathAttr) == 12` must hold.

### `fs_isolation.py` (CREATE) — block C: probe and read roots
```python
def landlock_abi() -> int:
    """Return the kernel's Landlock ABI version, or 0 when Landlock is unavailable (non-Linux, ENOSYS, EOPNOTSUPP)."""
    if sys.platform != "linux" or platform.machine() not in _SUPPORTED_MACHINES:
        return 0
    try:
        return _syscall(_SYS_LANDLOCK_CREATE_RULESET, ctypes.c_void_p(None), 0, _LANDLOCK_CREATE_RULESET_VERSION)
    except OSError as exc:
        if exc.errno not in (errno.ENOSYS, errno.EOPNOTSUPP):
            logger.warning("fs_isolation: Landlock ABI probe failed (errno=%s); treating it as unavailable", exc.errno)
        return 0
    except Exception as exc:  # noqa: BLE001 - the probe never raises
        logger.warning("fs_isolation: Landlock ABI probe unavailable: %s", exc)
        return 0


def _handled_access(abi: int) -> int:
    """Return every filesystem right the running Landlock ABI knows."""
    rights = _ACCESS_FS_V1
    if abi >= 2:
        rights |= _REFER
    if abi >= 3:
        rights |= _TRUNCATE
    if abi >= 5:
        rights |= _IOCTL_DEV
    return rights


def worker_read_paths(own_dir: Path) -> list[Path]:
    """Read-only roots a worker needs: sys.prefix, sys.base_prefix, sys.exec_prefix, existing sys.path directories,
    /usr, /lib, /lib64, /etc, /dev/null, /dev/urandom. Any path equal to or an ancestor of own_dir is dropped,
    so no rule grants access to a sibling worker's directory.

    Args:
        own_dir: The worker's private directory.

    Returns:
        Resolved, existing, de-duplicated paths, in candidate order.
    """
    own = Path(own_dir).resolve()
    candidates = [sys.prefix, sys.base_prefix, sys.exec_prefix]
    candidates += [entry for entry in sys.path if isinstance(entry, str) and Path(entry).is_dir()]
    candidates += list(_SYSTEM_READ_ROOTS)
    paths: list[Path] = []
    for raw in candidates:
        try:
            path = Path(raw).resolve()  # "" in sys.path is the working directory
        except (OSError, RuntimeError):
            continue
        if path == own or path in own.parents:
            logger.debug("fs_isolation: not granting %s (it is or contains the worker's own directory)", path)
            continue
        if path.exists() and path not in paths:
            paths.append(path)
    return paths
```
**Why this shape**: the docstring summary is the spec's. Dropping ancestors is what keeps a sibling directory out of
every rule: a sibling shares `own_dir.parent`, which is always an ancestor. Do not widen the candidate list unless a
Validation Command proves a system path is needed (see the FILL IN checklist).

### `fs_isolation.py` (CREATE) — block D: the restriction
```python
def _add_rule(ruleset_fd: int, path: Path, access: int) -> None:
    """Allow ``access`` beneath ``path``; a non-directory keeps only its file rights."""
    fd = os.open(path, os.O_PATH | os.O_CLOEXEC)
    try:
        if not stat.S_ISDIR(os.fstat(fd).st_mode):
            access &= _FILE_RIGHTS
        rule = _PathBeneathAttr(allowed_access=access, parent_fd=fd)
        _syscall(_SYS_LANDLOCK_ADD_RULE, ruleset_fd, _LANDLOCK_RULE_PATH_BENEATH, ctypes.byref(rule), 0)
    finally:
        os.close(fd)


def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None:
    """Restrict the CURRENT process: read and write own_dir, read and execute readable, nothing else.

    Landlock binds the calling thread and every thread or process it starts afterwards, so the call is refused while
    any other Python thread is alive. Call it on the thread that runs untrusted code, after everything that needs
    wider access has run.

    Args:
        own_dir: The worker's private directory; it gets every handled right.
        readable: Read-only roots, normally :func:`worker_read_paths`. A path that no longer exists is skipped.

    Raises:
        FilesystemIsolationError: Another Python thread is alive, Landlock is unavailable, or a syscall fails.
    """
    if threading.active_count() > 1:
        others = sorted(thread.name for thread in threading.enumerate() if thread is not threading.current_thread())
        raise FilesystemIsolationError(f"other Python threads would stay unrestricted: {others}")
    abi = landlock_abi()
    if abi < 1:
        raise FilesystemIsolationError("Linux Landlock is unavailable on this host")
    own = Path(own_dir).resolve()
    roots = [Path(path).resolve() for path in readable]
    if any(root == own or root in own.parents for root in roots):
        raise FilesystemIsolationError("a readable root is or contains the worker's own directory")
    handled = _handled_access(abi)
    attr = _RulesetAttr(handled_access_fs=handled)
    try:
        ruleset_fd = _syscall(_SYS_LANDLOCK_CREATE_RULESET, ctypes.byref(attr), ctypes.sizeof(attr), 0)
    except OSError as exc:
        raise FilesystemIsolationError(f"landlock_create_ruleset failed: {exc}") from exc
    try:
        _add_rule(ruleset_fd, own, handled)
        for root in roots:
            try:
                _add_rule(ruleset_fd, root, _READ_RIGHTS)
            except FileNotFoundError:
                logger.debug("fs_isolation: readable root %s vanished; not granted", root)
        _add_rule(ruleset_fd, Path(os.devnull), (_READ_FILE | _WRITE_FILE | _TRUNCATE) & handled)
        shm_dir = Path("/dev/shm")
        if shm_dir.is_dir():
            # Arrow transport (transport.py:276) attaches /dev/shm/<name> with O_RDWR. Files only: no READ_DIR, so
            # names cannot be listed, and no MAKE_*/REMOVE_* rights. Known Shortcut: see Implementation Notes.
            _add_rule(ruleset_fd, shm_dir, _READ_FILE | _WRITE_FILE)
        no_new_privs = ctypes.c_ulong(1), ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0)
        if _libc().prctl(_PR_SET_NO_NEW_PRIVS, *no_new_privs) != 0:
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
        _syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, 0)
    except OSError as exc:
        raise FilesystemIsolationError(f"Landlock refused the worker ruleset: {exc}") from exc
    finally:
        os.close(ruleset_fd)
    logger.info("fs_isolation: Landlock ABI %d enforced; %d readable roots", abi, len(roots))
```
**Why this shape**: the signature is the spec's. Every refusal or failure becomes `FilesystemIsolationError`, so
`serve()` fails closed. The thread guard runs first, so it holds (and is testable) on a host without Landlock. The
ancestor guard repeats `worker_read_paths()`'s rule for any caller. The `/dev/shm` rule is the decided Known
Shortcut. Close the ruleset fd on every path; the restriction survives it.

### `packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    chdir_to_output: bool = False' packages/ai-parrot/src/parrot/tools/repl_worker/protocol.py)
# AFTER — insert below `    chdir_to_output: bool = False` (verified: protocol.py:878), inside class WorkerConfig
    #: FEAT-1060: confine the worker with Linux Landlock to its own output directory (read/write) and the Python
    #: install and system libraries (read) before it reports ready. Set only by ReplPoolRegistry; fails closed.
    fs_isolation: bool = False
```
**Why**: the field rides the existing argv[0] JSON into the worker. The default keeps turn-scope workers and the
default `WorkerConfig` unchanged.

### `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` (MODIFY) — imports
```python
# occurrences: 1 (verified: grep -c 'import sys' packages/ai-parrot/src/parrot/tools/repl_worker/worker.py)
# AFTER — insert below `import sys` (verified: worker.py:29)
import tempfile

# occurrences: 1 (verified: grep -c 'from typing import Any, BinaryIO, Optional' packages/ai-parrot/src/parrot/tools/repl_worker/worker.py)
# BEFORE — insert above `from typing import Any, BinaryIO, Optional` (verified: worker.py:32)
from pathlib import Path

# occurrences: 1 (verified: grep -c 'from .protocol import (' packages/ai-parrot/src/parrot/tools/repl_worker/worker.py)
# BEFORE — insert above `from .protocol import (` (verified: worker.py:34)
from .fs_isolation import FilesystemIsolationError, restrict_filesystem, worker_read_paths
```
**Why**: `fs_isolation` is stdlib-only and cheap, so a top-level import costs nothing before `apply_rlimits()`.

### `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` (MODIFY) — `serve()`
```python
# occurrences: 1 (verified: grep -c '    if config.chdir_to_output and output_dir:' packages/ai-parrot/src/parrot/tools/repl_worker/worker.py)
# AFTER — insert below these two lines (verified: worker.py:366-367), above the FEAT-500 ready-frame comment (:368)
    if config.chdir_to_output and output_dir:
        os.chdir(output_dir)
    if config.fs_isolation:
        # FEAT-1060 M3 (issue:4195069b6453): confine this worker to its own directory BEFORE it reports ready.
        # setup_code and the namespace bootstrap above ran unrestricted; every request below runs confined.
        # Fail closed: any error propagates, the process exits without a ready frame, and the host raises
        # WorkerBootstrapError.
        if not output_dir:
            raise FilesystemIsolationError("fs_isolation needs the worker's own output directory")
        own_dir = Path(output_dir).resolve()
        os.environ["TMPDIR"] = str(own_dir)
        os.environ["MPLCONFIGDIR"] = str(own_dir)
        tempfile.tempdir = str(own_dir)
        _stage("restricting the filesystem to the worker's own directory (Landlock)")
        restrict_filesystem(own_dir, worker_read_paths(own_dir))
```
**Why**: the order is the spec's (after `os.chdir(output_dir)`, before the ready frame). Running after the chdir makes
an empty `sys.path` entry resolve to `own_dir`, which `worker_read_paths()` drops. Do not wrap the call in
`try/except`: the traceback reaches stderr and the host quotes it.

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY) — import
```python
# occurrences: 1 (verified: grep -c 'from .handle import WorkerHandle' packages/ai-parrot/src/parrot/tools/repl_worker/registry.py)
# BEFORE — insert above `from .handle import WorkerHandle` (verified: registry.py:20)
from . import fs_isolation
```
**Why**: a module-object import lets tests replace `fs_isolation.landlock_abi` with `monkeypatch.setattr`.

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY) — `ReplPoolRegistry._effective`
```python
# occurrences: 1 (verified: grep -c 'update={"prewarm_pool_size": min(1, config.prewarm_pool_size), "chdir_to_output": True}' packages/ai-parrot/src/parrot/tools/repl_worker/registry.py)
# REPLACE lines 224-229 (verified):
#     @staticmethod
#     def _effective(config: WorkerConfig) -> WorkerConfig:
#         """The settings a shared pool really runs: at most one spare, a private working directory."""
#         return config.model_copy(
#             update={"prewarm_pool_size": min(1, config.prewarm_pool_size), "chdir_to_output": True}
#         )
# WITH:
    @staticmethod
    def _effective(config: WorkerConfig) -> WorkerConfig:
        """The settings a shared pool really runs: at most one spare, a private, Landlock-confined working directory."""
        return config.model_copy(
            update={
                "prewarm_pool_size": min(1, config.prewarm_pool_size),
                "chdir_to_output": True,
                "fs_isolation": True,
            }
        )
```
**Why**: every shared pool is confined. `_accepts()` compares against `_effective()`, so live registrations stay
comparable without other edits.

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY) — `ReplPoolRegistry.register`
```python
# occurrences: 1 (verified: grep -c '            RuntimeError: The registry is shut down.' packages/ai-parrot/src/parrot/tools/repl_worker/registry.py)
# REPLACE the docstring line (verified: registry.py:240) WITH:
            RuntimeError: The registry is shut down, or the host has no Linux Landlock (agent scope needs it).

# occurrences: 1 (verified: grep -c '        effective = self._effective(config)' packages/ai-parrot/src/parrot/tools/repl_worker/registry.py)
# BEFORE — insert above `        effective = self._effective(config)` (verified: registry.py:248)
        if fs_isolation.landlock_abi() < 1:
            # FEAT-1060 M3: a shared worker must be confined by the kernel. BotManager catches this RuntimeError
            # and keeps the agent on turn scope (manager.py:1628-1629).
            raise RuntimeError("REPL agent scope needs Linux Landlock filesystem isolation; this host has none")
```
**Why**: the check runs before the lock, the output root and the pool, so a refusal leaves nothing behind.

### `packages/ai-parrot/src/parrot/tools/repl_worker/transport.py` (MODIFY) — `encode_dataframe`
```python
# occurrences: 1 (verified: grep -c 'import pickle' packages/ai-parrot/src/parrot/tools/repl_worker/transport.py)
# AFTER — insert below `import pickle` (verified: transport.py:31)
import secrets

# occurrences: 1 (verified: grep -c '    shm = shared_memory.SharedMemory(create=True, size=max(size, 1))' packages/ai-parrot/src/parrot/tools/repl_worker/transport.py)
# REPLACE that line (verified: transport.py:153, inside encode_dataframe) WITH:
    # FEAT-1060 M3: a 96-bit random name (28 characters, under the 31-character macOS limit) instead of CPython's
    # default 32-bit one, so a confined worker that may open /dev/shm files cannot guess another worker's block.
    shm = shared_memory.SharedMemory(name="psm_" + secrets.token_hex(12), create=True, size=max(size, 1))
```
**Why**: the host still creates, fills, closes and later unlinks the block exactly as before; only the name changes.
`shm.name` returns it without the leading slash, so `EncodedDataFrame.shm_name` is `psm_` + 24 hex characters. A
collision at 96 bits is negligible, so there is no retry loop (a collision would raise `FileExistsError`).

### `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` (CREATE) — block T1: header and constants
```python
"""FEAT-1060 M3: Landlock filesystem isolation of agent-scope REPL workers (issue:4195069b6453).

Landlock is only ever applied to a throwaway ``python -I -c`` child or to a real registry worker, never to the
pytest process. Tests that need Landlock skip when ``landlock_abi() == 0``.
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from parrot import conf
from parrot.tools.repl_worker import fs_isolation
from parrot.tools.repl_worker import registry as registry_module
from parrot.tools.repl_worker.fs_isolation import worker_read_paths
from parrot.tools.repl_worker.handle import WorkerBootstrapError, WorkerHandle
from parrot.tools.repl_worker.protocol import WorkerConfig
from parrot.tools.repl_worker.registry import ReplPoolRegistry, ReplSessionKey, ReplWorkerBudget
from parrot.tools.repl_worker.transport import encode_dataframe, unlink_shm

needs_landlock = pytest.mark.skipif(fs_isolation.landlock_abi() < 1, reason="Linux Landlock is unavailable here")

#: Run by ``python -I -c``: load fs_isolation.py by path (stdlib only), restrict ITSELF, report what still works.
_RESTRICTED_CHILD = """
import importlib, importlib.util, json, os, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("fs_isolation_under_test", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
own, secret, outside, mode = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), sys.argv[5]
if mode == "no-landlock":
    module.landlock_abi = lambda: 0
    try:
        module.restrict_filesystem(own, module.worker_read_paths(own))
    except module.FilesystemIsolationError as exc:
        sys.stdout.write(json.dumps({"refused": type(exc).__name__}))
    raise SystemExit(0)
if mode == "thread":
    import threading
    release = threading.Event()
    threading.Thread(target=release.wait, name="bootstrap-leftover", daemon=True).start()
    try:
        module.restrict_filesystem(own, module.worker_read_paths(own))
    except module.FilesystemIsolationError as exc:
        sys.stdout.write(json.dumps({"refused": type(exc).__name__, "names_thread": "bootstrap-leftover" in str(exc)}))
    release.set()
    raise SystemExit(0)
module.restrict_filesystem(own, module.worker_read_paths(own))
sys.modules.pop("colorsys", None)


def attempt(action):
    try:
        action()
        return "ok"
    except Exception as exc:
        return type(exc).__name__


sys.stdout.write(json.dumps({
    "write_own": attempt(lambda: (own / "written.txt").write_text("ok")),
    "import_stdlib": attempt(lambda: importlib.import_module("colorsys")),
    "read_sibling": attempt(secret.read_text),
    "write_outside": attempt(lambda: outside.write_text("leak")),
    "read_home": attempt(lambda: os.listdir(Path.home())),
}))
"""

#: Trusted, ungated setup_code (pythonrepl.py:564): user code cannot call open(), but it may call this helper.
_PROBE_SETUP = (
    "def probe(path):\n"
    "    try:\n"
    "        with open(path, encoding='utf-8') as fh:\n"
    "            return fh.read()\n"
    "    except OSError as exc:\n"
    "        return type(exc).__name__\n"
)
```
**Why this shape**: `-I` keeps the child's `sys.path` free of the working directory and `PYTHONPATH`, and loading by
path skips `import parrot`. The probe helper avoids depending on a code-gate gap (issue:ebb0fe50bccb) that another
session is closing.

### `test_fs_isolation.py` (CREATE) — block T2: fixtures and helpers
```python
@pytest.fixture(autouse=True)
def process_budget(monkeypatch: pytest.MonkeyPatch) -> ReplWorkerBudget:
    """A fresh process budget with a roomy cap, as in test_pool.py:51-57."""
    budget = ReplWorkerBudget()
    monkeypatch.setattr(registry_module, "_PROCESS_BUDGET", budget)
    monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 16)
    return budget


def _config(**overrides: object) -> WorkerConfig:
    """A small real-worker config, with the values test_pool.py::_registry uses."""
    values: dict[str, object] = {
        "deadline_ms": 5_000, "max_workers": 6, "prewarm_pool_size": 0, "idle_ttl_seconds": 600
    }
    values.update(overrides)
    return WorkerConfig(**values)


def _key(principal: str) -> ReplSessionKey:
    """One verified identity of the ``analyst`` agent."""
    return ReplSessionKey(agent="analyst", tenant="t1", principal=principal, login="l1", conversation="c1")


def _run_child(tmp_path: Path, mode: str) -> dict[str, str]:
    """Run ``_RESTRICTED_CHILD`` in a fresh interpreter and return its JSON report.

    Layout: ``tmp_path/own`` (the child's directory), ``tmp_path/sibling/secret.txt``, ``tmp_path/outside.txt``.
    """
    own, sibling = tmp_path / "own", tmp_path / "sibling"
    own.mkdir()
    sibling.mkdir()
    secret = sibling / "secret.txt"
    secret.write_text("sibling-only", encoding="utf-8")
    argv = [sys.executable, "-I", "-c", _RESTRICTED_CHILD, fs_isolation.__file__, str(own), str(secret)]
    argv += [str(tmp_path / "outside.txt"), mode]
    completed = subprocess.run(argv, cwd=own, capture_output=True, text=True, timeout=120, check=False)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)
```
**Why this shape**: conftest has no `process_budget` fixture (it lives in `test_pool.py`), so it is mirrored here.
Use conftest's `repl_output_dir` for every test that spawns a worker: it points `STATIC_DIR` at `tmp_path`.

### `test_fs_isolation.py` (CREATE) — block T3: tests
```python
def test_landlock_abi_is_a_non_negative_int_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """The probe returns an int >= 0 here, and 0 (never an exception) when it cannot run."""
    # FILL IN: assert the real result is an int >= 0; then monkeypatch fs_isolation._libc to raise OSError and,
    # separately, fs_isolation.platform.machine to return "sparc64"; assert landlock_abi() == 0 each time — bounded
    # by spec §4 "abi probe".


def test_worker_read_paths_never_grant_own_dir_or_an_ancestor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No returned path equals or contains own_dir, even when sys.path names its ancestors."""
    # FILL IN: own = tmp_path / "reports" / "root" / "w1" (mkdir parents); monkeypatch sys.path with str(tmp_path),
    # "/", str(own) and "" in front, and chdir to own.parent; assert no result == own.resolve() and none is in
    # own.resolve().parents; assert Path(sys.base_prefix).resolve() and Path("/dev/null") are in the result — bounded
    # by spec §4 "read paths drop ancestors".


def test_default_config_is_unisolated_and_the_registry_isolates() -> None:
    """Turn scope keeps the default; the registry's effective config turns isolation on."""
    # FILL IN: WorkerConfig().fs_isolation is False; ReplPoolRegistry._effective(WorkerConfig()) has fs_isolation
    # and chdir_to_output both True — bounded by AC "turn-scope workers and the default WorkerConfig behave as before".


@needs_landlock
def test_restricted_child_keeps_only_its_own_directory(tmp_path: Path) -> None:
    """A confined child writes its directory and imports stdlib; a sibling, the outside and $HOME are denied."""
    # FILL IN: see Test Specification row "restricted child" — bounded by AC1; never restrict the pytest process.


def test_restrict_filesystem_refuses_without_landlock(tmp_path: Path) -> None:
    """With the probe forced to 0, restrict_filesystem raises FilesystemIsolationError (checked in a child)."""
    # FILL IN: assert _run_child(tmp_path, "no-landlock") == {"refused": "FilesystemIsolationError"} — bounded by
    # the restrict_filesystem Raises contract.


def test_restrict_filesystem_refuses_while_another_thread_runs(tmp_path: Path) -> None:
    """A Python thread alive at call time would stay unrestricted, so the call fails closed (checked in a child)."""
    # FILL IN: assert _run_child(tmp_path, "thread") == {"refused": "FilesystemIsolationError", "names_thread": True}
    # — bounded by the thread guard in block D; it runs before the ABI probe, so this test needs no Landlock.


def test_arrow_blocks_get_a_96_bit_random_name() -> None:
    """encode_dataframe() names its shared-memory block psm_ followed by 24 hex characters."""
    # FILL IN: encoded = encode_dataframe(pd.DataFrame({"a": [1, 2]}), "sales"); in try/finally (unlink_shm when
    # encoded.shm_name is set) assert encoded.format == "arrow" and re.fullmatch(r"psm_[0-9a-f]{24}", encoded.shm_name)
    # — bounded by the transport.py block.


async def test_isolated_worker_without_output_dir_fails_bootstrap(repl_output_dir: Path) -> None:
    """fs_isolation without an output directory never reaches the ready frame (fail closed)."""
    # FILL IN: see Test Specification row "fail closed" — bounded by AC2; always await handle.kill() in finally.


@needs_landlock
async def test_registry_worker_cannot_read_another_workers_directory(repl_output_dir: Path) -> None:
    """An agent-scope worker reads its own directory but gets PermissionError on another worker's file."""
    # FILL IN: see Test Specification row "registry worker isolated" — bounded by AC1; registry.shutdown() in finally.


@needs_landlock
async def test_isolated_registry_worker_accepts_an_arrow_dataframe(repl_output_dir: Path) -> None:
    """Arrow inject_dataframe (shared memory) still works for a confined registry worker."""
    # FILL IN: see Test Specification row "arrow injection" — bounded by the /dev/shm rule in block D.


async def test_register_refuses_agent_scope_without_landlock(
    repl_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without Landlock, register() raises RuntimeError naming Landlock and creates no pool and no output root."""
    # FILL IN: see Test Specification row "refusal without Landlock" — bounded by AC2.
```
**Why this shape**: one test per spec §4 M3 row, plus guards for the default config, the fail-closed path, the
thread guard, the Arrow transport and the block name. Keep the names; `pd`, `re` and `asyncio` are used by the
arrow, block-name and fail-closed bodies.

### `packages/ai-parrot/tests/repl_worker/test_pool.py` (MODIFY) — Landlock skip markers only
```python
# occurrences: 1 (verified: grep -c 'from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError' packages/ai-parrot/tests/repl_worker/test_pool.py)
# BEFORE — insert above that line (verified: test_pool.py:29)
from parrot.tools.repl_worker.fs_isolation import landlock_abi

# occurrences: 1 (verified: grep -c 'abstract_module = importlib.import_module("parrot.tools.abstract")' packages/ai-parrot/tests/repl_worker/test_pool.py)
# AFTER — insert below that line (verified: test_pool.py:33), after one blank line
#: FEAT-1060: ReplPoolRegistry.register() refuses agent scope without Linux Landlock.
needs_landlock = pytest.mark.skipif(
    landlock_abi() < 1, reason="Linux Landlock unavailable: ReplPoolRegistry refuses agent scope (FEAT-1060)"
)

# Put `@needs_landlock` on the line directly above each anchor below, at the anchor's indentation.
# Each anchor: occurrences 1 (verified: grep -cF '<anchor>' packages/ai-parrot/tests/repl_worker/test_pool.py).
# Line numbers are origin/dev, before TASK-6680 lands; anchor on the text.
class TestReplPoolRegistry:  # :1518 — all 10 tests register
class TestLeaseRetirement:  # :1875 — all 8 tests register
    async def test_shared_workers_run_in_their_private_directory(self, report_dir):  # :1743 (TestRegistryHardening)
    async def test_logout_refuses_a_turn_that_has_not_leased_yet(self, report_dir):  # :1751
    async def test_known_expiry_invalidates_and_renewal_replaces_it(self, report_dir):  # :1765
    async def test_setup_code_reaches_shared_workers_and_must_match(self, report_dir):  # :1779
    async def test_drain_uses_one_budget(self, report_dir):  # :1796
```
**Why**: `register()` now raises without Landlock, so the tests that register skip instead of failing. `TestRegistryHardening`
is marked per test, not as a class: it also holds WorkerPool-only closed-loop tests (2 today, 4 more from TASK-6680)
that must keep running on every host. After TASK-6680 lands, grep the file for `_registry(` and `ReplPoolRegistry(`
and mark any new registering test the same way. `TestReplPoolTelemetry` registers nothing and stays unmarked.
Nothing else in the file changes.

### FILL IN checklist
- [ ] `fs_isolation.py::worker_read_paths` — contingency only: add a system root if, and only if, a Validation Command
  fails because a worker cannot read it. Never a path under `/tmp`, `/home`, `STATIC_DIR` or an ancestor of
  `own_dir`. Record each addition and the failing test in the Completion Note.
- [ ] `test_fs_isolation.py` — the eleven test bodies, as the Test Specification describes.

---

## Acceptance Criteria

- [ ] An agent-scope worker reads and writes only its own directory and reads the Python install and system
  libraries; it cannot read a sibling worker's directory (issue:4195069b6453).
- [ ] A Landlock failure in the worker fails bootstrap (no ready frame, the host raises `WorkerBootstrapError`).
  `register()` without Landlock raises `RuntimeError` naming Landlock and creates no pool and no output root; the
  manager keeps the agent on turn scope (`manager.py` unchanged).
- [ ] Turn-scope workers and the default `WorkerConfig` behave as before: `WorkerConfig().fs_isolation is False`,
  and `test_worker.py` passes unchanged.
- [ ] Arrow `inject_dataframe` still works for an isolated registry worker, and every Arrow block is named `psm_` + 24
  random hex characters (96 bits).
- [ ] `restrict_filesystem()` raises `FilesystemIsolationError` while another Python thread is alive.
- [ ] `landlock_abi()` returns an int ≥ 0 and never raises; Landlock tests, here and in `test_pool.py`, skip only when
  it returns 0.
- [ ] Imports work: `from parrot.tools.repl_worker.fs_isolation import FilesystemIsolationError, landlock_abi,
  restrict_filesystem, worker_read_paths`. `fs_isolation.py` imports only the standard library.
- [ ] No new dependency. No change to `handle.py`, `pool.py`, `python_sanitizer.py`, `manager.py` or `conftest.py`.
  `test_pool.py` gains only the `landlock_abi` import, the `needs_landlock` marker and its decorators.
- [ ] All Validation Commands pass.
- [ ] `ruff check` and `black --check --line-length 120` are clean on the seven files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_fs_isolation.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_worker.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py::TestRegistryHardening -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py::TestReplPoolRegistry::test_same_identity_reuses_pid_other_identities_never_do -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_transport.py -q`
- `pytest packages/ai-parrot/tests/tools/working_memory/task_memory/test_strict_worker_transport.py -q`

---

## Test Specification

The two `test_pool.py` commands rerun existing registry tests, which now spawn isolated workers (and skip without
Landlock). The second is the only existing registry test that injects a DataFrame over Arrow shared memory
(test_pool.py:1563). The two transport commands rerun the existing shared-memory tests against the new block names;
`test_strict_worker_transport.py:134` finds leaked blocks by the `psm_` prefix, which stays.

| Test | Checks |
|---|---|
| abi probe | `landlock_abi()` is an int ≥ 0; it returns 0 when `_libc` raises or the machine is unknown |
| read paths drop ancestors | with `tmp_path`, `"/"`, `own` and `""` on `sys.path`, no result equals or contains `own`; `sys.base_prefix` and `/dev/null` are kept |
| default config | `WorkerConfig().fs_isolation is False`; `_effective()` sets `fs_isolation` and `chdir_to_output` |
| restricted child | the report equals `{"write_own": "ok", "import_stdlib": "ok", "read_sibling": "PermissionError", "write_outside": "PermissionError", "read_home": "PermissionError"}`; `own/written.txt` holds `"ok"`; `outside.txt` does not exist |
| refusal in a child | `_run_child(tmp_path, "no-landlock") == {"refused": "FilesystemIsolationError"}` |
| thread guard | `_run_child(tmp_path, "thread") == {"refused": "FilesystemIsolationError", "names_thread": True}`; runs on any host |
| block name | `encode_dataframe(pd.DataFrame({"a": [1, 2]}), "sales")` gives `format == "arrow"` and `re.fullmatch(r"psm_[0-9a-f]{24}", shm_name)`; `unlink_shm(shm_name)` in `finally` |
| fail closed | `WorkerHandle(_config(fs_isolation=True), output_dir=None)`; `await handle.start()`; `pytest.raises(WorkerBootstrapError)` around `asyncio.wait_for(handle.wait_ready(), 60)`; assert `"FilesystemIsolationError"` is in the message when the quoted stderr tail carries it (record it otherwise) |
| registry worker isolated | see the snippet below |
| arrow injection | register with `_config()`, lease one worker; `await handle.inject_dataframe("sales", pd.DataFrame({"a": [1, 2]}))`; `"sales" in await handle.list_vars()` |
| refusal without Landlock | `monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 0)`; `pytest.raises(RuntimeError, match="Landlock")` around `register("analyst", _config())`; `registry._pools == {}`; `repl_output_dir.parent / "reports" / "repl_sessions"` does not exist; `await registry.shutdown()` in `finally` |

```python
registry = ReplPoolRegistry()
await registry.register("analyst", _config(), {"setup_code": _PROBE_SETUP})
try:
    assert registry._configs["analyst"].fs_isolation is True
    async with registry.lease(_key("u1"), "r1") as first:
        secret = Path(first._output_dir) / "secret.txt"
        secret.write_text("first-only", encoding="utf-8")  # the host (pytest) is not confined
        async with registry.lease(_key("u2"), "r1") as second:
            own = Path(second._output_dir) / "own.txt"
            own.write_text("second-own", encoding="utf-8")
            await second.execute(f"own_text = probe({str(own)!r})\nstolen = probe({str(secret)!r})")
            assert await second.get_var("own_text") == "second-own"
            assert await second.get_var("stolen") == "PermissionError"
finally:
    await registry.shutdown()
```

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-registry-tech-debt --feature-id FEAT-1060`)
2. **Read the spec** at the path listed above for full context (§3 M3, §4, §5, §7).
3. **Check dependencies** — TASK-6680 must be `"done"` in
   `sdd/tasks/index/repl-worker-registry-tech-debt.json` (it edits `test_pool.py` first).
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every class/method in "Existing Signatures" still has the listed attributes
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/repl-worker-registry-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands from the worktree with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-server/src` (spec Validation Notes)
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6681 repl-worker-registry-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

Task-specific rules:
- In `packages/ai-parrot/tests/repl_worker/test_pool.py`, only add the skip markers: the `landlock_abi` import, the
  `needs_landlock` marker and its decorators. After TASK-6680 lands, re-grep for `_registry(` and `ReplPoolRegistry(`
  and mark any new registering test the same way.
- If an existing registry test fails because a worker is now confined, the fix belongs in `fs_isolation.py` (its read
  paths or an extra rule), not in `test_pool.py`. Report the failing test and the fix in the Completion Note. If
  `fs_isolation.py` cannot fix it, stop, set the task `done-with-issues` and explain why.
- Do NOT touch `handle.py`, `pool.py`, `python_sanitizer.py` or `manager.py`.
- Never call `restrict_filesystem()` in the pytest process, and never run worker or REPL code outside pytest.
- If the real worker bootstrap starts a Python thread, every isolated worker fails bootstrap with the thread guard's
  message (it names the threads). Report that in the Completion Note, with the thread names and the module that
  starts them. Do not weaken the guard.
- Other suites that register agents, for example `packages/ai-parrot-server/tests/manager/test_scoped_bot_lifecycle.py`,
  get no markers in this task. Note in the Completion Note if they fail on a host without Landlock.

---

## Completion Note


- Task: TASK-6681
- Feature: repl-worker-registry-tech-debt
- Implementation SHA: ac38d64981bea805548e5edd0d418ced200ca33a
- Closed at (UTC): 2026-12-20T02:48:47+00:00
- Fix commits: ac38d64981bea805548e5edd0d418ced200ca33a

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| reviewer_note | No model feedback filed for the test correction: the originating attempt was held for an output-validation failure, not an implementation defect. |
| seat_summary | Seat: ergo (attempt 1, output-schema failure, adopted) then sonnet · Backend: nova / native · Model: us.amazon.ergo-1.0 / sonnet · Attempts: 2 · Duration: 1436.5s · Tokens: ergo 3136028 in / 41963 out; sonnet subagent 115522 total |
