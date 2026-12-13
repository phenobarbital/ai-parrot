"""CLI for the FEAT-964 coder-seat comparison."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import sys
import tempfile
import traceback
from pathlib import Path

from benchmarks.coder_seat_compare.models import ArmRun, CompareReport, Score
from benchmarks.coder_seat_compare.score import score_candidate
from benchmarks.coder_seat_compare.task import SOURCE_FILE, materialize

_REPO_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_OUTPUT = _REPO_ROOT / "benchmarks" / "coder_seat_compare" / "results"
_FIXED_LIMITS = [
    "Scoring requires Linux, Bubblewrap and system CPython under /usr; unavailable containment aborts the run.",
    "Scoring isolates host files, environment and network; it does not prevent forged scores or impose resource quotas.",
    "One task, one repetition: a go/no-go for a plain seat, not a ranking of models.",
    "Ergo runs the parrot nova seat loop; codex (gpt-5.6-luna, a strong model) and agy run their own harnesses.",
    "Arms are isolated by directory only; a CLI arm could read files outside its workdir.",
    "agy runs with --dangerously-skip-permissions; codex with --skip-git-repo-check.",
    "Input tokens are not comparable: codex includes cached input (priced in full), agy excludes cache reads "
    "(not priced). Turn counts are not comparable across harnesses.",
    "A failed test score on an arm with a failure reason may reflect infrastructure, not the model.",
]
_PREFLIGHT_MODULES = ("parrot.clients.amazon.models", "parrot.flows.dev_loop.models.nova")


def _preflight() -> None:
    """Refuse to spend money unless this checkout's parrot and the Bedrock key are in use.

    Raises:
        RuntimeError: When parrot resolves outside this checkout or ``AWS_NOVA_API_KEY`` is unset.
    """
    for name in _PREFLIGHT_MODULES:
        origin = Path(importlib.import_module(name).__file__ or "").resolve()
        if not origin.is_relative_to(_REPO_ROOT):
            raise RuntimeError(
                f"{name} is imported from {origin}, not from {_REPO_ROOT}; set PYTHONPATH to the "
                "absolute src directories of packages/ai-parrot and packages/ai-parrot-client-amazon"
            )
    if not importlib.import_module("parrot.conf").AWS_NOVA_API_KEY:
        raise RuntimeError("AWS_NOVA_API_KEY is not set; the Ergo arm cannot run")


def _build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(
        prog="python -m benchmarks.coder_seat_compare",
        description="Scoring requires Linux, Bubblewrap (bwrap) and system CPython under /usr.",
    )
    parser.add_argument("--live", action="store_true", help="run the three model arms and the judge (costs money)")
    parser.add_argument("--output-dir", type=Path, default=_DEFAULT_OUTPUT)
    parser.add_argument("--seed", type=int, default=964)
    return parser


def _prepare_live(work_root: Path) -> None:
    """Do everything that must happen before the event loop exists in a live run.

    Importing parrot makes navconfig install the uvloop policy. Done inside an already running
    default loop, that leaves every asyncio subprocess raising a bare ``NotImplementedError``.

    Args:
        work_root: Directory holding the arm workdirs.
    """
    os.environ["WORKTREE_BASE_PATH"] = str(work_root)
    # The arm and judge modules snapshot the environment, so they come before parrot changes it.
    importlib.import_module("benchmarks.coder_seat_compare.arms")
    importlib.import_module("benchmarks.coder_seat_compare.judge")
    _preflight()


async def _amain(args: argparse.Namespace, work_root: Path) -> CompareReport:
    """Materialize, execute, and score the requested comparison mode."""
    pristine = work_root / "pristine"
    task_sha = materialize(_REPO_ROOT, pristine)
    runs = [ArmRun(arm="reference", launched=True)]
    scores = [await asyncio.to_thread(score_candidate, "reference", _REPO_ROOT / SOURCE_FILE, pristine)]
    limits = list(_FIXED_LIMITS)
    verdict = None
    if args.live:
        from benchmarks.coder_seat_compare.arms import (
            _ARM_PROMPT,
            agy_argv,
            codex_argv,
            run_cli_arm,
            run_ergo_arm,
        )
        from benchmarks.coder_seat_compare.judge import build_packet, judge

        print(f"coder_seat_compare: arm workdirs and logs in {work_root}", file=sys.stderr)
        candidates = {"reference": (_REPO_ROOT / SOURCE_FILE).read_text(encoding="utf-8")}
        for arm in ("ergo", "codex", "agy"):
            workdir = work_root / arm
            materialize(_REPO_ROOT, workdir)
            if arm == "ergo":
                run = await run_ergo_arm(workdir, _ARM_PROMPT)
            elif arm == "codex":
                run = await run_cli_arm(arm, codex_argv(workdir, _ARM_PROMPT), workdir)
            else:
                run = await run_cli_arm(arm, agy_argv(_ARM_PROMPT), workdir)
            runs.append(run)
            if run.failure_reason:
                limits.append(f"{arm} arm failed: {run.failure_reason}")
            try:
                candidates[arm] = (workdir / "models.py").read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as exc:
                # A broken workspace is that arm's result; it must not discard the other (paid) arms.
                limits.append(f"{arm} arm left no readable models.py: {type(exc).__name__}")
                candidates[arm] = ""
                scores.append(
                    Score(
                        arm=arm,
                        tests_passed=0,
                        tests_total=0,
                        lint_clean=False,
                        changed_lines=0,
                        deterministic_pass=False,
                    )
                )
            else:
                # Fresh pristine tests, written after the arm exited: it could have edited an earlier copy.
                with tempfile.TemporaryDirectory(prefix="coder-seat-pristine-") as fresh:
                    unchanged = materialize(_REPO_ROOT, Path(fresh)) == task_sha
                    score = await asyncio.to_thread(score_candidate, arm, workdir / "models.py", Path(fresh))
                    if not unchanged:
                        limits.append(f"Task files of the checkout changed while the {arm} arm ran; it cannot pass.")
                        score = score.model_copy(update={"deterministic_pass": False})
                    scores.append(score)

        packet, label_map = build_packet(candidates, scores, args.seed)
        (work_root / "judge.packet.txt").write_text(packet, encoding="utf-8")
        try:
            verdict = await judge(packet)
        except ValueError as exc:
            limits.append(f"Blind judge unavailable: {exc}")
        else:
            verdict.label_map = label_map
    return CompareReport(
        task_sha256=task_sha,
        seed=args.seed,
        runs=runs,
        scores=scores,
        verdict=verdict,
        limits=limits,
    )


def main(argv: list[str] | None = None) -> int:
    """Run the comparison and write its report, returning zero on success."""
    args = _build_parser().parse_args(argv)
    # Resolved now: `import parrot` (navconfig) changes the working directory during a live run.
    args.output_dir = args.output_dir.resolve()
    try:
        work_root = Path(tempfile.mkdtemp(prefix="coder-seat-compare-"))
        if args.live:
            _prepare_live(work_root)
        report = asyncio.run(_amain(args, work_root))
    except Exception as exc:  # noqa: BLE001 - CLI boundary
        traceback.print_exc()
        print(f"coder_seat_compare: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    from benchmarks.coder_seat_compare.report import write_report

    json_path, md_path = write_report(report, args.output_dir)
    print(f"wrote {json_path} and {md_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
