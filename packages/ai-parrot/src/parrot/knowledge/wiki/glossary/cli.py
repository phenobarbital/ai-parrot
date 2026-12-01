"""``wikitoolkit glossary`` — curate glossary planes (FEAT-917)."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import click

from parrot.knowledge.wiki.glossary.locations import DB_NAME
from parrot.knowledge.wiki.glossary.markdown import remove_source_file, term_file_name, write_through
from parrot.knowledge.wiki.glossary.models import GlossaryBudget, GlossaryTerm, TermStatus
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.knowledge.wiki.project import find_shared_root

_DIR_OPTION = click.option(
    "--dir",
    "dir_opt",
    type=click.Path(file_okay=False),
    default=None,
    help="Plane directory (default: the repository plane).",
)
_NO_GLOSSARY = "no glossary yet — add a term with `wikitoolkit glossary add`"


def _open_service(dir_opt: str | None, *, create: bool, write: bool = False) -> GlossaryService:
    """Open the plane at ``--dir``, or the repository plane.

    Only ``create`` verbs bring a plane into existence; every other verb needs an existing one and
    opens it writable when ``write`` is set.
    """
    if dir_opt is not None:
        if not create and not (Path(dir_opt) / DB_NAME).is_file():
            raise click.ClickException(_NO_GLOSSARY)
        return GlossaryService.from_dir(Path(dir_opt), read_only=not (create or write))

    root = find_shared_root(Path.cwd()) or Path.cwd().resolve()
    if not create and not (root / ".parrot" / "glossary" / DB_NAME).is_file():
        raise click.ClickException(_NO_GLOSSARY)
    return GlossaryService.from_root(Path.cwd())


def _term_id(term: GlossaryTerm) -> str:
    """Return the stable term id using the canonical source-file mapping."""
    return f"term:{Path(term_file_name(term)).stem}"


def _source_file(service: GlossaryService, term: GlossaryTerm, dir_opt: str | None) -> str | None:
    """Return the tracked source filename for repository-plane writes."""
    if dir_opt is None and service.source_dir is not None:
        return term_file_name(term)
    return None


def _write_through(service: GlossaryService, term: GlossaryTerm, dir_opt: str | None) -> None:
    """Update the tracked term file for repository-plane writes and report it."""
    if dir_opt is not None or service.source_dir is None:
        return
    path = write_through(term, service.source_dir)
    click.echo(f"wrote source file: {path}")


async def _required_term(service: GlossaryService, ref: str) -> GlossaryTerm:
    """Resolve ``ref`` or raise a user-facing unknown-term error."""
    term = await service.get_term(ref)
    if term is None:
        raise click.ClickException(f"unknown glossary term: {ref}")
    return term


@click.group(name="glossary")
def glossary() -> None:
    """Manage the glossary of internal terms."""


@glossary.command("add")
@click.argument("name")
@click.option("--definition", required=True, help="Short definition (one or two sentences).")
@click.option("--alias", "aliases", multiple=True, help="Alias (repeatable).")
@click.option("--sense", default=None, help="Kebab-case sense key when the name has several senses.")
@click.option("--body-file", type=click.Path(dir_okay=False, exists=True), default=None, help="Long body (markdown).")
@click.option("--language", default=None, help="BCP-47 tag of the definition.")
@click.option("--case-sensitive", is_flag=True, help="Match exactly, keeping case (acronyms).")
@_DIR_OPTION
def add(
    name: str,
    definition: str,
    aliases: tuple[str, ...],
    sense: str | None,
    body_file: str | None,
    language: str | None,
    case_sensitive: bool,
    dir_opt: str | None,
) -> None:
    """Add or update a term."""
    try:
        body = Path(body_file).read_text(encoding="utf-8") if body_file else ""
        term = GlossaryTerm(
            name=name,
            definition=definition,
            aliases=list(aliases),
            sense=sense,
            body=body,
            language=language,
            case_sensitive=case_sensitive,
        )
        service = _open_service(dir_opt, create=True)
        term_id = asyncio.run(
            service.add_term(
                term,
                asserted_by=os.environ.get("USER"),
                source_file=_source_file(service, term, dir_opt),
            )
        )
        _write_through(service, term, dir_opt)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"added {term_id}")


@glossary.command("show")
@click.argument("ref")
@_DIR_OPTION
def show(ref: str, dir_opt: str | None) -> None:
    """Show a term's full definition and metadata."""
    try:
        term = asyncio.run(_required_term(_open_service(dir_opt, create=False), ref))
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"Name: {term.name}")
    click.echo(f"ID: {_term_id(term)}")
    click.echo(f"Aliases: {', '.join(term.aliases) or '-'}")
    click.echo(f"Status: {term.status}")
    click.echo(f"Definition: {term.definition}")
    click.echo(f"Body: {term.body or '-'}")
    click.echo(f"Related: {', '.join(term.related) or '-'}")


@glossary.command("list")
@click.option("--status", type=click.Choice(["active", "deprecated"]), default=None)
@click.option("--json", "as_json", is_flag=True, help="Emit terms as JSON.")
@_DIR_OPTION
def list_terms(status: TermStatus | None, as_json: bool, dir_opt: str | None) -> None:
    """List terms in the selected plane."""
    try:
        terms = asyncio.run(_open_service(dir_opt, create=False).list_terms(status=status))
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    rows = [{"id": _term_id(term), **term.model_dump(mode="json")} for term in terms]
    if as_json:
        click.echo(json.dumps(rows, indent=2, ensure_ascii=False))
        return
    for row in rows:
        click.echo(f"{row['id']}\t{row['status']}\t{row['name']}\t{row['definition']}")


@glossary.command("edit")
@click.argument("ref")
@click.option("--definition", default=None, help="Replacement short definition.")
@click.option("--add-alias", "add_aliases", multiple=True, help="Alias to add (repeatable).")
@click.option("--remove-alias", "remove_aliases", multiple=True, help="Alias to remove (repeatable).")
@click.option("--body-file", type=click.Path(dir_okay=False, exists=True), default=None, help="Replacement body.")
@_DIR_OPTION
def edit(
    ref: str,
    definition: str | None,
    add_aliases: tuple[str, ...],
    remove_aliases: tuple[str, ...],
    body_file: str | None,
    dir_opt: str | None,
) -> None:
    """Edit a term's definition, aliases, or long body."""
    service = _open_service(dir_opt, create=False, write=True)

    async def update() -> GlossaryTerm:
        current = await _required_term(service, ref)
        removed = set(remove_aliases)
        aliases = [alias for alias in current.aliases if alias not in removed]
        aliases.extend(alias for alias in add_aliases if alias not in aliases)
        body = Path(body_file).read_text(encoding="utf-8") if body_file else current.body
        # Re-validate: model_copy would accept an over-long definition and make the plane unreadable.
        term = GlossaryTerm.model_validate(
            {
                **current.model_dump(),
                "definition": definition if definition is not None else current.definition,
                "aliases": aliases,
                "body": body,
            }
        )
        await service.add_term(
            term,
            asserted_by=os.environ.get("USER"),
            source_file=_source_file(service, term, dir_opt),
        )
        return term

    try:
        term = asyncio.run(update())
        _write_through(service, term, dir_opt)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"updated {_term_id(term)}")


@glossary.command("deprecate")
@click.argument("ref")
@click.option("--replaced-by", default=None, help="Replacement term reference.")
@_DIR_OPTION
def deprecate(ref: str, replaced_by: str | None, dir_opt: str | None) -> None:
    """Deprecate a term, optionally pointing to its replacement."""
    service = _open_service(dir_opt, create=False, write=True)

    async def mark_deprecated() -> GlossaryTerm:
        current = await _required_term(service, ref)
        term_id = _term_id(current)
        replacement_id = None
        if replaced_by is not None:
            replacement_id = _term_id(await _required_term(service, replaced_by))
        if not await service.deprecate_term(term_id, replaced_by=replacement_id):
            raise click.ClickException(f"unknown glossary term: {ref}")
        term = await _required_term(service, term_id)
        source_file = _source_file(service, term, dir_opt)
        await service.add_term(term, asserted_by=os.environ.get("USER"), source_file=source_file)
        return term

    try:
        term = asyncio.run(mark_deprecated())
        _write_through(service, term, dir_opt)
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"deprecated {_term_id(term)}")


@glossary.command("remove")
@click.argument("ref")
@_DIR_OPTION
def remove(ref: str, dir_opt: str | None) -> None:
    """Remove a term from the selected plane."""
    service = _open_service(dir_opt, create=False, write=True)

    async def remove_term() -> str:
        term_id = _term_id(await _required_term(service, ref))
        if not await service.remove_term(term_id):
            raise click.ClickException(f"unknown glossary term: {ref}")
        return term_id

    try:
        term_id = asyncio.run(remove_term())
        if dir_opt is None and service.source_dir is not None:
            source_path = service.source_dir / f"{term_id.removeprefix('term:')}.md"
            if remove_source_file(term_id, service.source_dir):
                click.echo(f"removed source file: {source_path}")
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"removed {term_id}")


@glossary.command("resolve")
@click.argument("text")
@_DIR_OPTION
def resolve(text: str, dir_opt: str | None) -> None:
    """Print the glossary block that would be injected for text."""
    try:
        service = _open_service(dir_opt, create=False)
        view = GlossaryView([("repo", service.plane_dir)], refresh_seconds=0)
        matches = view.resolve(text)
        if not matches:
            click.echo("no glossary terms found")
            return
        click.echo(view.render(matches, GlossaryBudget()))
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc


@glossary.command("rebuild-bank")
@_DIR_OPTION
def rebuild_bank(dir_opt: str | None) -> None:
    """Recompile the selected plane's alias bank."""
    try:
        path = asyncio.run(_open_service(dir_opt, create=False, write=True).rebuild_bank())
    except (OSError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(f"rebuilt {path}")
