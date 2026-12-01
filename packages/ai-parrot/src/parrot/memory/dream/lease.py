"""SchedulerLease — exactly one dream scheduler per agent across processes (FEAT-889 M4).

A non-blocking exclusive ``flock`` on ``<brain_root>/dream.lock``. The holder runs dream cycles;
other processes stay on standby and retry. The kernel releases the lock when the holder exits, so
no stale-lock heuristics are needed. Single-host and Linux-only by construction.
"""
from __future__ import annotations

import fcntl
import logging
import os
from pathlib import Path


class SchedulerLease:
    """Non-blocking exclusive flock on a lock file. Single-host only."""

    def __init__(self, lock_path: Path) -> None:
        self.logger = logging.getLogger(__name__)
        self.lock_path = Path(lock_path)
        self._fd: int | None = None

    def try_acquire(self) -> bool:
        """Take the lock if free. Idempotent for the holder. Never blocks."""
        if self._fd is not None:
            return True

        fd = None
        try:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o644)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # Another process holds the lock
            if fd is not None:
                os.close(fd)
            return False
        except OSError as exc:
            # Permission denied, ENOSPC, etc. — log and treat as "not held"
            if fd is not None:
                os.close(fd)
            self.logger.warning(
                "SchedulerLease: failed to acquire %s: %s", self.lock_path, exc
            )
            return False
        else:
            # Success: optionally write PID for informational purposes
            try:
                os.write(fd, str(os.getpid()).encode())
            except OSError:
                # Non-fatal: just informational
                pass
            self._fd = fd
            self.logger.info("SchedulerLease: acquired %s", self.lock_path)
            return True

    def release(self) -> None:
        """Release the lock (idempotent). Closing the descriptor is what frees it."""
        if self._fd is None:
            return
        fd, self._fd = self._fd, None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError as exc:
            self.logger.warning(
                "SchedulerLease: unlock of %s failed: %s", self.lock_path, exc
            )
        finally:
            os.close(fd)

    @property
    def held(self) -> bool:
        """True while this object holds the lock."""
        return self._fd is not None
