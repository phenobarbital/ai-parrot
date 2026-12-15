"""Engine-owned per-task lint pass for coder branches.

Formatting and auto-fixable lint are mechanical, so the engine plans them at the merge
boundary instead of spending coder-LLM turns on them. Ruff JSON edits and the repository's
declared formatter produce in-memory candidates; only candidates confined to the frozen task
diff are written and committed on the attempt branch.
Rules in ``LintConfig.autofix_unfixable`` (F401 by default) are never auto-fixed, only reported.
What remains is reported, never blocking — correctness findings (``LintConfig.error_select``)
go to the orchestrator to fix, style residue is left for the single full pass in ``/sdd-done``.

Both fixes and formatting are scoped to lines the task actually changed. A pre-existing file
that is not clean at its base is never rewritten wholesale under the task's name, and a Git
journal makes an interrupted exact-path transaction conservatively recoverable.
"""

from __future__ import annotations

import asyncio
import ast
import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import time
import tomllib
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator, List, Optional, Set, Tuple

from parrot.flows.dev_loop.procs import run_bounded
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport

#: Wall-clock cap for one ruff/black child over a task's changed files.
LINT_TIMEOUT_S: float = 300.0

_RESIDUAL_LIMIT = 50

# The absolute monotonic deadline is task-local: concurrent lint passes cannot shorten each
# other's child budgets.  The CLI sets it only for the lifetime of one invocation.
_LINT_DEADLINE: ContextVar[Optional[float]] = ContextVar("sdd_lint_deadline", default=None)

# Stored in the worktree-specific Git directory, not in the checkout.  One worktree can therefore
# recover its interrupted pass without observing or mutating another worktree's transaction.
_JOURNAL_NAME = "sdd-lint-pass.json"


@contextmanager
def _lint_deadline(seconds: Optional[float]) -> Iterator[None]:
    """Set an optional overall deadline for one lint invocation.

    Args:
        seconds: Maximum duration from context entry, or ``None`` for no overall deadline.

    Yields:
        Control with the deadline visible only in this context and its async descendants.
    """
    deadline = None if seconds is None else time.monotonic() + max(0.0, seconds)
    token = _LINT_DEADLINE.set(deadline)
    try:
        yield
    finally:
        _LINT_DEADLINE.reset(token)


def _remaining_time() -> Optional[float]:
    """Seconds left in the invocation, or ``None`` when it has no overall deadline."""
    deadline = _LINT_DEADLINE.get()
    return None if deadline is None else deadline - time.monotonic()


def _deadline_expired() -> bool:
    """Whether the invocation-local overall deadline has elapsed."""
    remaining = _remaining_time()
    return remaining is not None and remaining <= 0


async def _run(argv: List[str], cwd: str, *, input_text: Optional[str] = None) -> Tuple[int, str, str]:
    """Run a subprocess and return ``(returncode, stdout, stderr)``.

    OS errors surface as rc 127 and a `LINT_TIMEOUT_S` expiry as rc 124 (`run_bounded`).
    """
    remaining = _remaining_time()
    if remaining is not None and remaining <= 0:
        return 124, "", "lint invocation deadline exceeded"
    timeout = LINT_TIMEOUT_S if remaining is None else min(LINT_TIMEOUT_S, remaining)
    return await run_bounded(argv, cwd=cwd, timeout_s=timeout, input_text=input_text)


def resolve_bin(name: str) -> Optional[str]:
    """Locate ``name`` on ``PATH``, falling back to the interpreter's own bin dir.

    The MCP server is launched by absolute path (``.venv/bin/parrot``), so its ``PATH`` may
    not include the venv that ships ruff/black.

    Args:
        name: Executable name, e.g. ``"ruff"``.

    Returns:
        The absolute executable path, or ``None`` when not found.
    """
    found = shutil.which(name)
    if found:
        return found
    sibling = Path(sys.executable).parent / name
    return str(sibling) if sibling.is_file() and os.access(sibling, os.X_OK) else None


def _load_toml(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def detect_formatter(cwd: str, configured: str) -> str:
    """Resolve the formatter for the repo checked out at ``cwd``.

    Args:
        cwd: Repository (sub-worktree) root.
        configured: ``LintConfig.formatter``; anything but ``"auto"`` is returned as-is.

    Returns:
        ``"black"``, ``"ruff"`` or ``"none"``.
    """
    if configured != "auto":
        return configured
    root = Path(cwd)
    tool = _load_toml(root / "pyproject.toml").get("tool", {})
    if "black" in tool:
        return "black"
    if "format" in tool.get("ruff", {}):
        return "ruff"
    for name in ("ruff.toml", ".ruff.toml"):
        if "format" in _load_toml(root / name):
            return "ruff"
    return "none"


async def _ruff_json(
    ruff: str,
    root: str,
    files: List[str],
    *,
    select: Optional[List[str]],
    config_path: Optional[str],
    unfixable: Optional[List[str]] = None,
) -> Tuple[List[dict], str]:
    """Collect non-mutating Ruff JSON with paths normalized to checkout-absolute paths."""
    if config_path:
        run_dir = str(Path(config_path).parent)
        arguments = [os.path.relpath(Path(root, path), run_dir) for path in files]
        policy = ["--config", str(Path(config_path).resolve())]
    else:
        run_dir = root
        arguments = files
        policy = ["--isolated"]
    argv = [
        ruff,
        "check",
        "--no-fix",
        "--no-fix-only",
        "--no-unsafe-fixes",
        "--output-format",
        "json",
        *policy,
    ]
    if select:
        argv += ["--select", ",".join(select)]
    if unfixable:
        argv += [arg for code in unfixable for arg in ("--unfixable", code)]
    rc, out, err = await _run([*argv, *arguments], run_dir)
    if rc not in (0, 1):
        return [], f"ruff exit {rc}: {err.strip()}"
    try:
        items = json.loads(out or "[]")
    except json.JSONDecodeError:
        return [], "ruff: unparseable output"
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        return [], "ruff: invalid JSON result"
    for item in items:
        filename = item.get("filename")
        if isinstance(filename, str):
            path = Path(filename)
            item["filename"] = str((path if path.is_absolute() else Path(run_dir, path)).resolve())
    return items, ""


async def _ruff_findings(
    ruff: str,
    cwd: str,
    files: List[str],
    select: Optional[List[str]],
    *,
    config_path: Optional[str] = None,
) -> Tuple[List[str], str]:
    """Run a pinned or isolated non-mutating Ruff check and render its findings."""
    items, error = await _ruff_json(ruff, cwd, files, select=select, config_path=config_path)
    return ([] if error else _format_findings(items, cwd)), error


def _format_findings(items: List[dict], cwd: str) -> List[str]:
    """Render ruff JSON findings as ``path:row: CODE message`` relative to ``cwd``."""
    findings = []
    for item in items:
        rel = os.path.relpath(item.get("filename", ""), cwd)
        row = (item.get("location") or {}).get("row", 0)
        code = item.get("code") or "syntax-error"
        findings.append(f"{rel}:{row}: {code} {item.get('message', '')}")
    return findings


#: ``@@ -<old>[,<n>] +<new>[,<n>] @@`` hunk headers of a ``git diff -U0`` stream.
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)


def parse_unified_hunks(diff_text: str) -> List[Tuple[int, int]]:
    """Post-image ``(start, end)`` line ranges (1-based, inclusive) of every hunk in a ``-U0`` diff.

    Pure deletions (``+N,0``) are skipped: there is nothing left to format at that position.

    Args:
        diff_text: Output of ``git diff -U0`` for one file.

    Returns:
        The ranges in diff order, possibly empty.
    """
    ranges: List[Tuple[int, int]] = []
    for match in _HUNK_RE.finditer(diff_text):
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count == 0:
            continue
        ranges.append((start, start + count - 1))
    return ranges


async def changed_line_ranges(cwd: str, diff_base: str, path: str) -> Tuple[Optional[List[Tuple[int, int]]], str]:
    """Line ranges of ``path`` in the working tree that differ from ``diff_base``.

    Args:
        cwd: The attempt sub-worktree.
        diff_base: The merge-base commit the task branch is compared against.
        path: Repo-relative path of one changed ``.py`` file.

    Returns:
        ``(ranges, error)``. ``ranges`` is ``None`` when the whole file must be formatted: the
        file has no base version (added by the task) or git failed, in which case ``error``
        names the failure (empty otherwise).
    """
    rc, out, err = await _run(["git", "--literal-pathspecs", "diff", "-U0", "--no-color", diff_base, "--", path], cwd)
    if rc != 0:
        return None, f"line ranges unavailable for {path}: {err.strip() or f'git exit {rc}'}"
    if re.search(r"^--- /dev/null", out, re.MULTILINE):
        return None, ""
    return parse_unified_hunks(out), ""


async def _format_files(
    formatter: str,
    tool: str,
    cwd: str,
    path: str,
    source: str,
    *,
    ranges: Optional[List[Tuple[int, int]]],
    config_path: Optional[str],
) -> Tuple[str, str]:
    """Create one formatter candidate through stdin without changing the source file.

    Args:
        formatter: ``"black"`` or ``"ruff"``.
        tool: Resolved executable for that formatter.
        cwd: The attempt sub-worktree.
        path: Checkout-relative Python path used as the formatter's stdin filename.
        source: In-memory candidate to format.
        ranges: Original authorized ranges; ``None`` means explicit whole-file scope.
        config_path: Pinned Ruff configuration, when Ruff is the formatter.

    Returns:
        ``(candidate, error)``. The original source is returned on an operational error.
    """
    if formatter == "black":
        argv = [tool, "--quiet", "--stdin-filename", path]
        if ranges is not None:
            argv += [flag for start, end in ranges for flag in ("--line-ranges", f"{start}-{end}")]
        if config_path:
            argv += ["--config", config_path]
        rc, out, err = await _run([*argv, "-"], cwd, input_text=source)
        if rc != 0:
            return source, f"black exit {rc}: {err.strip()}"
        return out, ""

    if not config_path:
        return source, "ruff formatter has no configuration"
    run_dir = str(Path(config_path).parent)
    filename = os.path.relpath(Path(cwd, path), run_dir)
    base = [
        tool,
        "format",
        "--quiet",
        "--config",
        str(Path(config_path).resolve()),
        "--stdin-filename",
        filename,
    ]
    if ranges is None:
        rc, out, err = await _run([*base, "-"], run_dir, input_text=source)
        return (out, "") if rc == 0 else (source, f"ruff format exit {rc}: {err.strip()}")

    # Range flags are only an optimization. Each candidate is still checked against the frozen
    # original snapshot by the caller, so formatter expansion cannot broaden write authority.
    candidate = source
    for start, end in reversed(ranges):
        rc, out, err = await _run([*base, "--range", f"{start}-{end + 1}", "-"], run_dir, input_text=candidate)
        if rc != 0:
            return source, f"ruff format exit {rc}: {err.strip()}"
        candidate = out
    return candidate, ""


#: Ruff configuration file names in one directory, highest precedence first; ``pyproject.toml``
#: only counts when it carries a ``[tool.ruff]`` table and always ranks last.
_RUFF_CONFIG_NAMES = (".ruff.toml", "ruff.toml")

#: Upper bound of a local ``extend`` chain; anything deeper is treated as a cycle.
_MAX_EXTEND_DEPTH = 32


def _within(path: Path, root: Path) -> bool:
    """Whether the resolved ``path`` is ``root`` or lies below it."""
    return path == root or root in path.parents


def _read_ruff_table(path: Path, *, pyproject: bool) -> Tuple[Optional[dict], str]:
    """Read the Ruff settings table of a TOML file.

    Returns:
        ``(table, error)``. ``(None, "")`` means a ``pyproject.toml`` without ``[tool.ruff]``.
    """
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, f"{path.name} is unreadable or malformed ({type(exc).__name__})"
    if not pyproject:
        return data, ""
    tool = data.get("tool")
    if not isinstance(tool, dict) or "ruff" not in tool:
        return None, ""
    table = tool["ruff"]
    if not isinstance(table, dict):
        return None, f"{path.name}: [tool.ruff] is not a table"
    return table, ""


def _check_extends(root: Path, config: Path, table: dict, seen: Set[Path], depth: int = 0) -> str:
    """Validate the local ``extend`` chain of ``table``; return an error string or ``""``."""
    extended = table.get("extend")
    if extended is None:
        return ""
    if depth >= _MAX_EXTEND_DEPTH:
        return f"{config.name}: extend chain is too deep"
    if not isinstance(extended, str) or not extended or extended.startswith("~"):
        return f"{config.name}: unsupported extend value"
    try:
        real = (config.parent / extended).resolve(strict=True)
    except (OSError, RuntimeError):
        return f"{config.name}: extend target {extended!r} cannot be resolved"
    if not _within(real, root):
        return f"{config.name}: extend target {extended!r} is outside the checkout"
    if real in seen:
        return f"{config.name}: extend chain is cyclic"
    if not real.is_file():
        return f"{config.name}: extend target {extended!r} is not a file"
    seen.add(real)
    is_pyproject = real.name == "pyproject.toml"
    sub, error = _read_ruff_table(real, pyproject=is_pyproject)
    if error:
        return error
    if sub is None:
        return f"{real.name}: extend target has no [tool.ruff] table"
    return _check_extends(root, real, sub, seen, depth + 1)


def _ruff_config(cwd: str, path: str) -> Tuple[Optional[str], str]:
    """Resolve in-repository configuration; reject unsafe inheritance.

    Searches from the parent of ``path`` up to the checkout root (inclusive). In one directory
    ``.ruff.toml`` wins over ``ruff.toml``, which wins over a ``pyproject.toml`` with a
    ``[tool.ruff]`` table; a pyproject without that table does not stop the upward search.
    Configuration above the checkout (home, parents) is never consulted.

    Args:
        cwd: Checkout root.
        path: The ``.py`` file (checkout-relative, or absolute inside the checkout).

    Returns:
        ``(config_path, error)``. ``(None, "")`` means no configuration exists (Ruff is not
        configured); ``(None, error)`` means the configuration is unusable (malformed, cyclic,
        outside the checkout or reached through a symlink escape); otherwise the absolute path
        of the nearest valid configuration file.
    """
    try:
        root = Path(cwd).resolve(strict=True)
    except OSError:
        return None, "checkout root is unavailable"
    candidate = Path(path)
    try:
        target = (candidate if candidate.is_absolute() else root / candidate).resolve()
    except (OSError, RuntimeError):
        return None, f"path cannot be resolved: {path}"
    if not _within(target, root):
        return None, f"path is outside the checkout: {path}"
    directory = target.parent
    while True:
        for name in (*_RUFF_CONFIG_NAMES, "pyproject.toml"):
            config = directory / name
            if not os.path.lexists(config):
                continue
            is_pyproject = name == "pyproject.toml"
            try:
                real = config.resolve(strict=True)
            except (OSError, RuntimeError):
                return None, f"{name} cannot be resolved"
            if not _within(real, root):
                return None, f"{name} resolves outside the checkout"
            if not real.is_file():
                return None, f"{name} is not a file"
            table, error = _read_ruff_table(real, pyproject=is_pyproject)
            if error:
                return None, error
            if table is None:
                continue  # pyproject without [tool.ruff]: keep looking upward
            error = _check_extends(root, real, table, {real})
            if error:
                return None, error
            return str(config), ""
        if directory == root:
            return None, ""
        directory = directory.parent


#: One physical line with its terminator (``\r\n``, ``\n`` or a lone ``\r``, as Ruff counts them).
_LINE_RE = re.compile(r"[^\r\n]*(?:\r\n|\n|\r)|[^\r\n]+")


def _split_lines(text: str) -> List[str]:
    """Split ``text`` into lines that keep their exact terminators (concatenation is lossless)."""
    return _LINE_RE.findall(text)


def _authorized_lines(ranges: Optional[List[Tuple[int, int]]], count: int) -> Optional[Set[int]]:
    """1-based line numbers the ``ranges`` authorize; ``None`` for explicit full-file scope.

    Malformed ranges authorize nothing. ``[]`` authorizes nothing.
    """
    if ranges is None:
        return None
    allowed: Set[int] = set()
    for item in ranges:
        if (
            not isinstance(item, tuple)
            or len(item) != 2
            or not all(isinstance(v, int) and not isinstance(v, bool) for v in item)
        ):
            return set()
        start, end = item
        allowed.update(range(max(start, 1), min(end, count) + 1))
    return allowed


class _BadEdit(Exception):
    """A Ruff edit that cannot be used; ``code`` is the skip reason code."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _position(value: Any, lines: List[str], starts: List[int], total: int) -> Tuple[int, int, int]:
    """Convert a Ruff ``{row, column}`` (1-based, character columns) to ``(row, col, offset)``."""
    if not isinstance(value, dict):
        raise _BadEdit("tool_failed", "edit location is not an object")
    row, col = value.get("row"), value.get("column")
    if any(not isinstance(v, int) or isinstance(v, bool) for v in (row, col)):
        raise _BadEdit("tool_failed", "edit location is not numeric")
    count = len(lines)
    if row == count + 1 and col == 1 and (not lines or lines[-1].endswith(("\n", "\r"))):
        return row, col, total
    if not 1 <= row <= count or col < 1:
        raise _BadEdit("unsupported_file", f"edit position {row}:{col} is outside the file")
    line = lines[row - 1]
    content = len(line.rstrip("\r\n"))
    if col > content + 1:
        raise _BadEdit("unsupported_file", f"edit position {row}:{col} is not a character boundary")
    return row, col, starts[row - 1] + col - 1


def _required_lines(start: Tuple[int, int], end: Tuple[int, int], content: str, count: int) -> Optional[List[int]]:
    """Original lines (1-based) an edit touches; ``None`` when its zero-width site is ambiguous.

    Ends are exclusive: an end at ``(next_row, 1)`` does not consume ``next_row``, unless the
    edit starts mid-line or its replacement lacks a final newline (then ``next_row`` is joined
    onto the edit and counts). A zero-width insertion inside a line belongs to that line; one
    at column 1 sits on a line boundary and needs BOTH neighbouring lines to be authorized.
    """
    (r1, c1), (r2, c2) = start, end
    if (r1, c1) == (r2, c2):
        if c1 > 1:
            return [r1]
        sides = [line for line in (r1 - 1, r1) if 1 <= line <= count]
        return sides or None
    last = r2
    if c1 == 1 and c2 == 1 and r2 > r1 and (not content or content.endswith(("\n", "\r"))):
        last = r2 - 1
    return [line for line in range(r1, last + 1) if 1 <= line <= count]


def _conflict(a: Tuple[int, int], b: Tuple[int, int]) -> bool:
    """Whether two ``(start, end)`` offset spans overlap, or touch when one is zero-width."""
    if a[0] == a[1] or b[0] == b[1]:
        return a[0] <= b[1] and b[0] <= a[1]
    return a[0] < b[1] and b[0] < a[1]


def _apply_scoped_fixes(
    source: str,
    findings: List[dict],
    ranges: Optional[List[Tuple[int, int]]],
) -> Tuple[str, List[str]]:
    """Apply complete safe non-overlapping fix groups; return candidate and skips.

    Each finding's ``fix`` is one atomic group: every edit's full replaced range (exclusive end)
    and zero-width insertion point must lie in ``ranges`` (original line numbers, 1-based
    inclusive), else the whole group is rejected. Only ``applicability == "safe"`` fixes with
    valid coordinates are candidates. Overlapping or conflicting groups are rejected (the
    earlier one in the file wins); accepted edits are spliced from the end toward the start so
    every other byte of ``source`` is kept exactly (Unicode, CRLF, missing final newline).
    Ruff's rules for what is fixable (``--unfixable``) are applied by the caller's invocation.

    Args:
        source: Original file text, read without newline translation.
        findings: Ruff ``--output-format json`` items.
        ranges: Authorized original line ranges; ``None`` explicitly authorizes the whole file,
            ``[]`` authorizes nothing.

    Returns:
        ``(candidate, skips)``. ``skips`` entries are ``"<reason-code> <detail>"``; the caller
        prefixes the repository-relative path.
    """
    skips: List[str] = []
    lines = _split_lines(source)
    starts: List[int] = []
    position = 0
    for line in lines:
        starts.append(position)
        position += len(line)
    allowed = _authorized_lines(ranges, len(lines))

    groups: List[Tuple[int, int, str, List[Tuple[int, int, str]]]] = []
    for index, item in enumerate(findings):
        fix = item.get("fix") if isinstance(item, dict) else None
        code = item.get("code") if isinstance(item, dict) else None
        label = f"{code or 'finding'}#{index}"
        if not isinstance(item, dict):
            skips.append(f"tool_failed {label}: finding is not an object")
            continue
        if fix is None:
            continue
        if not isinstance(fix, dict):
            skips.append(f"tool_failed {label}: fix is not an object")
            continue
        if fix.get("applicability") != "safe":
            continue  # unsafe / display-only fixes are never candidates
        raw_edits = fix.get("edits")
        if not isinstance(raw_edits, list) or not raw_edits:
            skips.append(f"tool_failed {label}: fix has no edits")
            continue
        edits: List[Tuple[int, int, str]] = []
        rejected = ""
        try:
            for raw in raw_edits:
                if not isinstance(raw, dict) or not isinstance(raw.get("content"), str):
                    raise _BadEdit("tool_failed", "edit is malformed")
                content = raw["content"]
                s_row, s_col, s_off = _position(raw.get("location"), lines, starts, len(source))
                e_row, e_col, e_off = _position(raw.get("end_location"), lines, starts, len(source))
                if e_off < s_off:
                    raise _BadEdit("unsupported_file", "edit ends before it starts")
                if allowed is not None:
                    required = _required_lines((s_row, s_col), (e_row, e_col), content, len(lines))
                    if required is None or any(line not in allowed for line in required):
                        raise _BadEdit("out_of_scope", f"edit at {s_row}:{s_col} is outside the authorized lines")
                edits.append((s_off, e_off, content))
        except _BadEdit as exc:
            rejected = f"{exc.code} {label}: {exc.detail}"
        if rejected:
            skips.append(rejected)
            continue
        spans = [(s, e) for s, e, _ in edits]
        if any(_conflict(spans[i], spans[j]) for i in range(len(spans)) for j in range(i + 1, len(spans))):
            skips.append(f"conflicting_fixes {label}: edits of one fix overlap")
            continue
        groups.append((min(s for s, _ in spans), index, label, edits))

    accepted: List[Tuple[int, int, str]] = []
    for _first, _index, label, edits in sorted(groups):
        if any(_conflict((s, e), (a, b)) for s, e, _ in edits for a, b, _ in accepted):
            skips.append(f"conflicting_fixes {label}: overlaps another fix")
            continue
        accepted.extend(edits)

    candidate = source
    for s_off, e_off, content in sorted(accepted, key=lambda edit: (edit[0], edit[1]), reverse=True):
        candidate = candidate[:s_off] + content + candidate[e_off:]
    return candidate, skips


def _changes_within_scope(
    before: str,
    after: str,
    ranges: Optional[List[Tuple[int, int]]],
) -> bool:
    """Verify every edit of ``after`` against ``before``; ``None`` is authorized full-file scope.

    The whole candidate is diffed line by line against the original (heuristic junk matching
    disabled) and each replaced or deleted ORIGINAL line must lie in ``ranges``. An insertion
    sits on a boundary between two original lines and is accepted only when every neighbouring
    original line is authorized (an ambiguous site is never authorized). Terminators take part
    in the comparison, so CRLF conversion or a changed final newline modifies its line.

    Args:
        before: Original text, read without newline translation.
        after: Candidate text.
        ranges: Authorized original line ranges (1-based, inclusive). ``None`` authorizes the
            whole file and must only be passed when the caller explicitly allows it; ``[]``
            authorizes nothing.

    Returns:
        ``True`` when the candidate changes nothing outside the authorized lines.
    """
    if before == after or ranges is None:
        return True
    old, new = _split_lines(before), _split_lines(after)
    allowed = _authorized_lines(ranges, len(old)) or set()
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":
            sides = [line for line in (i1, i1 + 1) if 1 <= line <= len(old)]
            if not sides or any(line not in allowed for line in sides):
                return False
        elif any(line not in allowed for line in range(i1 + 1, i2 + 1)):
            return False
    return True


def _blob_id(data: bytes) -> str:
    """Return the Git blob id of ``data`` without writing an object."""
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def _decode_source(data: bytes) -> Tuple[Optional[str], str]:
    """Decode a supported Python source snapshot without newline translation."""
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError:
        return None, "only UTF-8 source files are supported"


def _safe_selected_files(cwd: str, changed: List[str]) -> Tuple[List[str], List[str]]:
    """Return unique safe existing Python files and path-level skip entries."""
    root = Path(cwd).resolve()
    files: List[str] = []
    skipped: List[str] = []
    for raw in dict.fromkeys(changed):
        if not raw.endswith(".py"):
            continue
        path = Path(raw)
        if not raw or path.is_absolute() or ".." in path.parts:
            skipped.append(f"{raw or '.'}: unsupported_file unsafe path")
            continue
        target = root / path
        try:
            resolved = target.resolve(strict=True)
        except (OSError, RuntimeError, ValueError):
            continue  # Deleted and missing files have no post-image to inspect or mutate.
        if not _within(resolved, root) or target.is_symlink() or not resolved.is_file():
            skipped.append(f"{raw}: unsupported_file path is not a regular checkout file")
            continue
        files.append(path.as_posix())
    return files, skipped


async def _head(cwd: str) -> Tuple[str, str]:
    """Resolve HEAD to a commit."""
    rc, out, err = await _run(["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd)
    return (out.strip(), "") if rc == 0 else ("", err.strip() or f"git exit {rc}")


async def _clean_for_apply(cwd: str, files: List[str]) -> str:
    """Return an error unless tracked worktree/index state is clean and selections are tracked."""
    for argv, label in (
        (["git", "diff", "--quiet", "--exit-code"], "tracked worktree"),
        (["git", "diff", "--cached", "--quiet", "--exit-code"], "index"),
    ):
        rc, _out, err = await _run(argv, cwd)
        if rc == 1:
            return f"{label} is not clean"
        if rc != 0:
            return err.strip() or f"git exit {rc} while checking {label}"
    for path in files:
        rc, _out, err = await _run(["git", "--literal-pathspecs", "ls-files", "--error-unmatch", "--", path], cwd)
        if rc != 0:
            return f"selected path is untracked: {path} ({err.strip()})"
    return ""


async def _ownership_base(cwd: str, diff_base: Optional[str], head: str) -> Tuple[Optional[str], str]:
    """Resolve a safe ownership base, using merge-base for a non-ancestor input."""
    if not diff_base:
        return None, "diff base is required for changed-lines scope"
    rc, out, err = await _run(["git", "rev-parse", "--verify", f"{diff_base}^{{commit}}"], cwd)
    if rc != 0:
        return None, err.strip() or f"cannot resolve diff base {diff_base!r}"
    base = out.strip()
    rc, _out, err = await _run(["git", "merge-base", "--is-ancestor", base, head], cwd)
    if rc == 0:
        return base, ""
    if rc != 1:
        return None, err.strip() or "cannot test diff-base ancestry"
    rc, out, err = await _run(["git", "merge-base", base, head], cwd)
    if rc != 0 or not out.strip():
        return None, err.strip() or "diff base and HEAD have no merge base"
    return out.strip(), ""


async def _path_scope(cwd: str, base: str, head: str, path: str) -> Tuple[Optional[List[Tuple[int, int]]], str]:
    """Classify one path and derive its immutable original post-image ranges."""
    rc, out, err = await _run(
        [
            "git",
            "--literal-pathspecs",
            "diff",
            "--name-status",
            "-z",
            "-M",
            "-C",
            "--find-copies-harder",
            base,
            head,
            "--",
            path,
        ],
        cwd,
    )
    if rc != 0:
        return [], err.strip() or f"git exit {rc}"
    fields = out.split("\0")
    index = 0
    status = ""
    while index < len(fields) and fields[index]:
        code = fields[index]
        index += 1
        if code.startswith(("R", "C")):
            if index + 1 >= len(fields):
                return [], "malformed rename/copy status"
            old_path, new_path = fields[index], fields[index + 1]
            index += 2
            if path in (old_path, new_path):
                return [], "renamed/copied paths are unsupported"
        else:
            if index >= len(fields):
                return [], "malformed path status"
            item_path = fields[index]
            index += 1
            if item_path == path:
                status = code[:1]
    if status == "A":
        return None, ""
    if status not in ("M", ""):
        return [], f"path status {status!r} is unsupported"
    if not status:
        return [], "unchanged path"
    ranges, error = await changed_line_ranges(cwd, base, path)
    if error:
        return [], error
    if ranges is None:
        return [], "modified path was reported as added"
    return ranges, ""


def _config_chain(config_path: str) -> List[Path]:
    """Return a validated Ruff config's local extend chain for snapshotting."""
    paths: List[Path] = []
    current = Path(config_path).resolve()
    for _ in range(_MAX_EXTEND_DEPTH + 1):
        paths.append(current)
        table, error = _read_ruff_table(current, pyproject=current.name == "pyproject.toml")
        if error or table is None or not isinstance(table.get("extend"), str):
            break
        current = (current.parent / table["extend"]).resolve()
    return paths


async def _git_dir(cwd: str) -> Tuple[Optional[Path], str]:
    """Return the worktree-specific Git directory."""
    rc, out, err = await _run(["git", "rev-parse", "--git-dir"], cwd)
    if rc != 0:
        return None, err.strip() or f"git exit {rc}"
    path = Path(out.strip())
    return (path if path.is_absolute() else Path(cwd, path)).resolve(), ""


async def _commit_landed(cwd: str, entries: List[dict]) -> bool:
    """True when HEAD holds every journaled candidate blob and the worktree matches it."""
    root = Path(cwd).resolve()
    try:
        for entry in entries:
            rel = entry["path"]
            target = root / rel
            if Path(rel).is_absolute() or ".." in Path(rel).parts or target.is_symlink():
                return False
            rc, out, _err = await _run(["git", "--literal-pathspecs", "rev-parse", f"HEAD:{rel}"], cwd)
            if rc != 0 or out.strip() != entry["candidate_blob"]:
                return False
            if _blob_id(await asyncio.to_thread(target.read_bytes)) != entry["candidate_blob"]:
                return False
    except (OSError, KeyError, TypeError):
        return False
    return True


async def _recover_journal(cwd: str) -> Tuple[bool, str]:
    """Recover a provably owned interrupted write; leave ambiguous state untouched."""
    git_dir, error = await _git_dir(cwd)
    if error or git_dir is None:
        return False, error
    journal_path = git_dir / _JOURNAL_NAME
    if not journal_path.exists():
        return True, ""
    try:
        journal = json.loads(await asyncio.to_thread(journal_path.read_text, encoding="utf-8"))
        entries = journal["paths"]
        expected_head = journal["head"]
        if not isinstance(entries, list) or not entries:
            raise ValueError("empty paths")
        if len({entry["path"] for entry in entries}) != len(entries):
            raise ValueError("duplicate paths")
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        return False, f"journal is unreadable ({type(exc).__name__})"
    head, error = await _head(cwd)
    if error:
        return False, error
    if head != expected_head:
        if await _commit_landed(cwd, entries):
            # The commit landed and only the journal unlink was lost: nothing to restore.
            await asyncio.to_thread(journal_path.unlink)
            return True, ""
        return False, f"HEAD no longer matches the interrupted pass (stale journal: {journal_path})"
    restore: List[Tuple[Path, bytes, str]] = []
    root = Path(cwd).resolve()
    try:
        for entry in entries:
            rel = entry["path"]
            target = root / rel
            if (
                Path(rel).is_absolute()
                or ".." in Path(rel).parts
                or target.is_symlink()
                or not _within(target.resolve(), root)
            ):
                raise ValueError("unsafe journal path")
            current = await asyncio.to_thread(target.read_bytes)
            if _blob_id(current) not in (entry["pre_blob"], entry["candidate_blob"]):
                return False, f"{rel} contains foreign bytes"
            current_mode = (await asyncio.to_thread(target.stat)).st_mode & 0o777
            if current_mode != entry["mode"]:
                return False, f"{rel} has a foreign file mode"
            rc, index_out, index_err = await _run(
                ["git", "--literal-pathspecs", "ls-files", "--stage", "-z", "--", rel], cwd
            )
            index_record = index_out.split("\0", 1)[0]
            index_parts = index_record.split(maxsplit=2)
            if rc != 0 or len(index_parts) < 2:
                return False, index_err.strip() or f"{rel} has no verifiable index entry"
            expected_mode = "100755" if entry["mode"] & 0o111 else "100644"
            if index_parts[0] != expected_mode or index_parts[1] not in (
                entry["pre_blob"],
                entry["candidate_blob"],
            ):
                return False, f"{rel} has a foreign index entry"
            rc, pre_text, cat_error = await _run(["git", "cat-file", "blob", entry["pre_blob"]], cwd)
            if rc != 0:
                return False, cat_error.strip() or f"{rel} pre-image blob is unavailable"
            pre = pre_text.encode("utf-8")
            if _blob_id(pre) != entry["pre_blob"]:
                raise ValueError("invalid pre-image")
            restore.append((target, pre, rel))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return False, f"journal cannot be verified ({type(exc).__name__})"
    paths = [rel for _target, _pre, rel in restore]
    rc, _out, err = await _run(["git", "--literal-pathspecs", "reset", "--quiet", "HEAD", "--", *paths], cwd)
    if rc != 0:
        return False, err.strip() or "cannot restore interrupted index entries"
    for target, pre, _rel in restore:
        await asyncio.to_thread(target.write_bytes, pre)
    for target, _pre, rel in restore:
        entry = next(item for item in entries if item["path"] == rel)
        await asyncio.to_thread(target.chmod, entry["mode"])
    await asyncio.to_thread(journal_path.unlink)
    return True, ""


async def _write_journal(cwd: str, head: str, candidates: List[Tuple[str, bytes, bytes]]) -> Tuple[Optional[Path], str]:
    """Persist pre-image/candidate blobs and an atomic exact-path write journal."""
    git_dir, error = await _git_dir(cwd)
    if error or git_dir is None:
        return None, error
    entries = []
    for path, before, after in candidates:
        for data in (before, after):
            rc, out, err = await _run(["git", "hash-object", "-w", "--stdin"], cwd, input_text=data.decode("utf-8"))
            if rc != 0 or out.strip() != _blob_id(data):
                return None, err.strip() or f"cannot store journal blob for {path}"
        entries.append(
            {
                "path": path,
                "pre_blob": _blob_id(before),
                "candidate_blob": _blob_id(after),
                "mode": (await asyncio.to_thread(Path(cwd, path).stat)).st_mode & 0o777,
            }
        )
    journal_path = git_dir / _JOURNAL_NAME
    temporary = journal_path.with_suffix(".tmp")
    payload = json.dumps({"version": 1, "head": head, "paths": entries}, sort_keys=True) + "\n"
    await asyncio.to_thread(temporary.write_text, payload, encoding="utf-8")
    await asyncio.to_thread(temporary.replace, journal_path)
    return journal_path, ""


async def _rollback_owned(cwd: str, head: str, journal_path: Path, candidates: List[Tuple[str, bytes, bytes]]) -> bool:
    """Restore only paths still holding this invocation's candidate bytes."""
    # Rollback is safety cleanup after a child failure and must remain available even when the
    # invocation deadline elapsed while Git was writing the commit.
    rc, out, _err = await run_bounded(
        ["git", "rev-parse", "--verify", "HEAD^{commit}"], cwd=cwd, timeout_s=LINT_TIMEOUT_S
    )
    if rc != 0 or out.strip() != head:
        return False
    root = Path(cwd)
    try:
        journal = json.loads(await asyncio.to_thread(journal_path.read_text, encoding="utf-8"))
        modes = {entry["path"]: entry["mode"] for entry in journal["paths"]}
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return False
    for path, before, after in candidates:
        try:
            current = await asyncio.to_thread(Path(root, path).read_bytes)
        except OSError:
            return False
        if current != after:
            return False
        rc, index_out, _err = await run_bounded(
            ["git", "--literal-pathspecs", "ls-files", "--stage", "-z", "--", path],
            cwd=cwd,
            timeout_s=LINT_TIMEOUT_S,
        )
        index_record = index_out.split("\0", 1)[0]
        index_parts = index_record.split(maxsplit=2)
        if rc != 0 or len(index_parts) < 2 or index_parts[1] not in (_blob_id(before), _blob_id(after)):
            return False
        current_mode = (await asyncio.to_thread(Path(root, path).stat)).st_mode & 0o777
        if modes.get(path) != current_mode:
            return False
        expected_mode = "100755" if modes[path] & 0o111 else "100644"
        if index_parts[0] != expected_mode:
            return False
    paths = [path for path, _before, _after in candidates]
    rc, _out, _err = await run_bounded(
        ["git", "--literal-pathspecs", "reset", "--quiet", "HEAD", "--", *paths],
        cwd=cwd,
        timeout_s=LINT_TIMEOUT_S,
    )
    if rc != 0:
        return False
    for path, before, _after in candidates:
        await asyncio.to_thread(Path(root, path).write_bytes, before)
    await asyncio.to_thread(journal_path.unlink)
    return True


async def run_lint_pass(
    cwd: str, changed: List[str], *, config: LintConfig, commit_message: str, diff_base: Optional[str] = None
) -> LintReport:
    """Apply only verified owned edits; report skips without overwriting caller state.

    Args:
        cwd: The attempt sub-worktree (its branch is checked out there, tree clean).
        changed: Repo-relative paths the branch changed against the feature branch.
        config: Engine lint settings.
        commit_message: Message for the autofix commit.
        diff_base: Commit used to derive original changed-line ownership. A non-ancestor is
            reduced to its merge base with HEAD; an absent/unresolvable base grants no writes.

    Returns:
        The lint report attached to the task result.
    """
    py_files, path_skips = await asyncio.to_thread(_safe_selected_files, cwd, changed)
    formatter = await asyncio.to_thread(detect_formatter, cwd, config.formatter)
    report = LintReport(formatter=formatter, skipped=path_skips)
    tool_errors: List[str] = []
    ruff = resolve_bin("ruff")
    config_for: dict[str, Optional[str]] = {}
    invalid_config: Set[str] = set()
    for path in py_files:
        config_path, error = await asyncio.to_thread(_ruff_config, cwd, path)
        config_for[path] = config_path
        if error:
            invalid_config.add(path)
            report.skipped.append(f"{path}: invalid_config {error}")
    if config.formatter == "auto" and formatter == "none":
        for config_path in (path for path in config_for.values() if path):
            path = Path(config_path)
            table, error = await asyncio.to_thread(_read_ruff_table, path, pyproject=path.name == "pyproject.toml")
            if not error and table is not None and "format" in table:
                formatter = report.formatter = "ruff"
                break

    if config.autofix:
        if _deadline_expired():
            report.skipped.append(".: deadline_exceeded deadline elapsed before planning")
            return report
        recovered, error = await _recover_journal(cwd)
        if not recovered:
            report.skipped.append(f".: interrupted_pass {error}")
            report.tool_error = error
            return report

        head, error = await _head(cwd)
        if error:
            report.skipped.append(f".: scope_unavailable {error}")
            report.tool_error = error
            return report
        clean_error = await _clean_for_apply(cwd, py_files)
        if clean_error:
            report.skipped.append(f".: dirty_worktree {clean_error}")
        else:
            ownership_base: Optional[str] = None
            if config.format_scope == "changed-lines":
                ownership_base, error = await _ownership_base(cwd, diff_base, head)
                if error:
                    report.skipped.append(f".: scope_unavailable {error}")
                    tool_errors.append(error)
            scopes: dict[str, Optional[List[Tuple[int, int]]]] = {}
            if config.format_scope == "file" or ownership_base is not None:
                for path in py_files:
                    if config.format_scope == "file":
                        scopes[path] = None
                        continue
                    if ownership_base is None:
                        continue
                    ranges, scope_error = await _path_scope(cwd, ownership_base, head, path)
                    scopes[path] = ranges
                    if scope_error:
                        code = (
                            "unsupported_file"
                            if "rename" in scope_error or "status" in scope_error
                            else "scope_unavailable"
                        )
                        if scope_error == "unchanged path":
                            code = "out_of_scope"
                        report.skipped.append(f"{path}: {code} {scope_error}")
                        if code == "scope_unavailable":
                            tool_errors.append(scope_error)

            config_snapshots: dict[Path, bytes] = {}
            snapshot_error = ""
            candidates: List[Tuple[str, bytes, bytes]] = []
            black = resolve_bin("black") if formatter == "black" else None
            black_config: Optional[str] = None
            pyproject = Path(cwd, "pyproject.toml")
            if formatter == "black" and pyproject.is_file() and "black" in _load_toml(pyproject).get("tool", {}):
                black_config = str(pyproject.resolve())
                try:
                    config_snapshots[Path(black_config)] = await asyncio.to_thread(pyproject.read_bytes)
                except OSError as exc:
                    snapshot_error = f"{pyproject.name} changed during planning ({type(exc).__name__})"
            for path in py_files:
                if path not in scopes:
                    continue
                ranges = scopes[path]
                if ranges == []:
                    continue
                try:
                    before_bytes = await asyncio.to_thread(Path(cwd, path).read_bytes)
                except OSError as exc:
                    report.skipped.append(f"{path}: stale_snapshot {type(exc).__name__}")
                    continue
                source, decode_error = _decode_source(before_bytes)
                if source is None:
                    report.skipped.append(f"{path}: unsupported_file {decode_error}")
                    continue
                if path in invalid_config:
                    continue
                candidate = source
                ruff_config = config_for[path]
                if ruff_config:
                    config_chain = await asyncio.to_thread(_config_chain, ruff_config)
                    for config_file in config_chain:
                        if config_file not in config_snapshots:
                            try:
                                config_snapshots[config_file] = await asyncio.to_thread(config_file.read_bytes)
                            except OSError as exc:
                                snapshot_error = f"{config_file.name} changed during planning ({type(exc).__name__})"
                    if snapshot_error:
                        continue
                if path not in invalid_config and ruff_config is None:
                    report.skipped.append(f"{path}: ruff_not_configured no in-repository Ruff configuration")
                elif path not in invalid_config and ruff is None:
                    detail = "ruff executable not found"
                    report.skipped.append(f"{path}: tool_unavailable {detail}")
                    tool_errors.append(detail)
                elif path not in invalid_config and ruff_config is not None and ruff is not None:
                    findings, find_error = await _ruff_json(
                        ruff,
                        cwd,
                        [path],
                        select=None,
                        config_path=ruff_config,
                        unfixable=config.autofix_unfixable,
                    )
                    if find_error:
                        report.skipped.append(f"{path}: tool_failed {find_error}")
                        tool_errors.append(find_error)
                    else:
                        candidate, skips = _apply_scoped_fixes(source, findings, ranges)
                        report.skipped.extend(f"{path}: {skip}" for skip in skips)

                format_tool = black if formatter == "black" else ruff if formatter == "ruff" else None
                can_format = formatter == "black" or (formatter == "ruff" and ruff_config is not None)
                if formatter in ("black", "ruff") and format_tool is None and can_format:
                    detail = f"{formatter} executable not found"
                    report.skipped.append(f"{path}: tool_unavailable {detail}")
                    tool_errors.append(detail)
                elif formatter in ("black", "ruff") and format_tool is not None and can_format:
                    formatted, format_error = await _format_files(
                        formatter,
                        format_tool,
                        cwd,
                        path,
                        candidate,
                        ranges=ranges,
                        config_path=black_config if formatter == "black" else ruff_config,
                    )
                    if format_error:
                        report.skipped.append(f"{path}: tool_failed {format_error}")
                        tool_errors.append(format_error)
                    elif not _changes_within_scope(source, formatted, ranges):
                        report.skipped.append(f"{path}: out_of_scope formatter expanded beyond authorized lines")
                    else:
                        candidate = formatted

                if candidate != source:
                    if not _changes_within_scope(source, candidate, ranges):
                        report.skipped.append(f"{path}: out_of_scope final candidate escaped authorized lines")
                        continue
                    try:
                        ast.parse(candidate, filename=path)
                    except (SyntaxError, ValueError) as exc:
                        detail = f"candidate syntax is invalid ({type(exc).__name__})"
                        report.skipped.append(f"{path}: tool_failed {detail}")
                        tool_errors.append(detail)
                        continue
                    candidates.append((path, before_bytes, candidate.encode("utf-8")))

            if snapshot_error:
                report.skipped.append(f".: stale_snapshot {snapshot_error}")
                candidates = []

            if candidates and _deadline_expired():
                report.skipped.append(".: deadline_exceeded deadline elapsed before write phase")
                candidates = []
            if candidates:
                current_head, error = await _head(cwd)
                stale = error or current_head != head
                stale = stale or bool(await _clean_for_apply(cwd, py_files))
                for path, before, _after in candidates:
                    try:
                        stale = stale or await asyncio.to_thread(Path(cwd, path).read_bytes) != before
                    except OSError:
                        stale = True
                for config_path, before in config_snapshots.items():
                    try:
                        stale = stale or await asyncio.to_thread(config_path.read_bytes) != before
                    except OSError:
                        stale = True
                if stale:
                    report.skipped.append(".: stale_snapshot HEAD, index, source, or configuration changed")
                elif _deadline_expired():
                    report.skipped.append(".: deadline_exceeded deadline elapsed before write phase")
                else:
                    journal_path, error = await _write_journal(cwd, head, candidates)
                    if journal_path is None:
                        report.skipped.append(f".: tool_failed {error}")
                        tool_errors.append(error)
                    elif _deadline_expired():
                        await asyncio.to_thread(journal_path.unlink)
                        report.skipped.append(".: deadline_exceeded deadline elapsed before write phase")
                    else:
                        for path, _before, after in candidates:
                            await asyncio.to_thread(Path(cwd, path).write_bytes, after)
                        fixed = [path for path, _before, _after in candidates]
                        rc, _out, err = await _run(["git", "--literal-pathspecs", "add", "--", *fixed], cwd)
                        if rc == 0:
                            rc, _out, err = await _run(
                                [
                                    "git",
                                    "--literal-pathspecs",
                                    "commit",
                                    "--no-verify",
                                    "-m",
                                    commit_message,
                                    "--",
                                    *fixed,
                                ],
                                cwd,
                            )
                        if rc == 0:
                            _rc, sha, _err = await run_bounded(
                                ["git", "rev-parse", "--short", "HEAD"], cwd=cwd, timeout_s=LINT_TIMEOUT_S
                            )
                            report.fixed_files, report.commit = fixed, sha.strip()
                            await asyncio.to_thread(journal_path.unlink)
                        else:
                            rolled_back = await _rollback_owned(cwd, head, journal_path, candidates)
                            detail = err.strip() or f"git exit {rc}"
                            tool_errors.append(f"autofix transaction failed: {detail}")
                            report.skipped.append(f".: {'tool_failed' if rolled_back else 'interrupted_pass'} {detail}")

    errors: List[str] = []
    residual: List[str] = []
    if ruff is not None:
        for path in py_files:
            ruff_config = None if path in invalid_config else config_for[path]
            if config.error_select:
                items, error = await _ruff_json(ruff, cwd, [path], select=config.error_select, config_path=ruff_config)
                if error:
                    tool_errors.append(error)
                else:
                    errors.extend(_format_findings(items, cwd))
            if ruff_config:
                items, error = await _ruff_json(ruff, cwd, [path], select=None, config_path=ruff_config)
                if error:
                    tool_errors.append(error)
                else:
                    residual.extend(_format_findings(items, cwd))
    elif any(config_for.get(path) for path in py_files):
        detail = "ruff executable not found"
        if detail not in tool_errors:
            tool_errors.append(detail)

    error_set = set(errors)
    residual = [finding for finding in residual if finding not in error_set]
    report.errors = errors
    report.residual_count = len(residual)
    report.residual = residual[:_RESIDUAL_LIMIT]
    report.tool_error = "; ".join(dict.fromkeys(error for error in tool_errors if error))
    return report
