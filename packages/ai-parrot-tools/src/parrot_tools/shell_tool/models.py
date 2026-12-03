# parrot/tools/shell_tool.py
from __future__ import annotations
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Tuple, Union
import asyncio
import os
import pty
import signal
import time
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from pydantic import BaseModel, Field, field_validator
from parrot.security.command_sanitizer import (
    git_config_problem,
    sandbox_git_environment,
    secure_pager_environment,
)
from ..abstract import AbstractToolArgsSchema

if TYPE_CHECKING:
    pass


# ---------- Command spec & args schema ----------


def _expand_work_dir(value: Optional[str]) -> Optional[str]:
    """Expand a leading ``~`` in a working directory; leave anything else unchanged.

    The path is not resolved: a relative ``work_dir`` must reach ShellTool as
    written so that, under a sandbox, it is taken relative to the sandbox.

    Args:
        value: The requested working directory, or ``None``.

    Returns:
        The directory with a leading ``~`` / ``~user`` expanded.

    Raises:
        ValueError: If the home directory named by ``~`` cannot be determined.
    """
    if not value or not value.startswith("~"):
        return value
    try:
        return str(Path(value).expanduser())
    except RuntimeError as exc:
        raise ValueError(f"cannot expand home-relative work_dir {value!r}") from exc


class CommandObject(BaseModel):
    """
    Represents a shell command to be executed.
    """

    command: str = Field(..., description="The command string to execute, e.g. 'git status'")
    timeout: Optional[int] = Field(None, description="Timeout in seconds for this command")
    work_dir: Optional[str] = Field(None, description="Working directory for this command")
    env: Optional[Dict[str, str]] = Field(default=None, description="Extra environment variables")
    pty: Optional[bool] = Field(default=None, description="Force PTY for this command (overrides tool-level)")
    stdin: Optional[List[str]] = Field(default=None, description="Lines to feed to stdin/PTY (each line ends with \\n)")
    non_interactive: Optional[bool] = Field(default=None, description="If true, do not wait for interactive prompts")
    ignore_errors: Optional[bool] = Field(default=None, description="If true, do not stop pipeline on failure")

    @field_validator("work_dir")
    @classmethod
    def _expand_home(cls, v: Optional[str]) -> Optional[str]:
        return _expand_work_dir(v)


class PlanStep(BaseModel):
    """
    Represents a step in a shell command plan.
    """

    # type: run_command | exec_file | list_files | check_exists | read_file | eval
    type: str = Field(..., description="Action type")
    # Optional "uses" reference (e.g., 'prev.stdout', 'result[0].stdout')
    uses: Optional[str] = Field(None, description="Reference to previous output")
    # Optional templated text to inject previous outputs into command/args
    template: Optional[str] = Field(None, description="A Jinja-lite string to render with context")
    # Command / args depending on type
    command: Optional[Union[str, List[Union[str, CommandObject]]]] = None
    path: Optional[str] = None  # for check_exists/read_file
    max_bytes: Optional[int] = None  # for read_file
    encoding: Optional[str] = "utf-8"  # for read_file + write_file
    # Eval:
    eval_type: Optional[str] = Field(None, description="regex | jsonpath | jq")
    expr: Optional[str] = Field(None, description="Pattern or path for evaluation")
    group: Optional[Union[int, str]] = Field(None, description="Regex group to extract")
    as_json: bool = Field(False, description="Try loading uses/template as JSON for jsonpath/jq")
    # Per-step overrides:
    timeout: Optional[int] = None
    work_dir: Optional[str] = None
    env: Optional[Dict[str, str]] = None
    pty: Optional[bool] = None
    stdin: Optional[List[str]] = None
    non_interactive: Optional[bool] = None
    ignore_errors: Optional[bool] = None
    # File ops:
    content: Optional[str] = None  # for write_file
    append: Optional[bool] = False  # for write_file (append vs overwrite)
    make_dirs: Optional[bool] = True  # for write_file (create parent dirs)
    overwrite: Optional[bool] = True  # for write_file (ignored if append=True)
    # For copy/move:
    dest: Optional[str] = None  # destination path for copy/move

    recursive: Optional[bool] = False  # for delete_file (directories)
    missing_ok: Optional[bool] = True  # for delete_file (ignore if not exists)

    @field_validator("work_dir")
    @classmethod
    def _expand_home(cls, v: Optional[str]) -> Optional[str]:
        return _expand_work_dir(v)


class ShellToolArgs(AbstractToolArgsSchema):
    """
    Arguments for the ShellTool.
    """

    command: Union[str, List[Union[str, CommandObject]]] = Field(
        ..., description="Shell command(s) to execute. Accepts string, list of strings, or list of objects."
    )
    # NEW: tiny DAG plan mode:
    plan: Optional[List[PlanStep]] = Field(default=None, description="A list of steps (tiny DAG, sequential).")
    parallel: bool = Field(False, description="Execute multiple commands in parallel")
    ignore_errors: bool = Field(False, description="Continue when a command fails")
    timeout: Optional[int] = Field(None, description="Default timeout for each command (seconds)")
    work_dir: Optional[str] = Field(
        None,
        description=(
            "Base working directory for all commands. With a sandbox it defaults to the sandbox, "
            "must stay inside it, and a relative path is relative to it."
        ),
    )
    pty: bool = Field(False, description="Enable pseudoterminal (interactive TTY) mode")
    env: Optional[Dict[str, str]] = Field(
        default=None,
        description=(
            "Environment variables to add/override. With a sandbox only locale, terminal, color, CI "
            "and Python output flags are accepted (e.g. LANG, LC_ALL, TERM, NO_COLOR, CI), and their "
            "values may not contain '/' (TZ may name a zone such as Europe/Madrid)."
        ),
    )
    non_interactive: bool = Field(False, description="Run without user prompts (do not wait for input)")

    @field_validator("work_dir")
    @classmethod
    def _abs_or_none(cls, v):
        # Expand "~" but do not resolve: a relative work_dir must reach ShellTool
        # unchanged so that, under a sandbox, it is taken relative to the sandbox
        # (resolving here would anchor it to the process cwd instead).
        return _expand_work_dir(v)


@dataclass
class ActionResult:
    """Result of a shell action execution."""

    ok: bool
    exit_code: Optional[int]
    stdout: str
    stderr: str
    started_at: float
    ended_at: float
    duration: float
    cmd: str
    work_dir: str
    timed_out: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)
    type: str = "command"  # store the action type for plan steps


#: ``HOME`` of every command run under a ``sandbox_dir``. A non-root process
#: cannot create it, and the path check refuses it, so no configuration file
#: (``.profile``, ``.gitconfig``, ``.curlrc``, ``.wgetrc``) can be planted there.
SANDBOX_HOME = "/nonexistent"

#: Seconds each git command of the repository check may take before a command
#: that runs git is refused (``sandbox_dir`` only).
GIT_PREFLIGHT_TIMEOUT = 10

#: Most git repositories nested in a work tree that the repository check reads;
#: a work tree holding more is refused (``sandbox_dir`` only).
GIT_PREFLIGHT_MAX_REPOSITORIES = 32

#: Most directory entries the search for nested repositories reads; a larger
#: work tree is refused (``sandbox_dir`` only).
GIT_PREFLIGHT_MAX_ENTRIES = 200_000

# Under a sandbox_dir, one action at a time per sandbox root and event loop
# (TASK-5934): no other ShellTool action writes the sandbox between the checks
# right before a command and the command itself.
_SANDBOX_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


def _sandbox_lock(root: Path) -> asyncio.Lock:
    """Return the lock of a sandbox root on the running event loop."""
    locks = _SANDBOX_LOCKS.setdefault(asyncio.get_running_loop(), {})
    key = str(root)
    lock = locks.get(key)
    if lock is None:
        lock = locks[key] = asyncio.Lock()
    return lock


class _GitPreflightError(Exception):
    """A git command of the repository check could not run or timed out."""


def _repository_location_problem(output: bytes, root: Path) -> Optional[str]:
    """Tell whether ``git rev-parse --absolute-git-dir --show-toplevel`` names a path outside ``root``.

    Args:
        output: The command's stdout: the git directory and the work tree, one per line.
        root: The resolved sandbox root.

    Returns:
        The reason to refuse, or ``None``.
    """
    lines = output.decode("utf-8", "surrogateescape").splitlines()
    if len(lines) != 2:
        return "cannot read where the git repository lies"
    for line in lines:
        if not Path(line).resolve().is_relative_to(root):
            return f"git would use '{line}', outside the sandbox"
    return None


def _nested_repositories(top: Path) -> List[Path]:
    """List the git repositories nested in a work tree, the work tree itself excluded.

    Git runs child git processes inside a populated nested repository (a
    submodule, or any directory a gitlink names that holds a ``.git``), and
    they read that repository's own config: ``git status`` in the outer
    repository runs a nested ``filter.<driver>.clean``. Every directory that
    holds a ``.git`` entry (directory or file) is listed. ``.git``
    directories are not entered. A symbolic link to a directory is listed
    when it holds a ``.git`` and is never entered.

    Args:
        top: The work tree git uses.

    Returns:
        The nested repository directories.

    Raises:
        _GitPreflightError: When a directory cannot be read (git may still
            reach a repository below it), or the work tree holds more than
            ``GIT_PREFLIGHT_MAX_ENTRIES`` entries or more than
            ``GIT_PREFLIGHT_MAX_REPOSITORIES`` nested repositories.
    """

    def _unreadable(exc: OSError) -> None:
        raise _GitPreflightError(f"cannot search '{exc.filename}' for nested git repositories: {exc.strerror}")

    found: List[Path] = []
    entries = 0
    for dirpath, dirnames, filenames in os.walk(top, onerror=_unreadable):
        here = Path(dirpath)
        entries += len(dirnames) + len(filenames)
        if entries > GIT_PREFLIGHT_MAX_ENTRIES:
            raise _GitPreflightError(
                f"the work tree holds more than {GIT_PREFLIGHT_MAX_ENTRIES} entries to search for nested git repositories"
            )
        if here != top and (".git" in dirnames or ".git" in filenames):
            found.append(here)
        dirnames[:] = [name for name in dirnames if name != ".git"]
        # os.walk does not enter a symbolic link: check where it leads instead.
        found.extend(
            here / name for name in dirnames if (here / name).is_symlink() and os.path.lexists(here / name / ".git")
        )
        if len(found) > GIT_PREFLIGHT_MAX_REPOSITORIES:
            raise _GitPreflightError(
                f"the work tree holds more than {GIT_PREFLIGHT_MAX_REPOSITORIES} nested git repositories to check"
            )
    return found


class BaseAction:
    """Base class for shell and utility actions."""

    def __init__(
        self,
        *,
        type_name: str,
        cmd: str = "",
        work_dir: Optional[str] = None,
        timeout: Optional[int] = None,
        env: Optional[Dict[str, str]] = None,
        pty_mode: Optional[bool] = None,
        stdin_lines: Optional[List[str]] = None,
        non_interactive: Optional[bool] = None,
        ignore_errors: Optional[bool] = None,
        live_callback=None,  # callable(line: str, is_stderr: bool, cmd: str)
        sanitizer: Optional[Any] = None,  # CommandSanitizer (avoids circular import)
    ):
        self.type_name = type_name
        self.cmd = cmd
        self.work_dir = work_dir or os.getcwd()
        self.timeout = timeout
        self.env = env or {}
        self.pty_mode = bool(pty_mode)
        self.stdin_lines = stdin_lines or []
        self.non_interactive = bool(non_interactive)
        self.ignore_errors = bool(ignore_errors)
        self.live_callback = live_callback
        self._sanitizer = sanitizer  # Optional[CommandSanitizer]

    @property
    def sandboxed(self) -> bool:
        """Whether the action runs under a security policy that sets ``sandbox_dir``."""
        return self._sanitizer is not None and self._sanitizer.sandbox_root is not None

    def _check_path(self, target: Path) -> None:
        """Validate a filesystem path via the sanitizer if one is configured.

        Raises:
            PermissionError: If the sanitizer denies or flags the path.
        """
        if self._sanitizer is None:
            return
        result = self._sanitizer.validate_path(str(target))
        if not result.is_allowed:
            raise PermissionError(f"Path validation failed: {'; '.join(result.reasons)}")

    async def run(self) -> ActionResult:
        """Run the action; under a ``sandbox_dir``, one action at a time per sandbox."""
        if not self.sandboxed:
            return await self._run_impl()
        async with _sandbox_lock(self._sanitizer.sandbox_root):
            return await self._run_impl()

    def _command_env(self) -> Dict[str, str]:
        """Return the environment the action's process runs with.

        With a sanitizer, at every level, ``secure_pager_environment()``. Under a
        ``sandbox_dir``, also ``HOME`` is ``SANDBOX_HOME`` and git runs with
        ``sandbox_git_environment()``. Both come after the variables the caller supplied.
        """
        env = os.environ.copy()
        env.update(self.env)
        if self._sanitizer is not None:
            # Input written to the PTY must not make less run a command (!cmd, |cmd, v).
            env.update(secure_pager_environment())
        if self.sandboxed:
            env["HOME"] = SANDBOX_HOME
            # A command may write a repository's .git without naming it: git must
            # not run what that config says (hooks, fsmonitor, pagers, transports).
            env.update(sandbox_git_environment())
        return env

    async def _git_preflight_problem(self) -> Optional[str]:
        """Check the repository git would use, right before a command that runs git (``sandbox_dir`` only).

        With the command's own environment and working directory (and
        ``LC_ALL=C``): ``git rev-parse --absolute-git-dir --show-toplevel``
        must name a git directory and a work tree inside the sandbox, or say
        "not a git repository"; and ``git config --list --show-scope --includes
        -z`` must name no program git would run (``git_config_problem``). Both
        checks then run in every repository nested in the work tree
        (``_nested_repositories``), whose config git's child processes read.
        Any other failure, or a check over ``GIT_PREFLIGHT_TIMEOUT`` seconds,
        is a reason to refuse too.

        Returns:
            The reason to refuse the command, or ``None``.
        """
        env = self._command_env()
        env["LC_ALL"] = "C"
        try:
            problem, top = await self._repository_problem(self.work_dir, env)
            if problem or top is None:
                return problem
            for nested in await asyncio.to_thread(_nested_repositories, top):
                problem, _ = await self._repository_problem(str(nested), env)
                if problem:
                    return f"nested git repository '{nested.relative_to(top)}': {problem}"
        except _GitPreflightError as exc:
            return str(exc)
        return None

    async def _repository_problem(self, cwd: str, env: Dict[str, str]) -> Tuple[Optional[str], Optional[Path]]:
        """Check the repository git finds from ``cwd``: where it lies and what its config runs.

        Args:
            cwd: The directory git runs in.
            env: The environment of the command, with ``LC_ALL=C``.

        Returns:
            The reason to refuse (or ``None``) and the repository's work tree
            (``None`` outside a repository or with a reason).

        Raises:
            _GitPreflightError: When a git command cannot run or times out.
        """
        top: Optional[Path] = None
        code, out, err = await self._run_git_check(["rev-parse", "--absolute-git-dir", "--show-toplevel"], env, cwd)
        if code == 0:
            problem = _repository_location_problem(out, self._sanitizer.sandbox_root)
            if problem:
                return problem, None
            top = Path(out.decode("utf-8", "surrogateescape").splitlines()[1])
        elif b"not a git repository" not in err:
            return f"cannot check the git repository: {err.decode(errors='replace').strip()[:200]}", None
        code, out, err = await self._run_git_check(["config", "--list", "--show-scope", "--includes", "-z"], env, cwd)
        if code != 0:
            return f"cannot read the git config: {err.decode(errors='replace').strip()[:200]}", None
        problem = git_config_problem(out)
        return problem, None if problem else top

    async def _run_git_check(self, args: Sequence[str], env: Dict[str, str], cwd: str) -> Tuple[int, bytes, bytes]:
        """Run one git command of the repository check in ``cwd``; it never reads stdin.

        Raises:
            _GitPreflightError: When git cannot start or exceeds ``GIT_PREFLIGHT_TIMEOUT``.
        """
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
            )
        except OSError as exc:
            raise _GitPreflightError(f"cannot check the git repository: {exc}") from exc
        try:
            out, err = await asyncio.wait_for(proc.communicate(), GIT_PREFLIGHT_TIMEOUT)
        except asyncio.TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise _GitPreflightError(
                f"checking the git repository took more than {GIT_PREFLIGHT_TIMEOUT} seconds"
            ) from exc
        return proc.returncode if proc.returncode is not None else -1, out, err

    async def _run_impl(self) -> ActionResult:
        raise NotImplementedError

    async def _run_subprocess(self, argv: Sequence[str]) -> ActionResult:
        """
        Executes argv with optional PTY and returns ActionResult.
        """
        started = time.time()
        work_dir = self.work_dir
        stdout_buf: List[bytes] = []
        stderr_buf: List[bytes] = []
        timed_out = False

        env = self._command_env()

        if self.pty_mode:
            master_fd, slave_fd = pty.openpty()
            loop = asyncio.get_event_loop()
            proc = await asyncio.create_subprocess_exec(
                *argv, stdin=slave_fd, stdout=slave_fd, stderr=slave_fd, cwd=work_dir, env=env, preexec_fn=os.setsid
            )
            os.close(slave_fd)
            out_q: asyncio.Queue[bytes] = asyncio.Queue()

            def _reader():
                try:
                    data = os.read(master_fd, 4096)
                    if data:
                        out_q.put_nowait(data)
                except OSError:
                    pass

            loop.add_reader(master_fd, _reader)

            async def _drain():
                while True:
                    try:
                        chunk = await asyncio.wait_for(out_q.get(), timeout=0.05)
                        stdout_buf.append(chunk)
                        if self.live_callback:
                            try:
                                self.live_callback(chunk.decode(errors="ignore"), False, self.cmd)
                            except Exception:
                                pass
                    except asyncio.TimeoutError:
                        if proc.returncode is not None:
                            break

            async def _feed():
                for line in self.stdin_lines:
                    os.write(master_fd, (line if line.endswith("\n") else line + "\n").encode())
                    await asyncio.sleep(0.02)

            async def _timeout():
                nonlocal timed_out
                if self.timeout:
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=self.timeout)
                    except asyncio.TimeoutError:
                        timed_out = True
                        try:
                            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                        except ProcessLookupError:
                            pass

            tasks = [asyncio.create_task(_drain()), asyncio.create_task(_feed())]
            if self.timeout:
                tasks.append(asyncio.create_task(_timeout()))
            else:
                tasks.append(asyncio.create_task(proc.wait()))

            await asyncio.gather(*tasks, return_exceptions=True)
            loop.remove_reader(master_fd)
            try:
                os.close(master_fd)
            except OSError:
                pass

            exit_code = proc.returncode
            ended = time.time()
            return ActionResult(
                ok=(not timed_out) and (exit_code == 0 or self.ignore_errors),
                exit_code=exit_code,
                stdout=b"".join(stdout_buf).decode(errors="replace"),
                stderr="",
                started_at=started,
                ended_at=ended,
                duration=ended - started,
                cmd=" ".join(argv),
                work_dir=work_dir,
                timed_out=timed_out,
                metadata={"pty": True},
                type=self.type_name,
            )
        else:
            proc = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=work_dir,
                env=env,
                preexec_fn=os.setsid,
            )

            async def _pump(reader: asyncio.StreamReader, sink: List[bytes], is_err: bool):
                while True:
                    chunk = await reader.readline()
                    if not chunk:
                        break
                    sink.append(chunk)
                    if self.live_callback:
                        try:
                            self.live_callback(chunk.decode(errors="ignore"), is_err, self.cmd)
                        except Exception:
                            pass

            pumps = [
                asyncio.create_task(_pump(proc.stdout, stdout_buf, False)),
                asyncio.create_task(_pump(proc.stderr, stderr_buf, True)),
            ]

            async def _feed():
                if self.stdin_lines:
                    for line in self.stdin_lines:
                        proc.stdin.write((line if line.endswith("\n") else line + "\n").encode())
                        await proc.stdin.drain()
                        await asyncio.sleep(0.02)
                if proc.stdin:
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass

            feeder = asyncio.create_task(_feed())

            timed_out = False
            try:
                if self.timeout is None:
                    await proc.wait()
                else:
                    await asyncio.wait_for(proc.wait(), timeout=self.timeout)
            except asyncio.TimeoutError:
                timed_out = True
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            finally:
                await asyncio.gather(*pumps, feeder, return_exceptions=True)

            exit_code = proc.returncode
            ended = time.time()

            # Output truncation: apply byte limits from sanitizer policy if set
            raw_stdout = b"".join(stdout_buf)
            raw_stderr = b"".join(stderr_buf)
            truncated = False
            if self._sanitizer is not None:
                max_out = self._sanitizer.policy.max_output_bytes
                max_err = self._sanitizer.policy.max_stderr_bytes
                if len(raw_stdout) > max_out:
                    raw_stdout = raw_stdout[:max_out] + b"\n[OUTPUT TRUNCATED: exceeded limit]"
                    truncated = True
                if len(raw_stderr) > max_err:
                    raw_stderr = raw_stderr[:max_err] + b"\n[STDERR TRUNCATED: exceeded limit]"
                    truncated = True

            return ActionResult(
                ok=(not timed_out) and (exit_code == 0 or self.ignore_errors),
                exit_code=exit_code,
                stdout=raw_stdout.decode(errors="replace"),
                stderr=raw_stderr.decode(errors="replace"),
                started_at=started,
                ended_at=ended,
                duration=ended - started,
                cmd=" ".join(argv),
                work_dir=work_dir,
                timed_out=timed_out,
                metadata={"pty": False, "truncated": truncated},
                type=self.type_name,
            )
