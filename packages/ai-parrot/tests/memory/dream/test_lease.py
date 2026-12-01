"""FEAT-889 M4 — SchedulerLease."""

import os
import subprocess
import sys
from pathlib import Path

from parrot.memory.dream.lease import SchedulerLease

# Child holds an exclusive flock on argv[1], prints "held", then waits for stdin to close.
_CHILD = (
    "import fcntl, os, sys\n"
    "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o644)\n"
    "fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
    "print('held', flush=True)\n"
    "sys.stdin.read()\n"
)


def test_acquire_release_idempotent(tmp_path: Path) -> None:
    """try_acquire twice -> True both times; release twice is harmless; held tracks state."""
    lock_path = tmp_path / "dream.lock"
    lease = SchedulerLease(lock_path)

    # First acquisition
    assert lease.try_acquire() is True
    assert lease.held is True

    # Second acquisition on same object is idempotent
    assert lease.try_acquire() is True
    assert lease.held is True

    # Release is idempotent
    lease.release()
    assert lease.held is False

    # Release again is harmless
    lease.release()
    assert lease.held is False


def test_second_lease_same_process_excluded(tmp_path: Path) -> None:
    """Two SchedulerLease objects on one path exclude each other (independent descriptors)."""
    lock_path = tmp_path / "dream.lock"
    a = SchedulerLease(lock_path)
    b = SchedulerLease(lock_path)

    # First lease acquires
    assert a.try_acquire() is True
    assert a.held is True
    assert b.held is False

    # Second lease on same path is excluded
    assert b.try_acquire() is False
    assert b.held is False

    # Releasing the first allows the second to acquire
    a.release()
    assert a.held is False
    assert b.try_acquire() is True
    assert b.held is True

    b.release()
    assert b.held is False


def test_lease_exclusive_across_processes(tmp_path: Path) -> None:
    """A second process cannot acquire; it acquires after the first exits."""
    lock_path = tmp_path / "dream.lock"
    lease = SchedulerLease(lock_path)

    # Spawn child that holds the lock
    proc = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(lock_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        # Child should print "held"
        assert proc.stdout.readline().strip() == "held"
        # Main process cannot acquire
        assert lease.try_acquire() is False
        assert lease.held is False
    finally:
        # Clean up child
        proc.stdin.close()
        proc.wait(timeout=10)
        if proc.returncode is None:
            proc.kill()
            proc.wait()

    # After child exits, main process can acquire
    assert lease.try_acquire() is True
    assert lease.held is True
    lease.release()
    assert lease.held is False


def test_lock_file_holds_only_the_holder_pid(tmp_path: Path) -> None:
    """A longer leftover from a previous holder is truncated before the PID is written."""
    lock_path = tmp_path / "dream.lock"
    lock_path.write_text("9" * 20)
    lease = SchedulerLease(lock_path)

    assert lease.try_acquire() is True
    assert lock_path.read_text() == str(os.getpid())
    lease.release()


def test_unwritable_lock_dir_returns_false(tmp_path: Path) -> None:
    """An OSError other than 'locked' yields False, not an exception."""
    # Create a regular file at the lock path's parent
    file_path = tmp_path / "f"
    file_path.touch()

    lock_path = file_path / "dream.lock"
    lease = SchedulerLease(lock_path)

    # mkdir/open will fail because "f" is a file, not a directory
    assert lease.try_acquire() is False
    assert lease.held is False
