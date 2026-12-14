"""Engine-owned per-task lint pass for coder branches.

Formatting and auto-fixable lint are mechanical, so the engine runs them at the merge
boundary instead of spending coder-LLM turns on them: ``ruff check --fix`` plus the repo's
declared formatter over the task's changed ``.py`` files, committed on the attempt branch.
Rules in ``LintConfig.autofix_unfixable`` (F401 by default) are never auto-fixed, only reported.
What remains is reported, never blocking — correctness findings (``LintConfig.error_select``)
go to the orchestrator to fix, style residue is left for the single full pass in ``/sdd-done``.

The formatter is scoped to the lines the task actually changed (FEAT-702,
``LintConfig.format_scope``): a pre-existing file that is not formatter-clean at its base is
never reformatted wholesale under the task's name, so the autofix commit stays a minimal diff.
"""

from __future__ import annotations

import asyncio
import difflib
import json
import os
import re
import shutil
import sys
import tomllib
from pathlib import Path
from typing import Any, List, Optional, Set, Tuple

from parrot.flows.dev_loop.procs import run_bounded
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport

#: Wall-clock cap for one ruff/black child over a task's changed files.
LINT_TIMEOUT_S: float = 300.0

_RESIDUAL_LIMIT = 50


async def _run(argv: List[str], cwd: str) -> Tuple[int, str, str]:
    """Run a subprocess and return ``(returncode, stdout, stderr)``.

    OS errors surface as rc 127 and a `LINT_TIMEOUT_S` expiry as rc 124 (`run_bounded`).
    """
    return await run_bounded(argv, cwd=cwd, timeout_s=LINT_TIMEOUT_S)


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


async def _ruff_findings(ruff: str, cwd: str, files: List[str], select: Optional[List[str]]) -> Tuple[List[str], str]:
    """Run ``ruff check --no-fix`` and format findings as ``path:row: CODE message``."""
    argv = [ruff, "check", "--no-fix", "--output-format", "json"]
    if select:
        argv += ["--select", ",".join(select)]
    rc, out, err = await _run([*argv, *files], cwd)
    if rc not in (0, 1):
        return [], f"ruff exit {rc}: {err.strip()}"
    try:
        items = json.loads(out or "[]")
    except json.JSONDecodeError:
        return [], "ruff: unparseable output"
    return _format_findings(items, cwd), ""


def _format_findings(items: List[dict], cwd: str) -> List[str]:
    """Render ruff JSON findings as ``path:row: CODE message`` relative to ``cwd``."""
    findings = []
    for item in items:
        rel = os.path.relpath(item.get("filename", ""), cwd)
        row = (item.get("location") or {}).get("row", 0)
        code = item.get("code") or "syntax-error"
        findings.append(f"{rel}:{row}: {code} {item.get('message', '')}")
    return findings


def _existing_python_files(cwd: str, changed: List[str]) -> List[str]:
    """The changed paths that are ``.py`` files still present in ``cwd`` (deletions excluded)."""
    return [p for p in changed if p.endswith(".py") and Path(cwd, p).is_file()]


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
    rc, out, err = await _run(["git", "diff", "-U0", "--no-color", diff_base, "--", path], cwd)
    if rc != 0:
        return None, f"line ranges unavailable for {path}: {err.strip() or f'git exit {rc}'}"
    if re.search(r"^--- /dev/null", out, re.MULTILINE):
        return None, ""
    return parse_unified_hunks(out), ""


async def _format_files(
    formatter: str, tool: str, cwd: str, py_files: List[str], *, diff_base: Optional[str], scope: str
) -> List[str]:
    """Run ``black`` or ``ruff format`` over ``py_files``, whole-file or changed-lines per ``scope``.

    Args:
        formatter: ``"black"`` or ``"ruff"``.
        tool: Resolved executable for that formatter.
        cwd: The attempt sub-worktree.
        py_files: The task's changed ``.py`` files.
        diff_base: Merge-base commit for changed-line detection; ``None`` means whole-file.
        scope: ``LintConfig.format_scope``.

    Returns:
        Tool-error notes (range computation fallbacks); empty when everything was scoped.
    """
    if scope == "file" or diff_base is None:
        if formatter == "black":
            await _run([tool, "--quiet", *py_files], cwd)
        else:
            await _run([tool, "format", "--quiet", *py_files], cwd)
        return []
    notes: List[str] = []
    for path in py_files:
        ranges, error = await changed_line_ranges(cwd, diff_base, path)
        if error:
            notes.append(error)
        if ranges is None:
            argv = [tool, "--quiet", path] if formatter == "black" else [tool, "format", "--quiet", path]
            await _run(argv, cwd)
            continue
        if not ranges:
            continue
        if formatter == "black":
            flags = [flag for start, end in ranges for flag in ("--line-ranges", f"{start}-{end}")]
            await _run([tool, "--quiet", *flags, path], cwd)
        else:
            # Bottom-up so a reformatted hunk cannot shift the line numbers of the hunks above it.
            # ruff's `--range A-B` means `A:1-B:1` (end exclusive at column 1), so the inclusive
            # post-image range [start, end] is `start-(end + 1)`; an end past EOF is accepted.
            for start, end in reversed(ranges):
                await _run([tool, "format", "--quiet", "--range", f"{start}-{end + 1}", path], cwd)
    return notes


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


def _required_lines(
    start: Tuple[int, int], end: Tuple[int, int], content: str, count: int
) -> Optional[List[int]]:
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


async def run_lint_pass(
    cwd: str, changed: List[str], *, config: LintConfig, commit_message: str, diff_base: Optional[str] = None
) -> LintReport:
    """Auto-fix, format, commit and report lint for the changed ``.py`` files of one task branch.

    Never raises and never blocks: a missing tool or failed commit is recorded in
    ``LintReport.tool_error`` and the working tree is restored to the committed state.

    Args:
        cwd: The attempt sub-worktree (its branch is checked out there, tree clean).
        changed: Repo-relative paths the branch changed against the feature branch.
        config: Engine lint settings.
        commit_message: Message for the autofix commit.
        diff_base: Merge-base commit the branch is compared against; enables
            ``LintConfig.format_scope == "changed-lines"``. ``None`` formats whole files.

    Returns:
        The lint report attached to the task result.
    """
    py_files = await asyncio.to_thread(_existing_python_files, cwd, changed)
    if not py_files:
        return LintReport()
    ruff = resolve_bin("ruff")
    if ruff is None:
        return LintReport(tool_error="ruff not found")
    formatter = await asyncio.to_thread(detect_formatter, cwd, config.formatter)
    report = LintReport(formatter=formatter)
    tool_errors: List[str] = []

    if config.autofix:
        # Never-autofixed rules (F401 by default: its fix deletes intentional re-exports) stay reported below.
        unfixable = [arg for code in config.autofix_unfixable for arg in ("--unfixable", code)]
        fix_rc, _fix_out, fix_err = await _run(
            [ruff, "check", "--fix", "--exit-zero", "--quiet", *unfixable, *py_files], cwd
        )
        if fix_rc not in (0, 1):
            # e.g. an unknown code in `autofix_unfixable`: ruff applies no fix at all, so say so.
            tool_errors.append(f"ruff --fix exit {fix_rc}: {fix_err.strip()}")
        # Ranges are computed AFTER `ruff --fix` so ruff's own edits are inside what gets formatted.
        if formatter == "black":
            black = resolve_bin("black")
            if black is None:
                tool_errors.append("black not found")
            else:
                tool_errors += await _format_files(
                    "black", black, cwd, py_files, diff_base=diff_base, scope=config.format_scope
                )
        elif formatter == "ruff":
            tool_errors += await _format_files(
                "ruff", ruff, cwd, py_files, diff_base=diff_base, scope=config.format_scope
            )

        _rc, status, _err = await _run(["git", "status", "--porcelain", "--", *py_files], cwd)
        fixed = [line[3:] for line in status.splitlines() if line.strip()]
        if fixed:
            await _run(["git", "add", "--", *fixed], cwd)
            rc, _out, err = await _run(["git", "commit", "--no-verify", "-m", commit_message], cwd)
            if rc == 0:
                _rc, sha, _err = await _run(["git", "rev-parse", "--short", "HEAD"], cwd)
                report.fixed_files, report.commit = fixed, sha.strip()
            else:
                await _run(["git", "reset", "--quiet", "--", *fixed], cwd)
                await _run(["git", "checkout", "--", *fixed], cwd)
                tool_errors.append(f"autofix commit failed: {err.strip()}")

    errors, err_msg = await _ruff_findings(ruff, cwd, py_files, config.error_select)
    residual, res_msg = await _ruff_findings(ruff, cwd, py_files, None)
    tool_errors += [m for m in (err_msg, res_msg) if m]
    error_set = set(errors)
    residual = [f for f in residual if f not in error_set]
    report.errors = errors
    report.residual_count = len(residual)
    report.residual = residual[:_RESIDUAL_LIMIT]
    report.tool_error = "; ".join(tool_errors)
    return report
