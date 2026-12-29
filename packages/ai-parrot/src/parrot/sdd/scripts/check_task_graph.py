"""``check_task_graph.py`` — deterministic lint for a per-spec task graph.

``depends_on`` is the ONLY thing that orders tasks; ``parallel: false`` marks a
task as *exclusive* (never dispatched alongside another task). Both are written
by an LLM in ``/sdd-task``, which is how querysource FEAT-147 shipped 18 tasks
chained 1→2→…→18 with one copy-pasted rationale, so the sdd-coder engine ran a
parallelizable feature strictly in series. This script checks the graph against
what the task files actually declare, instead of trusting the prose:

Errors (exit 1):
  * ``unknown-dependency`` — a ``depends_on`` id that is not in the index.
  * ``cycle`` — the ``depends_on`` graph has a cycle.
  * ``file-overlap`` — two tasks declare the same file and neither depends
    (transitively) on the other, so they could run concurrently and conflict.
  * ``missing-validation-commands`` — a task has no ``## Validation Commands``
    section (error only when the index header declares
    ``"validation_contract": "required"``; warning otherwise — FEAT-563).
  * ``broad-validation-command`` — a task's validation command is an
    over-broad ``pytest`` invocation (FEAT-563).
  * ``directory-validation-target`` — a task's validation command targets an
    existing directory instead of a file or node id (FEAT-563).
  * ``non-pytest-validation-command`` — no registered test runner (pytest, vitest,
    cargo, parrot-e2e or a ``.parrot/test_runners.toml`` extension) recognises a
    task's declared validation command (e.g. ``true`` or ``ruff check .``); it is
    silently invisible to ``select_tests.py``'s declared-command handling, so
    the task effectively has no enforced test coverage (FEAT-563). A warning
    instead when ``sdd/config.json`` sets ``test_command`` (FEAT-633 rev 0.8 C29):
    that repository runs its own command instead of ``select_tests``, so a
    command no runner recognises (``go test ./...``, ``make test``) is acceptable there.
  * ``test-contract-malformed`` — the index header's cached ``test_contract``
    cannot be validated (FEAT-699).
  * ``test-contract-operand-missing`` — a ``test_contract`` test operand does
    not exist and no task in the index declares it (FEAT-699).
  * ``test-contract-real-llm`` — a ``test_contract`` test operand is under a
    ``real_llm`` directory (FEAT-699).
  * ``host-protected-target`` — a task declares host-applied agent configuration
    as a write target. Reference host edits in the implementation blueprint.
  * ``invalid-path-placeholder`` — a declared path uses ``<NNN>`` in a directory
    component or more than once in the file name (FEAT-1085).
  * ``validation-path-placeholder`` / ``test-contract-placeholder`` — a validation
    command or ``test_contract`` operand contains the literal ``<NNN>`` (FEAT-1085).

Warnings (exit 0):
  * ``parallel-placeholder-collision`` — two independent, non-exclusive tasks
    declare ``<NNN>`` files in the same directory, so both could take the same
    number (FEAT-1085).
  * ``unjustified-edge`` — B depends on A, but they share no file, B's task
    file never references a file A declares (by path or dotted module), and
    B's ``parallelism_notes`` do not name A.
  * ``possible-missing-dependency`` — B references a file A creates, yet B does
    not depend on A, and B's ``parallelism_notes`` do not name A (a note that
    names A is the author arguing the non-edge, e.g. "mentions it in prose only").
  * ``duplicate-notes`` — the same ``parallelism_notes`` on 3+ tasks.
  * ``exclusive-without-notes`` — ``parallel: false`` with no named resource.
  * ``legacy-semantics`` — the header lacks ``"parallel_semantics":
    "exclusive"``, so the engine ignores every ``parallel`` flag.
  * ``missing-validation-commands`` — see above; warning when the header does
    not declare ``"validation_contract": "required"`` (legacy indexes).
  * ``validation-path-unknown`` — a validation command's operand neither
    exists under ``root`` nor is declared in the task's own
    ``## Files to Create / Modify`` (FEAT-563).
  * ``test-contract-task-tests-uncovered`` — a task validation test file is
    absent from the ``test_contract`` operands (FEAT-699).

Usage:
    python -m scripts.sdd.check_task_graph sdd/tasks/index/<feature>.json [--root .] [--json]
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path, PurePosixPath

from pydantic import BaseModel, Field

from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder, is_declared_path, validate_path_placeholder
from parrot.sdd.config import SddConfigError, load_sdd_config
from parrot.sdd.scripts.check_spec_criteria import CriteriaReport, canonical_id, parse_criteria
from parrot.sdd.scripts.check_spec_ladder import _mask_fences

PARALLEL_SEMANTICS = "exclusive"
VALIDATION_CONTRACT = "required"
_KERNEL_DIR = Path(__file__).resolve().parents[2] / "flows" / "dev_loop"

_HEADING = re.compile(r"^## Files to Create ?/ ?Modify\s*$", re.M)
_NEXT_HEADING = re.compile(r"^## ", re.M)
_BACKTICK_PATH = re.compile(r"`([^`\s]+)`")
_SEPARATOR_ROW = re.compile(r"^\|?[\s|:-]+\|?$")
_CREATE = re.compile(r"\bcreate\b", re.I)
_ACCEPTANCE_HEADING = re.compile(r"^## Acceptance Criteria[ \t]*$", re.M)
_ACCEPTANCE_END = re.compile(r"^#{1,2}[ \t]+", re.M)
_COVERS = re.compile(r"^Covers:[ \t]*(.*)$", re.M)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


class Finding(BaseModel):
    """One graph problem."""

    level: str  # "error" | "warning"
    code: str
    tasks: list[str] = Field(default_factory=list)
    message: str


class GraphReport(BaseModel):
    """Result of checking one per-spec index."""

    index: str
    task_count: int
    waves: list[list[str]] = Field(default_factory=list)
    exclusive: list[str] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        """Findings that fail the check."""
        return [f for f in self.findings if f.level == "error"]


class CoverageReport(BaseModel):
    """Acceptance policy, parsed criteria, their owners and graph findings."""

    model_config = {"strict": True, "extra": "forbid"}

    policy: str = Field(default="legacy", pattern=r"^(legacy|required|skipped|invalid)$")
    criteria: CriteriaReport = Field(default_factory=CriteriaReport)
    owners: dict[str, list[str]] = Field(default_factory=dict)
    findings: list[Finding] = Field(default_factory=list)

    @property
    def digest(self) -> str | None:
        """Return the fingerprint of the current valid criteria, when available."""
        return self.criteria.digest

    @property
    def invalid(self) -> bool:
        """Whether the mapping has a blocking defect other than staleness or absent owners."""
        return any(
            finding.level == "error" and finding.code not in {"criterion-uncovered", "criteria-stale"}
            for finding in self.findings
        )

    @property
    def stale(self) -> bool:
        """Whether the required digest differs from the current valid criteria."""
        return any(f.level == "error" and f.code == "criteria-stale" for f in self.findings)


class _Task(BaseModel):
    id: str
    depends_on: list[str] = Field(default_factory=list)
    parallel: bool = True
    notes: str = ""
    text: str = ""
    files: dict[str, bool] = Field(default_factory=dict)  # path -> is CREATE


def parse_declared_files(task_md: str) -> dict[str, bool]:
    """Map each path under '## Files to Create / Modify' to whether its row says CREATE.

    Args:
        task_md: The task markdown.

    Returns:
        ``{path: is_create}`` in declaration order.
    """
    m = _HEADING.search(task_md)
    if not m:
        return {}
    body = task_md[m.end() :]
    n = _NEXT_HEADING.search(body)
    body = body[: n.start()] if n else body
    files: dict[str, bool] = {}
    for raw in body.splitlines():
        line = raw.strip()
        if not line.startswith(("|", "-")) or _SEPARATOR_ROW.match(line):
            continue
        match = _BACKTICK_PATH.search(line)
        if match and match.group(1) not in files:
            files[match.group(1)] = bool(_CREATE.search(line[match.end() :]))
    return files


def module_of(path: str) -> str | None:
    """Dotted import path of a ``.py`` file (src-layout aware), or None when too generic to match."""
    p = PurePosixPath(path)
    if p.suffix != ".py":
        return None
    parts = list(p.with_suffix("").parts)
    if "src" in parts:
        parts = parts[parts.index("src") + 1 :]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if len(parts) >= 2 else None


def _references(text: str, path: str) -> bool:
    if path in text:
        return True
    module = module_of(path)
    return bool(module and re.search(rf"(?<![\w.]){re.escape(module)}(?![\w])", text))


def _contained_path(root: Path, raw: object) -> Path:
    """Resolve a repository-relative path without accepting traversal or escaping symlinks."""
    if not isinstance(raw, str) or not raw.strip() or "\0" in raw or "\\" in raw or re.match(r"^[A-Za-z]:", raw):
        raise ValueError("expected a repository-relative path")
    path = PurePosixPath(raw)
    if path.is_absolute() or not path.parts or ".." in path.parts:
        raise ValueError("expected a repository-relative path without traversal")
    resolved = (root / path).resolve()
    if resolved == root or not resolved.is_relative_to(root):
        raise ValueError("path must stay inside the worktree")
    return resolved


def _read_task_text(root: Path, file: object) -> str:
    """Read task prose for graph checks, including the existing moved-task fallback."""
    if not isinstance(file, str):
        return ""
    try:
        target = _contained_path(root, file)
    except (ValueError, OSError, RuntimeError):
        return ""
    name = PurePosixPath(file).name
    for candidate in (target, f"sdd/tasks/active/{name}", f"sdd/tasks/completed/{name}"):
        try:
            path = candidate if isinstance(candidate, Path) else _contained_path(root, candidate)
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except (ValueError, OSError, RuntimeError):
            continue
    return ""


def _placeholder_dirs(paths: set[str]) -> set[str]:
    """Parent directories of the validly placed ``<NNN>`` declarations in ``paths``."""
    return {
        PurePosixPath(path).parent.as_posix()
        for path in paths
        if has_path_placeholder(path) and validate_path_placeholder(path) is None
    }


def _ancestors(tasks: dict[str, _Task]) -> dict[str, set[str]]:
    """Transitive ``depends_on`` closure per task (unknown ids and cycles tolerated)."""
    memo: dict[str, set[str]] = {}

    def visit(tid: str, stack: frozenset[str]) -> set[str]:
        if tid in memo:
            return memo[tid]
        acc: set[str] = set()
        for dep in tasks[tid].depends_on:
            if dep in tasks and dep not in stack:
                acc.add(dep)
                acc |= visit(dep, stack | {dep})
        memo[tid] = acc
        return acc

    for tid in tasks:
        visit(tid, frozenset({tid}))
    return memo


def _waves(tasks: dict[str, _Task]) -> tuple[list[list[str]], list[str]]:
    """Kahn levels; returns (waves, ids stuck in a cycle)."""
    remaining = {tid: {d for d in t.depends_on if d in tasks} for tid, t in tasks.items()}
    waves: list[list[str]] = []
    while remaining:
        ready = sorted(tid for tid, deps in remaining.items() if not deps)
        if not ready:
            return waves, sorted(remaining)
        waves.append(ready)
        for tid in ready:
            del remaining[tid]
        for deps in remaining.values():
            deps.difference_update(ready)
    return waves, []


def _load_contract():
    """Import ``test_scope.contract`` by path (top-level name), never via ``parrot``.

    Returns:
        The ``test_scope.contract`` module.
    """
    import importlib
    import sys

    if str(_KERNEL_DIR) not in sys.path:
        sys.path.insert(0, str(_KERNEL_DIR))
    return importlib.import_module("test_scope.contract")


def _load_registry_module():
    """Import ``test_scope.runners.registry`` by path, never via ``parrot``."""
    import importlib

    _load_contract()
    return importlib.import_module("test_scope.runners.registry")


def _pytest_targets(argv: list[str]) -> list[str]:
    """Pytest path operands via the kernel's pytest adapter, ``::node`` suffix stripped."""
    adapter = _load_registry_module().RunnerRegistry({}, {}).adapter_for_kind("pytest")
    return [operand.split("::", 1)[0] for operand in adapter.operands(argv) or []]


def _isolated_extension_errors(root: Path) -> list[str]:
    """Re-check every configured extension adapter under an isolated (``-I``) interpreter.

    Args:
        root: Repository root holding ``.parrot/test_runners.toml``.

    Returns:
        One message per extension that cannot be imported and constructed.
    """
    import subprocess
    import sys
    import tomllib

    registry_mod = _load_registry_module()
    path = root / registry_mod.CONFIG_PATH
    if not path.is_file():
        return []
    try:
        extensions = tomllib.loads(path.read_text(encoding="utf-8")).get("extensions", {})
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return []  # the registry loader reports the invalid TOML itself
    if not isinstance(extensions, dict):
        return []
    errors: list[str] = []
    probe = "import importlib,sys;m,c=sys.argv[1].split(':',1);getattr(importlib.import_module(m),c)()"
    for kind, target in extensions.items():
        if not isinstance(target, str) or target.count(":") != 1:
            errors.append(f"extension {kind!r} must be 'module:Class'")
            continue
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-c", probe, target],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            errors.append(f"extension {kind!r} ({target}) could not be checked: {exc}")
            continue
        if proc.returncode != 0:
            last = (proc.stderr.strip().splitlines() or ["import failed"])[-1]
            errors.append(f"extension {kind!r} ({target}) fails under isolated python: {last}")
    return errors


def _validation_registry(root: Path):
    """Runner registry for ``root``; an unreadable ``.parrot/test_runners.toml`` falls back to the built-ins.

    The TOML's own problems are reported once by the test-contract check (``test-contract-settings-invalid``
    / ``test-contract-extension-invalid``), so this helper never duplicates them.

    Args:
        root: Repository root holding the optional ``.parrot/test_runners.toml``.

    Returns:
        A ``RunnerRegistry`` — the configured one, or an empty (built-ins only) one.
    """
    registry_mod = _load_registry_module()
    try:
        return registry_mod.load_registry(root)
    except ValueError:
        return registry_mod.RunnerRegistry({}, {})


def _check_validation_contract(
    tasks: dict[str, _Task], root: Path, required: bool, test_command: str | None = None
) -> list[Finding]:
    """Emit the validation-contract findings for every task.

    A declared command is accepted when any registered runner recognises it (built-ins: pytest, vitest,
    cargo, parrot-e2e; extensions from ``.parrot/test_runners.toml``), so the gate works for non-Python
    repositories. Over-broad commands are rejected for every runner; the path checks apply to pytest only
    (its operands are files or node ids — vitest filters and cargo test names are not paths). A command no
    runner recognises is an error, or a warning when ``sdd/config.json`` sets ``test_command`` (FEAT-633 rev 0.8
    C29): that command runs instead of ``select_tests``, so the declared one is never selected anyway.

    Args:
        tasks: Parsed tasks (``text`` and ``files`` populated).
        root: Repository root for existence checks and registry loading.
        required: True when the index header declares ``"validation_contract": "required"``.
        test_command: ``sdd/config.json`` ``test_command``; when set, a non-pytest command is a warning.

    Returns:
        Findings: missing-validation-commands, non-pytest-validation-command (no runner recognises it),
        broad-validation-command, directory-validation-target, validation-path-unknown,
        validation-path-placeholder.
    """
    contract = _load_contract()
    registry_mod = _load_registry_module()
    registry = _validation_registry(root)
    builtins = ", ".join(registry_mod.BUILTIN_MODULES)
    findings: list[Finding] = []
    for tid, task in tasks.items():
        if not task.text:
            continue
        commands = contract.parse_validation_commands(task.text)
        if not commands:
            findings.append(
                Finding(
                    level="error" if required else "warning",
                    code="missing-validation-commands",
                    tasks=[tid],
                    message=f"{tid} has no '## Validation Commands' section",
                )
            )
            continue
        for declared in commands:
            argv = registry.normalize(declared)
            adapter = registry.adapter_for_argv(argv)
            if adapter is None:
                if test_command:
                    message = (
                        f"{tid}: no registered test runner recognises the validation command; accepted because "
                        f"sdd/config.json sets test_command ({test_command!r}), which runs instead of select_tests: "
                        f"{' '.join(declared)}"
                    )
                else:
                    message = (
                        f"{tid}: no registered test runner recognises the validation command "
                        f"(built-ins: {builtins}; declare others under [extensions] in "
                        f".parrot/test_runners.toml, or set test_command in sdd/config.json), "
                        f"so select_tests.py would never run it: {' '.join(declared)}"
                    )
                findings.append(
                    Finding(
                        level="warning" if test_command else "error",
                        code="non-pytest-validation-command",
                        tasks=[tid],
                        message=message,
                    )
                )
                continue
            if adapter.is_broad(argv, worktree=root):
                findings.append(
                    Finding(
                        level="error",
                        code="broad-validation-command",
                        tasks=[tid],
                        message=f"{tid}: over-broad validation command: {' '.join(declared)}",
                    )
                )
                continue
            if adapter.kind != "pytest":
                continue
            for operand in _pytest_targets(argv):
                if has_path_placeholder(operand):
                    findings.append(
                        Finding(
                            level="error",
                            code="validation-path-placeholder",
                            tasks=[tid],
                            message=f"{tid}: validation command contains a literal <NNN>: {operand}",
                        )
                    )
                    continue
                candidate = root / operand
                if candidate.is_dir():
                    findings.append(
                        Finding(
                            level="error",
                            code="directory-validation-target",
                            tasks=[tid],
                            message=f"{tid}: validation command targets a directory: {operand}",
                        )
                    )
                elif not candidate.exists() and not is_declared_path(operand, list(task.files)):
                    findings.append(
                        Finding(
                            level="warning",
                            code="validation-path-unknown",
                            tasks=[tid],
                            message=f"{tid}: validation path neither exists nor is declared: {operand}",
                        )
                    )
    return findings


def _check_test_contract(data: dict, root: Path, tasks: dict[str, _Task]) -> list[Finding]:
    """Lint the per-spec index header's cached ``test_contract`` against the runner registry.

    The registry (built-ins merged with ``.parrot/test_runners.toml`` under ``root``) and the
    kernel contract loader are the single source of truth: no runner parsing is duplicated here.

    Args:
        data: The parsed index JSON (header and tasks).
        root: Repository root for existence checks and registry loading.
        tasks: Parsed tasks (``text`` and ``files`` populated).

    Returns:
        Findings: test-contract-malformed, test-contract-unknown-runner, test-contract-tier-forbidden,
        test-contract-settings-invalid, test-contract-extension-invalid, test-contract-operand-missing,
        test-contract-real-llm, test-contract-placeholder, test-contract-task-tests-uncovered,
        validation-command-unrecognised.
    """
    contract_mod = _load_contract()
    registry_mod = _load_registry_module()
    findings: list[Finding] = []

    for message in _isolated_extension_errors(root):
        findings.append(Finding(level="error", code="test-contract-extension-invalid", message=message))
    try:
        registry = registry_mod.load_registry(root)
    except ValueError as exc:
        text = str(exc)
        code = "test-contract-extension-invalid" if "extension" in text else "test-contract-settings-invalid"
        already_reported = code == "test-contract-extension-invalid" and bool(findings)
        if not already_reported:
            findings.append(Finding(level="error", code=code, message=f"runner registry: {text}"))
        registry = registry_mod.RunnerRegistry({}, {})

    payload = data.get("test_contract")
    runner_blocks = payload.get("runners") if isinstance(payload, dict) and payload.get("schema") == 2 else None
    blocking = False
    for block in runner_blocks if isinstance(runner_blocks, list) else []:
        if not isinstance(block, dict) or not isinstance(block.get("kind"), str):
            continue  # shape problems surface as test-contract-malformed below
        kind = block["kind"]
        try:
            adapter = registry.adapter_for_kind(kind)
        except (KeyError, ModuleNotFoundError) as exc:
            findings.append(
                Finding(level="error", code="test-contract-unknown-runner", message=f"test_contract: {exc}")
            )
            blocking = True
            continue
        try:
            allowed = registry.tiers_for(kind)
        except ValueError as exc:
            findings.append(
                Finding(level="error", code="test-contract-settings-invalid", message=f"test_contract: {exc}")
            )
            blocking = True
            continue
        tiers = block.get("tiers")
        forbidden = (
            sorted(set(tiers) - set(allowed))
            if isinstance(tiers, list) and all(isinstance(t, str) for t in tiers)
            else []
        )
        if forbidden:
            findings.append(
                Finding(
                    level="error",
                    code="test-contract-tier-forbidden",
                    message=f"test_contract: runner {kind!r} is not allowed in tiers: {', '.join(forbidden)}",
                )
            )
            blocking = True
        settings = block.get("settings")
        if isinstance(settings, dict) and all(isinstance(v, str) for v in settings.values()):
            diagnostics = adapter.validate_settings({**registry.settings_for(kind), **settings}, worktree=root)
            for diagnostic in diagnostics:
                findings.append(
                    Finding(
                        level="error",
                        code="test-contract-settings-invalid",
                        message=f"test_contract: runner {kind!r}: {diagnostic}",
                    )
                )
                blocking = True
    if blocking:
        return findings

    kinds = {b.get("kind") for b in runner_blocks if isinstance(b, dict)} if isinstance(runner_blocks, list) else set()
    builtin_only = kinds <= set(contract_mod.KNOWN_RUNNER_KINDS)
    try:
        contract = contract_mod.contract_from_index_header(data, registry=None if builtin_only else registry)
    except ValueError as exc:
        findings.append(Finding(level="error", code="test-contract-malformed", message=f"test_contract: {exc}"))
        return findings
    if contract is None:
        return findings

    declared = {path for task in tasks.values() for path in task.files}
    pytest_ops = contract.pytest.targets if contract.pytest is not None else ()
    contract_files = {operand.split("::", 1)[0] for operand in pytest_ops}
    for operand in pytest_ops:
        file_part = operand.split("::", 1)[0]
        if "real_llm" in PurePosixPath(file_part).parts:
            findings.append(
                Finding(
                    level="error",
                    code="test-contract-real-llm",
                    message=f"test_contract operand is under a real_llm directory: {operand}",
                )
            )
        elif has_path_placeholder(file_part):
            findings.append(
                Finding(
                    level="error",
                    code="test-contract-placeholder",
                    message=f"test_contract operand contains a literal <NNN>: {operand}",
                )
            )
        elif not (root / file_part).exists() and not is_declared_path(file_part, list(declared)):
            findings.append(
                Finding(
                    level="error",
                    code="test-contract-operand-missing",
                    message=f"test_contract operand neither exists nor is declared: {operand}",
                )
            )

    for tid, task in tasks.items():
        if not task.text:
            continue
        for argv in contract_mod.parse_validation_commands(task.text):
            adapter = registry.adapter_for_argv(argv)
            if adapter is None:
                findings.append(
                    Finding(
                        level="warning",
                        code="validation-command-unrecognised",
                        tasks=[tid],
                        message=f"{tid}: no runner adapter recognises validation command: {' '.join(argv)}",
                    )
                )
                continue
            if adapter.kind != "pytest":
                continue
            for operand in _pytest_targets(argv):
                if operand not in contract_files:
                    findings.append(
                        Finding(
                            level="warning",
                            code="test-contract-task-tests-uncovered",
                            tasks=[tid],
                            message=f"{tid}: validation test is absent from test_contract: {operand}",
                        )
                    )
    return findings


def _read_graph_index(index_path: Path, root: Path) -> dict[str, object]:
    """Read an index with unambiguous keys and finite JSON numbers.

    An index that declares an acceptance contract must be inside the worktree. Other indexes keep the
    earlier behaviour: they may be anywhere (the brief flow checks an index from another checkout).
    """

    def unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
        """Reject repeated keys at every object level."""
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("a JSON key is repeated")
            result[key] = value
        return result

    def finite_number(raw: str) -> float:
        """Reject non-finite constants and overflowing numeric literals."""
        value = float(raw)
        if not -float("inf") < value < float("inf"):
            raise ValueError("a JSON number is not finite")
        return value

    resolved = index_path.resolve()
    if not resolved.is_file():
        raise ValueError("index must be a file")
    data = json.loads(
        resolved.read_text(encoding="utf-8"),
        object_pairs_hook=unique_keys,
        parse_float=finite_number,
        parse_constant=finite_number,
    )
    if not isinstance(data, dict):
        raise ValueError("index must be a JSON object")
    if "acceptance_contract" in data and not resolved.is_relative_to(root):
        raise ValueError("an index with an acceptance contract must be inside the worktree")
    return data


def _task_entries(entries: object) -> tuple[list[tuple[str, dict[str, object]]], list[str], list[int]]:
    """Return unique task objects, repeated IDs and positions of malformed entries."""
    if not isinstance(entries, list):
        return [], [], []
    valid = []
    malformed = []
    for position, entry in enumerate(entries, start=1):
        tid = entry.get("id") if isinstance(entry, dict) else None
        if isinstance(tid, str) and tid and tid.strip() == tid and tid.isprintable():
            valid.append((tid, entry))
        else:
            malformed.append(position)
    counts = Counter(tid for tid, _ in valid)
    unique = [(tid, entry) for tid, entry in valid if counts[tid] == 1]
    duplicates = sorted(tid for tid, count in counts.items() if count > 1)
    return unique, duplicates, malformed


def _covers_line(task_md: str) -> tuple[int, list[str]] | None:
    """Return the physical line and tokens for the one Covers declaration in the task section."""
    prose = _COMMENT.sub(lambda match: "\n" * match[0].count("\n"), _mask_fences(task_md))
    headings = list(_ACCEPTANCE_HEADING.finditer(prose))
    if len(headings) != 1:
        return None
    start = headings[0].end()
    boundary = _ACCEPTANCE_END.search(prose, start)
    lines = list(_COVERS.finditer(prose, start, boundary.start() if boundary else len(prose)))
    if len(lines) != 1:
        return None
    covers = lines[0]
    return prose.count("\n", 0, covers.start()) + 1, covers[1].split(",") if covers[1].strip() else []


def _criterion_list(
    raw: object, known: dict[str, list[str]], location: str, tid: str, level: str
) -> tuple[set[str], list[Finding]]:
    """Normalize a task's criterion references and report each invalid entry at its source."""
    ids: set[str] = set()
    findings: list[Finding] = []
    if not isinstance(raw, list) or not raw:
        findings.append(
            Finding(
                level=level,
                code="task-without-criterion",
                tasks=[tid],
                message=f"{location}: list at least one §5 criterion",
            )
        )
        return ids, findings
    for position, value in enumerate(raw, start=1):
        try:
            if not isinstance(value, str):
                raise ValueError("criterion identifier must be text")
            criterion = canonical_id(value.strip())
        except ValueError:
            code, problem = "criterion-invalid-id", f"reference {position} must be a positive AC identifier"
        else:
            if criterion in ids:
                code, problem = "criterion-duplicate-id", f"remove the repeated reference to {criterion}"
            else:
                ids.add(criterion)
                if criterion in known:
                    continue
                code, problem = "criterion-unknown", f"{criterion} is absent from §5"
        findings.append(Finding(level=level, code=code, tasks=[tid], message=f"{location}: {problem}"))
    return ids, findings


def _legacy_owners(raw: object, owners: dict[str, list[str]], tasks: set[str]) -> dict[str, list[str]]:
    """Normalize a reverse legacy map only when every reference is unambiguous."""
    if not isinstance(raw, dict) or not raw:
        raise ValueError("no usable acceptance_coverage map")
    mapped: dict[str, list[str]] = {}
    for key, tids in raw.items():
        criterion = canonical_id(key)
        if criterion in mapped or criterion not in owners:
            raise ValueError(f"acceptance_coverage has a repeated or unknown criterion {criterion}")
        if not isinstance(tids, list) or any(not isinstance(tid, str) or tid not in tasks for tid in tids):
            raise ValueError(f"acceptance_coverage for {criterion} must name indexed tasks")
        if len(tids) != len(set(tids)):
            raise ValueError(f"acceptance_coverage for {criterion} repeats a task")
        mapped[criterion] = sorted(tids)
    return {criterion: mapped.get(criterion, []) for criterion in owners}


def check_acceptance(index_path: Path, root: Path) -> CoverageReport:
    """Check read-only ownership and digest data, distinguishing invalid input from uncovered criteria.

    Args:
        index_path: Path to the per-spec index inside the worktree.
        root: Worktree root used to resolve index references.

    Returns:
        The parsed criteria and ownership findings at the index policy's severity.
    """
    root = root.resolve()
    try:
        data = _read_graph_index(index_path, root)
    except (ValueError, OSError, RuntimeError):
        return CoverageReport(
            policy="invalid",
            findings=[
                Finding(
                    level="error",
                    code="criteria-mismatch",
                    message="Use a readable, valid JSON index inside the worktree.",
                )
            ],
        )
    if index_path.parent.name == "briefs" or data.get("type") in ("brief", "hotfix"):
        return CoverageReport(policy="skipped")

    required = "acceptance_contract" in data
    if required and data["acceptance_contract"] != "required":
        return CoverageReport(
            policy="invalid",
            findings=[
                Finding(
                    level="error", code="criteria-mismatch", message='Unsupported acceptance_contract. Use "required".'
                )
            ],
        )
    report = CoverageReport(policy="required" if required else "legacy")
    level = "error" if required else "warning"

    def add(code: str, message: str, tasks: list[str] | None = None) -> None:
        """Append a finding at the active policy's severity."""
        report.findings.append(Finding(level=level, code=code, message=message, tasks=tasks or []))

    # Older graph-only indexes may have no backing spec or acceptance metadata at all.
    if not required and not any(key in data for key in ("type", "spec", "acceptance_coverage")):
        return report
    raw_tasks = data.get("tasks")
    entries, duplicates, malformed = _task_entries(raw_tasks)
    if not isinstance(raw_tasks, list):
        add("criteria-mismatch", "Index tasks must be a list.")
    for tid in duplicates:
        add("criteria-mismatch", f"Remove the repeated index entry for {tid}.", [tid])
    for position in malformed:
        add("criteria-mismatch", f"Index task entry {position} needs a nonempty task ID.")

    try:
        spec = _contained_path(root, data.get("spec"))
        if not spec.is_file():
            raise ValueError("spec must be a file")
        report.criteria = parse_criteria(spec.read_text(encoding="utf-8"))
    except (ValueError, OSError, RuntimeError):
        add("criteria-mismatch", "Index spec must identify a readable UTF-8 file inside the worktree.")
    for finding in report.criteria.findings:
        location = f"Spec line {finding.line}" if finding.line else "Spec §5"
        identity = f" {finding.id}" if finding.id else ""
        add(finding.code, f"{location}{identity}: {finding.message}")

    if report.digest is None:
        if not required:
            report.findings = report.findings[:1]
        return report
    report.owners = {criterion.id: [] for criterion in report.criteria.criteria}

    stored = data.get("acceptance_contract_sha")
    if required or "acceptance_contract_sha" in data:
        if not isinstance(stored, str) or not re.fullmatch(r"[0-9a-f]{64}", stored):
            add("criteria-mismatch", "Index acceptance_contract_sha must contain the reviewed §5 digest.")
        elif stored != report.digest:
            add("criteria-stale", "Spec §5 changed. Review its task ownership before updating acceptance_contract_sha.")

    if not required and not any("acceptance_criteria" in entry for _, entry in entries):
        if not report.findings:
            try:
                owners = _legacy_owners(data.get("acceptance_coverage"), report.owners, {tid for tid, _ in entries})
                referenced = {tid for tids in owners.values() for tid in tids}
                for tid, entry in entries:
                    if tid in referenced and not _contained_path(root, entry.get("file")).is_file():
                        raise ValueError(f"{tid} has no task file")
            except ValueError as exc:
                add("criteria-mismatch", f"Legacy acceptance ownership is unmappable: {exc}.")
            except (OSError, RuntimeError):
                add("criteria-mismatch", "Legacy acceptance ownership has an unreadable task path.")
            else:
                report.owners = owners
    else:
        seen_paths: set[Path] = set()
        for tid, entry in entries:
            indexed, problems = _criterion_list(
                entry.get("acceptance_criteria"), report.owners, f"{tid} index", tid, level
            )
            report.findings.extend(problems)
            try:
                task_path = _contained_path(root, entry.get("file"))
                if not task_path.is_file():
                    raise ValueError("task must be a file")
                if task_path in seen_paths:
                    add(
                        "criteria-mismatch", f"{tid} references a task file already used by another index entry.", [tid]
                    )
                    continue
                task_md = task_path.read_text(encoding="utf-8")
            except (ValueError, OSError, RuntimeError):
                add("criteria-mismatch", f"{tid} file must identify a readable UTF-8 task inside the worktree.", [tid])
                continue
            seen_paths.add(task_path)
            covers = _covers_line(task_md)
            if covers is None:
                add(
                    "criteria-mismatch",
                    f"{tid} needs exactly one Covers line in its Acceptance Criteria section.",
                    [tid],
                )
                continue
            line, tokens = covers
            declared, problems = _criterion_list(tokens, report.owners, f"{tid} line {line}", tid, level)
            report.findings.extend(problems)
            if indexed != declared:
                add(
                    "criteria-mismatch",
                    f"{tid} line {line} Covers ({', '.join(sorted(declared))}) disagrees with index "
                    f"acceptance_criteria ({', '.join(sorted(indexed))}).",
                    [tid],
                )
            for criterion in indexed & declared & report.owners.keys():
                report.owners[criterion].append(tid)

    for owners in report.owners.values():
        owners.sort()
    if not required and report.findings:
        report.findings = report.findings[:1]
        return report
    for criterion in report.criteria.criteria:
        if not report.owners[criterion.id]:
            add(
                "criterion-uncovered",
                f"{criterion.id} at spec line {criterion.line} has no covering task. "
                "Declare ownership in the task and index.",
            )
    return report


def check_graph(index_path: Path, root: Path) -> GraphReport:
    """Check one per-spec index against its task files.

    Args:
        index_path: ``sdd/tasks/index/<feature>.json``.
        root: Repository root the index's ``file`` paths are relative to.

    Returns:
        The graph report.
    """
    root = root.resolve()
    try:
        data = _read_graph_index(index_path, root)
    except (ValueError, OSError, RuntimeError):
        return GraphReport(
            index=str(index_path),
            task_count=0,
            findings=[
                Finding(
                    level="error", code="invalid-index", message="Use a readable, valid JSON index inside the worktree."
                )
            ],
        )
    tasks: dict[str, _Task] = {}
    entries, duplicates, malformed = _task_entries(data.get("tasks", []))
    projection_findings = [
        Finding(level="error", code="invalid-task-entry", tasks=[tid], message=f"{tid} is listed more than once.")
        for tid in duplicates
    ]
    projection_findings += [
        Finding(level="error", code="invalid-task-entry", message=f"Task entry {position} has no usable ID.")
        for position in malformed
    ]
    for tid, entry in entries:
        text = _read_task_text(root, entry.get("file", ""))
        depends_on = entry.get("depends_on") or []
        notes = entry.get("parallelism_notes") or ""
        if not isinstance(depends_on, list) or not all(isinstance(dep, str) for dep in depends_on):
            projection_findings.append(
                Finding(
                    level="error",
                    code="invalid-task-entry",
                    tasks=[tid],
                    message=f"{tid} depends_on must list task IDs.",
                )
            )
            depends_on = []
        if not isinstance(notes, str):
            projection_findings.append(
                Finding(
                    level="error",
                    code="invalid-task-entry",
                    tasks=[tid],
                    message=f"{tid} parallelism_notes must be text.",
                )
            )
            notes = ""
        tasks[tid] = _Task(
            id=tid,
            depends_on=depends_on,
            parallel=bool(entry.get("parallel", True)),
            notes=notes.strip(),
            text=text,
            files=parse_declared_files(text),
        )
    report = GraphReport(index=str(index_path), task_count=len(tasks), findings=projection_findings)
    add = report.findings.append
    exclusive_semantics = data.get("parallel_semantics") == PARALLEL_SEMANTICS
    if not exclusive_semantics:
        add(
            Finding(
                level="warning",
                code="legacy-semantics",
                message='index header lacks "parallel_semantics": "exclusive" — the engine ignores `parallel` flags',
            )
        )
    else:
        report.exclusive = sorted(tid for tid, t in tasks.items() if not t.parallel)

    for tid, task in tasks.items():
        for dep in task.depends_on:
            if dep not in tasks:
                add(
                    Finding(
                        level="error",
                        code="unknown-dependency",
                        tasks=[tid, dep],
                        message=f"{tid} depends on unknown {dep}",
                    )
                )

    report.waves, cyclic = _waves(tasks)
    if cyclic:
        add(Finding(level="error", code="cycle", tasks=cyclic, message="depends_on cycle among " + ", ".join(cyclic)))
    ancestors = _ancestors(tasks)
    ids = sorted(tasks)

    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            shared = sorted(set(tasks[a].files) & set(tasks[b].files))
            if shared and a not in ancestors[b] and b not in ancestors[a]:
                add(
                    Finding(
                        level="error",
                        code="file-overlap",
                        tasks=[a, b],
                        message=f"{a} and {b} both declare {', '.join(shared)} but neither depends on the other",
                    )
                )
            independent = a not in ancestors[b] and b not in ancestors[a]
            exclusive = exclusive_semantics and (not tasks[a].parallel or not tasks[b].parallel)
            if independent and not exclusive:
                dirs = sorted(
                    _placeholder_dirs(set(tasks[a].files) - set(shared))
                    & _placeholder_dirs(set(tasks[b].files) - set(shared))
                )
                if dirs:
                    add(
                        Finding(
                            level="warning",
                            code="parallel-placeholder-collision",
                            tasks=[a, b],
                            message=(
                                f"{a} and {b} may run in parallel and both declare <NNN> files in {', '.join(dirs)}; "
                                "add depends_on or set parallel: false"
                            ),
                        )
                    )

    for tid, task in tasks.items():
        direct = [d for d in task.depends_on if d in tasks]
        for dep in direct:
            if any(dep in ancestors[other] for other in direct if other != dep):
                continue  # implied by another path: harmless, and already justified (or not) there
            shares = set(task.files) & set(tasks[dep].files)
            cites = any(_references(task.text, path) for path in tasks[dep].files)
            # A rationale that names the dependency ("needs the accessors from TASK-734") is
            # evidence too: some real dependencies (a Cython rebuild, a doc of a finished
            # surface) are not visible as shared or referenced files.
            argued = re.search(rf"\b{re.escape(dep)}\b", task.notes) is not None
            if not shares and not cites and not argued and task.text and tasks[dep].text:
                add(
                    Finding(
                        level="warning",
                        code="unjustified-edge",
                        tasks=[tid, dep],
                        message=f"{tid} → {dep}: no shared file and {tid} never references a file {dep} declares",
                    )
                )
        for other_id, other in tasks.items():
            if other_id == tid or other_id in ancestors[tid] or tid in ancestors.get(other_id, set()):
                continue
            created = [p for p, is_create in other.files.items() if is_create and p not in task.files]
            cited = [p for p in created if _references(task.text, p)]
            if not cited:
                continue
            # A rationale that names the creating task ("no edge to TASK-4070: parrot.sdd appears in
            # prose only") is the author arguing the non-edge — the same evidence `unjustified-edge`
            # accepts for an edge — so the warning is not re-emitted on every run.
            if re.search(rf"\b{re.escape(other_id)}\b", task.notes) is not None:
                continue
            add(
                Finding(
                    level="warning",
                    code="possible-missing-dependency",
                    tasks=[tid, other_id],
                    message=f"{tid} references {', '.join(cited)} created by {other_id} but does not depend on it",
                )
            )

    for notes, count in Counter(t.notes for t in tasks.values() if t.notes).items():
        if count >= 3:
            same = sorted(tid for tid, t in tasks.items() if t.notes == notes)
            add(
                Finding(
                    level="warning",
                    code="duplicate-notes",
                    tasks=same,
                    message=f"{count} tasks share one parallelism_notes — rationale must be per task",
                )
            )
    if exclusive_semantics:
        for tid in report.exclusive:
            if not tasks[tid].notes:
                add(
                    Finding(
                        level="warning",
                        code="exclusive-without-notes",
                        tasks=[tid],
                        message=f"{tid} is exclusive but names no resource",
                    )
                )
    for tid, task in tasks.items():
        for path in task.files:
            problem = validate_path_placeholder(path)
            if problem:
                add(
                    Finding(
                        level="error",
                        code="invalid-path-placeholder",
                        tasks=[tid],
                        message=f"{tid} declares {path}: {problem}",
                    )
                )
        protected = [path for path in task.files if is_protected_agent_config(path)]
        if protected:
            add(
                Finding(
                    level="error",
                    code="host-protected-target",
                    tasks=[tid],
                    message=(
                        f"{tid} declares host-protected write targets ({', '.join(protected)}). "
                        "Apply those edits from the host, remove the paths from Files to Create / Modify "
                        "and Complexity Contract targets, and record verification in the implementation blueprint."
                    ),
                )
            )
    try:
        test_command = load_sdd_config(root).test_command
    except SddConfigError as exc:
        test_command = None
        add(Finding(level="warning", code="sdd-config-unreadable", message=str(exc)))
    report.findings.extend(
        _check_validation_contract(
            tasks, root, data.get("validation_contract") == VALIDATION_CONTRACT, test_command
        )
    )
    report.findings.extend(_check_test_contract(data, root, tasks))
    report.findings.extend(check_acceptance(index_path, root).findings)
    return report


def format_report(report: GraphReport) -> str:
    """Human-readable rendering of a report."""
    width = max((len(w) for w in report.waves), default=0)
    lines = [
        f"{report.index}: {report.task_count} tasks, {len(report.waves)} waves, max width {width}",
    ]
    for n, wave in enumerate(report.waves, 1):
        lines.append(f"  wave {n}: {', '.join(wave)}")
    if report.exclusive:
        lines.append(f"  exclusive: {', '.join(report.exclusive)}")
    for finding in sorted(report.findings, key=lambda f: (f.level != "error", f.code)):
        lines.append(f"  {finding.level.upper():7} {finding.code}: {finding.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: exit 1 when any index has errors."""
    parser = argparse.ArgumentParser(description="Lint per-spec task graphs (depends_on / parallel).")
    parser.add_argument("indexes", nargs="+", type=Path)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--json", action="store_true", help="Emit JSON reports instead of text.")
    args = parser.parse_args(argv)
    reports = [check_graph(path, args.root) for path in args.indexes]
    if args.json:
        print(json.dumps([r.model_dump() for r in reports], indent=2))  # noqa: T201 - CLI output
    else:
        print("\n\n".join(format_report(r) for r in reports))  # noqa: T201 - CLI output
    return 1 if any(r.errors for r in reports) else 0


if __name__ == "__main__":
    raise SystemExit(main())
