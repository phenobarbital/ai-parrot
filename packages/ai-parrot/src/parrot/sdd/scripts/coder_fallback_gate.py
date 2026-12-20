"""
Coder fallback gate: PreToolUse gate and PostToolUse engine mark for ``sdd-worker`` sessions.

While the launcher verified ``parrot-sdd-coder`` reachable (``PARROT_SDD_CODER_PREFLIGHT=reachable``), the sequential
fallback (editing code, closing tasks) is refused until the engine has answered in this session. The PostToolUse
``mark`` mode records the engine outcome; the PreToolUse ``gate`` mode consults it.

Both modes use the worktree root the launcher froze in ``PARROT_SDD_SANDBOX_ROOTS`` (FEAT-1064), so changing directory
or nesting a repository under ``sdd/`` cannot move it. The gate lifts only for a mark that names this session and an
engine tool, read without following symlinks.

While the gate is active, a Monitor command is judged by the same Bash allowlist and the Agent tool is refused: both
would otherwise start work that the gate never sees (issue:0ec48d1391e6).

"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shlex
import stat
import subprocess
import sys
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from parrot.sdd.scripts.coder_preflight import PREFLIGHT_ENV

logger = logging.getLogger(__name__)

MARK_DIR = Path(".sdd-coder") / "fallback-gate"
ENGINE_TOOLS = (
    "mcp__parrot-sdd-coder__coder_begin_execution",
    "mcp__parrot-sdd-coder__coder_plan",
)
FALLBACK_ERROR_CODES = frozenset({"roster_empty"})
EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")
#: Tools whose ``command`` the pre-engine Bash allowlist judges: Monitor runs a shell command too.
SHELL_TOOLS = ("Bash", "Monitor")
#: Tools refused outright until the engine answers: a subagent's own tool calls never reach this gate.
SUBAGENT_TOOLS = ("Agent",)
#: Raw-text backstop of the pre-engine Bash allowlist: refused anywhere in a command once quotes and backslashes are
#: removed (FEAT-1064). Covers the fallback-only commands and the gate's own mark directory.
RAW_DENY_PATTERNS: tuple[str, ...] = (
    "sdd task close",
    "close_task.sh",
    "sdd lint apply",
    "parrot.sdd.cli",
    ".sdd-coder",
    "fallback-gate",
)
#: Programs Bash may run with any arguments before the engine answers; they write only through redirections.
PRE_ENGINE_PROGRAMS: frozenset[str] = frozenset(
    "printenv sleep echo printf true false test [ pwd basename dirname realpath readlink which wc cat head tail ls "
    "stat cut tr diff cmp grep jq date".split()
)
#: Read-only git subcommands; ``branch --show-current`` and ``worktree list [--porcelain]`` are allowed separately.
#: ``grep`` is not one of them: ``git grep -O<cmd>`` runs a command, even inside a short-option cluster.
PRE_ENGINE_GIT: tuple[str, ...] = (
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "ls-files",
    "ls-tree",
    "blame",
    "describe",
    "merge-base",
    "rev-list",
    "show-ref",
    "for-each-ref",
    "cat-file",
)
#: The three words after ``parrot`` that Bash may run before the engine answers.
PRE_ENGINE_PARROT: tuple[tuple[str, str, str], ...] = (
    ("sdd", "coder", "preflight"),
    ("sdd", "worktree", "root"),
    ("sdd", "lint", "check"),
)
#: The exact flags each pre-engine parrot command accepts (argparse would also take an abbreviation like ``--work``).
#: A ``--worktree`` value must name the worktree root: preflight starts the MCP server of that checkout's
#: ``.mcp.json``, and lint check runs git there.
PRE_ENGINE_PARROT_FLAGS: dict[tuple[str, str, str], frozenset[str]] = {
    ("sdd", "coder", "preflight"): frozenset({"--json", "--timeout", "--worktree"}),
    ("sdd", "worktree", "root"): frozenset({"--root"}),
    ("sdd", "lint", "check"): frozenset({"--worktree", "--base", "--path", "--deadline-s"}),
}
_PARROT_SWITCHES = frozenset({"--json"})
_PARROT_ROOT_FLAGS = frozenset({"--worktree"})
#: git options that write a file or start another program (``--help`` opens the manual viewer, ``--ext-diff`` and
#: ``--textconv`` run configured commands); a GNU abbreviation of any of them is refused too.
_GIT_REFUSED_OPTIONS = ("--output", "--open-files-in-pager", "--help", "--ext-diff", "--textconv")
#: The worker prompt's execution-id command: the only ``python -c`` allowed before the engine answers.
UUID_ONE_LINERS: tuple[str, ...] = (
    "import uuid; print(uuid.uuid4())",
    "import uuid;print(uuid.uuid4())",
)
ALLOWED_SUMMARY = (
    "Until coder_begin_execution succeeds, Bash and Monitor may run only read-only commands (printenv, sleep, echo, "
    "cat, ls, grep, jq, read-only git, `parrot sdd coder preflight`, `parrot sdd worktree root`, "
    "`parrot sdd lint check`, the execution-id one-liner), may write only to /dev/null or into sdd/, and may use no "
    "substitution, heredoc, comment, unquoted glob or tilde, variable assignment or multi-line command. git, parrot "
    "and python run only from the worktree root, in a command without cd. File tools may not write git metadata or "
    "git configuration, and the Agent tool waits for the engine too."
)
_OPAQUE_CONSTRUCTS: tuple[str, ...] = ("\n", "\r", "`", "$(", "<(", ">(", "<<")
_SEPARATORS = frozenset({";", "&&", "||", "|"})
_REDIRECTS = frozenset({">", ">>", ">|", "&>", "&>>", "<", ">&", "<&"})
_OPERATOR_CHARS = frozenset("();<>|&")
_DEV_SINKS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
_UNSAFE_TARGET_CHARS = frozenset("$~*?[]{}")
#: Unquoted, these let a file name planted under sdd/ become an argument (``find . -delet?``, ``rg --pr*``).
_GLOB_CHARS = frozenset("*?[")
#: Characters _scan_quotes replaces by ``_`` when quoted or escaped, so the shape shows only live syntax (``~`` for
#: tilde expansion: ``git -C ~+/..`` resolves to the root as text but to its parent in bash).
_MASKED_CHARS = _OPERATOR_CHARS | _GLOB_CHARS | frozenset("~")
#: A file-descriptor number as bash reads it: ASCII digits only (``"²".isdigit()`` is true in Python).
_FD_RE = re.compile(r"[0-9]+")
#: ``test`` operators that look a variable up by name: ``test -v 'a[x]'`` evaluates the subscript arithmetically.
_VARIABLE_TESTS = frozenset({"-v", "-R"})
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SimpleCommand = tuple[list[str], list[tuple[str, str]]]
REASON = (
    "parrot-sdd-coder was verified reachable when this worker was launched (PARROT_SDD_CODER_PREFLIGHT=reachable) "
    "and no coder_begin_execution has succeeded in this session yet, so the sequential fallback is not allowed. "
    "MCP servers connect asynchronously: wait for the mcp__parrot-sdd-coder__ tools (one `sleep 15` Bash call, "
    "then check again, at most 2 minutes), then call coder_begin_execution. If they never arrive, STOP and report. "
)
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"
_PROJECT_DIR_ENV = "CLAUDE_PROJECT_DIR"
_MARK_STATES = ("engine", "engine_fallback")


def worktree_root(cwd: str | Path) -> Path:
    """Return the git top-level of ``cwd`` (5 s timeout), or ``cwd`` itself when git cannot answer."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        top = proc.stdout.strip()
        if proc.returncode == 0 and top:
            return Path(top)
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(cwd)


def project_root(payload: Mapping[str, Any], environ: Mapping[str, str]) -> Path:
    """Return the canonical worktree root the gate and the mark use.

    Order (FEAT-1064): the first part of the launcher's frozen ``PARROT_SDD_SANDBOX_ROOTS`` (exactly three non-empty
    ``os.pathsep`` parts, used whatever the payload ``cwd``), then ``CLAUDE_PROJECT_DIR`` when it names a directory,
    then the git top-level of the payload ``cwd``. The session can write ``sdd/`` and change directory, so a root
    derived from ``cwd`` alone can be steered.

    Args:
        payload: The hook payload; ``cwd`` is read only by the last fallback.
        environ: The hook process environment.

    Returns:
        The root as an absolute, symlink-free path.
    """
    raw = environ.get(ROOTS_ENV, "")
    parts = raw.split(os.pathsep) if raw else []
    if len(parts) == 3 and all(parts):
        return Path(os.path.realpath(parts[0]))
    project_dir = environ.get(_PROJECT_DIR_ENV, "")
    if project_dir and Path(project_dir).is_dir():
        return Path(os.path.realpath(project_dir))
    return Path(os.path.realpath(worktree_root(payload.get("cwd") or os.getcwd())))


def mark_path(root: Path, session_id: str) -> Path:
    """Return the mark file of ``session_id`` under ``root``; ``ValueError`` for an unsafe session id."""
    if not isinstance(session_id, str) or not _SESSION_RE.match(session_id):
        raise ValueError(f"invalid session id: {session_id!r}")
    return root / MARK_DIR / f"{session_id}.json"


def _envelope(tool_response: Any) -> dict[str, Any] | None:
    """Parse an MCP result into the ``{"status", "data", "error"}`` envelope, or ``None``."""
    value = tool_response
    if isinstance(value, dict) and "content" in value:
        value = value["content"]
    if isinstance(value, list):
        text = None
        for item in value:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                break
        value = text
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value if isinstance(value, dict) else None


def engine_outcome(tool_name: str, tool_response: Any) -> tuple[str, str] | None:
    """Classify an engine tool result as ``("engine" | "engine_fallback", reason)`` or ``None``."""
    if tool_name not in ENGINE_TOOLS:
        return None
    env = _envelope(tool_response)
    if env is None:
        return None
    is_begin = tool_name.endswith("coder_begin_execution")
    if env.get("status") == "ok":
        data = env.get("data")
        if is_begin and isinstance(data, dict) and data.get("fallback_required"):
            return "engine_fallback", str(data.get("fallback_reason") or "fallback_required")
        return "engine", ""
    error = env.get("error")
    if not is_begin and isinstance(error, dict) and error.get("code") in FALLBACK_ERROR_CODES:
        return "engine_fallback", str(error["code"])
    return None


def _read_mark(path: Path) -> dict[str, Any] | None:
    """Read a mark without following symlinks; ``None`` for a symlink, a non-regular file or unreadable content.

    Also ``None`` when a directory on the mark's path is a symlink (``path.parent`` is not symlink-free): a file
    written under ``sdd/`` must never count as the mark (FEAT-1064).
    """
    if os.path.realpath(path.parent) != str(path.parent):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return None
            data = json.loads(fh.read())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _valid_mark(mark: Mapping[str, Any], session_id: str) -> bool:
    """Whether ``mark`` is one record_mark wrote for ``session_id`` (FEAT-1064).

    Args:
        mark: The parsed mark file.
        session_id: The session the hook is serving.

    Returns:
        True only for schema 1, this session, an engine state and an engine tool.
    """
    return (
        mark.get("schema") == 1
        and mark.get("session_id") == session_id
        and mark.get("state") in _MARK_STATES
        and mark.get("tool") in ENGINE_TOOLS
    )


def record_mark(payload: dict[str, Any], *, environ: Mapping[str, str] | None = None) -> Path | None:
    """PostToolUse: persist the engine outcome for this session atomically; ``None`` when nothing to record.

    Args:
        payload: The PostToolUse hook payload.
        environ: The hook environment (root resolution and the recorded preflight); ``None`` means ``os.environ``.

    Returns:
        The mark path, or ``None`` when the tool result is not an engine outcome.

    Raises:
        ValueError: The session id is unsafe, or a directory on the mark path is a symlink.
    """
    env = os.environ if environ is None else environ
    outcome = engine_outcome(str(payload.get("tool_name") or ""), payload.get("tool_response"))
    if outcome is None:
        return None
    state, reason = outcome
    root = project_root(payload, env)
    session_id = str(payload.get("session_id") or "")
    path = mark_path(root, session_id)
    if os.path.realpath(path.parent) != str(path.parent):
        raise ValueError("symlinked mark directory")
    if state == "engine":
        existing = _read_mark(path)
        if existing is not None and _valid_mark(existing, session_id):
            return path
    record = {
        "schema": 1,
        "session_id": payload["session_id"],
        "state": state,
        "reason": reason,
        "tool": payload.get("tool_name"),
        "preflight": env.get(PREFLIGHT_ENV, ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".mark-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def _deny(reason: str = REASON) -> dict[str, Any]:
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _fail_closed(exc: BaseException) -> dict[str, Any]:
    return _deny(f"coder fallback gate could not verify the engine state ({type(exc).__name__}: {exc})")


def _scan_quotes(command: str) -> tuple[str, str | None]:
    """Walk ``command`` once, tracking bash quoting; return a masked copy and a short reason or ``None``.

    The mask replaces every character of ``();<>|&`` or ``*?[`` that is quoted or escaped by ``_``, and leaves every
    other character unchanged. The reason is ``None`` unless an unquoted ``$`` is followed by a quote, or by a letter,
    digit, ``_``, ``{``, ``[``, ``@``, ``*``, ``#``, ``?``, ``$``, ``!`` or ``-`` (an expansion), or an unquoted ``{`` (brace
    expansion). ``$`` inside single quotes and ``grep 'x$' f`` / ``grep "x$" f`` stay allowed.
    """
    masked: list[str] = []
    i = 0
    in_single = False
    in_double = False
    expansion_followers = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_[{@*#?$!-"
    while i < len(command):
        c = command[i]
        if in_single:
            # Everything literal up to the next quote; quoted operators are masked.
            if c == "'":
                in_single = False
                masked.append(c)
            else:
                masked.append("_" if c in _MASKED_CHARS else c)
        elif in_double:
            if c == '"':
                in_double = False
                masked.append(c)
            elif c == "\\" and i + 1 < len(command):
                # In double quotes, backslash escapes the next character.
                masked.append("_")
                masked.append("_")
                i += 1
            elif c == "$" and i + 1 < len(command) and command[i + 1] in expansion_followers:
                return "".join(masked) + command[i:], f"expansion ${command[i + 1]}"
            else:
                # A '$' not starting an expansion (e.g. "x$", "a$|b") is literal.
                masked.append("_" if c in _MASKED_CHARS else c)
        else:
            if c == "'":
                in_single = True
                masked.append(c)
            elif c == '"':
                in_double = True
                masked.append(c)
            elif c == "\\" and i + 1 < len(command):
                # An unquoted backslash escapes the next character.
                masked.append("_")
                masked.append("_")
                i += 1
            elif c == "$":
                if i + 1 < len(command) and command[i + 1] in "'\"":
                    return "".join(masked) + command[i:], f"unquoted ${command[i + 1]!r} quoting"
                if i + 1 < len(command) and command[i + 1] in expansion_followers:
                    return "".join(masked) + command[i:], f"expansion ${command[i + 1]}"
                # A '$' followed by space or end (or anything else) is literal.
                masked.append(c)
            elif c == "{":
                return "".join(masked) + command[i:], "brace expansion {"
            else:
                # Unquoted operators stay unchanged; every other character too.
                masked.append(c)
        i += 1
    return "".join(masked), None


def _tokens(command: str) -> list[str]:
    """Split ``command`` into words and operator tokens, quotes removed; ``ValueError`` on unbalanced quotes."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _simple_commands(tokens: Sequence[str], shape: Sequence[str]) -> tuple[list[_SimpleCommand], str | None]:
    """Group tokens into ``(argv, redirections)`` per simple command; the second item names a refused operator."""
    commands: list[_SimpleCommand] = [([], [])]
    index = 0
    while index < len(tokens):
        token = tokens[index]
        shape_token = shape[index]
        next_shape = shape[index + 1] if index + 1 < len(shape) else ""
        if shape_token in _SEPARATORS:
            commands.append(([], []))
        elif _FD_RE.fullmatch(token) and next_shape in _REDIRECTS:
            pass  # a file-descriptor number: shlex cannot tell "2>" from "2 >"
        elif shape_token in _REDIRECTS:
            target = tokens[index + 1] if index + 1 < len(tokens) else ""
            if not target or (next_shape and set(next_shape) <= _OPERATOR_CHARS):
                return [], f"redirection {token!r} without a target"
            commands[-1][1].append((token, target))
            index += 1
        elif shape_token and set(shape_token) <= _OPERATOR_CHARS:
            return [], f"shell operator {token!r}"
        else:
            commands[-1][0].append(token)
        index += 1
    return [command for command in commands if command[0] or command[1]], None


def _long_prefix(arg: str, option: str) -> bool:
    """Whether ``arg`` is ``option`` or a GNU abbreviation of it (``--out=f`` for ``--output``)."""
    name = arg.split("=", 1)[0]
    return len(name) > 2 and name.startswith("--") and option.startswith(name)


def _short_has(arg: str, letter: str) -> bool:
    """Whether ``arg`` is a cluster of short options that contains ``letter``."""
    return arg.startswith("-") and not arg.startswith("--") and letter in arg[1:]


def _outside_root(name: str, where: Path, *, root: Path, has_cd: bool) -> str | None:
    """Why ``name`` may not start in ``where`` before the engine answers, or ``None`` (FEAT-1064).

    git, parrot and python pick up configuration and code from the directory they start in (a nested repository's
    ``core.fsmonitor``, a ``uuid.py`` next to ``python -c``), and ``sdd/`` is writable while the gate is active. So they
    run only from the worktree root itself, in a command without ``cd``.

    Args:
        name: The program, for the reason.
        where: The directory the program starts in: the payload cwd, or git's ``-C`` target.
        root: The canonical worktree root.
        has_cd: Whether the command changes directory.

    Returns:
        A short reason, or ``None``.
    """
    if has_cd:
        return f"{name} in a command with cd (it runs only from the worktree root)"
    if Path(os.path.realpath(where)) != Path(os.path.realpath(root)):
        return f"{name} outside the worktree root"
    return None


def _git_violation(args: Sequence[str], *, root: Path, cwd: Path, has_cd: bool) -> str | None:
    """Why a ``git`` call may not run before the engine answers, or ``None``.

    Args:
        args: The arguments after ``git``.
        root: The canonical worktree root.
        cwd: The directory the command starts in; ``-C`` moves git from there.
        has_cd: Whether the command changes directory.

    Returns:
        A short reason, or ``None``.
    """
    rest = list(args)
    where = cwd
    while rest and rest[0].startswith("-"):
        if rest[0] == "--no-pager":
            rest = rest[1:]
        elif rest[0] == "-C" and len(rest) > 1:
            where = where / rest[1]
            rest = rest[2:]
        else:
            return f"git option {rest[0]}"
    if not rest:
        return "git without a subcommand"
    sub, sub_args = rest[0], rest[1:]
    for arg in sub_args:
        if _short_has(arg, "O") or any(_long_prefix(arg, option) for option in _GIT_REFUSED_OPTIONS):
            return f"git {sub} {arg}"
    read_only = (
        sub in PRE_ENGINE_GIT
        or (sub == "branch" and sub_args == ["--show-current"])
        or (sub == "worktree" and sub_args in (["list"], ["list", "--porcelain"]))
    )
    if not read_only:
        return f"git {sub}"
    return _outside_root("git", where, root=root, has_cd=has_cd)


def _parrot_violation(args: Sequence[str], *, root: Path, cwd: Path, has_cd: bool) -> str | None:
    """Why a ``parrot`` call may not run before the engine answers, or ``None`` (FEAT-1064 0.2).

    Only a ``PRE_ENGINE_PARROT`` command with its exact ``PRE_ENGINE_PARROT_FLAGS``; a ``--worktree`` value must
    resolve to the root, and the command starts in the root in a command without ``cd``.

    Args:
        args: The arguments after ``parrot``.
        root: The canonical worktree root.
        cwd: The directory the command starts in.
        has_cd: Whether the command changes directory.

    Returns:
        A short reason, or ``None``.
    """
    head = tuple(args[:3])
    if head not in PRE_ENGINE_PARROT:
        return "parrot " + " ".join(args[:3])
    command = "parrot " + " ".join(head)
    allowed = PRE_ENGINE_PARROT_FLAGS[head]
    rest = list(args[3:])
    while rest:
        word = rest.pop(0)
        flag, equals, value = word.partition("=")
        if flag not in allowed:
            return f"{command} {word}"
        if flag in _PARROT_SWITCHES:
            if equals:
                return f"{command} {word}"
            continue
        if not equals:
            if not rest:
                return f"{command} {flag} without a value"
            value = rest.pop(0)
        if not value or value.startswith("-"):
            return f"{command} {flag} {value!r}"
        if flag in _PARROT_ROOT_FLAGS and Path(os.path.realpath(cwd / value)) != Path(os.path.realpath(root)):
            return f"{command} {flag} outside the worktree root"
    return _outside_root("parrot", cwd, root=root, has_cd=has_cd)


def _program_violation(argv: Sequence[str], *, root: Path, cwd: Path, has_cd: bool) -> str | None:
    """Why one simple command's program and arguments may not run before the engine answers, or ``None``.

    Args:
        argv: The simple command's words, quotes removed.
        root: The canonical worktree root.
        cwd: The directory the command starts in.
        has_cd: Whether the whole command changes directory.

    Returns:
        A short reason, or ``None``.
    """
    if not argv:
        return None
    name, args = argv[0], list(argv[1:])
    if _ASSIGNMENT_RE.match(name):
        return f"variable assignment {name.split('=', 1)[0]}="
    if name == "cd":
        return None if len(args) <= 1 else "cd with more than one argument"
    if name == "git":
        return _git_violation(args, root=root, cwd=cwd, has_cd=has_cd)
    if name == "parrot":
        return _parrot_violation(args, root=root, cwd=cwd, has_cd=has_cd)
    if name == "python" or name == "python3":
        if not args or args[0] != "-c":
            return f"{name} ..."
        code = args[1] if len(args) > 1 else ""
        if code not in UUID_ONE_LINERS:
            return f"{name} -c ..."
        return _outside_root(name, cwd, root=root, has_cd=has_cd)
    if name == "printf" and args and args[0].startswith("-") and args[0] != "--":
        # printf -v NAME (or -vNAME) assigns a variable, and NAME may carry an arithmetic subscript.
        return f"printf {args[0]} (printf may not assign a variable)"
    if name in ("test", "["):
        hit = next((a for a in args if a in _VARIABLE_TESTS), None)
        if hit is not None:
            return f"{name} {hit} (a variable test evaluates subscripts arithmetically)"
    if name == "date":
        hit = next(
            (a for a in args if (_short_has(a, "s") and not a.startswith("-I")) or _long_prefix(a, "--set")),
            None,
        )
        return None if hit is None else f"date {hit}"
    if name == "sort":
        write_options = ("--output", "--compress-program", "--temporary-directory")
        hit = next(
            (
                a
                for a in args
                if _short_has(a, "o") or _short_has(a, "T") or any(_long_prefix(a, o) for o in write_options)
            ),
            None,
        )
        return None if hit is None else f"sort {hit}"
    if name == "diff":
        hit = next((a for a in args if _short_has(a, "l") or _long_prefix(a, "--paginate")), None)
        if hit is not None:
            return f"diff {hit} (--paginate runs pr)"
    if name in PRE_ENGINE_PROGRAMS:
        return None
    return f"{name!r} is not allowed before the engine answers"


def _redirect_violation(operator: str, target: str, *, root: Path, cwd: Path, has_cd: bool) -> str | None:
    """Why one redirection may not run before the engine answers, or ``None`` (a read, a sink, or into sdd/)."""
    if operator == "<":
        return None
    if operator in (">&", "<&") and (_FD_RE.fullmatch(target) or target == "-"):
        return None
    if target in _DEV_SINKS:
        return None
    if set(target) & _UNSAFE_TARGET_CHARS:
        return f"redirection {operator} {target} (not a plain path)"
    if has_cd:
        return f"redirection {operator} {target} after cd"
    resolved = Path(os.path.realpath(cwd / target))
    sdd_dir = Path(os.path.realpath(root / "sdd"))
    if sdd_dir in resolved.parents:
        return None
    return f"redirection {operator} {target} writes outside sdd/"


def bash_violation(command: str, *, root: Path, cwd: Path) -> str | None:
    """Return why the command may not run before the engine answered, or None when it may (FEAT-1064).

    Rules, the first hit denies: the raw-text backstop (``RAW_DENY_PATTERNS``), opaque constructs (substitutions,
    heredocs, newlines), comments, unquoted globs and shell operators, then per simple command the program allowlist
    (git, parrot and python only from the root, never after ``cd``) and the redirection targets.

    Args:
        command: The Bash or Monitor command string.
        root: The canonical worktree root (``project_root``).
        cwd: The directory the command runs in (the payload ``cwd``).

    Returns:
        A short reason naming the offending construct, or ``None``.

    Raises:
        ValueError: The command cannot be tokenised (unbalanced quotes); the caller fails closed.
    """
    flat = " ".join(command.replace("'", "").replace('"', "").replace("\\", "").split())
    pattern = next((p for p in RAW_DENY_PATTERNS if p in flat), None)
    if pattern is not None:
        return f"{pattern!r} is a fallback-only command or the gate's own mark"
    construct = next((c for c in _OPAQUE_CONSTRUCTS if c in command), None)
    if construct is not None:
        return f"{construct!r} (a substitution, heredoc or multi-line command)"
    masked, reason = _scan_quotes(command)
    if reason is not None:
        return reason
    tokens = _tokens(command)
    shape = _tokens(masked)
    if len(tokens) != len(shape):
        raise ValueError(f"quote scan produced {len(shape)} tokens, expected {len(tokens)}")
    if any(token.startswith("#") for token in tokens):
        return "a comment"
    glob = next((i for i, word in enumerate(shape) if word != "[" and set(word) & _GLOB_CHARS), None)
    if glob is not None:
        return f"unquoted glob in {tokens[glob]!r} (a file name could become an argument; quote it)"
    tilde = next((i for i, word in enumerate(shape) if word.startswith("~") or "=~" in word or ":~" in word), None)
    if tilde is not None:
        return f"tilde expansion in {tokens[tilde]!r} (bash resolves it, the gate cannot; quote it)"
    commands, problem = _simple_commands(tokens, shape)
    if problem is not None:
        return problem
    has_cd = any(argv[:1] == ["cd"] for argv, _ in commands)
    for argv, redirects in commands:
        problem = _program_violation(argv, root=root, cwd=cwd, has_cd=has_cd)
        for operator, target in redirects:
            problem = problem or _redirect_violation(operator, target, root=root, cwd=cwd, has_cd=has_cd)
        if problem is not None:
            return problem
    return None


def _git_metadata_target(path: Path) -> bool:
    """Whether a file-tool target is git metadata or git configuration (FEAT-1064 0.2).

    A worktree's ``commondir``, a repository's ``config`` or a ``.gitconfig`` can name a ``core.fsmonitor`` or
    ``diff.external`` command that the allowed ``git status`` / ``git diff`` then runs.

    Args:
        path: An absolute edit target, resolved or not.

    Returns:
        True for a path through or at a ``.git`` entry, a ``.gitconfig`` file, or anything under ``.config/git/``.
    """
    parts = path.parts
    return (
        ".git" in parts
        or path.name == ".gitconfig"
        or any(a == ".config" and b == "git" for a, b in zip(parts, parts[1:], strict=False))
    )


def _edit_target(payload: dict[str, Any]) -> str | None:
    tool_input = payload.get("tool_input") or {}
    key = "notebook_path" if payload.get("tool_name") == "NotebookEdit" else "file_path"
    value = tool_input.get(key)
    return value if isinstance(value, str) and value else None


def _evaluate(payload: dict[str, Any], environ: Mapping[str, str]) -> dict[str, Any]:
    session_id = str(payload.get("session_id") or "")
    cwd = payload.get("cwd") or os.getcwd()
    root = project_root(payload, environ)
    mark = _read_mark(mark_path(root, session_id))
    if mark is not None and _valid_mark(mark, session_id):
        return {}
    tool = payload.get("tool_name")
    if tool in EDIT_TOOLS:
        target = _edit_target(payload)
        if target is None:
            return {}
        resolved = Path(target)
        if not resolved.is_absolute():
            resolved = Path(cwd) / resolved
        absolute = resolved
        resolved = Path(os.path.realpath(resolved))
        if _git_metadata_target(absolute) or _git_metadata_target(resolved):
            return _deny(f"coder fallback gate: {target} is git metadata or configuration. {REASON}")
        real_root = root
        if resolved != real_root and real_root not in resolved.parents:
            return {}
        sdd_dir = real_root / "sdd"
        if resolved == sdd_dir or sdd_dir in resolved.parents:
            return {}
        return _deny()
    if tool in SUBAGENT_TOOLS:
        return _deny(f"coder fallback gate: the {tool} tool waits for the engine. {ALLOWED_SUMMARY} {REASON}")
    if tool in SHELL_TOOLS:
        command = (payload.get("tool_input") or {}).get("command")
        if isinstance(command, str):
            problem = bash_violation(command, root=root, cwd=Path(cwd))
            if problem is not None:
                return _deny(f"coder fallback gate: {problem}. {ALLOWED_SUMMARY} {REASON}")
    return {}


def gate_decision(payload: dict[str, Any], *, environ: Mapping[str, str]) -> dict[str, Any]:
    """PreToolUse: deny fallback-only actions while the engine was verified reachable and has not answered."""
    if environ.get(PREFLIGHT_ENV) != "reachable":
        return {}
    try:
        return _evaluate(payload, environ)
    except Exception as exc:  # noqa: BLE001 — fail closed while the gate is active
        return _fail_closed(exc)


def main(argv: Sequence[str] | None = None) -> None:
    """Serve the gate (PreToolUse) or mark (PostToolUse) hook: stdin payload, one JSON line out, always exit 0."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("gate", "mark"))
    parser.add_argument("--hook", action="store_true", required=True)
    args = parser.parse_args(argv)
    if args.mode == "mark":
        try:
            payload = json.load(sys.stdin)
            if isinstance(payload, dict):
                record_mark(payload, environ=os.environ)
        except Exception as exc:  # noqa: BLE001 — a mark failure must never break the session
            sys.stderr.write(f"coder fallback gate: mark skipped ({type(exc).__name__}: {exc})\n")
        sys.stdout.write("{}\n")
        return
    result: dict[str, Any]
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            raise ValueError("payload is not a JSON object")
        result = gate_decision(payload, environ=os.environ)
    except Exception as exc:  # noqa: BLE001
        result = _fail_closed(exc) if os.environ.get(PREFLIGHT_ENV) == "reachable" else {}
    sys.stdout.write(json.dumps(result) + "\n")


if __name__ == "__main__":
    main()
