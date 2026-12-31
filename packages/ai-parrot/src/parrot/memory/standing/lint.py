"""Report standing store violations."""

from collections.abc import Callable, Collection, Sequence
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict
from .models import parse_note
from .render import estimate_index_tokens, render_index
from .store import StandingStore

MAX_NOTES: int = 60
MAX_INDEX_TOKENS: int = 800
DUPLICATE_OVERLAP: float = 0.8


class LintFinding(BaseModel):
    """One actionable store diagnostic."""

    model_config = ConfigDict(extra="forbid")
    code: Literal[
        "invalid-note",
        "duplicate-id",
        "too-many-notes",
        "index-over-budget",
        "near-duplicate",
        "override-missing",
        "adr-missing",
        "adr-not-accepted",
        "index-drift",
        "stale-glob",
    ]
    severity: Literal["error", "warning"]
    note_id: str = ""
    message: str


class StandingLintReport(BaseModel):
    """Complete lint findings for one store."""

    model_config = ConfigDict(extra="forbid")
    findings: list[LintFinding] = []

    @property
    def ok(self) -> bool:
        """True when no finding has severity `error`."""
        return all(finding.severity != "error" for finding in self.findings)


def lint_store(
    store: StandingStore,
    *,
    pack_note_ids: Collection[str] = (),
    adr_status: Callable[[str], str | None] | None = None,
    tracked_files: Sequence[str] | None = None,
) -> StandingLintReport:
    """Run the standing store consistency checks with optional offline lookups."""
    report = StandingLintReport()
    notes, errors = store.load()
    for error in errors:
        report.findings.append(LintFinding(code="invalid-note", severity="error", message=str(error)))

    seen: set[str] = set()
    # Parse rejected filename/id pairs independently so they still participate in duplicate detection.
    for path in sorted(store.notes_dir.glob("*.md")):
        if not path.is_file():
            continue
        try:
            note = parse_note(path.read_text(encoding="utf-8"), path=str(path))
        except (OSError, UnicodeDecodeError, ValueError):
            continue
        if note.id in seen:
            report.findings.append(
                LintFinding(
                    code="duplicate-id", severity="error", note_id=note.id, message=f"Duplicate note id: {note.id}"
                )
            )
        seen.add(note.id)

    active = [note for note in notes if note.status == "active" and not note.source.startswith("pack:")]
    if len(active) > MAX_NOTES:
        report.findings.append(
            LintFinding(
                code="too-many-notes",
                severity="error",
                message=f"{len(active)} active project notes exceeds {MAX_NOTES}",
            )
        )
    rendered = render_index(notes)
    tokens = estimate_index_tokens(rendered)
    if tokens > MAX_INDEX_TOKENS:
        report.findings.append(
            LintFinding(
                code="index-over-budget",
                severity="error",
                message=f"Index uses {tokens} tokens; limit is {MAX_INDEX_TOKENS}",
            )
        )
    # shortcut: word-set overlap misses paraphrases and can flag short rules; upgrade when reported.
    for index, note in enumerate(active):
        words = set(re.findall(r"\w+", note.rule.lower()))
        for other in active[index + 1 :]:
            other_words = set(re.findall(r"\w+", other.rule.lower()))
            denominator = min(len(words), len(other_words))
            if denominator and len(words & other_words) / denominator >= DUPLICATE_OVERLAP:
                report.findings.append(
                    LintFinding(
                        code="near-duplicate",
                        severity="error",
                        note_id=note.id,
                        message=f"Rules {note.id} and {other.id} overlap",
                    )
                )
        if note.overrides and note.overrides not in pack_note_ids:
            report.findings.append(
                LintFinding(
                    code="override-missing",
                    severity="error",
                    note_id=note.id,
                    message=f"Unknown pack note: {note.overrides}",
                )
            )
        if adr_status is not None and note.source.startswith("adr:"):
            decision = note.source[4:]
            status = adr_status(decision)
            if status is None:
                report.findings.append(
                    LintFinding(
                        code="adr-missing",
                        severity="error",
                        note_id=note.id,
                        message=f"Decision {decision} does not exist",
                    )
                )
            elif status.lower() != "accepted":
                report.findings.append(
                    LintFinding(
                        code="adr-not-accepted",
                        severity="error",
                        note_id=note.id,
                        message=f"Decision {decision} is {status}",
                    )
                )
        if tracked_files is not None:
            for pattern in note.applies_to:
                if not any(
                    Path(path).match(pattern) or ("**/" in pattern and Path(path).match(pattern.replace("**/", "")))
                    for path in tracked_files
                ):
                    report.findings.append(
                        LintFinding(
                            code="stale-glob",
                            severity="warning",
                            note_id=note.id,
                            message=f"No tracked file matches {pattern}",
                        )
                    )
    if store.notes_dir.exists() or store.index_path.exists():
        try:
            current = store.index_path.read_bytes()
        except OSError:
            current = None
        if current != rendered.encode("utf-8"):
            report.findings.append(
                LintFinding(code="index-drift", severity="error", message="INDEX.md differs from the rendered index")
            )
    return report
