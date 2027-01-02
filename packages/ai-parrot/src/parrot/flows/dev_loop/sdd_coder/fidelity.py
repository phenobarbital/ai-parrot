"""File-fidelity gate for coder branches (spec G7/AC-7, design research S5)."""

from __future__ import annotations

import ast
import asyncio
import json
import os
import posixpath
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from pydantic import BaseModel, Field

from parrot.flows.dev_loop.procs import SPAWN_FAILED_RC, run_bounded
from parrot.flows.dev_loop.protected_paths import STANDING_PREFIX, is_protected_agent_config

#: Wall-clock cap for the banned-import ruff pass.
RUFF_TIMEOUT_S: float = 120.0

_HEADING = re.compile(r"^## Files to Create ?/ ?Modify\s*$", re.M)  # sdd/templates/task.md:33
_NEXT_HEADING = re.compile(r"^## ", re.M)
_BACKTICK_PATH = re.compile(r"`([^`\s]+)`")
_SEPARATOR_ROW = re.compile(r"^\|?[\s|:-]+\|?$")

PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/", STANDING_PREFIX)
"""Orchestrator-owned SDD state and the owner-controlled standing store a coder branch may never change, declared or not (FEAT-597 AC5)."""


def is_protected_sdd_path(path: str) -> bool:
    """Identify orchestrator state and the standing directory, including its root.

    Args:
        path: Repository-relative path, as git prints it.

    Returns:
        True when `path` lives under a `PROTECTED_SDD_PREFIXES` prefix (task files, per-spec index, id ledger,
        issue snapshots, standing notes) or is the standing directory itself.
    """
    return path == STANDING_PREFIX.rstrip("/") or path.startswith(PROTECTED_SDD_PREFIXES)


#: Placeholder token for numbered migrations (e.g., ``migrations/<NNN>_name.sql``).
PATH_PLACEHOLDER_TOKEN: str = "<NNN>"


def has_path_placeholder(path: str) -> bool:
    """Return True when ``path`` contains the literal ``<NNN>`` token."""
    return PATH_PLACEHOLDER_TOKEN in path


def validate_path_placeholder(path: str) -> Optional[str]:
    """Validate ``<NNN>`` placement: allowed at most once, in the file name only.

    Returns:
        ``None`` when valid (including paths without ``<NNN>``), else an error message.
    """
    if PATH_PLACEHOLDER_TOKEN not in path:
        return None
    parent, filename = posixpath.split(path)
    # Reject <NNN> in directory components
    if PATH_PLACEHOLDER_TOKEN in parent:
        return f"<NNN> in directory component: {parent}"
    # Reject multiple <NNN> tokens in filename
    if filename.count(PATH_PLACEHOLDER_TOKEN) > 1:
        return f"multiple <NNN> tokens in filename: {filename}"
    return None


def _compile_placeholder(declared: str) -> Optional[Tuple[str, re.Pattern[str]]]:
    """Compile a valid placeholder declaration into ``(parent_dir, filename_pattern)``, or ``None``."""
    if not has_path_placeholder(declared):
        return None
    if validate_path_placeholder(declared) is not None:
        return None
    parent, filename = posixpath.split(declared)
    # Split filename around <NNN>
    parts = filename.split(PATH_PLACEHOLDER_TOKEN, 1)
    before, after = parts[0], parts[1]
    # Escape literal parts and build pattern matching [0-9]+ with re.ASCII
    pattern_str = "^" + re.escape(before) + r"[0-9]+" + re.escape(after) + "$"
    pattern = re.compile(pattern_str, re.ASCII)
    return parent, pattern


def matches_declared_path(declared: str, candidate: str) -> bool:
    """Return True when concrete ``candidate`` matches ``declared``."""
    compiled = _compile_placeholder(declared)
    if compiled is None:
        # Exact match for non-placeholder declarations
        return declared == candidate
    parent, pattern = compiled
    cand_parent, cand_filename = posixpath.split(candidate)
    # Parent directories must match exactly
    if parent != cand_parent:
        return False
    # Filename must match the pattern (ASCII digits only)
    return pattern.fullmatch(cand_filename) is not None


def _candidate_matches_pattern(candidate: str, parent: str, pattern: re.Pattern[str]) -> bool:
    """Check if a candidate path matches a placeholder pattern."""
    cand_parent, cand_filename = posixpath.split(candidate)
    if parent != cand_parent:
        return False
    return pattern.fullmatch(cand_filename) is not None


def _find_augmenting_path(
    placeholder_idx: int,
    placeholder_patterns: List[Tuple[str, re.Pattern[str]]],
    remaining_candidates: List[str],
    candidate_matches: List[Optional[int]],
    seen: List[bool],
) -> bool:
    """DFS to find augmenting path for bipartite matching (placeholder -> candidate)."""
    for cand_idx, matched_placeholder in enumerate(candidate_matches):
        # Check if this candidate matches the current placeholder pattern
        parent, pattern = placeholder_patterns[placeholder_idx]
        if not _candidate_matches_pattern(remaining_candidates[cand_idx], parent, pattern):
            continue
        # Try to match this candidate
        if matched_placeholder is None:
            # Candidate is free, match it
            candidate_matches[cand_idx] = placeholder_idx
            return True
        if seen[matched_placeholder]:
            continue
        seen[matched_placeholder] = True
        # Try to reassign the placeholder currently matched to this candidate
        if _find_augmenting_path(
            matched_placeholder, placeholder_patterns, remaining_candidates, candidate_matches, seen
        ):
            candidate_matches[cand_idx] = placeholder_idx
            return True
    return False


def match_declared_paths(expected: Sequence[str], candidates: Sequence[str]) -> Dict[str, str]:
    """Match unique ``candidates`` against ``expected`` (exact wins; 1-to-1 per placeholder)."""
    # Partition into exact and placeholder declarations
    exact_decls: List[str] = []
    placeholder_decls: List[str] = []
    for path in expected:
        if has_path_placeholder(path) and validate_path_placeholder(path) is None:
            placeholder_decls.append(path)
        else:
            exact_decls.append(path)

    # Build result: map matched candidate -> declaration
    matched: Dict[str, str] = {}
    used_candidates: set[str] = set()

    # Exact matches first (AC 4: exact wins over placeholder)
    for decl in exact_decls:
        for cand in candidates:
            if cand in used_candidates:
                continue
            if matches_declared_path(decl, cand):
                matched[cand] = decl
                used_candidates.add(cand)
                break

    # Build placeholder patterns
    placeholder_patterns: List[Tuple[str, re.Pattern[str]]] = []
    for decl in placeholder_decls:
        compiled = _compile_placeholder(decl)
        if compiled:
            placeholder_patterns.append(compiled)

    # Get remaining unmatched candidates
    remaining_candidates = [c for c in candidates if c not in used_candidates]

    # 1-to-1 matching using augmenting path algorithm (AC 3: each placeholder matches at most one)
    # candidate_matches[i] = index of placeholder matched to remaining_candidates[i], or None
    candidate_matches: List[Optional[int]] = [None] * len(remaining_candidates)

    for p_idx in range(len(placeholder_patterns)):
        seen = [False] * len(placeholder_patterns)
        _find_augmenting_path(p_idx, placeholder_patterns, remaining_candidates, candidate_matches, seen)

    # Build matches from candidate_matches
    for cand_idx, p_idx in enumerate(candidate_matches):
        if p_idx is not None:
            cand = remaining_candidates[cand_idx]
            decl = placeholder_decls[p_idx]
            matched[cand] = decl

    return matched


def partition_declared_paths(declared: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Split ``declared`` into ``(exact_paths, placeholder_paths)`` preserving order."""
    exact: List[str] = []
    placeholders: List[str] = []
    for path in declared:
        (placeholders if has_path_placeholder(path) else exact).append(path)
    return exact, placeholders


def is_declared_path(path: str, declared: Sequence[str]) -> bool:
    """Return True when concrete ``path`` matches any entry in ``declared``."""
    return any(matches_declared_path(entry, path) for entry in declared)


class FidelityReport(BaseModel):
    """Result of comparing a task's declared files against what a coder branch actually changed."""

    ok: bool
    expected: List[str] = Field(default_factory=list)
    changed: List[str] = Field(default_factory=list)
    unexpected: List[str] = Field(default_factory=list)
    sdd_touched: List[str] = Field(default_factory=list)
    host_protected: List[str] = Field(default_factory=list)


def parse_task_files(task_md: str) -> List[str]:
    """Paths listed under '## Files to Create / Modify' — first backticked token of each table row or bullet."""
    m = _HEADING.search(task_md)
    if not m:
        return []
    body = task_md[m.end() :]
    n = _NEXT_HEADING.search(body)
    body = body[: n.start()] if n else body

    paths: List[str] = []
    seen: set[str] = set()
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or not line.startswith(("|", "-")):
            continue
        if _SEPARATOR_ROW.match(line):
            continue
        match = _BACKTICK_PATH.search(line)
        if not match:
            continue
        path = match.group(1)
        if path not in seen:
            seen.add(path)
            paths.append(path)
    return paths


def task_files_for_brief(brief: BaseModel, cwd: str) -> list[str]:
    """Return the paths declared by the task file of `brief`, read from inside `cwd`.

    Args:
        brief: A coder brief; only its optional `task_file` attribute is read.
        cwd: The checkout that `task_file` is relative to.

    Returns:
        `parse_task_files` over `<cwd>/<brief.task_file>`, or ``[]`` when `brief` has no `task_file`, `cwd`
        is empty, the resolved path (symlinks followed) leaves `cwd`, or the file cannot be read.
    """
    task_file = getattr(brief, "task_file", "")
    if not task_file or not cwd:
        return []
    try:
        root = Path(cwd).resolve()
        path = (root / task_file).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return []
        text = path.read_text(encoding="utf-8")
    except (OSError, RuntimeError, ValueError):  # RuntimeError: symlink loop before Python 3.13
        return []
    return parse_task_files(text)


def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:
    """ok ⇔ changed matches expected (exact-first, 1-to-1 per `<NNN>`), and no protected sdd/ or agent config.

    A path under `sdd/` that the task itself declares (e.g. `sdd/WORKFLOW.md`,
    `sdd/templates/*.md`) is a normal deliverable (FEAT-597 AC4). Paths under
    `PROTECTED_SDD_PREFIXES` are orchestrator-owned state and fail even when
    declared (AC5). The same holds for host-applied agent configuration under
    `.claude/` (`is_protected_agent_config`): declaring it never lets a coder change it.

    `<NNN>` placeholders match ASCII digit sequences only (e.g., `migrations/<NNN>_name.sql`
    matches `migrations/201_name.sql`). Exact declarations match first and never consume
    placeholder slots. Each placeholder matches at most one changed file (1-to-1).
    """
    matched = match_declared_paths(expected, changed)
    unexpected = [p for p in changed if p not in matched]
    sdd_touched = [p for p in changed if p.startswith("sdd/") and (p not in matched or is_protected_sdd_path(p))]
    host_protected = [p for p in changed if is_protected_agent_config(p)]
    return FidelityReport(
        ok=not unexpected and not sdd_touched and not host_protected,
        expected=list(expected),
        changed=list(changed),
        unexpected=unexpected,
        sdd_touched=sdd_touched,
        host_protected=host_protected,
    )


_SYNTAX_MARK = "invalid syntax: "
_HUNK = re.compile(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", re.M)
_BARE_CR = re.compile(rb"\r(?!\n)")


def import_gate_diagnostic(violations: List[str]) -> str:
    """Label `check_banned_imports` findings: ``DeliverySyntaxError:`` when every one is an unparsable file.

    Any real ban (or a ruff failure) keeps ``BannedImport:``, so the gate stays fail-closed either way.
    """
    syntax_only = bool(violations) and all(_SYNTAX_MARK in line for line in violations)
    return ("DeliverySyntaxError: " if syntax_only else "BannedImport: ") + "; ".join(violations)


async def _added_rows(cwd: str, merge_base: str, path: str) -> Optional[Set[int]]:
    """Rows of the working copy of ``path`` that are added since ``merge_base``; ``None`` when unknown.

    ``None`` covers a file absent from ``merge_base`` (new or moved: every row is the delivery's), a failed git
    call and a bare carriage return, which ruff counts as a line break and git does not.
    """
    rc, _out, _err = await run_bounded(["git", "cat-file", "-e", f"{merge_base}:{path}"], cwd=cwd)
    if rc != 0:
        return None
    try:
        content = await asyncio.to_thread((Path(cwd) / path).read_bytes)
    except OSError:
        return None
    if _BARE_CR.search(content):
        return None
    # `--text --no-textconv`: a `.gitattributes` entry must not be able to hide the added lines.
    argv = ["git", "diff", "--unified=0", "--text", "--no-textconv", "--no-ext-diff", "--no-renames", "--no-color"]
    rc, out, _err = await run_bounded([*argv, merge_base, "--", f":(literal){path}"], cwd=cwd)
    if rc != 0:
        return None
    rows: Set[int] = set()
    for hunk in _HUNK.finditer(out):
        start, count = int(hunk.group(1)), int(hunk.group(2) or 1)
        rows.update(range(start, start + count))
    return rows


def _import_spans(path: Path) -> List[Tuple[int, int]]:
    """First and last row of every import statement in ``path``; ``[]`` when it cannot be parsed."""
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return []
    return [(n.lineno, n.end_lineno or n.lineno) for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]


async def check_banned_imports(
    cwd: str, changed: List[str], *, base: Optional[str] = None, ruff_bin: str = "ruff"
) -> List[str]:
    """Banned-import findings (ruff TID251, `ruff.toml` banned-api) for the changed `.py` files in `cwd`.

    Returns one ``"<path>:<row>: <message>"`` line per finding; ``[]`` when clean or when
    ``changed`` holds no ``.py`` file (ruff is neither resolved nor spawned then). ``ruff_bin`` is resolved with
    ``lint.resolve_bin`` (PATH, then the interpreter's bin directory), the lookup the lint gate uses. Fails closed: an
    unresolvable ruff yields one ``"ruff: not installed ..."`` line naming the install, a spawn failure or an exit
    code >= 2 one ``"ruff: <reason>"`` line (issue:e6118efc7c50). Never raises.

    With ``base``, a ban is reported only when its statement holds a line added since ``git merge-base base HEAD``,
    so an import already on the base does not reject a delivery that edits elsewhere in the file. A whole
    import statement counts, so changing the module of a multi-line ``from ... import (...)`` is caught. Syntax
    errors, new or moved files and anything git cannot answer are still reported in full. Without ``base``
    every finding in the changed files is reported.

    ``--ignore-noqa`` is deliberate (spec G5: "a deterministic backstop that does not depend
    on any model reading anything"): without it, a bare ``# noqa: TID251`` comment silently
    defeats this gate — the same comment a coder might add while blanket-suppressing lint
    noise, or use deliberately to sneak a banned import past the merge boundary.
    """
    py_files = [p for p in changed if p.endswith(".py")]
    if not py_files:
        return []
    from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin  # lazy: keeps the module-level imports unchanged

    resolved = resolve_bin(ruff_bin)
    if resolved is None:
        return [
            "ruff: not installed (not on PATH nor next to the Python interpreter); the merge gate needs it for the "
            "TID251 banned-import check: uv pip install 'ruff>=0.4' into the environment that runs parrot-sdd-coder"
        ]
    rc, out, err = await run_bounded(
        [
            resolved,
            "check",
            "--select",
            "TID251",
            "--no-fix",
            "--ignore-noqa",
            "--output-format",
            "json",
            *py_files,
        ],
        cwd=cwd,
        timeout_s=RUFF_TIMEOUT_S,
    )
    if rc == SPAWN_FAILED_RC:
        return [f"ruff: {err}"]
    if rc not in (0, 1):
        return [f"ruff: exit {rc}: {err.strip()}"]
    # Parse JSON output
    try:
        findings = json.loads(out or "[]")
    except json.JSONDecodeError:
        return ["ruff: unparseable output"]
    merge_base = ""
    if base is not None:
        rc, out, _err = await run_bounded(["git", "merge-base", base, "HEAD"], cwd=cwd)
        merge_base = out.strip() if rc == 0 else ""
    added: Dict[str, Optional[Set[int]]] = {}
    spans: Dict[str, List[Tuple[int, int]]] = {}
    results: List[str] = []
    for item in findings:
        filename = os.path.relpath(item["filename"], cwd)  # noqa: ASYNC240 -- pure path arithmetic, no I/O
        row = item["location"]["row"]
        message = item["message"]
        if item.get("code") in (None, "E999", "invalid-syntax"):
            message = _SYNTAX_MARK + message
        elif merge_base:
            if filename not in added:
                added[filename] = await _added_rows(cwd, merge_base, filename)
                spans[filename] = await asyncio.to_thread(_import_spans, Path(cwd) / filename)
            rows = added[filename]
            if rows is not None:
                last = (item.get("end_location") or {}).get("row", row)
                first, last = next(((a, b) for a, b in spans[filename] if a <= row <= b), (row, last))
                if rows.isdisjoint(range(first, last + 1)):
                    continue
        results.append(f"{filename}:{row}: {message}")
    return results
