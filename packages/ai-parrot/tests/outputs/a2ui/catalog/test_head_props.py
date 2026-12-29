"""FEAT-1095: head props `icon` / `meta` — schemas and gates (conformance checks are added by TASK-6881)."""

from __future__ import annotations

import pytest

from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.catalog.parrot._head import (
    HEAD_ICON_PATTERN,
    HEAD_ICON_SCHEMA,
    HEAD_META_SCHEMA,
    HEAD_PLACEHOLDERS,
    head_props_schema,
)
from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.infocard import INFOCARD_SCHEMA
from parrot.outputs.a2ui.catalog.parrot.kpicard import KPICARD_SCHEMA

SCHEMAS = {"Chart": CHART_SCHEMA, "DataTable": DATATABLE_SCHEMA, "InfoCard": INFOCARD_SCHEMA}
GATES = {"head-icon", "head-meta"}


@pytest.fixture
def gate_closed(monkeypatch: pytest.MonkeyPatch):
    """Close both head-prop gates regardless of production ENABLED_FEATURES state."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - GATES)
    yield
    clear_model_cache()


@pytest.fixture
def gate_open(monkeypatch: pytest.MonkeyPatch):
    """Open both head-prop gates."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | GATES)
    yield
    clear_model_cache()


def test_gate_constants() -> None:
    assert ix.HEAD_ICON == "head-icon" and ix.HEAD_META == "head-meta"
    assert set(ix.HEAD_PROP_COMPONENTS) == {"Chart", "DataTable", "InfoCard", "Section"}


def test_props_declared_on_the_three_schemas() -> None:
    for schema in SCHEMAS.values():
        assert {"icon", "meta"} <= set(schema["properties"])


def test_head_props_schema_returns_independent_deep_copies() -> None:
    first = head_props_schema()
    second = head_props_schema()
    assert first == second
    assert first["icon"] is not HEAD_ICON_SCHEMA
    assert first["meta"] is not HEAD_META_SCHEMA
    assert first["meta"]["properties"] is not second["meta"]["properties"]
    assert HEAD_ICON_SCHEMA["pattern"] == HEAD_ICON_PATTERN == r"^[a-z0-9-]+:[a-z0-9-]+$"
    assert HEAD_META_SCHEMA["properties"]["template"]["maxLength"] == 40
    assert HEAD_PLACEHOLDERS == frozenset({"value", "rows", "shown"})


def test_meta_fn_vocabulary_equals_kpicard() -> None:
    head_fn = HEAD_META_SCHEMA["properties"]["aggregate"]["properties"]["fn"]["enum"]
    kpi_fn = KPICARD_SCHEMA["properties"]["aggregate"]["properties"]["fn"]["enum"]
    assert head_fn == kpi_fn


def test_head_props_gated(gate_closed) -> None:
    for name, schema in SCHEMAS.items():
        offered = ix.offered_schema(name, schema)
        assert "icon" not in offered["properties"]
        assert "meta" not in offered["properties"]
        assert {"icon", "meta"} <= set(schema["properties"])


def test_head_props_gated_independently(gate_closed, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ix, "ENABLED_FEATURES", (ix.ENABLED_FEATURES - GATES) | {ix.HEAD_ICON})
    for name, schema in SCHEMAS.items():
        offered = ix.offered_schema(name, schema)
        assert "icon" in offered["properties"]
        assert "meta" not in offered["properties"]

    monkeypatch.setattr(ix, "ENABLED_FEATURES", (ix.ENABLED_FEATURES - GATES) | {ix.HEAD_META})
    for name, schema in SCHEMAS.items():
        offered = ix.offered_schema(name, schema)
        assert "icon" not in offered["properties"]
        assert "meta" in offered["properties"]


def test_head_props_offered_when_open(gate_open) -> None:
    for name, schema in SCHEMAS.items():
        offered = ix.offered_schema(name, schema)
        assert offered["properties"]["icon"] == HEAD_ICON_SCHEMA
        assert offered["properties"]["meta"] == HEAD_META_SCHEMA


def test_kpicard_icon_untouched(gate_closed) -> None:
    offered = ix.offered_schema("KPICard", KPICARD_SCHEMA)
    assert "icon" in offered["properties"]
    assert offered["properties"]["icon"] == KPICARD_SCHEMA["properties"]["icon"]
