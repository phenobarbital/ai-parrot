"""A2UI ``FilterBar`` catalog component (Module 5, FEAT-493 TASK-2715 — net-new).

The ONE net-new catalog vocabulary this feature adds — "a bar of filters
over this surface's data model". Nothing in the 8 pre-existing Parrot
composites expresses this. Display-only (``requires_actions=False``): a
``FilterBar`` declares available filters and each one's options; it carries
no client-side state of its own in v1 (TASK-2716 adds the interactive
multiselect behaviour on top of this vocabulary, on JS-capable surfaces
only — JS-less surfaces degrade to a static summary, see
``a2ui_renderers/ssr_html.py``).

Each declared filter lowers to a Basic Catalog ``ChoicePicker`` primitive,
tagged ``parrot_role: "filter"`` + ``parrot_filter_column`` (the data-model
column it applies to) so renderers can recognise a filter without needing
to know this composite's own schema. A filter with exactly ONE declared
option is lowered with that option pre-selected (``value``) — an
unambiguous single choice; a filter with zero or multiple options starts
unconstrained (``value: []``, meaning "all").
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, Final

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._interactions import FORMAT_RECIPE_SCHEMA
from parrot.outputs.a2ui.models import Component

#: Today's ``filters[]`` item, verbatim (offered while ``filterbar-v2`` is closed).
FILTERBAR_LEGACY_ITEM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "column": {
            "type": "string",
            "description": "The data-model column this filter applies to.",
        },
        "label": {"type": "string"},
        "options": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "value": {"type": "string"},
                },
                "required": ["label", "value"],
            },
        },
        "multiple": {"type": "boolean"},
        "param": {
            "type": "object",
            "description": (
                "Linked surfaces only: re-fetch data source `source` with QuerySource parameter "
                "`name` set to the selected value, instead of filtering rows locally."
            ),
            "properties": {"source": {"type": "string"}, "name": {"type": "string"}},
            "required": ["source", "name"],
            "additionalProperties": False,
        },
    },
    "required": ["column", "label", "options"],
}

FILTER_CONTROLS: Final[tuple[str, ...]] = ("chips", "select", "checkboxes", "toggle", "dateRange", "search")
FILTERBAR_V2_BAR_PROPS: Final[tuple[str, ...]] = ("cascade", "collapsible", "targets", "summary")

_SET_CONTROLS: Final[tuple[str, ...]] = ("chips", "select", "checkboxes")

_SOURCE_REF: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"source": {"type": "string"}, "column": {"type": "string"}},
    "description": "Derive from a row-complete source: `source` is a bare key, /data/<id> or /<key>/rows; {} infers it.",
}

_ISO_DATE: Final[dict[str, Any]] = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}


def _forbid(*keys: str) -> dict[str, Any]:
    """Return a sub-schema rejecting an item that carries any of ``keys``."""
    return {"not": {"anyOf": [{"required": [k]} for k in keys]}}


def _control_is(*controls: str) -> dict[str, Any]:
    """Return an ``if`` condition matching an item whose ``control`` is one of ``controls``."""
    return {"required": ["control"], "properties": {"control": {"enum": list(controls)}}}


_V2_ONLY_KEYS: Final[tuple[str, ...]] = (
    "control",
    "optionsFrom",
    "boundsFrom",
    "sort",
    "default",
    "counts",
    "value",
    "id",
    "columns",
    "formats",
    "placeholder",
    "targets",
)

_V2_ITEM_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["label"],
    "properties": {
        "column": {"type": "string", "description": "The data-model column this filter applies to."},
        "label": {"type": "string"},
        "options": FILTERBAR_LEGACY_ITEM_SCHEMA["properties"]["options"],
        "multiple": {"type": "boolean"},
        "param": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source"],
            "properties": {
                "source": {"type": "string"},
                "name": {"type": "string"},
                "from": {"type": "string"},
                "to": {"type": "string"},
            },
            "description": (
                "Linked surfaces only: re-fetch data source `source`. Set filters give `name` (the selected value); "
                "a dateRange gives `from` and `to` (QuerySource parameter names), never `name`."
            ),
        },
        "control": {"type": "string", "enum": list(FILTER_CONTROLS)},
        "optionsFrom": _SOURCE_REF,
        "boundsFrom": _SOURCE_REF,
        "sort": {"type": "string", "enum": ["auto", "alpha", "numeric", "chronological", "count", "none"]},
        "default": {},
        "counts": {"type": "boolean"},
        "value": {"type": "string"},
        "id": {"type": "string"},
        "columns": {"type": "array", "items": {"type": "string"}, "minItems": 1},
        "formats": {"type": "object", "additionalProperties": FORMAT_RECIPE_SCHEMA},
        "placeholder": {"type": "string"},
        "targets": {"type": "array", "items": {"type": "string"}},
    },
    "allOf": [
        {
            "if": {"not": {"required": ["control"]}},
            "then": {
                "required": ["column", "options"],
                "allOf": [_forbid(*_V2_ONLY_KEYS)],
                "properties": {"param": {"required": ["source", "name"], **_forbid("from", "to")}},
            },
        },
        {
            "if": _control_is(*_SET_CONTROLS),
            "then": {
                "required": ["column"],
                "oneOf": [{"required": ["options"]}, {"required": ["optionsFrom"]}],
                "allOf": [_forbid("value", "boundsFrom", "id", "columns", "formats", "placeholder", "targets")],
                "properties": {
                    "default": {"type": "array", "items": {"type": "string"}},
                    "param": {"required": ["source", "name"], **_forbid("from", "to")},
                },
            },
        },
        {
            "if": _control_is("toggle"),
            "then": {
                "required": ["column", "value"],
                "allOf": [_forbid("options", "optionsFrom", "multiple")],
                "properties": {"default": {"type": "boolean"}},
            },
        },
        {
            "if": _control_is("dateRange"),
            "then": {
                "required": ["column"],
                "allOf": [_forbid("options", "optionsFrom")],
                "properties": {
                    "default": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"from": _ISO_DATE, "to": _ISO_DATE},
                    },
                    "param": {"required": ["source", "from", "to"], **_forbid("name")},
                },
            },
        },
        {
            "if": _control_is("search"),
            "then": {
                "required": ["id", "columns"],
                "allOf": [_forbid("column", "options", "optionsFrom")],
            },
        },
    ],
}

FILTERBAR_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "filters": {"type": "array", "items": _V2_ITEM_SCHEMA},
        "cascade": {"type": "boolean"},
        "collapsible": {"type": "boolean"},
        "targets": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "boolean"},
    },
    "required": ["filters"],
}

FILTERBAR_INSTRUCTIONS = (
    "Use FilterBar to declare a bar of filters over this surface's data model. "
    "Provide `filters`: a list of `{column, label, options, multiple?}` — `column` "
    "is the data-model column the filter applies to, `options` is the list of "
    "`{label, value}` choices. Optional `title`. Display-only. "
    "On linked surfaces a filter may add `param: {source, name}` to re-fetch that data source "
    "with the selected value."
    "⟦filterbar-v2| Typed controls: set `control` to chips, select, checkboxes, toggle, dateRange or search. "
    "A set control (chips, select, checkboxes) gives `column` and exactly one of `options` (literal list) or "
    "`optionsFrom` (derive the list from a row-complete data source, never a chart's rows; `{}` infers it). "
    "A toggle gives `column` and `value`. One dateRange per bar: `column`, `boundsFrom`, and `param` "
    "{source, from, to} to re-fetch. A search gives `id` and `columns`, optional `placeholder` and `formats` "
    "(column -> {date} or {display}). Bar props: `cascade`, `collapsible`, `targets` (component ids), `summary`.⟧"
)


_V2_FILTER_KEYS: Final[tuple[str, ...]] = ("control", "optionsFrom", "boundsFrom", "default")


def _bar_opted_in(props: dict[str, Any]) -> bool:
    """Spec §2 opted-in rule (FEAT-1078): a v2 filter key, or `cascade`/`collapsible`/`targets` on the bar."""
    filters = props.get("filters") if isinstance(props.get("filters"), list) else []
    if any(isinstance(f, dict) and any(k in f for k in _V2_FILTER_KEYS) for f in filters):
        return True
    return any(k in props for k in ("cascade", "collapsible", "targets"))


def _lower_filter(
    *,
    column: str,
    label: str,
    options: list[dict[str, Any]],
    multiple: bool,
    node_id: str,
    param: dict[str, Any] | None = None,
    control: str | None = None,
    default: Any = None,
    descriptor: Mapping[str, Any] | None = None,
) -> BasicNode:
    """Lower one declared filter to a ``ChoicePicker`` primitive.

    Args:
        column: The data-model column this filter applies to.
        label: Human-readable filter label.
        options: The filter's declared ``{"label", "value"}`` choices.
        multiple: Whether more than one option may be selected at once.
        node_id: Deterministic id for this ``ChoicePicker`` node — derived
            from the parent component's own id, never minted with ``uuid``
            (the golden test lowers twice and compares byte-for-byte).
        param: Optional {"source", "name"} (FEAT-598) — lowered to parrot_param.
        control: The v2 ``control``; ``None`` for a legacy filter.
        default: The descriptor's ``default`` (a toggle is selected only when it is ``True``).
        descriptor: The filter dict, preserved as ``parrot_filter_descriptor`` when it carries any v2 key.

    Returns:
        A ``ChoicePicker`` :class:`BasicNode` carrying
        ``parrot_role: "filter"`` and ``parrot_filter_column: column``; byte-identical to the legacy
        lowering when ``control``, ``default`` and ``descriptor`` are all ``None``.
    """
    if control == "toggle":
        raw = descriptor.get("value") if descriptor is not None else None
        choice_options = [{"label": label, "value": raw if isinstance(raw, str) else ""}]
        # A toggle is on only when the descriptor says ``default: true``.
        value = [choice_options[0]["value"]] if default is True else []
    else:
        choice_options = [{"label": o.get("label", ""), "value": o.get("value", "")} for o in options]
        # Exactly one option -> unambiguous, pre-selected (legacy filters only); zero or multiple
        # options -> unconstrained ("all"). Explicit v2 controls always start unconstrained.
        value = [choice_options[0]["value"]] if control is None and len(choice_options) == 1 else []
    extensions: dict[str, Any] = {"parrot_role": "filter", "parrot_filter_column": column}
    if isinstance(param, dict) and param.get("source") and param.get("name"):
        extensions["parrot_param"] = {"source": param["source"], "name": param["name"]}
    if control is not None:
        extensions["parrot_filter_control"] = control
    if descriptor is not None:
        extensions["parrot_filter_descriptor"] = copy.deepcopy(dict(descriptor))
    return BasicNode(
        id=node_id,
        component="ChoicePicker",
        label=label,
        options=choice_options,
        value=value,
        variant="multipleSelection" if multiple else "mutuallyExclusive",
        metadata={"extensions": extensions},
    )


@register_component("FilterBar")
class FilterBarComponent:
    """The ``FilterBar`` catalog component (display-only)."""

    SCHEMA = FILTERBAR_SCHEMA
    INSTRUCTIONS = FILTERBAR_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower a FilterBar to a Basic Catalog ``Row`` of ``ChoicePicker`` filters."""
        props = component.model_extra or {}
        filters = props.get("filters") or []
        children = [
            _lower_filter(
                column=f.get("column", ""),
                label=f.get("label") or f.get("column", ""),
                options=f.get("options") or [],
                multiple=bool(f.get("multiple")),
                node_id=f"{component.id}-f{i}",
                param=f.get("param"),
                control=f.get("control") if isinstance(f.get("control"), str) else None,
                default=f.get("default"),
                descriptor=f if any(k in f for k in _V2_FILTER_KEYS) else None,
            )
            for i, f in enumerate(filters)
            if isinstance(f, dict)
        ]
        bar_ext: dict[str, Any] = {"parrot_variant": "filter-bar"}
        if _bar_opted_in(props):
            bar_ext["parrot_filterbar_props"] = copy.deepcopy({k: props[k] for k in FILTERBAR_V2_BAR_PROPS if k in props})
        return BasicNode(
            id=component.id,
            component="Row",
            children=children,
            metadata={"extensions": bar_ext},
        )
