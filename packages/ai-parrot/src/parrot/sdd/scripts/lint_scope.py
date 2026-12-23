"""Shared diff-scoped SDD lint command; delegates all writes to the engine pass."""

from __future__ import annotations

import argparse
import asyncio
import math
from pathlib import Path

import click


def _positive_finite(value: str) -> float:
    """Parse a finite, strictly positive number of seconds."""
    try:
        seconds = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number: {value!r}") from exc
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError(f"must be finite and > 0: {value!r}")
    return seconds


def _skip_reason(entry: str) -> str:
    """Return the reason code of a ``<path>: <reason> <detail>`` skip entry."""
    head, sep, rest = entry.partition(": ")
    return rest.split(" ", 1)[0] if sep else ""


def main(argv: list[str] | None = None) -> int:
    """Parse check/apply, emit LintReport JSON, and return the specified 0/1/2."""
    parser = argparse.ArgumentParser(prog="parrot sdd lint")
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb in ("check", "apply"):
        sub = verbs.add_parser(verb)
        sub.add_argument("--worktree", required=True)
        sub.add_argument("--base", required=True)
        sub.add_argument("--path", action="append", default=[])
        sub.add_argument("--deadline-s", type=_positive_finite)
        if verb == "apply":
            sub.add_argument("--commit-message", default="style: apply diff-scoped SDD lint")
    args = parser.parse_args(argv)

    # Lazy imports: help/mounting must not load provider SDKs.
    from parrot.flows.dev_loop.procs import run_bounded
    from parrot.flows.dev_loop.sdd_coder.fidelity import has_path_placeholder
    from parrot.flows.dev_loop.sdd_coder.lint import _lint_deadline, run_lint_pass
    from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport, RosterConfig
    from parrot.mcp.local_cli import _resolve_root_and_config
    from parrot.mcp.toolkit_config import load_toolkits_config

    worktree = Path(args.worktree).resolve()
    if not worktree.is_dir():
        click.echo(f"error: not a directory: {worktree}", err=True)
        return 2

    # Resolve the supplied base to a commit and merge-base once.
    rc, base_out, base_err = asyncio.run(
        run_bounded(["git", "rev-parse", "--verify", f"{args.base}^{{commit}}"], cwd=str(worktree))
    )
    if rc != 0:
        click.echo(f"error: cannot resolve base {args.base!r}: {base_err.strip()}", err=True)
        return 2
    base_commit = base_out.strip()
    rc, mb_out, mb_err = asyncio.run(run_bounded(["git", "merge-base", base_commit, "HEAD"], cwd=str(worktree)))
    if rc != 0:
        click.echo(f"error: cannot resolve merge-base: {mb_err.strip()}", err=True)
        return 2
    merge_base = mb_out.strip()

    # NUL-delimited changed-Python-file discovery when paths are omitted. "*.py" must stay a glob here:
    # under --literal-pathspecs it names one file called "*.py", so the pass silently lints nothing.
    paths: list[str] = list(args.path)
    if not paths:
        rc, diff_out, diff_err = asyncio.run(
            run_bounded(
                [
                    "git",
                    "diff",
                    "--name-only",
                    "-z",
                    "--diff-filter=ACMR",
                    merge_base,
                    "HEAD",
                    "--",
                    "*.py",
                ],
                cwd=str(worktree),
            )
        )
        if rc != 0:
            click.echo(f"error: cannot list changed files: {diff_err.strip()}", err=True)
            return 2
        paths = [p for p in diff_out.split("\0") if p]

    # Reject absolute/traversal/unsafe paths; an explicit unchanged path grants no ownership.
    safe_paths: list[str] = []
    for raw in paths:
        # Only explicit operands: a discovered file literally named with <NNN> is not a placeholder typed by a caller.
        if args.path and has_path_placeholder(raw):
            click.echo(f"error: literal <NNN> placeholder path not allowed: {raw}", err=True)
            return 2
        p = Path(raw)
        if p.is_absolute() or ".." in p.parts:
            click.echo(f"error: unsafe path: {raw}", err=True)
            return 2
        safe_paths.append(p.as_posix())

    # Load the engine's roster policy through the verified MCP config resolver/loader.
    root, config_path = _resolve_root_and_config(worktree, None, None)
    try:
        toolkits = load_toolkits_config(root, config_path=config_path)
    except ValueError as exc:
        report = LintReport(skipped=[f".: invalid_config {exc}"])
        click.echo(report.model_dump_json())
        return 2

    section = toolkits.toolkits.get("sdd-coder")
    if section is None or not section.enabled:
        lint_config = LintConfig()
    else:
        kwargs = section.kwargs or {}
        try:
            roster = RosterConfig(
                seats=kwargs["roster"],
                lint=kwargs.get("lint") or {},
                feedback=kwargs.get("feedback") or {},
                suspension_policy=kwargs.get("suspension_policy") or {},
            )
        except (ValueError, KeyError, TypeError) as exc:
            report = LintReport(skipped=[f".: invalid_config {exc}"])
            click.echo(report.model_dump_json())
            return 2
        lint_config = roster.lint

    # Force changed-lines scope; report the exact engine-only file-scope note once.
    skipped: list[str] = []
    if lint_config.format_scope == "file":
        skipped.append(".: out_of_scope format_scope=file is engine-only")
        lint_config = lint_config.model_copy(update={"format_scope": "changed-lines"})

    # check and roster autofix=False must never recover journals or write source/index/commits.
    autofix = args.verb == "apply" and lint_config.autofix
    effective = lint_config.model_copy(update={"autofix": autofix})

    commit_message = getattr(args, "commit_message", "style: apply diff-scoped SDD lint")

    async def _run() -> LintReport:
        with _lint_deadline(args.deadline_s):
            return await run_lint_pass(
                str(worktree),
                safe_paths,
                config=effective,
                commit_message=commit_message,
                diff_base=merge_base,
            )

    report = asyncio.run(_run())
    if skipped:
        report.skipped = skipped + report.skipped
    click.echo(report.model_dump_json())

    # Exact spec exit precedence: 1 > 2 > 0.
    if report.errors:
        return 1
    failure_reasons = {
        "scope_unavailable",
        "invalid_config",
        "dirty_worktree",
        "stale_snapshot",
        "tool_unavailable",
        "tool_failed",
        "interrupted_pass",
        "deadline_exceeded",
    }
    if report.tool_error or any(_skip_reason(entry) in failure_reasons for entry in report.skipped):
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
