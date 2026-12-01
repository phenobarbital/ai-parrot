"""Transport-neutral glossary operations (FEAT-917)."""

from __future__ import annotations

import logging
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from parrot.knowledge.wiki.glossary.bank import load_bank
from parrot.knowledge.wiki.glossary.markdown import load_term_file, term_file_name, write_through
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher
from parrot.knowledge.wiki.glossary.models import GlossaryTerm, term_id_for, validation_message
from parrot.knowledge.wiki.glossary.render import render_glossary_block
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.knowledge.wiki.operations import OperationResult

logger = logging.getLogger(__name__)
PREAMBLE_MAX_TOKENS = 600


class GlossaryDefineInput(BaseModel):
    """Arguments for looking up one full glossary definition."""

    term: str = Field(..., description="Term id, canonical name or alias")


class GlossaryResolveInput(BaseModel):
    """Arguments for matching glossary terms in free text."""

    text: str = Field(..., description="Free text to scan for glossary terms")
    budget_tokens: int = Field(default=600, description="Token budget for the returned definitions")


class GlossaryListInput(BaseModel):
    """Arguments for listing glossary terms."""

    status: str | None = Field(default=None, description="active|deprecated")


class GlossaryAddInput(BaseModel):
    """Arguments for adding or updating a glossary term."""

    name: str = Field(..., description="Canonical name")
    definition: str = Field(..., description="Short definition, one or two sentences")
    aliases: list[str] = Field(default_factory=list, description="Acronyms, variants, other languages")
    body: str = Field(default="", description="Long explanation (markdown)")
    sense: str | None = Field(default=None, description="Kebab-case sense key when the name has several senses")
    language: str | None = Field(default=None, description="BCP-47 language tag of the definition")
    case_sensitive: bool = Field(default=False, description="Match exactly, keeping case (acronyms)")


class GlossaryGapsInput(BaseModel):
    """Arguments for listing unmatched glossary candidates."""

    limit: int = Field(default=50, description="Maximum number of candidates")


GLOSSARY_OPERATIONS: dict[str, tuple[type[BaseModel], str]] = {
    "glossary_define": (
        GlossaryDefineInput,
        "Define an internal term of this project's glossary (id, canonical name or alias): meaning, aliases, "
        "long explanation and related terms.",
    ),
    "glossary_resolve": (
        GlossaryResolveInput,
        "Find the glossary terms that appear in a text and return their short definitions.",
    ),
    "glossary_list": (
        GlossaryListInput,
        "List the terms of this project's glossary, optionally filtered by status (active or deprecated).",
    ),
    "glossary_add": (GlossaryAddInput, "Add or update a term in this project's glossary."),
    "glossary_gaps": (
        GlossaryGapsInput,
        "List jargon-looking tokens seen in questions that match no glossary term, most frequent first.",
    ),
}


def _error_result(exc: Exception) -> OperationResult:
    """Return a single-line failed result for an operation exception."""
    logger.debug("glossary operation failed: %s", exc)
    if isinstance(exc, ValidationError):
        # The first line of str(ValidationError) is only "1 validation error for GlossaryTerm".
        return OperationResult(text=validation_message(exc), is_error=True)
    message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
    return OperationResult(text=message, is_error=True)


async def _related_names(service: GlossaryService, term: GlossaryTerm) -> list[str]:
    """Resolve the display names of ``term``'s related terms."""
    names: list[str] = []
    for related_id in term.related:
        related = await service.get_term(related_id)
        if related is not None:
            names.append(related.name)
    return names


def _definition_text(term: GlossaryTerm, related_names: list[str]) -> str:
    """Render the complete plain-text definition for one glossary term."""
    lines = [term.name]
    if term.aliases:
        lines.append(f"Aliases: {', '.join(term.aliases)}")
    lines.append(term.definition)
    if term.body:
        lines.append(term.body)
    if related_names:
        lines.append(f"Related: {', '.join(related_names)}")
    return "\n".join(lines)


async def op_glossary_define(service: GlossaryService, params: GlossaryDefineInput) -> OperationResult:
    """Return full glossary definitions for a term id, name, or alias."""
    try:
        view = GlossaryView([(service.layer, service.plane_dir)], refresh_seconds=0)
        terms: list[GlossaryTerm] = []
        for entry in view.lookup(params.term):
            term_id = entry.get("term_id")
            if not isinstance(term_id, str):
                continue
            term = await service.get_term(term_id)
            if term is not None:
                terms.append(term)
        if not terms:
            return OperationResult(text=f"unknown term: {params.term}", is_error=True)

        definitions = [_definition_text(term, await _related_names(service, term)) for term in terms]
        return OperationResult(text="\n\n".join(definitions), data={"terms": [term.model_dump() for term in terms]})
    except Exception as exc:  # noqa: BLE001 — operations report failures rather than raise
        return _error_result(exc)


async def op_glossary_resolve(service: GlossaryService, params: GlossaryResolveInput) -> OperationResult:
    """Find terms in text and render their concise glossary block."""
    try:
        view = GlossaryView([(service.layer, service.plane_dir)], refresh_seconds=0)
        matches = view.resolve(params.text)
        text = render_glossary_block(
            matches,
            view.bank,
            max_tokens=params.budget_tokens,
            tool_hint="glossary_define",
        )
        payload_matches = [
            {
                "surface": match["surface"],
                "alias": match["alias"],
                "lane": match["lane"],
                "term_ids": [sense["term_id"] for sense in match["senses"] if isinstance(sense.get("term_id"), str)],
            }
            for match in matches
        ]
        return OperationResult(text=text, data={"matches": payload_matches})
    except Exception as exc:  # noqa: BLE001 — operations report failures rather than raise
        return _error_result(exc)


async def op_glossary_list(service: GlossaryService, params: GlossaryListInput) -> OperationResult:
    """List glossary terms, optionally filtered to one supported status."""
    if params.status not in {None, "active", "deprecated"}:
        return OperationResult(text="status must be active or deprecated", is_error=True)
    try:
        terms = await service.list_terms(status=params.status)
        term_ids = [term_id_for(term.name, term.sense) for term in terms]
        lines = [f"{term_id} — {term.name}: {term.definition}" for term_id, term in zip(term_ids, terms, strict=True)]
        return OperationResult(text="\n".join(lines), data={"terms": term_ids})
    except Exception as exc:  # noqa: BLE001 — operations report failures rather than raise
        return _error_result(exc)


async def op_glossary_add(service: GlossaryService, params: GlossaryAddInput) -> OperationResult:
    """Add or update a glossary term and write its tracked source when configured."""
    try:
        term = GlossaryTerm(
            name=params.name,
            definition=params.definition,
            aliases=params.aliases,
            body=params.body,
            sense=params.sense,
            language=params.language,
            case_sensitive=params.case_sensitive,
        )
        tracked = None
        if service.source_dir is not None:
            tracked = await load_term_file(service, term_id_for(term.name, term.sense), service.source_dir)
        # "Add or update": an update changes only what the caller filled in.
        supplied = {key for key, value in params.model_dump().items() if value not in (None, "", [], False)}
        term = await service.merge_with_existing(term, supplied)
        # A hand-named tracked file keeps its name; a term with no file gets ``<slug>.md``.
        source_file = (tracked or term_file_name(term)) if service.source_dir is not None else None
        term_id = await service.add_term(term, source_file=source_file)
        if service.source_dir is not None:
            write_through(term, service.source_dir, tracked)
        return OperationResult(text=f"added term: {term_id}", data={"term_id": term_id})
    except Exception as exc:  # noqa: BLE001 — operations report failures rather than raise
        return _error_result(exc)


async def op_glossary_gaps(service: GlossaryService, params: GlossaryGapsInput) -> OperationResult:
    """List unmatched jargon candidates in descending frequency order."""
    try:
        gaps = await service.list_gaps(limit=params.limit)
        lines = [f"{gap.token} ×{gap.count} (last {gap.last_seen.split('T', maxsplit=1)[0]})" for gap in gaps]
        return OperationResult(text="\n".join(lines), data={"gaps": [gap.model_dump() for gap in gaps]})
    except Exception as exc:  # noqa: BLE001 — operations report failures rather than raise
        return _error_result(exc)


def glossary_preamble(plane_dir: Path | None, text: str, *, budget_tokens: int) -> str:
    """Definitions block for ``text`` from the repository bank, or '' — never raises."""
    if plane_dir is None:
        return ""
    try:
        bank = load_bank(plane_dir)
        if bank is None:
            return ""
        matches = GlossaryMatcher(bank).match(text)
        if not matches:
            return ""
        block = render_glossary_block(
            matches,
            bank,
            max_tokens=min(PREAMBLE_MAX_TOKENS, budget_tokens // 4),
            tool_hint="glossary_define",
        )
        if block and "glossary_define" not in block:
            return block.replace(
                "</glossary>",
                "Call glossary_define for full definitions.\n</glossary>",
            )
        return block
    except Exception:  # noqa: BLE001 — prompt preambles must never fail a query
        logger.debug("glossary preamble failed", exc_info=True)
        return ""
