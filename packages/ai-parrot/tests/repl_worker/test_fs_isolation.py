"""FEAT-1060 M3: Landlock filesystem isolation of agent-scope REPL workers (issue:4195069b6453).

Landlock is only ever applied to a throwaway ``python -I -c`` child or to a real registry worker, never to the
pytest process. Tests that need Landlock skip when ``landlock_abi() == 0``.
"""

from __future__ import annotations

import asyncio
import errno
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from parrot import conf
from parrot.tools.repl_worker import fs_isolation
from parrot.tools.repl_worker import handle as handle_module
from parrot.tools.repl_worker import registry as registry_module
from parrot.tools.repl_worker import worker as worker_module
from parrot.tools.repl_worker.fs_isolation import FilesystemIsolationError, worker_read_paths
from parrot.tools.repl_worker.protocol import WorkerConfig
from parrot.tools.repl_worker.registry import ReplPoolRegistry, ReplSessionKey, ReplWorkerBudget
from parrot.tools.repl_worker.transport import encode_dataframe, unlink_shm

needs_landlock = pytest.mark.skipif(fs_isolation.landlock_abi() < 1, reason="Linux Landlock is unavailable here")
needs_tsync = pytest.mark.skipif(fs_isolation.landlock_abi() < 8, reason="Landlock TSYNC (ABI 8) is unavailable here")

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


@pytest.fixture(autouse=True)
def process_budget(monkeypatch: pytest.MonkeyPatch) -> ReplWorkerBudget:
    """A fresh process budget with a roomy cap, as in test_pool.py:51-57."""
    budget = ReplWorkerBudget()
    monkeypatch.setattr(registry_module, "_PROCESS_BUDGET", budget)
    monkeypatch.setattr(conf, "PYTHON_REPL_MAX_WORKERS", 16)
    return budget


@pytest.fixture
def child_imports_code_under_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every child of the test (a real worker or a ``subprocess.run``) import the ``parrot`` under test.

    The pytest process may run from another directory than it started in (``conf.BASE_DIR``, the primary checkout,
    when the suite runs in a worktree), so a relative ``PYTHONPATH`` part such as the worktree form
    ``PYTHONPATH=packages/ai-parrot/src`` resolves against another checkout in a child, which then imports that
    checkout's sources. Prepending the absolute source root of the in-process ``fs_isolation`` module, and dropping
    the relative parts, pins the child to the code this test imported.

    Args:
        monkeypatch: pytest's monkeypatch fixture; restores ``PYTHONPATH`` after the test.
    """
    source_root = Path(fs_isolation.__file__).resolve().parents[3]
    inherited = [part for part in os.environ.get("PYTHONPATH", "").split(os.pathsep) if os.path.isabs(part)]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(source_root), *inherited]))


def _config(**overrides: object) -> WorkerConfig:
    """A small real-worker config, with the values test_pool.py::_registry uses."""
    values: dict[str, object] = {
        "deadline_ms": 5_000,
        "max_workers": 6,
        "prewarm_pool_size": 0,
        "idle_ttl_seconds": 600,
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


def test_landlock_abi_is_a_non_negative_int_and_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """The probe returns an int >= 0 here, and 0 (never an exception) when it cannot run."""
    abi = fs_isolation.landlock_abi()
    assert isinstance(abi, int) and abi >= 0

    def unavailable() -> object:
        raise OSError(errno.ENOSYS, "landlock not implemented")

    monkeypatch.setattr(fs_isolation, "_libc", unavailable)
    assert fs_isolation.landlock_abi() == 0
    monkeypatch.setattr(fs_isolation.platform, "machine", lambda: "sparc64")
    assert fs_isolation.landlock_abi() == 0


def test_worker_read_paths_never_grant_own_dir_or_an_ancestor(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No returned path equals or contains own_dir, even when sys.path names its ancestors."""
    own = tmp_path / "reports" / "root" / "w1"
    own.mkdir(parents=True)
    monkeypatch.setattr(sys, "path", [str(tmp_path), "/", str(own), ""] + sys.path)
    monkeypatch.chdir(own.parent)

    paths = worker_read_paths(own)
    own_resolved = own.resolve()
    assert all(path != own_resolved and path not in own_resolved.parents for path in paths)
    assert Path(sys.base_prefix).resolve() in paths
    assert Path("/dev/null") in paths


def test_default_config_is_unisolated_and_the_registry_isolates() -> None:
    """Turn scope keeps the default; the registry's effective config turns isolation on."""
    assert WorkerConfig().fs_isolation is False
    effective = ReplPoolRegistry._effective(WorkerConfig())
    assert effective.fs_isolation is True
    assert effective.chdir_to_output is True


@needs_landlock
def test_restricted_child_keeps_only_its_own_directory(tmp_path: Path) -> None:
    """A confined child writes its directory and imports stdlib; a sibling, the outside and $HOME are denied."""
    assert _run_child(tmp_path, "restrict") == {
        "write_own": "ok",
        "import_stdlib": "ok",
        "read_sibling": "PermissionError",
        "write_outside": "PermissionError",
        "read_home": "PermissionError",
    }
    assert (tmp_path / "own" / "written.txt").read_text(encoding="utf-8") == "ok"
    assert not (tmp_path / "outside.txt").exists()


def test_restrict_filesystem_refuses_without_landlock(tmp_path: Path) -> None:
    """With the probe forced to 0, restrict_filesystem raises FilesystemIsolationError (checked in a child)."""
    assert _run_child(tmp_path, "no-landlock") == {"refused": "FilesystemIsolationError"}


def test_restrict_filesystem_refuses_while_another_thread_runs(tmp_path: Path) -> None:
    """A Python thread alive at call time would stay unrestricted, so the call fails closed (checked in a child)."""
    assert _run_child(tmp_path, "thread") == {"refused": "FilesystemIsolationError", "names_thread": True}


def test_arrow_blocks_get_a_96_bit_random_name() -> None:
    """encode_dataframe() names its shared-memory block psm_ followed by 24 hex characters."""
    encoded = None
    try:
        encoded = encode_dataframe(pd.DataFrame({"a": [1, 2]}), "sales")
        assert encoded.format == "arrow"
        assert encoded.shm_name is not None
        assert re.fullmatch(r"psm_[0-9a-f]{24}", encoded.shm_name)
    finally:
        if encoded is not None and encoded.shm_name is not None:
            unlink_shm(encoded.shm_name)


def _serve_isolated(monkeypatch: pytest.MonkeyPatch, output_dir: str | None, sent: io.BytesIO) -> None:
    """Run ``serve()`` in-process with ``fs_isolation`` and a stubbed namespace, writing its frames to ``sent``.

    Only for failures raised before the process is restricted: the caller never lets Landlock run here.
    """
    monkeypatch.setattr(worker_module, "WorkerNamespace", lambda **_: None)
    # serve() repoints these; monkeypatch restores them after the test.
    monkeypatch.setenv("TMPDIR", os.environ.get("TMPDIR", "/tmp"))
    monkeypatch.setenv("MPLCONFIGDIR", os.environ.get("MPLCONFIGDIR", "/tmp"))
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)
    worker_module.serve(_config(fs_isolation=True), io.BytesIO(), sent, output_dir=output_dir)


def test_isolated_worker_without_output_dir_never_reports_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    """fs_isolation without an output directory raises before any frame (fail closed)."""
    sent = io.BytesIO()
    with pytest.raises(FilesystemIsolationError, match="needs the worker's own output directory"):
        _serve_isolated(monkeypatch, None, sent)
    assert sent.getvalue() == b""


def test_a_landlock_failure_in_the_worker_is_fatal_before_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """serve() does not swallow a refused ruleset, and sends nothing: the host sees a bootstrap failure."""
    sent = io.BytesIO()

    def refuse(own_dir: Path, readable: object, *, app_root: Path | None = None) -> None:
        raise FilesystemIsolationError("ruleset refused")

    monkeypatch.setattr(worker_module, "restrict_filesystem", refuse)
    with pytest.raises(FilesystemIsolationError, match="ruleset refused"):
        _serve_isolated(monkeypatch, str(tmp_path), sent)
    assert sent.getvalue() == b""


@needs_landlock
@pytest.mark.usefixtures("child_imports_code_under_test")
async def test_registry_worker_cannot_read_another_workers_directory(repl_output_dir: Path) -> None:
    """An agent-scope worker reads its own directory but gets PermissionError on another worker's file."""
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


@needs_landlock
@pytest.mark.usefixtures("child_imports_code_under_test")
async def test_isolated_registry_worker_accepts_an_arrow_dataframe(repl_output_dir: Path) -> None:
    """Arrow inject_dataframe (shared memory) still works for a confined registry worker."""
    registry = ReplPoolRegistry()
    await registry.register("analyst", _config())
    try:
        async with registry.lease(_key("u1"), "r1") as handle:
            await handle.inject_dataframe("sales", pd.DataFrame({"a": [1, 2]}))
            assert "sales" in await handle.list_vars()
    finally:
        await registry.shutdown()


async def test_register_refuses_agent_scope_without_landlock(
    repl_output_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without Landlock, register() raises RuntimeError naming Landlock and creates no pool and no output root."""
    monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 0)
    registry = ReplPoolRegistry()
    try:
        with pytest.raises(RuntimeError, match="Landlock"):
            await registry.register("analyst", _config())
        assert registry._pools == {}
        assert not (repl_output_dir.parent / "reports" / "repl_sessions").exists()
    finally:
        await registry.shutdown()


#: Run by "python -I -c": load fs_isolation.py by path, restrict ITSELF against an app tree, report what works.
#: argv: fs_isolation path, own dir, app dir, mode. TASK-6697 adds thread modes to this script.
_ISOLATION_CHILD = """
import _thread, importlib.util, json, sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("fs_isolation_under_test", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
own, app, mode = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]


def attempt(action):
    try:
        action()
        return "ok"
    except Exception as exc:
        return type(exc).__name__


def start_native_reader():
    release = _thread.allocate_lock()
    release.acquire()
    started = _thread.allocate_lock()
    started.acquire()
    finished = _thread.allocate_lock()
    finished.acquire()
    result = {}

    def reader():
        started.release()
        release.acquire()
        result["thread_read"] = attempt((app / "env" / ".env").read_text)
        finished.release()

    _thread.start_new_thread(reader, ())
    started.acquire()
    return release, finished, result


if mode == "app-root":
    sys.path[:0] = [str(app), str(app / "settings"), str(app / "agents")]
    module.restrict_filesystem(own, module.worker_read_paths(own, app_root=app), app_root=app)
    report = {
        "write_own": attempt(lambda: (own / "written.txt").write_text("ok")),
        "read_env": attempt((app / "env" / ".env").read_text),
        "read_settings": attempt((app / "settings" / "settings.py").read_text),
    }
elif mode == "app-exposed":
    try:
        module.restrict_filesystem(own, [app.parent], app_root=app)
        report = {"refused": None}
    except module.FilesystemIsolationError as exc:
        report = {"refused": type(exc).__name__, "names_app_root": "application root" in str(exc)}
elif mode == "tsync-native":
    release, finished, report = start_native_reader()
    module.restrict_filesystem(own, module.worker_read_paths(own, app_root=app), app_root=app)
    release.release()
    finished.acquire()
elif mode == "old-abi-native":
    module.landlock_abi = lambda: 7
    release, finished, thread_result = start_native_reader()
    try:
        module.restrict_filesystem(own, module.worker_read_paths(own, app_root=app), app_root=app)
        report = {"refused": None, "names_native": False}
    except module.FilesystemIsolationError as exc:
        report = {"refused": type(exc).__name__, "names_native": "native threads" in str(exc)}
    release.release()
    finished.acquire()
elif mode == "old-abi":
    module.landlock_abi = lambda: 7
    module.restrict_filesystem(own, module.worker_read_paths(own, app_root=app), app_root=app)
    report = {
        "write_own": attempt(lambda: (own / "written.txt").write_text("ok")),
        "read_env": attempt((app / "env" / ".env").read_text),
    }
else:
    raise SystemExit(f"unknown mode {mode}")
sys.stdout.write(json.dumps(report))
"""


def _run_isolation_child(tmp_path: Path, mode: str) -> dict[str, object]:
    """Run _ISOLATION_CHILD in a fresh interpreter and return its JSON report.

    Layout: tmp_path/own (the child's directory, also its cwd) and tmp_path/apps/app holding env/.env,
    settings/settings.py and agents/ (the app root lies outside the worker's directory, as with an external STATIC_DIR).
    """
    own, app = tmp_path / "own", tmp_path / "apps" / "app"
    own.mkdir()
    for name in ("env", "settings", "agents"):
        (app / name).mkdir(parents=True)
    (app / "env" / ".env").write_text("SECRET=1", encoding="utf-8")
    (app / "settings" / "settings.py").write_text("SECRET = 1", encoding="utf-8")
    argv = [sys.executable, "-I", "-c", _ISOLATION_CHILD, fs_isolation.__file__, str(own), str(app), mode]
    completed = subprocess.run(argv, cwd=own, capture_output=True, text=True, timeout=120, check=False)
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


def _make_dirs(*paths: Path) -> list[Path]:
    """Create each directory and return the resolved paths."""
    for path in paths:
        path.mkdir(parents=True, exist_ok=True)
    return [path.resolve() for path in paths]


def test_worker_read_paths_skip_app_tree_entries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """sys.path entries for the app root, settings/, agents/ and plugins/ are not granted (external STATIC_DIR)."""
    app = tmp_path / "app"
    entries = _make_dirs(app, app / "settings", app / "agents", app / "plugins")
    (own,) = _make_dirs(tmp_path / "ext_static" / "w1")
    monkeypatch.delenv("PYTHONPATH", raising=False)
    monkeypatch.setattr(sys, "path", [str(entry) for entry in entries] + sys.path)
    monkeypatch.chdir(app)

    paths = worker_read_paths(own, app_root=app)
    assert not set(entries) & set(paths)
    assert fs_isolation.exposing_root(app, paths) is None


def test_worker_read_paths_grant_pth_directories(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Directories named by .pth path lines and on sys.path are granted; import lines and comments are not paths."""
    site_dir, absolute, relative, unlisted, commented, imported, own = _make_dirs(
        tmp_path / "site",
        tmp_path / "absolute_src",
        tmp_path / "site" / "relative_src",
        tmp_path / "unlisted_src",
        tmp_path / "site" / "#commented",
        tmp_path / "site" / "import os",
        tmp_path / "own",
    )
    lines = [str(absolute), "relative_src", "", "#commented", "import os", str(unlisted)]
    (site_dir / "__editable__.pkg.pth").write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(fs_isolation.site, "getsitepackages", lambda: [str(site_dir)])
    monkeypatch.setattr(fs_isolation.site, "ENABLE_USER_SITE", False)
    monkeypatch.delenv("PYTHONPATH", raising=False)
    on_path = [str(path) for path in (absolute, relative, commented, imported)]
    monkeypatch.setattr(sys, "path", on_path + sys.path)

    paths = worker_read_paths(own)
    assert absolute in paths and relative in paths
    assert not {unlisted, commented, imported} & set(paths)


def test_worker_read_paths_drop_declared_app_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A .pth or PYTHONPATH directory that is the app root, an ancestor, or under app/env or app/settings is dropped."""
    app_parent, app, settings, env_child, source, off_path, site_dir, own = _make_dirs(
        tmp_path / "apps",
        tmp_path / "apps" / "app",
        tmp_path / "apps" / "app" / "settings",
        tmp_path / "apps" / "app" / "env" / "x",
        tmp_path / "src",
        tmp_path / "off_path",
        tmp_path / "site",
        tmp_path / "own",
    )
    (site_dir / "app.pth").write_text(f"{app}\n{app_parent}\n", encoding="utf-8")
    monkeypatch.setattr(fs_isolation.site, "getsitepackages", lambda: [str(site_dir)])
    monkeypatch.setattr(fs_isolation.site, "ENABLE_USER_SITE", False)
    declared = [source, settings, env_child, off_path]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(["", *(str(path) for path in declared)]))
    on_path = [str(path) for path in (app, app_parent, source, settings, env_child)]
    monkeypatch.setattr(sys, "path", on_path + sys.path)

    paths = worker_read_paths(own, app_root=app)
    assert source in paths
    assert not {app, app_parent, settings, env_child, off_path} & set(paths)


def test_exposing_root_finds_the_covering_root(tmp_path: Path) -> None:
    """exposing_root returns the root an app lies beneath, and None for an unrelated root."""
    app, unrelated, child = _make_dirs(tmp_path / "apps" / "app", tmp_path / "other", tmp_path / "apps" / "app" / "src")
    assert fs_isolation.exposing_root(app, [unrelated, app.parent]) == app.parent
    assert fs_isolation.exposing_root(app, [app]) == app
    assert fs_isolation.exposing_root(app, [unrelated, child]) is None


@pytest.mark.parametrize("name", ["env", "settings", "agents", "plugins"])
def test_symlinked_private_directory_is_not_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A root covering the target of a symlinked private directory is not granted and counts as exposing."""
    app, shared, target, own = _make_dirs(
        tmp_path / "app", tmp_path / "shared", tmp_path / "shared" / name, tmp_path / "own"
    )
    (app / name).symlink_to(target, target_is_directory=True)
    monkeypatch.setenv("PYTHONPATH", str(shared))
    monkeypatch.setattr(sys, "path", [str(shared), *sys.path])

    assert shared not in worker_read_paths(own, app_root=app)
    assert fs_isolation.exposing_root(app, [shared]) == shared


def test_worker_computes_read_paths_before_leaving_the_startup_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """serve() resolves the grants before chdir_to_output, so a relative PYTHONPATH part keeps its meaning."""
    start, output = _make_dirs(tmp_path / "start", tmp_path / "out")
    monkeypatch.chdir(start)
    monkeypatch.setattr(tempfile, "tempdir", None)
    for variable in ("TMPDIR", "MPLCONFIGDIR"):
        monkeypatch.setenv(variable, str(tmp_path))
    seen: list[Path] = []

    def record(own_dir: Path, *, app_root: Path | None = None) -> list[Path]:
        seen.append(Path.cwd())
        return []

    def refuse(own_dir: Path, readable: object, *, app_root: Path | None = None) -> None:
        raise FilesystemIsolationError("stop before the service loop")

    monkeypatch.setattr(worker_module, "WorkerNamespace", lambda **kwargs: None)
    monkeypatch.setattr(worker_module, "worker_read_paths", record)
    monkeypatch.setattr(worker_module, "restrict_filesystem", refuse)
    config = _config(fs_isolation=True, chdir_to_output=True)

    with pytest.raises(FilesystemIsolationError):
        worker_module.serve(config, io.BytesIO(), io.BytesIO(), output_dir=str(output))
    assert seen == [start]
    assert Path.cwd() == output


@pytest.mark.parametrize("name", ["env", "settings", "agents", "plugins"])
def test_declared_private_directory_is_not_granted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """PYTHONPATH naming a private directory of the app root, or a directory beneath it, grants neither."""
    app, private, child, own = _make_dirs(
        tmp_path / "app", tmp_path / "app" / name, tmp_path / "app" / name / "sub", tmp_path / "own"
    )
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(private), str(child)]))
    monkeypatch.setattr(sys, "path", [str(private), str(child), *sys.path])

    assert not {private, child} & set(worker_read_paths(own, app_root=app))


@needs_landlock
def test_restricted_child_cannot_read_the_app_tree(tmp_path: Path) -> None:
    """A child restricted with app_root cannot read app/env/.env or app/settings/settings.py but writes its own dir."""
    assert _run_isolation_child(tmp_path, "app-root") == {
        "write_own": "ok",
        "read_env": "PermissionError",
        "read_settings": "PermissionError",
    }


@needs_landlock
def test_restrict_filesystem_refuses_an_exposed_app_root(tmp_path: Path) -> None:
    """With the app root beneath a readable root, restrict_filesystem raises before any Landlock syscall."""
    assert _run_isolation_child(tmp_path, "app-exposed") == {
        "refused": "FilesystemIsolationError",
        "names_app_root": True,
    }


def test_native_thread_caps_depend_on_the_abi() -> None:
    """ABI 8+ needs no caps; below it the caps are the seven NATIVE_THREAD_CAPS entries."""
    assert fs_isolation.native_thread_caps(8) == {}
    assert fs_isolation.native_thread_caps(7) == fs_isolation.NATIVE_THREAD_CAPS
    assert len(fs_isolation.native_thread_caps(7)) == 7
    assert fs_isolation.native_thread_caps(7) is not fs_isolation.NATIVE_THREAD_CAPS


@needs_tsync
def test_tsync_confines_a_pre_existing_native_thread(tmp_path: Path) -> None:
    """On ABI 8+, a thread started before the restriction cannot read outside the worker's paths."""
    assert _run_isolation_child(tmp_path, "tsync-native") == {"thread_read": "PermissionError"}


@needs_landlock
def test_old_abi_refuses_while_a_native_thread_runs(tmp_path: Path) -> None:
    """Below ABI 8, a thread invisible to threading makes restrict_filesystem refuse, naming native threads."""
    assert _run_isolation_child(tmp_path, "old-abi-native") == {
        "refused": "FilesystemIsolationError",
        "names_native": True,
    }


@needs_landlock
def test_old_abi_restricts_a_single_threaded_process(tmp_path: Path) -> None:
    """Below ABI 8 with no other thread, the restriction applies as before."""
    assert _run_isolation_child(tmp_path, "old-abi") == {
        "write_own": "ok",
        "read_env": "PermissionError",
    }


@needs_landlock
@pytest.mark.usefixtures("child_imports_code_under_test")
def test_real_bootstrap_restricts_itself_below_abi_8(tmp_path: Path) -> None:
    """The real bootstrap, spawned with the caps, confines itself with landlock_abi forced to 7."""
    code = """
import sys
from pathlib import Path
from parrot.tools import abstract as abstract_module

abstract_module.STATIC_DIR = Path(sys.argv[1])
from parrot.tools.repl_worker import fs_isolation, worker

output_dir = Path(sys.argv[1]).resolve() / "w"
output_dir.mkdir()
worker.WorkerNamespace(output_dir=str(output_dir), repl_kwargs={})
from parrot import conf

fs_isolation.landlock_abi = lambda: 7
app_root = Path(conf.BASE_DIR).resolve()
readable = fs_isolation.worker_read_paths(output_dir, app_root=app_root)
fs_isolation.restrict_filesystem(output_dir, readable, app_root=app_root)
(output_dir / "written.txt").write_text("ok")
try:
    (Path(sys.argv[1]) / "sibling.txt").read_text()
except PermissionError:
    print("confined")
"""
    (tmp_path / "sibling.txt").write_text("SECRET", encoding="utf-8")
    env = {**os.environ, **fs_isolation.NATIVE_THREAD_CAPS, "STATIC_DIR": str(tmp_path)}
    completed = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines()[-1] == "confined"


@pytest.mark.skipif(sys.platform != "linux", reason="/proc/self/task is Linux-only")
@pytest.mark.usefixtures("child_imports_code_under_test")
def test_caps_keep_the_worker_bootstrap_single_threaded(tmp_path: Path) -> None:
    """With NATIVE_THREAD_CAPS in its environment, a child that builds a WorkerNamespace has exactly one task."""
    output_dir = tmp_path / "w"
    code = """
import os, sys
from pathlib import Path
from parrot.tools import abstract as abstract_module

abstract_module.STATIC_DIR = Path(sys.argv[1])
try:
    import pandas
except ImportError:
    pass
try:
    import pyarrow
except ImportError:
    pass
from parrot.tools.repl_worker import worker

output_dir = Path(sys.argv[1]) / "w"
output_dir.mkdir()
worker.WorkerNamespace(output_dir=str(output_dir), repl_kwargs={})
print(len(os.listdir("/proc/self/task")))
"""
    env = {**os.environ, **fs_isolation.NATIVE_THREAD_CAPS, "STATIC_DIR": str(tmp_path)}
    completed = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.splitlines()[-1] == "1"
    assert output_dir.is_dir()


def test_spawn_env_is_none_unless_isolated_below_abi_8(monkeypatch: pytest.MonkeyPatch) -> None:
    """_spawn_env: None for fs_isolation=False and for ABI 8; below ABI 8 the caps plus the inherited environment."""
    monkeypatch.setenv("FEAT_1065_KEEP", "1")
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "8")
    monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 8)
    assert handle_module._spawn_env(_config()) is None
    assert handle_module._spawn_env(_config(fs_isolation=True)) is None

    monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 7)
    env = handle_module._spawn_env(_config(fs_isolation=True))
    assert env is not None
    assert env["FEAT_1065_KEEP"] == "1"
    assert all(env[name] == value for name, value in fs_isolation.NATIVE_THREAD_CAPS.items())


async def test_register_refuses_an_exposed_app_root(
    repl_output_dir: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """register() raises RuntimeError and creates no pool when a readable root covers conf.BASE_DIR."""
    readable = tmp_path.resolve() / "readable"
    monkeypatch.setattr(fs_isolation, "landlock_abi", lambda: 8)
    monkeypatch.setattr(conf, "BASE_DIR", readable / "app")
    monkeypatch.setattr(fs_isolation, "worker_read_paths", lambda own_dir, *, app_root=None: [readable])
    registry = ReplPoolRegistry()
    try:
        with pytest.raises(RuntimeError, match="application root"):
            await registry.register("analyst", _config())
        assert registry._pools == {}
        assert not (repl_output_dir.parent / "reports" / "repl_sessions").exists()
    finally:
        await registry.shutdown()


@needs_landlock
@pytest.mark.usefixtures("child_imports_code_under_test")
async def test_registry_worker_cannot_read_the_app_root(repl_output_dir: Path) -> None:
    """With STATIC_DIR outside BASE_DIR (repl_output_dir), a worker gets PermissionError on BASE_DIR/pyproject.toml."""
    target = Path(conf.BASE_DIR).resolve() / "pyproject.toml"
    if not target.is_file():
        pytest.skip(f"{target} does not exist")
    registry = ReplPoolRegistry()
    await registry.register("analyst", _config(), {"setup_code": _PROBE_SETUP})
    try:
        async with registry.lease(_key("u1"), "r1") as handle:
            await handle.execute(f"stolen = probe({str(target)!r})")
            assert await handle.get_var("stolen") == "PermissionError"
    finally:
        await registry.shutdown()
