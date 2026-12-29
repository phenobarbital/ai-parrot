"""A2UI ``Chart`` catalog component (Module 5, FEAT-470 TASK-2539 — v1.0 lowering).

Schema vocabulary is derived from ``StructuredChartConfig``
(``parrot.models.outputs`` — FEAT-218/221) via :func:`derive_schema`
(FEAT-473 G2 — schema parity by construction): every config field is a
``CHART_SCHEMA`` property, by construction. The Pydantic class is NOT
imported into the wire format; only its field vocabulary is mirrored into
the JSON Schema.

In A2UI v1.0 the config's INPUT-ONLY ``data`` array is replaced by a data-model
binding: rows are bound via a ``{"path": "/pointer"}`` expression, resolved in
the bake pass. ECharts option-building is renderer-side (satellite) — the
lowered tree here contains only Basic Catalog primitives.
"""

from __future__ import annotations

from typing import Any

from parrot.models.outputs import StructuredChartConfig
from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._derive import derive_schema
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema
from parrot.outputs.a2ui.catalog.parrot._interactions import DRILL_SCHEMA, interactions_schema
from parrot.outputs.a2ui.models import Component

CHART_SCHEMA: dict[str, Any] = derive_schema(
    StructuredChartConfig,
    binding_fields=("data",),
    required=("type", "x", "y"),
)

# FEAT-950: reactions are meaningless outside an A2UI surface, so `interactions`
# is hand-added here (full contract) and never enters StructuredChartConfig (D10).
CHART_SCHEMA["properties"]["interactions"] = interactions_schema("Chart", enabled_only=False)
# FEAT-983 D1: `drill` is catalog-only like `interactions`; offered_schema pops it while the gate is closed.
CHART_SCHEMA["properties"]["drill"] = DRILL_SCHEMA
# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
CHART_SCHEMA["properties"].update(head_props_schema())

CHART_INSTRUCTIONS = (
    "Use Chart to visualize numeric series over a categorical/temporal axis. "
    "Set `type` (bar/line/area/scatter/pie/donut/radar/horizontalBar/gauge/"
    "funnel/waterfall/heatmap/treemap), `x` (label column) and `y` (one or "
    "more value columns). A COMBINATION is `seriesTypes`, one mark per y "
    "column ('bar'|'line'|'area', null = the chart's own type), with "
    "`seriesAxes` ('left'|'right') when the series do not share a scale — "
    "a rate against a count needs the second axis or it sits flat on the "
    "floor. Optional styling: `stacked`, `splitSeries` (one "
    "chart per y series), `trendline`, `showLegend`, `xAxisMode` "
    "('category'/'time'), `palette` (hex colours), `colorBySign` with "
    "`negativeColor`/`positiveColor`, `xAxisLabel`/`yAxisLabel` (and "
    "`yAxisLabels` [left, right] once a combination gives the chart two "
    "scales), `layout` "
    "('full'/'half' width hint), `mapName` (required when type='map'), "
    "`title`/`description`, and `dataVariable` (the DataFrame variable name "
    "backing the chart). Bind the row data with "
    '`data: {"path": "/pointer"}` into the data model — never inline large '
    "arrays. "
    "System A props: `centerText` ({value: 'total'|text <= 16, caption <= 32}; donut only, ignored by "
    "every other type and variant), `endLabels` (horizontalBar: true|'value'|'value-pct'), `rank` "
    "(first bar in the accent colour), `thresholds` ({goodAt, warnAt, direction}), `variant` "
    "('half' gauge only | 'split' segmented bar | 'ranked' top-N list) and `limit` (>= 1, with ranked). "
    "⟦micro-charts|More variants (no clicks): 'minibars' (top `limit` columns, default 3), 'dots' (one ✓/✗ dot "
    "per x; tone from `thresholds`, else the sign of y[0]), 'thermometer' (one tube per x filled to y[0]; "
    "ratio with valueFormat 'percent', else y / max). ⟧"
    "Number display: `valueFormat` (number/currency/percent), `notation` (full|compact: $5.46M, $193.9K) and "
    "`signDisplay` (auto|always: +$30.8K). "
    "Styling: `pointLabels` (true = value on every point | 'last'), `seriesStyles` ({y column: {line: "
    "solid|dashed|dotted}}, e.g. a dashed budget line) and `colorBy` (series|category: one colour per bar). "
    "⟦report-parity|Colours are theme roles, never a colour value: `categoryOrder` (identities in colour order, "
    "first 8 coloured, rest 'Others') and `neutralValues` (greyed) apply with `colorBy` 'category', pie/donut, "
    "`variant` 'split' or several `y` series; `legendPosition` ('bottom'/'right'); `seriesDomain` (category "
    "column the `y` series come from); `pointLabels` also takes 'value-pct'. ⟧"
    "⟦dashboard-parity|`tone` ('primary'/'neutral'/'positive'/'negative': one theme role, single-series charts "
    "only) and `legendValues` ('value'/'pct'/'value-pct': pie/donut legend rows). ⟧"
    "⟦thermometer-targets| With variant 'thermometer': `targetField` (target column, same unit as y), "
    "`categoryHeader` (category bar above the tubes), `targetStrip` (Target / Delta strip; needs targetField).⟧"
    "⟦category-tiles| `variant: 'tiles'`: one tile per x with the sum of y, `iconMap` {value: 'prefix:name'}, "
    "`defaultIcon`, `totalTile` (true or a label); tiles emit `pointClick` (e.g. openOverlay with the people list), the "
    "`tiles` variant is exempt from the no-`variant` click rule.⟧"
    "⟦head-icon|`icon` ('prefix:name', e.g. 'tabler:map-pin'): icon chip next to the title.⟧"
    "⟦head-meta|`meta` {template, aggregate?}: note next to the title filled from the rows, e.g. "
    "{template: '{value} stores', aggregate: {column: 'stores', fn: 'sum'}}; placeholders {value} {rows} {shown}.⟧"
    "⟦split-click|`variant: 'split'` emits `pointClick` per segment (category = segment label); the `split` variant is "
    "exempt from the no-`variant` click rule.⟧"
    "⟦cross-filter|`interactions` takes `pointClick` and `blankClick`; they are emitted only by bar, horizontalBar, "
    "line, area, pie, donut and scatter with no `variant` (never gauge, funnel, waterfall, heatmap, "
    "treemap, radar, map) and `type` must be a literal. With `stacked` pointClick fires for the clicked "
    "segment; with `splitSeries` each small chart emits its own; with `seriesTypes` every mark emits; "
    "`layout` 'half' is a width hint only.⟧"
    "⟦drill| `drill` {levels (2-4 columns, levels[0] must equal `x`), breadcrumb?, aggregate?}: needs the row-level "
    "data, one row per leaf, never pre-aggregated by `x`; pointClick drillInto, blankClick back {widget}.⟧"
    " Display-only."
)


@register_component("Chart")
class ChartComponent:
    """The ``Chart`` catalog component (display-only, ``requires_actions=False``)."""

    SCHEMA = CHART_SCHEMA
    INSTRUCTIONS = CHART_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower a Chart to a Basic Catalog ``Card{child: Column}`` tree.

        A chart without a graphics backend degrades to its data summary: title,
        a type caption, an axis line, and a series list. Any data-model binding is
        passed through untouched (resolution happens in the bake pass).
        """
        props = component.model_extra or {}
        children: list[BasicNode] = []

        title = props.get("title")
        if title is not None:
            children.append(BasicNode(component="Text", text=title, metadata={"extensions": {"parrot_role": "title"}}))
        children.append(
            BasicNode(
                component="Text",
                text=f"Chart ({props.get('type', 'bar')})",
                metadata={"extensions": {"parrot_role": "caption"}},
            )
        )
        axis_text = f"x: {props.get('x', '')} | y: {', '.join(props.get('y', []) or [])}"
        children.append(BasicNode(component="Text", text=axis_text, metadata={"extensions": {"parrot_role": "axis"}}))

        x_axis_label = props.get("xAxisLabel")
        y_axis_label = props.get("yAxisLabel")
        if x_axis_label or y_axis_label:
            label_parts = []
            if x_axis_label:
                label_parts.append(f"x-axis: {x_axis_label}")
            if y_axis_label:
                label_parts.append(f"y-axis: {y_axis_label}")
            children.append(
                BasicNode(
                    component="Text",
                    text=" | ".join(label_parts),
                    metadata={"extensions": {"parrot_role": "axis-label"}},
                )
            )
        if props.get("trendline"):
            children.append(
                BasicNode(
                    component="Text",
                    text="Trendline: on",
                    metadata={"extensions": {"parrot_role": "trendline"}},
                )
            )

        series_children = [
            BasicNode(component="Text", text=name, metadata={"extensions": {"parrot_role": "series"}})
            for name in (props.get("y") or [])
        ]
        extensions: dict[str, Any] = {"parrot_role": "series-list"}
        if "data" in props:
            # Pass the binding through unresolved (under an extension key, so the
            # node still validates against the official Column schema) — the
            # bake pass resolves it.
            extensions["parrot_series_data"] = props["data"]
        series_node = BasicNode(
            component="Column",
            children=series_children,
            metadata={"extensions": extensions},
        )
        children.append(series_node)

        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=children),
            metadata={"extensions": {"parrot_variant": "chart"}},
        )
