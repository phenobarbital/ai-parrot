"""Map layer conformance checks (FEAT-977 D7, FEAT-982 D3/D4), extracted from ``_conformance``."""

from __future__ import annotations

import string
from collections.abc import Callable
from typing import Any, Final

from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix

_COLOR_SCALES: Final[tuple[str, ...]] = ("blues", "heat")
_NUMERIC: Final[tuple[str, ...]] = ("integer", "number")
_REGION_KINDS: Final[tuple[str, ...]] = ("us-states", "ca-provinces")
_MARKER_SHAPES: Final[tuple[str, ...]] = ("dot", "flag")
_LEGEND_PLACEMENTS: Final[tuple[str, ...]] = ("overlay", "side")
_FRAMINGS: Final[tuple[str, ...]] = ("geo", "us-ca-insets")  # TASK-6197 adds "us-insets" behind dashboard-parity
_INSETS_FRAMINGS: Final[tuple[str, ...]] = ("us-ca-insets",)
_DASHBOARD_FRAMINGS: Final[tuple[str, ...]] = ("us-insets",)
_TONES: Final[tuple[str, ...]] = ("primary", "positive", "negative")
_LIST_CAPS: Final[dict[str, int]] = {"categoryOrder": 64, "neutralValues": 8}
_MAP_AGGREGATES: Final[tuple[str, ...]] = ("sum", "ratio", "countDistinct")
#: Keys in no schema in any phase (FEAT-985 D2: no colour values); dropped as UNKNOWN_PROP.
_REFUSED_LAYER_KEYS: Final[tuple[str, ...]] = ("categoryColors",)


def _helpers() -> tuple[Callable[..., Any], Callable[[Any], bool]]:
    """``(_finding, _is_binding)`` from ``_conformance``, imported late to avoid the import cycle."""
    from parrot.outputs.a2ui.catalog import _conformance as _c

    return _c._finding, _c._is_binding


def _map_field_problem(key: str, value: Any, types: dict[str, Any]) -> str | None:
    """Why a layer's sizeField/colorField/regionField/valueField cannot be drawn, or None."""
    _, is_binding = _helpers()
    if is_binding(value):
        return None
    if not isinstance(value, str) or value not in types:
        return f"{key} {value!r} is not one of the layer's columns"
    if key in ("sizeField", "valueField") and types[value] not in _NUMERIC:
        return f"{key} {value!r} must be a numeric column (integer or number), not {types[value]!r}"
    return None


def _drop(
    comp: dict[str, Any], index: int, layer: dict[str, Any], key: str, code: str, why: str, findings: list[Any]
) -> None:
    """Pop ``layer[key]`` and record one ``dropped`` finding."""
    finding, _ = _helpers()
    layer.pop(key, None)
    findings.append(
        finding(
            code,
            f"Map (id={comp.get('id')!r}) layers[{index}].{key} dropped: {why}.",
            comp,
            f"layers.{index}.{key}",
            "dropped",
        )
    )


def _framings() -> tuple[str, ...]:
    """Framing values offered now (``us-insets`` only with ``dashboard-parity``)."""
    return _FRAMINGS + (_DASHBOARD_FRAMINGS if _ix._gate_open(_ix.DASHBOARD_PARITY) else ())


def _list_problem(key: str, value: Any, cap: int) -> str | None:
    """Why ``value`` is not a list of 1..``cap`` unique non-empty strings (FEAT-985 D2), else None."""
    if not isinstance(value, list):
        return f"{key} must be a list of strings"
    if not value:
        return f"{key} must not be empty"
    if any(not isinstance(item, str) or not item for item in value):
        return f"{key} entries must be non-empty strings"
    if len(set(value)) != len(value):
        return f"{key} entries must be unique"
    if len(value) > cap:
        return f"{key} holds {len(value)} entries, the cap is {cap}"
    return None


def _drop_map_prop(comp: dict[str, Any], key: str, code: str, why: str, findings: list[Any]) -> None:
    """Pop the Map-level ``comp[key]`` and record one ``dropped`` finding."""
    finding, _ = _helpers()
    comp.pop(key, None)
    findings.append(finding(code, f"Map (id={comp.get('id')!r}).{key} dropped: {why}.", comp, key, "dropped"))


def _check_regions_valid(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """``regions`` needs a valid ``regionField`` and ``dataShape`` 'rows', else all region props go (one finding)."""
    if "regions" not in layer:
        return
    _, is_binding = _helpers()
    problem = None
    if "regionField" not in layer:
        problem = "regions requires regionField"
    else:
        problem = _map_field_problem("regionField", layer["regionField"], types)
    if problem is None and layer.get("dataShape", "geojson") != "rows":
        problem = "regions requires dataShape 'rows'"
    regions = layer["regions"]
    if problem is None and not is_binding(regions) and regions not in _REGION_KINDS:
        problem = f"regions {regions!r} is not one of {', '.join(_REGION_KINDS)}"
    if problem is None:
        return
    _drop(comp, index, layer, "regions", INVALID_PROP_VALUE, problem, findings)
    for key in _ix.MAP_REGION_PROPS:
        layer.pop(key, None)


def _check_regions_open(
    comp: dict[str, Any],
    index: int,
    layer: dict[str, Any],
    types: dict[str, Any],
    findings: list[Any],
    *,
    value_types: dict[str, Any] | None = None,
) -> None:
    """Gate open: the D1/D3 rules, one INVALID_PROP_VALUE finding per drop."""
    _, is_binding = _helpers()
    _check_regions_valid(comp, index, layer, types, findings)
    if "regionField" in layer and "regions" not in layer:
        _drop(comp, index, layer, "regionField", INVALID_PROP_VALUE, "regionField needs regions", findings)
    if "valueField" in layer:
        problem = _map_field_problem("valueField", layer["valueField"], value_types or types)
        if problem:
            _drop(comp, index, layer, "valueField", INVALID_PROP_VALUE, problem, findings)
    scale = layer.get("colorScale")
    if "colorScale" in layer and not is_binding(scale) and scale not in _COLOR_SCALES:
        why = f"colorScale {scale!r} is not one of {', '.join(_COLOR_SCALES)}"
        _drop(comp, index, layer, "colorScale", INVALID_PROP_VALUE, why, findings)
    if "valueField" in layer and "colorField" in layer:
        _drop(comp, index, layer, "colorField", INVALID_PROP_VALUE, "valueField wins over colorField", findings)
    if "regions" in layer and "sizeField" in layer:
        _drop(comp, index, layer, "sizeField", INVALID_PROP_VALUE, "regions are not markers", findings)


def _check_map_regions(
    comp: dict[str, Any],
    index: int,
    layer: dict[str, Any],
    findings: list[Any],
    *,
    value_types: dict[str, Any] | None = None,
) -> None:
    """D3/D4: gate-aware region-prop checks for one layer."""
    present = [k for k in _ix.MAP_REGION_PROPS if k in layer]
    if not present:
        return
    if _ix.MAP_REGIONS not in _ix.ENABLED_FEATURES:
        for key in present:
            _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        return
    columns = layer.get("columns") if isinstance(layer.get("columns"), list) else []
    types = {c["name"]: c.get("type") for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)}
    _check_regions_open(comp, index, layer, types, findings, value_types=value_types)


def _invalid(comp: dict[str, Any], index: int, layer: dict[str, Any], key: str, why: str, findings: list[Any]) -> None:
    _drop(comp, index, layer, key, INVALID_PROP_VALUE, why, findings)


def _known(value: Any, types: dict[str, Any]) -> bool:
    return isinstance(value, str) and value in types


def _aggregate_problem(layer: dict[str, Any], aggregate: Any, types: dict[str, Any]) -> str | None:
    """Why the whole ``aggregate`` prop is unusable (D6/G5: a malformed entry drops the whole prop), else None."""
    if "regions" not in layer:
        return "aggregate needs regions"
    if not isinstance(aggregate, dict):
        return "aggregate must be an object"
    hue = aggregate.get("hue")
    if hue is not None:
        if not isinstance(hue, dict) or not _known(hue.get("field"), types):
            return "aggregate.hue.field is not one of the layer's columns"
        if hue.get("weight") is not None and not _known(hue["weight"], types):
            return "aggregate.hue.weight is not one of the layer's columns"
    measures = aggregate.get("measures", {})
    if not isinstance(measures, dict):
        return "aggregate.measures must be an object"
    for name, measure in measures.items():
        if not isinstance(measure, dict):
            return f"aggregate.measures.{name} must be an object"
        kind = measure.get("aggregate")
        if not isinstance(kind, str) or kind not in _MAP_AGGREGATES:
            return f"aggregate.measures.{name}.aggregate {kind!r} is not one of {', '.join(_MAP_AGGREGATES)}"
        sides = ("numerator", "denominator") if kind == "ratio" else ("field",)
        for side in sides:
            if not _known(measure.get(side), types):
                return f"aggregate.measures.{name}.{side} is not one of the layer's columns"
    return None


def _check_layer_aggregate(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> dict[str, Any]:
    """D6: validate ``aggregate`` against the row columns; return the names the layer's encodings resolve against."""
    if "aggregate" not in layer:
        return types
    finding, is_binding = _helpers()
    aggregate = layer["aggregate"]
    if is_binding(aggregate):
        return types
    problem = _aggregate_problem(layer, aggregate, types)
    if problem is not None:
        _invalid(comp, index, layer, "aggregate", problem, findings)
        return types
    region_field = layer.get("regionField")
    hue_field = (aggregate.get("hue") or {}).get("field")
    reserved = {name for name in (region_field, "regionName", hue_field) if isinstance(name, str)}
    measures = aggregate.get("measures", {})
    for name in [n for n in measures if n in reserved]:
        measures.pop(name)
        findings.append(
            finding(
                INVALID_PROP_VALUE,
                f"Map (id={comp.get('id')!r}) layers[{index}].aggregate.measures.{name} dropped: "
                f"{name!r} is already an aggregated name.",
                comp,
                f"layers.{index}.aggregate.measures.{name}",
                "dropped",
            )
        )
    names: dict[str, Any] = {}
    for name in reserved:
        names[name] = "string"
    for name, measure in measures.items():
        names[name] = "integer" if measure["aggregate"] == "countDistinct" else "number"
    return names


def _tooltip_roots(template: str) -> set[str]:
    """Root names of the ``{name}`` fields of a format template (text before the first ``.`` or ``[``)."""
    roots: set[str] = set()
    try:
        fields = [field for _, field, _, _ in string.Formatter().parse(template) if field]
    except ValueError:
        return roots
    for field in fields:
        roots.add(field.split(".", 1)[0].split("[", 1)[0])
    return roots


def _check_parity_layer(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """Gate open, D1-D4 + D2 placement; ``types`` are the names the layer exposes (aggregated when ``aggregate`` is set).

    Drop, with one finding each: categoryOrder / neutralValues without colorField (or splitFields), not a list of unique
    non-empty strings, or over the cap (64 / 8); intensityField unless regions and (colorField or tone) — ``tone`` is
    read from the wire dict even before TASK-6197 adds its model field —, with valueField, or naming a non-numeric name;
    markerShape on a region layer; visible without toggle; labelField / tooltipTemplate names outside ``types`` when
    ``aggregate`` is set.
    """
    _, is_binding = _helpers()
    if "aggregate" in layer and "regions" not in layer:
        _invalid(comp, index, layer, "aggregate", "aggregate needs regions", findings)
    for key, cap in _LIST_CAPS.items():
        if key not in layer or is_binding(layer[key]):
            continue
        problem = _list_problem(key, layer[key], cap)
        if problem is None and "colorField" not in layer and "splitFields" not in layer:
            problem = f"{key} needs colorField or splitFields"
        if problem is not None:
            _invalid(comp, index, layer, key, problem, findings)
    if "intensityField" in layer and not is_binding(layer["intensityField"]):
        value = layer["intensityField"]
        problem = None
        if "regions" not in layer:
            problem = "intensityField needs regions"
        elif "colorField" not in layer and "tone" not in layer:
            problem = "intensityField needs colorField or tone"
        elif "valueField" in layer:
            problem = "intensityField is ignored with valueField"
        elif not isinstance(value, str) or types.get(value) not in _NUMERIC:
            problem = f"intensityField {value!r} must name a numeric column or aggregated measure"
        if problem is not None:
            _invalid(comp, index, layer, "intensityField", problem, findings)
    if "markerShape" in layer and not is_binding(layer["markerShape"]):
        shape = layer["markerShape"]
        if "regions" in layer:
            _invalid(comp, index, layer, "markerShape", "regions are not markers", findings)
        elif shape not in _MARKER_SHAPES:
            _invalid(comp, index, layer, "markerShape", f"markerShape {shape!r} is not one of dot, flag", findings)
    if "toggle" in layer and not is_binding(layer["toggle"]) and not isinstance(layer["toggle"], bool):
        _invalid(comp, index, layer, "toggle", "toggle must be a boolean", findings)
    if "visible" in layer and not is_binding(layer["visible"]):
        if not isinstance(layer["visible"], bool):
            _invalid(comp, index, layer, "visible", "visible must be a boolean", findings)
        elif layer.get("toggle") is not True:
            _invalid(comp, index, layer, "visible", "visible needs toggle: true", findings)
    if "label" in layer and not is_binding(layer["label"]):
        if not isinstance(layer["label"], str) or not layer["label"]:
            _invalid(comp, index, layer, "label", "label must be a non-empty string", findings)
    if "aggregate" not in layer:
        return
    label_field = layer.get("labelField")
    if "labelField" in layer and not is_binding(label_field) and (
        not isinstance(label_field, str) or label_field not in types
    ):
        _invalid(comp, index, layer, "labelField", f"labelField {label_field!r} is not an aggregated name", findings)
    template = layer.get("tooltipTemplate")
    if isinstance(template, str) and not is_binding(template):
        unknown = sorted(root for root in _tooltip_roots(template) if root not in types)
        if unknown:
            why = f"tooltipTemplate names {', '.join(unknown)} outside the aggregated names"
            _invalid(comp, index, layer, "tooltipTemplate", why, findings)


def _check_parity_map(comp: dict[str, Any], findings: list[Any]) -> None:
    """Drop baseLayerAttribution without baseLayer; framing 'us-ca-insets' unless every layer has regions and no baseLayer."""
    _, is_binding = _helpers()
    placement = comp.get("legendPlacement")
    if "legendPlacement" in comp and not is_binding(placement) and placement not in _LEGEND_PLACEMENTS:
        why = f"legendPlacement {placement!r} is not one of {', '.join(_LEGEND_PLACEMENTS)}"
        _drop_map_prop(comp, "legendPlacement", INVALID_PROP_VALUE, why, findings)
    attribution = comp.get("baseLayerAttribution")
    if "baseLayerAttribution" in comp and not is_binding(attribution):
        problem = None
        if "baseLayer" not in comp:
            problem = "baseLayerAttribution needs baseLayer"
        elif not isinstance(attribution, str):
            problem = "baseLayerAttribution must be a string"
        elif len(attribution) > 200:
            problem = "baseLayerAttribution is longer than 200 characters"
        elif "<" in attribution or ">" in attribution:
            problem = "baseLayerAttribution is plain text (no HTML)"
        if problem is not None:
            _drop_map_prop(comp, "baseLayerAttribution", INVALID_PROP_VALUE, problem, findings)
    framing = comp.get("framing")
    if "framing" in comp and not is_binding(framing):
        problem = None
        if framing not in _framings():
            problem = f"framing {framing!r} is not one of {', '.join(_framings())}"
        elif framing in _INSETS_FRAMINGS + _DASHBOARD_FRAMINGS:
            layers = comp.get("layers")
            layers = layers if isinstance(layers, list) else []
            if "baseLayer" in comp:
                problem = f"framing {framing!r} draws no tiles, remove baseLayer"
            elif any(not isinstance(layer, dict) or "regions" not in layer for layer in layers):
                problem = f"framing {framing!r} needs every layer to have regions"
            elif framing in _DASHBOARD_FRAMINGS and any(
                not is_binding(layer.get("regions")) and layer.get("regions") != "us-states" for layer in layers
            ):
                problem = f"framing {framing!r} needs every layer to be regions 'us-states'"
        if problem is not None:
            _drop_map_prop(comp, "framing", INVALID_PROP_VALUE, problem, findings)


def _split_problem(layer: dict[str, Any], types: dict[str, Any], insets: bool) -> str | None:
    """Why ``splitFields`` (with its ``splitDomain``) cannot be drawn (D15), else None."""
    fields = layer["splitFields"]
    domain = layer.get("splitDomain")
    if not isinstance(domain, str) or not domain:
        return "splitFields needs a non-empty splitDomain"
    if "regions" not in layer:
        return "splitFields needs a region layer"
    if not insets:
        return "splitFields needs an insets framing"
    clash = [k for k in ("colorField", "valueField", "intensityField", "tone") if k in layer]
    if clash:
        return f"splitFields is exclusive with {', '.join(clash)}"
    if not isinstance(fields, list) or not 2 <= len(fields) <= 4:
        return "splitFields must hold 2-4 items"
    labels: list[Any] = []
    for item in fields:
        field = item.get("field") if isinstance(item, dict) else None
        if not isinstance(field, str) or types.get(field) not in _NUMERIC:
            return "each splitFields item needs a numeric column `field`"
        label = item.get("label")
        if not isinstance(label, str) or not label or len(label) > 40:
            return "each splitFields item needs a `label` of at most 40 characters"
        labels.append(label)
    if len(set(labels)) != len(labels):
        return "splitFields labels must be unique"
    return None


def _check_dashboard_layer(
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """D15 drops: tone on a point layer or with colorField/splitFields; splitFields without splitDomain, outside an
    insets framing, with colorField/valueField/intensityField/tone, non-numeric fields; labelField on a region layer
    in geo framing; us-insets unless every layer is regions: 'us-states'."""
    _, is_binding = _helpers()
    insets = comp.get("framing") in _INSETS_FRAMINGS + _DASHBOARD_FRAMINGS
    if "splitFields" in layer and not is_binding(layer["splitFields"]):
        problem = _split_problem(layer, types, insets)
        if problem is not None:
            layer.pop("splitDomain", None)
            _invalid(comp, index, layer, "splitFields", problem, findings)
    elif "splitDomain" in layer and "splitFields" not in layer:
        _invalid(comp, index, layer, "splitDomain", "splitDomain needs splitFields", findings)
    if "tone" in layer and not is_binding(layer["tone"]):
        problem = None
        if "regions" not in layer:
            problem = "tone needs a region layer"
        elif "colorField" in layer or "splitFields" in layer:
            problem = "tone is ignored with colorField or splitFields"
        elif layer["tone"] not in _TONES:
            problem = f"tone {layer['tone']!r} is not one of {', '.join(_TONES)}"
        if problem is not None:
            _invalid(comp, index, layer, "tone", problem, findings)
    if "intensityField" in layer and "colorField" not in layer and "tone" not in layer:
        _invalid(comp, index, layer, "intensityField", "intensityField needs colorField or tone", findings)
    if "labelField" in layer and "regions" in layer and not insets:
        _invalid(comp, index, layer, "labelField", "a region layer's labelField needs an insets framing", findings)


def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:
    """Drop a layer's sizeField/colorField that names no column, or a non-numeric sizeField (FEAT-977 D7),
    then apply the FEAT-982 region checks and the FEAT-985 parity checks per layer."""
    layers = comp.get("layers")
    if not isinstance(layers, list):
        return
    parity_open = _ix._gate_open(_ix.MAP_PARITY)
    dashboard_open = _ix._gate_open(_ix.DASHBOARD_PARITY)
    exposed: list[dict[str, Any]] = []
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict):
            continue
        columns = layer.get("columns") if isinstance(layer.get("columns"), list) else []
        types = {c["name"]: c.get("type") for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)}
        for key in _REFUSED_LAYER_KEYS:
            if key in layer:
                _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        if not parity_open:
            for key in [k for k in _ix.MAP_PARITY_LAYER_PROPS if k in layer]:
                _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        if not dashboard_open:
            for key in [k for k in _ix._DASHBOARD_LAYER_PROPS if k in layer]:
                _drop(comp, index, layer, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
        names = _check_layer_aggregate(comp, index, layer, types, findings) if parity_open else types
        exposed.append(names)
        for key in ("sizeField", "colorField"):
            if key not in layer:
                continue
            problem = _map_field_problem(key, layer[key], names)
            if problem is not None:
                _drop(comp, index, layer, key, INVALID_PROP_VALUE, problem, findings)
        _check_map_regions(comp, index, layer, findings, value_types=names)
        if parity_open:
            _check_parity_layer(comp, index, layer, names, findings)
    if parity_open:
        _check_parity_map(comp, findings)
        if dashboard_open:
            dict_layers = [(i, layer) for i, layer in enumerate(layers) if isinstance(layer, dict)]
            for (index, layer), names in zip(dict_layers, exposed, strict=True):
                _check_dashboard_layer(comp, index, layer, names, findings)
    else:
        for key in [k for k in _ix.MAP_PARITY_MAP_PROPS if k in comp]:
            _drop_map_prop(comp, key, UNKNOWN_PROP, f"unknown key {key!r}", findings)
