"""results.json and report.md for the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from benchmarks.coder_seat_compare.models import CompareReport


def _display(value: Any) -> str:
    """Render unknown report values without conflating them with zero."""
    return "—" if value is None else str(value)


def _table_cell(value: Any) -> str:
    """Escape a value for a single Markdown table cell."""
    return _display(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def render_markdown(report: CompareReport) -> str:
    """Render per-arm results, blind ranking, label map, and limitations."""
    scores = {score.arm: score for score in report.scores}
    lines = [
        "# Coder-seat comparison",
        "",
        f"Task SHA-256: `{report.task_sha256}`  ",
        f"Shuffle seed: `{report.seed}`",
        "",
        "## Arms",
        "",
        (
            "| Arm | Model | Status | Tests | Lint | Changed lines | Time (ms) | Turns | "
            "Input tokens | Output tokens | Cost (USD) |"
        ),
        "|---|---|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for run in report.runs:
        score = scores.get(run.arm)
        status = run.failure_reason or ("completed" if run.launched else "not launched")
        tests = f"{score.tests_passed}/{score.tests_total}" if score is not None else "—"
        lint = ("clean" if score.lint_clean else "failed") if score is not None else "—"
        changed_lines = score.changed_lines if score is not None else None
        lines.append(
            "| "
            + " | ".join(
                [
                    run.arm,
                    _display(run.model),
                    _table_cell(status),
                    tests,
                    lint,
                    _display(changed_lines),
                    _display(run.elapsed_ms),
                    _display(run.turns),
                    _display(run.input_tokens),
                    _display(run.output_tokens),
                    _display(run.cost_usd),
                ]
            )
            + " |"
        )

    lines.extend(["", "## Blind ranking", ""])
    if report.verdict is None:
        lines.append("No judge verdict is available.")
    else:
        lines.extend(
            [
                "| Rank | Label | Arm | Rationale |",
                "|---:|---|---|---|",
            ]
        )
        for rank, label in enumerate(report.verdict.ranking, start=1):
            arm = report.verdict.label_map.get(label)
            note = report.verdict.notes.get(label, "")
            escaped_note = _table_cell(note)
            lines.append(f"| {rank} | {label} | {_display(arm)} | {escaped_note} |")

    lines.extend(["", "## Limits", ""])
    if report.limits:
        lines.extend(f"- {limit}" for limit in report.limits)
    else:
        lines.append("- None recorded.")
    return "\n".join(lines) + "\n"


def write_report(report: CompareReport, output_dir: Path) -> tuple[Path, Path]:
    """Write ``results.json`` and ``report.md`` into *output_dir*."""
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = output_dir / "results.json", output_dir / "report.md"
    json_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
