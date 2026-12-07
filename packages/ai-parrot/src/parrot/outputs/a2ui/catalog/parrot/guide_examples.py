"""Canonical A2UI examples: the agent sees them and the tests validate them (FEAT-950 D13).

Each ``surface`` is a full ``{"version": "v1.0", "createSurface": {...}}`` document with a
small ``dataModel``. ``requires`` lists the features that must be enabled for the example
to be offered to the agent; the deferred ones are fixtures that are validated with the flag
on and never printed while it is off.
"""

from __future__ import annotations

from typing import Any, Final

_CATALOG = "https://parrot.dev/catalogs/v1"

_HEADCOUNT = [{"state": "TX", "headcount": 120}, {"state": "CA", "headcount": 95}, {"state": "NY", "headcount": 60}]
_ACCOUNTS = [
    {"account": "Acme", "state": "TX", "headcount": 70},
    {"account": "Birch", "state": "TX", "headcount": 50},
    {"account": "Cobalt", "state": "CA", "headcount": 95},
    {"account": "Dune", "state": "NY", "headcount": 60},
]
_ACCOUNT_COLUMNS = [
    {"name": "account", "type": "string", "title": "Account"},
    {"name": "state", "type": "string", "title": "State"},
    {"name": "headcount", "type": "integer", "title": "Headcount"},
]
_BY_STATE_CLICK = {
    "functionCall": {"call": "setFilter", "args": {"column": "state", "values": [{"path": "/$event/category"}]}}
}


def _doc(components: list[dict[str, Any]], data_model: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": "v1.0",
        "createSurface": {
            "surfaceId": "main",
            "catalogId": _CATALOG,
            "components": components,
            "dataModel": data_model,
        },
    }


_TERRITORY_COLUMNS = [
    {"name": "region", "type": "string", "title": "Region"},
    {"name": "state", "type": "string", "title": "State"},
    {"name": "revenue", "type": "number", "title": "Revenue", "format": "currency"},
    {"name": "attainment", "type": "number", "title": "Attainment", "format": "percent"},
]


def _territory(group_by: list[str], rows: list[dict[str, Any]]) -> dict[str, Any]:
    columns = list(_TERRITORY_COLUMNS)
    if "city" in group_by:
        columns.insert(2, {"name": "city", "type": "string", "title": "City"})
    return _doc(
        [
            {
                "id": "root",
                "component": "DataTable",
                "variant": "grouped",
                "style": "ledger",
                "title": "Revenue by territory",
                "columns": columns,
                "groupBy": group_by,
                "measures": [
                    {"field": "revenue", "aggregate": "sum", "label": "Revenue"},
                    {"field": "attainment", "aggregate": "avg", "label": "Attainment"},
                ],
                "formats": {
                    "attainment": {
                        "kind": "threshold",
                        "thresholds": {"goodAt": 0.9, "warnAt": 0.75, "direction": "higher"},
                    }
                },
                "data": {"path": "/territory"},
            }
        ],
        {"territory": rows},
    )


_TERRITORY_ROWS = [
    {"region": "South", "state": "TX", "revenue": 1200, "attainment": 0.92},
    {"region": "South", "state": "FL", "revenue": 800, "attainment": 0.71},
    {"region": "West", "state": "CA", "revenue": 1500, "attainment": 0.88},
]

_RATIO_ROWS = [
    {"region": "South", "division": "Retail", "revenue": 1000, "ebitda": 100, "margin": 0.10},
    {"region": "South", "division": "Online", "revenue": 200, "ebitda": 80, "margin": 0.40},
    {"region": "West", "division": "Retail", "revenue": 500, "ebitda": 100, "margin": 0.20},
]

_VISITS = [
    {
        "region": "North",
        "fiscal_month": "2026-01",
        "gtw": "Yes",
        "status": "Active",
        "termination_date": "2026-02-14",
        "employee": "A. Rivera",
        "market": "Austin",
        "reason": "Relocation",
    },
    {
        "region": "South",
        "fiscal_month": "2026-02",
        "gtw": "No",
        "status": "Terminated",
        "termination_date": "2026-03-03",
        "employee": "B. Chen",
        "market": "Miami",
        "reason": "Role change",
    },
    {
        "region": "West",
        "fiscal_month": "2026-03",
        "gtw": "Yes",
        "status": "Active",
        "termination_date": "2026-04-21",
        "employee": "C. Okafor",
        "market": "Fresno",
        "reason": "Retirement",
    },
]
# navigator-svelte FEAT-1078 section 2 golden FilterBar, verbatim; revendor vendors it to svelte (never edit alone).
_FILTERBAR_GOLDEN: Final[dict[str, Any]] = {
    "id": "fb",
    "component": "FilterBar",
    "cascade": True,
    "filters": [
        {"control": "select", "column": "region", "label": "Region", "optionsFrom": {"source": "visits"}},
        {
            "control": "select",
            "column": "fiscal_month",
            "label": "Fiscal month",
            "optionsFrom": {"source": "visits"},
            "sort": "chronological",
            "default": ["last"],
            "multiple": False,
        },
        {
            "control": "checkboxes",
            "column": "gtw",
            "label": "GTW",
            "options": [{"label": "Yes", "value": "Yes"}, {"label": "No", "value": "No"}],
        },
        {"control": "toggle", "column": "status", "label": "Active only", "value": "Active"},
        {
            "control": "dateRange",
            "column": "termination_date",
            "label": "Termination date",
            "boundsFrom": {"source": "visits"},
        },
        {
            "control": "search",
            "id": "terms",
            "columns": ["employee", "market", "reason", "termination_date"],
            "label": "Search",
            "targets": ["terms_table"],
            "formats": {"termination_date": {"date": "M/D/YYYY"}},
        },
    ],
}

EXAMPLES: Final[dict[str, dict[str, Any]]] = {
    # E1 - cross-filter chart -> table. This exact document is the shared golden (revendor writes it twice).
    "cross_filter": {
        "requires": frozenset({"cross-filter"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["by_state", "accounts"]},
                {
                    "id": "by_state",
                    "component": "Chart",
                    "type": "horizontalBar",
                    "x": "state",
                    "y": ["headcount"],
                    "endLabels": "value",
                    "rank": True,
                    "data": {"path": "/headcount"},
                    "interactions": {
                        "pointClick": _BY_STATE_CLICK,
                        "blankClick": {"functionCall": {"call": "clear", "args": {"scope": "filters"}}},
                    },
                },
                {
                    "id": "accounts",
                    "component": "DataTable",
                    "style": "ledger",
                    "title": "Accounts",
                    "columns": _ACCOUNT_COLUMNS,
                    "data": {"path": "/accounts"},
                },
            ],
            {"headcount": _HEADCOUNT, "accounts": _ACCOUNTS},
        ),
    },
    # E3 - nested grouped table, 2 levels (region > state); always offered.
    "nested_grouped_table": {
        "requires": frozenset(),
        "surface": _territory(["region", "state"], _TERRITORY_ROWS),
    },
    # E5 - KPI that recomputes from rows under a cross-filter.
    "kpi_aggregate": {
        "requires": frozenset({"cross-filter"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["total", "by_state", "accounts"]},
                {
                    "id": "total",
                    "component": "KPICard",
                    "label": "Headcount",
                    "value": 225,
                    "format": "number",
                    "aggregate": {"source": "accounts", "column": "headcount", "fn": "sum"},
                    "interactions": {
                        "kpiClick": {"functionCall": {"call": "clear", "args": {"scope": "filters"}}}
                    },
                },
                {
                    "id": "by_state",
                    "component": "Chart",
                    "type": "bar",
                    "x": "state",
                    "y": ["headcount"],
                    "data": {"path": "/headcount"},
                    "interactions": {"pointClick": _BY_STATE_CLICK},
                },
                {
                    "id": "accounts",
                    "component": "DataTable",
                    "style": "ledger",
                    "title": "Accounts",
                    "columns": _ACCOUNT_COLUMNS,
                    "data": {"path": "/accounts"},
                },
            ],
            {"headcount": _HEADCOUNT, "accounts": _ACCOUNTS},
        ),
    },
    # E2 - modal chain with Back, 3 levels (deferred: overlays). ov_visitors / ov_trips are detached (D15).
    "modal_chain": {
        "requires": frozenset({"overlays"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["managers"]},
                {
                    "id": "managers",
                    "component": "DataTable",
                    "style": "ledger",
                    "title": "Managers",
                    "columns": [
                        {"name": "manager", "type": "string", "title": "Manager"},
                        {"name": "miles", "type": "number", "title": "Miles"},
                    ],
                    "data": {"path": "/managers"},
                    "interactions": {
                        "rowClick": {
                            "functionCall": {
                                "call": "openOverlay",
                                "args": {
                                    "contentId": "ov_visitors",
                                    "title": {"path": "/$event/row/manager"},
                                    "filters": [{"column": "manager", "values": [{"path": "/$event/row/manager"}]}],
                                },
                            }
                        }
                    },
                },
                {
                    "id": "ov_visitors",
                    "component": "DataTable",
                    "style": "ledger",
                    "title": "Visitors",
                    "columns": [
                        {"name": "visitor", "type": "string", "title": "Visitor"},
                        {"name": "manager", "type": "string", "title": "Manager"},
                        {"name": "miles", "type": "number", "title": "Miles"},
                    ],
                    "data": {"path": "/visitors"},
                    "interactions": {
                        "rowClick": {
                            "functionCall": {
                                "call": "openOverlay",
                                "args": {
                                    "contentId": "ov_trips",
                                    "title": {"path": "/$event/row/visitor"},
                                    "filters": [{"column": "visitor", "values": [{"path": "/$event/row/visitor"}]}],
                                },
                            }
                        }
                    },
                },
                {
                    "id": "ov_trips",
                    "component": "DataTable",
                    "style": "ledger",
                    "title": "Trips",
                    "columns": [
                        {"name": "date", "type": "date", "title": "Date"},
                        {"name": "visitor", "type": "string", "title": "Visitor"},
                        {"name": "miles", "type": "number", "title": "Miles"},
                    ],
                    "data": {"path": "/trips"},
                },
            ],
            {
                "managers": [{"manager": "Ana", "miles": 900}, {"manager": "Raj", "miles": 650}],
                "visitors": [{"visitor": "V1", "manager": "Ana", "miles": 400}, {"visitor": "V2", "manager": "Ana", "miles": 500}],
                "trips": [{"date": "2026-11-02", "visitor": "V1", "miles": 120}, {"date": "2026-11-03", "visitor": "V1", "miles": 280}],
            },
        ),
    },
    # E4 - in-chart drill with breadcrumb (deferred: drill).
    "chart_drill": {
        "requires": frozenset({"drill"}),
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "Chart",
                    "type": "bar",
                    "x": "category",
                    "y": ["spend"],
                    "drill": {"levels": ["category", "month", "item"], "breadcrumb": True},
                    "data": {"path": "/spend"},
                }
            ],
            {"spend": [{"category": "Fuel", "month": "2026-10", "item": "Diesel", "spend": 410}]},
        ),
    },
    # E-tabs - a KPI click opens the detail tab (Pokemon Incident shape; deferred: tabs).
    "tabs_detail": {
        "guide": False,  # FEAT-983: no room under GUIDE_MAX_CHARS (all-features guide is within ~25 chars of it)
        "requires": frozenset({"tabs"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["open", "views"]},
                {
                    "id": "open",
                    "component": "KPICard",
                    "label": "Open incidents",
                    "value": 14,
                    "format": "number",
                    "interactions": {
                        "kpiClick": {"functionCall": {"call": "selectTab", "args": {"tabs": "views", "index": 1}}}
                    },
                },
                {
                    "id": "views",
                    "component": "Tabs",
                    "tabs": [{"title": "Summary", "child": "summary"}, {"title": "Detail", "child": "detail"}],
                },
                {"id": "summary", "component": "Text", "text": "Incidents by severity"},
                {
                    "id": "detail",
                    "component": "DataTable",
                    "title": "Incidents",
                    "columns": [{"name": "incident"}, {"name": "severity"}],
                    "data": {"path": "/incidents"},
                },
            ],
            {"incidents": [{"incident": "INC-1", "severity": "high"}, {"incident": "INC-2", "severity": "low"}]},
        ),
    },
    # E-select - a row click selects a store, shown in the page via /$selection/ (Directory shape; deferred: selection).
    "select_detail": {
        "guide": False,  # FEAT-983: no room under GUIDE_MAX_CHARS (all-features guide is within ~25 chars of it)
        "requires": frozenset({"selection"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["stores", "picked"]},
                {
                    "id": "stores",
                    "component": "DataTable",
                    "title": "Stores",
                    "columns": [{"name": "store"}, {"name": "name"}],
                    "data": {"path": "/stores"},
                    "interactions": {
                        "rowClick": {
                            "functionCall": {
                                "call": "select",
                                "args": {
                                    "scope": "store",
                                    "key": {"path": "/$event/rowKey"},
                                    "context": {"name": {"path": "/$event/row/name"}},
                                },
                            }
                        }
                    },
                },
                {"id": "picked", "component": "Text", "text": {"path": "/$selection/store/name"}},
            ],
            {"stores": [{"store": "S1", "name": "Downtown"}, {"store": "S2", "name": "Airport"}]},
        ),
    },
    # E3b - the grouped table with 3 levels (deferred: nested-grouping).
    "nested_grouped_table_3": {
        "requires": frozenset({"nested-grouping"}),
        "surface": _territory(
            ["region", "state", "city"],
            [{**row, "city": city} for row, city in zip(_TERRITORY_ROWS, ("Austin", "Miami", "Fresno"))],
        ),
    },
    # E5 - FilterBar v2 (FEAT-967): the FilterBar is navigator-svelte FEAT-1078's golden (revendor writes it).
    "filterbar_derived": {
        "requires": frozenset({"filterbar-v2"}),
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["fb", "terms_table"]},
                _FILTERBAR_GOLDEN,
                {
                    "id": "terms_table",
                    "component": "DataTable",
                    "columns": [
                        {"name": "employee"},
                        {"name": "market"},
                        {"name": "reason"},
                        {"name": "termination_date", "type": "date", "dateFormat": "M/D/YYYY"},
                    ],
                    "data": {"path": "/data/visits"},
                },
            ],
            {"data": {"visits": _VISITS}},
        ),
    },
    # FEAT-977 D3 - ratio subtotal (fixture-only; deferred: ratio-subtotals). South: 180/1200 = 0.15, not mean 0.25.
    "ratio_subtotals": {
        "requires": frozenset({"ratio-subtotals"}),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "DataTable",
                    "variant": "grouped",
                    "style": "ledger",
                    "title": "Margin by region",
                    "columns": [
                        {"name": "region", "type": "string", "title": "Region"},
                        {"name": "division", "type": "string", "title": "Division"},
                        {"name": "revenue", "type": "number", "title": "Revenue", "format": "currency"},
                        {"name": "ebitda", "type": "number", "title": "EBITDA", "format": "currency"},
                        {"name": "margin", "type": "number", "title": "Margin", "format": "percent"},
                    ],
                    "groupBy": ["region"],
                    "measures": [
                        {"field": "revenue", "aggregate": "sum", "label": "Revenue"},
                        {"field": "ebitda", "aggregate": "sum", "label": "EBITDA"},
                        {
                            "field": "margin",
                            "aggregate": "ratio",
                            "numerator": "ebitda",
                            "denominator": "revenue",
                            "label": "Margin %",
                        },
                    ],
                    "data": {"path": "/margin"},
                }
            ],
            {"margin": _RATIO_ROWS},
        ),
    },
    # FEAT-977 D4 - compact notation and signed variance (fixture-only; ungated).
    "compact_notation": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["revenue", "variance", "trend"]},
                {
                    "id": "revenue",
                    "component": "KPICard",
                    "label": "Revenue",
                    "value": 5458085,
                    "format": "currency",
                    "notation": "compact",
                },
                {
                    "id": "variance",
                    "component": "KPICard",
                    "label": "Variance",
                    "value": 110619,
                    "format": "currency",
                    "notation": "compact",
                    "signDisplay": "always",
                },
                {
                    "id": "trend",
                    "component": "Chart",
                    "type": "line",
                    "x": "month",
                    "y": ["revenue"],
                    "valueFormat": "currency",
                    "notation": "compact",
                    "data": {"path": "/trend"},
                },
            ],
            {
                "trend": [
                    {"month": "2026-01", "revenue": 1200000},
                    {"month": "2026-02", "revenue": 1500000},
                    {"month": "2026-03", "revenue": 1800000},
                ]
            },
        ),
    },
    # FEAT-977 D5 - boxed point labels, dashed budget line, per-category colour (fixture-only; ungated).
    "chart_styling": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["trend", "by_region"]},
                {
                    "id": "trend",
                    "component": "Chart",
                    "type": "line",
                    "x": "month",
                    "y": ["actual", "budget"],
                    "pointLabels": True,
                    "seriesStyles": {"budget": {"line": "dashed"}},
                    "data": {"path": "/trend"},
                },
                {
                    "id": "by_region",
                    "component": "Chart",
                    "type": "horizontalBar",
                    "x": "region",
                    "y": ["revenue"],
                    "colorBy": "category",
                    "data": {"path": "/regions"},
                },
            ],
            {
                "trend": [
                    {"month": "2026-01", "actual": 100, "budget": 110},
                    {"month": "2026-02", "actual": 130, "budget": 120},
                ],
                "regions": [{"region": "South", "revenue": 2000}, {"region": "West", "revenue": 1500}],
            },
        ),
    },
    # FEAT-977 D6 - full-width section banner followed by a KPI (fixture-only; ungated).
    "section_banner": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["banner", "revenue"]},
                {
                    "id": "banner",
                    "component": "InfoCard",
                    "variant": "banner",
                    "title": "Actuals as of October 2026",
                },
                {"id": "revenue", "component": "KPICard", "label": "Revenue", "value": {"path": "/revenue"}, "format": "currency"},
            ],
            {"revenue": 5458085},
        ),
    },
    # FEAT-977 D7 - bubbles sized by headcount and coloured by region (fixture-only; ungated).
    "map_bubbles": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "Map",
                    "title": "Headcount by state",
                    "layers": [
                        {
                            "layer": "states",
                            "dataShape": "rows",
                            "labelField": "state",
                            "sizeField": "headcount",
                            "colorField": "region",
                            "columns": [
                                {"name": "state", "type": "string", "title": "State"},
                                {"name": "region", "type": "string", "title": "Region"},
                                {"name": "headcount", "type": "integer", "title": "Headcount"},
                            ],
                            "data": {"path": "/states"},
                        }
                    ],
                }
            ],
            {
                "states": [
                    {"state": "TX", "region": "South", "headcount": 420},
                    {"state": "FL", "region": "South", "headcount": 310},
                    {"state": "CA", "region": "West", "headcount": 505},
                ]
            },
        ),
    },
    # FEAT-982 G4 - US state choropleth (fixture-only; deferred: map-regions).
    "map_regions_choropleth": {
        "requires": frozenset({"map-regions"}),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "Map",
                    "title": "Claims by state",
                    "layers": [
                        {
                            "layer": "states",
                            "dataShape": "rows",
                            "regions": "us-states",
                            "regionField": "state",
                            "valueField": "claims",
                            "colorScale": "heat",
                            "columns": [
                                {"name": "state", "type": "string", "title": "State"},
                                {"name": "claims", "type": "integer", "title": "Claims"},
                            ],
                            "data": {"path": "/states"},
                        }
                    ],
                }
            ],
            {"states": [{"state": "TX", "claims": 42}, {"state": "CA", "claims": 37}, {"state": "NY", "claims": 18}]},
        ),
    },
    # FEAT-977 D8 - grouped ledger with a ▲▼ indicator column and a row click that filters a chart
    # (fixture-only; deferred: grouped-interactions).
    "grouped_indicator_click": {
        "requires": frozenset({"cross-filter", "grouped-interactions"}),
        "guide": False,
        "surface": _doc(
            [
                {"id": "root", "component": "Column", "children": ["by_region", "ledger"]},
                {
                    "id": "by_region",
                    "component": "Chart",
                    "type": "bar",
                    "x": "region",
                    "y": ["revenue"],
                    "data": {"path": "/ledger"},
                },
                {
                    "id": "ledger",
                    "component": "DataTable",
                    "variant": "grouped",
                    "style": "ledger",
                    "title": "Variance by region",
                    "columns": [
                        {"name": "region", "type": "string", "title": "Region"},
                        {"name": "type", "type": "string", "title": "Type"},
                        {"name": "revenue", "type": "number", "title": "Revenue", "format": "currency"},
                        {"name": "variance", "type": "number", "title": "Variance", "format": "currency"},
                    ],
                    "groupBy": ["region", "type"],
                    "measures": [{"field": "revenue", "aggregate": "sum", "label": "Revenue"}],
                    "formats": {"variance": {"kind": "indicator", "up": "good", "down": "bad"}},
                    "interactions": {
                        "rowClick": {
                            "functionCall": {
                                "call": "setFilter",
                                "args": {"column": "region", "values": [{"path": "/$event/row/region"}]},
                            }
                        }
                    },
                    "data": {"path": "/ledger"},
                },
            ],
            {
                "ledger": [
                    {"region": "South", "type": "Retail", "revenue": 1200, "variance": 110},
                    {"region": "South", "type": "Online", "revenue": 800, "variance": -40},
                    {"region": "West", "type": "Retail", "revenue": 1500, "variance": 75},
                ]
            },
        ),
    },
    # FEAT-981 - photo gallery (fixture-only; ungated). Absolute urls only (D6).
    "photo_gallery": {
        "requires": frozenset(),
        "guide": False,
        "surface": _doc(
            [
                {
                    "id": "root",
                    "component": "PhotoGallery",
                    "title": "Store photos",
                    "data": {"path": "/photos"},
                    "urlField": "photo_url",
                    "captionField": "store",
                    "groupField": "store",
                    "lazy": "sequential",
                },
            ],
            {
                "photos": [
                    {"store": "Austin #12", "photo_url": "https://example.com/p/1.jpg"},
                    {"store": "Austin #12", "photo_url": "https://example.com/p/2.jpg"},
                    {"store": "Dallas #3", "photo_url": "https://example.com/p/3.jpg"},
                ]
            },
        ),
    },
}
