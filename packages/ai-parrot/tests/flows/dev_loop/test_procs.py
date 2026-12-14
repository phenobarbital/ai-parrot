"""Tests for `parrot.flows.dev_loop.procs` — bounded, headless subprocess execution."""

from __future__ import annotations

import asyncio
import os
import signal
import sys
import time

import pytest

from parrot.flows.dev_loop.procs import SPAWN_FAILED_RC, TIMEOUT_RC, git_env, run_bounded

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process groups")


@pytest.mark.asyncio
async def test_run_bounded_returns_streams_and_rc() -> None:
    rc, out, err = await run_bounded(
        [sys.executable, "-c", "import sys; print('hi'); print('warn', file=sys.stderr); sys.exit(3)"],
        timeout_s=30,
    )
    assert rc == 3
    assert out.strip() == "hi"
    assert err.strip() == "warn"


@pytest.mark.asyncio
async def test_run_bounded_kills_the_child_tree_on_timeout() -> None:
    # The child spawns a grandchild and reports its pid, then both sleep. On expiry the
    # whole process group must be gone — a plain `proc.kill()` would leave the grandchild.
    script = (
        "import os, subprocess, sys, time\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "print(p.pid, flush=True)\n"
        "time.sleep(60)\n"
    )
    # We cannot read stdout before expiry through run_bounded (it returns "" on timeout),
    # so route the pid through a file instead.
    import tempfile

    with tempfile.NamedTemporaryFile("w+", delete=False) as fh:
        pid_file = fh.name
    script = script.replace("print(p.pid, flush=True)", f"open({pid_file!r}, 'w').write(str(p.pid))")

    t0 = time.monotonic()
    rc, out, err = await run_bounded([sys.executable, "-c", script], timeout_s=0.5)
    elapsed = time.monotonic() - t0

    assert rc == TIMEOUT_RC
    assert out == ""
    assert "timed out after 0.5s" in err
    assert elapsed < 10, "expiry must not wait for the child's own sleep"

    with open(pid_file) as fh:
        grandchild = int(fh.read().strip())
    os.unlink(pid_file)
    # Give the kernel a moment to reap, then the grandchild must be gone.
    for _ in range(50):
        try:
            os.kill(grandchild, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        os.kill(grandchild, signal.SIGKILL)
        pytest.fail("grandchild survived the bounded kill")


@pytest.mark.asyncio
async def test_run_bounded_reports_spawn_failure_instead_of_raising() -> None:
    rc, out, err = await run_bounded(["/definitely/not/a/binary"], timeout_s=5)
    assert rc == SPAWN_FAILED_RC
    assert out == ""
    assert "not/a/binary" in err


@pytest.mark.asyncio
async def test_run_bounded_child_cannot_read_our_stdin() -> None:
    # stdin is DEVNULL: a child that tries to read gets EOF immediately instead of
    # consuming the MCP server's JSON-RPC channel (or blocking on it).
    rc, out, _err = await run_bounded([sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"], timeout_s=10)
    assert rc == 0
    assert out.strip() == "''"


@pytest.mark.asyncio
async def test_run_bounded_explicit_stdin() -> None:
    """Explicit Unicode and CRLF bytes reach the child without normalization."""
    payload = "á = 1\r\n"
    rc, out, err = await run_bounded(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        input_text=payload,
        timeout_s=10,
    )
    assert (rc, out, err) == (0, payload, "")


@pytest.mark.asyncio
async def test_run_bounded_explicit_empty_stdin_is_a_pipe_not_devnull() -> None:
    # An explicit empty string still selects PIPE: the child sees an immediate EOF on
    # an anonymous pipe, distinct from the DEVNULL default. /proc/self/fd/0 names the
    # underlying endpoint on Linux; the module is already POSIX-gated.
    script = (
        "import os, sys\n"
        "target = os.readlink('/proc/self/fd/0')\n"
        "print(target)\n"
        "print(repr(sys.stdin.buffer.read()))\n"
    )
    rc, out, err = await run_bounded([sys.executable, "-c", script], input_text="", timeout_s=10)
    assert rc == 0
    assert err == ""
    target, eof = out.splitlines()
    # A private pipe endpoint (pipe:[...] on the default loop, socket:[...] under
    # uvloop) — anything but the DEVNULL default.
    assert target != "/dev/null"
    assert eof == "b''"
    # The omitted default remains DEVNULL.
    rc, out, err = await run_bounded([sys.executable, "-c", script], timeout_s=10)
    assert rc == 0
    assert err == ""
    target, eof = out.splitlines()
    assert target == "/dev/null"
    assert eof == "b''"


@pytest.mark.asyncio
async def test_run_bounded_large_stdin_round_trip() -> None:
    # A payload larger than the pipe capacity exercises backpressure: communicate()
    # must interleave writing our bytes with reading the child's echo, all inside
    # the same deadline.
    payload = "".join(f"line {i:06d} áéíóú\r\n" for i in range(20_000))
    assert len(payload.encode("utf-8")) > 65536  # well over any pipe buffer
    rc, out, err = await run_bounded(
        [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
        input_text=payload,
        timeout_s=30,
    )
    assert (rc, out, err) == (0, payload, "")


@pytest.mark.asyncio
async def test_run_bounded_stdin_timeout_kills_child_and_grandchild(tmp_path) -> None:
    # The child never reads stdin and never exits, so the pending pipe write cannot
    # complete; the deadline must still kill the child and its grandchild.
    child_pid_file = tmp_path / "child.pid"
    grandchild_pid_file = tmp_path / "grandchild.pid"
    script = (
        "import os, subprocess, sys, time\n"
        f"open({str(child_pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(grandchild_pid_file)!r}, 'w').write(str(p.pid))\n"
        "time.sleep(60)\n"
    )
    t0 = time.monotonic()
    rc, out, err = await run_bounded(
        [sys.executable, "-c", script],
        input_text="x" * 1_000_000,
        timeout_s=0.5,
    )
    elapsed = time.monotonic() - t0
    assert rc == TIMEOUT_RC
    assert out == ""
    assert "timed out after 0.5s" in err
    assert elapsed < 10, "a pending stdin write must not outlive the deadline"

    for pid_file in (child_pid_file, grandchild_pid_file):
        pid = int(pid_file.read_text().strip())
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                break
            await asyncio.sleep(0.05)
        else:
            os.kill(pid, signal.SIGKILL)
            pytest.fail(f"process {pid} survived the bounded kill with a pending pipe")


@pytest.mark.asyncio
async def test_run_bounded_stdin_cancellation_kills_child(tmp_path) -> None:
    # Cancelling the awaiting task while a stdin payload is pending must kill the
    # child before the CancelledError propagates.
    pid_file = tmp_path / "pid"
    script = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    task = asyncio.create_task(
        run_bounded([sys.executable, "-c", script], input_text="x" * 1_000_000, timeout_s=60)
    )
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text():
            break
        await asyncio.sleep(0.05)
    else:
        task.cancel()
        pytest.fail("child never reported its pid")
    child = int(pid_file.read_text())
    # The child must still be alive while the gate is closed: cancellation, not a
    # natural exit, is what reaps it.
    os.kill(child, 0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        os.kill(child, signal.SIGKILL)
        pytest.fail("child survived cancellation with a pending pipe")


@pytest.mark.asyncio
async def test_run_bounded_kills_child_on_cancellation(tmp_path) -> None:
    pid_file = tmp_path / "pid"
    script = f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    task = asyncio.create_task(run_bounded([sys.executable, "-c", script], timeout_s=60))
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text():
            break
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    child = int(pid_file.read_text())
    for _ in range(50):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        await asyncio.sleep(0.05)
    else:
        os.kill(child, signal.SIGKILL)
        pytest.fail("child survived cancellation")


def test_git_env_disables_every_interactive_surface() -> None:
    env = git_env({"PATH": "/usr/bin", "GIT_EDITOR": "vim"})
    assert env["PATH"] == "/usr/bin"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_EDITOR"] == "true"
    assert env["GIT_SEQUENCE_EDITOR"] == "true"
    assert env["GIT_PAGER"] == "cat"
    assert env["GIT_OPTIONAL_LOCKS"] == "0"


@pytest.mark.asyncio
async def test_git_env_reaches_the_child() -> None:
    rc, out, _err = await run_bounded(
        [sys.executable, "-c", "import os; print(os.environ['GIT_TERMINAL_PROMPT'], os.environ['GIT_EDITOR'])"],
        timeout_s=10,
        env=git_env(),
    )
    assert rc == 0
    assert out.split() == ["0", "true"]


@pytest.mark.asyncio
async def test_kill_tree_falls_back_to_plain_kill_off_posix(monkeypatch) -> None:
    from parrot.flows.dev_loop import procs

    class _Proc:
        returncode = None
        killed = False

        def kill(self) -> None:
            self.killed = True
            self.returncode = -9

        async def wait(self) -> int:
            return -9

    monkeypatch.setattr(procs, "_POSIX", False)
    proc = _Proc()
    await procs._kill_tree(proc)  # type: ignore[arg-type]
    assert proc.killed
