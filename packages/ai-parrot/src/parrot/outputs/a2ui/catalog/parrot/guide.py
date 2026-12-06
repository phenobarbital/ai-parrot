"""Agent guide for the Parrot A2UI catalog (FEAT-950, Module 4).

:func:`build_guide` composes the guide from the phase functions on **every call**: there is no
guide constant and nothing is cached, so a test (or the gate-opening task) that flips
``ENABLED_FEATURES`` sees the guide change with the schema, the validator and the artifact.
It never offers a reaction, event, prop or group depth the renderer does not ship; the only
mention of an unavailable capability is the separately labelled diagnostic section.
"""

from __future__ import annotations

import json
from typing import Final

from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES

__all__ = ["GUIDE_MAX_CHARS", "build_guide"]

GUIDE_MAX_CHARS: Final[int] = 10_500  # FEAT-967: was 9_000; the shared FEAT-1078 golden alone is ~1.1k chars

DIAGNOSTIC_TITLE: Final[str] = "Unavailable-capability diagnostic"

_RULE_ZERO = (
    "Rule zero: use only the props/reactions listed here. Unknown interaction vocabulary invalidates the "
    "surface (you redo it); unknown cosmetic props are dropped."
)

_REACTION_TEXT: Final[dict[str, str]] = {
    "setFilter": (
        "`setFilter` {column, values:[binding], mode, excludeSelf, targets?}: narrows other widgets. mode "
        "'replace' (default) single-select (same mark again clears), 'toggle' multi-select. "
        "excludeSelf default true."
    ),
    "clear": "`clear` {scope:'filters'|'all', column?}: a 'show all' click; spares FilterBar filters.",
    "select": "`select` {scope, key, context?}: read at /$selection/",
    "openOverlay": (
        "`openOverlay` {contentId (id of detached content), presentation, title, filters, context}: "
        "max 4 deep."
    ),
    "drillInto": "`drillInto` {value, widget?}: one level down a `drill` chart.",
    "selectTab": "`selectTab` {tabs, index}.",
    "back": "`back` {widget?}: one drill level up, else closes top overlay.",
}

_EVENT_PAYLOAD: Final[dict[str, str]] = {
    "pointClick": "{category, series, value, dataIndex}",
    "blankClick": "{}",
    "rowClick": "{row, rowKey, index}",
    "cellClick": "{row, column, value}",
    "kpiClick": "{metric, value, period}",
    "featureClick": "{properties, id}",
}


def _reactions_for(enabled: frozenset[str]) -> list[str]:
    out: set[str] = set()
    for feature in enabled:
        out |= _ix.FEATURE_REACTIONS.get(feature, frozenset())
    return [name for name in _ix.DEFINED_REACTIONS if name in out]


def _events_for(enabled: frozenset[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for component, events in _ix.EVENT_REACTIONS.items():
        offered = [e for e in events if _ix.EVENT_FEATURE.get((component, e)) in enabled]
        if offered:
            result[component] = offered
    return result


#: FEAT-984: wording trims applied ONLY while ``micro-charts`` is open, so the closed guide (embedded in the
#: committed artifact) stays byte-identical and the open guide still fits ``GUIDE_MAX_CHARS``.
_MICRO_TRIMS: Final[tuple[tuple[str, str], ...]] = (
    ("`sub` for the count behind it (<= 80 chars)", "`sub` for the count behind it (<= 80)"),
    ("(`value` = initial figure; a linked canvas ignores it)", "(`value` = initial; a linked canvas ignores it)"),
    ("`tag` for provisional metrics.", "`tag` for provisional ones."),
    ("(direction 'higher' for rates, 'lower' for cost/defects)", "(direction 'higher' rates, 'lower' cost/defects)"),
    (
        "The `default` report preset has header 'plain', so the hero eyebrow is hidden there.",
        "Hero eyebrow hidden under the `default` preset (header 'plain').",
    ),
    ("`tone` only for a fixed colour, never both", "`tone` only for a fixed colour, not both"),
    ("numeric/financial tables", "numeric/financial ones"),
    ("(donut only; the half gauge ignores it)", "(donut only; half gauge ignores it)"),
    ("outermost first", "outermost 1st"),
    ("gauge variant 'half' + `thresholds`", "gauge 'half' + `thresholds`"),
    ("'split' for status proportions", "'split' for status shares"),
    ("hl on a KPI only; info on a callout only", "hl on KPI only; info on callout only"),
)


def _variants(enabled: frozenset[str], levels: int) -> str:
    aggregate = (
        " `aggregate` {source: table/chart id, column, fn} to follow a cross-filter on a report page/"
        "static canvas (`value` = initial figure, ignored if linked)."
        if "cross-filter" in enabled
        else ""
    )
    lines = [
        "Variants:",
        "- KPICard: one headline number." + aggregate + " `sub` for its count (<=80 chars); "
        "`thresholds` when cut-offs are known (direction 'higher' for rates, 'lower' for cost/defects), `tone` "
        "only for a fixed colour, never both; `tag` if provisional.",
        f"- DataTable: style 'ledger' for numeric/financial tables; variant 'grouped' with `groupBy` (<= {levels} "
        "columns, outermost first) and `measures`; 'pivot' for dates across; `formats` badge/bar/threshold/heat; "
        "`pageSize` (10-1000) or `showCount` for long tables, never with `truncated`/`totalRows`.",
        "- InfoCard variant 'hero': one per page, first; with `eyebrow`, `title`, `subtitle`, `asOf`; no card frame; "
        "`logo` 'tenant' = program logo left of the title; `titleStyle` 'editorial' only for a serif "
        "italic underlined source title (omitted = plain). "
        "The `default` preset header is 'plain': hero eyebrow hidden.",
        "- Text callout: metadata.extensions {parrot_role:'callout', parrot_tone}.",
        "- Chart: donut + `centerText` (donut only; the half gauge ignores it) for a total of <= 5 parts; "
        "horizontalBar + `endLabels` (+ `rank`) for rankings; gauge variant 'half' + `thresholds`; "
        "'split' for status shares; 'ranked' for top-N.",
        "- PhotoGallery: `data` rows, `urlField` (absolute http(s) urls); optional `analysisField`; "
        "`lazy` 'sequential' for big sets. No image urls in a DataTable.",
        "- Tones: good/warn/bad/neutral; hl: KPI only; info: callout only.",
    ]
    if _ix.MICRO_CHARTS in enabled:
        lines.append("- Chart micro: 'minibars' top 3; 'dots' ✓/✗; 'thermometer' % fill.")
    if _ix.FILTERBAR_V2 in enabled:
        lines.append(
            "- FilterBar: `control` chips/select/checkboxes/toggle/dateRange/search; `optionsFrom` = row-complete "
            "source (never a chart's rows); one dateRange per bar; search `formats`/column `dateFormat` take "
            "M/D/YYYY; `param` re-queries."
        )
    text = "\n".join(lines)
    if _ix.MICRO_CHARTS in enabled:
        for old, new in _MICRO_TRIMS:
            text = text.replace(old, new)
    return text


def _reaction_section(enabled: frozenset[str], reactions: list[str]) -> str:
    lines = ["Interactions (`interactions` maps an event to 1-3 actions, in order):"]
    lines.extend(f"- {_REACTION_TEXT[name]}" for name in reactions)
    events = _events_for(enabled)
    listing = "; ".join(f"{comp}: {', '.join(evs)}" for comp, evs in events.items())
    payloads = "; ".join(f"{e} {_EVENT_PAYLOAD[e]}" for e in dict.fromkeys(e for evs in events.values() for e in evs))
    lines.append(f"- Events: {listing}. Bind the clicked datum at /$event ({payloads}); never hard-code it.")
    lines.append(
        "- Only listed events exist: unclickable charts (gauge, split, ranked, funnel, treemap, ...), "
        "grouped, pivot and paged tables take none. Never use `event` actions."
    )
    if "cross-filter" in enabled:
        lines.append(
            "- A KPI follows a filter only via `aggregate`; a literal `value` never does."
        )
    missing = [
        label
        for label, feature in (("overlays", "overlays"), ("drill", "drill"), ("tabs", "tabs"), ("selection", "selection"))
        if feature not in enabled
    ]
    if missing:
        lines.append(f"- Not available yet: {', '.join(missing)}. Put it in the page.")
    return "\n".join(lines)


#: Examples at or below this feature set are printed as full documents; later-phase examples omit
#: their sample ``dataModel`` (the fixtures keep it) so the guide fits its budget in every phase.
_FULL_DOCUMENT_FEATURES: Final[frozenset[str]] = frozenset()


def _printable(example: dict) -> tuple[str, str]:
    surface = example["surface"]
    if example["requires"] <= _FULL_DOCUMENT_FEATURES:
        return "", json.dumps(surface, separators=(",", ":"))
    create = {k: v for k, v in surface["createSurface"].items() if k != "dataModel"}
    return " (dataModel omitted)", json.dumps({**surface, "createSurface": create}, separators=(",", ":"))


def _examples_section(enabled: frozenset[str]) -> str:
    """Print the examples whose features are enabled.

    An ``EXAMPLES`` entry may carry ``"guide": False``: a validation/revendor fixture that is never printed
    in the guide (it stays visible to the tests that validate every example and to ``revendor.py``).
    """
    parts = ["Canonical examples (createSurface documents):"]
    for name, example in EXAMPLES.items():
        if example["requires"] <= enabled and example.get("guide", True):
            note, text = _printable(example)
            parts.append(f"{name}{note}: {text}")
    return "\n".join(parts)


def _diagnostic_section(reactions: list[str]) -> str:
    listing = ", ".join(reactions)
    return (
        f"{DIAGNOSTIC_TITLE} (not an offer, a rejection): a surface whose chart uses "
        '{"functionCall":{"call":"openOverlay","args":{"contentId":"detail"}}} is rejected with '
        f"REACTION_NOT_YET_AVAILABLE: available reactions: {listing}."
    )


def build_guide(enabled: frozenset[str] | None = None) -> str:
    """Compose the Parrot catalog guide from the phase functions (no constant, no cache).

    Args:
        enabled: Features to build the guide for. ``None`` (the default) reads the current
            ``ENABLED_FEATURES`` of :mod:`parrot.outputs.a2ui.catalog.parrot._interactions`.

    Returns:
        The guide text; at most :data:`GUIDE_MAX_CHARS` characters in every phase. With the
        gate closed it holds no interaction section and no diagnostic.
    """
    features = frozenset(_ix.ENABLED_FEATURES if enabled is None else enabled)
    levels = 4 if "nested-grouping" in features else 2
    reactions = _reactions_for(features)
    sections = ["Parrot catalog guide.", _RULE_ZERO, _variants(features, levels)]
    if reactions:
        sections.append(_reaction_section(features, reactions))
    sections.append(_examples_section(features))
    if reactions and "openOverlay" not in reactions:
        sections.append(_diagnostic_section(reactions))
    return "\n\n".join(sections)
