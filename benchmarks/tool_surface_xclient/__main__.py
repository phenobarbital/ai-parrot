"""CLI: ``python -m benchmarks.tool_surface_xclient [--providers ...] [--reps N]``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from .runner import MODELS, SCENARIOS, VARIANTS, render_report, run_matrix

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compare tool surfaces across OpenAI, Claude, Gemini and Nova.")
    parser.add_argument("--providers", nargs="+", default=None, help="Subset of: openai claude gemini nova.")
    parser.add_argument("--tiers", nargs="+", default=None, help="Subset of: mid small.")
    parser.add_argument("--scenarios", nargs="+", choices=list(SCENARIOS), default=list(SCENARIOS))
    parser.add_argument("--variants", nargs="+", choices=list(VARIANTS), default=list(VARIANTS))
    parser.add_argument("--reps", type=int, default=3, help="Repetitions per trap/hard_trap cell.")
    parser.add_argument("--happy-reps", type=int, default=1, help="Repetitions per happy cell.")
    parser.add_argument("--cap", type=int, default=15, help="Model-issued tool calls before a run is cancelled.")
    parser.add_argument("--timeout", type=float, default=240.0, help="Seconds per cell.")
    parser.add_argument("--per-provider", type=int, default=3, help="Concurrent cells per provider.")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR)
    parser.add_argument(
        "--client-guard",
        choices=("on", "off"),
        default="on",
        help="Build every client with the core FEAT-1013 tool-loop guard enabled (on) or disabled (off).",
    )
    return parser.parse_args()


async def _async_main(args: argparse.Namespace) -> str:
    models = [
        m
        for m in MODELS
        if (not args.providers or m[0] in args.providers) and (not args.tiers or m[1] in args.tiers)
    ]
    cells = await run_matrix(
        models=models,
        scenarios=args.scenarios,
        variants=args.variants,
        reps=args.reps,
        happy_reps=args.happy_reps,
        cap=args.cap,
        timeout=args.timeout,
        per_provider=args.per_provider,
        out_dir=args.out,
        client_guard=args.client_guard == "on",
    )
    report = render_report(cells, cap=args.cap)
    sys.stdout.write(f"\n{report}\n")
    return report


def main() -> None:
    """Synchronous entry point: prepare the output directory, run, write the report."""
    args = _parse_args()
    # Expected tool failures are the experiment; parrot logs each one at ERROR on several loggers.
    logging.disable(logging.CRITICAL)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cells.jsonl").write_text("", encoding="utf-8")
    report = asyncio.run(_async_main(args))
    (args.out / "latest.md").write_text(report, encoding="utf-8")
    sys.stdout.write(f"Saved: {args.out / 'latest.md'}\n")


if __name__ == "__main__":
    main()
