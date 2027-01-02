"""Validation verdict: the only test payload a coder seat sees (FEAT-709 M5). Stdlib only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from .datatypes import BaselineVerdict, Failure, RunReport, RunnerSummary, ValidationVerdict
from .runners.base import EXCERPT_MAX_LINES

VERDICT_SCHEMA: int = 1

# UTF-8 byte budgets of the rendered prompt block. Some seats receive the whole prompt as one argv
# element, which Linux caps at 128 KiB, and a broken fixture can fail hundreds of tests at once
# (issue:012e76421277). The complete result stays in the verdict JSON and its evidence files.
PROMPT_MAX_BYTES: int = 32 * 1024
_PROMPT_NOTES_MAX_BYTES: int = 8 * 1024
_PROMPT_EXCERPT_MAX_BYTES: int = 4 * 1024
_TRUNCATED: str = "[... truncated]"


def excerpt_of(text: str, *, max_lines: int = EXCERPT_MAX_LINES) -> str:
    """Return the last ``max_lines`` lines (the traceback tail carries the assertion)."""
    lines = text.rstrip().splitlines()
    return "\n".join(lines[-max_lines:])


def _cached_count(report: RunReport, cached: Sequence[str]) -> int:
    """Count cached pytest targets owned by the report's distribution."""
    if report.runner != "pytest":
        return 0
    suite = report.suite.split("[", 1)[0].split(":", 1)[-1]
    if suite == "root":
        return sum(not target.startswith("packages/") for target in cached)
    prefix = f"packages/{suite}/"
    return sum(target.startswith(prefix) for target in cached)


def _unmapped_note(report: RunReport) -> str:
    """Explain why a report's unmapped junit testcases fail the gate even when they passed.

    Args:
        report: A report with at least one unmapped testcase.

    Returns:
        The verdict note for that report.
    """
    note = (
        f"{report.suite}: {report.unmapped} junit testcase(s) could not be mapped to a pytest node id; "
        "their outcome cannot be attributed, so the gate fails closed"
    )
    if report.unmapped_outside_rootdir:
        note += (
            f"; {report.unmapped_outside_rootdir} of them were collected outside the pytest rootdir "
            "(another checkout's test files, e.g. xdist workers started from a different directory)"
        )
    return note


def _runner_error_note(report: RunReport) -> str:
    """Explain a red report in which no test failed: the runner itself failed (issue:df61dfc19c1e).

    Args:
        report: A report that exited non-zero (or wrote no report) without any failing test.

    Returns:
        The verdict note, with the runner's output excerpt when the adapter kept one.
    """
    note = (
        f"{report.suite}: runner error, not a test failure -- {report.runner} exited {report.exit_code} "
        f"(status {report.status}) with {report.passed} passed and no failing test"
    )
    if report.diagnostic:
        note += f"; output:\n{report.diagnostic}"
    return note


def build_verdict(
    *,
    tier: str,
    reports: Sequence[RunReport],
    baseline: Sequence[BaselineVerdict] = (),
    cached: Sequence[str] = (),
    notes: Sequence[str] = (),
    evidence: Sequence[str] = (),
) -> ValidationVerdict:
    """Build a verdict with status precedence timed_out > blocked > failed > unavailable > passed.

    Pytest failures classified entirely as baseline-red are allowed to pass.
    Other runner failures are always unknown because no baseline applies.
    A ``no_tests`` report (pytest exit 5, nothing collected) is never a failure; it only adds
    a note. When every report is ``no_tests`` the gate has no signal at all, so the verdict
    is ``unavailable`` -- still not ``passed`` -- with a note saying why (issue:8c423c5612c2).
    """
    baseline_by_node = {item.nodeid: item.status for item in baseline}
    summaries: list[RunnerSummary] = []
    failures: list[Failure] = []
    verdict_notes = list(notes)
    runners_without_baseline: set[str] = set()
    has_unclassified_failure = False

    for report in reports:
        summaries.append(
            RunnerSummary(
                runner=report.runner,
                suite=report.suite,
                tests=report.tests,
                passed=report.passed,
                failed=report.failed,
                errors=report.errors,
                skipped=report.skipped,
                cached=_cached_count(report, cached),
                duration_s=report.duration_s,
                exit_code=report.exit_code,
                status=report.status,
            )
        )

        if report.status == "no_tests":
            verdict_notes.append(f"{report.suite}: pytest collected no tests (exit {report.exit_code})")
            continue

        failed_nodes = [(nodeid, status) for nodeid, status in report.nodes if status in {"failed", "error"}]
        for nodeid, _node_status in failed_nodes:
            classification = "unknown"
            if report.runner == "pytest":
                candidate = baseline_by_node.get(nodeid, "unknown")
                if candidate in {"new_red", "baseline_red", "unknown"}:
                    classification = candidate
            else:
                runners_without_baseline.add(report.runner)
            failures.append(
                Failure(
                    runner=report.runner,
                    nodeid=nodeid,
                    verdict=classification,
                    excerpt=excerpt_of(report.failure_text.get(nodeid, "")),
                )
            )

        reported_failures = report.failed + report.errors
        if report.unmapped or reported_failures > len(failed_nodes):
            has_unclassified_failure = True
        if report.unmapped:
            verdict_notes.append(_unmapped_note(report))
        runner_failed = (
            (report.status in {"unavailable", "no_report"} and report.exit_code != 0)
            or (report.status == "failed" and not failed_nodes)
            or (report.exit_code != 0 and not failed_nodes and report.status != "timed_out")
        )
        if runner_failed:
            has_unclassified_failure = True
            if not failed_nodes and not reported_failures and not report.unmapped:
                verdict_notes.append(_runner_error_note(report))

    for runner in sorted(runners_without_baseline):
        verdict_notes.append(f"no baseline for {runner}")
    # An ``unknown`` baseline fails the gate; say WHY (sandbox denial, unresolvable ref, timeout).
    for detail in sorted({item.detail for item in baseline if item.status == "unknown" and item.detail}):
        verdict_notes.append(f"baseline unknown: {detail}")

    if any(report.status == "timed_out" for report in reports):
        status = "timed_out"
    elif any(report.status == "environment_error" for report in reports):
        status = "blocked"
    elif has_unclassified_failure or any(failure.verdict != "baseline_red" for failure in failures):
        status = "failed"
    elif reports and all(report.status == "no_tests" for report in reports):
        status = "unavailable"
        verdict_notes.append("no runner collected any test; the gate has no signal")
    else:
        status = "passed"

    return ValidationVerdict(
        schema=VERDICT_SCHEMA,
        status=status,
        tier=tier,
        runners=tuple(summaries),
        failures=tuple(failures),
        cached=tuple(cached),
        notes=tuple(verdict_notes),
        evidence=tuple(evidence),
    )


def verdict_to_json(verdict: ValidationVerdict) -> dict[str, object]:
    """Convert a verdict to a JSON-compatible dictionary."""
    return {
        "schema": verdict.schema,
        "status": verdict.status,
        "tier": verdict.tier,
        "runners": [
            {
                "runner": runner.runner,
                "suite": runner.suite,
                "tests": runner.tests,
                "passed": runner.passed,
                "failed": runner.failed,
                "errors": runner.errors,
                "skipped": runner.skipped,
                "cached": runner.cached,
                "duration_s": runner.duration_s,
                "exit_code": runner.exit_code,
                "status": runner.status,
            }
            for runner in verdict.runners
        ],
        "failures": [
            {
                "runner": failure.runner,
                "nodeid": failure.nodeid,
                "verdict": failure.verdict,
                "excerpt": failure.excerpt,
            }
            for failure in verdict.failures
        ],
        "cached": list(verdict.cached),
        "notes": list(verdict.notes),
        "evidence": list(verdict.evidence),
    }


def _mapping_list(payload: Mapping[str, object], key: str) -> tuple[Mapping[str, object], ...]:
    """Read a sequence of mappings from a verdict payload."""
    value = payload.get(key, ())
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise ValueError(f"verdict field {key!r} must be a list")
    if not all(isinstance(item, Mapping) for item in value):
        raise ValueError(f"verdict field {key!r} must contain objects")
    return tuple(value)


def _string_list(payload: Mapping[str, object], key: str) -> tuple[str, ...]:
    """Read a sequence of strings from a verdict payload."""
    value = payload.get(key, ())
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or not all(isinstance(item, str) for item in value)
    ):
        raise ValueError(f"verdict field {key!r} must be a list of strings")
    return tuple(value)


def verdict_from_json(payload: Mapping[str, object]) -> ValidationVerdict:
    """Restore a validation verdict from its JSON-compatible dictionary."""
    runners = tuple(
        RunnerSummary(
            runner=str(item["runner"]),
            suite=str(item["suite"]),
            tests=int(item["tests"]),
            passed=int(item["passed"]),
            failed=int(item["failed"]),
            errors=int(item["errors"]),
            skipped=int(item["skipped"]),
            cached=int(item["cached"]),
            duration_s=float(item["duration_s"]),
            exit_code=int(item["exit_code"]),
            status=str(item["status"]),
        )
        for item in _mapping_list(payload, "runners")
    )
    failures = tuple(
        Failure(
            runner=str(item["runner"]),
            nodeid=str(item["nodeid"]),
            verdict=str(item["verdict"]),
            excerpt=str(item["excerpt"]),
        )
        for item in _mapping_list(payload, "failures")
    )
    return ValidationVerdict(
        schema=int(payload["schema"]),
        status=str(payload["status"]),
        tier=str(payload["tier"]),
        runners=runners,
        failures=failures,
        cached=_string_list(payload, "cached"),
        notes=_string_list(payload, "notes"),
        evidence=_string_list(payload, "evidence"),
    )


def _size(text: str) -> int:
    """Return the UTF-8 size of ``text`` plus its joining newline."""
    return len(text.encode("utf-8")) + 1


def _clip(text: str, limit: int, *, keep_tail: bool = False) -> str:
    """Cut ``text`` to ``limit`` UTF-8 bytes, marking the cut.

    Args:
        text: The text to bound.
        limit: Maximum size in bytes, marker included.
        keep_tail: Keep the end (where a traceback carries its assertion) instead of the start.

    Returns:
        ``text`` unchanged when it fits, otherwise the kept part plus a truncation marker.
    """
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text
    room = limit - _size(_TRUNCATED)
    if keep_tail:
        return f"{_TRUNCATED}\n{raw[-room:].decode('utf-8', errors='ignore')}"
    return f"{raw[:room].decode('utf-8', errors='ignore')}\n{_TRUNCATED}"


def _render_failures(failures: Sequence[Failure], budget: int) -> list[str]:
    """Render failures within ``budget`` bytes: every node id first, then as many excerpts as fit.

    When not everything fits, failures already red at the baseline go last, and a closing line
    counts what was left out.
    """
    titles = [
        f"- `{failure.verdict}` `{failure.runner}` `{failure.nodeid}`"
        for failure in failures
    ]
    blocks = [
        f"\n```text\n{failure.excerpt}\n```" if failure.excerpt else ""
        for failure in failures
    ]
    if (
        sum(
            _size(title) + (_size(block) if block else 0)
            for title, block in zip(titles, blocks, strict=True)
        )
        <= budget
    ):
        return [
            part
            for title, block in zip(titles, blocks, strict=True)
            for part in (title, block)
            if part
        ]

    order = sorted(
        range(len(failures)),
        key=lambda index: failures[index].verdict == "baseline_red",
    )
    remaining = budget - 200  # room for the closing line
    listed: list[int] = []
    for index in order:
        if _size(titles[index]) > remaining:
            break
        remaining -= _size(titles[index])
        listed.append(index)

    lines: list[str] = []
    without_excerpt = 0
    for index in listed:
        lines.append(titles[index])
        if not blocks[index]:
            continue
        excerpt = _clip(
            failures[index].excerpt, _PROMPT_EXCERPT_MAX_BYTES, keep_tail=True
        )
        block = f"\n```text\n{excerpt}\n```"
        if _size(block) > remaining:
            without_excerpt += 1
            continue
        remaining -= _size(block)
        lines.append(block)
    lines.append(
        f"\n{_TRUNCATED} {len(failures)} failures in total: {len(failures) - len(listed)} not listed, "
        f"{without_excerpt} listed without their excerpt. The evidence files have the full output."
    )
    return lines


def render_for_prompt(verdict: ValidationVerdict) -> str:
    """Render a deterministic markdown verdict block for a repair prompt.

    Args:
        verdict: The verdict to render.

    Returns:
        The markdown block, at most ``PROMPT_MAX_BYTES`` UTF-8 bytes long.
    """
    lines = [
        "## Validation verdict",
        "",
        f"Status: `{verdict.status}`",
        f"Tier: `{verdict.tier}`",
        "",
        "### Runners",
    ]
    if verdict.runners:
        for runner in verdict.runners:
            lines.append(
                f"- `{runner.runner}:{runner.suite}`: {runner.passed} passed, "
                f"{runner.failed} failed, {runner.errors} errors, {runner.skipped} skipped, "
                f"{runner.cached} cached ({runner.status}, exit {runner.exit_code})"
            )
    else:
        lines.append("- none")

    tail: list[str] = []
    if verdict.notes:
        notes = _clip(
            "\n".join(f"- {note}" for note in verdict.notes), _PROMPT_NOTES_MAX_BYTES
        )
        tail.extend(("", "### Notes", notes))
    if verdict.evidence:
        tail.extend(("", "### Evidence", *(f"- `{path}`" for path in verdict.evidence)))

    if verdict.failures:
        lines.extend(("", "### Failures"))
        budget = PROMPT_MAX_BYTES - sum(_size(line) for line in (*lines, *tail))
        lines.extend(_render_failures(verdict.failures, budget))
    return _clip("\n".join((*lines, *tail)), PROMPT_MAX_BYTES)
