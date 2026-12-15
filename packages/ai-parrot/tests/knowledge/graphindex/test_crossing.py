"""Unit tests for parrot.knowledge.graphindex.crossing — plain pytest, no database."""

import base64
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from parrot.knowledge.graphindex.crossing import (
    EntityCondition,
    EntityQuery,
    decode_cursor,
    encode_cursor,
    fts_document,
)
from parrot.knowledge.graphindex.schema import EdgeKind


def test_query_rejects_empty_and_out_of_limits():
    with pytest.raises(ValidationError):
        EntityQuery()
    with pytest.raises(ValidationError):
        EntityCondition(any_of=[f"n{i}" for i in range(51)])
    with pytest.raises(ValidationError):
        EntityQuery(
            entities=[EntityCondition(any_of=["n"]) for _ in range(11)],
        )
    with pytest.raises(ValidationError):
        EntityQuery(attributes={"a": 1}, limit=0)
    with pytest.raises(ValidationError):
        EntityQuery(attributes={"a": 1}, limit=201)
    with pytest.raises(ValidationError):
        EntityQuery(attributes={"a": 1}, since=datetime(2026, 1, 1))
    with pytest.raises(ValidationError):
        EntityQuery(attributes={"a": 1}, until=datetime(2026, 1, 1))


def test_attribute_name_is_restricted():
    for bad in ('a"b', "a[0]", "", "a" * 65):
        with pytest.raises(ValidationError):
            EntityQuery(attributes={bad: "x"})
        with pytest.raises(ValidationError):
            EntityCondition(any_of=["n"], attributes={bad: "x"})
    # Valid names are accepted on both models.
    query = EntityQuery(
        entities=[EntityCondition(any_of=["n"], attributes={"role_1.x-y": "from"})],
        attributes={"entity_type": "email"},
    )
    assert query.attributes["entity_type"] == "email"


def test_cursor_round_trip_and_garbage():
    date = datetime(2026, 3, 4, 5, 6, 7, 123456, tzinfo=timezone.utc)
    cursor = encode_cursor(date, "node:1")
    decoded_date, decoded_id = decode_cursor(cursor)
    assert decoded_date == date
    assert decoded_id == "node:1"
    for garbage in ("", "abc", base64.urlsafe_b64encode(b"{}").decode()):
        with pytest.raises(ValueError):
            decode_cursor(garbage)


def test_fts_document_folds_and_caps():
    doc = fts_document("Pokémon")
    assert "pokemon" in doc
    assert "Pokémon" in doc
    # Plain ASCII is not doubled.
    assert fts_document("plain ascii") == "plain ascii"
    # An accent-heavy 3 MB text stays under the cap and is valid UTF-8.
    heavy = "é" * (3 * 1024 * 1024)
    capped = fts_document(heavy)
    assert len(capped.encode("utf-8")) <= 500_000
    capped.encode("utf-8")  # raises when not valid UTF-8


def test_blank_text_is_not_a_condition():
    with pytest.raises(ValidationError):
        EntityQuery(text="  ")
    query = EntityQuery(text="  ", attributes={"entity_type": "email"})
    assert query.text is None


def test_condition_relation_is_edge_kind():
    condition = EntityCondition(any_of=["n"], relation=EdgeKind.REFERENCES)
    assert condition.relation is EdgeKind.REFERENCES
