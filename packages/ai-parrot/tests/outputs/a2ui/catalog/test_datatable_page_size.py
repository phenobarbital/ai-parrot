"""FEAT-980 TASK-6185: ``DataTable.pageSize`` (10..1000) and ``showCount`` (bool)."""

from __future__ import annotations

import jsonschema
import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot.datatable import DATATABLE_INSTRUCTIONS, DATATABLE_SCHEMA
from parrot.outputs.a2ui.models import Component


def _valid(prop: str, value) -> bool:
    return jsonschema.Draft202012Validator(DATATABLE_SCHEMA["properties"][prop]).is_valid(value)


@pytest.mark.parametrize("value", [10, 300, 1000])
def test_page_size_accepts_range(value):
    assert _valid("pageSize", value)


@pytest.mark.parametrize("value", [9, 1001, "300", 300.5, True])
def test_page_size_rejects(value):
    assert not _valid("pageSize", value)


def test_page_size_has_no_default():
    assert "default" not in DATATABLE_SCHEMA["properties"]["pageSize"]


def test_show_count_boolean_default_false():
    assert _valid("showCount", True)
    assert not _valid("showCount", "yes")
    assert DATATABLE_SCHEMA["properties"]["showCount"]["default"] is False


def test_props_survive_strip():
    comp = Component.model_validate(
        {"id": "t", "component": "DataTable", "columns": [{"name": "a"}], "pageSize": 300, "showCount": True}
    )
    out, warns = strip_unknown_props([comp], origin=ProducerOrigin.LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert warns == []
    assert out[0].model_extra["pageSize"] == 300
    assert out[0].model_extra["showCount"] is True


def test_instructions_teach_d4():
    for phrase in ("`pageSize`", "`showCount`", "never with `totalRows`/`truncated`"):
        assert phrase in DATATABLE_INSTRUCTIONS
    assert DATATABLE_INSTRUCTIONS.endswith("Display-only.")
