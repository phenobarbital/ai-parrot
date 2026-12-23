"""Collectors for deterministic complexity evidence (spec §2-§4).

Implements bounded subprocess collection for Ruff cyclomatic complexity,
wiki blast radius, file scope metrics and dependency analysis. No network I/O;
filesystem access is limited to worktree contents and subprocess output capture.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import logging
import re
import subprocess
from pathlib import Path
from typing import Container, Dict, List, Optional, Tuple

from parrot.flows.dev_loop.sdd_coder.complexity_models import (
    ComplexityAssessment,
    ComplexityContract,
    ComplexityEvidence,
    ComplexityPolicy,
    MetricEvidence,
)
from parrot.flows.dev_loop.sdd_coder.complexity import ComplexityContractError, parse_complexity_contract
from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder

logger = logging.getLogger(__name__)

# Extensions treated as documentation/configuration (spec §2 item 1:
# "Documentation/configuration gives not_applicable"), as opposed to a
# programming-language source file Ruff cannot analyze (which is "unknown").
#: Reason recorded when NO wiki plane exists in either the worktree or the
#: main checkout. Deliberately distinct from "Blast radius incomplete (...)"
#: and from a per-symbol "missing root" so telemetry can tell a missing
#: PLANE apart from a missing SYMBOL.
_PLANE_UNAVAILABLE_REASON = "Wiki plane unavailable (no .parrot/wiki in worktree or main checkout)"

#: Location of the wiki plane relative to a checkout root. Git-ignored, and
#: built only in the main checkout -- never inside a linked worktree.
_WIKI_PLANE_RELPATH = Path(".parrot") / "wiki"

_DOC_CONFIG_EXTENSIONS = frozenset(
    {".md", ".markdown", ".txt", ".rst", ".yaml", ".yml", ".json", ".toml", ".cfg", ".ini", ".csv", ".xml", ".html"}
)


async def collect_complexity(
    worktree: Path, task_file: Path, index_path: Path, policy: ComplexityPolicy
) -> ComplexityEvidence:
    """Collect complexity evidence for a task using bounded subprocess collectors.

    Args:
        worktree: Absolute path to the feature worktree.
        task_file: Path to the task markdown file (relative to worktree).
        index_path: Path to the per-spec index file (relative to worktree).
        policy: Complexity policy governing collection limits.

    Returns:
        Complete evidence snapshot with all six metric families.
    """
    # Validate inputs. Filesystem checks are offloaded via asyncio.to_thread --
    # pathlib methods are blocking calls and this function is async (ASYNC240).
    if not worktree.is_absolute():
        raise ValueError("worktree must be an absolute path")

    worktree_exists, worktree_is_dir = await asyncio.gather(
        asyncio.to_thread(worktree.exists), asyncio.to_thread(worktree.is_dir)
    )
    if not worktree_exists or not worktree_is_dir:
        raise ValueError(f"worktree does not exist or is not a directory: {worktree}")

    full_task_path = worktree / task_file
    if not await asyncio.to_thread(full_task_path.exists):
        raise ValueError(f"task_file does not exist: {full_task_path}")

    full_index_path = worktree / index_path
    if not await asyncio.to_thread(full_index_path.exists):
        raise ValueError(f"index_path does not exist: {full_index_path}")

    # Read task content
    task_content = full_task_path.read_text(encoding="utf-8")
    task_id = _extract_task_id(task_content)

    # Parse contract
    contract = parse_complexity_contract(task_content)

    # Get git HEAD SHA
    head_sha = await _get_git_head_sha(worktree)

    # Calculate hashes
    task_sha256 = _sha256_file(full_task_path)
    index_sha256 = _sha256_file(full_index_path)
    policy_sha256 = _canonical_hash(policy)

    # Collect metrics concurrently with limit
    semaphore = asyncio.Semaphore(policy.max_concurrency)

    # Collect all evidence
    metrics, target_hashes, wiki_evidence_hashes, collector_versions, details = await _collect_all_evidence(
        worktree, task_file, index_path, contract, policy, semaphore
    )

    # Create evidence snapshot
    evidence = ComplexityEvidence(
        task_id=task_id,
        contract=contract,
        metrics=metrics,
        head_sha=head_sha,
        task_sha256=task_sha256,
        index_sha256=index_sha256,
        policy_sha256=policy_sha256,
        target_hashes=target_hashes,
        wiki_evidence_hashes=wiki_evidence_hashes,
        collector_versions=collector_versions,
        details=details,
    )

    return evidence


async def validate_complexity_snapshot(
    worktree: Path, task_file: Path, index_path: Path, assessment: ComplexityAssessment, policy: ComplexityPolicy
) -> bool:
    """Validate that a complexity assessment matches current inputs.

    Args:
        worktree: Absolute path to the feature worktree.
        task_file: Path to the task markdown file (relative to worktree).
        index_path: Path to the per-spec index file (relative to worktree).
        assessment: The assessment to validate.
        policy: Current complexity policy.

    Returns:
        True if the assessment matches current inputs, False otherwise.
    """
    try:
        # Recollect evidence
        current_evidence = await collect_complexity(worktree, task_file, index_path, policy)

        # Compare hashes
        return (
            current_evidence.head_sha == assessment.evidence.head_sha
            and current_evidence.task_sha256 == assessment.evidence.task_sha256
            and current_evidence.index_sha256 == assessment.evidence.index_sha256
            and current_evidence.policy_sha256 == assessment.evidence.policy_sha256
            and current_evidence.target_hashes == assessment.evidence.target_hashes
        )
    except Exception:
        logger.exception("Failed to validate complexity snapshot")
        return False


# --- Helper functions ---


def _extract_section(task_content: str, heading: str) -> Optional[str]:
    """Body text of `## <heading>` up to (not including) the next `## ` heading, or
    None if the heading is absent. Scopes counting to the declared section instead
    of scanning the whole document."""
    pattern = re.compile(rf"^## {re.escape(heading)}\s*$", re.MULTILINE)
    match = pattern.search(task_content)
    if not match:
        return None
    body = task_content[match.end() :]
    next_heading = re.search(r"^## ", body, re.MULTILINE)
    return body[: next_heading.start()] if next_heading else body


#: Reserved task ids (`TASK-<NNN>`) and a brief's local task ids
#: (`HOTFIX-<KEY>-<n>`, FEAT-698). Same shape as `models._TASK_ID_RE`, unanchored
#: so it can be found inside a `# <id> — <title>` header line.
_TASK_ID_IN_HEADER_RE = re.compile(r"\b(TASK-\d{1,5}|HOTFIX-[A-Za-z0-9][A-Za-z0-9._-]*-\d{1,5})\b")


def _extract_task_id(task_content: str) -> str:
    """Extract the task id from the task file's `# ` header.

    Args:
        task_content: Full text of the task file.

    Returns:
        The `TASK-<NNN>` or `HOTFIX-<KEY>-<n>` id found in the header.

    Raises:
        ValueError: No header within the first 10 lines carries a task id.
    """
    lines = task_content.split("\n")[:10]
    for line in lines:
        if line.startswith("# "):
            match = _TASK_ID_IN_HEADER_RE.search(line)
            if match:
                return match.group(1)
    raise ValueError("Could not extract task ID from task content")


async def _get_git_head_sha(worktree: Path) -> str:
    """Get the current HEAD SHA from git."""
    proc = await asyncio.create_subprocess_exec(
        "git",
        "rev-parse",
        "HEAD",
        cwd=worktree,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=10)
    if proc.returncode != 0:
        raise RuntimeError(f"git rev-parse failed: {stderr.decode()}")
    return stdout.decode().strip()


def _sha256_file(file_path: Path) -> str:
    """Calculate SHA-256 hash of a file."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest()


def _canonical_hash(obj: object) -> str:
    """Generate a canonical hash of an object."""
    # Convert to dict if it's a Pydantic model
    if hasattr(obj, "model_dump"):
        data = obj.model_dump()
    elif hasattr(obj, "dict"):
        data = obj.dict()
    else:
        data = obj

    # Create canonical JSON representation
    json_str = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    # Generate SHA-256 hash
    return hashlib.sha256(json_str.encode("utf-8")).hexdigest()


async def _collect_all_evidence(
    worktree: Path,
    task_file: Path,
    index_path: Path,
    contract: ComplexityContract,
    policy: ComplexityPolicy,
    semaphore: asyncio.Semaphore,
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect all evidence concurrently."""
    # Initialize results
    metrics: Dict[str, MetricEvidence] = {}
    target_hashes: Dict[str, Optional[str]] = {}
    wiki_evidence_hashes: Dict[str, str] = {}
    collector_versions: Dict[str, str] = {}
    details: Dict[str, object] = {}

    # Collect target hashes. Spec §2 item 3: "Missing MODIFY targets or
    # existing CREATE targets invalidate the contract and block dispatch; do
    # not silently change action." -- a CREATE target that already exists on
    # disk, or a MODIFY target that does not, means the declared action
    # disagrees with reality and the contract itself is unreliable, not just
    # one metric.
    for target in contract.targets:
        if has_path_placeholder(target.path):
            if target.action != "CREATE":
                raise ComplexityContractError(
                    f"MODIFY target cannot use <NNN> placeholder: {target.path}",
                    "complexity_contract_invalid",
                    details={"path": target.path, "action": target.action},
                )
            target_hashes[target.path] = None
            continue
        target_path = worktree / target.path
        target_exists = await asyncio.to_thread(target_path.exists)
        if target.action == "CREATE":
            if target_exists:
                raise ComplexityContractError(
                    f"CREATE target already exists on disk: {target.path}",
                    "complexity_contract_invalid",
                    details={"path": target.path, "action": target.action},
                )
            target_hashes[target.path] = None
        else:  # MODIFY
            if not target_exists:
                raise ComplexityContractError(
                    f"MODIFY target does not exist on disk: {target.path}",
                    "complexity_contract_invalid",
                    details={"path": target.path, "action": target.action},
                )
            target_hashes[target.path] = _sha256_file(target_path)

    # Collect metrics concurrently
    tasks = []

    # Cyclomatic complexity (Ruff)
    tasks.append(_collect_ruff_cyclomatic(worktree, contract, policy, semaphore))

    # Syntax errors (Ruff)
    tasks.append(_collect_ruff_syntax(worktree, contract, policy, semaphore))

    # Wiki blast radius. `contract_symbols` distinguishes `None` (legacy task,
    # coverage never declared -- unknown) from `()` (task explicitly declared
    # zero symbols -- not_applicable); a bare truthiness check collapses both
    # into the same conservative-losing branch (spec §2 item 2 / AC12).
    if contract.contract_symbols:
        tasks.append(_collect_wiki_blast(worktree, contract, policy, semaphore))
    elif contract.contract_symbols is None:
        metrics["blast_symbols"] = MetricEvidence(
            state="unknown",
            reason="Task contract does not declare contract_symbols (legacy/missing coverage)",
            source="wiki_collector",
        )
        wiki_evidence_hashes = {}
    else:
        # Explicit empty tuple: task declared zero symbols to analyze.
        metrics["blast_symbols"] = MetricEvidence(
            state="not_applicable",
            reason="Task contract explicitly declares zero contract symbols",
            source="wiki_collector",
        )
        wiki_evidence_hashes = {}

    # Weighted files, modules, acceptance criteria
    tasks.append(_collect_scope_metrics(worktree, task_file, contract, policy))

    # Downstream tasks
    tasks.append(_collect_dependency_metrics(worktree, task_file, index_path, contract, policy))

    # Wait for all collectors
    results = await asyncio.gather(*tasks, return_exceptions=True)

    # Process results
    for result in results:
        if isinstance(result, Exception):
            logger.warning(f"Collector failed: {result}")
            continue
        if isinstance(result, tuple) and len(result) == 5:
            # Unpack collector results. The per-collector version dict is named
            # `result_versions` here, NOT `collector_versions` -- reusing that
            # name rebound the outer accumulator on every iteration, so
            # `collector_versions.update(collector_versions)` was a no-op
            # against itself and the function silently returned only the
            # LAST collector's own (usually empty) version dict, discarding
            # every earlier collector's recorded version (spec §2's
            # "collector_versions" provenance field / AC1).
            collector_metrics, collector_target_hashes, collector_wiki_hashes, result_versions, collector_details = (
                result
            )

            # Merge results
            metrics.update(collector_metrics)
            target_hashes.update(collector_target_hashes)
            wiki_evidence_hashes.update(collector_wiki_hashes)
            collector_versions.update(result_versions)
            details.update(collector_details)

    return metrics, target_hashes, wiki_evidence_hashes, collector_versions, details


# --- Individual collectors ---
async def _collect_ruff_cyclomatic(
    worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect cyclomatic complexity using Ruff."""
    async with semaphore:
        try:
            modify_targets = [
                target
                for target in contract.targets
                if target.action == "MODIFY" and not has_path_placeholder(target.path)
            ]

            if not modify_targets:
                # No MODIFY targets at all -- genuinely not applicable.
                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="not_applicable",
                            reason="No MODIFY targets to analyze",
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {},
                )

            python_modify_paths = [t.path for t in modify_targets if t.path.endswith((".py", ".pyi"))]

            # Any non-Python, non-doc/config MODIFY target is a language Ruff
            # cannot analyze. The score is a MAXIMUM over every MODIFY target
            # (spec §2 item 1), so this check must run regardless of whether
            # Python targets are ALSO present -- a task modifying both a .py
            # and a .rs file cannot claim "ok" from the .py file alone while
            # silently never measuring the .rs file.
            non_doc_non_python_targets = [
                t.path
                for t in modify_targets
                if not t.path.endswith((".py", ".pyi")) and Path(t.path).suffix.lower() not in _DOC_CONFIG_EXTENSIONS
            ]
            if non_doc_non_python_targets:
                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="unknown",
                            reason=f"Unsupported source language(s) for MODIFY targets: {non_doc_non_python_targets}",
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {},
                )

            if not python_modify_paths:
                # MODIFY targets exist but are all documentation/configuration.
                # Spec §2 item 1: "Documentation/configuration gives
                # not_applicable" -- distinct from the unsupported-language
                # `unknown` branch above.
                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="not_applicable",
                            reason="MODIFY targets are documentation/configuration only",
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {},
                )

            # Run Ruff for cyclomatic complexity
            cmd = [
                "ruff",
                "check",
                "--isolated",
                "--no-cache",
                "--no-fix",
                "--ignore-noqa",
                "--select",
                "C901",
                "--config",
                "lint.mccabe.max-complexity=0",
                "--output-format",
                "json",
                *python_modify_paths,
            ]

            result = await _run_subprocess(cmd, worktree, policy.timeout_seconds, policy.max_output_bytes)

            if result.returncode not in (0, 1):
                # Ruff failed
                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="unknown",
                            reason=f"Ruff failed with exit code {result.returncode}: {result.stderr[:200]}",
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {},
                )

            # Parse Ruff output. `ruff check --output-format json` prints a
            # top-level JSON *array* of diagnostic objects (verified against
            # the installed ruff binary) -- not `{"diagnostics": [...]}`.
            try:
                ruff_output = json.loads(result.stdout)

                # A MODIFY target that fails to parse makes Ruff exit 1 with
                # `code: "invalid-syntax"` diagnostics instead of any `C901`
                # entries (verified empirically: `ruff check --select C901`
                # against a syntactically broken file). Left unchecked, that
                # reads as "zero functions over the complexity threshold" --
                # a clean `ok`/0 -- instead of the unmeasurable module it
                # actually is. Spec §2 item 1 requires `unknown` here, not a
                # silent pass.
                syntax_error_files = sorted(
                    {
                        diagnostic.get("filename")
                        for diagnostic in ruff_output
                        if str(diagnostic.get("code", "")).startswith("invalid-syntax")
                    }
                )
                if syntax_error_files:
                    return (
                        {
                            "cyclomatic_max": MetricEvidence(
                                state="unknown",
                                reason=f"Unparseable Python in MODIFY target(s): {syntax_error_files}",
                                source="ruff_cyclomatic",
                            )
                        },
                        {},
                        {},
                        {"ruff": "unknown"},
                        {},
                    )

                # Extract complexity values from diagnostics, scoped to the
                # functions the task's contract declares (spec §2 rules 1-6).
                # The helper reads the MODIFY files, so it runs in a thread.
                c901_diagnostics = [d for d in ruff_output if d.get("code") == "C901"]
                complexities, file_max, scope_by_path = await asyncio.to_thread(
                    _scope_cyclomatic_values, worktree, c901_diagnostics, contract
                )
                max_complexity = max(complexities) if complexities else 0
                scoped_files = sum(1 for rule in scope_by_path.values() if rule == "symbols")

                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="ok",
                            value=max_complexity,
                            reason=(
                                "Maximum cyclomatic complexity from Ruff C901 analysis "
                                f"({scoped_files} of {len(scope_by_path)} MODIFY file(s) scoped to contract "
                                f"symbols; file max {file_max})"
                            ),
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {
                        "cyclomatic_values": complexities,
                        "cyclomatic_file_max": file_max,
                        "cyclomatic_scope": scope_by_path,
                    },
                )

            except json.JSONDecodeError:
                return (
                    {
                        "cyclomatic_max": MetricEvidence(
                            state="unknown",
                            reason=f"Invalid JSON from Ruff: {result.stdout[:200]}",
                            source="ruff_cyclomatic",
                        )
                    },
                    {},
                    {},
                    {"ruff": "unknown"},
                    {},
                )

        except asyncio.TimeoutError:
            return (
                {
                    "cyclomatic_max": MetricEvidence(
                        state="unknown",
                        reason="Ruff cyclomatic analysis timed out",
                        source="ruff_cyclomatic",
                    )
                },
                {},
                {},
                {"ruff": "unknown"},
                {},
            )
        except Exception as e:
            return (
                {
                    "cyclomatic_max": MetricEvidence(
                        state="unknown",
                        reason=f"Ruff cyclomatic analysis failed: {str(e)}",
                        source="ruff_cyclomatic",
                    )
                },
                {},
                {},
                {"ruff": "unknown"},
                {},
            )


async def _collect_ruff_syntax(
    worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect syntax error count using Ruff."""
    async with semaphore:
        try:
            # Get Python targets (both CREATE and MODIFY). Literal `<NNN>`
            # CREATE targets do not exist yet and must never reach ruff.
            python_paths = [
                target.path
                for target in contract.targets
                if target.path.endswith((".py", ".pyi")) and not has_path_placeholder(target.path)
            ]

            if not python_paths:
                # No Python files to analyze
                return ({}, {}, {}, {"ruff_syntax": "unknown"}, {})

            # Run Ruff for syntax errors
            cmd = [
                "ruff",
                "check",
                "--isolated",
                "--no-cache",
                "--no-fix",
                "--select",
                "E9",
                "--output-format",
                "json",
                *python_paths,
            ]

            result = await _run_subprocess(cmd, worktree, policy.timeout_seconds, policy.max_output_bytes)

            # Count syntax errors. Same top-level-array shape as the
            # cyclomatic collector above -- not `{"diagnostics": [...]}`.
            syntax_error_count = 0
            if result.returncode in (0, 1):
                try:
                    ruff_output = json.loads(result.stdout)
                    syntax_error_count = len([d for d in ruff_output if d.get("code", "").startswith("E9")])
                except json.JSONDecodeError:
                    pass  # Ignore JSON errors for syntax collection

            # We don't return a metric for syntax errors directly, but we track the version
            return ({}, {}, {}, {"ruff": "unknown"}, {"syntax_errors": syntax_error_count})

        except Exception as e:
            # Syntax errors don't produce a metric, just log the error
            logger.warning(f"Ruff syntax analysis failed: {e}")
            return ({}, {}, {}, {"ruff": "unknown"}, {})


def _has_wiki_plane(root: Path) -> bool:
    """Return whether `root` holds a built wiki plane.

    Blocking filesystem probe — callers inside `async def` must off-load it
    (ASYNC240); this module keeps no blocking path calls on the event loop.
    """
    return (root / _WIKI_PLANE_RELPATH).is_dir()


def _git_common_dir(worktree: Path, timeout_seconds: int) -> Optional[str]:
    """Return git's `--git-common-dir` for `worktree`, or `None` on any failure.

    Deliberately NOT routed through `_run_subprocess`. That helper is the
    collectors' *evidence* surface — callers and tests treat its calls as the
    ordered sequence of analysis commands — whereas this is infrastructure
    discovery that must not appear in, or consume from, that sequence.

    Blocking (`subprocess.run`); callers inside `async def` must off-load it.

    Args:
        worktree: Directory to run git from.
        timeout_seconds: Hard bound on the probe.

    Returns:
        The absolute path git reports, or `None` if git is missing, fails,
        times out or reports nothing.
    """
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=worktree,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("Wiki plane resolution: git rev-parse failed for %s: %s", worktree, exc)
        return None

    if result.returncode != 0:
        return None

    return result.stdout.strip() or None


def _plane_root_from_common_dir(common_dir: str) -> Optional[Path]:
    """Return the main checkout behind `common_dir` when it holds a wiki plane.

    `common_dir` is git's `--git-common-dir`: the MAIN repository's `.git`, so
    its parent is that checkout's root. Blocking (`resolve` + `is_dir`) —
    callers inside `async def` must off-load it (ASYNC240).
    """
    main_checkout = Path(common_dir).resolve().parent
    return main_checkout if _has_wiki_plane(main_checkout) else None


async def _resolve_wiki_plane_root(worktree: Path, policy: ComplexityPolicy) -> Optional[Path]:
    """Resolve the directory whose wiki plane the blast query must read.

    `.parrot/wiki` is git-ignored and is built only in the MAIN checkout, so a
    linked worktree has no plane of its own. Querying `symbols blast` with the
    worktree path makes the CLI exit 1 ("Wiki not built yet for <path>"), which
    would demote every contract-symbol task to `unknown` and route it to the
    strong-model seats. Resolution order, first hit wins:

    1. `<worktree>/.parrot/wiki` — a genuinely local plane (main-checkout runs,
       test fixtures) keeps the previous behaviour unchanged.
    2. the main checkout derived from `git rev-parse --path-format=absolute
       --git-common-dir`, which resolves to the MAIN repository's `.git` even
       when run from inside a linked worktree. Same technique as
       `telemetry.resolve_durable_root`, which derives its root for the same
       reason; nothing is imported from that module.
    3. nothing — the caller reports a plane-unavailable `unknown`.

    Args:
        worktree: Absolute path of the worktree being assessed.
        policy: Supplies the subprocess timeout and the output byte bound.

    Returns:
        The directory to hand the wiki CLI's `--path`, or `None` when neither
        location holds a plane. Never raises: any git failure means "no plane".
    """
    if await asyncio.to_thread(_has_wiki_plane, worktree):
        return worktree

    common_dir = await asyncio.to_thread(_git_common_dir, worktree, policy.timeout_seconds)
    if common_dir is None:
        return None

    return await asyncio.to_thread(_plane_root_from_common_dir, common_dir)


async def _collect_wiki_blast(
    worktree: Path, contract: ComplexityContract, policy: ComplexityPolicy, semaphore: asyncio.Semaphore
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect blast radius evidence using wikitoolkit over the EDITED symbols.

    `not_applicable` without any subprocess when symbols are declared but none is edited. A failed, stale, truncated
    or rootless query of an edited symbol keeps the metric `unknown` with the observed count as a lower bound.
    Details always carry `referenced_symbols` and `undeclared_modify_paths`.
    """
    async with semaphore:
        scope_details: Dict[str, object] = {}
        try:
            if not contract.contract_symbols:
                # `None` (legacy/missing coverage) is unknown; `()` (explicit
                # empty declaration) is not_applicable -- see spec §2 item 2 /
                # AC12. Callers that already know the contract is legacy
                # short-circuit before this collector runs (`_collect_all_evidence`),
                # but keep this branch correct standalone too.
                state = "unknown" if contract.contract_symbols is None else "not_applicable"
                reason = (
                    "Task contract does not declare contract_symbols (legacy/missing coverage)"
                    if state == "unknown"
                    else "Task contract explicitly declares zero contract symbols"
                )
                return (
                    {
                        "blast_symbols": MetricEvidence(
                            state=state,
                            reason=reason,
                            source="wiki_collector",
                        )
                    },
                    {},
                    {},
                    {},
                    {},
                )

            edited, referenced, undeclared = _partition_contract_symbols(contract)
            scope_details = {
                "referenced_symbols": list(referenced),
                "undeclared_modify_paths": list(undeclared),
            }
            if not edited:
                return (
                    {
                        "blast_symbols": MetricEvidence(
                            state="not_applicable",
                            reason="No declared contract symbol is in a file this task modifies",
                            source="wiki_collector",
                        )
                    },
                    {},
                    {},
                    {},
                    scope_details,
                )

            # The wiki plane is git-ignored and built only in the MAIN checkout,
            # so a linked worktree has none of its own (issue:9448f28680e0).
            # Resolve it ONCE here: pointing `--path` at the worktree made the
            # CLI exit 1 for every symbol, turning each assessment into a false
            # `unknown` that ComplexityPolicy then routed like `complex`.
            plane_root = await _resolve_wiki_plane_root(worktree, policy)
            if plane_root is None:
                return (
                    {
                        "blast_symbols": MetricEvidence(
                            state="unknown",
                            reason=_PLANE_UNAVAILABLE_REASON,
                            source="wiki_collector",
                        )
                    },
                    {},
                    {},
                    {},
                    scope_details,
                )

            impacted_ids: set = set()  # UNION across roots, not a sum of per-root lengths
            all_files: set = set()
            wiki_hashes = {}
            all_impacted_details = []
            # Any root that fails/times out/returns invalid JSON/reports
            # truncation makes the WHOLE measurement `unknown` (spec §2 item 2:
            # "Missing roots, failed queries, stale results or truncation are
            # unknown, with the observed count retained as a lower bound" --
            # never silently reported as a clean `ok` measurement).
            any_root_unreliable = False
            unreliable_reasons: List[str] = []

            # Analyze each edited symbol
            for symbol in edited:
                try:
                    # Run wikitoolkit symbols blast. `--path` is a `symbols
                    # blast`-level option (path_option decorates that leaf
                    # command specifically, not the top-level `wiki` group --
                    # verified in wiki/cli.py), so it must come AFTER "symbols
                    # blast" on the command line, not before "symbols".
                    cmd = [
                        "python",
                        "-m",
                        "parrot.knowledge.wiki.cli",
                        "symbols",
                        "blast",
                        "--path",
                        # The PLANE root, not the worktree: a linked worktree
                        # has no `.parrot/wiki` and would make the CLI exit 1.
                        # Already absolute (`collect_complexity` validates the
                        # worktree; the git-derived root is resolved), so
                        # `.absolute()` would be a redundant blocking pathlib
                        # call (ASYNC240).
                        str(plane_root),
                        "--depth",
                        "2",
                        "--no-inferred",
                        "--tests",
                        "--json",
                        symbol,
                    ]

                    result = await _run_subprocess(cmd, plane_root, policy.timeout_seconds, policy.max_output_bytes)

                    if result.returncode != 0:
                        any_root_unreliable = True
                        unreliable_reasons.append(f"{symbol}: exit {result.returncode}")
                        continue

                    # Parse output
                    try:
                        # The CLI's stdout may open with log/banner lines
                        # (navconfig prints them on import), so the JSON
                        # document is located first (issue:ef570a9cba6e).
                        blast_output, blast_json = _extract_json_object(result.stdout)

                        # Hash the evidence: the JSON document only, so a
                        # timestamped banner never changes the hash.
                        evidence_hash = hashlib.sha256(blast_json.encode()).hexdigest()
                        wiki_hashes[symbol] = evidence_hash

                        # Extract impacted symbol IDs (deduplicated union, not a
                        # per-root count sum -- two roots sharing 15 callers
                        # must report 15, not 30). Real CLI JSON shape (verified
                        # against BlastRadiusOutput/ImpactedSymbol in
                        # structural/service.py, serialized via model_dump in
                        # structural/tools.py): `impacted` is a list of
                        # {"symbol": {"symbol_id": ..., "stale": ..., ...},
                        # "via": ..., "distance": ..., "provenance": ...} --
                        # the id and staleness live on the NESTED "symbol"
                        # object, not on the impacted entry itself.
                        impacted_symbols = blast_output.get("impacted", [])
                        root = blast_output.get("root")
                        files = blast_output.get("files", [])
                        truncated = blast_output.get("truncated", False)

                        if root is None:
                            # Missing root: observed count is a lower bound only.
                            any_root_unreliable = True
                            unreliable_reasons.append(f"{symbol}: missing root")
                        elif isinstance(root, dict) and root.get("stale"):
                            # Stale root: the wiki index disagrees with the
                            # file on disk (spec §2 item 2: "stale results ...
                            # are unknown").
                            any_root_unreliable = True
                            unreliable_reasons.append(f"{symbol}: stale root")

                        symbol_ids: set = set()
                        any_impacted_stale = False
                        for item in impacted_symbols:
                            if not isinstance(item, dict):
                                continue
                            hit = item.get("symbol")
                            if not isinstance(hit, dict):
                                continue
                            symbol_id = hit.get("symbol_id")
                            if symbol_id:
                                symbol_ids.add(symbol_id)
                            if hit.get("stale"):
                                any_impacted_stale = True
                        impacted_ids.update(symbol_ids)
                        all_files.update(files)

                        if any_impacted_stale:
                            any_root_unreliable = True
                            unreliable_reasons.append(f"{symbol}: stale impacted symbol(s)")

                        if truncated:
                            any_root_unreliable = True
                            unreliable_reasons.append(f"{symbol}: truncated")

                        # Store details
                        all_impacted_details.append(
                            {
                                "symbol": symbol,
                                "impacted_count": len(symbol_ids),
                                "file_count": len(files),
                                "truncated": truncated,
                            }
                        )

                    except json.JSONDecodeError:
                        any_root_unreliable = True
                        unreliable_reasons.append(f"{symbol}: invalid JSON")
                        continue

                except Exception as exc:
                    any_root_unreliable = True
                    unreliable_reasons.append(f"{symbol}: {exc}")
                    continue

            total_impacted = len(impacted_ids)

            if any_root_unreliable:
                metric_state = "unknown"
                metric_value = total_impacted  # observed union is a LOWER BOUND
                metric_reason = "Blast radius incomplete (" + "; ".join(unreliable_reasons) + ")"
            else:
                metric_state = "ok"
                metric_value = total_impacted
                metric_reason = f"Union of impacted symbols across {len(edited)} edited contract symbols"

            return (
                {
                    "blast_symbols": MetricEvidence(
                        state=metric_state,
                        value=metric_value,
                        reason=metric_reason,
                        source="wiki_collector",
                    )
                },
                {},
                wiki_hashes,
                {},
                {"blast_details": all_impacted_details, "unique_files": sorted(all_files), **scope_details},
            )

        except asyncio.TimeoutError:
            return (
                {
                    "blast_symbols": MetricEvidence(
                        state="unknown",
                        reason="Wiki blast analysis timed out",
                        source="wiki_collector",
                    )
                },
                {},
                {},
                {},
                scope_details,
            )
        except Exception as e:
            return (
                {
                    "blast_symbols": MetricEvidence(
                        state="unknown",
                        reason=f"Wiki blast analysis failed: {str(e)}",
                        source="wiki_collector",
                    )
                },
                {},
                {},
                {},
                scope_details,
            )


async def _collect_scope_metrics(
    worktree: Path, task_file: Path, contract: ComplexityContract, policy: ComplexityPolicy
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect file scope and criteria metrics."""
    try:
        # Read task content
        full_task_path = worktree / task_file
        task_content = full_task_path.read_text(encoding="utf-8")

        # Count TOP-LEVEL acceptance criteria checkboxes, scoped to the
        # '## Acceptance Criteria' section and excluding fenced content and
        # nested/indented bullets (spec §2 item 4: "count top-level checkbox
        # criteria in the task's Acceptance Criteria section ... excluding
        # fenced code and nested explanatory bullets. Missing/malformed
        # sections are unknown."). A missing section is NOT a measured zero.
        ac_section = _extract_section(task_content, "Acceptance Criteria")
        criteria_count: Optional[int] = None
        if ac_section is not None:
            # Strip fenced blocks within the section before counting.
            unfenced = re.sub(r"```.*?```", "", ac_section, flags=re.DOTALL)
            criteria_count = 0
            for line in unfenced.splitlines():
                # Top-level only: no leading whitespace before the bullet marker.
                if re.match(r"^[-*]\s+\[[xX \-]\]\s+", line):
                    criteria_count += 1

        # Count file targets
        create_count = sum(1 for target in contract.targets if target.action == "CREATE")
        modify_count = sum(1 for target in contract.targets if target.action == "MODIFY")

        # Weighted file count: CREATE + 2*MODIFY
        weighted_files = create_count + 2 * modify_count

        # Module count (unique parent directories)
        parent_dirs = set()
        for target in contract.targets:
            parent = str(Path(target.path).parent)
            if parent == ".":
                parent = ""
            parent_dirs.add(parent)

        module_count = len(parent_dirs)

        if criteria_count is None:
            acceptance_criteria_evidence = MetricEvidence(
                state="unknown",
                reason="No '## Acceptance Criteria' section found",
                source="scope_collector",
            )
        else:
            acceptance_criteria_evidence = MetricEvidence(
                state="ok",
                value=criteria_count,
                reason="Top-level acceptance criteria checkboxes in the Acceptance Criteria section",
                source="scope_collector",
            )

        return (
            {
                "weighted_files": MetricEvidence(
                    state="ok",
                    value=weighted_files,
                    reason=f"{create_count} CREATE + 2*{modify_count} MODIFY targets",
                    source="scope_collector",
                ),
                "modules": MetricEvidence(
                    state="ok",
                    value=module_count,
                    reason="Unique target parent directories",
                    source="scope_collector",
                ),
                "acceptance_criteria": acceptance_criteria_evidence,
            },
            {},
            {},
            {},
            {
                "create_count": create_count,
                "modify_count": modify_count,
                # Sorted, not a raw `list(set(...))`: `_canonical_hash` only
                # sorts dict KEYS (`sort_keys=True`), never list contents, so
                # an unsorted set-derived list can serialize (and therefore
                # hash) differently across processes under hash randomization
                # -- undermining "same evidence/policy gives identical result".
                "parent_directories": sorted(parent_dirs),
            },
        )

    except Exception as e:
        return (
            {
                "weighted_files": MetricEvidence(
                    state="unknown",
                    reason=f"Scope metrics collection failed: {str(e)}",
                    source="scope_collector",
                ),
                "modules": MetricEvidence(
                    state="unknown",
                    reason=f"Module count collection failed: {str(e)}",
                    source="scope_collector",
                ),
                "acceptance_criteria": MetricEvidence(
                    state="unknown",
                    reason=f"Criteria count collection failed: {str(e)}",
                    source="scope_collector",
                ),
            },
            {},
            {},
            {},
            {},
        )


async def _collect_dependency_metrics(
    worktree: Path, task_file: Path, index_path: Path, contract: ComplexityContract, policy: ComplexityPolicy
) -> Tuple[Dict[str, MetricEvidence], Dict[str, Optional[str]], Dict[str, str], Dict[str, str], Dict[str, object]]:
    """Collect downstream dependency metrics."""
    try:
        # Read index file
        full_index_path = worktree / index_path
        index_content = full_index_path.read_text(encoding="utf-8")

        # Parse index as JSON
        try:
            index_data = json.loads(index_content)
        except json.JSONDecodeError:
            # Try to extract JSON from markdown if it's a markdown file
            if index_path.suffix.lower() in (".md", ".markdown"):
                # Extract JSON from code blocks
                json_match = re.search(r"```json\s*(\{.*?\})\s*```", index_content, re.DOTALL)
                if json_match:
                    index_data = json.loads(json_match.group(1))
                else:
                    raise
            else:
                raise

        # Extract task ID from task file
        task_id = _extract_task_id((worktree / task_file).read_text(encoding="utf-8"))

        # Handle both list and dict formats
        tasks_list = []
        if isinstance(index_data, dict):
            if "tasks" in index_data:
                tasks_list = index_data["tasks"]
            else:
                # Assume the dict itself is the tasks mapping
                tasks_list = list(index_data.values())
        elif isinstance(index_data, list):
            tasks_list = index_data

        # Build the reverse dependency graph (task_id -> tasks that declare
        # `depends_on` including it) once, then BFS from the direct
        # dependents to the full transitive closure. Spec §2 item 5: "count
        # distinct direct dependents and distinct transitive descendants ...
        # Deduplicate diamond paths ... The score uses transitive count;
        # direct count remains visible." A missing depends_on reference or a
        # cycle back to task_id "invalidates the dependency contract" --
        # reported as unknown rather than a silently-wrong number.
        known_ids: set = set()
        reverse_deps: Dict[str, List[str]] = {}
        for task_entry in tasks_list:
            if not isinstance(task_entry, dict):
                continue
            entry_id = task_entry.get("id")
            if entry_id:
                known_ids.add(entry_id)
            for dep in task_entry.get("depends_on") or []:
                reverse_deps.setdefault(dep, []).append(entry_id)

        # A depends_on reference to a task ID that is never itself declared
        # as a task entry anywhere in the index is dangling -- checked
        # index-wide (this invalidates "the dependency contract" as a whole,
        # not just this task's own downstream slice), not merely within the
        # subgraph reachable from task_id's own descendants.
        dangling = {dep for dep in reverse_deps if dep not in known_ids}

        direct_dependents = sorted(d for d in reverse_deps.get(task_id, []) if d)

        cycle_detected = False
        transitive: set = set()
        queue = list(direct_dependents)
        while queue:
            current = queue.pop(0)
            if current == task_id:
                cycle_detected = True
                continue
            if current is None or current in transitive or current not in known_ids:
                continue
            transitive.add(current)
            queue.extend(reverse_deps.get(current, []))

        if cycle_detected or dangling:
            reason = "Dependency graph invalid: "
            reason += "cycle detected" if cycle_detected else ""
            if dangling:
                reason += (", " if cycle_detected else "") + f"dangling reference(s) to {sorted(dangling)}"
            return (
                {
                    "downstream_tasks": MetricEvidence(
                        state="unknown",
                        reason=reason,
                        source="dependency_collector",
                    )
                },
                {},
                {},
                {},
                {"direct_dependents": direct_dependents},
            )

        downstream_count = len(transitive)

        return (
            {
                "downstream_tasks": MetricEvidence(
                    state="ok",
                    value=downstream_count,
                    reason=f"Transitive descendants of {task_id} ({len(direct_dependents)} direct)",
                    source="dependency_collector",
                )
            },
            {},
            {},
            {},
            {"direct_dependents": direct_dependents, "transitive_descendants": sorted(transitive)},
        )

    except Exception as e:
        return (
            {
                "downstream_tasks": MetricEvidence(
                    state="unknown",
                    reason=f"Dependency metrics collection failed: {str(e)}",
                    source="dependency_collector",
                )
            },
            {},
            {},
            {},
            {},
        )


class SubprocessResult:
    """Result of a subprocess execution."""

    def __init__(self, returncode: int, stdout: str, stderr: str):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


_SUBPROCESS_READ_CHUNK = 65536


def _function_qualnames(source: str) -> Dict[int, str]:
    """Map the line of every `def` / `async def` in `source` to its dotted qualname.

    Methods are `Class.method` and nested functions `outer.inner` (no `<locals>` segment).

    Args:
        source: Python source text.

    Returns:
        `{def line: qualname}` for every function in the module.

    Raises:
        SyntaxError: `source` does not parse.
    """
    qualnames: Dict[int, str] = {}

    def visit(node: ast.AST, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                qualname = f"{prefix}{child.name}"
                if not isinstance(child, ast.ClassDef):
                    qualnames[child.lineno] = qualname
                visit(child, f"{qualname}.")
            else:
                visit(child, prefix)

    visit(ast.parse(source), "")
    return qualnames


def _partition_contract_symbols(
    contract: ComplexityContract,
) -> Tuple[Tuple[str, ...], Tuple[str, ...], Tuple[str, ...]]:
    """Split declared symbols by whether the task edits their file.

    Args:
        contract: The task's parsed complexity contract.

    Returns:
        `(edited, referenced, undeclared_modify_paths)`, each in declaration order. `edited` holds the
        symbols whose path equals a MODIFY target; `undeclared_modify_paths` holds the Python MODIFY
        targets with no declared symbol. A malformed entry is never edited. Pure: no I/O.
    """
    symbols = contract.contract_symbols or ()
    modify_paths = [target.path for target in contract.targets if target.action == "MODIFY"]
    declared = {path: _declared_qualnames(symbols, path) for path in modify_paths}
    edited_ids = {f"sym:{path}#{name}" for path, names in declared.items() for name in names}
    edited = tuple(symbol for symbol in symbols if symbol in edited_ids)
    referenced = tuple(symbol for symbol in symbols if symbol not in edited_ids)
    undeclared = tuple(path for path in modify_paths if path.endswith((".py", ".pyi")) and not declared[path])
    return edited, referenced, undeclared


def _declared_qualnames(contract_symbols: Optional[Tuple[str, ...]], path: str) -> Tuple[str, ...]:
    """Return the qualnames `contract_symbols` declares for the file `path`.

    Args:
        contract_symbols: `sym:<repo-relative-path>#<qualname>` entries, or `None` (legacy task).
        path: Repo-relative path of one MODIFY target.

    Returns:
        The qualnames of the entries whose path part equals `path` exactly. `None`, entries
        for other files and malformed entries yield nothing.
    """
    prefix = f"sym:{path}#"
    return tuple(
        symbol[len(prefix) :] for symbol in (contract_symbols or ()) if symbol.startswith(prefix) and symbol != prefix
    )


def _match_modify_path(filename: Optional[str], worktree: Path, paths: Container[str]) -> Optional[str]:
    """Return the MODIFY target a ruff diagnostic's `filename` names, if any.

    Args:
        filename: The diagnostic's `filename`, or `None` when it has none.
        worktree: Worktree root the MODIFY paths are relative to.
        paths: Repo-relative paths of the Python MODIFY targets.

    Returns:
        The first of `filename` as given, relative to `worktree`, and relative to
        `worktree.resolve()` that is in `paths`; `None` when none is, or there is no `filename`.
    """
    if not filename:
        return None
    candidates = [filename]
    try:
        candidates.append(str(Path(filename).relative_to(worktree)))
    except ValueError:
        pass
    try:
        candidates.append(str(Path(filename).relative_to(worktree.resolve())))
    except (ValueError, OSError):
        pass
    return next((candidate for candidate in candidates if candidate in paths), None)


def _scope_file_values(
    worktree: Path, path: str, file_diagnostics: List[Tuple[dict, int]], declared: Tuple[str, ...]
) -> Optional[List[int]]:
    """Select the C901 values of one MODIFY file that fall inside its declared symbols.

    Args:
        worktree: Worktree root `path` is relative to.
        path: Repo-relative path of the MODIFY target.
        file_diagnostics: `(diagnostic, value)` pairs matched to `path`.
        declared: Qualnames the contract declares for `path`.

    Returns:
        The values of the diagnostics located in a declared symbol (or nested in one), i.e.
        the `"symbols"` rule. `None` means the whole-file rule applies: nothing is declared,
        the file cannot be read or parsed, a diagnostic does not map to a function, or no
        diagnostic falls inside a declared symbol.
    """
    if not declared:
        return None
    try:
        qualnames = _function_qualnames((worktree / path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError) as exc:
        logger.debug("Cyclomatic scope falls back to whole-file for %s: %s", path, exc)
        return None
    in_scope: List[int] = []
    for diagnostic, value in file_diagnostics:
        row = (diagnostic.get("location") or {}).get("row")
        if not isinstance(row, int) or row not in qualnames:
            return None
        qualname = qualnames[row]
        if any(qualname == name or qualname.startswith(f"{name}.") for name in declared):
            in_scope.append(value)
    return in_scope or None


def _scope_cyclomatic_values(
    worktree: Path, diagnostics: List[dict], contract: ComplexityContract
) -> Tuple[List[int], int, Dict[str, str]]:
    """Select the C901 values that count for the task.

    Args:
        worktree: Worktree root the MODIFY paths are relative to.
        diagnostics: Ruff diagnostics with `code == "C901"`.
        contract: The task's complexity contract.

    Returns:
        `(counted_values, file_max, scope_by_path)`: the values that count, the maximum over
        every C901 value seen (`0` when there are none), and the rule applied to each Python
        MODIFY path (`"symbols"` or `"file"`).
    """
    # Value of a diagnostic: the first integer of "`name` is too complex (N > 0)".
    # A diagnostic with no match is skipped, as the old inline loop did.
    valued: List[Tuple[dict, int]] = []
    for diagnostic in diagnostics:
        match = re.search(r"\((\d+)\s*>", diagnostic.get("message", ""))
        if match:
            valued.append((diagnostic, int(match.group(1))))
    file_max = max((value for _, value in valued), default=0)

    python_modify_paths = [
        target.path
        for target in contract.targets
        if target.action == "MODIFY" and target.path.endswith((".py", ".pyi"))
    ]

    # Group diagnostics by MODIFY Python target. `filename` is matched as
    # given, then relative to `worktree`, then relative to
    # `worktree.resolve()`; a diagnostic with no `filename`, or one that
    # matches no target, ALWAYS counts.
    by_path: Dict[str, List[Tuple[dict, int]]] = {path: [] for path in python_modify_paths}
    unmatched: List[Tuple[dict, int]] = []
    for diagnostic, value in valued:
        matched_path = _match_modify_path(diagnostic.get("filename"), worktree, by_path)
        if matched_path is None:
            unmatched.append((diagnostic, value))
        else:
            by_path[matched_path].append((diagnostic, value))

    counted: List[int] = [value for _, value in unmatched]
    scope_by_path: Dict[str, str] = {}
    for path in python_modify_paths:
        file_diagnostics = by_path[path]
        declared = _declared_qualnames(contract.contract_symbols, path)
        in_scope = _scope_file_values(worktree, path, file_diagnostics, declared)
        if in_scope is None:
            scope_by_path[path] = "file"
            counted.extend(value for _, value in file_diagnostics)
        else:
            scope_by_path[path] = "symbols"
            counted.extend(in_scope)

    return counted, file_max, scope_by_path


async def _read_bounded(stream: asyncio.StreamReader, max_bytes: int) -> bytes:
    """Drain `stream` to EOF, retaining at most `max_bytes` bytes.

    Reads fixed chunks; once `max_bytes` is reached, later chunks are
    discarded but the stream keeps being drained so the child process
    never blocks on a full pipe (spec FEAT-663 §7).
    """
    buf = bytearray()
    while True:
        chunk = await stream.read(_SUBPROCESS_READ_CHUNK)
        if not chunk:
            return bytes(buf)
        if len(buf) < max_bytes:
            buf.extend(chunk[: max_bytes - len(buf)])


def _extract_json_object(stdout: str) -> Tuple[Dict[str, object], str]:
    """Return the JSON object printed in `stdout` and its exact source text.

    A CLI that imports `parrot` may print log or banner lines on stdout before
    its `--json` document. The whole text is tried first; otherwise the first
    line-initial `{` that starts a decodable JSON object is used, and anything
    after that object is ignored.

    Args:
        stdout: Captured standard output of the command.

    Returns:
        The decoded object and the substring of `stdout` it was decoded from.

    Raises:
        json.JSONDecodeError: When `stdout` holds no JSON object.
    """
    decoder = json.JSONDecoder()
    first_error: Optional[json.JSONDecodeError] = None
    position = 0
    while position < len(stdout):
        if stdout[position] == "{":
            try:
                value, end = decoder.raw_decode(stdout, position)
            except json.JSONDecodeError as exc:
                first_error = first_error or exc
            else:
                if isinstance(value, dict):
                    return value, stdout[position:end]
        newline = stdout.find("\n", position)
        if newline == -1:
            break
        position = newline + 1
        while position < len(stdout) and stdout[position] in " \t\r":
            position += 1
    if first_error is not None:
        raise first_error
    raise json.JSONDecodeError("no JSON object in output", stdout, 0)


async def _run_subprocess(cmd: List[str], cwd: Path, timeout_seconds: int, max_output_bytes: int) -> SubprocessResult:
    """Run a subprocess with output bounded in bytes during capture.

    stdout/stderr drains and the process wait run concurrently under one
    timeout. The byte bound is applied while reading (never buffering the
    full output), and decoding happens after the bound with
    errors="replace" so a split multibyte sequence cannot raise.
    """
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    try:
        stdout_b, stderr_b, _ = await asyncio.wait_for(
            asyncio.gather(
                _read_bounded(proc.stdout, max_output_bytes),
                _read_bounded(proc.stderr, max_output_bytes),
                proc.wait(),
            ),
            timeout=timeout_seconds,
        )
        return SubprocessResult(
            proc.returncode,
            stdout_b.decode("utf-8", errors="replace"),
            stderr_b.decode("utf-8", errors="replace"),
        )

    except (asyncio.TimeoutError, asyncio.CancelledError):
        # Kill and reap on EITHER a timeout OR the awaiting task being
        # cancelled (spec §7: "cancellation must terminate and reap their
        # processes") -- only handling TimeoutError left a cancelled
        # collection's subprocess un-reaped.
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass  # Process already finished
        raise
