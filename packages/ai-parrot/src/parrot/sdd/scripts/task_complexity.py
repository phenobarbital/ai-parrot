"""Report how many pending tasks of a per-spec index would route to a strong seat, and why (FEAT-1040)."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import click


def _inside(root: Path, path: Path) -> Path:
    """Return `path` relative to `root`; raise ValueError when it resolves outside."""
    return (root / path).resolve().relative_to(root)


async def assess_index(root: Path, index_path: Path) -> Dict[str, Any]:
    """Assess every pending task of a per-spec index with the default policy.

    Args:
        root: Repository root.
        index_path: Per-spec index, absolute or relative to `root`.

    Returns:
        `tasks`, `strong`, `measured` and `strong_pct`. A task that cannot be evaluated yet is
        `unmeasured` with its error and is left out of the percentage.

    Raises:
        ValueError: The index or a task path is outside `root`, or the index is malformed.
        OSError: The index cannot be read.
    """
    from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_collectors import collect_complexity
    from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityPolicy

    root = await asyncio.to_thread(root.resolve)
    index_rel = _inside(root, index_path)
    policy = ComplexityPolicy()

    try:
        data = json.loads((root / index_rel).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"index is not valid JSON: {index_rel}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise ValueError(f"index is malformed: {index_rel}: expected an object with a 'tasks' list")

    rows: List[Dict[str, Any]] = []
    strong = 0
    measured = 0
    for entry in data["tasks"]:
        if not isinstance(entry, dict) or entry.get("status") != "pending":
            continue
        task_id = str(entry.get("id", ""))
        row: Dict[str, Any] = {
            "id": task_id,
            "classification": None,
            "points": None,
            "reason_codes": [],
            "high_impact": [],
            "undeclared_modify_paths": [],
            "error": None,
        }
        task_file = entry.get("file")
        if not task_file:
            row["error"] = "index entry has no 'file'"
            rows.append(row)
            continue
        task_rel = _inside(root, Path(str(task_file)))  # outside root propagates (exit 2)
        try:
            evidence = await collect_complexity(root, task_rel, index_rel, policy)
            assessment = evaluate_complexity(evidence, policy)
        except ValueError as exc:
            # A task that cannot be evaluated yet (missing MODIFY target, existing
            # CREATE target, unreadable file) is unmeasured, never a report abort.
            row["error"] = str(exc)
            rows.append(row)
            continue
        blast_limit = policy.hard_limits["blast_symbols"]
        row["classification"] = assessment.classification
        row["points"] = assessment.total_points
        row["reason_codes"] = list(assessment.reason_codes)
        row["high_impact"] = [
            detail["symbol"]
            for detail in evidence.details.get("blast_details", [])
            if isinstance(detail, dict) and detail.get("impacted_count", 0) >= blast_limit
        ]
        row["undeclared_modify_paths"] = list(evidence.details.get("undeclared_modify_paths", []))
        rows.append(row)
        measured += 1
        if assessment.classification in ("complex", "unknown"):
            strong += 1

    strong_pct = (strong / measured * 100.0) if measured else 0.0
    return {"tasks": rows, "strong": strong, "measured": measured, "strong_pct": strong_pct}


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entry point: 0 for a report (even above the limit), 2 for a missing or invalid index."""
    parser = argparse.ArgumentParser(description="Report the strong-seat share of a planned feature.")
    parser.add_argument("index", type=Path)
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--max-strong", type=float, default=40.0, help="Warn above this percentage (advisory).")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text.")
    args = parser.parse_args(argv)
    try:
        report = asyncio.run(assess_index(args.root, args.index))
    except (OSError, ValueError) as exc:
        click.echo(f"task complexity: {exc}", err=True)
        return 2

    if args.json:
        click.echo(json.dumps(report, indent=2))
    else:
        for row in report["tasks"]:
            if row["error"] is not None:
                click.echo(f"{row['id']}: unmeasured ({row['error']})")
            else:
                click.echo(f"{row['id']}: {row['classification']} ({row['points']} points)")
        click.echo(f"strong: {report['strong']}/{report['measured']} ({report['strong_pct']:.1f}%)")

    if report["strong_pct"] > args.max_strong:
        click.echo(f"⚠️  strong share {report['strong_pct']:.1f}% exceeds {args.max_strong:g}%")
        for row in report["tasks"]:
            if row["error"] is not None or row["classification"] not in ("complex", "unknown"):
                continue
            triggers = ", ".join(row["reason_codes"]) or "none"
            click.echo(f"  {row['id']}: triggers: {triggers}")
            for symbol in row["high_impact"]:
                click.echo(f"    high-impact: {symbol}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
