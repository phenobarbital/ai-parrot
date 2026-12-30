"""FEAT-1095: the `ledger-share-total` gate — ledger totalLabel and TableColumn.shareOf."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA
from parrot.outputs.a2ui.models import Component

COLUMNS = [
    {"name": "retailer", "type": "string", "title": "Retailer"},
    {"name": "completed", "type": "integer", "title": "Total"},
    {"name": "pct", "type": "number", "title": "% to Total", "shareOf": "completed"},
]


@pytest.fixture
def gate_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """Enable ledger shares alongside the released features."""
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"ledger-share-total"})
    clear_model_cache()


@pytest.fixture
def gate_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the closed gate even after catalog release."""
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {"ledger-share-total"})
    clear_model_cache()


def _strip(columns: list[dict], **props: object) -> tuple[dict, list[dict]]:
    """Repair a table through the public conformance entry point."""
    table = {"id": "table", "component": "DataTable", "columns": columns, **props}
    cleaned, findings = strip_unknown_props([table], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert isinstance(cleaned[0], dict)
    return cleaned[0], findings


def test_ledger_total_label_open(gate_open: None) -> None:
    """A ledger accepts its label and a valid share without a grouped variant."""
    offered = ix.offered_schema("DataTable", DATATABLE_SCHEMA)
    assert offered["$defs"]["TableColumn"]["properties"]["shareOf"]["type"] == "string"
    table = Component.model_validate(
        {"id": "table", "component": "DataTable", "style": "ledger", "columns": COLUMNS, "totalLabel": "Total"}
    )
    assert not validate_components([table], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    cleaned, findings = _strip(COLUMNS, style="ledger", totalLabel="Total")
    assert not findings
    assert cleaned["totalLabel"] == "Total"
    assert cleaned["columns"] == COLUMNS


def test_ledger_total_label_closed(gate_closed: None) -> None:
    """Only the existing grouped and pivot rules apply when the gate is closed."""
    cleaned, findings = _strip(COLUMNS[:2], style="ledger", totalLabel="Total")
    assert "totalLabel" not in cleaned
    assert [finding["prop"] for finding in findings] == ["totalLabel"]
    for variant in ("grouped", "pivot"):
        cleaned, findings = _strip(COLUMNS[:2], variant=variant, totalLabel="Total")
        assert not findings
        assert cleaned["totalLabel"] == "Total"


@pytest.mark.parametrize("base", ["pct", "missing", "retailer", ["completed"]])
def test_share_of_reference(gate_open: None, base: object) -> None:
    """Drop only the invalid share and report the exact column once."""
    columns = [*COLUMNS[:2], {**COLUMNS[2], "shareOf": base}]
    cleaned, findings = _strip(columns, style="ledger")
    assert "shareOf" not in cleaned["columns"][2]
    assert columns[2]["shareOf"] == base
    assert [(finding["path"], finding["action"]) for finding in findings] == [("table/columns.2.shareOf", "dropped")]


def test_share_of_grouped(gate_open: None) -> None:
    """A grouped table can reference a number column declared later."""
    columns = [COLUMNS[2], {**COLUMNS[1], "type": "number"}]
    cleaned, findings = _strip(columns, variant="grouped")
    assert not findings
    assert cleaned["columns"] == columns


def test_share_of_off_ledger_dropped(gate_open: None) -> None:
    """A pivot can keep its total label but cannot use a share column."""
    cleaned, findings = _strip(COLUMNS, variant="pivot", totalLabel="Total")
    assert cleaned["totalLabel"] == "Total"
    assert "shareOf" not in cleaned["columns"][2]
    assert [finding["prop"] for finding in findings] == ["columns.2.shareOf"]


def test_share_of_stripped_closed(gate_closed: None) -> None:
    """The closed gate hides the schema property and repairs incoming shares."""
    offered = ix.offered_schema("DataTable", DATATABLE_SCHEMA)
    assert "shareOf" not in offered["$defs"]["TableColumn"]["properties"]
    assert DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["shareOf"]["type"] == "string"
    cleaned, findings = _strip(COLUMNS, style="ledger")
    assert "shareOf" not in cleaned["columns"][2]
    assert [finding["prop"] for finding in findings] == ["columns.2.shareOf"]
