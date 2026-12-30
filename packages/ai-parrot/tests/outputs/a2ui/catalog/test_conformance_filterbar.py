"""FEAT-967 — FilterBar conformance: soft strip (this task), hard codes (TASK-6091), sources (TASK-6092)."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM
_OPTS = [{"label": "A", "value": "a"}]


def _comp(**kw) -> Component:
    return Component.model_validate(kw)


def _strip(comps):
    return strip_unknown_props(comps, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)


def test_strip_v2_props_while_off(filterbar_v2_disabled):
    comp = _comp(
        id="fb",
        component="FilterBar",
        cascade=True,
        filters=[{"control": "chips", "optionsFrom": {}, "column": "c", "label": "L", "options": _OPTS}],
    )
    out, warns = _strip([comp])
    extra = out[0].model_extra
    assert "cascade" not in extra
    assert set(extra["filters"][0]) == {"column", "label", "options"}
    assert {w["prop"] for w in warns} == {"cascade", "filters.0.control", "filters.0.optionsFrom"}
    assert all(set(w) == {"code", "component", "path", "prop", "action"} for w in warns)
    assert all(w["code"] == "UNKNOWN_PROP" and w["action"] == "dropped" for w in warns)
    assert {w["path"] for w in warns} >= {"fb/filters.0.control", "fb/filters.0.optionsFrom"}
    assert "cascade" in comp.model_extra and "control" in comp.model_extra["filters"][0]  # input untouched
    issues = validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, props_mode="raise")
    assert len(issues) == 3 and all(i["severity"] == "hard" for i in issues)


def test_strip_unknown_item_key_while_on(filterbar_v2):
    comp = _comp(id="fb", component="FilterBar", filters=[{"column": "c", "label": "L", "options": _OPTS, "bogus": 1}])
    issues = validate_components([comp], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert [i["code"] for i in issues] == ["UNKNOWN_PROP"]
    assert issues[0]["severity"] == "soft"
    out, warns = _strip([comp])
    assert "bogus" not in out[0].model_extra["filters"][0]
    assert [w["action"] for w in warns] == ["dropped"]


def test_date_format_gate(filterbar_v2_disabled, monkeypatch):
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions as ix

    def table():
        return _comp(
            id="t",
            component="DataTable",
            columns=[{"name": "a", "dateFormat": "M/D/YYYY", "title": "A"}, {"name": "b", "dateFormat": "Q/YYYY"}],
        )

    out, warns = _strip([table()])
    cols = out[0].model_extra["columns"]
    assert all("dateFormat" not in c for c in cols) and cols[0]["title"] == "A"
    assert [w["code"] for w in warns] == ["UNKNOWN_PROP", "UNKNOWN_PROP"]

    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {"filterbar-v2"})
    out, warns = _strip([table()])
    cols = out[0].model_extra["columns"]
    assert cols[0]["dateFormat"] == "M/D/YYYY" and "dateFormat" not in cols[1]
    assert [(w["code"], w["prop"]) for w in warns] == [("INVALID_PROP_VALUE", "columns.1.dateFormat")]
    clear_model_cache()


# --- TASK-6091: hard codes ----------------------------------------------------------------------------------
def _codes(components, **kw):
    issues = validate_components(components, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID, **kw)
    return [i["code"] for i in issues if i["severity"] == "hard"]


def _bar(filters, **props):
    return _comp(id="fb", component="FilterBar", filters=filters, **props)


_SEL = {"control": "select", "column": "status", "label": "S", "options": _OPTS}
_CASES = {
    "FILTER_CONTROL_UNKNOWN": [_bar([{"control": "slider", "column": "c", "label": "L"}])],
    "FILTER_SHAPE_INVALID": [_bar([{**_SEL, "optionsFrom": {}}])],
    "FILTER_KEY_DUPLICATE": [
        _bar([{"control": "toggle", "column": "status", "label": "T", "value": "y"}, _SEL]),
    ],
    "FILTERBAR_DATE_RANGE_DUPLICATE": [
        _bar(
            [
                {"control": "dateRange", "column": "d1", "label": "A"},
                {"control": "dateRange", "column": "d2", "label": "B"},
            ]
        )
    ],
    "FILTER_TARGET_UNKNOWN": [_bar([_SEL], targets=["nope"])],
}


def test_hard_codes(filterbar_v2):
    for code, comps in _CASES.items():
        assert code in _codes(comps), code
    search = {"control": "search", "id": "q", "label": "Q", "columns": ["a"]}
    assert "FILTER_KEY_DUPLICATE" in _codes([_bar([search, {**search, "label": "Q2"}])])
    # a search id and a column never collide with each other
    assert "FILTER_KEY_DUPLICATE" not in _codes([_bar([search, {**_SEL, "column": "q"}])])
    # search-item targets: unknown id and wrong type
    assert "FILTER_TARGET_UNKNOWN" in _codes([_bar([{**search, "targets": ["nope"]}])])
    text = _comp(id="txt", component="Text", text="hi")
    assert "FILTER_TARGET_UNKNOWN" in _codes([text, _bar([_SEL], targets=["txt"])])
    table = _comp(id="tbl", component="DataTable", columns=[{"name": "status"}])
    assert "FILTER_TARGET_UNKNOWN" not in _codes([table, _bar([_SEL], targets=["tbl"])])
    gallery = _comp(id="gal", component="PhotoGallery", data={"path": "/p"}, urlField="u")
    assert "FILTER_TARGET_UNKNOWN" not in _codes([gallery, _bar([_SEL], targets=["gal"])])
    # unknown item keys are soft, never FILTER_SHAPE_INVALID (AC9)
    assert "FILTER_SHAPE_INVALID" not in _codes([_bar([{**_SEL, "bogus": 1}])])


def test_partial_update_dangling_target(filterbar_v2):
    bar = _bar([_SEL], targets=["nope"])
    assert "FILTER_TARGET_UNKNOWN" not in _codes([bar], is_update=True)
    assert "FILTER_TARGET_UNKNOWN" in _codes([bar], is_update=True, existing_components={})
    # an unchanged opted-in bar is re-checked only for the cross-component target code
    table = _comp(id="tbl", component="DataTable", columns=[{"name": "status"}])
    broken = _bar([{**_SEL, "optionsFrom": {}}], targets=["tbl"])
    assert _codes([table], is_update=True, existing_components={"fb": broken, "tbl": table}) == []
    gone = _bar([{**_SEL, "optionsFrom": {}}], targets=["gone"])
    assert _codes([table], is_update=True, existing_components={"fb": gone, "tbl": table}) == ["FILTER_TARGET_UNKNOWN"]


def test_legacy_bar_untouched(filterbar_v2):
    legacy = {"column": "c", "label": "L", "options": _OPTS}
    assert _codes([_bar([legacy, {**legacy, "label": "L2"}])]) == []
    assert _codes([_bar([legacy, {**legacy, "label": "L2"}], summary=False)]) == []


def test_hard_codes_off(filterbar_v2_disabled):
    for code, comps in _CASES.items():
        assert not [c for c in _codes(comps) if c.startswith("FILTER")], code


# --- TASK-6092: source checks -------------------------------------------------------------------------------
import pytest  # noqa: E402

from parrot.outputs.a2ui.catalog import validate_envelope  # noqa: E402
from parrot.outputs.a2ui.catalog.base import CatalogValidationError  # noqa: E402
from parrot.outputs.a2ui.catalog import _normalise_filter_source, _resolve_filter_source  # noqa: E402
from parrot.outputs.a2ui.models import CreateSurface, Extensions, SurfaceMetadata  # noqa: E402

_ROWS = [
    {"region": "NA", "fiscal_month": "2026-01", "gtw": 1, "status": "open", "termination_date": "2026-02-01"},
    {"region": "EU", "fiscal_month": "2026-02", "gtw": 2, "status": "closed", "termination_date": "2026-03-01"},
]
_LANE = {
    "kind": "query_slug",
    "slug": "s",
    "conditions": {},
    "request": {"placeholders": {}},
    "params": {"firstdate": {"type": "date", "accepts_keywords": True}},
    "target": "/k/rows",
}
_FB_CODES = {"FILTER_SOURCE_AMBIGUOUS", "FILTER_COLUMN_ABSENT", "FILTER_DATE_RANGE_SOURCE"}


def _envelope(filters, data_model, *, lanes=None, extra=None, bar=None):
    comps = [
        _comp(id="root", component="Column", children=["fb"] + [c["id"] for c in (extra or [])]),
        _comp(id="fb", component="FilterBar", filters=filters, **(bar or {})),
        *[_comp(**c) for c in (extra or [])],
    ]
    meta = SurfaceMetadata(extensions=Extensions({"parrot_data_sources": lanes})) if lanes else None
    return CreateSurface(surfaceId="s", catalogId=DEFAULT_CATALOG_ID, components=comps, dataModel=data_model, metadata=meta)


def _found(envelope) -> list[str]:
    try:
        validate_envelope(envelope, origin=ProducerOrigin.TOOL)
    except CatalogValidationError as exc:
        return [i["code"] for i in exc.issues if i["code"] in _FB_CODES]
    return []


def _from(source=None, column="region", control="chips", **kw):
    ref = {"column": column}
    if source is not None:
        ref["source"] = source
    return {"control": control, "column": column, "label": "L", "optionsFrom": ref, **kw}


_DATA = {"data": {"visits": _ROWS}}


def _rows():
    return [dict(r) for r in _ROWS]

_CHART = {"id": "chart", "component": "Chart", "type": "bar", "x": "a", "y": ["b"], "data": {"path": "/data/chart"}}

# (id, filters, dataModel, lanes, extra components, expected key, expected kind, expected codes)
PARITY = [
    ("P1", [_from("/data/visits")], _DATA, None, None, "visits", "baked", []),
    ("P2", [_from("/data/visits")], {**_DATA, "dataMeta": {"visits": {"complete": True}}}, None, None, "visits", "baked", []),
    ("P3", [_from("visits")], _DATA, None, None, "visits", "baked", []),
    ("P4", [_from("/k/rows")], {"k": {"rows": _ROWS}}, None, None, "k", "inline", []),
    ("P5", [_from("k")], {"k": {"rows": _ROWS}}, None, None, "k", "inline", []),
    ("P6", [_from("k")], {"k": {"rows": _ROWS}}, {"k": _LANE}, None, "k", "lane", []),
    ("P7", [_from()], _DATA, None, None, "visits", "inferred", []),
    ("P8", [_from()], {"data": {"a": _rows(), "b": _rows()}}, None, None, None, None, ["FILTER_SOURCE_AMBIGUOUS"]),
    ("P9", [_from()], {"data": {"a": _rows(), "chart": _rows()}}, None, [_CHART], "a", "inferred", []),
    ("P10", [_from("/data/visits", column="ghost")], _DATA, None, None, "visits", "baked", ["FILTER_COLUMN_ABSENT"]),
    ("P11", [_from("/data/nope"), _from("/nope/x", column="status")], _DATA, None, None, None, None, []),
]


@pytest.mark.parametrize("case", PARITY, ids=[c[0] for c in PARITY])
def test_source_resolution_parity(filterbar_v2, case):
    """Check FEAT-967 Q2 source resolution against the expected renderer behavior.

    The cases above cover normalization, precedence and inference. Parity is
    provisional until TASK-6098 compares them against the merged FEAT-1078
    renderer (R2). The spec allows P11's unresolved source to degrade without
    an error, so the case expects no FILTER_* finding.
    """
    _, filters, data_model, lanes, extra, key, kind, codes = case
    envelope = _envelope(filters, data_model, lanes=lanes, extra=extra)
    assert _found(envelope) == codes
    ref = filters[0]["optionsFrom"]
    if ref.get("source") is not None and key is not None:
        norm = _normalise_filter_source(ref["source"])
        assert norm == key
        resolved = _resolve_filter_source(norm, lanes or {}, data_model)
        assert resolved is not None and resolved[0] == kind


def test_source_resolution_parity_p11_unresolvable():
    assert _normalise_filter_source("/data/nope") == "nope"
    assert _normalise_filter_source("/nope/x") is None
    assert _normalise_filter_source("/a/b/c") is None
    assert _resolve_filter_source("nope", {}, _DATA) is None


def test_source_resolution_parity_p12(filterbar_v2):
    """P12 (recorded divergence): ai-parrot has no widget-owned kind; derived and python-transform lanes are
    the sources "not offered" for date ranges."""
    lanes_derived = {
        "w": {"kind": "derived", "from": "k", "transform": {"ops": [{"op": "limit", "n": 1}]}, "target": "/w/rows"},
        "k": _LANE,
    }
    lanes_python = {"w": {**_LANE, "target": "/w/rows", "transform": {"python": {"transformer": "t"}}}}
    dr = {"control": "dateRange", "column": "termination_date", "label": "D", "boundsFrom": {"source": "w"}}
    sel = _from("w", column="region")
    model = {"k": {"rows": _ROWS}, "w": {"rows": _ROWS}}
    for lanes in (lanes_derived, lanes_python):
        assert _found(_envelope([dr], model, lanes=lanes)) == ["FILTER_DATE_RANGE_SOURCE"], lanes
        assert "FILTER_COLUMN_ABSENT" not in _found(_envelope([sel], model, lanes=lanes))


def test_source_checks(filterbar_v2):
    # ABSENT: named non-empty inline rows lacking the column
    assert _found(_envelope([_from("/data/visits", column="ghost")], _DATA)) == ["FILTER_COLUMN_ABSENT"]
    # boundsFrom.column wins over the filter column
    dr = {"control": "dateRange", "column": "ghost", "label": "D", "boundsFrom": {"source": "visits", "column": "termination_date"}}
    assert _found(_envelope([dr], _DATA)) == []
    # empty rows prove nothing
    assert _found(_envelope([_from("/data/visits", column="ghost")], {"data": {"visits": []}})) == []
    # AMBIGUOUS: two proven row sets (nested pointers and top-level forms)
    assert _found(_envelope([_from()], {"data": {"a": _rows()}, "k": {"rows": _rows()}})) == ["FILTER_SOURCE_AMBIGUOUS"]
    # chart-only pointer is excluded; a pointer also bound by another component counts
    assert _found(_envelope([_from()], {"data": {"a": _rows(), "chart": _rows()}}, extra=[_CHART])) == []
    table = {"id": "tbl", "component": "DataTable", "columns": [{"name": "region"}], "data": {"path": "/data/chart"}}
    assert _found(_envelope([_from()], {"data": {"a": _rows(), "chart": _rows()}}, extra=[_CHART, table])) == [
        "FILTER_SOURCE_AMBIGUOUS"
    ]
    # legacy (not opted-in) bars are never checked
    legacy = {"column": "region", "label": "L", "options": []}
    assert _found(_envelope([legacy], _DATA)) == []


def test_inference_requires_evidence(filterbar_v2):
    # zero matches
    assert _found(_envelope([_from(column="nothing")], {"data": {"a": _rows(), "b": _rows()}})) == []
    # empty rows give no evidence
    assert _found(_envelope([_from()], {"data": {"a": _rows(), "b": []}})) == []
    # two unknown lanes are possible sources, not proven matches
    lanes = {"k": _LANE, "j": {**_LANE, "target": "/j/rows"}}
    assert _found(_envelope([_from()], {"k": {"rows": []}, "j": {"rows": []}}, lanes=lanes)) == []
    # one inline match plus unknown lanes
    assert _found(_envelope([_from()], {"data": {"a": _rows()}, "k": {"rows": []}}, lanes={"k": _LANE})) == []
    # aliases: the same list reached through two pointers counts once
    assert _found(_envelope([_from()], {"data": {"a": _ROWS}, "alias": {"rows": _ROWS}})) == []
    # lane key beats inline rows of the same key (P6 precedence): lane → never ABSENT
    assert _found(_envelope([_from("k", column="ghost")], {"k": {"rows": _ROWS}}, lanes={"k": _LANE})) == []


def test_source_checks_off(filterbar_v2_disabled):
    assert _found(_envelope([_from("/data/visits", column="ghost")], _DATA)) == []
