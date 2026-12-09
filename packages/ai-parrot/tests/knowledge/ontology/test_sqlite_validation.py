"""SQLite AST validation and neutral upsert result regression tests."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

from parrot.knowledge.ontology.exceptions import QueryValidationError
from parrot.knowledge.ontology.sqlite_validation import validate_sqlite_query
from parrot.knowledge.ontology.validators import validate_query


@pytest.mark.asyncio
async def test_allowed_reads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """SELECT/UNION/CTE no recursivo sobre vistas, aliases, binds y funciones permitidas pasan."""
    queries = (
        "SELECT * FROM documents WHERE collection = :collection AND _active = ?",
        'SELECT * FROM "Documents"',
        "SELECT 'DELETE FROM _documents' FROM documents",
        (
            "SELECT d.document FROM documents AS d WHERE lower(json_extract(d.document, '$.name')) = @name "
            "ORDER BY upper(d.collection), length(d.document)"
        ),
        (
            "SELECT count(*), sum(json_extract(document, '$.amount')), avg(json_extract(document, '$.amount')), "
            "min(json_extract(document, '$.amount')), max(json_extract(document, '$.amount')) FROM documents "
            "GROUP BY collection HAVING count(*) > 0"
        ),
        (
            "SELECT coalesce(json_extract(document, '$.name'), cast(:fallback AS TEXT)) FROM documents "
            "UNION ALL SELECT upper(collection) FROM edges"
        ),
        (
            "WITH active AS (SELECT * FROM documents WHERE _active = 1), "
            "linked AS (SELECT e.* FROM edges AS e JOIN active AS a ON a._id = e._from) "
            "SELECT * FROM linked ORDER BY _id LIMIT :limit OFFSET ?"
        ),
        (
            "SELECT * FROM documents WHERE _id IN (SELECT _from FROM edges) "
            "AND NOT (collection IS NULL OR collection LIKE 'private%')"
        ),
    )
    for query in queries:
        assert await validate_sqlite_query(query, max_depth=0) == query


@pytest.mark.asyncio
async def test_reject_nested_escapes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Reject nested writes, private tables, commands, unsafe functions, and multiple statements."""
    recursive_query = "WITH RECURSIVE walk AS (SELECT 1 UNION ALL SELECT 1 FROM walk) SELECT * FROM walk"
    rejected_queries = (
        "INSERT INTO documents VALUES (1)",
        "UPDATE documents SET document = '{}'",
        "DELETE FROM documents",
        "SELECT * FROM documents UNION SELECT * FROM _documents",
        "SELECT * FROM documents WHERE EXISTS (SELECT 1 FROM sqlite_schema)",
        "WITH safe AS (SELECT * FROM documents), bad AS (SELECT * FROM _edges) SELECT * FROM safe",
        "WITH changed AS (DELETE FROM documents RETURNING *) SELECT * FROM changed",
        "WITH bad AS (SELECT load_extension('unsafe')) SELECT * FROM bad",
        recursive_query,
        "WITH walk AS (SELECT * FROM walk) SELECT * FROM walk",
        "SELECT * FROM main.documents",
        'SELECT * FROM "main.documents"',
        "SELECT * FROM pragma_table_info('documents')",
        "SELECT * FROM json_each(document)",
        "PRAGMA table_info(documents)",
        "ATTACH DATABASE 'outside.sqlite' AS outside",
        "DETACH DATABASE outside",
        "SELECT load_extension('unsafe')",
        "SELECT readfile(:path)",
        "SELECT random() FROM documents",
        "SELECT CASE WHEN 1 = 1 THEN 1 ELSE 0 END FROM documents",
        "SELECT 1 + 1 FROM documents",
        "SELECT * FROM documents; SELECT * FROM edges",
        "VALUES (1)",
        "SELECT * FROM secret WHERE EXISTS (WITH secret AS (SELECT * FROM documents) SELECT * FROM secret)",
    )
    for query in rejected_queries:
        with pytest.raises(QueryValidationError):
            await validate_sqlite_query(query)
    with pytest.raises(QueryValidationError):
        await validate_sqlite_query(recursive_query, max_depth=999)


def test_neutral_result_compatibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Preserve UpsertResult defaults and identity without loading graph_store from contracts."""
    contracts_name = "parrot.knowledge.ontology.contracts"
    graph_store_name = "parrot.knowledge.ontology.graph_store"
    package = importlib.import_module("parrot.knowledge.ontology")
    # Restore the package attributes on teardown too: re-importing rebinds them,
    # which would otherwise leave later tests with a second, divergent registry.
    monkeypatch.setattr(package, "contracts", importlib.import_module(contracts_name), raising=False)
    monkeypatch.setattr(package, "graph_store", importlib.import_module(graph_store_name), raising=False)
    monkeypatch.delitem(sys.modules, graph_store_name, raising=False)
    monkeypatch.delitem(sys.modules, contracts_name, raising=False)

    contracts = importlib.import_module(contracts_name)
    assert graph_store_name not in sys.modules
    neutral_result = contracts.UpsertResult()
    assert neutral_result.model_dump() == {"inserted": 0, "updated": 0, "unchanged": 0}

    graph_store = importlib.import_module(graph_store_name)
    assert graph_store.UpsertResult is contracts.UpsertResult


@pytest.mark.asyncio
async def test_registry_and_aql_unchanged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Registro sqlite despacha al validador; registro y validación AQL conservan comportamiento."""
    sqlite_query = "SELECT document FROM documents WHERE collection = :collection"
    aql_query = "FOR document IN documents RETURN document"

    assert await validate_query("sqlite", sqlite_query) == sqlite_query
    assert await validate_query("aql", aql_query) == aql_query
    with pytest.raises(QueryValidationError):
        await validate_query("sqlite", "SELECT load_extension('unsafe')")
