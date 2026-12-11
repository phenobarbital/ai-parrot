"""PlanePageResolver tests over real SQLite wiki and schema planes built in tmp_path (FEAT-1008)."""

from __future__ import annotations

import ast
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.knowledge.ontology.federated_store import PlaneUnavailableError
from parrot.knowledge.ontology.pages import HydrationResult, PlanePageResolver
from parrot.knowledge.ontology.schema import EntityDef, MergedOntology, PlaneDef, PropertyDef
from parrot.knowledge.wiki.schema.models import SchemaPlaneConfig, SchemaSourceConfig
from parrot.knowledge.wiki.schema.service import SchemaPlaneService
from parrot.knowledge.wiki.schema.table_metadata import Completeness, TableMetadata
from parrot.knowledge.wiki.store import SQLiteWikiStore, WikiPageRecord


class _SchemaToolkit:
    """Return one deterministic table to the real schema sync path."""

    async def describe_table(self, schema: str, table: str) -> TableMetadata:
        """Return metadata for the configured table."""
        return TableMetadata(
            schema=schema,
            tablename=table,
            table_type="BASE TABLE",
            full_name=f"{schema}.{table}",
            comment="Orders placed by customers",
            columns=[{"name": "id", "type": "INTEGER", "nullable": False}],
            primary_keys=["id"],
            completeness=Completeness.FULL,
            source="information_schema",
        )


def _ontology(*, handbook_required: bool = True) -> MergedOntology:
    """Build the ontology used by resolver tests."""
    return MergedOntology(
        name="plane-pages",
        version="1.0",
        entities={
            "Knowledge": EntityDef(
                collection="knowledge",
                properties=[{"page": PropertyDef(type="plane_ref")}],
            ),
            "Other": EntityDef(
                collection="other",
                properties=[{"page": PropertyDef(type="string")}],
            ),
        },
        relations={},
        traversal_patterns={},
        planes={
            "handbook": PlaneDef(
                kind="wiki",
                owner="people",
                required=handbook_required,
                wiki={"store": "handbook"},
            ),
            "runbooks": PlaneDef(
                kind="wiki",
                owner="operations",
                wiki={"store": "runbooks"},
            ),
            "catalog": PlaneDef(kind="schema", owner="data", path="schema"),
        },
        layers=[],
        merge_timestamp=datetime.now(timezone.utc),
    )


@pytest.fixture
async def plane_root(tmp_path: Path) -> Path:
    """Create ordinary wiki, procedure-style wiki, and schema SQLite planes."""
    handbook = SQLiteWikiStore(tmp_path / "handbook" / "wiki.db", wiki_name="handbook")
    await handbook.upsert_pages(
        [
            WikiPageRecord(
                concept_id="page:vacation-policy",
                title="Vacation policy",
                summary="Take time away from work.",
                body="Employees receive 25 days of annual leave.",
            ),
            WikiPageRecord(
                concept_id="page:summary-only",
                title="Summary fallback",
                summary="The summary is the body fallback.",
                body="",
            ),
        ]
    )

    procedures = SQLiteWikiStore(tmp_path / "runbooks" / "wiki.db", wiki_name="procedure")
    await procedures.upsert_pages(
        [
            WikiPageRecord(
                concept_id="sdd:deploy",
                title="Deploy service",
                body="Verify, deploy, and monitor the service.",
            )
        ]
    )

    schema_config = SchemaPlaneConfig(
        sources={
            "warehouse": SchemaSourceConfig(
                alias="warehouse",
                dialect="postgres",
                dsn_env="TEST_SCHEMA_DSN",
                allowed_schemas=["public"],
                tables=["public.orders"],
            )
        }
    )
    schema = SchemaPlaneService.from_dir(tmp_path / "schema", config=schema_config, read_only=False)
    report = await schema.sync("warehouse", dsn_resolver=lambda _: "unused", toolkit=_SchemaToolkit())
    assert report.created == ["table:warehouse/public.orders"]
    return tmp_path


async def test_hydrate_fills_title_body_source(plane_root: Path) -> None:
    """A declared reference fills empty fields without mutating or overwriting input."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)
    rows = [
        {"_id": "knowledge/leave", "page": "handbook::page:vacation-policy"},
        {
            "_id": "knowledge/existing",
            "page": "handbook::page:vacation-policy",
            "title": "Existing title",
            "body": "Existing body",
            "source": "existing-source",
        },
        {"_id": "knowledge/summary", "page": "handbook::page:summary-only", "title": ""},
    ]
    original = [dict(row) for row in rows]

    result = await resolver.hydrate(rows)

    assert isinstance(result, HydrationResult)
    assert result.degraded is False
    assert result.rows[0] == {
        "_id": "knowledge/leave",
        "page": "handbook::page:vacation-policy",
        "title": "Vacation policy",
        "body": "Employees receive 25 days of annual leave.",
        "source": "handbook::page:vacation-policy",
    }
    assert result.rows[1] == rows[1]
    assert result.rows[2]["body"] == "The summary is the body fallback."
    assert rows == original


async def test_hydrate_only_declared_plane_ref_properties(plane_root: Path) -> None:
    """Rows without the declared property type and non-string values remain unchanged."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)
    rows = [
        {"_id": "other/leave", "page": "handbook::page:vacation-policy"},
        {"_id": "knowledge/non-string", "page": {"ref": "handbook::page:vacation-policy"}},
        {"_id": "unrelated/leave", "page": "handbook::page:vacation-policy"},
    ]

    result = await resolver.hydrate(rows)

    assert result == HydrationResult(rows=rows, degraded=False)


async def test_hydrate_from_schema_plane(plane_root: Path) -> None:
    """A canonical schema page is projected through the common stored-page path."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)
    result = await resolver.hydrate([{"_id": "knowledge/orders", "page": "catalog::table:warehouse/public.orders"}])

    row = result.rows[0]
    assert row["title"] == "public.orders"
    assert "## DDL" in row["body"]
    assert "## Columns" in row["body"]
    assert row["source"] == "catalog::table:warehouse/public.orders"


async def test_schema_hydration_reuses_stored_page(plane_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Canonical ids skip lookup; shorthand uses only its page id; ambiguity fails."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)
    service = await resolver._open("catalog")
    original_lookup = service.lookup

    async def forbidden_lookup(ref: str) -> object:
        raise AssertionError(f"canonical id unexpectedly looked up: {ref}")

    monkeypatch.setattr(service, "lookup", forbidden_lookup)
    canonical = await resolver.hydrate(
        [{"_id": "knowledge/canonical", "page": "catalog::table:warehouse/public.orders"}]
    )

    monkeypatch.setattr(service, "lookup", original_lookup)
    shorthand = await resolver.hydrate([{"_id": "knowledge/shorthand", "page": "catalog::warehouse:public.orders"}])
    assert shorthand.rows[0]["title"] == canonical.rows[0]["title"]
    assert shorthand.rows[0]["body"] == canonical.rows[0]["body"]

    async def ambiguous_lookup(ref: str) -> list[str]:
        return ["table:a/public.orders", "table:b/public.orders"]

    monkeypatch.setattr(service, "lookup", ambiguous_lookup)
    with pytest.raises(PlaneUnavailableError, match="ambiguous"):
        await resolver.hydrate([{"_id": "knowledge/ambiguous", "page": "catalog::public.orders"}])


async def test_hydrate_from_procedure_plane(plane_root: Path) -> None:
    """A procedure plane is read through the same wiki-page projection."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)

    result = await resolver.hydrate([{"_id": "knowledge/deploy", "page": "runbooks::sdd:deploy"}])

    assert result.rows[0]["title"] == "Deploy service"
    assert result.rows[0]["body"] == "Verify, deploy, and monitor the service."


@pytest.mark.parametrize(
    "reference",
    [
        "page:vacation-policy",
        "unknown::page:vacation-policy",
        "handbook::page:missing",
    ],
)
async def test_hydrate_unknown_plane_or_missing_page_raises(plane_root: Path, reference: str) -> None:
    """Malformed, unknown, and missing required references fail closed."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)

    with pytest.raises(PlaneUnavailableError):
        await resolver.hydrate([{"_id": "knowledge/bad", "page": reference}])


async def test_hydrate_optional_plane_marks_unavailable(plane_root: Path) -> None:
    """An optional miss marks its row and batch while healthy batches stay non-degraded."""
    resolver = PlanePageResolver(_ontology(handbook_required=False), base_dir=plane_root)

    healthy = await resolver.hydrate([{"_id": "knowledge/healthy", "page": "handbook::page:vacation-policy"}])
    unavailable = await resolver.hydrate(
        [{"_id": "knowledge/missing", "page": "handbook::page:not-built", "title": "Keep me"}]
    )

    assert healthy.degraded is False
    assert unavailable.degraded is True
    assert unavailable.rows == [
        {
            "_id": "knowledge/missing",
            "page": "handbook::page:not-built",
            "title": "Keep me",
            "page_unavailable": True,
        }
    ]


async def test_resolver_closes_each_backing_store_once(plane_root: Path) -> None:
    """Close targets wiki handles and schema backing stores, and is idempotent."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)

    class Closeable:
        """Count asynchronous close calls."""

        def __init__(self) -> None:
            self.calls = 0

        async def close(self) -> None:
            """Record one close."""
            self.calls += 1

    wiki_store = Closeable()
    schema_store = Closeable()
    resolver._handles = {
        "handbook": wiki_store,
        "catalog": SimpleNamespace(store=schema_store),
    }

    await resolver.close()
    await resolver.close()

    assert wiki_store.calls == 1
    assert schema_store.calls == 1
    assert resolver._handles == {}


def test_pages_module_imports_no_wiki_at_import_time() -> None:
    """The resolver module keeps every wiki and concrete-store import inside functions."""
    import parrot.knowledge.ontology.pages as pages_module

    tree = ast.parse(Path(pages_module.__file__).read_text(encoding="utf-8"))
    imported_modules = {
        node.module for node in tree.body if isinstance(node, ast.ImportFrom) and node.module is not None
    }
    imported_modules.update(alias.name for node in tree.body if isinstance(node, ast.Import) for alias in node.names)

    assert not any(module.startswith("parrot.knowledge.wiki") for module in imported_modules)
    assert not {"sqlite_store", "graph_store"} & imported_modules


async def test_concurrent_hydration_opens_each_plane_once(plane_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Concurrent turns share one handle instead of leaking a second one."""
    resolver = PlanePageResolver(_ontology(), base_dir=plane_root)
    opened: list[str] = []
    original = resolver._open_plane

    async def slow_open(name: str):
        """Yield to the other task while the plane is being opened."""
        opened.append(name)
        await asyncio.sleep(0)
        return await original(name)

    monkeypatch.setattr(resolver, "_open_plane", slow_open)
    row = {"_id": "knowledge/a", "page": "handbook::page:vacation-policy"}

    await asyncio.gather(resolver.hydrate([row]), resolver.hydrate([row]))

    assert opened == ["handbook"]
    await resolver.close()
