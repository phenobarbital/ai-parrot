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
