"""Manage standing notes without opening a wiki store."""

from collections.abc import Callable
from pathlib import Path

import click

from .store import StandingStore
from .lint import LintFinding, StandingLintReport, lint_store
from .render import render_index


def _report(root: Path, store: StandingStore) -> tuple[StandingLintReport, list[str]]:
    """Run the full source checks and return the report and pack warnings."""
    from parrot.sdd.conventions.packs import load_packs
    from parrot.sdd.conventions.detect import tracked_files

    packs, warnings = load_packs()
    ids = {note.id for pack in packs for note in pack.notes}
    report = lint_store(
        store, pack_note_ids=ids, adr_status=adr_status_resolver(root), tracked_files=tracked_files(root)
    )
    return report, warnings


def _safe_index(root: Path, index: Path) -> None:
    """Reject symlinked components and destinations outside the repository."""
    for path in (root / "sdd", root / "sdd" / "standing", index):
        if path.is_symlink():
            raise click.ClickException(f"Unsafe index path: {path}")
    if not index.resolve().is_relative_to(root):
        raise click.ClickException(f"Unsafe index path: {index}")


def _show_findings(findings: list[LintFinding]) -> None:
    """Print actionable findings."""
    for finding in findings:
        click.echo(f"{finding.severity} {finding.code} {finding.note_id}: {finding.message}")


@click.group(name="standing")
def standing() -> None:
    """Standing notes: index and lint."""


@standing.command("index")
@click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
@click.option("--check", is_flag=True)
def index_cmd(path_: str, check: bool) -> None:
    """Validate and refresh the index, or check it without writing."""
    root = Path(path_).resolve()
    store = StandingStore(root / "sdd" / "standing")
    _safe_index(root, store.index_path)
    report, warnings = _report(root, store)
    for warning in warnings:
        click.echo(f"warning: {warning}", err=True)
    blocking = [f for f in report.findings if f.severity == "error" and (check or f.code != "index-drift")]
    _show_findings([f for f in report.findings if f.severity == "warning"] + blocking)
    if blocking:
        raise click.exceptions.Exit(1)
    if check or (not store.notes_dir.exists() and not store.index_path.exists()):
        return
    notes, _ = store.load()
    try:
        store.index_path.parent.mkdir(parents=True, exist_ok=True)
        store.index_path.write_text(render_index(notes), encoding="utf-8")
    except OSError as exc:
        raise click.ClickException(str(exc)) from exc


@standing.command("lint")
@click.option("--path", "path_", type=click.Path(file_okay=False), default=".")
@click.option("--json", "as_json", is_flag=True)
def lint_cmd(path_: str, as_json: bool) -> None:
    """Lint standing notes and report errors and warnings."""
    root = Path(path_).resolve()
    store = StandingStore(root / "sdd" / "standing")
    _safe_index(root, store.index_path)
    report, warnings = _report(root, store)
    for warning in warnings:
        click.echo(f"warning: {warning}", err=True)
    if as_json:
        click.echo(report.model_dump_json())
    else:
        _show_findings(report.findings)
    if not report.ok:
        raise click.exceptions.Exit(1)


def adr_status_resolver(root: Path) -> Callable[[str], str | None]:
    """Read configured ADR Markdown files once and return a status lookup."""
    from parrot.knowledge.wiki.decisions.models import DecisionConfig
    from parrot.knowledge.wiki.decisions.parser import parse_adr, parse_frontmatter

    statuses: dict[str, str] = {}
    paths = {path for pattern in DecisionConfig().adr_globs for path in root.glob(pattern) if path.is_file()}
    for path in sorted(paths):
        try:
            text = path.read_text(encoding="utf-8")
            record, _ = parse_adr(path.relative_to(root).as_posix(), text)
        except (OSError, UnicodeError):
            continue
        if record is not None:
            statuses[record.decision_id] = record.source_status
            if record.external_id:
                statuses[record.external_id] = record.source_status
            # Ids such as ADR-SEED-0003 are not parser aliases: key them by the declared frontmatter id too.
            declared = parse_frontmatter(text.splitlines())[0].get("id")
            if declared:
                statuses[declared] = record.source_status
    return statuses.get
