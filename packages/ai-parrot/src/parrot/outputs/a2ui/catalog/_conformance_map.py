"""Map layer conformance checks (FEAT-977 D7, FEAT-982 D3/D4), extracted from ``_conformance``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, UNKNOWN_PROP
from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix

_COLOR_SCALES: Final[tuple[str, ...]] = ("blues", "heat")
_NUMERIC: Final[tuple[str, ...]] = ("integer", "number")
_REGION_KINDS: Final[tuple[str, ...]] = ("us-states", "ca-provinces")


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
    comp: dict[str, Any], index: int, layer: dict[str, Any], types: dict[str, Any], findings: list[Any]
) -> None:
    """Gate open: the D1/D3 rules, one INVALID_PROP_VALUE finding per drop."""
    _, is_binding = _helpers()
    _check_regions_valid(comp, index, layer, types, findings)
    if "regionField" in layer and "regions" not in layer:
        _drop(comp, index, layer, "regionField", INVALID_PROP_VALUE, "regionField needs regions", findings)
    if "valueField" in layer:
        problem = _map_field_problem("valueField", layer["valueField"], types)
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


def _check_map_regions(comp: dict[str, Any], index: int, layer: dict[str, Any], findings: list[Any]) -> None:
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
    _check_regions_open(comp, index, layer, types, findings)


def _check_map_layers(comp: dict[str, Any], findings: list[Any]) -> None:
    """Drop a layer's sizeField/colorField that names no column, or a non-numeric sizeField (FEAT-977 D7),
    then apply the FEAT-982 region checks per layer."""
    layers = comp.get("layers")
    if not isinstance(layers, list):
        return
    for index, layer in enumerate(layers):
        if not isinstance(layer, dict):
            continue
        columns = layer.get("columns") if isinstance(layer.get("columns"), list) else []
        types = {c["name"]: c.get("type") for c in columns if isinstance(c, dict) and isinstance(c.get("name"), str)}
        for key in ("sizeField", "colorField"):
            if key not in layer:
                continue
            problem = _map_field_problem(key, layer[key], types)
            if problem is not None:
                _drop(comp, index, layer, key, INVALID_PROP_VALUE, problem, findings)
        _check_map_regions(comp, index, layer, findings)
