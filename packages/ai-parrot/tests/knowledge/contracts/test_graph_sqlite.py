"""Exercise contracts publication and all named queries against real SQLite."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from parrot.knowledge.contracts.graph_loader import ContractGraphLoader
from parrot.knowledge.contracts.graph_sqlite import SQLiteContractGraphStore
from parrot.knowledge.ontology.exceptions import TraversalPatternUnavailable
from parrot.knowledge.ontology.parser import OntologyParser
from parrot.knowledge.ontology.schema import TenantContext
from parrot.knowledge.ontology.tenant import TenantOntologyManager

from .test_catalog_contract import InMemoryContractCatalog
from .test_graph_loader import FROZEN_NOW, card

pytestmark = pytest.mark.asyncio


@pytest.fixture
def context() -> TenantContext:
    """Use the production ontology, including its allowlisted patterns."""
    return TenantOntologyManager(ontology_dir=OntologyParser.get_defaults_dir()).resolve("troc", domain="contracts")


@pytest.fixture
async def graph(tmp_path: Path, context: TenantContext) -> SQLiteContractGraphStore:
    """Publish a realistic catalog through the unchanged loader."""
    catalog = InMemoryContractCatalog(now=FROZEN_NOW)
    await catalog.upsert(card())
    store = SQLiteContractGraphStore(tmp_path / "graph.sqlite")
    loader = ContractGraphLoader(catalog=catalog, graph_store=store)
    loader._ctx = context
    report = await loader.publish_all()
    assert report.published, report.errors
    await store.upsert_nodes(context, "employees", [{"employee_id": "emp-1", "name": "Owner"}], "employee_id")
    return store


@pytest.mark.parametrize(
    ("name", "params", "field", "expected"),
    [
        ("contracts_requiring_standard", {"standard_id": "soc2", "statuses": ["active"]}, "contract", "acme-msa"),
        ("expiring_within", {"today": "2026-12-01", "until": "2026-12-31"}, "contract_id", "acme-msa"),
        ("notice_deadlines_within", {"today": "2026-12-01", "until": "2026-12-31"}, "key_date", "2026-12-31"),
        ("contracts_with_party", {"party_id": "party-acme"}, "role", "customer"),
        ("contract_family", {"contract_id": "acme-msa"}, "root", "acme-msa"),
        ("signatories_of", {"contract_id": "acme-msa"}, "person", "acme-msa-person-jane"),
        ("obligations_of_contract", {"contract_id": "acme-msa", "kind": None}, "kind", "compliance"),
        ("contract_in_force", {"contract_id": "acme-msa", "as_of": "2026-06-01"}, "n", 1),
        ("my_contracts", {"user_id": "employees/emp-1"}, "contract", "acme-msa"),
        ("search_contracts", {"query": "SOC 2", "top_k": 5}, "collection", "obligation"),
    ],
)
async def test_named_patterns(
    graph: SQLiteContractGraphStore,
    context: TenantContext,
    name: str,
    params: dict[str, Any],
    field: str,
    expected: Any,
) -> None:
    """Queries preserve the result shapes consumed by ContractRetrieval."""
    if name == "contract_in_force":
        await graph.upsert_nodes(
            context,
            "contract",
            [{"contract_id": "acme-msa", "versions": [{"n": 1, "valid_from": "2026-01-01", "valid_to": None}]}],
            "contract_id",
        )
    rows = await graph.execute_pattern(context, context.ontology.traversal_patterns[name], params)
    assert rows
    actual = rows[0][field]
    assert (actual["_key"] if isinstance(actual, dict) else actual) == expected


async def test_reopen_isolation_soft_delete_and_reactivation(
    graph: SQLiteContractGraphStore, context: TenantContext
) -> None:
    """Tenant boundaries survive reconnects, writes, deletes and full-text search."""
    other = context.model_copy(update={"tenant_id": "other"})
    reopened = SQLiteContractGraphStore(graph.path)
    assert await reopened.get_all_nodes(context, "contract")
    assert not await reopened.get_all_nodes(other, "contract")
    assert not await reopened.get_all_edges(other, "requires")
    pattern = context.ontology.traversal_patterns["search_contracts"]
    assert not await reopened.execute_pattern(other, pattern, {"query": "SOC", "top_k": 5})
    await reopened.soft_delete_nodes(other, "contract", ["acme-msa"])
    assert await reopened.get_all_nodes(context, "contract")
    await reopened.soft_delete_nodes(context, "contract", ["acme-msa"])
    assert not await reopened.get_all_nodes(context, "contract")
    assert not await reopened.execute_pattern(context, pattern, {"query": "agreement", "top_k": 5})
    result = await reopened.upsert_nodes(context, "contract", [{"contract_id": "acme-msa"}], "contract_id")
    assert result.updated == 1
    assert await reopened.execute_pattern(context, pattern, {"query": "agreement", "top_k": 5})


async def test_edge_reconciliation_and_idempotent_publication(
    graph: SQLiteContractGraphStore, context: TenantContext
) -> None:
    """A second publication replaces changed edge properties without duplicates."""
    catalog = InMemoryContractCatalog(now=FROZEN_NOW)
    changed = card()
    changed.parties[1].role = "vendor"
    await catalog.upsert(changed)
    loader = ContractGraphLoader(catalog=catalog, graph_store=graph)
    loader._ctx = context
    first = await loader.publish_all()
    assert first.published, first.errors
    edges = await graph.get_all_edges(context, "party_to")
    assert next(edge for edge in edges if edge["_to"] == "party/party-acme")["role"] == "vendor"
    second = await loader.publish_all()
    assert second.published, second.errors
    assert sum(second.edges_created.values()) == 0
    assert len(await graph.get_all_edges(context, "party_to")) == len(edges)


async def test_queries_fail_closed_and_bind_untrusted_values(
    graph: SQLiteContractGraphStore, context: TenantContext
) -> None:
    """Unrecognized patterns cannot run SQL, and inputs cannot escape their binds."""
    pattern = context.ontology.traversal_patterns["contracts_with_party"]
    assert not await graph.execute_pattern(context, pattern, {"party_id": "' OR 1=1 --"})
    with pytest.raises(TraversalPatternUnavailable):
        await graph.execute_pattern(context, pattern.model_copy(update={"query_template": "DROP TABLE documents"}), {})
    with pytest.raises(ValueError, match="canonical"):
        await graph.execute_pattern(context, pattern, {"party_id": "party-acme"}, {"party": "other"})
    assert await graph.get_all_nodes(context, "contract")


async def test_retract_removes_incident_edges_only_for_its_tenant(
    graph: SQLiteContractGraphStore, context: TenantContext
) -> None:
    """Retraction hides the contract and obligations without damaging another tenant."""
    catalog = InMemoryContractCatalog(now=FROZEN_NOW)
    await catalog.upsert(card())
    other = context.model_copy(update={"tenant_id": "other"})
    edges = await graph.get_all_edges(context, "imposed_by")
    await graph.create_edges(other, "imposed_by", edges)
    loader = ContractGraphLoader(catalog=catalog, graph_store=graph)
    loader._ctx = context
    result = await loader.retract("acme-msa")
    assert result.published, result.errors
    assert not await graph.get_all_nodes(context, "contract")
    assert not await graph.get_all_nodes(context, "obligation")
    assert not await graph.get_all_edges(context, "imposed_by")
    assert await graph.get_all_edges(other, "imposed_by") == edges


async def test_failed_batch_rolls_back(graph: SQLiteContractGraphStore, context: TenantContext) -> None:
    """An invalid record must not leave the preceding record partially published."""
    with pytest.raises(KeyError):
        await graph.upsert_nodes(context, "contract", [{"contract_id": "new"}, {}], "contract_id")
    assert "new" not in {doc["_key"] for doc in await graph.get_all_nodes(context, "contract")}


async def test_recursive_family_and_management_queries(graph: SQLiteContractGraphStore, context: TenantContext) -> None:
    """Traverse multi-hop relations and cycles without returning duplicate family nodes."""
    await graph.upsert_nodes(context, "contract", [{"contract_id": "sow"}, {"contract_id": "amendment"}], "contract_id")
    await graph.create_edges(context, "governed_by", [{"_from": "contract/sow", "_to": "contract/acme-msa"}])
    await graph.create_edges(context, "amends", [{"_from": "contract/amendment", "_to": "contract/sow"}])
    pattern = context.ontology.traversal_patterns["contract_family"]
    rows = await graph.execute_pattern(context, pattern, {"contract_id": "acme-msa"})
    family = rows[0]["family"]
    keys = [hit["contract"]["_key"] for hit in family]
    assert len(keys) == len(set(keys))
    assert {"sow", "amendment"} == set(keys)
    assert next(hit["depth"] for hit in family if hit["contract"]["_key"] == "amendment") == 2
    await graph.create_edges(
        context,
        "reports_to",
        [
            {"_from": "employees/emp-1", "_to": "employees/manager"},
            {"_from": "employees/manager", "_to": "employees/director"},
            {"_from": "employees/director", "_to": "employees/manager"},
        ],
    )
    rows = await graph.execute_pattern(
        context, context.ontology.traversal_patterns["my_contracts"], {"user_id": "employees/director"}
    )
    assert [row["contract"]["_key"] for row in rows] == ["acme-msa"]


async def test_window_and_version_boundaries(graph: SQLiteContractGraphStore, context: TenantContext) -> None:
    """Notice deadlines override expiry and effective version intervals are half-open."""
    await graph.upsert_nodes(
        context,
        "contract",
        [
            {
                "contract_id": "acme-msa",
                "auto_renew": True,
                "notice_deadline": "2026-11-01",
                "versions": [
                    {"n": 1, "valid_from": "2026-01-01", "valid_to": "2026-06-01"},
                    {"n": 2, "valid_from": "2026-06-01", "valid_to": None},
                ],
            }
        ],
        "contract_id",
    )
    patterns = context.ontology.traversal_patterns
    rows = await graph.execute_pattern(
        context, patterns["notice_deadlines_within"], {"today": "2026-11-01", "until": "2026-11-01"}
    )
    assert rows[0]["key_date"] == "2026-11-01"
    assert not await graph.execute_pattern(
        context, patterns["expiring_within"], {"today": "2026-11-01", "until": "2026-11-01"}
    )
    rows = await graph.execute_pattern(
        context, patterns["contract_in_force"], {"contract_id": "acme-msa", "as_of": "2026-06-01"}
    )
    assert [row["n"] for row in rows] == [2]
