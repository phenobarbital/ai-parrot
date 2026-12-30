"""Interaction vocabulary for the Parrot A2UI catalog (FEAT-950, Module 1).

Single owner of the phase gate (``ENABLED_FEATURES``, starts closed), the
event/reaction matrix and the seven reaction :class:`FunctionDefinition`s.
Everything here is evaluated lazily: the gate is read from the module global at
call time, never snapshotted (spec D16).
"""

from __future__ import annotations

import copy
import re
from typing import Any, Final

from parrot.outputs.a2ui.catalog import register_function
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, FunctionDefinition

DEFINED_REACTIONS: Final[tuple[str, ...]] = (
    "setFilter",
    "select",
    "openOverlay",
    "drillInto",
    "selectTab",
    "back",
    "clear",
)

FEATURE_REACTIONS: Final[dict[str, frozenset[str]]] = {
    "cross-filter": frozenset({"setFilter", "clear"}),
    "selection": frozenset({"select"}),
    "tabs": frozenset({"selectTab"}),
    "overlays": frozenset({"openOverlay", "back"}),
    "drill": frozenset({"drillInto", "back"}),
}

# Phase gate (R3-4). FEAT-977 TASK-6150 opened "nested-grouping"; FEAT-967 TASK-6098 opened "filterbar-v2";
# FEAT-950 TASK-5979 ADDS "cross-filter" (never replaces the set). "overlays" opened after navigator-svelte FEAT-1083 (#2484)
# shipped the overlay chain (openOverlay/back, DataTable cellClick, Map featureClick/blankClick).
# parrot-catalog 1.8.0 opens ratio-subtotals, grouped-interactions, micro-charts (FEAT-984 TASK-6167/6168/6169),
# map-regions (FEAT-982 TASK-6175) and drill, tabs, selection (FEAT-983 TASK-6181/6182/6183) in ONE export; the
# first-shot measurement prerequisite was waived on 2026-12-06.
# parrot-catalog 1.9.0 opens map-parity, report-parity and dashboard-parity (FEAT-985 TASK-6201, carried out by
# FEAT-1091 TASK-6853) plus thermometer-targets and category-tiles (FEAT-1091) in ONE export, after navigator-svelte
# FEAT-1099, FEAT-1098 and FEAT-1171 rendered all five.
ENABLED_FEATURES: frozenset[str] = frozenset(
    {
        "cross-filter",
        "filterbar-v2",
        "nested-grouping",
        "overlays",
        "ratio-subtotals",
        "grouped-interactions",
        "micro-charts",
        "map-regions",
        "drill",
        "tabs",
        "selection",
        "map-parity",
        "report-parity",
        "dashboard-parity",
        "thermometer-targets",
        "category-tiles",
        # parrot-catalog 1.10.0 opens the five FEAT-1095 gates after navigator-svelte renders them.
        "section-cards",
        "head-icon",
        "head-meta",
        "ledger-share-total",
        "split-click",
    }
)

MAX_OVERLAY_DEPTH: Final[int] = 4
MAX_ACTIONS_PER_EVENT: Final[int] = 3


def shipped_reactions() -> frozenset[str]:
    """Reactions of the enabled features, read from ``ENABLED_FEATURES`` at call time."""
    out: set[str] = set()
    for feature in ENABLED_FEATURES:
        out |= FEATURE_REACTIONS.get(feature, frozenset())
    return frozenset(out)


def max_group_levels() -> int:
    """Return 4 when ``nested-grouping`` is enabled, else 2."""
    return 4 if "nested-grouping" in ENABLED_FEATURES else 2


#: FEAT-967: the FilterBar v2 descriptor and the column date recipe (closed until the gate task opens it).
FILTERBAR_V2: Final[str] = "filterbar-v2"
#: FEAT-977 D3: ratio measures (closed until navigator-svelte computes Σn/Σd).
RATIO_SUBTOTALS: Final[str] = "ratio-subtotals"
#: FEAT-977 D8: ``indicator`` format and grouped ``rowClick`` (closed until navigator-svelte draws/emits them).
GROUPED_INTERACTIONS: Final[str] = "grouped-interactions"
#: FEAT-982: Map region choropleth props (closed until navigator-svelte FEAT-1091 renders them).
MAP_REGIONS: Final[str] = "map-regions"
#: FEAT-982: the MapLayer props the ``map-regions`` gate hides.
MAP_REGION_PROPS: Final[tuple[str, ...]] = ("regions", "regionField", "valueField", "colorScale")
#: FEAT-984 D3: Chart variants minibars/dots/thermometer and pivot sort/mutedRows (closed until navigator-svelte FEAT-1093).
MICRO_CHARTS: Final[str] = "micro-charts"
#: FEAT-984: the Chart variants offered only while ``micro-charts`` is open.
MICRO_CHART_VARIANTS: Final[tuple[str, ...]] = ("minibars", "dots", "thermometer")
#: FEAT-1091: thermometer targets (closed until navigator-svelte FEAT-1171 renders them).
THERMOMETER_TARGETS: Final[str] = "thermometer-targets"
#: FEAT-1091: Chart props offered only while ``thermometer-targets`` is open.
THERMOMETER_TARGET_PROPS: Final[tuple[str, ...]] = ("targetField", "categoryHeader", "targetStrip")
#: FEAT-1091: category tiles (closed until navigator-svelte FEAT-1171 renders them).
CATEGORY_TILES: Final[str] = "category-tiles"
#: FEAT-1091: Chart props offered only while ``category-tiles`` is open.
CATEGORY_TILE_PROPS: Final[tuple[str, ...]] = ("iconMap", "defaultIcon", "totalTile")
#: FEAT-1091: the Chart variants offered only while ``category-tiles`` is open.
CATEGORY_TILE_VARIANTS: Final[tuple[str, ...]] = ("tiles",)
#: FEAT-1095: head icon chip / data-driven head note on titled components (closed until navigator-svelte renders them).
HEAD_ICON: Final[str] = "head-icon"
HEAD_META: Final[str] = "head-meta"
#: components that carry the head props.
HEAD_PROP_COMPONENTS: Final[tuple[str, ...]] = ("Chart", "DataTable", "InfoCard", "Section")
#: FEAT-984 D2: pivot props offered only while ``micro-charts`` is open.
MICRO_PIVOT_PROPS: Final[tuple[str, ...]] = ("sort", "mutedRows")
#: FEAT-985 D11: Map styling, layer control, filterable regions (closed until navigator-svelte FEAT-1099 renders them;
#: requires ``map-regions``).
MAP_PARITY: Final[str] = "map-parity"
#: FEAT-985 D1-D4, D6: the MapLayer props ``map-parity`` hides.
MAP_PARITY_LAYER_PROPS: Final[tuple[str, ...]] = (
    "label",
    "categoryOrder",
    "neutralValues",
    "intensityField",
    "markerShape",
    "toggle",
    "visible",
    "aggregate",
)
#: FEAT-985 D5: the Map props ``map-parity`` hides.
MAP_PARITY_MAP_PROPS: Final[tuple[str, ...]] = ("legendPlacement", "baseLayerAttribution", "framing")
#: FEAT-985 D8/D9: DataTable/Chart parity props (closed until navigator-svelte FEAT-1099 renders them).
REPORT_PARITY: Final[str] = "report-parity"
#: Root ``$defs`` the MapLayer ``aggregate`` model adds; stripped with it so the closed artifact keeps no orphan def.
_MAP_PARITY_DEFS: Final[tuple[str, ...]] = ("MapAggregateHue", "MapAggregateMeasure", "MapLayerAggregate")
_REPORT_PARITY_CHART_PROPS: Final[tuple[str, ...]] = ("categoryOrder", "neutralValues", "legendPosition", "seriesDomain")
_REPORT_PARITY_TABLE_PROPS: Final[tuple[str, ...]] = ("groupSort", "totalRow", "totalLabel")
#: FEAT-985 rev 0.4 (P6): dashboard parity (closed until navigator-svelte FEAT-1098 renders it; requires both gates above).
DASHBOARD_PARITY: Final[str] = "dashboard-parity"
#: FEAT-985 D18: the top-level props ``dashboard-parity`` hides per component (nested ones are stripped explicitly).
DASHBOARD_PARITY_PROPS: Final[dict[str, tuple[str, ...]]] = {
    "KPICard": ("sparkline",),
    "Chart": ("tone", "legendValues"),
    "DataTable": ("totalColumn", "compare"),  # + pivot.measures/delta, pivot totals, "compare" enum value (TASK-6196)
    "Map": (),  # "us-insets" enum value; MapLayer: tone, splitFields, splitDomain (TASK-6197)
}
#: FEAT-985 D18: the openOverlay args ``dashboard-parity`` hides.
_DASHBOARD_OVERLAY_ARGS: Final[tuple[str, ...]] = ("subtitle", "size")
#: FEAT-985 D15: the MapLayer props ``dashboard-parity`` hides.
_DASHBOARD_LAYER_PROPS: Final[tuple[str, ...]] = ("tone", "splitFields", "splitDomain")
#: FEAT-985 D16/M10: components hidden as a whole (export, guide, validation) while their gate is closed.
SECTION_CARDS: Final[str] = "section-cards"
LEDGER_SHARE_TOTAL: Final[str] = "ledger-share-total"
SPLIT_CLICK: Final[str] = "split-click"
GATED_COMPONENTS: Final[dict[str, str]] = {"Narrative": DASHBOARD_PARITY, "Section": SECTION_CARDS}


def component_offered(name: str) -> bool:
    """True unless ``name`` is a gated parrot component whose gate is closed (read at call time, D16)."""
    feature = GATED_COMPONENTS.get(name)
    return feature is None or _gate_open(feature)


#: Gates that are open only when the gates they name are open too (FEAT-985 D11, D18).
_GATE_REQUIRES: Final[dict[str, tuple[str, ...]]] = {
    MAP_PARITY: (MAP_REGIONS,),
    DASHBOARD_PARITY: (MAP_PARITY, REPORT_PARITY),
    THERMOMETER_TARGETS: (MICRO_CHARTS,),  # the thermometer variant itself is behind micro-charts
}


def _gate_open(feature: str) -> bool:
    """``feature`` is enabled and so is every gate it requires, transitively (read at call time, D16)."""
    if feature not in ENABLED_FEATURES:
        return False
    return all(_gate_open(required) for required in _GATE_REQUIRES.get(feature, ()))


def _single_enum_to_const(prop: Any) -> None:
    """Turn every ``anyOf`` branch whose ``enum`` holds ONE value back into Pydantic's ``const`` form, in place."""
    if not isinstance(prop, dict):
        return
    for branch in prop.get("anyOf") or []:
        if isinstance(branch, dict) and isinstance(branch.get("enum"), list) and len(branch["enum"]) == 1:
            branch["const"] = branch.pop("enum")[0]

#: FEAT-1078 date tokens (YYYY, YY, M, MM, D, DD, MMM) joined by 1-3 non-alphanumeric separators.
DATE_RECIPE_PATTERN: Final[str] = r"^(YYYY|YY|MMM|MM|M|DD|D)([^A-Za-z0-9]{1,3}(YYYY|YY|MMM|MM|M|DD|D))*$"

DATE_RECIPE_SCHEMA: Final[dict[str, Any]] = {
    "type": "string",
    "pattern": DATE_RECIPE_PATTERN,
    "description": "Date display/search recipe built from YYYY, YY, M, MM, D, DD, MMM, e.g. M/D/YYYY.",
}

FORMAT_RECIPE_SCHEMA: Final[dict[str, Any]] = {
    "oneOf": [
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["date"],
            "properties": {"date": DATE_RECIPE_SCHEMA},
        },
        {
            "type": "object",
            "additionalProperties": False,
            "required": ["display"],
            "properties": {
                "display": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "type": {"type": "string"},
                        "format": {"type": "string"},
                        "ratioInUnitRange": {"type": "boolean"},
                    },
                }
            },
        },
    ]
}


TONE_THRESHOLDS_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "goodAt": {"type": "number"},
        "warnAt": {"type": "number"},
        "direction": {"enum": ["higher", "lower"]},
    },
    "required": ["goodAt", "warnAt", "direction"],
}

# D21 length caps (schema maxLength; enforced as soft findings by the validator).
LENGTH_CAPS: Final[dict[str, int]] = {
    "KPICard.sub": 80,
    "KPICard.tag": 24,
    "InfoCard.eyebrow": 48,
    "InfoCard.asOfLabel": 32,
    "Chart.centerText.caption": 32,
    "Chart.centerText.value": 16,
}

POINT_CLICK_CHART_TYPES: Final[frozenset[str]] = frozenset(
    {"bar", "horizontalBar", "line", "area", "pie", "donut", "scatter"}
)

_ALL_VALUE_REACTIONS: Final[frozenset[str]] = frozenset({"setFilter", "clear", "select", "openOverlay", "selectTab"})

# {component: {event: reactions defined for that event}}
EVENT_REACTIONS: Final[dict[str, dict[str, frozenset[str]]]] = {
    "Chart": {
        "pointClick": frozenset({"setFilter", "clear", "select", "openOverlay", "drillInto", "selectTab"}),
        "blankClick": frozenset({"clear", "back"}),
    },
    "DataTable": {
        "rowClick": _ALL_VALUE_REACTIONS,
        "cellClick": _ALL_VALUE_REACTIONS,
    },
    "KPICard": {
        "kpiClick": frozenset({"setFilter", "clear", "select", "openOverlay", "selectTab"}),
    },
    "Map": {
        "featureClick": _ALL_VALUE_REACTIONS,
        "blankClick": frozenset({"clear", "back"}),
    },
}

# (component, event) -> feature that ships the event.
EVENT_FEATURE: Final[dict[tuple[str, str], str]] = {
    ("Chart", "pointClick"): "cross-filter",
    ("Chart", "blankClick"): "cross-filter",
    ("DataTable", "rowClick"): "cross-filter",
    ("DataTable", "cellClick"): "overlays",
    ("KPICard", "kpiClick"): "cross-filter",
    ("Map", "featureClick"): "overlays",
    ("Map", "blankClick"): "overlays",
}

_DYNAMIC_STRING: Final[dict[str, Any]] = {
    "description": "A literal string or a binding such as {\"path\": \"/$event/row/state\"}.",
    "oneOf": [{"type": "string"}, {"type": "object", "required": ["path"]}, {"type": "object", "required": ["call"]}],
}
_COMPONENT_ID: Final[dict[str, Any]] = {"type": "string", "description": "The id of a component on this surface."}

_ARGS: Final[dict[str, dict[str, Any]]] = {
    "setFilter": {
        "type": "object",
        "additionalProperties": False,
        "description": (
            "Filters other widgets to rows where `column` is in `values`. mode 'replace' is single-select: it "
            "clears the column's filter when `values` equal the current ones, so re-clicking the same mark "
            "clears it. mode 'toggle' is multi-select: it adds or removes each value. With excludeSelf (the "
            "default) the emitting widget keeps all its marks, the selected one highlighted and the rest dimmed. "
            "On an A2uiCanvas linked session every widget, KPIs included, recomputes; on a ReportSurface a KPI "
            "recomputes only if it declares `aggregate`, and a KPI with a literal `value` and no `aggregate` "
            "does not narrow. A `targets` id that does not exist is a no-op at runtime."
        ),
        "properties": {
            "column": {"type": "string", "description": "Column to filter on."},
            "values": {
                "type": "array",
                "minItems": 1,
                "items": _DYNAMIC_STRING,
                "description": "Values to match; usually bindings into /$event/....",
            },
            "mode": {
                "enum": ["replace", "toggle"],
                "default": "replace",
                "description": "replace = single-select (re-click clears); toggle = multi-select.",
            },
            "excludeSelf": {
                "type": "boolean",
                "default": True,
                "description": (
                    "Default true: the emitting widget keeps all its marks (selected one highlighted, rest "
                    "dimmed); every other widget with the column filters. No need to repeat the default."
                ),
            },
            "targets": {
                "type": "array",
                "items": _COMPONENT_ID,
                "description": "Optional widget ids to filter; default is every widget that has `column`.",
            },
        },
        "required": ["column", "values"],
    },
    "clear": {
        "type": "object",
        "additionalProperties": False,
        "description": (
            "Clears interaction filters (all, or one column). Filters set through the FilterBar are never "
            "cleared by `clear`."
        ),
        "properties": {
            "scope": {"enum": ["filters", "all"], "default": "all", "description": "filters (one column) or all."},
            "column": {"type": "string", "description": "Column to clear; only with scope 'filters'."},
        },
    },
    "select": {
        "type": "object",
        "additionalProperties": False,
        "description": (
            "Records the selected entity for a named scope, read at /$selection/<scope>/key and "
            "/$selection/<scope>/<contextKey>; re-selecting the same key clears it."
        ),
        "properties": {
            "scope": {"type": "string", "description": "Name of the selection scope."},
            "key": _DYNAMIC_STRING,
            "context": {"type": "object", "additionalProperties": _DYNAMIC_STRING},
        },
        "required": ["scope", "key"],
    },
    "openOverlay": {
        "type": "object",
        "additionalProperties": False,
        "description": (
            "Opens the subtree rooted at `contentId` in an overlay stacked on the current one; maximum 4 levels. "
            "`filters` apply only inside this overlay; `context` is readable inside at /$overlay/<key>. The "
            "overlay header provides Back, close, Esc and backdrop close."
        ),
        "properties": {
            "contentId": {**_COMPONENT_ID, "description": "Literal id of the overlay content root (no binding)."},
            "presentation": {"enum": ["modal", "drawer"], "default": "modal"},
            "title": _DYNAMIC_STRING,
            "subtitle": {
                **_DYNAMIC_STRING,
                "description": "Shown under the title; /$event/... paths resolve as for `title`.",
            },
            "size": {"enum": ["narrow", "wide"], "description": "narrow ~520 px or wide ~1,180 px; default width if omitted."},
            "filters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"column": {"type": "string"}, "values": {"type": "array", "items": _DYNAMIC_STRING}},
                    "required": ["column", "values"],
                },
            },
            "context": {"type": "object", "additionalProperties": _DYNAMIC_STRING},
        },
        "required": ["contentId"],
    },
    "drillInto": {
        "type": "object",
        "additionalProperties": False,
        "description": "Pushes `value` on the drill path of a chart declared with `drill`.",
        "properties": {"value": _DYNAMIC_STRING, "widget": _COMPONENT_ID},
        "required": ["value"],
    },
    "selectTab": {
        "type": "object",
        "additionalProperties": False,
        "description": "Activates a tab of a Tabs component.",
        "properties": {
            "tabs": {**_COMPONENT_ID, "description": "Id of a Tabs component."},
            "index": {"type": "integer", "minimum": 0},
        },
        "required": ["tabs", "index"],
    },
    "back": {
        "type": "object",
        "additionalProperties": False,
        "description": (
            "With `widget`: one level up its drill path. Without: closes the top overlay, else no-op."
        ),
        "properties": {"widget": _COMPONENT_ID},
    },
}

for _name in DEFINED_REACTIONS:
    register_function(
        FunctionDefinition(
            name=_name,
            catalog_id=DEFAULT_CATALOG_ID,
            args_schema=_ARGS[_name],
            return_type="void",
            allowed_callers="rendererOnly",
            requires_user_activation=True,
        )
    )


DRILL_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "description": "In-place drill: clicking a category regroups this chart by the next level (needs row-level data).",
    "properties": {
        "levels": {
            "type": "array",
            "items": {"type": "string", "minLength": 1},
            "minItems": 2,
            "maxItems": 4,
            "uniqueItems": True,
        },
        "breadcrumb": {"type": "boolean", "default": True},
        "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"], "default": "sum"},
    },
    "required": ["levels"],
}


def reaction_args_schema(name: str) -> dict[str, Any]:
    """Return a deep copy of the argument schema of reaction ``name``.

    Raises:
        KeyError: If ``name`` is not one of :data:`DEFINED_REACTIONS`.
    """
    return copy.deepcopy(_ARGS[name])


def offered_reaction_args(name: str) -> dict[str, Any]:
    """Args schema of reaction ``name`` limited to the enabled phase (FEAT-983 D4, D6).

    ``back`` loses ``widget`` while ``drill`` is closed; ``clear.scope`` offers ``selection`` and ``drill``
    only with their features. Read lazily from ``ENABLED_FEATURES``; never mutates ``_ARGS``.

    Raises:
        KeyError: If ``name`` is not one of :data:`DEFINED_REACTIONS`.
    """
    schema = copy.deepcopy(_ARGS[name])
    props = schema.get("properties", {})
    if name == "back" and "drill" not in ENABLED_FEATURES:
        props.pop("widget", None)
    if name == "openOverlay" and not _gate_open(DASHBOARD_PARITY):
        for arg in _DASHBOARD_OVERLAY_ARGS:
            props.pop(arg, None)
    if name == "clear" and isinstance(props.get("scope"), dict):
        extra = [value for value in ("selection", "drill") if value in ENABLED_FEATURES]
        props["scope"]["enum"] = ["filters", "all", *extra]
    return schema


def _action_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "functionCall": {
                "type": "object",
                "properties": {
                    "call": {"type": "string"},
                    "args": {"type": "object"},
                    "catalogId": {"const": DEFAULT_CATALOG_ID},
                },
                "required": ["call"],
            }
        },
        "required": ["functionCall"],
    }


def interactions_schema(component: str, *, enabled_only: bool = True) -> dict[str, Any] | None:
    """Schema of ``interactions`` for ``component``.

    Args:
        component: Component name (``"Chart"``, ``"DataTable"``, ...).
        enabled_only: Drop events whose feature is not enabled.

    Returns:
        The object schema, or ``None`` when the component emits nothing (or no
        event remains once the closed phases are dropped).
    """
    events = EVENT_REACTIONS.get(component)
    if not events:
        return None
    action = _action_schema()
    props: dict[str, Any] = {}
    for event in events:
        if enabled_only and EVENT_FEATURE.get((component, event)) not in ENABLED_FEATURES:
            continue
        props[event] = {
            "oneOf": [
                action,
                {"type": "array", "minItems": 1, "maxItems": MAX_ACTIONS_PER_EVENT, "items": action},
            ],
            "description": (
                f"Reaction(s) applied when {component} emits {event}: one Action or 1-{MAX_ACTIONS_PER_EVENT} "
                "Actions applied in order. Use functionCall only; `event` is reserved."
            ),
        }
    if not props:
        return None
    return {"type": "object", "additionalProperties": False, "properties": props}


def _is_indicator_branch(branch: dict[str, Any]) -> bool:
    """True for the ``formats`` branch whose ``kind`` is the constant ``indicator``."""
    kind = branch.get("properties", {}).get("kind")
    return isinstance(kind, dict) and kind.get("const") == "indicator"


def _drop_enum_values(prop: Any, values: tuple[str, ...]) -> None:
    """Remove ``values`` from a prop's ``enum`` (top level or any ``anyOf`` branch), in place, order kept."""
    if not isinstance(prop, dict):
        return
    if isinstance(prop.get("enum"), list):
        prop["enum"] = [v for v in prop["enum"] if v not in values]
    branches = prop.get("anyOf")
    if isinstance(branches, list):
        for branch in branches:
            _drop_enum_values(branch, values)


def offered_schema(component: str, schema: dict[str, Any]) -> dict[str, Any]:
    """Return the schema of ``component`` limited to what is offered in the enabled phase.

    Never mutates ``schema``.
    """
    out = copy.deepcopy(schema)
    props = out.get("properties")
    if not isinstance(props, dict):
        return out
    if component == "KPICard" and "cross-filter" not in ENABLED_FEATURES:
        props.pop("aggregate", None)
    if component == "Chart" and "drill" not in ENABLED_FEATURES:
        props.pop("drill", None)
    if "interactions" in props or component in EVENT_REACTIONS:
        narrowed = interactions_schema(component)
        if narrowed is None:
            props.pop("interactions", None)
        else:
            props["interactions"] = narrowed
    if component == "Chart" and MICRO_CHARTS not in ENABLED_FEATURES:
        _drop_enum_values(props.get("variant"), MICRO_CHART_VARIANTS)
    if component == "Chart" and not _gate_open(THERMOMETER_TARGETS):
        for name in THERMOMETER_TARGET_PROPS:
            props.pop(name, None)
    if component in HEAD_PROP_COMPONENTS and not _gate_open(HEAD_ICON):
        props.pop("icon", None)
    if component in HEAD_PROP_COMPONENTS and not _gate_open(HEAD_META):
        props.pop("meta", None)
    if component == "Chart" and not _gate_open(CATEGORY_TILES):
        _drop_enum_values(props.get("variant"), CATEGORY_TILE_VARIANTS)
        for name in CATEGORY_TILE_PROPS:
            props.pop(name, None)
    if component == "DataTable" and isinstance(props.get("groupBy"), dict):
        props["groupBy"]["maxItems"] = max_group_levels()
    if component == "FilterBar" and FILTERBAR_V2 not in ENABLED_FEATURES:
        from parrot.outputs.a2ui.catalog.parrot.filterbar import (  # local: gate read at call time, no import cycle
            FILTERBAR_LEGACY_ITEM_SCHEMA,
            FILTERBAR_V2_BAR_PROPS,
        )

        for name in FILTERBAR_V2_BAR_PROPS:
            props.pop(name, None)
        filters = props.get("filters")
        if isinstance(filters, dict):
            filters["items"] = copy.deepcopy(FILTERBAR_LEGACY_ITEM_SCHEMA)
    if component == "DataTable" and FILTERBAR_V2 not in ENABLED_FEATURES:
        column = out.get("$defs", {}).get("TableColumn", {})
        if isinstance(column.get("properties"), dict):
            column["properties"].pop("dateFormat", None)
    if component == "DataTable" and not _gate_open(LEDGER_SHARE_TOTAL):
        column = out.get("$defs", {}).get("TableColumn", {})
        if isinstance(column.get("properties"), dict):
            column["properties"].pop("shareOf", None)
    if component == "DataTable" and GROUPED_INTERACTIONS not in ENABLED_FEATURES:
        formats = props.get("formats")
        branches = formats.get("additionalProperties", {}).get("oneOf") if isinstance(formats, dict) else None
        if isinstance(branches, list):
            formats["additionalProperties"]["oneOf"] = [
                b for b in branches if not (isinstance(b, dict) and _is_indicator_branch(b))
            ]
    if component == "DataTable" and MICRO_CHARTS not in ENABLED_FEATURES:
        pivot = props.get("pivot")
        pivot_props = pivot.get("properties") if isinstance(pivot, dict) else None
        if isinstance(pivot_props, dict):
            for name in MICRO_PIVOT_PROPS:
                pivot_props.pop(name, None)
    if component == "DataTable" and RATIO_SUBTOTALS not in ENABLED_FEATURES:
        measure = props.get("measures", {}).get("items", {}) if isinstance(props.get("measures"), dict) else {}
        measure_props = measure.get("properties") if isinstance(measure, dict) else None
        if isinstance(measure_props, dict):
            aggregate = measure_props.get("aggregate")
            if isinstance(aggregate, dict) and isinstance(aggregate.get("enum"), list):
                aggregate["enum"] = [a for a in aggregate["enum"] if a != "ratio"]
            measure_props.pop("numerator", None)
            measure_props.pop("denominator", None)
    if component == "Map" and MAP_REGIONS not in ENABLED_FEATURES:
        layer = out.get("$defs", {}).get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in MAP_REGION_PROPS:
                layer["properties"].pop(name, None)
    if component == "Map" and not _gate_open(MAP_PARITY):
        for name in MAP_PARITY_MAP_PROPS:
            props.pop(name, None)
        defs = out.get("$defs", {})
        layer = defs.get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in MAP_PARITY_LAYER_PROPS:
                layer["properties"].pop(name, None)
        for name in _MAP_PARITY_DEFS:
            defs.pop(name, None)
    if component == "Chart" and not _gate_open(REPORT_PARITY):
        for name in _REPORT_PARITY_CHART_PROPS:
            props.pop(name, None)
        _drop_enum_values(props.get("pointLabels"), ("value-pct",))
        _single_enum_to_const(props.get("pointLabels"))
    if component == "DataTable" and not _gate_open(REPORT_PARITY):
        for name in _REPORT_PARITY_TABLE_PROPS:
            props.pop(name, None)
        measure = props.get("measures", {}).get("items", {}) if isinstance(props.get("measures"), dict) else {}
        if isinstance(measure, dict) and isinstance(measure.get("properties"), dict):
            measure["properties"].pop("decimals", None)
    if not _gate_open(DASHBOARD_PARITY):
        for name in DASHBOARD_PARITY_PROPS.get(component, ()):
            props.pop(name, None)
    if component == "DataTable" and not _gate_open(DASHBOARD_PARITY):
        _drop_enum_values(props.get("variant"), ("compare",))
        pivot = props.get("pivot")
        if isinstance(pivot, dict):
            if isinstance(pivot.get("properties"), dict):
                pivot["properties"].pop("measures", None)
                pivot["properties"].pop("delta", None)
            pivot["required"] = ["rows", "column", "measure"]
    if component == "Map" and not _gate_open(DASHBOARD_PARITY):
        _drop_enum_values(props.get("framing"), ("us-insets",))
        defs = out.get("$defs", {})
        layer = defs.get("MapLayer", {})
        if isinstance(layer.get("properties"), dict):
            for name in _DASHBOARD_LAYER_PROPS:
                layer["properties"].pop(name, None)
        defs.pop("MapSplitField", None)
    return out


_GATED_PROSE = re.compile(r"\u27e6([a-z0-9*!+-]+)\|(.*?)\u27e7", re.DOTALL)


def render_instructions(text: str) -> str:
    """Resolve the phase-gated segments of a component's ``INSTRUCTIONS`` against the current gate.

    A segment is written ``\u27e6feature|text\u27e7`` (kept when ``feature`` is enabled; ``*`` means any feature),
    or ``\u27e6!feature|text\u27e7`` (kept when it is not). Terms may be joined with ``+``
    (``\u27e6cross-filter+!grouped-interactions|text\u27e7``): the segment is kept when every term holds.
    Read at call time, never snapshotted (D16).
    """

    def _term(term: str) -> bool:
        negate = term.startswith("!")
        feature = term.lstrip("!")
        on = bool(ENABLED_FEATURES) if feature == "*" else _gate_open(feature)
        return on != negate

    def _pick(match: re.Match[str]) -> str:
        condition, body = match.groups()
        return body if all(_term(term) for term in condition.split("+")) else ""

    return _GATED_PROSE.sub(_pick, text)
