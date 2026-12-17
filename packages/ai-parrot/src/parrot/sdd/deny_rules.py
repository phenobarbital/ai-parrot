"""Over-broad ``Read(...)`` deny rules in Claude Code settings.

Claude Code's native sandbox applies every ``permissions.deny`` ``Read(<pattern>)`` rule as a read block. A
pattern written to protect secrets (``Read(**/credentials*)``) also hides ordinary source files of the same
name: ``redis/credentials.py`` inside the venv (``import redis`` then fails) and the repository's own
``credentials.py`` modules (which ``git status`` then reports as modified).

This module finds such rules and, when a strictly narrower equivalent exists, rewrites them. It never widens
a rule and never changes one without being asked: ``narrow_deny_rules`` is called only behind an explicit
confirmation (``parrot sdd install --fix-deny-rules``).
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from pathspec import GitIgnoreSpec
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

#: Settings files whose deny rules reach a session started in the repository (relative to the root).
REPO_SETTINGS: tuple[str, ...] = (".claude/settings.json", ".claude/settings.local.json")
#: Suffixes that make a hidden file "code": hiding one breaks imports, builds or tests.
CODE_SUFFIXES: frozenset[str] = frozenset(
    {".py", ".pyi", ".pyx", ".pxd", ".so", ".pyd", ".rs", ".ts", ".js", ".svelte", ".sh"}
)
#: Data suffixes a secrets file plausibly has; a ``name*`` rule is narrowed to ``name`` + these.
DATA_SUFFIXES: tuple[str, ...] = ("", ".json", ".y*ml", ".toml", ".ini", ".env", ".txt", ".csv")
_READ_RULE = re.compile(r"^Read\((.+)\)$")
_GLOB_CHARS = frozenset("*?[]{}!")
_GIT_TIMEOUT = 20


class DenyRuleFinding(BaseModel):
    """One ``Read(...)`` deny rule that hides files it was not written to protect."""

    settings: Path
    rule: str
    pattern: str
    tracked: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)
    replacement: list[str] | None = None

    @property
    def hides_code(self) -> bool:
        """True when an installed module or a tracked source file is hidden."""
        return bool(self.modules) or any(Path(name).suffix in CODE_SUFFIXES for name in self.tracked)

    def describe(self) -> str:
        """One-line summary: the rule, where it lives and what it hides."""
        parts: list[str] = []
        if self.tracked:
            parts.append(f"{len(self.tracked)} tracked file(s) (e.g. {', '.join(self.tracked[:2])})")
        if self.modules:
            parts.append(f"{len(self.modules)} installed module file(s) (e.g. {', '.join(self.modules[:2])})")
        return f"{self.rule} in {self.settings} hides {' and '.join(parts)}"

    def remedy(self) -> str:
        """The narrower rules to use instead, or the manual instruction when none can be derived."""
        if self.replacement:
            return f"replace it with {', '.join(self.replacement)}"
        return "narrow it by hand to the exact secret files (Claude Code rules have no exclusions)"


class _Candidates(BaseModel):
    """Files a deny rule must not hide, as absolute POSIX path strings (strings keep the scan fast)."""

    tracked: list[str] = Field(default_factory=list)
    modules: list[str] = Field(default_factory=list)


def _read_settings(path: Path) -> dict[str, Any] | None:
    """The settings object, or None when the file is absent, unreadable or not a JSON object."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _deny_list(settings: dict[str, Any]) -> list[Any]:
    """``permissions.deny`` when it is a list, else an empty list."""
    permissions = settings.get("permissions")
    deny = permissions.get("deny") if isinstance(permissions, dict) else None
    return deny if isinstance(deny, list) else []


def read_patterns(path: Path) -> list[str]:
    """Patterns of the ``Read(...)`` deny rules in one settings file, in file order."""
    settings = _read_settings(path)
    if settings is None:
        return []
    patterns: list[str] = []
    for rule in _deny_list(settings):
        match = _READ_RULE.match(rule.strip()) if isinstance(rule, str) else None
        if match:
            patterns.append(match.group(1).strip())
    return patterns


def _anchor(pattern: str, root: Path) -> tuple[Path, str]:
    """Split a Claude Code path pattern into ``(base directory, gitignore pattern)``.

    ``//p`` is absolute, ``~/p`` is under the home directory, ``/p`` and ``./p`` are anchored at the
    repository root, and a bare pattern matches at any depth below the root.
    """
    if pattern.startswith("//"):
        return Path(os.sep), pattern[1:]
    if pattern.startswith("~/"):
        return Path.home(), pattern[1:]
    if pattern.startswith("./"):
        return root, pattern[1:]
    return root, pattern


def _matches(pattern: str, root: Path, paths: list[str]) -> list[str]:
    """The members of ``paths`` that ``pattern`` hides (a matched directory hides everything below it)."""
    base, gitignore = _anchor(pattern, root)
    try:
        spec = GitIgnoreSpec.from_lines([gitignore])
    except (ValueError, TypeError) as exc:  # a pattern Claude Code accepts but gitignore cannot compile
        logger.debug("unparseable deny pattern %r: %s", pattern, exc)
        return []
    prefix = base.as_posix().rstrip("/") + "/"
    relative = [path[len(prefix):] for path in paths if path.startswith(prefix)]
    return [prefix + name for name in spec.match_files(relative)]


def _tracked_files(root: Path) -> list[str]:
    """Git-tracked files of the repository (empty outside a git checkout)."""
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            capture_output=True, text=True, check=False, timeout=_GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if result.returncode != 0:
        return []
    prefix = root.as_posix().rstrip("/") + "/"
    return [prefix + name for name in result.stdout.split("\0") if name]


def _site_packages(venv: Path) -> list[Path]:
    """The ``site-packages`` directories of a venv (POSIX and Windows layouts)."""
    found = [path for path in venv.glob("lib/python*/site-packages") if path.is_dir()]
    windows = venv / "Lib" / "site-packages"
    if windows.is_dir():
        found.append(windows)
    return found


def _module_files(venvs: list[Path]) -> list[str]:
    """Importable code files installed in the given venvs."""
    modules: list[str] = []
    for venv in venvs:
        for site in _site_packages(venv):
            for directory, _subdirs, names in os.walk(site):
                for name in names:
                    if os.path.splitext(name)[1] in CODE_SUFFIXES:
                        modules.append(f"{Path(directory).as_posix()}/{name}")
    return modules


def default_venvs(root: Path) -> list[Path]:
    """The venvs a session in ``root`` imports from: the project ``.venv`` and the running interpreter's."""
    venvs: list[Path] = []
    project = root / ".venv"
    if project.is_dir():
        venvs.append(project)
    if sys.prefix != sys.base_prefix:
        running = Path(sys.prefix)
        if all(os.path.realpath(running) != os.path.realpath(known) for known in venvs):
            venvs.append(running)
    return venvs


def _narrowed(pattern: str, root: Path, hidden: list[str]) -> list[str] | None:
    """Strictly narrower rules for a ``<dir>/name*`` pattern, or None when none can be derived.

    The trailing ``*`` is replaced by a fixed list of data suffixes, so every replacement matches a subset
    of the original; a replacement that still hides one of ``hidden`` (the files the original hides, the
    only ones a subset can hide) is dropped. Dotfile families
    (``.env*``) are left alone: their meaningful variants (``.env.production``) are not suffix-shaped.
    """
    head, _, last = pattern.rpartition("/")
    stem = last[:-1]
    if not last.endswith("*") or not stem or stem.startswith(".") or _GLOB_CHARS & set(stem):
        return None
    prefix = f"{head}/" if head or pattern.startswith("/") else ""
    kept = [
        option
        for option in (f"{prefix}{stem}{suffix}" for suffix in DATA_SUFFIXES)
        if not _matches(option, root, hidden)
    ]
    return [f"Read({option})" for option in kept] or None


def scan_deny_rules(
    root: Path, *, venvs: list[Path] | None = None, include_user: bool = True
) -> list[DenyRuleFinding]:
    """Find ``Read(...)`` deny rules that hide tracked files or installed modules.

    Args:
        root: Repository root (the primary checkout).
        venvs: Venvs whose installed modules must stay readable; default ``default_venvs(root)``.
        include_user: Also read the user-global ``~/.claude/settings.json``.

    Returns:
        One finding per offending rule, in settings-file order. Never raises for a missing or malformed
        settings file: such a file contributes no finding.
    """
    files = [root / name for name in REPO_SETTINGS]
    if include_user:
        files.append(Path.home() / ".claude" / "settings.json")
    rules = [(path, pattern) for path in files for pattern in read_patterns(path)]
    if not rules:
        return []
    candidates = _Candidates(
        tracked=_tracked_files(root),
        modules=_module_files(default_venvs(root) if venvs is None else venvs),
    )
    findings: list[DenyRuleFinding] = []
    for path, pattern in rules:
        tracked = _matches(pattern, root, candidates.tracked)
        modules = _matches(pattern, root, candidates.modules)
        if not tracked and not modules:
            continue
        findings.append(DenyRuleFinding(
            settings=path,
            rule=f"Read({pattern})",
            pattern=pattern,
            tracked=sorted(Path(item).relative_to(root).as_posix() for item in tracked),
            modules=sorted(_short_module(item) for item in modules),
            replacement=_narrowed(pattern, root, tracked + modules),
        ))
    return findings


def _short_module(path: str) -> str:
    """Path of a module file below its ``site-packages`` directory."""
    return path.rpartition("/site-packages/")[2]


def narrow_deny_rules(root: Path, findings: list[DenyRuleFinding]) -> list[str]:
    """Replace each fixable finding's rule with its narrower equivalents, inside the repository only.

    A user-global settings file is never written: its findings are returned as warnings. The file is
    rewritten atomically by the installer's JSON writer, keeping every other key and rule in place.

    Args:
        root: Repository root; only settings files below it are modified.
        findings: Findings from ``scan_deny_rules``.

    Returns:
        Action log; lines that changed nothing start with ``warning:``.
    """
    from parrot.sdd.installer import _write_json_object

    actions: list[str] = []
    for finding in findings:
        try:
            shown = finding.settings.relative_to(root).as_posix()
        except ValueError:
            actions.append(f"warning: {finding.rule} in {finding.settings} is outside the repository — "
                           f"{finding.remedy()} yourself")
            continue
        if not finding.replacement:
            actions.append(f"warning: {finding.rule} in {shown} has no safe narrower form — {finding.remedy()}")
            continue
        settings = _read_settings(finding.settings)
        deny = _deny_list(settings) if settings is not None else []
        positions = [i for i, rule in enumerate(deny) if isinstance(rule, str) and rule.strip() == finding.rule]
        if not positions:
            actions.append(f"warning: {finding.rule} is no longer in {shown} — nothing changed")
            continue
        first = positions[0]
        fresh = [rule for rule in finding.replacement if rule not in deny]
        deny[first:first + 1] = fresh
        for index in reversed([i + len(fresh) - 1 for i in positions[1:]]):
            del deny[index]
        _write_json_object(finding.settings, settings)
        actions.append(f"{shown} — {finding.rule} narrowed to {', '.join(finding.replacement)}")
    return actions
