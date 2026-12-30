"""Pure conformance validation for the Parrot A2UI catalog (FEAT-950, Module 3).

This module holds the *props* half of the conformance layer: checking the
cosmetic props of the four components FEAT-950 describes (``KPICard``,
``InfoCard``, ``DataTable``, ``Chart``) plus the LLM-only ``Text`` extension
allow-list, and the matching ``strip_unknown_props`` repair. Both run one shared
analysis, so a validated surface and a stripped one always agree on which
catalog and which schema apply to a component (spec D23).

Nothing here logs: callers (the envelope boundary, the producer) decide whether
a finding is logged, stripped or raised.
"""

from __future__ import annotations

import copy
import difflib
import re
from typing import Any, Final, Literal, Mapping, Sequence

import jsonschema

from parrot.outputs.a2ui.catalog import _CATALOG, _child_ids, resolve_catalog
from parrot.outputs.a2ui.catalog.base import (
    AGGREGATE_INVALID,
    AGGREGATE_SOURCE_DANGLING,
    DEFAULT_CATALOG_ID,
    DRILL_INVALID,
    EVENT_NOT_EMITTED_BY_VARIANT,
    FILTER_CONTROL_UNKNOWN,
    FILTER_KEY_DUPLICATE,
    FILTER_SHAPE_INVALID,
    FILTER_TARGET_UNKNOWN,
    FILTERBAR_DATE_RANGE_DUPLICATE,
    INTERACTION_EVENT_RESERVED,
    INTERACTION_NOT_ALLOWED_INLINE,
    INTERACTION_NOT_ALLOWED_ON_COMPONENT,
    INTERACTION_TARGET_DANGLING,
    INTERACTION_TARGET_TYPE,
    INVALID_PROP_VALUE,
    INVALID_REACTION_ARGS,
    OVERLAY_CYCLE,
    OVERLAY_DEPTH_EXCEEDED,
    REACTION_NOT_ALLOWED_ON_EVENT,
    REACTION_NOT_YET_AVAILABLE,
    TAB_INDEX_OUT_OF_RANGE,
    UNKNOWN_EXTENSION,
    UNKNOWN_PROP,
    UNKNOWN_REACTION,
    VALIDATION_CONTEXT_INCOMPLETE,
    CatalogValidationError,
    ProducerOrigin,
)
from parrot.outputs.a2ui.catalog.basic import BASIC_CATALOG_ID
from parrot.outputs.a2ui.catalog._conformance_map import (  # FEAT-982 D5 (re-exported for tests); FEAT-985 D2 list rule
    _LIST_CAPS,
    _check_map_layers,
    _list_problem,
)
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix
from parrot.outputs.a2ui.catalog.parrot._head import HEAD_PLACEHOLDERS
from parrot.outputs.a2ui.catalog.parrot._interactions import (
    DEFINED_REACTIONS,
    EVENT_FEATURE,
    EVENT_REACTIONS,
    LENGTH_CAPS,
    MAX_ACTIONS_PER_EVENT,
    MAX_OVERLAY_DEPTH,
    POINT_CLICK_CHART_TYPES,
    max_group_levels,
    offered_reaction_args,
    offered_schema,
    shipped_reactions,
)
from parrot.outputs.a2ui.models import Action, Component

__all__ = [
    "COMMON_PROPS",
    "STRIP_COMPONENTS",
    "component_refs",
    "overlay_chain_issues",
    "strip_unknown_props",
    "validate_components",
]

#: Fields every component carries regardless of its catalog schema (``Component`` fields).
COMMON_PROPS: Final[frozenset[str]] = frozenset(
    {
        "id",
        "component",
        "catalogId",
        "catalog_id",
        "child",
        "children",
        "weight",
        "accessibility",
        "checks",
        "action",
        "metadata",
    }
)

#: D18 gate: only components whose ``INSTRUCTIONS`` are in step with their ``SCHEMA`` are stripped.
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset(
    {"KPICard", "InfoCard", "DataTable", "Chart", "FilterBar", "PhotoGallery", "Narrative", "Section"}
)

_TEXT_TONES: Final[tuple[str, ...]] = ("good", "warn", "bad", "info", "neutral")
_TEXT_ALLOWED_EXTENSIONS: Final[frozenset[str]] = frozenset({"parrot_tone", "parrot_optional"})
_SOFT_CODES: Final[frozenset[str]] = frozenset({UNKNOWN_PROP, INVALID_PROP_VALUE, UNKNOWN_EXTENSION})


def component_refs(component: Component) -> list[str]:
    """Every component id ``component`` references.

    ``child``/``children`` (via ``_child_ids``) plus ``Tabs.tabs[].child`` and
    ``Modal.content``.
    """
    refs = list(_child_ids(component))
    extra = component.model_extra or {}
    if component.component == "Tabs":
        for tab in extra.get("tabs") or []:
            if isinstance(tab, dict) and isinstance(tab.get("child"), str):
                refs.append(tab["child"])
    if component.component == "Modal" and isinstance(extra.get("content"), str):
        refs.append(extra["content"])
    return refs


# ---------------------------------------------------------------------------
# Shared analysis
# ---------------------------------------------------------------------------


def _is_binding(value: Any) -> bool:
    return isinstance(value, dict) and ("path" in value or "call" in value)


def _to_dict(component: Component | Mapping[str, Any]) -> dict[str, Any]:
    if isinstance(component, Component):
        return component.model_dump(by_alias=True, exclude_unset=True)
    return dict(component)


def _json_type_matches(branch_type: Any, value: Any) -> bool:
    types = branch_type if isinstance(branch_type, list) else [branch_type]
    for t in types:
        if t == "boolean" and isinstance(value, bool):
            return True
        if t == "integer" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if t == "number" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if t == "string" and isinstance(value, str):
            return True
        if t == "array" and isinstance(value, list):
            return True
        if t == "object" and isinstance(value, dict):
            return True
        if t == "null" and value is None:
            return True
    return False


def _violates_enum(prop_schema: Mapping[str, Any], value: Any) -> list[Any] | None:
    """The accepted literals when ``value`` is a literal outside the prop's enum, else ``None``."""
    branches = prop_schema.get("anyOf") or prop_schema.get("oneOf") or [prop_schema]
    literals: list[Any] = []
    has_enum = False
    for branch in branches:
        if "enum" in branch:
            has_enum = True
            literals.extend(branch["enum"])
            if value in branch["enum"]:
                return None
        elif "const" in branch:
            has_enum = True
            literals.append(branch["const"])
            if value == branch["const"]:
                return None
        elif "type" in branch and _json_type_matches(branch["type"], value):
            return None
        elif "type" not in branch:
            return None  # an unconstrained branch accepts anything
    if not has_enum or value is None:
        return None
    return literals


def _thresholds_problem(value: Any) -> str | None:
    """Why ``value`` is not a usable ``ToneThresholds``, or ``None`` when it is fine (D11)."""
    if _is_binding(value):
        return None
    if not isinstance(value, dict):
        return "thresholds must be an object {goodAt, warnAt, direction}"
    good, warn, direction = value.get("goodAt"), value.get("warnAt"), value.get("direction")
    numbers = all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in (good, warn))
    if direction not in ("higher", "lower") or not numbers:
        return "thresholds need numeric goodAt/warnAt and direction 'higher' or 'lower'"
    if direction == "higher" and good < warn:
        return f"direction 'higher' needs goodAt >= warnAt (got goodAt={good}, warnAt={warn})"
    if direction == "lower" and good > warn:
        return f"direction 'lower' needs goodAt <= warnAt (got goodAt={good}, warnAt={warn})"
    return None


class _Finding(dict):
    """A single analysis finding: ``code``, ``message``, ``component``, ``path``, ``prop``, ``action``."""


def _finding(code: str, message: str, comp: dict[str, Any], prop: str, action: str, path: str | None = None) -> _Finding:
    return _Finding(
        code=code,
        message=message,
        component=comp.get("component"),
        path=path or f"{comp.get('id')}/{prop}",
        prop=prop,
        action=action,
    )


def _allowed_listing(schema_props: Mapping[str, Any]) -> str:
    return ", ".join(sorted(schema_props))


def _check_caps(name: str, comp: dict[str, Any], findings: list[_Finding]) -> None:
    prefix = f"{name}."
    for key, cap in LENGTH_CAPS.items():
        if not key.startswith(prefix):
            continue
        parts = key[len(prefix):].split(".")
        holder: Any = comp
        for part in parts[:-1]:
            holder = holder.get(part) if isinstance(holder, dict) else None
        if not isinstance(holder, dict):
            continue
        leaf = parts[-1]
        value = holder.get(leaf)
        if isinstance(value, str) and len(value) > cap:
            holder[leaf] = value[:cap]
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"{key} is {len(value)} characters; the limit is {cap}. It was truncated.",
                    comp,
                    ".".join(parts),
                    "truncated",
                )
            )


def _check_filter_items(comp: dict[str, Any], schema: Mapping[str, Any], findings: list[_Finding]) -> None:
    """Drop ``filters[i]`` keys that the offered item schema does not declare (soft ``UNKNOWN_PROP``).

    Bindings and non-dict items are left alone; only the analysed copy is mutated.
    """
    filters = comp.get("filters")
    if not isinstance(filters, list):
        return
    filters_schema = (schema.get("properties") or {}).get("filters") or {}
    allowed = ((filters_schema.get("items") or {}).get("properties") or {}) if isinstance(filters_schema, dict) else {}
    for index, item in enumerate(filters):
        if not isinstance(item, dict):
            continue
        for key in [k for k in item if k not in allowed]:
            item.pop(key)
            findings.append(
                _finding(
                    UNKNOWN_PROP,
                    f"FilterBar (id={comp.get('id')!r}) filters[{index}] has unknown key {key!r}. "
                    f"Allowed keys: {_allowed_listing(allowed)}",
                    comp,
                    f"filters.{index}.{key}",
                    "dropped",
                )
            )


def _check_column_date_format(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Gate closed: drop ``columns[i].dateFormat``. Gate open: drop a value that is not a recipe pattern."""
    columns = comp.get("columns")
    if not isinstance(columns, list):
        return
    gate_open = _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES
    for index, column in enumerate(columns):
        if not isinstance(column, dict) or "dateFormat" not in column:
            continue
        value = column["dateFormat"]
        prop = f"columns.{index}.dateFormat"
        if not gate_open:
            column.pop("dateFormat")
            findings.append(
                _finding(
                    UNKNOWN_PROP,
                    f"DataTable (id={comp.get('id')!r}) columns[{index}] has unknown key 'dateFormat'.",
                    comp,
                    prop,
                    "dropped",
                )
            )
        elif not isinstance(value, str) or value.endswith("\n") or not re.match(_ix.DATE_RECIPE_PATTERN, value):
            column.pop("dateFormat")
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"DataTable columns[{index}].dateFormat has value {value!r}; it must be a date recipe "
                    "built from YYYY, YY, M, MM, D, DD, MMM, e.g. M/D/YYYY.",
                    comp,
                    prop,
                    "dropped",
                )
            )


def _ratio_problem(measure: dict[str, Any], names: set[str], variant: Any) -> str | None:
    """Return why ``measure`` cannot be rendered, or ``None`` when it is fine (FEAT-977 D3)."""
    is_ratio = measure.get("aggregate") == "ratio"
    if not is_ratio:
        if "numerator" in measure or "denominator" in measure:
            return "numerator/denominator are only valid on a ratio measure"
        return None
    if _ix.RATIO_SUBTOTALS not in _ix.ENABLED_FEATURES:
        return "the ratio aggregate is not offered yet"
    if variant != "grouped":
        return "a ratio measure needs variant 'grouped'"
    for key in ("numerator", "denominator"):
        value = measure.get(key)
        if not isinstance(value, str) or value not in names:
            return f"{key} {value!r} names neither a column nor another measure's field"
    return None


def _check_measures(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Drop ratio measures the gate, the variant or a dangling name makes unrenderable (FEAT-977 D3)."""
    measures = comp.get("measures")
    if not isinstance(measures, list):
        return
    columns = comp.get("columns") if isinstance(comp.get("columns"), list) else []
    names = {c["name"] for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)}
    names |= {m["field"] for m in measures if isinstance(m, dict) and isinstance(m.get("field"), str)}
    for index in range(len(measures) - 1, -1, -1):
        measure = measures[index]
        problem = _ratio_problem(measure, names, comp.get("variant")) if isinstance(measure, dict) else None
        if problem is None:
            continue
        measures.pop(index)
        findings.append(
            _finding(
                INVALID_PROP_VALUE,
                f"DataTable (id={comp.get('id')!r}) measures[{index}] ({measure.get('field')!r}) dropped: {problem}.",
                comp,
                f"measures.{index}",
                "dropped",
            )
        )


def _check_pivot_gate(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """Drop pivot ``sort``/``mutedRows`` while the ``micro-charts`` gate is closed (FEAT-984 D3)."""
    pivot = comp.get("pivot")
    if _ix.MICRO_CHARTS in _ix.ENABLED_FEATURES or not isinstance(pivot, dict):
        return
    for key in _ix.MICRO_PIVOT_PROPS:
        if key in pivot:
            pivot.pop(key)
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"DataTable (id={comp.get('id')!r}) pivot.{key} is not offered yet; dropped.",
                    comp,
                    f"pivot.{key}",
                    "dropped",
                )
            )


def _drop_nested(
    comp: dict[str, Any], holder: dict[str, Any], key: str, code: str, why: str, path: str, findings: list[_Finding]
) -> None:
    """Pop ``holder[key]`` and record one ``dropped`` finding at ``path``."""
    holder.pop(key, None)
    message = f"{comp.get('component')} (id={comp.get('id')!r}) {path} dropped: {why}."
    findings.append(_finding(code, message, comp, path, "dropped"))


def _group_sort_problem(value: Any, fields: set[str]) -> str | None:
    if not isinstance(value, dict) or set(value) - {"by", "dir"}:
        return "groupSort must be an object with by/dir only"
    by = value.get("by")
    if not isinstance(by, str) or (by != "label" and by not in fields):
        return f"groupSort.by {by!r} is neither 'label' nor a measure field"
    if "dir" in value and value["dir"] not in ("asc", "desc"):
        return f"groupSort.dir {value['dir']!r} is not asc or desc"
    return None


def _check_report_table(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D8: measure ``decimals`` (closed: UNKNOWN_PROP), ``groupSort``, ``totalRow``, ``totalLabel``."""
    measures = comp.get("measures") if isinstance(comp.get("measures"), list) else []
    if not _ix._gate_open(_ix.REPORT_PARITY):
        for index, measure in enumerate(measures):
            if isinstance(measure, dict) and "decimals" in measure:
                _drop_nested(comp, measure, "decimals", UNKNOWN_PROP, "unknown key 'decimals'",
                             f"measures.{index}.decimals", findings)
        return
    for index, measure in enumerate(measures):
        if not isinstance(measure, dict) or "decimals" not in measure or _is_binding(measure["decimals"]):
            continue
        value = measure["decimals"]
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 4:
            _drop_nested(comp, measure, "decimals", INVALID_PROP_VALUE, f"decimals {value!r} is not an integer 0..4",
                         f"measures.{index}.decimals", findings)
    fields = {m["field"] for m in measures if isinstance(m, dict) and isinstance(m.get("field"), str)}
    for key in ("groupSort", "totalRow", "totalLabel"):
        if key not in comp or _is_binding(comp[key]):
            continue
        value = comp[key]
        problem = None
        allowed = ("grouped", "pivot") if key != "groupSort" and _ix._gate_open(_ix.DASHBOARD_PARITY) else ("grouped",)
        ledger_label = key == "totalLabel" and comp.get("style") == "ledger" and _ix._gate_open(_ix.LEDGER_SHARE_TOTAL)
        if comp.get("variant") not in allowed and not ledger_label:
            problem = f"{key} needs variant 'grouped'"
            if comp.get("variant") == "pivot" and key != "groupSort":
                problem = "pivot totals need dashboard-parity"
        elif comp.get("variant") == "pivot" and key == "groupSort":
            problem = "groupSort needs variant 'grouped'"
        elif key == "groupSort":
            problem = _group_sort_problem(value, fields)
        elif key == "totalRow" and not isinstance(value, bool):
            problem = "totalRow must be a boolean"
        elif key == "totalLabel" and (not isinstance(value, str) or len(value) > 40):
            problem = "totalLabel must be a string of at most 40 characters"
        if problem is not None:
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, problem, key, findings)


def _check_share_of(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1095: TableColumn.shareOf — gate, placement (ledger style or grouped variant), base column validity."""
    columns = comp.get("columns")
    if not isinstance(columns, list):
        return
    numeric_names = {
        column["name"]
        for column in columns
        if isinstance(column, dict)
        and isinstance(column.get("name"), str)
        and column.get("type") in ("integer", "number")
    }
    gate_open = _ix._gate_open(_ix.LEDGER_SHARE_TOTAL)
    for index, column in enumerate(columns):
        if not isinstance(column, dict) or "shareOf" not in column:
            continue
        base = column["shareOf"]
        path = f"columns.{index}.shareOf"
        if not gate_open:
            _drop_nested(comp, column, "shareOf", UNKNOWN_PROP, "unknown key 'shareOf'", path, findings)
            continue
        if comp.get("style") != "ledger" and comp.get("variant") != "grouped":
            problem = "needs ledger style or grouped variant"
        elif not isinstance(base, str) or base == column.get("name") or base not in numeric_names:
            problem = "must name another numeric column"
        else:
            continue
        _drop_nested(comp, column, "shareOf", INVALID_PROP_VALUE, problem, path, findings)


def _check_chart_parity(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D2/D9: Chart ``categoryOrder``/``neutralValues`` shape, caps and placement; ``seriesDomain``."""
    if not _ix._gate_open(_ix.REPORT_PARITY):
        return  # closed: the offered schema has none of them, _check_props already dropped them as UNKNOWN_PROP
    y = comp.get("y")
    series = len(y) if isinstance(y, list) else 1
    coloured = (
        comp.get("type") in ("pie", "donut")
        or comp.get("colorBy") == "category"
        or comp.get("variant") == "split"
        or series >= 2
    )
    for key, cap in _LIST_CAPS.items():
        if key not in comp or _is_binding(comp[key]):
            continue
        problem = _list_problem(key, comp[key], cap)
        # FEAT-1091: on tiles, categoryOrder is the tile order (not a colour assignment), so it needs no colouring.
        tile_order = key == "categoryOrder" and comp.get("variant") == "tiles"
        if problem is None and not coloured and not tile_order:
            problem = f"{key} needs category-coloured marks or several series"
        if problem is not None:
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, problem, key, findings)
    if "seriesDomain" in comp and not _is_binding(comp["seriesDomain"]):
        value = comp["seriesDomain"]
        problem = None
        if not isinstance(value, str) or not value:
            problem = "seriesDomain must be a non-empty string"
        elif series < 2:
            problem = "seriesDomain needs at least two y series"
        if problem is not None:
            _drop_nested(comp, comp, "seriesDomain", INVALID_PROP_VALUE, problem, "seriesDomain", findings)


def _strip_overlay_extras(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D17: drop openOverlay ``subtitle``/``size`` (soft UNKNOWN_PROP) while ``dashboard-parity`` is closed."""
    interactions = comp.get("interactions")
    if not isinstance(interactions, dict):
        return
    for event, value in interactions.items():
        for action in value if isinstance(value, list) else [value]:
            call_obj = action.get("functionCall") if isinstance(action, dict) else None
            args = call_obj.get("args") if isinstance(call_obj, dict) else None
            if not (isinstance(call_obj, dict) and call_obj.get("call") == "openOverlay" and isinstance(args, dict)):
                continue
            for arg in _ix._DASHBOARD_OVERLAY_ARGS:
                if arg not in args:
                    continue
                args.pop(arg)
                findings.append(
                    _finding(
                        UNKNOWN_PROP,
                        f"Component {comp.get('component')!r} (id={comp.get('id')!r}): `openOverlay.{arg}` is not "
                        "available in this version; dropped.",
                        comp,
                        f"interactions.{event}.{arg}",
                        "dropped",
                    )
                )


def _check_dashboard_props(comp: dict[str, Any], name: str, findings: list[_Finding]) -> None:
    """FEAT-985 D12/D13 (gate open): Chart tone/legendValues placement, KPICard sparkline needs series."""
    if not _ix._gate_open(_ix.DASHBOARD_PARITY):
        return
    if name == "KPICard":
        if "sparkline" in comp and not _is_binding(comp["sparkline"]) and not comp.get("series"):
            _drop_nested(comp, comp, "sparkline", INVALID_PROP_VALUE, "sparkline needs series", "sparkline", findings)
        return
    y = comp.get("y")
    series = len(y) if isinstance(y, list) else 1
    if "tone" in comp and not _is_binding(comp["tone"]):
        multi = (
            comp.get("type") in ("pie", "donut")
            or comp.get("colorBy") == "category"
            or comp.get("variant") == "split"
            or series >= 2
        )
        if multi:
            why = "tone applies to a single-series, non-category chart"
            _drop_nested(comp, comp, "tone", INVALID_PROP_VALUE, why, "tone", findings)
    if "legendValues" in comp and not _is_binding(comp["legendValues"]) and comp.get("type") not in ("pie", "donut"):
        _drop_nested(comp, comp, "legendValues", INVALID_PROP_VALUE, "legendValues needs a pie or donut chart",
                     "legendValues", findings)


def _check_thermometer_targets(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1091: thermometer-target props only with the gate open, on variant 'thermometer'; targetStrip needs targetField."""
    if not _ix._gate_open(_ix.THERMOMETER_TARGETS):
        return  # closed: the props are not offered, so _check_props already dropped them as UNKNOWN_PROP
    present = [key for key in _ix.THERMOMETER_TARGET_PROPS if key in comp and not _is_binding(comp[key])]
    if present and comp.get("variant") != "thermometer":
        for key in present:
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, f"{key} needs variant 'thermometer'", key, findings)
        return
    if "targetStrip" in present and not comp.get("targetField"):
        _drop_nested(
            comp, comp, "targetStrip", INVALID_PROP_VALUE, "targetStrip needs targetField", "targetStrip", findings
        )


_ICON_NAME_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9-]+:[a-z0-9-]+$")


def _is_tile_binding(key: str, value: Any) -> bool:
    """``iconMap`` keys are category values, so a literal map may hold a ``path``/``call`` key; only a real
    binding (``{"path": "/..."}`` alone, or a ``call`` with ``args``) counts as one (FEAT-1091)."""
    if key != "iconMap":
        return _is_binding(value)
    if not isinstance(value, dict):
        return False
    path_binding = set(value) == {"path"} and isinstance(value["path"], str) and value["path"].startswith("/")
    call_binding = isinstance(value.get("call"), str) and isinstance(value.get("args"), dict)
    return path_binding or call_binding


_PLACEHOLDER_RE: Final[re.Pattern[str]] = re.compile(r"\{([^{}]*)\}")


def _meta_problem(comp: dict[str, Any], meta: Any) -> str | None:
    """Return why a head ``meta`` value is invalid, or ``None`` when it conforms."""
    if not isinstance(meta, dict):
        return "meta must be an object"
    template = meta.get("template")
    if not isinstance(template, str) or not template or len(template) > 40:
        return "meta.template must be a non-empty string of at most 40 characters"
    placeholders = set(_PLACEHOLDER_RE.findall(template))
    unknown = placeholders - HEAD_PLACEHOLDERS
    if unknown:
        return f"meta.template uses unknown placeholder(s) {sorted(unknown)}"
    aggregate = meta.get("aggregate")
    if "value" in placeholders and aggregate is None:
        return "meta.template uses {value} without an aggregate"
    if aggregate is not None:
        if not isinstance(aggregate, dict):
            return "meta.aggregate must be an object"
        source = aggregate.get("source")
        if source is not None and not (isinstance(source, str) and source):
            return "meta.aggregate.source must be a non-empty string"
        if comp.get("component") == "Section" and source is None:
            return "a Section meta.aggregate needs a source"
    return None


def _check_head_props(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1095: head `icon` / `meta`. Closed gates drop them; open gates validate them. Soft findings only."""
    for key, gate in (("icon", _ix.HEAD_ICON), ("meta", _ix.HEAD_META)):
        if key in comp and not _ix._gate_open(gate):
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, f"{key} needs the {gate} gate", key, findings)
    icon = comp.get("icon")
    if "icon" in comp and not (isinstance(icon, str) and _ICON_NAME_RE.match(icon)):
        _drop_nested(comp, comp, "icon", INVALID_PROP_VALUE, "icon must be '<prefix>:<name>'", "icon", findings)
    if "meta" not in comp:
        return
    problem = _meta_problem(comp, comp["meta"])
    if problem:
        _drop_nested(comp, comp, "meta", INVALID_PROP_VALUE, problem, "meta", findings)


def _check_category_tiles(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-1091 (gate open): tile props only on variant 'tiles'; icon names are '<prefix>:<name>', iconMap <= 64."""
    if not _ix._gate_open(_ix.CATEGORY_TILES):
        return  # closed: the variant value and props are not offered, _check_props already dropped them
    present = [key for key in _ix.CATEGORY_TILE_PROPS if key in comp and not _is_tile_binding(key, comp[key])]
    if present and comp.get("variant") != "tiles":
        for key in present:
            _drop_nested(comp, comp, key, INVALID_PROP_VALUE, f"{key} needs variant 'tiles'", key, findings)
        return
    default_icon = comp.get("defaultIcon")
    if "defaultIcon" in present and not (isinstance(default_icon, str) and _ICON_NAME_RE.match(default_icon)):
        _drop_nested(
            comp,
            comp,
            "defaultIcon",
            INVALID_PROP_VALUE,
            "defaultIcon must be '<prefix>:<name>'",
            "defaultIcon",
            findings,
        )
    icon_map = comp.get("iconMap")
    if "iconMap" in present:
        valid = isinstance(icon_map, dict) and len(icon_map) <= 64
        valid = valid and all(isinstance(v, str) and _ICON_NAME_RE.match(v) for v in icon_map.values())
        if not valid:
            _drop_nested(
                comp,
                comp,
                "iconMap",
                INVALID_PROP_VALUE,
                "iconMap must hold at most 64 '<prefix>:<name>' icons",
                "iconMap",
                findings,
            )


def _in(value: Any, names: set[str]) -> bool:
    return isinstance(value, str) and value in names


def _pivot_measures_problem(measures: Any, columns: set[str]) -> str | None:
    if not isinstance(measures, list) or not 1 <= len(measures) <= 6:
        return "pivot.measures must be a list of 1-6 objects"
    for item in measures:
        if not isinstance(item, dict) or not _in(item.get("field"), columns) or not isinstance(item.get("label"), str):
            return "each pivot.measures entry needs a column `field` and a string `label`"
        if "format" in item and item["format"] not in ("integer", "number", "percent", "currency"):
            return f"pivot.measures format {item['format']!r} is not offered"
        if "decimals" in item and (
            isinstance(item["decimals"], bool) or not isinstance(item["decimals"], int) or not 0 <= item["decimals"] <= 4
        ):
            return "pivot.measures decimals must be an integer 0..4"
    return None


def _compare_problem(value: Any, columns: set[str]) -> str | None:
    if not isinstance(value, dict) or set(value) - {"key", "column", "measures", "defaultA", "defaultB", "sort"}:
        return "compare must be an object with key/column/measures/defaultA/defaultB/sort only"
    if not _in(value.get("key"), columns) or not _in(value.get("column"), columns):
        return "compare.key and compare.column must be columns"
    measures = value.get("measures")
    if not isinstance(measures, list) or not 1 <= len(measures) <= 6:
        return "compare.measures must be a list of 1-6 objects"
    for item in measures:
        label = item.get("label") if isinstance(item, dict) else None
        if not isinstance(item, dict) or not _in(item.get("field"), columns) or not isinstance(label, str) or len(label) > 40:
            return "each compare.measures entry needs a column `field` and a label of at most 40 characters"
        if "higherIsBetter" in item and not isinstance(item["higherIsBetter"], bool):
            return "compare.measures higherIsBetter must be a boolean"
    if "sort" in value and value["sort"] not in ("absDelta", "key"):
        return "compare.sort must be absDelta or key"
    if any(k in value and not isinstance(value[k], str) for k in ("defaultA", "defaultB")):
        return "compare.defaultA/defaultB must be strings"
    return None


def _check_pivot_v2(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-985 D14: pivot measures/delta, totalColumn, compare (closed gate: nested keys are UNKNOWN_PROP)."""
    pivot = comp.get("pivot") if isinstance(comp.get("pivot"), dict) else None
    if not _ix._gate_open(_ix.DASHBOARD_PARITY):
        for key in ("measures", "delta"):
            if pivot is not None and key in pivot:
                _drop_nested(comp, pivot, key, UNKNOWN_PROP, f"unknown key {key!r}", f"pivot.{key}", findings)
        return
    declared = comp.get("columns") if isinstance(comp.get("columns"), list) else []
    columns = {c["name"] for c in declared if isinstance(c, dict) and isinstance(c.get("name"), str)}
    if pivot is not None:
        if "measures" in pivot and not _is_binding(pivot["measures"]):
            problem = "pivot.measure and pivot.measures are exclusive" if "measure" in pivot else (
                _pivot_measures_problem(pivot["measures"], columns))
            if problem is not None:
                _drop_nested(comp, pivot, "measures", INVALID_PROP_VALUE, problem, "pivot.measures", findings)
        if "measures" in pivot:
            for key in ("sort", "mutedRows"):
                if key in pivot:
                    _drop_nested(comp, pivot, key, INVALID_PROP_VALUE, f"pivot.{key} is ignored with pivot.measures",
                                 f"pivot.{key}", findings)
        delta = pivot.get("delta")
        if "delta" in pivot and not _is_binding(delta):
            bad = not isinstance(delta, dict) or set(delta) - {"label", "higherIsBetter"}
            bad = bad or not isinstance(delta.get("label"), str) or len(delta["label"]) > 40
            bad = bad or not isinstance(delta.get("higherIsBetter", True), bool)
            if bad:
                _drop_nested(comp, pivot, "delta", INVALID_PROP_VALUE, "pivot.delta needs a label of at most 40 "
                             "characters and an optional boolean higherIsBetter", "pivot.delta", findings)
        if "measures" not in pivot and ("measure" not in pivot or "rows" not in pivot):
            why = "a pivot needs `rows` with `measure`, or `measures`; kept as sent"
            findings.append(_finding(INVALID_PROP_VALUE, f"DataTable (id={comp.get('id')!r}) pivot: {why}.",
                                     comp, "pivot", "kept"))
    if "totalColumn" in comp and not _is_binding(comp["totalColumn"]):
        if not isinstance(comp["totalColumn"], bool):
            _drop_nested(comp, comp, "totalColumn", INVALID_PROP_VALUE, "totalColumn must be a boolean",
                         "totalColumn", findings)
        elif comp.get("variant") != "pivot":
            _drop_nested(comp, comp, "totalColumn", INVALID_PROP_VALUE, "totalColumn needs variant 'pivot'",
                         "totalColumn", findings)
    if "compare" in comp and not _is_binding(comp["compare"]):
        problem = "compare needs variant 'compare'" if comp.get("variant") != "compare" else (
            _compare_problem(comp["compare"], columns))
        if problem is not None:
            _drop_nested(comp, comp, "compare", INVALID_PROP_VALUE, problem, "compare", findings)
    if comp.get("variant") == "compare" and "compare" not in comp:
        _drop_nested(comp, comp, "variant", INVALID_PROP_VALUE, "variant 'compare' needs a compare object",
                     "variant", findings)


def _strip_back_widget(comp: dict[str, Any], findings: list[_Finding]) -> None:
    """FEAT-983 D4: drop ``back.widget`` (soft UNKNOWN_PROP) while ``drill`` is closed."""
    interactions = comp.get("interactions")
    if not isinstance(interactions, dict):
        return
    for event, value in interactions.items():
        for action in value if isinstance(value, list) else [value]:
            call_obj = action.get("functionCall") if isinstance(action, dict) else None
            args = call_obj.get("args") if isinstance(call_obj, dict) else None
            if not (isinstance(call_obj, dict) and call_obj.get("call") == "back" and isinstance(args, dict)):
                continue
            if "widget" not in args:
                continue
            args.pop("widget")
            findings.append(
                _finding(
                    UNKNOWN_PROP,
                    f"Component {comp.get('component')!r} (id={comp.get('id')!r}): `back.widget` needs the "
                    "drill feature, which is not available in this version; dropped (`back` closes the top overlay).",
                    comp,
                    f"interactions.{event}.widget",
                    "dropped",
                )
            )


def _check_props(comp: dict[str, Any], name: str, resolved: str, findings: list[_Finding]) -> None:
    entry = _CATALOG.get((resolved, name))
    if entry is None or not entry.definition.schema_:
        return
    schema = offered_schema(name, entry.definition.schema_)
    props: Mapping[str, Any] = schema.get("properties") or {}
    required = set(schema.get("required") or [])

    for key in list(comp):
        if key in COMMON_PROPS or key in props or key == "interactions":
            continue
        close = difflib.get_close_matches(key, list(props), n=1)
        hint = f" Did you mean '{close[0]}'?" if close else ""
        comp.pop(key)
        findings.append(
            _finding(
                UNKNOWN_PROP,
                f"Component {name!r} (id={comp.get('id')!r}) has unknown prop {key!r}.{hint} "
                f"Allowed props: {_allowed_listing(props)}",
                comp,
                key,
                "dropped",
            )
        )

    for key, prop_schema in props.items():
        if key not in comp or _is_binding(comp[key]):
            continue
        value = comp[key]
        literals = _violates_enum(prop_schema, value)
        if literals is not None:
            shown = ", ".join(repr(x) for x in literals)
            if key in required:
                action = "kept"
            else:
                comp.pop(key)
                action = "dropped"
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"{name}.{key} has value {value!r}; allowed values: {shown}.",
                    comp,
                    key,
                    action,
                )
            )
            continue
        if key == "thresholds":
            problem = _thresholds_problem(value)
            if problem:
                comp.pop(key)
                findings.append(_finding(INVALID_PROP_VALUE, f"{name}.thresholds: {problem}.", comp, key, "dropped"))
        elif key == "groupBy" and isinstance(value, list) and len(value) > max_group_levels():
            limit = max_group_levels()
            comp[key] = value[:limit]
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"{name}.groupBy has {len(value)} levels; at most {limit} are supported. It was truncated.",
                    comp,
                    key,
                    "truncated",
                )
            )
        elif key == "formats" and isinstance(value, dict):
            for column, fmt in list(value.items()):
                if (
                    isinstance(fmt, dict)
                    and fmt.get("kind") == "indicator"
                    and _ix.GROUPED_INTERACTIONS not in _ix.ENABLED_FEATURES
                ):
                    value.pop(column)
                    findings.append(
                        _finding(
                            INVALID_PROP_VALUE,
                            f"{name}.formats[{column!r}]: the 'indicator' format is not offered yet.",
                            comp,
                            f"formats.{column}",
                            "dropped",
                        )
                    )
                elif isinstance(fmt, dict) and fmt.get("kind") == "threshold":
                    problem = _thresholds_problem(fmt.get("thresholds"))
                    if problem:
                        value.pop(column)
                        findings.append(
                            _finding(
                                INVALID_PROP_VALUE,
                                f"{name}.formats[{column!r}]: {problem}.",
                                comp,
                                f"formats.{column}",
                                "dropped",
                            )
                        )
    if name == "FilterBar":
        _check_filter_items(comp, schema, findings)
    elif name == "DataTable":
        _check_column_date_format(comp, findings)
        _check_share_of(comp, findings)
        _check_measures(comp, findings)
        _check_pivot_gate(comp, findings)
        _check_report_table(comp, findings)
        _check_pivot_v2(comp, findings)
        _check_head_props(comp, findings)
    elif name == "Chart":
        _check_chart_parity(comp, findings)
        _check_dashboard_props(comp, name, findings)
        _check_thermometer_targets(comp, findings)
        _check_category_tiles(comp, findings)
        _check_head_props(comp, findings)
    elif name in ("InfoCard", "Section"):
        _check_head_props(comp, findings)
    elif name == "KPICard":
        _check_dashboard_props(comp, name, findings)
    elif name == "Narrative":
        from parrot.outputs.a2ui.catalog.parrot.narrative import _check_narrative  # local: import cycle

        _check_narrative(comp, findings)
    _check_caps(name, comp, findings)


def _check_text_extensions(comp: dict[str, Any], findings: list[_Finding]) -> None:
    metadata = comp.get("metadata")
    extensions = metadata.get("extensions") if isinstance(metadata, dict) else None
    if not isinstance(extensions, dict):
        return
    for key in [k for k in extensions if isinstance(k, str) and k.startswith("parrot_")]:
        value = extensions[key]
        if key == "parrot_role":
            allowed = value == "callout"
        else:
            allowed = key in _TEXT_ALLOWED_EXTENSIONS
        if not allowed:
            extensions.pop(key)
            findings.append(
                _finding(
                    UNKNOWN_EXTENSION,
                    f"Text (id={comp.get('id')!r}) may only carry metadata.extensions "
                    f"parrot_role='callout', parrot_tone and parrot_optional; {key!r} was removed.",
                    comp,
                    f"metadata.extensions.{key}",
                    "dropped",
                )
            )
        elif key == "parrot_tone" and not _is_binding(value) and value not in _TEXT_TONES:
            extensions.pop(key)
            findings.append(
                _finding(
                    INVALID_PROP_VALUE,
                    f"Text parrot_tone {value!r} is not one of {', '.join(_TEXT_TONES)}.",
                    comp,
                    "metadata.extensions.parrot_tone",
                    "dropped",
                )
            )


def _analyze(
    component: Component | Mapping[str, Any],
    *,
    origin: ProducerOrigin,
    surface_catalog_id: str | None,
    check_origin_rules: bool = True,
) -> tuple[dict[str, Any], list[_Finding]]:
    """Analyze one component; return its cleaned dict copy and the findings (input is never mutated)."""
    comp = copy.deepcopy(_to_dict(component))
    findings: list[_Finding] = []
    name = comp.get("component")
    try:
        resolved = resolve_catalog(comp.get("catalogId") or comp.get("catalog_id"), surface_catalog_id)
    except CatalogValidationError:
        return comp, findings  # unresolved catalog: its structural error stays, nothing is stripped
    if (
        check_origin_rules
        and origin is ProducerOrigin.LLM
        and name == "Text"
        and resolved in (BASIC_CATALOG_ID, DEFAULT_CATALOG_ID)
    ):
        _check_text_extensions(comp, findings)
    if resolved == DEFAULT_CATALOG_ID and "drill" not in _ix.ENABLED_FEATURES:
        _strip_back_widget(comp, findings)
    if resolved == DEFAULT_CATALOG_ID and not _ix._gate_open(_ix.DASHBOARD_PARITY):
        _strip_overlay_extras(comp, findings)
    if resolved == DEFAULT_CATALOG_ID and name in STRIP_COMPONENTS:
        _check_props(comp, name, resolved, findings)
    if resolved == DEFAULT_CATALOG_ID and name == "Map":
        # Map is not in STRIP_COMPONENTS (D18: its INSTRUCTIONS are not in step), so its layer fields are checked here.
        _check_map_layers(comp, findings)
    return comp, findings


# ---------------------------------------------------------------------------
# Interactions, aggregate and overlay chains (hard findings)
# ---------------------------------------------------------------------------

#: Component types each reaction argument may name (spec: target-type table).
_TARGET_TYPES: Final[dict[tuple[str, str], frozenset[str] | None]] = {
    ("setFilter", "targets"): frozenset({"Chart", "DataTable", "KPICard", "Map", "PhotoGallery"}),
    ("drillInto", "widget"): frozenset({"Chart"}),
    ("back", "widget"): frozenset({"Chart"}),
    ("selectTab", "tabs"): frozenset({"Tabs"}),
    ("openOverlay", "contentId"): None,  # any component
}
_AGGREGATE_FNS: Final[tuple[str, ...]] = ("sum", "count", "avg", "min", "max", "countDistinct")
_AGGREGATE_SOURCES: Final[frozenset[str]] = frozenset({"DataTable", "Chart"})


#: Findings about relations between components: re-checked for unchanged components on a partial update.
_CROSS_COMPONENT_CODES: Final[frozenset[str]] = frozenset(
    {
        INTERACTION_TARGET_DANGLING,
        INTERACTION_TARGET_TYPE,
        AGGREGATE_SOURCE_DANGLING,
        FILTER_TARGET_UNKNOWN,
        TAB_INDEX_OUT_OF_RANGE,
        DRILL_INVALID,
    }
)
_FILTER_TARGET_TYPES: Final[frozenset[str]] = frozenset({"Chart", "DataTable", "KPICard", "Map", "PhotoGallery"})


def _hard(code: str, message: str, path: str | None) -> dict[str, Any]:
    return {"code": code, "message": message, "path": path, "severity": "hard"}


def _available_text() -> str:
    shipped = sorted(shipped_reactions())
    return f"Available reactions: {', '.join(shipped)}." if shipped else "No reactions are available in this version."


def _emitted_events(name: str) -> list[str]:
    """Events ``name`` emits in the enabled phase."""
    events = EVENT_REACTIONS.get(name) or {}
    return sorted(e for e in events if EVENT_FEATURE.get((name, e)) in _ix.ENABLED_FEATURES)


def _variant_problem(comp: dict[str, Any], event: str, *, allow_tiles: bool = True) -> str | None:
    """Why ``comp`` does not emit ``event`` (chart type/variant, table variant), else ``None``.

    FEAT-1091: ``variant: "tiles"`` emits ``pointClick`` only (never ``blankClick``) and never drills
    (``allow_tiles=False`` from the drill check).
    FEAT-1095: ``variant: "split"`` mirrors ``tiles`` behind ``split-click`` (``pointClick`` only, never
    ``blankClick`` or drill).
    """
    name = comp.get("component")
    if name == "Chart":
        ctype = comp.get("type")
        if not isinstance(ctype, str):
            return "the chart `type` must be a literal string for an interactive chart"
        if ctype not in POINT_CLICK_CHART_TYPES:
            return f"a {ctype!r} chart emits no clicks (clickable: {', '.join(sorted(POINT_CLICK_CHART_TYPES))})"
        tiles_click = (
            allow_tiles
            and event == "pointClick"
            and comp.get("variant") == "tiles"
            and _ix._gate_open(_ix.CATEGORY_TILES)
        )
        split_click = (
            allow_tiles and event == "pointClick" and comp.get("variant") == "split" and _ix._gate_open(_ix.SPLIT_CLICK)
        )
        if comp.get("variant") is not None and not (tiles_click or split_click):
            return f"a chart with variant {comp.get('variant')!r} emits no clicks"
    elif name == "DataTable" and event == "rowClick":
        variant = comp.get("variant")
        grouped_ok = variant == "grouped" and _ix.GROUPED_INTERACTIONS in _ix.ENABLED_FEATURES
        pivot = comp.get("pivot") if isinstance(comp.get("pivot"), dict) else {}
        pivot_ok = variant == "pivot" and _ix._gate_open(_ix.DASHBOARD_PARITY) and "measures" not in pivot
        if variant in ("grouped", "pivot", "compare") and not (grouped_ok or pivot_ok):
            return f"a {variant!r} table emits no rowClick in this version"
        if comp.get("truncated") or comp.get("totalRows") is not None:
            return "a server-paged or capped table (`truncated`/`totalRows`) emits no rowClick"
    return None


def _check_drill(comp: dict[str, Any]) -> list[dict[str, Any]]:
    """FEAT-983 D3 (drill open): well-formed levels, ``x == levels[0]``, clickable type and no variant."""
    owner = str(comp.get("id"))
    drill = comp.get("drill")
    where = f"Chart {owner!r}: drill"
    if _is_binding(drill):
        return [_hard(DRILL_INVALID, f"{where} must be a literal object, not a binding.", owner)]
    errors = sorted(
        jsonschema.Draft202012Validator(_ix.DRILL_SCHEMA).iter_errors(drill),
        key=lambda e: [str(p) for p in e.path],
    )
    if errors:
        detail = "; ".join(f"{'/'.join(str(p) for p in e.path) or 'drill'}: {e.message[:120]}" for e in errors[:3])
        return [_hard(DRILL_INVALID, f"{where} is invalid ({detail}). levels: 2-4 unique column names.", owner)]
    issues: list[dict[str, Any]] = []
    levels = drill["levels"]
    if comp.get("x") != levels[0]:
        issues.append(
            _hard(
                DRILL_INVALID,
                f"{where}.levels[0] must equal the chart `x` (got x={comp.get('x')!r}, levels[0]={levels[0]!r}).",
                owner,
            )
        )
    problem = _variant_problem(comp, "pointClick", allow_tiles=False)
    if problem:
        issues.append(_hard(DRILL_INVALID, f"{where} needs a chart that emits point clicks: {problem}.", owner))
    return issues


def _check_drill_targets(
    call: str,
    args: Mapping[str, Any],
    comp: dict[str, Any],
    by_id: Mapping[str, dict[str, Any]],
    *,
    owner: str,
) -> list[dict[str, Any]]:
    """FEAT-983 D3: ``drillInto.widget`` (default: the emitter) and ``back.widget`` must name a Chart with ``drill``."""
    if call == "drillInto":
        target_id = args.get("widget", owner)
    elif call == "back" and "widget" in args:
        target_id = args["widget"]
    else:
        return []
    if not isinstance(target_id, str):
        return []
    target = comp if target_id == owner else by_id.get(target_id)
    if target is None or target.get("component") != "Chart":
        return []  # dangling / wrong type: reported by _check_targets
    if target.get("drill") is None:
        return [
            _hard(
                DRILL_INVALID,
                f"{call} on {owner!r} targets chart {target_id!r}, which declares no `drill`.",
                owner,
            )
        ]
    return []


def _check_tab_index(
    args: Mapping[str, Any], by_id: Mapping[str, dict[str, Any]], *, owner: str
) -> list[dict[str, Any]]:
    """FEAT-983 D7: a literal ``selectTab.index`` must be below the target ``Tabs``' tab count."""
    index = args.get("index")
    tabs_id = args.get("tabs")
    target = by_id.get(tabs_id) if isinstance(tabs_id, str) else None
    if isinstance(index, bool) or not isinstance(index, int) or target is None or target.get("component") != "Tabs":
        return []
    tabs = target.get("tabs")
    if isinstance(tabs, list) and index >= len(tabs):
        return [
            _hard(
                TAB_INDEX_OUT_OF_RANGE,
                f"selectTab on {owner!r}: index {index} is out of range for Tabs {tabs_id!r} "
                f"({len(tabs)} tabs, valid 0-{len(tabs) - 1}).",
                owner,
            )
        ]
    return []


def _check_targets(
    call: str,
    args: Mapping[str, Any],
    by_id: Mapping[str, dict[str, Any]],
    *,
    complete: bool,
    owner: str,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for (fn, arg), allowed in _TARGET_TYPES.items():
        if fn != call or arg not in args:
            continue
        value = args[arg]
        ids = value if isinstance(value, list) else [value]
        for target in ids:
            if not isinstance(target, str):
                continue  # shape errors are INVALID_REACTION_ARGS
            found = by_id.get(target)
            if found is None:
                if complete:
                    issues.append(
                        _hard(
                            INTERACTION_TARGET_DANGLING,
                            f"{call}.{arg} on {owner!r} names component {target!r}, which does not exist.",
                            owner,
                        )
                    )
            elif allowed is not None and found.get("component") not in allowed:
                issues.append(
                    _hard(
                        INTERACTION_TARGET_TYPE,
                        f"{call}.{arg} on {owner!r} names {target!r}, a {found.get('component')!r}; "
                        f"it must be one of: {', '.join(sorted(allowed))}.",
                        owner,
                    )
                )
    return issues


def _check_action(
    action: Any,
    *,
    comp: dict[str, Any],
    event: str,
    by_id: Mapping[str, dict[str, Any]],
    origin: ProducerOrigin,
    incoming: bool,
    complete: bool,
) -> list[dict[str, Any]]:
    owner = str(comp.get("id"))
    where = f"{comp.get('component')}.{event} on {owner!r}"
    if not isinstance(action, dict):
        return [_hard(INVALID_REACTION_ARGS, f"{where}: an action must be an object with a functionCall.", owner)]
    if "event" in action:
        if origin is ProducerOrigin.LLM:
            if not incoming:
                return []
            return [
                _hard(
                    INTERACTION_EVENT_RESERVED,
                    f"{where}: `event` actions are reserved for the server lane; use a functionCall reaction. "
                    f"{_available_text()}",
                    owner,
                )
            ]
        try:
            Action.model_validate(action)
        except ValueError as exc:  # pydantic.ValidationError subclasses ValueError
            return [_hard(INVALID_REACTION_ARGS, f"{where}: malformed event action ({exc.__class__.__name__}).", owner)]
        return []  # well-formed server-lane payload: preserved, not dispatched as a reaction
    call_obj = action.get("functionCall")
    if not isinstance(call_obj, dict) or not isinstance(call_obj.get("call"), str):
        return [_hard(INVALID_REACTION_ARGS, f"{where}: an action needs functionCall.call.", owner)]
    extra_keys = set(call_obj) - {"call", "args", "catalogId"}
    if extra_keys:
        return [
            _hard(INVALID_REACTION_ARGS, f"{where}: functionCall has unknown keys {sorted(extra_keys)}.", owner)
        ]
    call = call_obj["call"]
    if call_obj.get("catalogId") not in (None, DEFAULT_CATALOG_ID):
        return [
            _hard(
                INVALID_REACTION_ARGS,
                f"{where}: functionCall.catalogId must be {DEFAULT_CATALOG_ID!r} when present.",
                owner,
            )
        ]
    shipped = shipped_reactions()
    if call not in DEFINED_REACTIONS:
        close = difflib.get_close_matches(call, sorted(shipped), n=1)
        hint = f" Did you mean '{close[0]}'?" if close else ""
        return [_hard(UNKNOWN_REACTION, f"{where}: unknown reaction {call!r}.{hint} {_available_text()}", owner)]
    if call not in shipped:
        return [
            _hard(
                REACTION_NOT_YET_AVAILABLE,
                f"{where}: reaction {call!r} is not available in this version. {_available_text()}",
                owner,
            )
        ]
    allowed_here = EVENT_REACTIONS.get(str(comp.get("component")), {}).get(event, frozenset()) & shipped
    if call not in allowed_here:
        listing = ", ".join(sorted(allowed_here)) or "none"
        return [
            _hard(
                REACTION_NOT_ALLOWED_ON_EVENT,
                f"{where}: reaction {call!r} cannot respond to {event}. Allowed here: {listing}.",
                owner,
            )
        ]
    args = call_obj.get("args")
    args = {} if args is None else args
    if not isinstance(args, dict):
        return [_hard(INVALID_REACTION_ARGS, f"{where}: {call}.args must be an object.", owner)]
    if call == "back" and "drill" not in _ix.ENABLED_FEATURES:
        args = {k: v for k, v in args.items() if k != "widget"}  # soft-dropped by _strip_back_widget (FEAT-983 D4)
    if call == "openOverlay" and not _ix._gate_open(_ix.DASHBOARD_PARITY):
        args = {k: v for k, v in args.items() if k not in _ix._DASHBOARD_OVERLAY_ARGS}  # soft-dropped (FEAT-985 D17)
    errors = sorted(
        jsonschema.Draft202012Validator(offered_reaction_args(call)).iter_errors(args),
        key=lambda e: [str(p) for p in e.path],
    )
    if errors:
        detail = "; ".join(
            f"{'/'.join(str(p) for p in e.path) or 'args'}: {e.message[:120]}" for e in errors[:3]
        )
        return [_hard(INVALID_REACTION_ARGS, f"{where}: invalid {call} arguments ({detail}).", owner)]
    targets = _check_targets(call, args, by_id, complete=complete, owner=owner)
    if call == "selectTab":
        targets = targets + _check_tab_index(args, by_id, owner=owner)
    if targets or "drill" not in _ix.ENABLED_FEATURES:
        return targets
    return _check_drill_targets(call, args, comp, by_id, owner=owner)


def _check_interactions(
    comp: dict[str, Any],
    by_id: Mapping[str, dict[str, Any]],
    *,
    origin: ProducerOrigin,
    incoming: bool,
    complete: bool,
    allow_interactions: bool,
) -> list[dict[str, Any]]:
    """Hard findings for ``comp['interactions']``."""
    interactions = comp.get("interactions")
    if interactions is None:
        return []
    owner = str(comp.get("id"))
    name = str(comp.get("component"))
    if not allow_interactions:
        if not incoming:
            return []
        return [
            _hard(
                INTERACTION_NOT_ALLOWED_INLINE,
                f"{name} {owner!r}: inline surfaces are static; remove `interactions`.",
                owner,
            )
        ]
    emitted = _emitted_events(name)
    if not emitted:
        return [
            _hard(
                INTERACTION_NOT_ALLOWED_ON_COMPONENT,
                f"{name} {owner!r} emits no interaction events in this version; remove `interactions`.",
                owner,
            )
        ]
    if not isinstance(interactions, dict):
        return [_hard(INVALID_REACTION_ARGS, f"{name} {owner!r}: `interactions` must be an object of events.", owner)]
    issues: list[dict[str, Any]] = []
    for event, value in interactions.items():
        if event not in emitted:
            issues.append(
                _hard(
                    REACTION_NOT_ALLOWED_ON_EVENT,
                    f"{name} {owner!r} does not emit {event!r}. Events it emits: {', '.join(emitted)}.",
                    owner,
                )
            )
            continue
        problem = _variant_problem(comp, event)
        if problem:
            issues.append(_hard(EVENT_NOT_EMITTED_BY_VARIANT, f"{name} {owner!r}: {problem}.", owner))
            continue
        actions = value if isinstance(value, list) else [value]
        if not 1 <= len(actions) <= MAX_ACTIONS_PER_EVENT:
            issues.append(
                _hard(
                    INVALID_REACTION_ARGS,
                    f"{name}.{event} on {owner!r}: use one action or 1-{MAX_ACTIONS_PER_EVENT} actions "
                    f"(got {len(actions)}).",
                    owner,
                )
            )
            continue
        for action in actions:
            issues.extend(
                _check_action(
                    action, comp=comp, event=event, by_id=by_id, origin=origin, incoming=incoming, complete=complete
                )
            )
    return issues


def _pointer_get(data: Any, pointer: str) -> tuple[bool, Any]:
    node = data
    for raw in pointer.lstrip("/").split("/") if pointer != "/" else []:
        key = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif isinstance(node, list) and key.isdigit() and int(key) < len(node):
            node = node[int(key)]
        else:
            return False, None
    return True, node


def _is_opted_in(bar: Mapping[str, Any]) -> bool:
    """FEAT-1078 §2 opted-in rule: a filter with ``control``/``optionsFrom``/``boundsFrom``/``default``, or the bar
    sets ``cascade``/``collapsible``/``targets``. ``summary`` alone is not a trigger."""
    filters = bar.get("filters")
    if isinstance(filters, list):
        for item in filters:
            if isinstance(item, dict) and any(k in item for k in ("control", "optionsFrom", "boundsFrom", "default")):
                return True
    return any(k in bar for k in ("cascade", "collapsible", "targets"))


def _target_issues(
    targets: Any, by_id: Mapping[str, dict[str, Any]], *, complete: bool, path: str
) -> list[dict[str, Any]]:
    """``FILTER_TARGET_UNKNOWN`` findings for a ``targets`` id list (dangling only when the state is complete)."""
    issues: list[dict[str, Any]] = []
    if not isinstance(targets, list):
        return issues
    for target in targets:
        if not isinstance(target, str):
            continue
        other = by_id.get(target)
        if other is None:
            if complete:
                issues.append(
                    _hard(FILTER_TARGET_UNKNOWN, f"FilterBar targets {target!r}, which is not a component of this surface.", path)
                )
        elif other.get("component") not in _FILTER_TARGET_TYPES:
            issues.append(
                _hard(
                    FILTER_TARGET_UNKNOWN,
                    f"FilterBar targets {target!r}, a {other.get('component')}; targets must be Chart, DataTable, "
                    "KPICard, Map or PhotoGallery components.",
                    path,
                )
            )
    return issues


def _check_filterbar(
    comp: dict[str, Any], by_id: Mapping[str, dict[str, Any]], *, complete: bool
) -> list[dict[str, Any]]:
    """Hard findings for one opted-in FilterBar with ``filterbar-v2`` enabled.

    Trust boundary: agent output — every value is type-checked before use; never raises.
    """
    from parrot.outputs.a2ui.catalog.parrot.filterbar import FILTER_CONTROLS  # local: avoids an import cycle

    owner = str(comp.get("id"))
    entry = _CATALOG.get((DEFAULT_CATALOG_ID, "FilterBar"))
    if entry is None:
        return []
    schema = offered_schema("FilterBar", entry.definition.schema_)
    item_schema = ((schema.get("properties") or {}).get("filters") or {}).get("items") or {}
    allowed = item_schema.get("properties") or {}
    validator = jsonschema.Draft202012Validator(item_schema)
    issues: list[dict[str, Any]] = []
    filters = comp.get("filters") if isinstance(comp.get("filters"), list) else []
    seen: dict[str, int] = {}
    date_ranges = 0
    for index, item in enumerate(filters):
        if not isinstance(item, dict):
            continue
        path = f"{owner}/filters.{index}"
        control = item.get("control")
        if isinstance(control, str) and control not in FILTER_CONTROLS:
            issues.append(
                _hard(
                    FILTER_CONTROL_UNKNOWN,
                    f"filters[{index}].control {control!r} is not one of: {', '.join(FILTER_CONTROLS)}.",
                    path,
                )
            )
            continue
        cleaned = {k: v for k, v in item.items() if k in allowed}  # soft before hard: unknown keys are never shape errors
        errors = sorted(validator.iter_errors(cleaned), key=lambda e: [str(p) for p in e.path])
        if errors:
            where = ".".join(str(p) for p in errors[0].path)
            prefix = f"filters[{index}]" + (f".{where}" if where else "")
            issues.append(_hard(FILTER_SHAPE_INVALID, f"{prefix}: {errors[0].message[:120]}", path))
        key = item.get("id") if control == "search" else item.get("column")
        if isinstance(key, str) and key:
            slot = f"{'id' if control == 'search' else 'column'}:{key}"
            if slot in seen:
                what = "id" if control == "search" else "column"
                issues.append(
                    _hard(
                        FILTER_KEY_DUPLICATE,
                        f"filters[{index}] repeats {what} {key!r} already used by filters[{seen[slot]}].",
                        path,
                    )
                )
            else:
                seen[slot] = index
        if control == "dateRange":
            date_ranges += 1
        if control == "search":
            issues.extend(_target_issues(item.get("targets"), by_id, complete=complete, path=path))
    if date_ranges > 1:
        issues.append(
            _hard(FILTERBAR_DATE_RANGE_DUPLICATE, f"FilterBar has {date_ranges} dateRange filters; at most one.", owner)
        )
    issues.extend(_target_issues(comp.get("targets"), by_id, complete=complete, path=owner))
    return issues


def _check_aggregate(
    comp: dict[str, Any],
    by_id: Mapping[str, dict[str, Any]],
    data_model: Mapping[str, Any] | None,
    *,
    complete: bool,
) -> list[dict[str, Any]]:
    """Hard findings for ``KPICard.aggregate`` (D22)."""
    aggregate = comp.get("aggregate")
    owner = str(comp.get("id"))
    if aggregate is None:
        return []
    if not isinstance(aggregate, dict):
        return [_hard(AGGREGATE_INVALID, f"KPICard {owner!r}: `aggregate` must be an object {{source, column, fn}}.", owner)]
    missing = [k for k in ("source", "column", "fn") if k not in aggregate]
    if missing:
        return [_hard(AGGREGATE_INVALID, f"KPICard {owner!r}: aggregate lacks {', '.join(missing)}.", owner)]
    if aggregate["fn"] not in _AGGREGATE_FNS:
        return [
            _hard(
                AGGREGATE_INVALID,
                f"KPICard {owner!r}: aggregate.fn {aggregate['fn']!r} must be one of {', '.join(_AGGREGATE_FNS)}.",
                owner,
            )
        ]
    if not isinstance(aggregate["column"], str) or not isinstance(aggregate["source"], str):
        return [_hard(AGGREGATE_INVALID, f"KPICard {owner!r}: aggregate.source and aggregate.column must be strings.", owner)]
    source = aggregate["source"]
    if source.startswith("/"):
        if data_model is None:
            return [
                {
                    "code": VALIDATION_CONTEXT_INCOMPLETE,
                    "message": f"KPICard {owner!r}: aggregate.source path {source!r} could not be checked (no data model).",
                    "path": owner,
                    "severity": "diagnostic",
                }
            ]
        found, rows = _pointer_get(data_model, source)
        if not found or not isinstance(rows, list):
            return [
                _hard(
                    AGGREGATE_SOURCE_DANGLING,
                    f"KPICard {owner!r}: aggregate.source path {source!r} is not a row array in the data model.",
                    owner,
                )
            ]
        return []
    target = by_id.get(source)
    if target is None:
        if not complete:
            return []
        return [
            _hard(
                AGGREGATE_SOURCE_DANGLING,
                f"KPICard {owner!r}: aggregate.source {source!r} is not a component of this surface.",
                owner,
            )
        ]
    if target.get("component") not in _AGGREGATE_SOURCES:
        return [
            _hard(
                AGGREGATE_SOURCE_DANGLING,
                f"KPICard {owner!r}: aggregate.source {source!r} is a {target.get('component')!r}; "
                "it must be a DataTable or Chart.",
                owner,
            )
        ]
    return []


def _check_head_meta_source(
    comp: dict[str, Any], by_id: Mapping[str, dict[str, Any]], *, complete: bool, severity: str
) -> list[dict[str, Any]]:
    """FEAT-1095: a head ``meta.aggregate.source`` that is a component id must name a Chart or DataTable here.

    A ``/path`` source is a data-model pointer and is not checked here; on a partial update without the surface's
    existing components (``complete`` false) an unknown id is not reported. Cosmetic: ``soft`` unless props raise.
    """
    meta = comp.get("meta")
    aggregate = meta.get("aggregate") if isinstance(meta, dict) else None
    source = aggregate.get("source") if isinstance(aggregate, dict) else None
    if not isinstance(source, str) or not source or source.startswith("/"):
        return []
    owner = str(comp.get("id"))
    target = by_id.get(source)
    if target is None and not complete:
        return []
    if target is None or target.get("component") not in _AGGREGATE_SOURCES:
        return [
            {
                "code": INVALID_PROP_VALUE,
                "message": f"{comp.get('component')} {owner!r}: meta.aggregate.source {source!r} must be a Chart or "
                "DataTable of this surface (or a '/path').",
                "path": f"{owner}.meta",
                "severity": severity,
            }
        ]
    return []


def overlay_chain_issues(components: Sequence[Component]) -> list[dict[str, Any]]:
    """Longest ``openOverlay.contentId`` chain through component subtrees (D7).

    A chain is a content id opened from a component, whose subtree (walked through
    :func:`component_refs`, so ``Tabs`` and ``Modal`` count) holds a component that
    opens another content id, and so on. More than :data:`MAX_OVERLAY_DEPTH` levels is
    ``OVERLAY_DEPTH_EXCEEDED``; re-opening a content id already on the chain is
    ``OVERLAY_CYCLE``.
    """
    by_id = {c.id: c for c in components}
    own_opens: dict[str, list[str]] = {}
    for c in components:
        interactions = (c.model_extra or {}).get("interactions")
        found: list[str] = []
        if isinstance(interactions, dict):
            for value in interactions.values():
                for action in value if isinstance(value, list) else [value]:
                    fc = action.get("functionCall") if isinstance(action, dict) else None
                    if isinstance(fc, dict) and fc.get("call") == "openOverlay":
                        cid = (fc.get("args") or {}).get("contentId")
                        if isinstance(cid, str):
                            found.append(cid)
        if found:
            own_opens[c.id] = found

    def subtree_opens(root: str) -> list[str]:
        seen: set[str] = set()
        stack = [root]
        out: list[str] = []
        while stack:
            cid = stack.pop()
            if cid in seen or cid not in by_id:
                continue
            seen.add(cid)
            out.extend(own_opens.get(cid, []))
            stack.extend(component_refs(by_id[cid]))
        return out

    issues: list[dict[str, Any]] = []
    reported: set[tuple[str, str]] = set()

    def walk(content: str, chain: list[str]) -> None:
        if content in chain:
            key = (OVERLAY_CYCLE, content)
            if key not in reported:
                reported.add(key)
                issues.append(
                    _hard(OVERLAY_CYCLE, f"openOverlay chain {' -> '.join([*chain, content])} re-opens {content!r}.", content)
                )
            return
        if len(chain) + 1 > MAX_OVERLAY_DEPTH:
            key = (OVERLAY_DEPTH_EXCEEDED, content)
            if key not in reported:
                reported.add(key)
                issues.append(
                    _hard(
                        OVERLAY_DEPTH_EXCEEDED,
                        f"openOverlay chain {' -> '.join([*chain, content])} is deeper than {MAX_OVERLAY_DEPTH} levels; "
                        "show the detail in the page instead.",
                        content,
                    )
                )
            return
        for nxt in subtree_opens(content):
            walk(nxt, [*chain, content])

    for _opener, contents in own_opens.items():
        for content in contents:
            if content in by_id:
                walk(content, [])
    return issues


def _merged_view(
    components: Sequence[Component],
    existing_components: Mapping[str, Component] | None,
) -> tuple[list[Component], set[str]]:
    """Overlay ``components`` on the trusted snapshot without mutating either input.

    Returns:
        ``(merged, incoming_ids)``. Without a snapshot the merged view is just the patch.
    """
    incoming_ids = {c.id for c in components}
    if existing_components is None:
        return list(components), incoming_ids
    merged: dict[str, Component] = dict(existing_components)
    for c in components:
        merged[c.id] = c
    return list(merged.values()), incoming_ids


def validate_components(
    components: Sequence[Component],
    *,
    origin: ProducerOrigin,
    surface_catalog_id: str | None,
    is_update: bool = False,
    existing_components: Mapping[str, Component] | None = None,
    props_mode: Literal["report", "raise"] = "report",
    allow_interactions: bool = True,
    data_model: Mapping[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Check props, interactions and aggregates of ``components``; return every issue (never logs).

    Args:
        components: The proposed (or patch) components.
        origin: Who authored them; the ``Text`` extension allow-list binds ``LLM`` only.
        surface_catalog_id: The surface's default catalog id.
        is_update: Whether ``components`` is a partial ``UpdateComponents`` patch.
        existing_components: Trusted id->component snapshot of the surface (requires ``is_update``).
        props_mode: ``"report"`` keeps cosmetic findings ``soft``; ``"raise"`` marks them ``hard``.
            Diagnostics are never upgraded.
        allow_interactions: ``False`` (inline surfaces) rejects ``interactions`` on incoming components.
        data_model: The envelope's data model, when it carries one (checks ``aggregate.source`` paths).

    Returns:
        Issues ``{code, message, path, severity}``.

    Raises:
        ValueError: If ``existing_components`` is given without ``is_update=True``.
    """
    if existing_components is not None and not is_update:
        raise ValueError("existing_components requires is_update=True")
    issues: list[dict[str, Any]] = []
    if is_update and existing_components is None:
        issues.append(
            {
                "code": VALIDATION_CONTEXT_INCOMPLETE,
                "message": (
                    "Partial update validated without the surface's existing components: whole-surface "
                    "structure, targets outside the patch and cross-update overlay chains were not verified."
                ),
                "path": None,
                "severity": "diagnostic",
            }
        )
    merged, incoming_ids = _merged_view(components, existing_components)
    soft_severity = "hard" if props_mode == "raise" else "soft"
    complete = not (is_update and existing_components is None)
    dicts = {c.id: _to_dict(c) for c in merged}
    for comp in merged:
        is_incoming = comp.id in incoming_ids
        _, findings = _analyze(
            comp,
            origin=origin,
            surface_catalog_id=surface_catalog_id,
            check_origin_rules=is_incoming,
        )
        for f in findings if is_incoming else ():  # trusted existing state is never retroactively rejected
            issues.append(
                {
                    "code": f["code"],
                    "message": f["message"],
                    "path": f["path"],
                    "severity": soft_severity if f["code"] in _SOFT_CODES else "hard",
                }
            )
        data = dicts[comp.id]
        try:
            resolved = resolve_catalog(data.get("catalogId") or data.get("catalog_id"), surface_catalog_id)
        except CatalogValidationError:
            continue  # unresolved catalog: its structural error stays
        if resolved not in (DEFAULT_CATALOG_ID, BASIC_CATALOG_ID):
            continue
        found = _check_interactions(
            data,
            dicts,
            origin=origin,
            incoming=is_incoming,
            complete=complete,
            allow_interactions=allow_interactions,
        )
        if data.get("component") == "Chart" and "drill" in data and "drill" in _ix.ENABLED_FEATURES:
            found = found + _check_drill(data)
        if data.get("component") == "KPICard" and "cross-filter" in _ix.ENABLED_FEATURES:
            found = found + _check_aggregate(data, dicts, data_model, complete=complete)
        if "meta" in data and _ix._gate_open(_ix.HEAD_META):
            found = found + _check_head_meta_source(data, dicts, complete=complete, severity=soft_severity)
        if (
            data.get("component") == "FilterBar"
            and _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES
            and _is_opted_in(data)
        ):
            found = found + _check_filterbar(data, dicts, complete=complete)
        if not is_incoming:  # unchanged components: only cross-component facts a patch can break
            found = [i for i in found if i["code"] in _CROSS_COMPONENT_CODES]
        issues.extend(found)
    if "openOverlay" in shipped_reactions():
        issues.extend(overlay_chain_issues(merged))
    return issues


def strip_unknown_props(
    components: Sequence[Component | dict[str, Any]],
    *,
    origin: ProducerOrigin,
    surface_catalog_id: str | None,
) -> tuple[list[Component | dict[str, Any]], list[dict[str, Any]]]:
    """Repair cosmetic findings instead of raising (D18).

    Acts only on :data:`STRIP_COMPONENTS` (plus the LLM-origin ``Text`` extension
    rule). Unknown props, out-of-enum literals, inverted thresholds and unknown
    ``Text`` extensions are dropped; over-long strings and ``groupBy`` are
    truncated. ``interactions`` is never touched, except ``back.widget`` while ``drill`` is closed (FEAT-983 D4);
    structural fields and bindings are never touched
    and the inputs are never mutated.

    Returns:
        ``(components, warnings)`` where each warning is
        ``{code, component, path, prop, action}``.
    """
    out: list[Component | dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for original in components:
        cleaned, findings = _analyze(original, origin=origin, surface_catalog_id=surface_catalog_id)
        if not findings:
            out.append(original)
            continue
        for f in findings:
            warnings.append({k: f[k] for k in ("code", "component", "path", "prop", "action")})
        out.append(Component.model_validate(cleaned) if isinstance(original, Component) else cleaned)
    return out, warnings
