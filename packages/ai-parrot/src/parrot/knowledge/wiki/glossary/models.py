"""Glossary data models, the term-id rule and the term <-> page mapping (FEAT-917)."""

from __future__ import annotations

import json
import re
from typing import Any, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from parrot.knowledge.wiki.glossary.matcher import normalize_text
from parrot.knowledge.wiki.store import WikiPageRecord, estimate_tokens

TermStatus = Literal["active", "deprecated"]
MatchLane = Literal["exact", "fuzzy"]
GlossaryLayer = Literal["agent_tenant", "agent", "shared_tenant", "shared", "repo"]

TERM_CATEGORY = "term"
TERM_ID_PREFIX = "term:"
REL_RELATED = "related_term"
REL_DEFINES = "defines"
ATTR_ALIASES, ATTR_LANGUAGE, ATTR_STATUS = "aliases", "language", "status"
ATTR_CASE_SENSITIVE, ATTR_REPLACED_BY, ATTR_SENSE = "case_sensitive", "replaced_by", "sense"
ATTR_RELATED, ATTR_DEFINES, ATTR_SOURCE_FILE = "related", "defines", "source_file"
_SENSE_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class GlossaryTerm(BaseModel):
    """One sense of one term."""

    model_config = ConfigDict(extra="forbid")
    name: str = Field(..., min_length=1)
    sense: str | None = None
    definition: str = Field(..., min_length=1, max_length=400)
    body: str = ""
    aliases: list[str] = Field(default_factory=list)
    language: str | None = None
    status: TermStatus = "active"
    case_sensitive: bool = False
    replaced_by: str | None = None
    related: list[str] = Field(default_factory=list)
    defines: list[str] = Field(default_factory=list)

    @field_validator("definition")
    @classmethod
    def _single_paragraph(cls, value: str) -> str:
        """Store the definition as a term file reads it back: one paragraph, ``\\n`` line ends, trimmed.

        The file parser splits lines with ``str.splitlines`` (CR, CRLF, form feed, U+2028, ...) and ends the
        paragraph at the first line that is blank once stripped (NBSP included), so the same rules apply here.
        """
        definition = "\n".join(value.splitlines()).strip()
        if not definition:
            raise ValueError("must not be blank")
        if any(not line.strip() for line in definition.split("\n")):
            raise ValueError("must be a single paragraph; put the rest in the body")
        return definition

    @field_validator("body")
    @classmethod
    def _canonical_body(cls, value: str) -> str:
        """Store the body as a term file reads it back: ``\\n`` line ends, no leading blank lines, no trailing space."""
        lines = value.splitlines()
        while lines and not lines[0].strip():
            lines.pop(0)
        return "\n".join(lines).rstrip()  # leading indentation of the first line is meaningful Markdown


class BankEntry(BaseModel):
    """One sense as stored in bank.json and seen by the matcher."""

    term_id: str
    name: str
    definition: str
    aliases: list[str]
    case_sensitive: bool = False
    status: TermStatus = "active"
    replaced_by: str | None = None
    related: list[str] = Field(default_factory=list)
    layer: GlossaryLayer = "repo"


class AliasBank(BaseModel):
    """Compiled aliases for one glossary plane."""

    schema_version: int = 1
    version: str
    entries: list[BankEntry]


class TermMatch(BaseModel):
    """A glossary match and its candidate senses."""

    surface: str
    alias: str
    lane: MatchLane
    confidence: float
    senses: list[BankEntry]


class GlossaryBudget(BaseModel):
    """Limits for glossary context expansion."""

    max_terms: int = 12
    max_tokens: int = 600
    max_expansion: int = 3


class GapCandidate(BaseModel):
    """A token candidate awaiting glossary curation."""

    token: str
    count: int
    first_seen: str
    last_seen: str
    status: Literal["open", "dismissed"] = "open"


def validation_message(exc: ValidationError) -> str:
    """Return a one-line ``field: reason`` summary of a model validation failure.

    ``str(exc)`` starts with a ``1 validation error for GlossaryTerm`` header, which is all a caller that
    keeps only the first line (a tool result) would show.

    Args:
        exc: The validation error raised by a glossary model.

    Returns:
        Every error as ``field: reason``, joined by ``"; "``.
    """
    parts: list[str] = []
    for error in exc.errors():
        field = ".".join(str(part) for part in error.get("loc", ()))
        reason = str(error.get("msg", "")).removeprefix("Value error, ")
        parts.append(f"{field}: {reason}" if field else reason)
    return "; ".join(parts) or str(exc)


def term_id_for(name: str, sense: str | None = None) -> str:
    """Build the stable identifier for a glossary term.

    Args:
        name: Human-readable canonical term name.
        sense: Optional kebab-case sense key.

    Returns:
        ``term:<slug>`` or ``term:<slug>.<sense>``.

    Raises:
        ValueError: When the normalized name is empty or the sense is not kebab-case.
    """
    slug = normalize_text(name).replace(" ", "-")
    if not slug:
        raise ValueError("term name must contain at least one alphanumeric character")
    if sense is not None and _SENSE_RE.fullmatch(sense) is None:
        raise ValueError("term sense must be kebab-case")
    suffix = f".{sense}" if sense is not None else ""
    return f"{TERM_ID_PREFIX}{slug}{suffix}"


def term_to_page(
    term: GlossaryTerm,
    *,
    asserted_by: str | None = None,
    extra_attrs: Mapping[str, str] | None = None,
) -> WikiPageRecord:
    """Map a glossary term to its authored wiki page representation."""
    body = term.body or term.definition
    attrs: dict[str, str] = {
        ATTR_ALIASES: json.dumps(term.aliases),
        ATTR_STATUS: term.status,
        ATTR_CASE_SENSITIVE: "1" if term.case_sensitive else "0",
        ATTR_RELATED: json.dumps(term.related),
        ATTR_DEFINES: json.dumps(term.defines),
    }
    optional_attrs = {
        ATTR_LANGUAGE: term.language,
        ATTR_REPLACED_BY: term.replaced_by,
        ATTR_SENSE: term.sense,
    }
    attrs.update({key: value for key, value in optional_attrs.items() if value is not None})
    if extra_attrs:
        attrs.update(extra_attrs)

    term_id = term_id_for(term.name, term.sense)
    return WikiPageRecord(
        concept_id=term_id,
        node_id=term_id,
        title=term.name,
        category=TERM_CATEGORY,
        summary=term.definition,
        body=body,
        token_count=estimate_tokens(body),
        origin="authored",
        asserted_by=asserted_by,
        attrs=attrs,
    )


def page_to_term(page: Mapping[str, Any], attrs: Mapping[str, str]) -> GlossaryTerm:
    """Map a term page and its string attributes back to a glossary term.

    Raises:
        ValueError: When ``page`` is not a term page.
    """
    if page.get("category") != TERM_CATEGORY:
        raise ValueError("page category must be 'term'")

    definition = str(page.get("summary", ""))
    stored_body = str(page.get("body", ""))
    body = "" if stored_body == definition else stored_body

    def list_attr(key: str) -> list[str]:
        value = attrs.get(key, "[]")
        return list(json.loads(value))

    return GlossaryTerm(
        name=str(page.get("title", "")),
        sense=attrs.get(ATTR_SENSE),
        definition=definition,
        body=body,
        aliases=list_attr(ATTR_ALIASES),
        language=attrs.get(ATTR_LANGUAGE),
        status=attrs.get(ATTR_STATUS, "active"),
        case_sensitive=attrs.get(ATTR_CASE_SENSITIVE, "0") == "1",
        replaced_by=attrs.get(ATTR_REPLACED_BY),
        related=list_attr(ATTR_RELATED),
        defines=list_attr(ATTR_DEFINES),
    )
