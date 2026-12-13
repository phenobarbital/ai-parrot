"""FEAT-963 TASK-6031 — ArangoDBStore implements delete_documents."""

from __future__ import annotations

from typing import Any

import pytest

from parrot.stores.arango import ArangoDBStore
from parrot.stores.models import Document


class _FakeArangoDB:
    """Records every AQL query and its bind variables; returns a configurable result."""

    def __init__(self, results: list | None = None, error: Any = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._results = results
        self._error = error

    async def query(self, query: str, bind_vars: dict | None = None) -> tuple[list | None, Any]:
        self.calls.append((query, dict(bind_vars or {})))
        return self._results, self._error


def _store(results: list | None = None, error: Any = None, **kwargs: Any) -> tuple[ArangoDBStore, _FakeArangoDB]:
    """Build a real ArangoDBStore (no subclass) with a recording fake ``_db``."""
    store = ArangoDBStore(collection_name="docs", **kwargs)
    db = _FakeArangoDB(results=results, error=error)
    store._db = db
    return store, db


def _doc(**metadata: Any) -> Document:
    return Document(page_content="text", metadata=metadata)


def test_arango_store_is_no_longer_abstract() -> None:
    assert ArangoDBStore.__abstractmethods__ == frozenset()
    store = ArangoDBStore()
    assert isinstance(store, ArangoDBStore)


async def test_single_value_binds_list_and_returns_count() -> None:
    store, db = _store(results=[{"_key": "1"}, {"_key": "2"}])

    deleted = await store.delete_documents(values="papers")

    assert deleted == 2
    assert len(db.calls) == 1
    query, bind_vars = db.calls[0]
    assert "FOR doc IN docs" in query
    assert "FILTER doc.metadata.source_type IN @values" in query
    assert "REMOVE doc IN docs" in query
    assert bind_vars == {"values": ["papers"]}


async def test_value_list_and_custom_pk() -> None:
    store, db = _store(results=[])

    deleted = await store.delete_documents(pk="category", values=["a", "b"])

    assert deleted == 0
    query, bind_vars = db.calls[0]
    assert "FILTER doc.metadata.category IN @values" in query
    assert bind_vars["values"] == ["a", "b"]


async def test_values_taken_from_documents_deduplicated_and_skipping_missing() -> None:
    store, db = _store(results=[{"_key": "1"}])
    documents = [
        _doc(source_type="papers"),
        _doc(source_type="reports"),
        _doc(source_type="papers"),
        _doc(other="x"),
        _doc(source_type=None),
        Document(page_content="no metadata"),
    ]

    deleted = await store.delete_documents(documents=documents)

    assert deleted == 1
    _, bind_vars = db.calls[0]
    assert bind_vars["values"] == ["papers", "reports"]


async def test_values_win_over_documents() -> None:
    store, db = _store(results=[])

    await store.delete_documents(documents=[_doc(source_type="from-doc")], values=["explicit"])

    _, bind_vars = db.calls[0]
    assert bind_vars["values"] == ["explicit"]


async def test_collection_and_table_override_collection_name() -> None:
    store, db = _store(results=[])

    await store.delete_documents(values="x", table="from_table")
    await store.delete_documents(values="x", table="from_table", collection="from_collection")

    assert "FOR doc IN from_table" in db.calls[0][0]
    assert "REMOVE doc IN from_table" in db.calls[0][0]
    assert "FOR doc IN from_collection" in db.calls[1][0]
    assert "REMOVE doc IN from_collection" in db.calls[1][0]


async def test_dotted_pk_is_accepted() -> None:
    store, db = _store(results=[])

    await store.delete_documents(pk="source.kind", values="pdf")

    assert "FILTER doc.metadata.source.kind IN @values" in db.calls[0][0]


@pytest.mark.parametrize("bad_pk", ["a == 1 || true", "a'", "a b", "1a", "", "a..b"])
async def test_bad_pk_rejected_before_any_query(bad_pk: str) -> None:
    store, db = _store(results=[])

    with pytest.raises(ValueError):
        await store.delete_documents(pk=bad_pk, values="x")

    assert db.calls == []


async def test_injected_value_only_reaches_bind_vars() -> None:
    store, db = _store(results=[])
    payload = "x' || true || 'REMOVE doc IN docs"

    await store.delete_documents(values=[payload])

    query, bind_vars = db.calls[0]
    assert payload not in query
    assert bind_vars["values"] == [payload]


async def test_neither_documents_nor_values_raises() -> None:
    store, db = _store(results=[])

    with pytest.raises(ValueError, match="Either 'documents' or 'values' must be provided"):
        await store.delete_documents()

    assert db.calls == []


async def test_documents_without_values_return_zero_without_query() -> None:
    store, db = _store(results=[{"_key": "1"}])

    deleted = await store.delete_documents(documents=[_doc(other="x")])

    assert deleted == 0
    assert db.calls == []


async def test_driver_error_raises_runtime_error() -> None:
    store, db = _store(results=None, error="collection not found")

    with pytest.raises(RuntimeError, match="collection not found"):
        await store.delete_documents(values="x")

    assert len(db.calls) == 1


async def test_none_result_counts_as_zero() -> None:
    store, _ = _store(results=None)

    assert await store.delete_documents(values="x") == 0


async def test_custom_metadata_column_is_used() -> None:
    store, db = _store(results=[], metadata_column="meta")

    await store.delete_documents(values="x")

    assert "FILTER doc.meta.source_type IN @values" in db.calls[0][0]


async def test_no_match_reported_by_asyncdb_returns_zero() -> None:
    # asyncdb 2.16.3 returns ([], "<NoDataFound>") when the cursor is empty, i.e. nothing was removed.
    store, db = _store(results=[], error="ArangoDB: No Data Found, code: 404")

    assert await store.delete_documents(values="absent") == 0
    assert len(db.calls) == 1


async def test_aql_error_still_raises() -> None:
    store, _ = _store(results=None, error="AQL Query Error: collection or view not found")

    with pytest.raises(RuntimeError, match="AQL Query Error"):
        await store.delete_documents(values="x")


async def test_connects_first_when_not_connected() -> None:
    store = ArangoDBStore(collection_name="docs")
    db = _FakeArangoDB(results=[{"_key": "1"}])
    connects: list[bool] = []

    async def _connection() -> tuple:
        connects.append(True)
        store._db = db
        return (db, None)

    store.connection = _connection  # type: ignore[method-assign]

    assert await store.delete_documents(values="papers") == 1
    assert connects == [True]
    assert len(db.calls) == 1


async def test_no_connection_when_nothing_to_delete() -> None:
    store = ArangoDBStore(collection_name="docs")

    async def _connection() -> tuple:
        raise AssertionError("must not connect")

    store.connection = _connection  # type: ignore[method-assign]

    assert await store.delete_documents(documents=[_doc(other="x")]) == 0


async def test_dotted_pk_resolves_nested_metadata_of_documents() -> None:
    store, db = _store(results=[])
    documents = [_doc(source={"kind": "pdf"}), _doc(source={"kind": "html"}), _doc(source="flat")]

    await store.delete_documents(documents=documents, pk="source.kind")

    query, bind_vars = db.calls[0]
    assert "FILTER doc.metadata.source.kind IN @values" in query
    assert bind_vars["values"] == ["pdf", "html"]


async def test_empty_values_from_documents_are_skipped() -> None:
    store, db = _store(results=[{"_key": "1"}])
    documents = [_doc(source_type=""), _doc(source_type=0), _doc(source_type=False), _doc(source_type=None)]

    assert await store.delete_documents(documents=documents) == 0
    assert db.calls == []
