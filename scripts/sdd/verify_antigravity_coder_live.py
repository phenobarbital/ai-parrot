"""FEAT-966 Tier 2: drive a real `parrot mcp-local sdd-coder` server over stdio against Antigravity seats.

Usage: python scripts/sdd/verify_antigravity_coder_live.py --backend both [--native-agy] [--out artifacts/logs] [--keep]
Exit: 0 every requested backend merged; 1 otherwise; 2 missing prerequisite.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence

logger = logging.getLogger("verify_antigravity_coder_live")

FEATURE_ID = "FEAT-966"
FEATURE_SLUG = "antigravity-coder-live"
TASK_ID = "TASK-9661"
AGY_MODEL_DEFAULT = "gemini-4-neon-medium"
ANTIGRAVITY_MODEL_DEFAULT = "gemini-4-neon"
PRICING_TABLE = (
    Path(__file__).resolve().parents[2]
    / "packages"
    / "ai-parrot"
    / "src"
    / "parrot"
    / "observability"
    / "cost"
    / "pricing"
    / "google.json"
)
ESTIMATE_LABEL = "estimate (model tokens only; excludes tool usage)"
PARTIAL_LABEL = "partial — not the billed total"
UNKNOWN_LABEL = "unknown — no cost reported"
WAIT_SLICE_S = 300
WAIT_SLICES = 8


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for the Tier 2 verification."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--backend", choices=("google_antigravity", "google_coding", "both"), default="both")
    parser.add_argument(
        "--native-agy", action="store_true", help="agy-hosted worker parity probe (not implemented: exits 2)"
    )
    parser.add_argument("--out", type=Path, default=Path("artifacts/logs"))
    parser.add_argument("--keep", action="store_true", help="keep the disposable repository")
    return parser


def _run_checked(command: Sequence[str], *, cwd: Path, env: Optional[Mapping[str, str]] = None) -> None:
    """Run a setup command without leaking its output into the MCP stream."""
    completed = subprocess.run(
        list(command),
        cwd=str(cwd),
        env=dict(env) if env is not None else None,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-2000:]
        raise RuntimeError(f"command failed ({completed.returncode}): {' '.join(command)}: {detail}")


def _write_mini_feature(root: Path) -> None:
    """Write the disposable feature's spec, index and one executable task."""
    (root / "sdd" / "specs").mkdir(parents=True, exist_ok=True)
    (root / "sdd" / "tasks" / "active").mkdir(parents=True, exist_ok=True)
    (root / "sdd" / "tasks" / "index").mkdir(parents=True, exist_ok=True)
    (root / "sdd" / "specs" / f"{FEATURE_SLUG}.spec.md").write_text(
        f"# {FEATURE_ID}: Antigravity live verification\n\nA disposable Tier 2 verification feature.\n",
        encoding="utf-8",
    )
    task_path = root / "sdd" / "tasks" / "active" / f"{TASK_ID}-mini-feature.md"
    task_path.write_text(
        f"""# {TASK_ID}: Add a tiny greeting function

**Feature**: {FEATURE_ID} — {FEATURE_SLUG}
**Status**: pending
**Depends-on**: none

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `mini_feature.py` | CREATE | greeting function |
| `test_mini_feature.py` | CREATE | focused passing test |

## Acceptance Criteria

- [ ] `greet(name)` returns `Hello, {{name}}!`.
- [ ] The focused pytest command passes.

## Complexity Contract

```json
{{
  "schema_version": 1,
  "targets": [
    {{"path": "mini_feature.py", "action": "CREATE"}},
    {{"path": "test_mini_feature.py", "action": "CREATE"}}
  ],
  "contract_symbols": []
}}
```

## Validation Commands

- `python -m pytest -q test_mini_feature.py`
""",
        encoding="utf-8",
    )
    index = {
        "feature": FEATURE_SLUG,
        "feature_id": FEATURE_ID,
        "spec": f"sdd/specs/{FEATURE_SLUG}.spec.md",
        "type": "feature",
        "base_branch": "dev",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "completed_at": None,
        "tasks": [
            {
                "id": TASK_ID,
                "feature_id": FEATURE_ID,
                "feature": FEATURE_SLUG,
                "status": "pending",
                "depends_on": [],
                "file": f"sdd/tasks/active/{TASK_ID}-mini-feature.md",
            }
        ],
    }
    (root / "sdd" / "tasks" / "index" / f"{FEATURE_SLUG}.json").write_text(
        json.dumps(index, indent=2) + "\n", encoding="utf-8"
    )


def provision_repo(root: Path, *, with_agy_hook: bool) -> Path:
    """Create a git-initialised mini feature and optionally install the AGY hook.

    Args:
        root: Disposable repository path.
        with_agy_hook: Whether the official portable AGY hook must be installed and verified.

    Returns:
        The absolute disposable repository path.

    Raises:
        RuntimeError: If git setup, installer execution or hook verification fails.
    """
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    ignored = "artifacts/\n.sdd-coder/\n__pycache__/\n.pytest_cache/\n"
    _run_checked(("git", "init", "-b", "dev"), cwd=root)
    _run_checked(("git", "config", "user.name", "antigravity-verifier"), cwd=root)
    _run_checked(("git", "config", "user.email", "antigravity-verifier@example.invalid"), cwd=root)
    (root / "README.md").write_text("Disposable FEAT-966 verification repository.\n", encoding="utf-8")
    (root / ".gitignore").write_text(ignored, encoding="utf-8")
    _write_mini_feature(root)
    _run_checked(("git", "add", "-A"), cwd=root)
    _run_checked(("git", "commit", "-m", "test: seed live verification feature"), cwd=root)
    _run_checked(("git", "checkout", "-b", f"feat-{FEATURE_ID}-{FEATURE_SLUG}"), cwd=root)

    if with_agy_hook:
        environment = os.environ.copy()
        environment["PARROT_PROJECT"] = str(root)
        _run_checked(
            ("parrot", "sdd", "install", "--host", "google", "--portable", "--path", str(root)),
            cwd=root,
            env=environment,
        )
        from parrot.flows.dev_loop.feature_launcher import _require_agy_hooks  # noqa: PLC0415

        _require_agy_hooks(root)
        # Attempt worktrees only see committed files, so the hook must be part of the feature branch.
        _run_checked(("git", "add", "-A"), cwd=root)
        _run_checked(("git", "commit", "--allow-empty", "-m", "test: install managed AGY hook"), cwd=root)
    return root


def _uninstall_agy_hook(repo: Path) -> None:
    """Remove the hook install of a disposable repository, including its global agy rule ownership."""
    try:
        _run_checked(("parrot", "sdd", "uninstall", "--host", "google", "--path", str(repo)), cwd=repo)
    except (OSError, RuntimeError):
        logger.warning("could not uninstall the agy hook of %s; check ~/.gemini/antigravity-cli", repo, exc_info=True)


def _write_toolkit_config(repo: Path, backend: str) -> Path:
    """Write a config containing only the requested MCP seat."""
    model = os.environ.get(
        "PARROT_LIVE_ANTIGRAVITY_API_MODEL" if backend == "google_antigravity" else "PARROT_LIVE_AGY_MODEL",
        ANTIGRAVITY_MODEL_DEFAULT if backend == "google_antigravity" else AGY_MODEL_DEFAULT,
    )
    base = repo.resolve().parent
    # The engine needs a durable root outside the worktree base; without one its task gate refuses every merge.
    telemetry = base.parent / f"{backend}-telemetry"
    config = f"""toolkits:
  sdd-coder:
    class: parrot.flows.dev_loop.sdd_coder.toolkit.SddCoderToolkit
    kwargs:
      worktree_base_path: {json.dumps(str(base))}
      telemetry_dir: {json.dumps(str(telemetry))}
      roster:
        - {{label: {backend}, kind: mcp, backend: {backend}, model: {model}}}
"""
    path = base / "mcp-toolkits.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(config, encoding="utf-8")
    return path


async def _call_tool(session: Any, name: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
    """Call one MCP tool and decode its structured CoderResult payload."""
    result = await session.call_tool(name, dict(arguments))
    if getattr(result, "isError", False):
        raise RuntimeError(f"{name} returned an MCP error")
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict) and structured:
        payload: Any = structured
    else:
        payload = None
        for item in getattr(result, "content", ()):
            text = getattr(item, "text", None)
            if text:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    continue
                break
    if not isinstance(payload, dict):
        raise RuntimeError(f"{name} returned no structured payload")
    if payload.get("status") == "error":
        error = payload.get("error") or {}
        raise RuntimeError(f"{name} failed: {error.get('code', 'unknown')}")
    return payload.get("data", payload)


async def _wait_for_job(session: Any, job_id: str) -> Dict[str, Any]:
    """Wait in bounded ``coder_wait`` slices until the job leaves the ``running`` state.

    Raises:
        RuntimeError: If the job is still running after ``WAIT_SLICES`` slices.
    """
    for _ in range(WAIT_SLICES):
        data = await _call_tool(session, "coder_wait", {"job_id": job_id, "timeout_seconds": WAIT_SLICE_S})
        if data.get("state") != "running":
            return data
    raise RuntimeError(f"job {job_id} still running after {WAIT_SLICES * WAIT_SLICE_S} seconds")


def _attempt_projections(repo: Path) -> list[Dict[str, Any]]:
    """Read attempt journals and map them to the report vocabulary."""
    from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, measurement_projection  # noqa: PLC0415

    rows: list[Dict[str, Any]] = []
    for journal in sorted((repo / ".sdd-coder" / "jobs").glob("*.json")):
        try:
            job = json.loads(journal.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("could not read job journal %s", journal)
            continue
        for task in job.get("tasks", []):
            for attempt in task.get("attempts", []):
                usage = attempt.get("usage") or {}
                attempt_uid = attempt.get("attempt_uid") or f"{journal.stem}-{task.get('task_id', TASK_ID)}"
                row = AttemptUsageRow(
                    ts=attempt.get("started_at", ""),
                    attempt_uid=attempt_uid,
                    job_id=job.get("job_id", journal.stem),
                    feature_id=FEATURE_ID,
                    task_id=task.get("task_id", TASK_ID),
                    attempt=attempt.get("attempt", 1),
                    seat_label=attempt.get("seat_label", ""),
                    backend=attempt.get("backend", ""),
                    configured_model=attempt.get("model", ""),
                    resolved_model=attempt.get("resolved_model", attempt.get("model", "")),
                    duration_s=attempt.get("duration_s", 0.0),
                    turns=attempt.get("turns", 0),
                    terminal=attempt.get("terminal", "completed"),
                    error_class=attempt.get("error_class", ""),
                    declared_files=attempt.get("declared_files"),
                    declared_files_known=attempt.get("declared_files_known", False),
                    provider_input_tokens=usage.get("input_tokens"),
                    provider_output_tokens=usage.get("output_tokens"),
                    execution_id=attempt.get("execution_id", ""),
                    total_cost_usd=usage.get("total_cost_usd"),
                    cost_source=usage.get("cost_source")
                    or ("provider" if usage.get("total_cost_usd") is not None else "unavailable"),
                    cost_coverage=usage.get("cost_coverage") or "unknown",
                )
                rows.append(measurement_projection(row))
    return rows


def _seat_totals(repo: Path) -> Dict[str, Any]:
    """Totals over every attempt of the repository's single seat, by the seat-summary aggregation rules."""
    from parrot.flows.dev_loop.sdd_coder.summary import load_jobs, summarize_job_seats  # noqa: PLC0415

    summaries = summarize_job_seats(load_jobs(str(repo)))
    if len(summaries) != 1:
        return {}
    seat = summaries[0]
    return {
        "wall_clock_s": seat.duration_s,
        "input_tokens": seat.input_tokens,
        "output_tokens": seat.output_tokens,
        "cost_usd": seat.cost_usd,
        "cost_source": seat.cost_source,
        "cost_coverage": seat.cost_coverage,
    }


async def run_backend(repo: Path, backend: str) -> Dict[str, Any]:
    """Run the worker lifecycle over a real MCP stdio server for one backend."""
    from mcp import ClientSession, StdioServerParameters  # noqa: PLC0415
    from mcp.client.stdio import stdio_client  # noqa: PLC0415

    config_path = _write_toolkit_config(repo, backend)
    execution_id = str(uuid.uuid4())
    server_env = os.environ.copy()
    server_env["PARROT_PROJECT"] = str(repo)
    server_env["WORKTREE_BASE_PATH"] = str(config_path.parent)
    parameters = StdioServerParameters(
        command="parrot",
        args=["mcp-local", "sdd-coder", "--config", str(config_path)],
        env=server_env,
    )
    merges: list[bool] = []
    tests_passed = False
    task_ids = [TASK_ID]
    try:
        async with stdio_client(parameters) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                await _call_tool(
                    session,
                    "coder_begin_execution",
                    {"feature": FEATURE_ID, "worktree": str(repo), "execution_id": execution_id},
                )
                plan = await _call_tool(
                    session, "coder_plan", {"feature": FEATURE_ID, "worktree": str(repo), "execution_id": execution_id}
                )
                task_ids = list(plan.get("pending") or task_ids)
                run = await _call_tool(
                    session,
                    "coder_run_chunk",
                    {"feature": FEATURE_ID, "worktree": str(repo), "task_ids": task_ids, "execution_id": execution_id},
                )
                job_id = run.get("job_id")
                if not job_id:
                    raise RuntimeError("coder_run_chunk returned no job_id")
                await _wait_for_job(session, job_id)
                for task_id in task_ids:
                    merge = await _call_tool(
                        session,
                        "coder_merge",
                        {
                            "feature": FEATURE_ID,
                            "worktree": str(repo),
                            "task_id": task_id,
                            "execution_id": execution_id,
                        },
                    )
                    merges.append(merge.get("outcome") == "merged")
                completed = await asyncio.to_thread(
                    subprocess.run,
                    [sys.executable, "-m", "pytest", "-q", "test_mini_feature.py"],
                    cwd=str(repo),
                    capture_output=True,
                    text=True,
                    timeout=300,
                    check=False,
                )
                tests_passed = completed.returncode == 0
                await _call_tool(
                    session,
                    "coder_cleanup",
                    {"feature": FEATURE_ID, "worktree": str(repo), "execution_id": execution_id},
                )
                await _call_tool(session, "coder_end_execution", {"execution_id": execution_id})
    except Exception:
        logger.exception("backend verification failed for %s", backend)
        outcome = "failed"
    else:
        outcome = "merged" if merges and all(merges) and tests_passed else "failed"

    attempts = _attempt_projections(repo)
    measurement = (
        dict(attempts[-1])
        if attempts
        else {
            "wall_clock_s": None,
            "input_tokens": None,
            "output_tokens": None,
            "cost_usd": None,
            "cost_source": "unavailable",
            "cost_coverage": "unknown",
            "backend": backend,
            "configured_model": None,
            "resolved_model": None,
            "turns": None,
            "outcome": outcome,
        }
    )
    if attempts:
        measurement.update(_seat_totals(repo))
    measurement.update({"backend": backend, "outcome": outcome, "tests_passed": tests_passed, "attempts": attempts})
    return measurement


def _pricing_sha256() -> Optional[str]:
    """Return the checked-in Google pricing table hash, when available."""
    try:
        digest = hashlib.sha256()
        with PRICING_TABLE.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _coverage_label(rows: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """Return the label of an incomplete report; ``None`` only when every cost is known with one coverage."""
    known = [row for row in rows if row.get("cost_usd") is not None]
    if not known:
        return UNKNOWN_LABEL
    coverages = {row.get("cost_coverage") for row in rows}
    if len(known) != len(rows) or len(coverages) != 1 or "partial" in coverages:
        return PARTIAL_LABEL
    return None


def write_reports(rows: Sequence[Mapping[str, Any]], out: Path) -> tuple[Path, Path]:
    """Write JSON and Markdown reports with explicit estimate/coverage labels."""
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = out / f"antigravity-coder-{timestamp}.json"
    markdown_path = out / f"antigravity-coder-{timestamp}.md"
    pricing_sha = _pricing_sha256()
    partial_label = _coverage_label(rows)
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "pricing_table_estimate": {
            "label": ESTIMATE_LABEL,
            "pricing_table_sha256": pricing_sha,
            "excluded_charge_categories": ["tool usage"],
        },
        "coverage": partial_label or "complete",
        "rows": [dict(row) for row in rows],
    }
    json_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = [
        "# Antigravity coder live verification",
        "",
        f"- Pricing label: **{ESTIMATE_LABEL}**",
        f"- Pricing table SHA-256: `{pricing_sha or 'unknown'}`",
        "- Excluded charge categories: tool usage",
        f"- Coverage: **{partial_label or 'complete'}**",
        "",
        "| Backend | Outcome | Tests passed | Wall clock s | Input tokens | Output tokens | Cost USD | Cost source "
        "| Cost coverage |",
        "|---|---|---:|---:|---:|---:|---:|---|---|",
    ]
    for row in rows:
        columns = (
            "backend",
            "outcome",
            "tests_passed",
            "wall_clock_s",
            "input_tokens",
            "output_tokens",
            "cost_usd",
            "cost_source",
            "cost_coverage",
        )
        lines.append("| " + " | ".join("unknown" if row.get(key) is None else str(row[key]) for key in columns) + " |")
    markdown_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return json_path, markdown_path


def _configured_api_key(name: str) -> Optional[str]:
    """Read one setting through navconfig, which changes the process working directory on first import."""
    try:
        from navconfig import config  # noqa: PLC0415
    except ImportError:
        return None
    return config.get(name)


def _has_api_key() -> bool:
    """Whether an API key is available, exporting a navconfig-only one so the MCP server inherits it."""
    names = ("GEMINI_API_KEY", "GOOGLE_API_KEY")
    if any(os.environ.get(name) for name in names):
        return True
    for name in names:
        value = _configured_api_key(name)
        if value:
            os.environ[name] = value
            return True
    return False


def _missing_prerequisite(backends: Sequence[str], *, native_agy: bool) -> Optional[str]:
    """Return one missing prerequisite, if any, before starting a server."""
    if "google_antigravity" in backends and not _has_api_key():
        return "GEMINI_API_KEY or GOOGLE_API_KEY is required for google_antigravity"
    if "google_coding" in backends or native_agy:
        agy = shutil.which("agy")
        if not agy:
            return "the official agy CLI is required for google_coding"
        if "snap" in Path(agy).parts:
            return "the snap agy CLI is unsupported; install the official agy build"
    return None


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Exit 0 when every requested backend merged; 1 otherwise; 2 on a missing prerequisite."""
    args = build_parser().parse_args(argv)
    if args.native_agy:
        logger.error("--native-agy is not implemented: no parity probe would run")
        return 2
    backends = ("google_antigravity", "google_coding") if args.backend == "both" else (args.backend,)
    # Resolved before the key lookup, which may change the working directory.
    output_dir = args.out.resolve()
    missing = _missing_prerequisite(backends, native_agy=args.native_agy)
    if missing:
        logger.error("missing prerequisite: %s", missing)
        return 2

    disposable = Path(tempfile.mkdtemp(prefix="antigravity-coder-"))
    rows: list[Dict[str, Any]] = []
    try:
        for backend in backends:
            # One repository per backend: a second seat must not find the first one's files or journals.
            try:
                repo = provision_repo(disposable / backend / "repo", with_agy_hook=backend == "google_coding")
            except Exception:
                logger.exception("verification prerequisite setup failed")
                return 2
            try:
                rows.append(asyncio.run(run_backend(repo, backend)))
            finally:
                if backend == "google_coding":
                    _uninstall_agy_hook(repo)
        write_reports(rows, output_dir)
        exit_code = 0 if all(row.get("outcome") == "merged" for row in rows) else 1
        sys.stdout.write(f"antigravity coder verification: {len(rows)} backend(s), exit={exit_code}\n")
        return exit_code
    except Exception:
        logger.exception("verification setup failed")
        return 1
    finally:
        if not args.keep:
            shutil.rmtree(disposable, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
