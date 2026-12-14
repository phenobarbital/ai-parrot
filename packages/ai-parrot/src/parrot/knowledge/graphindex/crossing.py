"""Exhaustive entity crossing: request, result, cursor and the text that backends index (FEAT-1022)."""

from __future__ import annotations

import base64
import binascii
import json
from datetime import datetime
from typing import Annotated, Optional

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, field_validator, model_validator

from parrot.knowledge.graphindex.schema import EdgeKind, UniversalNode

AttributeValue = str | int | float | bool
AttributeName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,63}$")]

#: Postgres rejects a tsvector over 1 MB. Text under this size never reaches it (spec probe H).
_FTS_MAX_BYTES = 500_000


class EntityCondition(BaseModel):
    """One AND condition: the result must be linked, in either direction, to one of these nodes.

    Args:
        any_of: Node ids; one match is enough.
        relation: Restrict to this edge kind.
        attributes: Attributes of the edge. A value matches an equal scalar or a list that contains it.
    """

    any_of: list[str] = Field(min_length=1, max_length=50)
    relation: Optional[EdgeKind] = None
    attributes: dict[AttributeName, AttributeValue] = Field(default_factory=dict)


class EntityQuery(BaseModel):
    """Validated crossing request. All parts are combined with AND and at least one is required.

    Args:
        entities: Conditions on the relations of the node.
        attributes: Attributes of the node itself.
        text: Every word must appear in title, summary or body, with or without accents.
        since: Source date, inclusive.
        until: Source date, exclusive.
        limit: Page size.
        cursor: ``next_cursor`` of the previous page.
    """

    entities: list[EntityCondition] = Field(default_factory=list, max_length=10)
    attributes: dict[AttributeName, AttributeValue] = Field(default_factory=dict)
    text: Optional[str] = None
    since: Optional[AwareDatetime] = None
    until: Optional[AwareDatetime] = None
    limit: int = Field(default=25, ge=1, le=200)
    cursor: Optional[str] = None

    @field_validator("text")
    @classmethod
    def _blank_text_is_absent(cls, value: Optional[str]) -> Optional[str]:
        """Treat blank text as no text condition."""
        return value.strip() or None if value else None

    @model_validator(mode="after")
    def _require_one_part(self) -> "EntityQuery":
        """Reject a request that would return the whole graph."""
        if not (self.entities or self.attributes or self.text or self.since or self.until):
            raise ValueError("EntityQuery needs at least one of: entities, attributes, text, since, until")
        return self


class EntityHit(BaseModel):
    """One match and the date it is sorted by (source date, or ingestion time when undated)."""

    node: UniversalNode
    date: datetime


class EntityPage(BaseModel):
    """One page of a crossing. ``total`` counts every match, not only this page."""

    total: int
    hits: list[EntityHit] = Field(default_factory=list)
    next_cursor: Optional[str] = None


def encode_cursor(date: datetime, node_id: str) -> str:
    """Return an opaque cursor for the last hit of a page.

    Args:
        date: Sort date of the last hit (timezone-aware).
        node_id: ``node_id`` of the last hit; breaks ties between equal dates.

    Returns:
        A URL-safe base64 string that :func:`decode_cursor` reverses.
    """
    return base64.urlsafe_b64encode(json.dumps([date.isoformat(), node_id]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    """Return the ``(date, node_id)`` of :func:`encode_cursor`.

    Args:
        cursor: Opaque cursor produced by :func:`encode_cursor`.

    Returns:
        The ``(date, node_id)`` pair the cursor was built from.

    Raises:
        ValueError: When ``cursor`` is anything else.
    """
    try:
        payload = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        if not isinstance(payload, list) or len(payload) != 2:
            raise ValueError("invalid cursor")
        date_text, node_id = payload
        if not isinstance(date_text, str) or not isinstance(node_id, str):
            raise ValueError("invalid cursor")
        date = datetime.fromisoformat(date_text)
        if date.tzinfo is None:
            raise ValueError("invalid cursor")
    except (binascii.Error, UnicodeDecodeError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("invalid cursor") from exc
    return date, node_id


def fts_document(*parts: str | None) -> str:
    """Return the text to index: the parts as written plus, when different, their accent-folded form.

    The result never exceeds 500,000 bytes and is always valid UTF-8.

    Args:
        *parts: Text fragments (title, summary, body, ...); ``None`` and empty parts are skipped.

    Returns:
        The document a backend indexes for full-text search.
    """
    from parrot.knowledge.retrieval.lexicon import normalize_text  # its package loads about 200 modules

    raw = " ".join(part for part in parts if part)
    folded = normalize_text(raw)
    if folded == raw.lower():
        return raw.encode()[:_FTS_MAX_BYTES].decode("utf-8", "ignore")
    both = f"{raw} {folded}"
    if len(both.encode()) <= _FTS_MAX_BYTES:
        return both
    half = raw.encode()[: _FTS_MAX_BYTES // 2].decode("utf-8", "ignore")
    return f"{half} {normalize_text(half)}".encode()[:_FTS_MAX_BYTES].decode("utf-8", "ignore")
