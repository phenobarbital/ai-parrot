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
import site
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
#: landlock_restrict_self() flag (linux/landlock.h, kernel 7.0): apply the new domain to every thread of the process.
_LANDLOCK_RESTRICT_SELF_TSYNC = 1 << 3
#: First Landlock ABI that accepts _LANDLOCK_RESTRICT_SELF_TSYNC.
_TSYNC_MIN_ABI = 8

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
#: Readable system roots, on top of the interpreter prefixes and declared source directories.
_SYSTEM_READ_ROOTS = ("/usr", "/lib", "/lib64", "/etc", "/dev/null", "/dev/urandom")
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


def _pth_directories() -> list[Path]:
    """Directories named by the path lines of this interpreter's site-directory ``.pth`` files (editable installs).

    Mirrors ``site.addpackage``: blank lines, ``#`` comments and ``import`` lines are skipped, and a relative line
    resolves against its site directory. Unreadable files or directories are skipped.

    Returns:
        Resolved, existing directories, de-duplicated, in site-directory then sorted file order.
    """
    site_dirs = list(getattr(site, "getsitepackages", list)())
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
                if not entry or entry.startswith(("#", "import ", "import\t")):
                    continue
                try:
                    candidate = (base / entry).resolve()  # an absolute entry replaces base
                except (OSError, RuntimeError):
                    continue
                if candidate.is_dir() and candidate not in found:
                    found.append(candidate)
    return found


#: Application-root directories a confined worker never reads, however they are declared.
_PRIVATE_DIRECTORIES = ("env", "settings", "agents", "plugins")


def _covers(root: Path, path: Path) -> bool:
    """True when ``root`` is ``path`` or one of its ancestors; both must already be resolved."""
    return root == path or root in path.parents


def _private_directories(app_root: Path) -> tuple[Path, ...]:
    """Resolved private directories of the application root; any may be a symlink leading outside it."""
    app = Path(app_root).resolve()
    return tuple((app / name).resolve() for name in _PRIVATE_DIRECTORIES)


def exposing_root(app_root: Path, roots: Sequence[Path]) -> Path | None:
    """Return the first root that is, or contains, ``app_root`` or one of its private directories, else ``None``.

    Landlock has no deny rules, so an application root beneath a readable root is readable whatever else is granted.

    Args:
        app_root: The application root (navconfig ``BASE_DIR``).
        roots: Read-only roots, normally :func:`worker_read_paths`.

    Returns:
        The covering root as given, or ``None``.
    """
    protected = (Path(app_root).resolve(), *_private_directories(app_root))
    for root in roots:
        resolved = Path(root).resolve()
        if any(_covers(resolved, path) for path in protected):
            return Path(root)
    return None


def _existing_directories(entries: Sequence[object]) -> list[Path]:
    """Resolve the ``str`` entries that name an existing directory, in order; ``""`` is the working directory."""
    found: list[Path] = []
    for entry in entries:
        if not isinstance(entry, str):
            continue
        try:
            path = Path(entry).resolve()
            if path.is_dir():
                found.append(path)
        except (OSError, RuntimeError):
            continue
    return found


def worker_read_paths(own_dir: Path, *, app_root: Path | None = None) -> list[Path]:
    """Read-only roots a worker needs, chosen by provenance (FEAT-1065, issue:c21bdf08449d).

    Candidates, in order: ``sys.prefix``, ``sys.base_prefix``, ``sys.exec_prefix``; ``sys.path`` directories equal to or
    beneath one of them; ``sys.path`` directories declared by a site-directory ``.pth`` file or named in ``PYTHONPATH``;
    /usr, /lib, /lib64, /etc, /dev/null, /dev/urandom. No other ``sys.path`` entry (the working directory, the
    application root, settings/, agents/, plugins/) is granted. A path equal to or an ancestor of own_dir is dropped,
    so no rule grants a sibling worker's directory. With ``app_root``, a declared directory equal to or an ancestor of
    it, or equal to or beneath its env/, settings/, agents/ or plugins/ directory, is dropped too.

    Args:
        own_dir: The worker's private directory.
        app_root: The application root (navconfig ``BASE_DIR``), or ``None``.

    Returns:
        Resolved, existing, de-duplicated paths, in candidate order.
    """
    own = Path(own_dir).resolve()
    prefixes: list[Path] = []
    for raw_prefix in (sys.prefix, sys.base_prefix, sys.exec_prefix):
        try:
            prefixes.append(Path(raw_prefix).resolve())
        except (OSError, RuntimeError):
            continue
    on_path = _existing_directories(sys.path)
    installed = [path for path in on_path if any(path == root or root in path.parents for root in prefixes)]

    # An empty PYTHONPATH part must not declare the working directory.
    python_path = [part for part in os.environ.get("PYTHONPATH", "").split(os.pathsep) if part]
    declared_set = set(_pth_directories()) | set(_existing_directories(python_path))
    declared = [path for path in on_path if path in declared_set]
    if app_root is not None:
        private = _private_directories(app_root)
        allowed: list[Path] = []
        for path in declared:
            covers = exposing_root(app_root, [path]) is not None
            if covers or any(_covers(root, path) for root in private):
                logger.debug("fs_isolation: not granting %s (it would expose the application root's files)", path)
                continue
            allowed.append(path)
        declared = allowed

    paths: list[Path] = []
    for raw in [*prefixes, *installed, *declared, *_SYSTEM_READ_ROOTS]:
        try:
            path = Path(raw).resolve()
        except (OSError, RuntimeError):
            continue
        if _covers(path, own):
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


def restrict_filesystem(own_dir: Path, readable: Sequence[Path], *, app_root: Path | None = None) -> None:
    """Restrict the CURRENT process: read and write own_dir, read and execute readable, nothing else.

    On Landlock ABI 8+, TSYNC applies the domain to every thread in the process. Below ABI 8, the call is refused while
    any other thread exists, including native threads; the Python-thread refusal still runs first. Call it on the
    thread that runs untrusted code, after everything that needs wider access has run.

    Args:
        own_dir: The worker's private directory; it gets every handled right.
        readable: Read-only roots, normally :func:`worker_read_paths`. A path that no longer exists is skipped.
        app_root: The application root (navconfig BASE_DIR); the call is refused when it lies beneath a readable
            root.

    Raises:
        FilesystemIsolationError: Another Python thread is alive, another native thread exists below Landlock ABI 8,
            Landlock is unavailable, a syscall fails, or the application root lies beneath a readable root.
    """
    if threading.active_count() > 1:
        others = sorted(thread.name for thread in threading.enumerate() if thread is not threading.current_thread())
        raise FilesystemIsolationError(f"other Python threads would stay unrestricted: {others}")
    abi = landlock_abi()
    if abi < 1:
        raise FilesystemIsolationError("Linux Landlock is unavailable on this host")
    tsync = abi >= _TSYNC_MIN_ABI
    if not tsync:
        foreign = _foreign_tasks()
        if foreign:
            listed = ", ".join(f"{tid}:{comm}" for tid, comm in foreign)
            raise FilesystemIsolationError(
                f"native threads would stay unrestricted (Landlock ABI {abi} has no TSYNC): {listed}"
            )
    own = Path(own_dir).resolve()
    roots = [Path(path).resolve() for path in readable]
    if any(_covers(root, own) for root in roots):
        raise FilesystemIsolationError("a readable root is or contains the worker's own directory")
    if app_root is not None:
        exposed = exposing_root(app_root, roots)
        if exposed is not None:
            # FEAT-1065 (issue:c21bdf08449d): Landlock cannot deny a path beneath a granted one.
            raise FilesystemIsolationError(
                f"the application root {Path(app_root).resolve()} (or a private directory of it) is readable through {exposed}"
            )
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
        _syscall(_SYS_LANDLOCK_RESTRICT_SELF, ruleset_fd, _LANDLOCK_RESTRICT_SELF_TSYNC if tsync else 0)
    except OSError as exc:
        raise FilesystemIsolationError(f"Landlock refused the worker ruleset: {exc}") from exc
    finally:
        os.close(ruleset_fd)
    logger.info("fs_isolation: Landlock ABI %d enforced (tsync=%s); %d readable roots", abi, tsync, len(roots))
