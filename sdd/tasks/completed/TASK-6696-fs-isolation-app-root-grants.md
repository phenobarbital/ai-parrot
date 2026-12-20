# TASK-6696: Read roots by provenance and an app-root guard

**Feature**: FEAT-1065 — REPL worker filesystem isolation fixes (app root grants, unconfined native threads)
**Spec**: `sdd/specs/repl-worker-fs-isolation-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:c21bdf08449d`

---

## Context

This task implements spec module M1. FEAT-1060 confines agent-scope REPL workers with Landlock. Its
`worker_read_paths()` grants every existing `sys.path` directory except the worker's own directory and its ancestors.
A worker's `sys.path` holds the application root (navconfig `BASE_DIR`), `BASE_DIR/settings`, `BASE_DIR/agents`,
`BASE_DIR/plugins` and the spawn cwd. With `STATIC_DIR` outside `BASE_DIR`, the worker can read `env/.env`, the sources
and the settings (issue:c21bdf08449d, major vulnerability). Even with the default layout, `settings/`, `agents/` and
`plugins/` are granted today.

The fix chooses grants by provenance (interpreter prefixes, operator-declared directories, system roots) and refuses
isolation when the app root lies beneath a readable root, because Landlock cannot deny a path beneath a granted one.

---

## Scope

- Add `_pth_directories()` and `exposing_root()` to `fs_isolation.py` and rewrite `worker_read_paths()` to the spec's
  four candidate categories (§3 M1), with the new keyword-only `app_root` parameter.
- Add the keyword-only `app_root` parameter to `restrict_filesystem()` and refuse (before any Landlock syscall) when
  `exposing_root(app_root, readable)` is not `None`.
- Pass `conf.BASE_DIR` as `app_root` from `worker.serve()`.
- Add `ReplPoolRegistry._output_parent()` and a register-time preflight that raises `RuntimeError` when the app root
  would be readable (BotManager keeps the agent on turn scope).
- Write the M1 tests of spec §4 in `test_fs_isolation.py`.

**NOT in scope**: native threads, `LANDLOCK_RESTRICT_SELF_TSYNC`, `handle.py` (TASK-6697); the wiki page and
`test_sandbox_docs.py` (TASK-6698); narrowing `/usr` or `/etc`; the code gate (issue:ebb0fe50bccb).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` | MODIFY | provenance-based `worker_read_paths`, `_pth_directories`, `exposing_root`, `app_root` guard in `restrict_filesystem` |
| `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` | MODIFY | pass `conf.BASE_DIR` as `app_root` |
| `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` | MODIFY | `_output_parent()` and the register-time preflight |
| `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` | MODIFY | M1 tests |

---

## Codebase Contract (Anti-Hallucination)

Verified on origin/dev `b43a52e127`.

### Verified Imports
```python
# fs_isolation.py stays standard-library only; it gains:
import site  # stdlib; insert above "import stat" (fs_isolation.py:18)
# worker.py / registry.py, read at call time (parrot.conf is already imported by then):
from parrot import conf  # parrot/conf.py:6 does "from navconfig import BASE_DIR, config"
# registry.py already has:
from . import fs_isolation  # verified: registry.py:20
# tests already import (test_fs_isolation.py:10-31): asyncio, errno, io, json, os, re, subprocess, sys, tempfile,
# Path, pandas as pd, pytest, "from parrot import conf", fs_isolation, registry_module, worker_module,
# FilesystemIsolationError, worker_read_paths, WorkerConfig, ReplPoolRegistry, ReplSessionKey, ReplWorkerBudget
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py
_SYSTEM_READ_ROOTS = ("/usr", "/lib", "/lib64", "/etc", "/dev/null", "/dev/urandom")  # line 49
class FilesystemIsolationError(RuntimeError): ...  # line 52
def landlock_abi() -> int: ...  # line 98
def worker_read_paths(own_dir: Path) -> list[Path]: ...  # lines 125-151 (whole function replaced)
def _add_rule(ruleset_fd: int, path: Path, access: int) -> None: ...  # line 154
def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None:  # line 166
    # 180: if threading.active_count() > 1: ...   183: abi = landlock_abi()
    # 186: own = Path(own_dir).resolve()          187: roots = [Path(path).resolve() for path in readable]
    # 188-189: if any(root == own or root in own.parents ...): raise FilesystemIsolationError("a readable root ...")

# packages/ai-parrot/src/parrot/tools/repl_worker/worker.py
def serve(config, in_stream, out_stream, output_dir=None, repl_kwargs=None, started_at=None) -> None:
    # 371: if config.fs_isolation:   378: own_dir = Path(output_dir).resolve()
    # 383: restrict_filesystem(own_dir, worker_read_paths(own_dir))

# packages/ai-parrot/src/parrot/tools/repl_worker/registry.py
class ReplPoolRegistry:
    async def register(self, agent: str, config: WorkerConfig, repl_kwargs: Optional[dict[str, Any]] = None) -> None:
        # 245: Raises docstring line "RuntimeError: The registry is shut down, or the host has no Linux Landlock ..."
        # 253-256: if fs_isolation.landlock_abi() < 1: raise RuntimeError("REPL agent scope needs Linux Landlock ...")
        # 257: effective = self._effective(config)
    @staticmethod
    def _create_output_root() -> Path:  # line 294; 296 lazy STATIC_DIR import; 298 parent expression

# packages/ai-parrot-server/src/parrot/manager/manager.py:1628-1629 — _register_repl_agent catches
# (RuntimeError, ValueError) from registry.register(...) and keeps the agent on turn scope.

# packages/ai-parrot/tests/repl_worker/test_fs_isolation.py
needs_landlock = pytest.mark.skipif(fs_isolation.landlock_abi() < 1, ...)  # line 32
_RESTRICTED_CHILD = """..."""  # lines 35-79, modes no-landlock / thread / default — do not change it
_PROBE_SETUP = (...)  # ungated helper probe(path) -> file text or the OSError class name
def process_budget(monkeypatch) -> ReplWorkerBudget  # autouse fixture, line 93
def _config(**overrides) -> WorkerConfig  # line 101
def _key(principal: str) -> ReplSessionKey  # line 113
def _run_child(tmp_path: Path, mode: str) -> dict[str, str]  # line 118
async def test_register_refuses_agent_scope_without_landlock(repl_output_dir, monkeypatch)  # line 277, last test

# packages/ai-parrot/tests/repl_worker/conftest.py:12
def repl_output_dir(tmp_path, monkeypatch) -> Path  # STATIC_DIR -> tmp_path (process AND env), i.e. outside BASE_DIR
```

### Does NOT Exist
- ~~`fs_isolation._pth_directories`~~, ~~`fs_isolation.exposing_root`~~ — this task creates them
- ~~`worker_read_paths(..., app_root=...)`~~, ~~`restrict_filesystem(..., app_root=...)`~~ — no `app_root` parameter yet
- ~~`ReplPoolRegistry._output_parent`~~ — this task creates it
- ~~`fs_isolation.native_thread_caps`~~, ~~`_LANDLOCK_RESTRICT_SELF_TSYNC`~~ — TASK-6697, not this task
- ~~`parrot.conf.ENV_DIR`~~ / ~~`SETTINGS_DIR`~~ — not used here; `env/` and `settings/` are `app_root / "env"` and `app_root / "settings"`
- ~~user-site paths from `site` in a `python -I` child~~ — `site.ENABLE_USER_SITE` is false there

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/worker.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/repl_worker/registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_fs_isolation.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py#worker_read_paths",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py#restrict_filesystem",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/worker.py#serve",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/registry.py#ReplPoolRegistry.register",
    "sym:packages/ai-parrot/src/parrot/tools/repl_worker/registry.py#ReplPoolRegistry._create_output_root"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `fs_isolation.py` imports only the standard library: tests load it by file path in a `python -I` child.
- Landlock is never applied to the pytest process. Every restriction runs in a child interpreter or a real registry
  worker, as the existing tests do.
- `from parrot import conf` inside `serve()` is a cache hit: the namespace bootstrap imported `parrot.conf` through
  `parrot/tools/abstract.py:20`. A first import there would run navconfig's chdir and move the worker out of its output
  directory, so keep the import after the bootstrap (inside the isolation block).
- The registry preflight must create nothing: `_output_parent()` only computes a path. The existing
  `test_register_refuses_agent_scope_without_landlock` asserts no output root exists after a refusal.
- `exposing_root` is checked against the final `readable` list in `restrict_filesystem` and against
  `worker_read_paths(...)` in the preflight. Interpreter prefixes and system roots are NOT filtered by `app_root`: an
  app root beneath them is refused instead, because Landlock cannot carve it out.

### References in Codebase
- `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py:118` — `_run_child` pattern for child interpreters
- `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py:245` — real-registry probe test pattern
- `/usr/lib/python3.12/site.py` `addpackage()` — how `.pth` lines are read (skip `#`, run `import` lines, join the rest to the site dir)

---

## Implementation Blueprint

### Steps (in order)
1. Add `import site` to `fs_isolation.py` — *why*: `_pth_directories()` reads the interpreter's site directories.
2. Replace `worker_read_paths` (125-151) with the blocks below (`_pth_directories`, `exposing_root`, then the new
   `worker_read_paths`) — *why*: grants by provenance close the app-root, `settings/`, `agents/`, `plugins/` grants (AC-1, AC-2).
3. Change `restrict_filesystem`'s signature and add the `app_root` refusal after line 189 — *why*: an app root beneath
   a readable root is readable whatever else is granted (AC-3).
4. Pass `app_root` from `worker.serve()` — *why*: the worker is where the restriction is applied.
5. Add `_output_parent()` and the register preflight — *why*: fail at register so BotManager keeps turn scope instead of
   every spawn failing at runtime.
6. Write the tests, run the Validation Commands, commit only the four files.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — import
```python
# occurrences: 1 (verified: grep -c -x 'import stat' fs_isolation.py)
# BEFORE — insert above `import stat` (verified: fs_isolation.py:18)
import site
```

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — new helpers
```python
# occurrences: 1 (verified: grep -c -x 'def worker_read_paths(own_dir: Path) -> list[Path]:' fs_isolation.py)
# REPLACE — lines 125-151 (the whole old function, up to its "    return paths", before "def _add_rule") with this
# block followed by the new worker_read_paths block below.
def _pth_directories() -> list[Path]:
    """Directories named by the path lines of this interpreter's site-directory ``.pth`` files (editable installs).

    Mirrors ``site.addpackage``: blank lines, ``#`` comments and ``import`` lines are skipped, and a relative line
    resolves against its site directory. Unreadable files or directories are skipped.

    Returns:
        Resolved, existing directories, de-duplicated, in site-directory then sorted file order.
    """
    site_dirs = list(getattr(site, "getsitepackages", lambda: [])())
    if site.ENABLE_USER_SITE:
        site_dirs.append(site.getusersitepackages())
    found: list[Path] = []
    for raw_dir in site_dirs:
        base = Path(raw_dir)
        try:
            pth_files = sorted(base.glob("*.pth"))
        except OSError as exc:
            logger.debug("fs_isolation: cannot list site directory %s: %s", base, exc)
            continue
        for pth in pth_files:
            try:
                lines = pth.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeDecodeError) as exc:
                logger.debug("fs_isolation: skipping unreadable %s: %s", pth, exc)
                continue
            for line in lines:
                entry = line.strip()
                if not entry or entry.startswith("#") or entry.startswith(("import ", "import\t")):
                    continue
                try:
                    candidate = (base / entry).resolve()  # an absolute entry replaces base
                except (OSError, RuntimeError):
                    continue
                if candidate.is_dir() and candidate not in found:
                    found.append(candidate)
    return found


def exposing_root(app_root: Path, roots: Sequence[Path]) -> Path | None:
    """Return the first root that is ``app_root`` or one of its ancestors, else ``None``.

    Landlock has no deny rules, so an application root beneath a readable root is readable whatever else is granted.

    Args:
        app_root: The application root (navconfig ``BASE_DIR``).
        roots: Read-only roots, normally :func:`worker_read_paths`.

    Returns:
        The covering root as given, or ``None``.
    """
    app = Path(app_root).resolve()
    for root in roots:
        resolved = Path(root).resolve()
        if resolved == app or resolved in app.parents:
            return Path(root)
    return None
```
**Why**: `_pth_directories` follows `site.addpackage` so the grants match what `site` put on `sys.path`; `exposing_root`
is shared by the worker and the register preflight.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — new `worker_read_paths`
```python
# (same REPLACE, continued) — directly after exposing_root
def worker_read_paths(own_dir: Path, *, app_root: Path | None = None) -> list[Path]:
    """Read-only roots a worker needs, chosen by provenance (FEAT-1065, issue:c21bdf08449d).

    Candidates, in order: ``sys.prefix``, ``sys.base_prefix``, ``sys.exec_prefix``; ``sys.path`` directories equal to or
    beneath one of them; ``sys.path`` directories declared by a site-directory ``.pth`` file or named in ``PYTHONPATH``;
    /usr, /lib, /lib64, /etc, /dev/null, /dev/urandom. No other ``sys.path`` entry (the working directory, the
    application root, settings/, agents/, plugins/) is granted. A path equal to or an ancestor of own_dir is dropped,
    so no rule grants a sibling worker's directory. With ``app_root``, a declared directory equal to or an ancestor of
    it, or equal to or beneath its env/ or settings/ directory, is dropped too.

    Args:
        own_dir: The worker's private directory.
        app_root: The application root (navconfig ``BASE_DIR``), or ``None``.

    Returns:
        Resolved, existing, de-duplicated paths, in candidate order.
    """
    own = Path(own_dir).resolve()
    # FILL IN: resolve the three prefixes and every str sys.path entry naming an existing directory, skipping any that
    #          raises OSError/RuntimeError on resolve() — bounded by spec §3 M1 categories 1-2.
    # FILL IN: declared = set(_pth_directories()) | the resolved existing directories of
    #          os.environ.get("PYTHONPATH", "").split(os.pathsep) (skip empty parts); keep the on-sys.path directories
    #          that are in declared, in sys.path order — bounded by category 3 (a "-I" child has no PYTHONPATH on sys.path).
    # FILL IN: when app_root is given, drop a declared directory that is == app or in app.parents, or == / beneath
    #          app / "env" or app / "settings", with logger.debug — bounded by AC-1/AC-2.
    # FILL IN: candidates = prefixes + sys.path dirs beneath a prefix + declared dirs + _SYSTEM_READ_ROOTS; then keep the
    #          existing loop: resolve, drop == own or in own.parents (logger.debug), keep existing, de-duplicate in order.
    raise NotImplementedError
```
**Why**: the categories are the spec's; `app_root` filters only the operator-declared category, because prefixes and
system roots that cover the app root are refused by `exposing_root` instead.

### `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` (MODIFY) — `restrict_filesystem`
```python
# occurrences: 1 (verified: grep -c -x 'def restrict_filesystem(own_dir: Path, readable: Sequence[Path]) -> None:' fs_isolation.py)
# REPLACE the signature line (verified: fs_isolation.py:166) with:
def restrict_filesystem(own_dir: Path, readable: Sequence[Path], *, app_root: Path | None = None) -> None:
# and add to its docstring Args (after the "readable:" entry):
#        app_root: The application root (navconfig BASE_DIR); the call is refused when it lies beneath a readable root.
# and to Raises: "..., or the application root lies beneath a readable root."

# occurrences: 1 (verified: grep -c -x on the line 'raise FilesystemIsolationError("a readable root is or contains the
#                 worker's own directory")' at 8-space indent, fs_isolation.py)
# AFTER — insert below that line (verified: fs_isolation.py:189)
    if app_root is not None:
        exposed = exposing_root(app_root, roots)
        if exposed is not None:
            # FEAT-1065 (issue:c21bdf08449d): Landlock cannot deny a path beneath a granted one.
            raise FilesystemIsolationError(
                f"the application root {Path(app_root).resolve()} lies beneath the readable root {exposed}"
            )
```
**Why**: the refusal runs after the thread and ABI checks and before `landlock_create_ruleset`, so nothing is applied.

### `packages/ai-parrot/src/parrot/tools/repl_worker/worker.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x '        restrict_filesystem(own_dir, worker_read_paths(own_dir))' worker.py)
# REPLACE that line (verified: worker.py:383) with:
        from parrot import conf  # noqa: PLC0415 - read at call time; the namespace bootstrap already imported it

        app_root = Path(conf.BASE_DIR).resolve()
        restrict_filesystem(own_dir, worker_read_paths(own_dir, app_root=app_root), app_root=app_root)
```
**Why**: `BASE_DIR` is the app root the issue names; the import must stay after the bootstrap (see Key Constraints).

### `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x on the docstring line 'RuntimeError: The registry is shut down, or the host has
#                 no Linux Landlock (agent scope needs it).' at 12-space indent, registry.py:245)
# REPLACE that docstring line with:
            RuntimeError: The registry is shut down, the host has no Linux Landlock (agent scope needs it), or a
                confined worker could still read the application root.

# occurrences: 1 (verified: grep -c -x on 'raise RuntimeError("REPL agent scope needs Linux Landlock filesystem
#                 isolation; this host has none")' at 12-space indent, registry.py:256)
# AFTER — insert below that line, before "        effective = self._effective(config)" (registry.py:257)
        from parrot import conf  # noqa: PLC0415 - read at call time so tests can patch BASE_DIR

        app_root = Path(conf.BASE_DIR).resolve()
        exposed = fs_isolation.exposing_root(
            app_root, fs_isolation.worker_read_paths(self._output_parent(), app_root=app_root)
        )
        if exposed is not None:
            # FEAT-1065 (issue:c21bdf08449d): BotManager catches this and keeps the agent on turn scope
            # (manager.py:1628-1629).
            raise RuntimeError(f"REPL agent scope would leave the application root {app_root} readable through {exposed}")
```
**Why**: the preflight reuses the worker's own computation, so the host refuses exactly what a worker would refuse.

```python
# occurrences: 1 (verified: grep -c -x '    def _create_output_root() -> Path:' registry.py)
# BEFORE — insert above the "    @staticmethod" line that precedes it (registry.py:293)
    @staticmethod
    def _output_parent() -> Path:
        """Return the directory holding every generation's private output root (STATIC_DIR/reports/repl_sessions)."""
        from ..abstract import STATIC_DIR  # noqa: PLC0415 - read at call time

        return Path(STATIC_DIR).resolve() / "reports" / "repl_sessions"

# then inside _create_output_root, REPLACE lines 296-298 (the lazy STATIC_DIR import, the blank line and
# 'parent = Path(STATIC_DIR).resolve() / "reports" / "repl_sessions"') with:
        parent = ReplPoolRegistry._output_parent()
```
**Why**: one definition of the output parent for the preflight and the creation; the preflight creates nothing.

### `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` (MODIFY) — child script and helper
```python
# APPEND at the end of the file (after test_register_refuses_agent_scope_without_landlock, lines 277-289)

#: Run by "python -I -c": load fs_isolation.py by path, restrict ITSELF against an app tree, report what works.
#: argv: fs_isolation path, own dir, app dir, mode. TASK-6697 adds thread modes to this script.
_ISOLATION_CHILD = """
import importlib.util, json, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("fs_isolation_under_test", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
own, app, mode = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
"""
# FILL IN: the child's modes, each writing one JSON object to stdout — bounded by spec §4 M1:
#   "app-root": put app, app/settings, app/agents at the front of sys.path, then
#       module.restrict_filesystem(own, module.worker_read_paths(own, app_root=app), app_root=app); report
#       write_own, read_env (app/env/.env) and read_settings (app/settings/settings.py) as "ok" or the exception name.
#   "app-exposed": module.restrict_filesystem(own, [app.parent], app_root=app) -> report
#       {"refused": <exception class name>, "names_app_root": "application root" in str(exc)}.


def _run_isolation_child(tmp_path: Path, mode: str) -> dict[str, object]:
    """Run _ISOLATION_CHILD in a fresh interpreter and return its JSON report.

    Layout: tmp_path/own (the child's directory, also its cwd) and tmp_path/apps/app holding env/.env,
    settings/settings.py and agents/ (the app root lies outside the worker's directory, as with an external STATIC_DIR).
    """
    # FILL IN: build the layout, run [sys.executable, "-I", "-c", _ISOLATION_CHILD, fs_isolation.__file__, own, app, mode]
    #          like _run_child (cwd=own, timeout=120, check=False), assert returncode == 0 with stderr, json.loads stdout.
    raise NotImplementedError
```
**Why**: a new child script keeps `_RESTRICTED_CHILD` untouched and gives TASK-6697 one place to add thread modes.

### `packages/ai-parrot/tests/repl_worker/test_fs_isolation.py` (MODIFY) — tests
```python
# (same APPEND, continued) — names and docstrings are binding, bodies are FILL IN
def test_worker_read_paths_skip_app_tree_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """sys.path entries for the app root, settings/, agents/ and plugins/ are not granted (external STATIC_DIR)."""
    # FILL IN: spec §4 "non-provenance entries dropped"; own = tmp_path/"ext_static"/"w1"


def test_worker_read_paths_grant_pth_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Directories named by .pth path lines and on sys.path are granted; import lines and comments are not paths."""
    # FILL IN: monkeypatch.setattr(fs_isolation.site, "getsitepackages", lambda: [str(site_dir)]) and
    #          monkeypatch.setattr(fs_isolation.site, "ENABLE_USER_SITE", False); absolute + relative lines; one .pth
    #          directory left off sys.path is not granted


def test_worker_read_paths_drop_declared_app_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A .pth or PYTHONPATH directory that is the app root, an ancestor, or under app/env or app/settings is dropped."""
    # FILL IN: spec §4 ".pth app root dropped" and "PYTHONPATH directories" (monkeypatch.setenv("PYTHONPATH", ...))


def test_exposing_root_finds_the_covering_root(tmp_path: Path) -> None:
    """exposing_root returns the root an app lies beneath, and None for an unrelated root."""
    # FILL IN


@needs_landlock
def test_restricted_child_cannot_read_the_app_tree(tmp_path: Path) -> None:
    """A child restricted with app_root cannot read app/env/.env or app/settings/settings.py but writes its own dir."""
    # FILL IN: _run_isolation_child(tmp_path, "app-root") == {"write_own": "ok", "read_env": "PermissionError",
    #          "read_settings": "PermissionError"}


@needs_landlock
def test_restrict_filesystem_refuses_an_exposed_app_root(tmp_path: Path) -> None:
    """With the app root beneath a readable root, restrict_filesystem raises before any Landlock syscall."""
    # FILL IN: _run_isolation_child(tmp_path, "app-exposed")


async def test_register_refuses_an_exposed_app_root(
    repl_output_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """register() raises RuntimeError and creates no pool when a readable root covers conf.BASE_DIR."""
    # FILL IN: patch fs_isolation.landlock_abi -> 8 (reach the preflight on any host), conf.BASE_DIR -> a dir beneath
    #          a root that a patched fs_isolation.worker_read_paths returns; pytest.raises(RuntimeError,
    #          match="application root"); registry._pools == {}; finally await registry.shutdown()


@needs_landlock
async def test_registry_worker_cannot_read_the_app_root(repl_output_dir: Path) -> None:
    """With STATIC_DIR outside BASE_DIR (repl_output_dir), a real worker gets PermissionError on BASE_DIR/pyproject.toml."""
    # FILL IN: skip when the file does not exist; register with {"setup_code": _PROBE_SETUP}; lease _key("u1");
    #          execute probe(...) into a variable; get_var(...) == "PermissionError"; finally shutdown()
```
**Why**: each test maps to one row of spec §4 M1; the real-worker test reproduces the reviewer's `pyproject.toml` read.

### FILL IN checklist
- [ ] `fs_isolation.py::worker_read_paths` — the four categories and the `app_root` filter; bounded by spec §3 M1, AC-1, AC-2
- [ ] `test_fs_isolation.py::_ISOLATION_CHILD` — modes `app-root` and `app-exposed`; bounded by spec §4 M1
- [ ] `test_fs_isolation.py::_run_isolation_child` — layout and run; bounded by the `_run_child` pattern
- [ ] the eight test bodies; bounded by spec §4 M1 rows

---

## Acceptance Criteria

- [ ] AC-1. With `STATIC_DIR` outside `BASE_DIR`, an agent-scope worker cannot read `BASE_DIR`, its `settings/`, `agents/`,
  `plugins/` or `env/` (real-worker test and child test).
- [ ] AC-2. `worker_read_paths` grants only the interpreter prefixes, `sys.path` directories beneath them, `sys.path`
  directories declared by `.pth` files or named in `PYTHONPATH` (minus the app root, its ancestors, its `env/` and
  `settings/` trees), and the system roots.
- [ ] AC-3. `restrict_filesystem(..., app_root=...)` raises `FilesystemIsolationError` when the app root lies beneath a
  readable root, before any Landlock syscall; `register` raises `RuntimeError` in the same case and creates no pool.
- [ ] AC-4. The existing tests in `test_fs_isolation.py` and the other files below still pass, including the two
  real-registry isolation tests.
- [ ] AC-5. `fs_isolation.py` imports only the standard library; `ruff check` is clean on the four files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_fs_isolation.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_worker.py -q`
- `pytest packages/ai-parrot/tests/repl_worker/test_pool.py -q`

---

## Test Specification

See the test blocks in the Implementation Blueprint (names and docstrings are binding) and spec §4, M1 rows.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-fs-isolation-fixes --feature-id FEAT-1065`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** before writing any code; fix the contract first if it drifted
5. **Update status** in `sdd/tasks/index/repl-worker-fs-isolation-fixes.json` → `"in-progress"` and commit only that file
6. **Implement** from the blueprint; complete every `# FILL IN:`; never change a fixed signature or path
7. **Verify** with the Validation Commands (`PYTHONPATH=packages/ai-parrot/src` in a worktree)
8. **Commit the code** — only the four files above
9. **Close the task** with `parrot sdd task close TASK-6696 repl-worker-fs-isolation-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6696
- Feature: repl-worker-fs-isolation-fixes
- Implementation SHA: 36c4fcaec82d56425bda7bcac60a1ef5ff591409
- Closed at (UTC): 2026-12-20T11:21:56+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| deviations | Updated one existing test stub for the new app_root keyword; added private helper _existing_directories(); updated the _SYSTEM_READ_ROOTS comment. |
| lint_residual | fs_isolation.py:154 PIE810; registry.py:260 ASYNC240 (reported debt) |
| residual_risk | An editable install declared only through an import-hook .pth gets no read grant (spec Known Shortcuts). |
| reuse | Reuse Assessment: edited FEAT-1060 worker_read_paths/restrict_filesystem in place; no existing helper reads .pth path lines. Decision: R6/R7 edit at existing function plus stdlib site. |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 718s · Tokens: 122829 total |
| validation | merge tier: 191 passed, exit 0 |

### Feature review corrections

- Fix commit eceb4d1690: symlinked env/ and settings/ targets are guarded; read paths are computed before chdir; the register preflight runs off the event loop; lint and format fixed.
- Model feedback: coder-feedback:228cdc3dc504b9870a237dec.
- Validation: fs_isolation, handle, sandbox_docs, transport and worker tests green. test_pool.py: 100 passed, 1 failed, the same failure as with dev source (issue:a0ce9393c01a).
