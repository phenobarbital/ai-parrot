"""FEAT-611 M4 — FilterBar filters[].param validation against parrot_data_sources."""

from __future__ import annotations

import pytest

import parrot.outputs.a2ui.catalog.parrot  # noqa: F401 — registers FilterBar/Chart
from parrot.outputs.a2ui.catalog import DEFAULT_CATALOG_ID, ProducerOrigin, validate_envelope
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.models import Component, CreateSurface, Extensions, SurfaceMetadata


def _envelope(linked_source, param: dict, *, locked: list[str] | None = None) -> CreateSurface:
    """Chart bound to /activity/rows + a FilterBar whose single filter carries `param`."""
    source = linked_source.model_dump(mode="json", by_alias=True)
    if locked is not None:
        source["locked"] = locked
    return CreateSurface(
        surfaceId="fb-validation",
        catalogId=DEFAULT_CATALOG_ID,
        components=[
            Component(id="root", component="Column", children=["chart", "fb"]),
            Component(
                id="chart",
                component="Chart",
                type="bar",
                x="day",
                y=["visits"],
                data={"path": "/activity/rows"},
            ),
            Component(
                id="fb",
                component="FilterBar",
                filters=[{"column": "day", "label": "From", "options": [], "param": param}],
            ),
        ],
        dataModel={},
        metadata=SurfaceMetadata(extensions=Extensions({"parrot_data_sources": {"activity": source}})),
    )


def _codes(envelope: CreateSurface) -> list[str]:
    """Validate ``envelope`` expecting failure and return the emitted issue codes."""
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(envelope, origin=ProducerOrigin.TOOL)
    return [issue["code"] for issue in exc_info.value.issues]


def test_validate_filterbar_param_unknown_source(linked_source) -> None:
    """A param naming a missing source key emits only FILTER_PARAM_UNKNOWN_SOURCE."""
    envelope = _envelope(linked_source, {"source": "missing", "name": "firstdate"})
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(envelope, origin=ProducerOrigin.TOOL)
    issues = exc_info.value.issues
    assert [issue["code"] for issue in issues] == ["FILTER_PARAM_UNKNOWN_SOURCE"]
    assert issues[0]["path"] == "fb.filters[0].param"


def test_validate_filterbar_param_undeclared(linked_source) -> None:
    """A param name absent from the source's params emits FILTER_PARAM_UNDECLARED."""
    envelope = _envelope(linked_source, {"source": "activity", "name": "program"})
    assert _codes(envelope) == ["FILTER_PARAM_UNDECLARED"]


def test_validate_filterbar_param_locked(linked_source) -> None:
    """A param name that is locked on the source emits FILTER_PARAM_UNDECLARED."""
    envelope = _envelope(linked_source, {"source": "activity", "name": "firstdate"}, locked=["firstdate"])
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(envelope, origin=ProducerOrigin.TOOL)
    issues = exc_info.value.issues
    assert [issue["code"] for issue in issues] == ["FILTER_PARAM_UNDECLARED"]
    assert "locked" in issues[0]["message"]


def test_validate_filterbar_param_valid(linked_source) -> None:
    """A binding to a declared, unlocked param on a known source passes validation."""
    envelope = _envelope(linked_source, {"source": "activity", "name": "firstdate"})
    validate_envelope(envelope, origin=ProducerOrigin.TOOL)


# --- FEAT-967 TASK-6092: dateRange params ------------------------------------------------------------------
def _range_envelope(linked_source, param, *, locked=None, flt=None):
    envelope = _envelope(linked_source, {"source": "activity", "name": "firstdate"}, locked=locked)
    bar = next(c for c in envelope.components if c.id == "fb")
    bar.model_extra["filters"] = [flt or {"control": "dateRange", "column": "day", "label": "D", "param": param}]
    return envelope


def test_date_range_params(linked_source, filterbar_v2) -> None:
    ok = {"source": "activity", "from": "firstdate", "to": "lastdate"}
    validate_envelope(_range_envelope(linked_source, ok), origin=ProducerOrigin.TOOL)
    assert _codes(_range_envelope(linked_source, {**ok, "source": "missing"})) == ["FILTER_PARAM_UNKNOWN_SOURCE"]
    undeclared_to = _range_envelope(linked_source, {**ok, "to": "zzz"})
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(undeclared_to, origin=ProducerOrigin.TOOL)
    assert [i["code"] for i in exc_info.value.issues] == ["FILTER_PARAM_UNDECLARED"]
    assert "'to'" in exc_info.value.issues[0]["message"]
    # from is checked before to: one issue naming from
    both = _range_envelope(linked_source, {**ok, "from": "aaa", "to": "zzz"})
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(both, origin=ProducerOrigin.TOOL)
    assert len(exc_info.value.issues) == 1 and "'from'" in exc_info.value.issues[0]["message"]
    # locked endpoint
    assert _codes(_range_envelope(linked_source, ok, locked=["lastdate"])) == ["FILTER_PARAM_UNDECLARED"]
    # malformed shapes never crash here and raise no FILTER_PARAM_* (FILTER_SHAPE_INVALID owns them)
    for bad in ({"source": "activity", "from": 1, "to": None}, {"source": "activity", "name": "firstdate"}):
        assert not {c for c in _codes(_range_envelope(linked_source, bad)) if c.startswith("FILTER_PARAM")}


def test_date_range_params_gate_off_and_legacy(linked_source, filterbar_v2_disabled) -> None:
    # gate off: the dateRange branch is not taken, so a {from, to} param (no name) is skipped as malformed
    validate_envelope(
        _range_envelope(linked_source, {"source": "missing", "from": "a", "to": "b"}), origin=ProducerOrigin.TOOL
    )
    # legacy {source, name} behaviour unchanged
    assert _codes(_envelope(linked_source, {"source": "missing", "name": "firstdate"})) == ["FILTER_PARAM_UNKNOWN_SOURCE"]


# --- FEAT-972: host_endpoint sources -----------------------------------------------------------------------
def _host_envelope(param: dict, *, locked=None, editable: bool = True, flt=None) -> CreateSurface:
    """Chart + FilterBar over a host_endpoint source declaring firstdate/lastdate."""
    spec = {"type": "date", "editable": editable, "required": False}
    source = {
        "kind": "host_endpoint",
        "name": "entity:activity",
        "endpoint": "/reports/42/sources/activity/data",
        "params": {"firstdate": dict(spec), "lastdate": dict(spec)},
        "locked": locked or [],
        "target": "/activity/rows",
    }
    return CreateSurface(
        surfaceId="fb-host",
        catalogId=DEFAULT_CATALOG_ID,
        components=[
            Component(id="root", component="Column", children=["chart", "fb"]),
            Component(id="chart", component="Chart", type="bar", x="day", y=["visits"], data={"path": "/activity/rows"}),
            Component(
                id="fb",
                component="FilterBar",
                filters=[flt or {"column": "day", "label": "From", "options": [], "param": param}],
            ),
        ],
        dataModel={},
        metadata=SurfaceMetadata(extensions=Extensions({"parrot_data_sources": {"activity": source}})),
    )


def test_filterbar_param_on_host_source() -> None:
    ok = {"source": "activity", "name": "firstdate"}
    validate_envelope(_host_envelope(ok), origin=ProducerOrigin.TOOL)
    assert _codes(_host_envelope(ok, locked=["firstdate"])) == ["FILTER_PARAM_UNDECLARED"]


def test_filterbar_param_host_not_editable(linked_source, filterbar_v2) -> None:
    single = {"source": "activity", "name": "firstdate"}
    codes_single = _codes(_host_envelope(single, editable=False))
    assert codes_single == ["FILTER_PARAM_UNDECLARED"]
    range_param = {"source": "activity", "from": "firstdate", "to": "lastdate"}
    flt = {"control": "dateRange", "column": "day", "label": "D", "param": range_param}
    validate_envelope(_host_envelope(range_param, flt=flt), origin=ProducerOrigin.TOOL)
    with pytest.raises(CatalogValidationError) as exc_info:
        validate_envelope(_host_envelope(range_param, editable=False, flt=flt), origin=ProducerOrigin.TOOL)
    assert [i["code"] for i in exc_info.value.issues] == ["FILTER_PARAM_UNDECLARED"]
    assert "not editable" in exc_info.value.issues[0]["message"]
    # the same editable=False on a slug source is not enforced (G5)
    from parrot.outputs.a2ui.linked.models import ParamSpec

    relaxed = linked_source.model_copy(
        update={"params": {**linked_source.params, "firstdate": ParamSpec(type="date", editable=False)}}
    )
    validate_envelope(_envelope(relaxed, single), origin=ProducerOrigin.TOOL)
