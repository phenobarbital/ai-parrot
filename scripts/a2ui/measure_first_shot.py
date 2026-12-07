#!/usr/bin/env python3
"""Opt-in, manual first-shot measurement for agent-authored A2UI surfaces (FEAT-950, Q10 / AC18).

Runs fixed canonical intents x 5 phrasings through ``generate_envelope`` against a real client and reports the
attempt-1 and within-3 validity rates, degradations and stripped props. It is enablement evidence for the gate
(below 70 % attempt-1 validity on interaction surfaces the guide is revised first); it is never part of the
deterministic suite and imports no model client at import time.

Usage::

    PARROT_MEASURE_LLM=anthropic:<model> python scripts/a2ui/measure_first_shot.py --features cross-filter
    python scripts/a2ui/measure_first_shot.py --dry-run

``--features`` rebinds ``ENABLED_FEATURES`` for the candidate inside this process only. A candidate set with no
interaction prompt is invalid evidence (non-zero exit), which includes a closed gate.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from types import SimpleNamespace
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

#: intent -> (features it needs, whether the user's phrasing asks for an interaction, 5 phrasings)
INTENTS: dict[str, dict[str, Any]] = {
    "cross_filter": {
        "requires": frozenset({"cross-filter"}),
        "interaction": True,
        "phrasings": [
            "Show headcount by state as a bar chart and a table of accounts; clicking a bar should filter the table.",
            "I want a dashboard where picking a state in the chart narrows the accounts table to that state.",
            "Chart of headcount per state above the account ledger, linked so selecting a state filters the ledger.",
            "Build a page: headcount by state (ranked bars) and the accounts below it; click a state to filter.",
            "Give me headcount by state plus an accounts table that reacts when I click a state bar.",
        ],
    },
    "nested_grouped_table": {
        "requires": frozenset(),
        "interaction": False,
        "phrasings": [
            "Show revenue and attainment by region, then by state inside each region, as one grouped table.",
            "A territory table grouped by region and state with subtotals for revenue and attainment.",
            "Table of territory results: group rows by region then state, totals per group.",
            "Group the sales rows by region and state and show revenue, attainment per group.",
            "Two-level grouped table (region > state) of revenue and attainment.",
        ],
    },
    "kpi_aggregate": {
        "requires": frozenset({"cross-filter"}),
        "interaction": True,
        "phrasings": [
            "A headcount KPI above a state chart and an accounts table; the KPI should follow the state I click.",
            "Show total headcount as a KPI that recomputes from the accounts table when I filter by state.",
            "Dashboard: headcount KPI, headcount-by-state bars, accounts table; clicking a bar filters all of them.",
            "KPI card with the headcount sum that updates when a state is selected in the chart.",
            "Headcount total card linked to the accounts table and the state chart so a click narrows the total.",
        ],
    },
    "modal_chain": {
        "requires": frozenset({"overlays"}),
        "interaction": True,
        "phrasings": [
            "Managers table; clicking a manager opens a modal with their visitors, and a visitor opens their trips.",
            "Drill from managers to visitors to trips with modals stacked on top of each other.",
            "Click a manager row to see visitors in a modal, click a visitor to see trips in a second modal.",
            "Three-level modal chain: managers, their visitors, each visitor's trips.",
            "Managers list with nested pop-ups for visitors and then trips.",
        ],
    },
    "chart_drill": {
        "requires": frozenset({"drill"}),
        "interaction": True,
        "phrasings": [
            "Revenue by region chart where clicking a bar drills into its states, with a breadcrumb to go back.",
            "Bar chart drilling region > state on click, with a back path.",
            "Interactive revenue chart: click a region to descend to states, back to return.",
            "Chart that drills from region to state when I click a bar.",
            "Region revenue bars with in-chart drill-down and breadcrumb.",
        ],
    },
}


def prompt_set(features: frozenset[str]) -> list[tuple[str, str]]:
    """Return the ``(intent, phrasing)`` pairs whose required features are enabled (never penalise a phase)."""
    return [
        (name, phrasing)
        for name, spec in INTENTS.items()
        if spec["requires"] <= features
        for phrasing in spec["phrasings"]
    ]


def prompt_set_hash(pairs: Sequence[tuple[str, str]]) -> str:
    """Stable hash of the prompts used, so two runs can be proven comparable."""
    return hashlib.sha256("\n".join(f"{n}\t{p}" for n, p in sorted(pairs)).encode("utf-8")).hexdigest()


def _rate(part: int, total: int) -> float:
    return round(part / total, 4) if total else 0.0


async def run(client: Any, features: frozenset[str], attempts_budget: int = 3, model: str = "") -> dict[str, Any]:
    """Run every enabled prompt and return the full report (counts and rates, overall and per intent)."""
    from parrot.exceptions import TruncatedResponseError
    from parrot.outputs.a2ui.producer import generate_envelope

    pairs = prompt_set(features)
    per_intent: dict[str, dict[str, Any]] = {}
    for intent, phrasing in pairs:
        row = per_intent.setdefault(
            intent,
            {
                "prompts": 0, "attempt1": 0, "within3": 0, "degraded": 0, "stripped": 0, "truncated": 0,
                "interaction": INTENTS[intent]["interaction"],
            },
        )
        row["prompts"] += 1
        try:
            result = await generate_envelope(client, phrasing, max_attempts=attempts_budget, model=model)
        except TruncatedResponseError:
            # The provider hit its output-token limit. generate_envelope does not retry that, so the prompt
            # failed: it counts against attempt-1 and within-3 (a degradation) instead of aborting the run.
            row["truncated"] += 1
            row["degraded"] += 1
            continue
        row["attempt1"] += int(not result.degraded and result.attempts == 1)
        row["within3"] += int(not result.degraded and result.attempts <= attempts_budget)
        row["degraded"] += int(result.degraded)
        row["stripped"] += len(result.warnings)
    for row in per_intent.values():
        row["attempt1_rate"] = _rate(row["attempt1"], row["prompts"])
        row["within3_rate"] = _rate(row["within3"], row["prompts"])
    interaction_rows = [row for row in per_intent.values() if row["interaction"]]
    denominator = sum(row["prompts"] for row in interaction_rows)
    return {
        "prompt_set_hash": prompt_set_hash(pairs),
        "prompts": len(pairs),
        "intents": per_intent,
        "overall": {
            "attempt1_rate": _rate(sum(r["attempt1"] for r in per_intent.values()), len(pairs)),
            "within3_rate": _rate(sum(r["within3"] for r in per_intent.values()), len(pairs)),
            "degraded": sum(r["degraded"] for r in per_intent.values()),
            "stripped": sum(r["stripped"] for r in per_intent.values()),
            "truncated": sum(r["truncated"] for r in per_intent.values()),
        },
        "interaction": {
            "denominator": denominator,
            "attempt1": sum(r["attempt1"] for r in interaction_rows),
            "within3": sum(r["within3"] for r in interaction_rows),
            "attempt1_rate": _rate(sum(r["attempt1"] for r in interaction_rows), denominator),
            "within3_rate": _rate(sum(r["within3"] for r in interaction_rows), denominator),
        },
    }


class _StubClient:
    """Offline stand-in: answers each prompt with its canonical example; one phrasing per intent needs a retry."""

    def __init__(self) -> None:
        from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

        self._examples = EXAMPLES
        self._seen: dict[str, int] = {}

    def _key(self, prompt: str) -> tuple[str, str]:
        for name, spec in INTENTS.items():
            for phrasing in spec["phrasings"]:
                if phrasing in prompt:
                    return name, phrasing
        raise ValueError("dry-run stub received a prompt outside the fixed set")

    async def ask(self, prompt: str, **_: Any) -> Any:
        from parrot.outputs.a2ui.models import CreateSurface

        name, phrasing = self._key(prompt)
        calls = self._seen[phrasing] = self._seen.get(phrasing, 0) + 1
        surface = json.loads(json.dumps(self._examples[name]["surface"]["createSurface"]))
        if calls == 1 and phrasing == INTENTS[name]["phrasings"][-1] and INTENTS[name]["interaction"]:
            surface["components"][1]["interactions"] = {"pointClick": {"functionCall": {"call": "setFiltr"}}}
        return SimpleNamespace(output=CreateSurface.model_validate(surface), response="")


def _candidate_commit() -> str:
    """HEAD of this repository, suffixed ``-dirty`` when the tree has uncommitted changes (never the cwd's repo)."""
    try:
        head = subprocess.run(  # noqa: S603
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, cwd=REPO_ROOT  # noqa: S607
        )
        status = subprocess.run(  # noqa: S603
            ["git", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True, text=True, check=True, cwd=REPO_ROOT,  # noqa: S607
        )
    except (OSError, subprocess.CalledProcessError):
        return "unknown"
    return head.stdout.strip() + ("-dirty" if status.stdout.strip() else "")


def _parse_features(raw: str) -> frozenset[str]:
    return frozenset(part.strip() for part in raw.split(",") if part.strip())


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry. Returns 0 for a valid run, non-zero when there is no interaction prompt or no client."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--features", default="cross-filter", help="comma separated candidate features (default: cross-filter)"
    )
    parser.add_argument("--dry-run", action="store_true", help="use an offline stub client (tests the script itself)")
    args = parser.parse_args(argv)
    features = _parse_features(args.features)

    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    _interactions.ENABLED_FEATURES = features  # this process only: the candidate phase
    clear_model_cache()

    interaction_prompts = [p for p in prompt_set(features) if INTENTS[p[0]]["interaction"]]
    if not interaction_prompts:
        print(
            f"measure_first_shot: INVALID: no interaction prompt for features {sorted(features)}; "
            "a run without an interaction denominator is not evidence.",
            file=sys.stderr,
        )
        return 2

    if args.dry_run:
        client: Any = _StubClient()
        provider = "dry-run-stub"
    else:
        spec = os.environ.get("PARROT_MEASURE_LLM", "")
        if not spec:
            print("measure_first_shot: set PARROT_MEASURE_LLM=<provider:model> (or use --dry-run)", file=sys.stderr)
            return 2
        from parrot.clients.factory import LLMFactory  # lazy: no network and no client import at module import

        client = LLMFactory.create(spec)
        provider = spec
    report = asyncio.run(run(client, features))
    report.update(
        {
            "provider_model": provider,
            "candidate_commit": _candidate_commit(),
            "enabled_flags": sorted(features),
            "dry_run": bool(args.dry_run),
        }
    )
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
