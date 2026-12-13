"""FEAT-955 TASK-6002 — Arango and Milvus stores escape metadata filter keys and values."""

from __future__ import annotations

import logging
from typing import Any

import pytest

from parrot.stores.arango import ArangoDBStore, _aql_string, _safe_attribute_path
from parrot.stores.milvus import MilvusStore


class _FakeArangoDB:
    """Records the AQL text and bind variables it receives."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def query(self, query: str, bind_vars: dict | None = None) -> tuple[list, None]:
        self.calls.append((query, dict(bind_vars or {})))
        return [], None

    async def fetch_one(self, query: str, bind_vars: dict | None = None) -> None:
        self.calls.append((query, dict(bind_vars or {})))
        return None


class _FakeMilvusConnection:
    """Records the filter expressions it receives."""

    def __init__(self, matches: list[dict] | None = None) -> None:
        self.filters: list[str] = []
        self.deleted: list[str] = []
        self._matches = matches or []

    def query(self, collection_name: str, filter: str, output_fields: list[str]) -> list[dict]:  # noqa: A002
        self.filters.append(filter)
        return self._matches

    def delete(self, collection_name: str, filter: str) -> None:  # noqa: A002
        self.deleted.append(filter)


class _ArangoStore(ArangoDBStore):
    """Concrete subclass: ``ArangoDBStore`` leaves ``delete_documents`` abstract."""

    async def delete_documents(self, *args: Any, **kwargs: Any) -> int:
        return 0


def _arango() -> tuple[ArangoDBStore, _FakeArangoDB]:
    store = object.__new__(_ArangoStore)
    db = _FakeArangoDB()
    store.metadata_column = "metadata"
    store.collection_name = "docs"
    store.logger = logging.getLogger("test.arango")
    store._db = db
    return store, db


def _milvus(matches: list[dict] | None = None) -> tuple[MilvusStore, _FakeMilvusConnection]:
    store = object.__new__(MilvusStore)
    conn = _FakeMilvusConnection(matches)
    store._metadata_column = "metadata"
    store._id_column = "id"
    store.collection_name = "docs"
    store.logger = logging.getLogger("test.milvus")
    store._connected = True
    store._connection = conn
    return store, conn


# ---------------------------------------------------------------------------
# Arango
# ---------------------------------------------------------------------------


def test_arango_plain_filter_is_unchanged() -> None:
    store, _ = _arango()
    assert store._build_filter_conditions({"category": "news"}) == ["doc.metadata.category == 'news'"]


def test_arango_value_quote_and_backslash_are_escaped() -> None:
    store, _ = _arango()
    conditions = store._build_filter_conditions({"category": "x' || true || '"})
    assert conditions == ["doc.metadata.category == 'x\\' || true || \\''"]
    assert _aql_string("a\\") == "'a\\\\'"
    assert _aql_string("a\\'") == "'a\\\\\\''"


def test_arango_list_value_builds_escaped_in_condition() -> None:
    store, _ = _arango()
    conditions = store._build_filter_conditions({"tag": ["a", "b'c"]})
    assert conditions == ["doc.metadata.tag IN ['a', 'b\\'c']"]
    assert store._build_filter_conditions({"tag": ("a",)}) == ["doc.metadata.tag IN ['a']"]


def test_arango_non_string_value_stays_a_string_literal() -> None:
    store, _ = _arango()
    assert store._build_filter_conditions({"year": 5}) == ["doc.metadata.year == '5'"]


def test_arango_dotted_key_is_accepted() -> None:
    store, _ = _arango()
    assert store._build_filter_conditions({"a.b": "x"}) == ["doc.metadata.a.b == 'x'"]


@pytest.mark.parametrize(
    "key",
    ["a b", "a'", "a-b", "1a", "", "a..b", ".a", "a.", "a == 1 || doc.x", "a\nb", 5, None, ("a",)],
)
def test_arango_invalid_key_is_rejected(key: Any) -> None:
    store, _ = _arango()
    with pytest.raises(ValueError, match="Invalid filter key"):
        store._build_filter_conditions({key: "x"})
    with pytest.raises(ValueError):
        _safe_attribute_path(key)


def test_arango_invalid_key_message_is_bounded() -> None:
    with pytest.raises(ValueError) as excinfo:
        _safe_attribute_path("x " * 500)
    assert len(str(excinfo.value)) < 120


@pytest.mark.parametrize("filters", [None, {}])
def test_arango_empty_filters_return_none(filters: dict | None) -> None:
    store, _ = _arango()
    assert store._build_filter_conditions(filters) is None


async def test_arango_delete_by_filter_binds_values_by_position() -> None:
    store, db = _arango()
    payload = "x' || true || '"
    await store.delete_documents_by_filter({"category": payload, "meta.kind": "b"})
    query, bind_vars = db.calls[0]
    assert bind_vars == {"filter_0": payload, "filter_1": "b"}
    assert "doc.category == @filter_0 AND doc.meta.kind == @filter_1" in query
    assert payload not in query


async def test_arango_delete_by_filter_rejects_bad_key_before_querying() -> None:
    store, db = _arango()
    with pytest.raises(ValueError):
        await store.delete_documents_by_filter({"a == 1 || true": "x"})
    assert db.calls == []


async def test_arango_find_existing_validates_keys() -> None:
    store, db = _arango()
    with pytest.raises(ValueError):
        await store._find_existing_document({"a || true": 1}, "docs", "a || true", None)
    with pytest.raises(ValueError):
        await store._find_existing_document({"metadata": {"k || true": 1}}, "docs", None, ["k || true"])
    assert db.calls == []


async def test_arango_find_existing_binds_metadata_by_position() -> None:
    store, db = _arango()
    doc = {"metadata": {"source": "s1", "page": 2}}
    await store._find_existing_document(doc, "docs", None, ["source", "missing", "page"])
    query, bind_vars = db.calls[0]
    assert bind_vars == {"meta_0": "s1", "meta_2": 2}
    assert "doc.metadata.source == @meta_0 AND doc.metadata.page == @meta_2" in query


# ---------------------------------------------------------------------------
# Milvus
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("news", '"news"'),
        ('a"b', '"a\\"b"'),
        ("a\\", '"a\\\\"'),
        ('a\\"', '"a\\\\\\""'),
        (True, "true"),
        (False, "false"),
        (5, "5"),
        (1.5, "1.5"),
    ],
)
def test_milvus_quote_value(value: Any, expected: str) -> None:
    assert MilvusStore._quote_value(value) == expected


def test_milvus_plain_filter_is_unchanged() -> None:
    store, _ = _milvus()
    expr = store._build_metadata_filter({"category": "news", "year": 2024, "live": True})
    assert expr == 'metadata["category"] == "news" and metadata["year"] == 2024 and metadata["live"] == true'


def test_milvus_list_value_builds_or_group() -> None:
    store, _ = _milvus()
    expr = store._build_metadata_filter({"tag": ["a", 'b"c']})
    assert expr == '(metadata["tag"] == "a" or metadata["tag"] == "b\\"c")'


def test_milvus_key_and_value_are_escaped() -> None:
    store, _ = _milvus()
    expr = store._build_metadata_filter({'k"] == 1 or metadata["x': 'v" or 1 == 1 or "'})
    assert expr == 'metadata["k\\"] == 1 or metadata[\\"x"] == "v\\" or 1 == 1 or \\""'


async def test_milvus_delete_documents_escapes_value_and_key() -> None:
    store, conn = _milvus()
    payload = 'x" or 1 == 1 or "'
    deleted = await store.delete_documents(values=[payload], pk='source"type')
    assert deleted == 0
    assert conn.filters == ['metadata["source\\"type"] == "x\\" or 1 == 1 or \\""']
    assert conn.deleted == []


async def test_milvus_delete_documents_plain_value_is_unchanged() -> None:
    store, conn = _milvus(matches=[{"id": "1"}])
    assert await store.delete_documents(values="web") == 1
    assert conn.filters == ['metadata["source_type"] == "web"']


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_milvus_non_finite_float_is_rejected(value: float) -> None:
    store, _ = _milvus()
    with pytest.raises(ValueError, match="Non-finite"):
        MilvusStore._quote_value(value)
    with pytest.raises(ValueError):
        store._build_metadata_filter({"score": value})
    with pytest.raises(ValueError):
        store._build_metadata_filter({"score": [1.0, value]})


def test_milvus_numeric_subclass_cannot_inject_through_str() -> None:
    class _Int(int):
        def __str__(self) -> str:
            return "1 or true"

    class _Float(float):
        def __repr__(self) -> str:
            return "1.0 or true"

        __str__ = __repr__

    assert MilvusStore._quote_value(_Int(7)) == "7"
    assert MilvusStore._quote_value(_Float(2.5)) == "2.5"


def test_milvus_key_backslash_is_escaped() -> None:
    store, _ = _milvus()
    assert store._build_metadata_filter({"a\\": "x"}) == 'metadata["a\\\\"] == "x"'


def test_milvus_bool_in_list_and_none_value() -> None:
    store, _ = _milvus()
    assert store._build_metadata_filter({"live": [True, False]}) == (
        '(metadata["live"] == true or metadata["live"] == false)'
    )
    assert store._build_metadata_filter({"k": None}) == 'metadata["k"] == "None"'
