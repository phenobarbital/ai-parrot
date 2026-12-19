"""File-fidelity gate for coder branches (spec G7/AC-7, design research S5)."""

from __future__ import annotations

import json
import os
import re
from typing import List

from pydantic import BaseModel, Field

from parrot.flows.dev_loop.procs import SPAWN_FAILED_RC, run_bounded
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config

#: Wall-clock cap for the banned-import ruff pass.
RUFF_TIMEOUT_S: float = 120.0

_HEADING = re.compile(r"^## Files to Create ?/ ?Modify\s*$", re.M)  # sdd/templates/task.md:33
_NEXT_HEADING = re.compile(r"^## ", re.M)
_BACKTICK_PATH = re.compile(r"`([^`\s]+)`")
_SEPARATOR_ROW = re.compile(r"^\|?[\s|:-]+\|?$")

PROTECTED_SDD_PREFIXES: tuple[str, ...] = ("sdd/tasks/", "sdd/ledger/")
"""Orchestrator-owned SDD state a coder branch may never change, declared or not (FEAT-597 AC5)."""


def is_protected_sdd_path(path: str) -> bool:
    """True when `path` lives under a `PROTECTED_SDD_PREFIXES` prefix (task files, per-spec index, id ledger, issue snapshots)."""
    return path.startswith(PROTECTED_SDD_PREFIXES)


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


def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport:
    """ok ⇔ changed ⊆ expected, and no changed `sdd/` path is undeclared or protected, and no agent configuration.

    A path under `sdd/` that the task itself declares (e.g. `sdd/WORKFLOW.md`,
    `sdd/templates/*.md`) is a normal deliverable (FEAT-597 AC4). Paths under
    `PROTECTED_SDD_PREFIXES` are orchestrator-owned state and fail even when
    declared (AC5). The same holds for host-applied agent configuration under
    `.claude/` (`is_protected_agent_config`): declaring it never lets a coder change it.
    """
    exp = set(expected)
    unexpected = [p for p in changed if p not in exp]
    sdd_touched = [p for p in changed if p.startswith("sdd/") and (p not in exp or is_protected_sdd_path(p))]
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


def import_gate_diagnostic(violations: List[str]) -> str:
    """Label `check_banned_imports` findings: ``DeliverySyntaxError:`` when every one is an unparsable file.

    Any real ban (or a ruff failure) keeps ``BannedImport:``, so the gate stays fail-closed either way.
    """
    syntax_only = bool(violations) and all(_SYNTAX_MARK in line for line in violations)
    return ("DeliverySyntaxError: " if syntax_only else "BannedImport: ") + "; ".join(violations)


async def check_banned_imports(cwd: str, changed: List[str], *, ruff_bin: str = "ruff") -> List[str]:
    """Banned-import findings (ruff TID251, `ruff.toml` banned-api) for the changed `.py` files in `cwd`.

    Returns one ``"<path>:<row>: <message>"`` line per finding; ``[]`` when clean or when
    ``changed`` holds no ``.py`` file (ruff is neither resolved nor spawned then). ``ruff_bin`` is resolved with
    ``lint.resolve_bin`` (PATH, then the interpreter's bin directory), the lookup the lint gate uses. Fails closed: an
    unresolvable ruff yields one ``"ruff: not installed ..."`` line naming the install, a spawn failure or an exit
    code >= 2 one ``"ruff: <reason>"`` line (issue:e6118efc7c50). Never raises.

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
    results: List[str] = []
    for item in findings:
        filename = os.path.relpath(item["filename"], cwd)  # noqa: ASYNC240 -- pure path arithmetic, no I/O
        row = item["location"]["row"]
        message = item["message"]
        if item.get("code") in (None, "E999", "invalid-syntax"):
            message = _SYNTAX_MARK + message
        results.append(f"{filename}:{row}: {message}")
    return results
