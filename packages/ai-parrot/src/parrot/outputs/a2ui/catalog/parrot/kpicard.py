"""A2UI ``KPICard`` catalog component (Module 5, FEAT-470 TASK-2539 — v1.0 lowering).

Net-new vocabulary (no prior KPICard model exists): ``label``, ``value``, ``unit``,
``delta``, ``trend``. Display-only (``requires_actions=False``).
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._interactions import (
    LENGTH_CAPS,
    TONE_THRESHOLDS_SCHEMA,
    interactions_schema,
)
from parrot.outputs.a2ui.models import Component

# FEAT-972: ``trend`` / ``comparisonPeriod`` may be bound to a data-model path (exactly ``{"path": <string>}``).
_PATH_BINDING: dict[str, Any] = {
    "type": "object",
    "required": ["path"],
    "additionalProperties": False,
    "properties": {"path": {"type": "string"}},
}

KPICARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "label": {"type": "string"},
        "value": {"description": "Primary metric value (number, string, or binding)."},
        "unit": {"type": "string"},
        "delta": {"description": "Change vs. a baseline (number, string, or binding)."},
        "trend": {
            "anyOf": [{"type": "string", "enum": ["up", "down", "flat"]}, _PATH_BINDING],
            "description": "Direction the value moved: 'up' | 'down' | 'flat', or a binding to one.",
        },
        "icon": {"type": "string", "description": "Optional icon glyph/name (FEAT-527)."},
        "color": {"type": "string", "description": "Optional accent CSS colour (FEAT-527)."},
        "comparisonPeriod": {
            "anyOf": [{"type": "string"}, _PATH_BINDING],
            "description": (
                "Optional label for the baseline period the delta compares against (FEAT-527), "
                "or a binding to one."
            ),
        },
        "higherIsBetter": {
            "type": ["boolean", "null"],
            "description": (
                "Whether a RISING value is good news. Three answers, not two. "
                "Omitted: yes (the default). False: a metric where up is worse "
                "(missed visits, defects, cost) -- the arrow still points the way "
                "the number moved, but the colour reports what that means. NULL: "
                "the question has no answer, so nothing is judged and the delta "
                "renders neutral. Hours worked is the case: an input, not an "
                "outcome, whose meaning depends on what was achieved with it -- "
                "fewer hours is efficiency or under-coverage, and the card cannot "
                "tell. Note that null and omitted differ ON PURPOSE."
            ),
        },
        "format": {
            "type": "string",
            "enum": ["percent", "currency", "number"],
            "description": (
                "Optional display hint for `value`, mirroring `TableColumn.format`. "
                "A ratio sent as 0.683 renders as '68.3%' only when this says so — "
                "renderers never guess a number's meaning from its label."
            ),
        },
        # FEAT-667: an interactive card -- a period selector over a daily
        # chart. Front-only: `lower()` ignores all four, so the HTML/PDF lanes
        # print exactly the card they printed before.
        "periods": {
            "type": "object",
            "description": (
                "Optional map of period preset -> figures, or a binding to one. "
                "Keys: 'report', '1w', '1m', '3m', 'ty', '1y'. Each entry: "
                "{value, previous, delta, deltaAbs, trend, label, from?, to?} -- "
                "`delta` printed as for this card ('+12.5%', 'from 0'), `deltaAbs` "
                "the same change in the metric's own unit, `label` the period's "
                "name for 'Previous {label}' ('week', 'year to date'), `from`/`to` "
                "ISO dates. Every number is the PRODUCER's: a renderer selects an "
                "entry and never derives one (not from `series`, not from another "
                "entry). Omit a preset that has no data; a renderer disables it."
            ),
        },
        "series": {
            "type": ["array", "object"],
            "description": (
                "Optional daily series [{date, value}] (ISO dates, zero-filled, "
                "sorted), or a binding to one. Drawn as bars under the card, "
                "sliced to the selected period's from/to. Chart data only: never "
                "summed into a card value."
            ),
        },
        "defaultPeriod": {
            "type": "string",
            "enum": ["report", "1w", "1m", "3m", "ty", "1y"],
            "description": (
                "Optional preset the card opens on, as a literal (not a "
                "binding). Defaults to 'report'."
            ),
        },
        "seriesNote": {
            "type": "string",
            "description": (
                "Optional caveat shown under the chart, for when the bars are "
                "counted differently from the card value -- e.g. shifts filed "
                "under their clock-in day, so bars and total can differ at the "
                "window's edges."
            ),
        },
        # FEAT-950 System A props. SCHEMA holds the full contract; the offered
        # (phase-gated) view is computed lazily by `offered_schema` (D16).
        "sparkline": {
            "type": "string",
            "enum": ["bars", "line"],
            "description": "Series drawing: bars (default; daily) or a line with a dot on the last point (any grain).",
        },
        "sub": {
            "type": "string",
            "maxLength": LENGTH_CAPS["KPICard.sub"],
            "description": "Secondary line under the label, e.g. '14 still open'.",
        },
        "tone": {
            "type": "string",
            "enum": ["good", "warn", "bad", "hl", "neutral"],
            "description": (
                "Explicit tile tone; wins over `thresholds`. Colours the tile and value; `higherIsBetter` "
                "still colours the delta only. `hl` = highlight in the accent colour, no good/bad meaning."
            ),
        },
        "thresholds": {
            **TONE_THRESHOLDS_SCHEMA,
            "description": (
                "Tone derived from the numeric `value` (a number or a binding to one): good at/beyond `goodAt`, "
                "warn at/beyond `warnAt`, else bad. direction 'higher' for rates, 'lower' for cost or defects."
            ),
        },
        "tag": {
            "type": "string",
            "maxLength": LENGTH_CAPS["KPICard.tag"],
            "description": "Small pill after the label (Proposed, Proxy, Needs data).",
        },
        "target": {"type": "number", "description": "Progress toward a target."},
        "aggregate": {
            "type": "object",
            "additionalProperties": False,
            "required": ["source", "column", "fn"],
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Id of a DataTable/Chart on this surface, or a data-model path starting with '/'.",
                },
                "column": {"type": "string", "description": "Column of the source rows."},
                "fn": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"]},
            },
            "description": (
                "Recompute the figure from the rows of `source` (a DataTable/Chart id on this surface, or a "
                "/path to a row array) when interaction filters narrow them; `value` is the initial and "
                "fallback figure. Use it for any KPI that must follow a cross-filter on a report page or "
                "static canvas; a linked A2uiCanvas ignores it (the lane recomputes)."
            ),
        },
        "notation": {
            "type": "string",
            "enum": ["full", "compact"],
            "description": (
                "Default full. compact: >= 1M -> 2 decimals + M ($5.46M), >= 1K -> 1 decimal + K ($193.9K); "
                "percent never compacted."
            ),
        },
        "signDisplay": {
            "type": "string",
            "enum": ["auto", "always"],
            "description": "Default auto. always: positives carry '+' (+$110.6K), for variances.",
        },
        "interactions": interactions_schema("KPICard", enabled_only=False),
    },
    "required": ["label", "value"],
}

KPICARD_INSTRUCTIONS = (
    "Use KPICard to highlight a single headline metric. Provide `label` and `value`; "
    "optionally `unit`, `delta`, `trend` (up/down/flat), `icon`, `color`, "
    "`comparisonPeriod` (e.g. 'vs Q2'; `trend` and `comparisonPeriod` may also be a "
    "`{\"path\": \"/...\"}` binding so they follow the data), `higherIsBetter` (false when up is bad "
    "news, e.g. missed visits; null when the metric has no good direction at "
    "all, e.g. hours worked, and must not be judged) "
    "and `format` (percent/currency/number — "
    "send a ratio as 0.683 with format='percent', never as the string '68.3%'). "
    "Number display: `notation` (full|compact: $5.46M / $193.9K) and `signDisplay` (auto|always: +$110.6K for "
    "variances). "
    "For an interactive card, optionally add `periods` (preset -> {value, previous, "
    "delta, deltaAbs, trend, label, from, to}), `series` ([{date, value}] daily), "
    "`defaultPeriod` and `seriesNote`: every figure must be computed by you, the "
    "renderer only selects one. "
    "Optional System A props: `sub` (secondary line, <= 80 chars), `tone` (good/warn/bad/hl/neutral; wins "
    "over `thresholds`), `thresholds` ({goodAt, warnAt, direction}: 'higher' for rates, 'lower' for "
    "cost/defects; `value` must be numeric), `tag` (pill, <= 24 chars)"
    "⟦!cross-filter| and `target` (number).⟧"
    "⟦cross-filter|, `target` (number) and `aggregate` "
    "({source, column, fn}: recompute the figure from rows of a DataTable/Chart so the KPI follows a "
    "cross-filter on report pages; `value` stays the fallback). `interactions` takes `kpiClick` only; "
    "`/$event` carries {metric, value, period} (period is null without a period selector).⟧ "
    "⟦dashboard-parity|`sparkline` ('bars'/'line': how `series` is drawn; needs `series`). ⟧"
    "Display-only."
)


def _as_text(value: Any) -> Any:
    """Coerce a scalar KPI value/delta to the Basic Catalog ``Text.text`` shape.

    ``value``/``delta`` are documented as "number, string, or binding"
    (``KPICARD_SCHEMA``) — but the Basic Catalog ``Text`` primitive's own
    ``text`` field is ``DynamicString`` (string | ``{"path"}`` | ``{"call"}``),
    which rejects a bare number (TASK-2548 conformance sweep caught this: a
    numeric ``value`` like ``42`` failed ``agent_to_renderer.json`` validation
    outright). A binding/call dict, or ``None``, passes through unchanged;
    any other scalar is stringified.
    """
    if value is None or isinstance(value, dict):
        return value
    return str(value)


#: `higherIsBetter` absent. Distinct from an explicit null, which is the
#: author saying the metric has no good direction — `.get()` alone cannot
#: tell those apart, and collapsing them would silently judge a metric that
#: asked not to be judged.
_UNDECLARED = object()


def _sentiment(trend: Any, higher_is_better: Any) -> str | None:
    """Is this movement good news? ``good`` | ``bad`` | ``neutral``.

    Direction and sentiment are the same thing for most metrics and exact
    opposites for the ones where up is worse — missed visits, defects, cost.
    Without this a renderer has to assume the first, and paints a month with
    more missed events green.

    Some metrics have no good direction at all. An explicit ``None`` says so
    and the movement renders neutral: hours worked is an input, not an
    outcome, and whether fewer of them is efficiency or under-coverage is a
    question this card cannot answer. ``_UNDECLARED`` (the property absent)
    keeps the old default — rising is good.

    Returns ``None`` when there is no direction to judge at all, so a card
    that says nothing keeps saying nothing.
    """
    if trend not in ("up", "down", "flat"):
        return None
    if trend == "flat":
        return "neutral"
    if higher_is_better is None:
        return "neutral"
    rising_is_good = higher_is_better is not False
    return "good" if (trend == "up") == rising_is_good else "bad"


@register_component("KPICard")
class KPICardComponent:
    """The ``KPICard`` catalog component (display-only)."""

    SCHEMA = KPICARD_SCHEMA
    INSTRUCTIONS = KPICARD_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower a KPICard to a Basic Catalog ``Card{child: Column}`` tree."""
        props = component.model_extra or {}
        children: list[BasicNode] = [
            BasicNode(
                component="Text",
                text=props.get("label", ""),
                metadata={"extensions": {"parrot_role": "label"}},
            ),
            BasicNode(
                component="Text",
                text=_as_text(props.get("value")),
                metadata={
                    "extensions": {
                        "parrot_role": "value",
                        "parrot_unit": props.get("unit"),
                        # The raw value stays the Text's `text` (a renderer
                        # that ignores this extension is unchanged); the hint
                        # rides beside it so every renderer formats the same
                        # number the same way.
                        "parrot_value_format": props.get("format"),
                    }
                },
            ),
        ]
        if props.get("sub") is not None:
            children.insert(
                1,
                BasicNode(
                    component="Text",
                    text=_as_text(props["sub"]),
                    metadata={"extensions": {"parrot_role": "sub"}},
                ),
            )
        delta = props.get("delta")
        # A binding that reached lower() unbaked is never stringified: only a literal string trend is used.
        trend = props.get("trend") if isinstance(props.get("trend"), str) else None
        if delta is not None or trend is not None:
            # Text.text is REQUIRED on the Basic Catalog primitive (unlike
            # this component's own optional `delta`) — fall back to `trend`
            # (itself meaningful text: "up"/"down"/"flat") and finally an
            # empty string, never an absent/None text (TASK-2548 conformance
            # sweep: a text-less Text node fails agent_to_renderer.json).
            # `parrot_trend` is the DIRECTION the value moved; `parrot_sentiment`
            # is whether that is good news. They are the same thing for most
            # metrics and opposites for the ones where up is worse, and a
            # renderer that only had the direction had to assume the first.
            children.append(
                BasicNode(
                    component="Text",
                    text=_as_text(delta) if delta is not None else str(trend or ""),
                    metadata={
                        "extensions": {
                            "parrot_role": "delta",
                            "parrot_trend": trend,
                            "parrot_sentiment": _sentiment(
                                trend, props.get("higherIsBetter", _UNDECLARED)
                            ),
                        }
                    },
                )
            )
        # FEAT-527: icon/color/comparisonPeriod are presentation-only metadata
        # — they ride on the existing Card's extensions, never as new visible
        # Text nodes (renderer-owned presentation, same policy as parrot_variant).
        card_extensions: dict[str, Any] = {"parrot_variant": "kpi"}
        if props.get("icon") is not None:
            card_extensions["parrot_icon"] = props["icon"]
        if props.get("color") is not None:
            card_extensions["parrot_color"] = props["color"]
        if isinstance(props.get("comparisonPeriod"), str):
            card_extensions["parrot_comparison_period"] = props["comparisonPeriod"]

        if props.get("tone") is not None:
            card_extensions["parrot_tone"] = props["tone"]

        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=children),
            metadata={"extensions": card_extensions},
        )
