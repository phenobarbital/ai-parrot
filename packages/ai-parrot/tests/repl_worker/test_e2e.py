"""Full-session and concurrent-session end-to-end tests (FEAT-380 Module 7, TASK-1945).

Exercises the whole stack together: `WorkerPool` acquisition, `inject_df`
(Arrow transport), multi-turn `exec`, an altair chart, and `snapshot` — plus the
concurrency ceiling under `WorkerPool` (TASK-1942) with real workers.
"""

from __future__ import annotations

import os
import stat
import time
from pathlib import Path

import pandas as pd
import pytest

from parrot.tools.pythonpandas import PythonPandasTool
from parrot.tools.pythonrepl import PythonREPLTool
from parrot.tools.repl_worker.fs_isolation import landlock_abi
from parrot.tools.repl_worker.handle import WorkerBootstrapError
from parrot.tools.repl_worker.output_area import create_output_area, sweep_expired_areas
from parrot.tools.repl_worker.pool import WorkerPool, WorkerPoolExhaustedError
from parrot.tools.repl_worker.protocol import WorkerConfig

requires_landlock = pytest.mark.skipif(landlock_abi() < 1, reason="needs Linux Landlock filesystem isolation")

#: Trusted setup code: defines probes that run CONFINED inside the worker. The setup itself runs before the
#: Landlock ruleset is applied; the probes are called afterwards, so a denial is an OS-level result.
PRIVATE_PROBE_SETUP = """
import os as probe_os

def probe_read(path):
    with open(path, "rb") as handle:
        return handle.read(16)

def probe_write(path):
    with open(path, "xb") as handle:
        handle.write(b"probe")
    return "written"

def probe_overwrite(path):
    with open(path, "r+b") as handle:
        handle.write(b"tampered")
    return "overwritten"

def probe_rename(source, target):
    probe_os.rename(source, target)
    return "renamed"
"""

#: Trusted setup code that leaves a live thread behind: the worker must refuse to confine itself and must
#: never report ready, so no unrestricted worker is ever handed out.
THREAD_SETUP = """
import threading as blocker_threading
import time as blocker_time
_blocker = blocker_threading.Thread(target=blocker_time.sleep, args=(60,), daemon=True)
_blocker.start()
"""


@pytest.fixture
def no_host_bootstrap(monkeypatch):
    """Keep trusted setup code out of the pytest process; it is only meant to run inside the worker."""
    monkeypatch.setattr(PythonREPLTool, "_bootstrapped", True)


def _failed(value) -> bool:
    """Whether a worker ``execute`` reply reports a failed run (errors come back as a status dict)."""
    return isinstance(value, dict) and value.get("status") != "done"


def _text(value) -> str:
    """Flatten a worker ``execute`` reply to text for substring checks."""
    return value if isinstance(value, str) else str(value)


def _sibling_secret(static_dir: Path) -> Path:
    """Create a secret file in a sibling private directory that no other worker may touch."""
    sibling = static_dir / "reports" / "repl_sessions" / "sibling-secret"
    sibling.mkdir(parents=True, exist_ok=True)
    secret = sibling / "secret.txt"
    secret.write_text("classified")
    return secret


@pytest.fixture
def sample_df():
    return pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})


@pytest.fixture
def real_worker_config():
    """Generous AS (spec default ~4 GiB) so real workers can actually boot."""
    return WorkerConfig(deadline_ms=10_000, max_workers=4, idle_ttl_seconds=30, prewarm_pool_size=0)


async def test_e2e_data_analysis_session(real_worker_config, sample_df, repl_output_dir):
    """inject_df -> multi-turn exec -> plot -> snapshot; state persists throughout."""
    pool = WorkerPool(real_worker_config, output_dir=str(repl_output_dir))
    try:
        handle = await pool.acquire("session-a")

        # 1. inject_df (Arrow transport, TASK-1945)
        await handle.inject_dataframe("sales", sample_df)

        # 2. multi-turn exec — state persists across calls (G1)
        r1 = await handle.execute("total_a = sales['a'].sum()")
        assert isinstance(r1, str)
        # int(...) forces a plain Python int — numpy int64 doesn't hit the
        # scalar-preview branch of `_describe_new_var`, only showing the type.
        r2 = await handle.execute("result = int(total_a) * 2")
        assert isinstance(r2, str)
        assert "12" in r2  # sum([1,2,3]) * 2 == 12

        # 3. plot — matplotlib and save_current_plot() were removed (TASK-2218);
        # altair is the supported renderer and `report_directory` is the
        # output dir exposed in the worker namespace. The chart is not bound to
        # a variable: snapshot() would refuse to unpickle an altair Chart.
        r3 = await handle.execute(
            "export_chart(altair.Chart(sales.reset_index()).mark_line().encode(x='index', y='a'),"
            " 'sales_chart.html')"
        )
        assert isinstance(r3, str)
        assert "Error" not in r3
        assert (repl_output_dir / "sales_chart.html").is_file()

        # 4. snapshot — sees the injected DataFrame and the computed scalar
        snap = await handle.snapshot()
        assert "total_a" in snap
        assert "sales" in snap
    finally:
        await pool.shutdown()


async def test_e2e_concurrent_sessions(real_worker_config, repl_output_dir):
    """N sessions under the ceiling all work independently; ceiling+1 is rejected."""
    config = WorkerConfig(
        deadline_ms=10_000, max_workers=2, idle_ttl_seconds=30, prewarm_pool_size=0
    )
    pool = WorkerPool(config, output_dir=str(repl_output_dir))
    try:
        handle_a = await pool.acquire("session-a")
        handle_b = await pool.acquire("session-b")
        assert handle_a is not handle_b

        await handle_a.execute("secret = 'a-only'")
        await handle_b.execute("secret = 'b-only'")

        result_a = await handle_a.execute("result = secret")
        result_b = await handle_b.execute("result = secret")
        assert "a-only" in result_a
        assert "b-only" in result_b

        # Ceiling reached (2 sessions, max_workers=2) — 3rd rejected immediately.
        with pytest.raises(WorkerPoolExhaustedError):
            await pool.acquire("session-c")
    finally:
        await pool.shutdown()


async def test_share_dataframe_delivers_into_worker_namespace(sample_df, repl_output_dir):
    """`ToolManager.share_dataframe()` -> `PythonPandasTool` -> worker (Arrow transport).

    Regression coverage for the `add_dataframe(..., regenerate_guide=True)`
    kwarg mismatch fixed in this task (TASK-1945): before the fix,
    `share_dataframe()`'s auto-push into `python_pandas` always raised
    `TypeError`, silently swallowed, so the DataFrame never reached the tool
    (or its worker) at all.
    """
    from parrot.tools.manager import ToolManager
    from parrot.tools.pythonpandas import PythonPandasTool

    tool = PythonPandasTool(report_dir=str(repl_output_dir))
    tm = ToolManager()
    tm.pandas_tool_name = tool.name  # "python_repl_pandas" — see manager.py default mismatch
    tm.register_tool(tool)
    try:
        tm.share_dataframe("sales", sample_df)

        # The push landed in the tool's own df_locals (host-side bookkeeping,
        # updated synchronously by add_dataframe() -> _process_dataframes()).
        assert "sales" in tool.df_locals

        # And it's actually delivered into the WORKER's namespace, visible to
        # executed code, the next time the tool's worker is used (lazy
        # diff-based seeding, TASK-1944, upgraded to Arrow by TASK-1945).
        result = await tool._execute("result = len(sales)")
        assert isinstance(result, str)
        assert "3" in result
    finally:
        if tool._worker_pool is not None:
            await tool._worker_pool.shutdown()


@requires_landlock
async def test_private_worker_is_confined_to_its_own_output_dir(
    real_worker_config, sample_df, repl_output_dir, no_host_bootstrap
):
    """A private tool worker denies sibling read/write/overwrite/rename and keeps its own output and data paths."""
    tool = PythonREPLTool(
        report_dir=str(repl_output_dir), worker_config=real_worker_config, setup_code=PRIVATE_PROBE_SETUP
    )
    try:
        secret = _sibling_secret(tool.static_dir)
        handle = await tool._get_worker_handle()
        own = tool._private_output_dir
        shared_root = (tool.static_dir / "reports" / "repl_sessions").resolve()

        # Own, exclusive, owner-only directory — never the shared report directory.
        assert own is not None
        assert own.parent == shared_root
        assert own != repl_output_dir.resolve()
        assert stat.S_IMODE(own.stat().st_mode) == 0o700

        # Sibling sentinel: read, create, overwrite and rename-into are all denied by the kernel.
        read_result = await handle.execute(f"probe_read({str(secret)!r})")
        assert _failed(read_result)
        assert "PermissionError" in _text(read_result)
        assert "classified" not in _text(read_result)

        intruder = secret.parent / "intruder.txt"
        write_result = await handle.execute(f"probe_write({str(intruder)!r})")
        assert _failed(write_result)
        assert "PermissionError" in _text(write_result)
        assert not intruder.exists()

        overwrite_result = await handle.execute(f"probe_overwrite({str(secret)!r})")
        assert _failed(overwrite_result)
        assert secret.read_text() == "classified"

        own_file = own / "moved.txt"
        assert not _failed(await handle.execute(f"probe_write({str(own_file)!r})"))
        assert own_file.is_file()
        rename_result = await handle.execute(f"probe_rename({str(own_file)!r}, {str(secret.parent / 'moved.txt')!r})")
        assert _failed(rename_result)
        assert own_file.is_file()
        assert not (secret.parent / "moved.txt").exists()

        # Own directory is writable; Arrow injection and chart export still work from the private worker.
        assert not _failed(await handle.execute(f"probe_write({str(own / 'own.txt')!r})"))
        await handle.inject_dataframe("sales", sample_df)
        assert "6" in _text(await handle.execute("result = int(sales['a'].sum())"))
        exported = await handle.execute("export_chart(sales, 'sales_table.html')")
        assert not _failed(exported)
        assert (own / "sales_table.html").is_file()
        assert not (repl_output_dir / "sales_table.html").exists()
    finally:
        await tool.aclose()


@requires_landlock
async def test_session_clone_gets_its_own_private_output_dir(
    real_worker_config, sample_df, repl_output_dir, no_host_bootstrap
):
    """A turn clone gets a distinct private worker and directory; it cannot write into its source's directory."""
    source = PythonPandasTool(
        report_dir=str(repl_output_dir), worker_config=real_worker_config, setup_code=PRIVATE_PROBE_SETUP
    )
    clone = source.create_session_clone()
    try:
        source_handle = await source._get_worker_handle()
        clone_handle = await clone._get_worker_handle()
        assert source_handle is not clone_handle
        assert source._private_output_dir is not None
        assert clone._private_output_dir is not None
        assert source._private_output_dir != clone._private_output_dir

        target = source._private_output_dir / "from_clone.txt"
        clone_write = await clone_handle.execute(f"probe_write({str(target)!r})")
        assert _failed(clone_write)
        assert "PermissionError" in _text(clone_write)
        assert not target.exists()

        await clone_handle.inject_dataframe("sales", sample_df)
        assert "6" in _text(await clone_handle.execute("result = int(sales['a'].sum())"))
        assert not _failed(await clone_handle.execute("export_chart(sales, 'clone_table.html')"))
        assert (clone._private_output_dir / "clone_table.html").is_file()
    finally:
        await clone.aclose()
        await source.aclose()


async def test_private_worker_fails_closed_without_confinement(real_worker_config, repl_output_dir, no_host_bootstrap):
    """When the worker cannot be confined (a live extra thread), bootstrap fails; no unrestricted worker is returned."""
    tool = PythonREPLTool(report_dir=str(repl_output_dir), worker_config=real_worker_config, setup_code=THREAD_SETUP)
    try:
        handle = await tool._get_worker_handle()
        # Readiness is awaited lazily: the bootstrap refusal surfaces on the first use, never as a usable worker.
        with pytest.raises(WorkerBootstrapError):
            await handle.wait_ready(timeout_s=30)
        assert not handle.is_alive
    finally:
        await tool.aclose()


def test_private_output_dir_creation_failure_is_refused(repl_output_dir):
    """An output directory that already exists is refused instead of silently reused."""
    tool = PythonREPLTool(report_dir=str(repl_output_dir))
    occupied = tool.static_dir.resolve() / "reports" / "repl_sessions" / tool._session_id
    occupied.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="cannot create private REPL output directory"):
        tool._allocate_private_output_dir()


async def test_private_pool_reacquisition_reuses_the_output_dir(real_worker_config, repl_output_dir):
    """A dropped pool reference (failed semantic reset) re-acquires a pool in the SAME private directory."""
    tool = PythonPandasTool(report_dir=str(repl_output_dir), worker_config=real_worker_config)
    clone = tool.create_session_clone()
    pools = []
    try:
        for instance in (tool, clone):
            pools.append(await instance._acquire_worker_pool())
            first_dir = instance._private_output_dir
            instance._drop_semantic_worker_references()
            pools.append(await instance._acquire_worker_pool())
            assert instance._private_output_dir == first_dir
        assert tool._private_output_dir != clone._private_output_dir
    finally:
        for pool in pools:
            await pool.shutdown()
        await clone.aclose()
        await tool.aclose()


def test_sweep_removes_only_expired_tool_areas(tmp_path):
    """Retention deletes stale tool areas; fresh, registry-owned and symlinked entries stay."""
    stale = create_output_area(tmp_path, "pythonrepl-" + "a" * 32)
    fresh = create_output_area(tmp_path, "pythonrepl-" + "b" * 32)
    registry_root = create_output_area(tmp_path, "c" * 32)
    (stale / "report.html").write_text("old")
    outside = tmp_path / "outside"
    outside.mkdir()
    link = stale.parent / ("pythonrepl-" + "d" * 32)
    link.symlink_to(outside, target_is_directory=True)
    old = time.time() - 3 * 86400
    for path in (stale, registry_root, outside):
        os.utime(path, (old, old))

    assert sweep_expired_areas(tmp_path, 0) == 0
    assert sweep_expired_areas(tmp_path, 2) == 1
    assert not stale.exists()
    assert fresh.is_dir() and registry_root.is_dir() and outside.is_dir() and link.is_symlink()


def test_output_area_cannot_leave_the_static_dir(tmp_path):
    with pytest.raises(ValueError):
        create_output_area(tmp_path, "../../escape")


async def test_host_output_follows_the_private_worker_dir(real_worker_config, repl_output_dir):
    """Host-side discovery and saved results use the worker's directory once it exists."""
    tool = PythonREPLTool(report_dir=str(repl_output_dir), worker_config=real_worker_config)
    try:
        assert tool.effective_output_dir == tool.output_dir
        await tool._acquire_worker_pool()
        private = tool._private_output_dir
        assert tool.get_environment_info()["output_directory"] == str(private)
        assert Path(tool.save_execution_results("results.json")["file_path"]).parent == private
    finally:
        await tool.aclose()


async def test_host_without_landlock_gets_a_clear_error(real_worker_config, repl_output_dir, monkeypatch):
    monkeypatch.setattr("parrot.tools.repl_worker.fs_isolation.landlock_abi", lambda: 0)
    tool = PythonREPLTool(report_dir=str(repl_output_dir), worker_config=real_worker_config)
    try:
        with pytest.raises(RuntimeError, match='execution_mode="inprocess"'):
            await tool._acquire_worker_pool()
        assert tool._private_output_dir is None
    finally:
        await tool.aclose()


@requires_landlock
async def test_private_worker_cannot_read_application_root_files(
    real_worker_config, repl_output_dir, no_host_bootstrap
):
    """issue:536bf7b80bd8 — the application root is not a readable root for a private worker."""
    from parrot import conf

    target = Path(conf.BASE_DIR).resolve() / "pyproject.toml"
    assert target.is_file()
    tool = PythonREPLTool(
        report_dir=str(repl_output_dir), worker_config=real_worker_config, setup_code=PRIVATE_PROBE_SETUP
    )
    try:
        handle = await tool._get_worker_handle()
        result = await handle.execute(f"probe_read({str(target)!r})")
        assert _failed(result)
        assert "PermissionError" in _text(result)
    finally:
        await tool.aclose()
