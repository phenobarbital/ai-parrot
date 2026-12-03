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
    # E3b - the grouped table with 3 levels (deferred: nested-grouping).
    "nested_grouped_table_3": {
        "requires": frozenset({"nested-grouping"}),
        "surface": _territory(
            ["region", "state", "city"],
            [{**row, "city": city} for row, city in zip(_TERRITORY_ROWS, ("Austin", "Miami", "Fresno"))],
        ),
    },
}
