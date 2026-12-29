"""A2UI ``DataTable`` catalog component (Module 5, FEAT-470 TASK-2539 — v1.0 lowering).

Schema vocabulary is derived from ``StructuredTableConfig``/``TableColumn``
(``parrot.models.outputs``) via :func:`derive_schema` (FEAT-473 G2): ``columns``
(name/type/title/format), ``totalRows``, ``truncated``, ``explanation``. The
INPUT-ONLY ``data`` array is replaced by a data-model binding. (Parity note:
the derived schema was already a superset of the prior hand-written one — no
new props to surface in ``lower()``/``INSTRUCTIONS`` for this component.)

v1.0 rows are a ``ChildTemplate`` (spec §2/§5): a single row-pattern
:class:`~parrot.outputs.a2ui.catalog.base.BasicNode` (one ``Text`` cell per
declared column, bound via a column-name-RELATIVE ``{"path": "<name>"}``)
materialized once per data-model row by the bake pass (TASK-2538), instead of
this module eagerly walking an already-resolved row list.
"""

from __future__ import annotations

from typing import Any

from parrot.models.outputs import StructuredTableConfig
from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema
from parrot.outputs.a2ui.catalog.parrot._interactions import (
    DATE_RECIPE_SCHEMA,
    TONE_THRESHOLDS_SCHEMA,
    interactions_schema,
)
from parrot.outputs.a2ui.models import ChildTemplate, Component

DATATABLE_SCHEMA: dict[str, Any] = derive_schema(
    StructuredTableConfig,
    binding_fields=("data",),
    required=("columns",),
)

# FEAT-527: presentation-only prop, hand-added — `StructuredTableConfig` (the
# frontend-agnostic STRUCTURED_TABLE renderer contract) intentionally carries
# no visual-style field, so this is NOT derived via `derive_schema`. Values
# mirror `parrot.models.infographic.TableStyle`.
# FEAT-967 (FEAT-1078 R3): column date display/search recipe; offered only with `filterbar-v2` (offered_schema).
DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["dateFormat"] = DATE_RECIPE_SCHEMA
# FEAT-1095: share-of-total column — the renderer computes row[base] / Σ base after filters; the total reads 100%.
DATATABLE_SCHEMA["$defs"]["TableColumn"]["properties"]["shareOf"] = {
    "type": "string",
    "description": (
        "Base column name: this column shows each row's share of that column's total (after filters); "
        "its total reads 100%."
    ),
}

DATATABLE_SCHEMA["properties"]["style"] = {
    "type": "string",
    "enum": ["default", "striped", "bordered", "compact", "comparison", "ledger"],
    "description": "Visual style variant (FEAT-527); `ledger` = navy-header ledger table.",
}

# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
DATATABLE_SCHEMA["properties"].update(head_props_schema())

# FEAT-980: client-side paging + row count, presentation-only (hand-added like `style`, D3-D5, D7: no default).
DATATABLE_SCHEMA["properties"]["pageSize"] = {
    "type": "integer",
    "minimum": 10,
    "maximum": 1000,
    "description": (
        "Client-side page size for a fully loaded table: shows the first N rows with Show more / Show all; "
        "the page resets on a filter change. Ignored when `totalRows`/`truncated` is set."
    ),
}
DATATABLE_SCHEMA["properties"]["showCount"] = {
    "type": "boolean",
    "default": False,
    "description": "Always show 'Showing N of M' (N on screen, M after filters). Implied by `pageSize`.",
}

# FEAT-950: report variants and interactions. SCHEMA keeps the full contract
# (`groupBy.maxItems` 4); `offered_schema` narrows it lazily (D16).
DATATABLE_SCHEMA["properties"].update(
    {
        "title": {"type": "string", "description": "Table title."},
        "variant": {
            "type": "string",
            "enum": ["grouped", "pivot", "formatted", "compare"],
            "description": "Report variants: grouped (nested subtotals), pivot, formatted (per-column `formats`).",
        },
        "groupBy": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": 4,
            "description": "Grouped variant; column names, levels outermost first.",
        },
        "measures": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["field", "aggregate"],
                "additionalProperties": False,
                "properties": {
                    "field": {"type": "string"},
                    "aggregate": {"enum": ["sum", "count", "avg", "min", "max", "ratio"]},
                    "decimals": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 4,
                        "description": "Display decimals of a ratio/avg measure (a ratio shown as a percentage).",
                    },
                    "label": {"type": "string"},
                    "numerator": {
                        "type": "string",
                        "description": "ratio only: column or measure field summed above the line.",
                    },
                    "denominator": {
                        "type": "string",
                        "description": "ratio only: column or measure field summed below the line.",
                    },
                },
            },
            "description": "One subtotal column per measure (grouped variant).",
        },
        "pivot": {
            "type": "object",
            "required": ["column"],
            "additionalProperties": False,
            "properties": {
                "rows": {"type": "string", "description": "Column providing the row labels."},
                "column": {"type": "string", "description": "Column providing the pivot headers."},
                "measure": {"type": "string", "description": "Column aggregated in each cell."},
                "aggregate": {"enum": ["sum", "count", "avg", "min", "max"]},
                "sort": {
                    "enum": ["total", "key-desc", "key-asc", "source"],
                    "description": "Row order: total (default, largest first), key-desc/key-asc, or source order.",
                },
                "mutedRows": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": "Row keys drawn muted, e.g. the prior year ['2025'].",
                },
                "measures": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "required": ["field", "label"],
                        "additionalProperties": False,
                        "properties": {
                            "field": {"type": "string"},
                            "label": {"type": "string"},
                            "format": {"enum": ["integer", "number", "percent", "currency"]},
                            "decimals": {"type": "integer", "minimum": 0, "maximum": 4},
                        },
                    },
                    "description": "Metrics as rows: one row per measure, columns from `column` (excludes `measure`).",
                },
                "delta": {
                    "type": "object",
                    "required": ["label"],
                    "additionalProperties": False,
                    "properties": {
                        "label": {"type": "string", "maxLength": 40},
                        "higherIsBetter": {"type": "boolean", "default": True},
                    },
                    "description": "Last column = last - first column, signed, coloured positive/negative.",
                },
            },
            "description": "Pivot variant definition.",
        },
        "formats": {
            "type": "object",
            "description": "Map of column name -> cell format.",
            "additionalProperties": {
                "oneOf": [
                    {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {
                            "kind": {"const": "badge"},
                            "tones": {"type": "object", "additionalProperties": {"type": "string"}},
                        },
                    },
                    {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {"kind": {"const": "bar"}, "max": {"type": "number"}},
                    },
                    {
                        "type": "object",
                        "required": ["kind", "thresholds"],
                        "additionalProperties": False,
                        "properties": {"kind": {"const": "threshold"}, "thresholds": TONE_THRESHOLDS_SCHEMA},
                    },
                    {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {"kind": {"const": "heat"}},
                    },
                    {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {
                            "kind": {"const": "indicator"},
                            "up": {"enum": ["good", "warn", "bad", "neutral"]},
                            "down": {"enum": ["good", "warn", "bad", "neutral"]},
                        },
                        "description": (
                            "▲ for a positive value, ▼ for a negative one; tone up=good, down=bad by default; "
                            "leaf rows only."
                        ),
                    },
                ]
            },
        },
        "groupSort": {
            "type": "object",
            "additionalProperties": False,
            "required": ["by"],
            "properties": {
                "by": {"type": "string", "description": "A measure `field`, or 'label' (default)."},
                "dir": {"enum": ["asc", "desc"], "description": "Default asc."},
            },
            "description": "Order of the top-level groups (default by label, asc); a header sort overrides it.",
        },
        "totalRow": {"type": "boolean", "description": "Draw the grand-total row (default true)."},
        "totalLabel": {"type": "string", "maxLength": 40, "description": "Label of the grand-total row."},
        "totalColumn": {"type": "boolean", "description": "Pivot: draw the Total column (default true)."},
        "compare": {
            "type": "object",
            "required": ["key", "column", "measures"],
            "additionalProperties": False,
            "properties": {
                "key": {"type": "string", "description": "Row identity column."},
                "column": {"type": "string", "description": "Period column; its distinct values feed the two selects."},
                "measures": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 6,
                    "items": {
                        "type": "object",
                        "required": ["field", "label"],
                        "additionalProperties": False,
                        "properties": {
                            "field": {"type": "string"},
                            "label": {"type": "string", "maxLength": 40},
                            "higherIsBetter": {"type": "boolean"},
                        },
                    },
                },
                "defaultA": {"type": "string"},
                "defaultB": {"type": "string"},
                "sort": {"enum": ["absDelta", "key"], "default": "absDelta"},
            },
            "description": "variant 'compare': periods A and B side by side with delta B - A per measure.",
        },
        "interactions": interactions_schema("DataTable", enabled_only=False),
    }
)

DATATABLE_INSTRUCTIONS = (
    "Use DataTable to present tabular rows. Declare `columns` (each with `name` and "
    'optional `type`/`title`/`format`). Bind rows with `data: {"path": "/pointer"}`. '
    "Set `totalRows`/`truncated` when the row set is capped. "
    "For a long, fully loaded table set `pageSize` (10-1000; Show more / Show all) and/or `showCount` "
    "(always show 'Showing N of M'); never with `totalRows`/`truncated`. Optional `style` "
    "(default/striped/bordered/compact/comparison/`ledger` navy-header ledger table), `title`. "
    "Report variants: `variant` grouped (with `groupBy` column names outermost first and `measures` "
    "[{field, aggregate, label?}] for subtotals), pivot (with `pivot` {rows, column, measure, aggregate?}) "
    "or formatted (with `formats`: column -> {kind: badge|bar|threshold|heat}; threshold takes "
    "{goodAt, warnAt, direction})."
    "⟦head-icon|`icon` ('prefix:name', e.g. 'tabler:table'): icon chip next to the title.⟧"
    "⟦head-meta|`meta` {template, aggregate?}: note next to the title, e.g. 'Top {shown} of {value}', with "
    "aggregate {column, fn: 'sum'}.⟧"
    "⟦ledger-share-total|With `style: 'ledger'`: `totalLabel` names the total row; a column with `shareOf: '<base>'` "
    "shows each row's share of the base column (after filters) and its total reads 100%.⟧"
    "⟦cross-filter+!overlays| `interactions` takes `rowClick` only; it is emitted by the flat grid "
    "and by `variant` formatted; ⟧"
    "⟦cross-filter+overlays| `interactions` takes `rowClick` and `cellClick` (/$event {row, column, value}: the "
    "clicked cell, e.g. to open a detail overlay for that column); both are emitted by the flat grid and by "
    "`variant` formatted; ⟧"
    "⟦cross-filter+!grouped-interactions|grouped and pivot emit nothing, nor does a server-paged or capped table "
    "(`truncated` or `totalRows` present).⟧"
    "⟦cross-filter+grouped-interactions|and by `variant` grouped (`/$event/row` holds only the group columns down to "
    "the clicked level on a group row, the whole row on a leaf row, so `/$event/row/region` works on both); "
    "pivot emits nothing, nor does a server-paged or capped table (`truncated` or `totalRows` present).⟧"
    "⟦grouped-interactions| A `formats` column may be {kind: 'indicator', up?, down?} (tone good|warn|bad|neutral; "
    "defaults up=good, down=bad): ▲ on a positive leaf value, ▼ on a negative one, blank on group and total rows.⟧"
    "⟦micro-charts| pivot `sort` ('key-desc' puts 2026 above 2025) and `mutedRows` (prior-year row muted); send "
    "months as ISO dates (2026-01-01) so columns run Jan..Dec.⟧"
    "⟦filterbar-v2| A column may set `dateFormat` (an M/D/YYYY-style recipe) for how its dates display and are searched.⟧"
    "⟦ratio-subtotals| A grouped measure may be {field, aggregate: 'ratio', numerator, denominator}: rows show "
    "their own `field`; subtotals and the total are Σnumerator / Σdenominator (margin %, % worked).⟧"
    "⟦report-parity| Measures take `decimals` (0-4; ratio/avg display). Grouped tables take `groupSort` {by: a "
    "measure `field` or 'label', dir}, `totalRow` (bool) and `totalLabel` (<= 40 chars).⟧"
    "⟦dashboard-parity| Pivots take `measures` (1-6 {field, label, format, decimals}, instead of `measure`; "
    "metrics become rows), `delta` {label}, `totalColumn`, and `totalRow`/`totalLabel`; a pivot emits rowClick "
    "only with `rows` and a single `measure`. `variant` 'compare' takes `compare` {key, column, measures "
    "[{field, label}], defaultA, defaultB, sort}.⟧"
    " Display-only."
)


@register_component("DataTable")
class DataTableComponent:
    """The ``DataTable`` catalog component (display-only, ``requires_actions=False``)."""

    SCHEMA = DATATABLE_SCHEMA
    INSTRUCTIONS = DATATABLE_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower a DataTable to a Basic Catalog ``Card`` tree with a row template."""
        props = component.model_extra or {}
        columns = props.get("columns") or []

        header_cells = [
            BasicNode(
                component="Text",
                text=col.get("title") or col.get("name", ""),
                metadata={"extensions": {"parrot_role": "column-header"}},
            )
            for col in columns
        ]

        top_children: list[BasicNode] = []
        title = props.get("title")
        if title is not None:
            top_children.append(
                BasicNode(component="Text", text=title, metadata={"extensions": {"parrot_role": "title"}})
            )
        top_children.append(
            BasicNode(
                component="Row",
                children=header_cells,
                metadata={"extensions": {"parrot_role": "header"}},
            )
        )

        data = props.get("data")
        table_path = data["path"] if isinstance(data, dict) and "path" in data else f"/tables/{component.id}"
        row_id = f"{component.id}-row"
        row_template = BasicNode(
            id=row_id,
            component="Row",
            children=[
                BasicNode(
                    component="Text",
                    text={"path": col["name"]},
                    metadata={"extensions": {"parrot_role": "cell"}},
                )
                for col in columns
                if col.get("name")
            ],
            metadata={"extensions": {"parrot_role": "row"}},
        )

        body_extensions: dict[str, Any] = {"parrot_role": "rows"}
        if "totalRows" in props:
            body_extensions["parrot_total_rows"] = props["totalRows"]
        if props.get("truncated"):
            body_extensions["parrot_truncated"] = True
        if props.get("style") is not None:
            body_extensions["parrot_style"] = props["style"]

        top_children.append(
            BasicNode(
                component="Column",
                children=ChildTemplate(componentId=row_id, path=table_path),
                template_source=row_template,
                metadata={"extensions": body_extensions},
            )
        )

        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=top_children),
            metadata={"extensions": {"parrot_variant": "table", "parrot_component_id": component.id}},
        )
