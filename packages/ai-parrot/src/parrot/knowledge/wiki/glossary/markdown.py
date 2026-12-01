"""Markdown term files: one sense per file, YAML frontmatter (FEAT-917)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import yaml
from pydantic import ValidationError

from parrot.knowledge.wiki.glossary.models import TERM_ID_PREFIX, GlossaryTerm, term_id_for, validation_message
from parrot.knowledge.wiki.glossary.service import GlossaryService

logger = logging.getLogger(__name__)
FRONTMATTER_DELIMITER = "---"
ALLOWED_KEYS = frozenset(
    {"name", "sense", "aliases", "language", "status", "case_sensitive", "replaced_by", "related", "defines"}
)


def term_file_name(term: GlossaryTerm) -> str:
    """Return ``<slug>[.<sense>].md`` for ``term``."""
    return term_id_for(term.name, term.sense)[len(TERM_ID_PREFIX) :] + ".md"


def parse_term_file(path: Path) -> GlossaryTerm:
    """Parse one term file.

    Args:
        path: Markdown term file to parse.

    Returns:
        The validated glossary term.

    Raises:
        ValueError: Naming the file and the offending key or missing part.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"{path}: could not read term file: {exc}") from exc

    if not lines or lines[0].strip() != FRONTMATTER_DELIMITER:
        raise ValueError(f"{path}: missing opening frontmatter delimiter")

    try:
        # Only an unindented delimiter closes the frontmatter: YAML continuation lines are always indented, so
        # a name or alias containing "\n---\n" (dumped as an indented "  ---" line) stays inside its value.
        closing_index = next(
            index for index, line in enumerate(lines[1:], start=1) if line.rstrip() == FRONTMATTER_DELIMITER
        )
    except StopIteration as exc:
        raise ValueError(f"{path}: missing closing frontmatter delimiter") from exc

    try:
        metadata = yaml.safe_load("\n".join(lines[1:closing_index]))
    except yaml.YAMLError as exc:
        raise ValueError(f"{path}: invalid YAML frontmatter: {exc}") from exc
    if metadata is None:
        metadata = {}
    if not isinstance(metadata, dict):
        raise ValueError(f"{path}: frontmatter must be a mapping")

    unknown_keys = sorted((key for key in metadata if key not in ALLOWED_KEYS), key=str)
    if unknown_keys:
        raise ValueError(f"{path}: unknown frontmatter key {unknown_keys[0]!r}")
    if "name" not in metadata or not metadata["name"]:
        raise ValueError(f"{path}: missing required frontmatter key 'name'")

    content_lines = lines[closing_index + 1 :]
    while content_lines and not content_lines[0].strip():
        content_lines.pop(0)
    paragraph_end = next(
        (index for index, line in enumerate(content_lines) if not line.strip()),
        len(content_lines),
    )
    definition = "\n".join(content_lines[:paragraph_end]).strip()
    if not definition:
        raise ValueError(f"{path}: missing definition after frontmatter")
    body_lines = content_lines[paragraph_end + 1 :]
    while body_lines and not body_lines[0].strip():
        body_lines.pop(0)
    body = "\n".join(body_lines).rstrip()  # leading indentation is meaningful Markdown

    try:
        return GlossaryTerm(**metadata, definition=definition, body=body)
    except ValidationError as exc:
        raise ValueError(f"{path}: invalid term: {validation_message(exc)}") from exc
    except ValueError as exc:
        raise ValueError(f"{path}: invalid term: {exc}") from exc


def render_term_file(term: GlossaryTerm) -> str:
    """Render ``term`` as a term file, omitting default-valued keys."""
    metadata: dict[str, object] = {"name": term.name}
    optional_values = (
        ("sense", term.sense, None),
        ("aliases", term.aliases, []),
        ("language", term.language, None),
        ("status", term.status, "active"),
        ("case_sensitive", term.case_sensitive, False),
        ("replaced_by", term.replaced_by, None),
        ("related", term.related, []),
        ("defines", term.defines, []),
    )
    for key, value, default in optional_values:
        if value != default:
            metadata[key] = value

    frontmatter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False)
    content = term.definition.strip()
    if term.body.strip():
        content = f"{content}\n\n{term.body.strip(chr(10)).rstrip()}"
    return f"{FRONTMATTER_DELIMITER}\n{frontmatter}{FRONTMATTER_DELIMITER}\n{content}\n"


def write_through(term: GlossaryTerm, source_dir: Path, file_name: str | None = None) -> Path:
    """Write or overwrite the term's file under ``source_dir``.

    Args:
        term: Term to render.
        source_dir: Tracked glossary source directory.
        file_name: The tracked file that already holds the term, such as a hand-named ``foo.md``
            (see :func:`load_term_file`). Defaults to :func:`term_file_name`.

    Returns:
        The written file path.

    Raises:
        ValueError: If ``file_name`` is not a plain ``.md`` file name.
    """
    name = file_name or term_file_name(term)
    if Path(name).name != name or not name.endswith(".md"):
        raise ValueError(f"invalid glossary term file name: {name!r}")
    source_dir.mkdir(parents=True, exist_ok=True)
    path = source_dir / name
    path.write_text(render_term_file(term), encoding="utf-8")
    return path


def remove_source_file(term_id: str, source_dir: Path) -> list[Path]:
    """Delete every tracked file under ``source_dir`` that defines ``term_id``.

    A term synced from a hand-named file (``foo.md``) lives there, not in ``<slug>.md``, and any file
    left that still defines it would bring the term back on the next build. An unreadable
    ``<slug>.md`` goes too; a ``<slug>.md`` that defines another term stays.

    Args:
        term_id: Stable ``term:`` identifier.
        source_dir: Tracked glossary source directory.

    Returns:
        The removed paths, in name order; empty when no file defined the term.

    Raises:
        ValueError: If ``term_id`` does not use the glossary term prefix.
    """
    if not term_id.startswith(TERM_ID_PREFIX):
        raise ValueError(f"invalid glossary term id: {term_id!r}")
    relative_id = term_id[len(TERM_ID_PREFIX) :]
    if not relative_id or Path(relative_id).name != relative_id:
        raise ValueError(f"invalid glossary term id: {term_id!r}")
    paths = _source_paths(source_dir)
    if paths is None:
        return []
    target_name = f"{relative_id}.md"
    removed: list[Path] = []
    for path in paths:
        try:
            term = parse_term_file(path)
            defines_term = term_id_for(term.name, term.sense) == term_id
        except (OSError, ValueError):
            defines_term = path.name == target_name
        if not defines_term:
            continue
        try:
            path.unlink()
        except FileNotFoundError:
            continue
        removed.append(path)
    return removed


async def load_term_file(service: GlossaryService, term_id: str, source_dir: Path) -> str | None:
    """Bring the tracked file(s) of ``term_id`` into the plane before it is changed and written back.

    The plane may be unbuilt (fresh clone) or older than the file; updating from it alone would
    overwrite the tracked content. Only this term is loaded and nothing is removed.

    Args:
        service: Writable glossary plane.
        term_id: Term about to be updated.
        source_dir: Tracked glossary source directory.

    Returns:
        The name of the file the term was loaded from, which a write-back must reuse (the last one
        when several files define it), or ``None`` when no file defines it.

    Raises:
        ValueError: When the term's own ``<slug>.md`` cannot be read: it must not be overwritten.
    """
    paths = await asyncio.to_thread(_source_paths, source_dir)
    if paths is None:
        return None
    target_name = term_id[len(TERM_ID_PREFIX) :] + ".md"
    loaded_from: str | None = None
    for path in paths:
        try:
            term = await asyncio.to_thread(parse_term_file, path)
            found_id = term_id_for(term.name, term.sense)
        except (OSError, ValueError):
            if path.name == target_name:
                raise
            continue
        if found_id == term_id:
            await service.add_term(term, source_file=path.name, allow_rename=True)
            loaded_from = path.name
    return loaded_from


def _import_paths(source: Path) -> list[Path]:
    """Return deterministic term-file paths for an import source."""
    if source.is_file():
        return [source]
    if source.is_dir():
        return sorted(source.glob("*.md"))
    raise FileNotFoundError(f"source does not exist: {source}")


def _source_paths(source_dir: Path) -> list[Path] | None:
    """Return source files, or ``None`` when the source directory is absent."""
    if not source_dir.is_dir():
        return None
    return sorted(source_dir.glob("*.md"))


def _sync_paths(source_dir: Path) -> list[Path]:
    """Return source files for a sync; a missing directory is an empty source.

    Git does not keep an empty directory, so deleting the last term file removes ``source_dir`` itself.

    Raises:
        NotADirectoryError: When ``source_dir`` exists but is not a directory.
    """
    if not source_dir.exists():
        return []
    if not source_dir.is_dir():
        raise NotADirectoryError(f"glossary source is not a directory: {source_dir}")
    return sorted(source_dir.glob("*.md"))


def _error_message(path: Path, exc: Exception) -> str:
    """Format a per-file error without repeating a path already in the message."""
    message = str(exc)
    return message if str(path) in message else f"{path}: {message}"


async def _import_terms(
    service: GlossaryService,
    source: Path,
    *,
    asserted_by: str | None = None,
) -> tuple[int, list[str]]:
    """Import one file or every ``*.md`` under a directory.

    Args:
        service: Writable glossary plane.
        source: One term file or a directory of term files.
        asserted_by: Optional authorship identifier passed to the service.

    Returns:
        A pair of imported-file count and per-file errors. Invalid files are skipped.
    """
    try:
        paths = await asyncio.to_thread(_import_paths, source)
    except OSError as exc:
        return 0, [_error_message(source, exc)]

    imported = 0
    errors: list[str] = []
    for path in paths:
        try:
            term = await asyncio.to_thread(parse_term_file, path)
            await service.add_term(term, asserted_by=asserted_by)
        except (OSError, ValueError) as exc:
            errors.append(_error_message(path, exc))
            continue
        imported += 1
    return imported, errors


async def export_terms(service: GlossaryService, target_dir: Path) -> int:
    """Write every term of the plane to ``target_dir``.

    Args:
        service: Glossary plane to export.
        target_dir: Directory receiving one Markdown file per term.

    Returns:
        The number of files written.
    """
    terms = sorted(await service.list_terms(), key=term_file_name)
    await asyncio.to_thread(target_dir.mkdir, parents=True, exist_ok=True)
    for term in terms:
        await asyncio.to_thread(write_through, term, target_dir)
    return len(terms)


async def _sync_from_source(service: GlossaryService, source_dir: Path) -> tuple[int, int, list[str]]:
    """Make the plane mirror ``source_dir`` according to the source-sync rules.

    A missing ``source_dir`` is an empty source: every term recorded with a source file is removed, while
    terms without one (imports, untracked planes) stay. Two files defining the same term id are reported;
    the file named after the id wins, else the first in name order.

    Args:
        service: Writable glossary plane.
        source_dir: Tracked directory containing term Markdown files.

    Returns:
        Counts of upserted and removed terms followed by per-file errors.
    """
    try:
        paths = await asyncio.to_thread(_sync_paths, source_dir)
    except OSError as exc:
        return 0, 0, [_error_message(source_dir, exc)]

    by_id: dict[str, tuple[str, GlossaryTerm]] = {}
    errors: list[str] = []
    for path in paths:
        relative_path = path.relative_to(source_dir).as_posix()
        try:
            term = await asyncio.to_thread(parse_term_file, path)
            term_id = term_id_for(term.name, term.sense)
        except (OSError, ValueError) as exc:
            errors.append(_error_message(path, exc))
            continue
        kept = by_id.get(term_id)
        if kept is None:
            by_id[term_id] = (relative_path, term)
            continue
        if relative_path == term_file_name(term):
            skipped, by_id[term_id] = kept[0], (relative_path, term)
        else:
            skipped = relative_path
        errors.append(f"{source_dir / skipped}: duplicate of {term_id}, defined in {by_id[term_id][0]}; skipped")
    parsed = [(relative_path, term_id, term) for term_id, (relative_path, term) in by_id.items()]

    # Stale terms go first: a file whose name or sense changed now yields another id, and keeping the
    # old one would leave a ghost term (or make the new sense collide with it).
    present_files = {path.relative_to(source_dir).as_posix() for path in paths}
    current_ids = {relative_path: term_id for relative_path, term_id, _ in parsed}
    source_files = await service.list_term_sources()
    removed = 0
    for term_id, source_file in sorted(source_files.items()):
        renamed = current_ids.get(source_file, term_id) != term_id
        if source_file in present_files and not renamed:
            continue
        if await service.remove_term(term_id):
            removed += 1
        del source_files[term_id]

    existing_terms = {term_id_for(term.name, term.sense): term for term in await service.list_terms()}
    upserted = 0
    for relative_path, term_id, term in parsed:
        if existing_terms.get(term_id) == term and source_files.get(term_id) == relative_path:
            continue
        try:
            await service.add_term(term, source_file=relative_path, allow_rename=True)
        except (OSError, ValueError) as exc:
            errors.append(_error_message(source_dir / relative_path, exc))
            continue
        existing_terms[term_id] = term
        source_files[term_id] = relative_path
        upserted += 1
    return upserted, removed, errors


async def import_terms(
    service: GlossaryService,
    source: Path,
    *,
    asserted_by: str | None = None,
) -> tuple[int, list[str]]:
    """Import one file or every ``*.md`` under a directory as one batch (one bank rebuild).

    Args:
        service: Writable glossary plane.
        source: One term file or a directory of term files.
        asserted_by: Optional authorship identifier passed to the service.

    Returns:
        A pair of imported-file count and per-file errors. Invalid files are skipped.
    """
    async with service.batch():
        return await _import_terms(service, source, asserted_by=asserted_by)


async def sync_from_source(service: GlossaryService, source_dir: Path) -> tuple[int, int, list[str]]:
    """Mirror ``source_dir`` into the plane as one batch: one plane lock, one bank rebuild.

    A missing ``source_dir`` is an empty source, and duplicate term ids are reported (see
    :func:`_sync_from_source`).

    Args:
        service: Writable glossary plane.
        source_dir: Tracked directory containing term Markdown files.

    Returns:
        Counts of upserted and removed terms followed by per-file errors.
    """
    async with service.batch():
        return await _sync_from_source(service, source_dir)
