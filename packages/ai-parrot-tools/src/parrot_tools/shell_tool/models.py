# parrot/tools/shell_tool.py
from __future__ import annotations
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Sequence, Union
import asyncio
import os
import pty
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from pydantic import BaseModel, Field, field_validator
from parrot.security.command_sanitizer import sandbox_git_environment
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
        return await self._run_impl()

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

        env = os.environ.copy()
        env.update(self.env)
        if self.sandboxed:
            env["HOME"] = SANDBOX_HOME
            # A command may write a repository's .git without naming it: git must
            # not run what that config says (hooks, fsmonitor, pagers, transports).
            env.update(sandbox_git_environment())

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
