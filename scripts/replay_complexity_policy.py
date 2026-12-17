"""Re-evaluate recorded complexity assessments with the current policy (FEAT-1040).

Usage:
    python scripts/replay_complexity_policy.py --root artifacts/logs/sdd-coder-usage --since 2026-12-13
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple

from parrot.flows.dev_loop.sdd_coder.complexity import evaluate_complexity
from parrot.flows.dev_loop.sdd_coder.complexity_collectors import _partition_contract_symbols
from parrot.flows.dev_loop.sdd_coder.complexity_models import ComplexityEvidence, ComplexityPolicy, MetricEvidence

STRONG = ("complex", "unknown")


def load_assessments(root: Path, since: Optional[str]) -> Tuple[Dict[str, Dict[str, Any]], int]:
    """Return the latest recorded assessment per task and the count of unreadable files.

    Args:
        root: The sdd-coder usage directory (contains `executions/`).
        since: Optional `YYYY-MM-DD`; files modified earlier are skipped.

    Returns:
        `(assessments, unreadable)`: task id -> serialized assessment (newest file wins by
        modification time), and how many candidate files could not be read or parsed.
    """
    cutoff: Optional[float] = None
    if since:
        cutoff = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    latest: Dict[str, Tuple[float, Dict[str, Any]]] = {}
    unreadable = 0
    for path in root.glob("executions/*/artifacts/*.json"):
        try:
            mtime = path.stat().st_mtime
            if cutoff is not None and mtime < cutoff:
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            unreadable += 1
            continue
        assessments = data.get("assessments") if isinstance(data, dict) else None
        if not isinstance(assessments, dict):
            continue
        for task_id, assessment in assessments.items():
            if not isinstance(assessment, dict) or "evidence" not in assessment:
                continue
            if task_id not in latest or mtime > latest[task_id][0]:
                latest[task_id] = (mtime, assessment)
    return {task_id: item[1] for task_id, item in latest.items()}, unreadable


def replay(assessment: Dict[str, Any], bound: Literal["low", "high"]) -> str:
    """Classify recorded evidence under the current policy.

    `low` takes the largest edited symbol; `high` the sum over edited symbols capped at the recorded union.
    """
    evidence = ComplexityEvidence.model_validate(assessment["evidence"])
    recorded = evidence.metrics.get("blast_symbols")
    if evidence.contract.contract_symbols and recorded is not None:
        edited, _referenced, _undeclared = _partition_contract_symbols(evidence.contract)
        details = {
            entry.get("symbol"): entry for entry in evidence.details.get("blast_details", []) if isinstance(entry, dict)
        }
        if not edited:
            blast = MetricEvidence(
                state="not_applicable",
                reason="No declared contract symbol is in a file this task modifies",
                source="replay",
            )
        else:
            counts = [int(details[s].get("impacted_count", 0)) for s in edited if s in details]
            missing = [s for s in edited if s not in details]
            truncated = any(details[s].get("truncated") for s in edited if s in details)
            if bound == "low":
                value = max(counts) if counts else None
            else:
                value = sum(counts) if counts else None
                if value is not None and recorded.value is not None:
                    value = min(value, recorded.value)
            if missing or truncated:
                blast = MetricEvidence(
                    state="unknown",
                    value=value,
                    reason="Recorded detail missing or truncated for an edited symbol",
                    source="replay",
                )
            else:
                blast = MetricEvidence(
                    state="ok" if value is not None else "unknown",
                    value=value,
                    reason=f"Replayed {bound} bound over {len(edited)} edited symbols",
                    source="replay",
                )
        evidence = evidence.model_copy(update={"metrics": {**evidence.metrics, "blast_symbols": blast}})
    return evaluate_complexity(evidence, ComplexityPolicy()).classification


def _share(classes: List[str]) -> float:
    """Return the percentage of `classes` that are strong."""
    return 100.0 * sum(1 for c in classes if c in STRONG) / len(classes) if classes else 0.0


def main(argv: Optional[List[str]] = None) -> int:
    """Print old/new counts and strong share for both bounds, plus the tasks that changed class."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="sdd-coder usage directory")
    parser.add_argument("--since", default=None, help="YYYY-MM-DD (file modification time)")
    args = parser.parse_args(argv)

    assessments, unreadable = load_assessments(args.root, args.since)
    if not assessments:
        print("no assessment found", file=sys.stderr)  # noqa: T201
        return 2
    ids = sorted(assessments)
    old = [assessments[t].get("classification", "unknown") for t in ids]
    low = [replay(assessments[t], "low") for t in ids]
    high = [replay(assessments[t], "high") for t in ids]

    print(f"tasks: {len(ids)}  unreadable files: {unreadable}")  # noqa: T201
    for label, classes in (("recorded", old), ("low", low), ("high", high)):
        counts = {c: classes.count(c) for c in sorted(set(classes))}
        print(f"{label:9s} strong share {_share(classes):5.1f}%  counts {counts}")  # noqa: T201
    changed = [t for t, o, lo, hi in zip(ids, old, low, high, strict=True) if o != lo or o != hi]
    print(f"changed class ({len(changed)}): {', '.join(changed)}")  # noqa: T201
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
