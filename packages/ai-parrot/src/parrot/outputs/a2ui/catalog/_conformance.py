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
from typing import Any, Final, Literal, Mapping, Sequence

from parrot.outputs.a2ui.catalog import _CATALOG, _child_ids, resolve_catalog
from parrot.outputs.a2ui.catalog.base import (
    DEFAULT_CATALOG_ID,
    INVALID_PROP_VALUE,
    UNKNOWN_EXTENSION,
    UNKNOWN_PROP,
    VALIDATION_CONTEXT_INCOMPLETE,
    CatalogValidationError,
    ProducerOrigin,
)
from parrot.outputs.a2ui.catalog.basic import BASIC_CATALOG_ID
from parrot.outputs.a2ui.catalog.parrot._interactions import LENGTH_CAPS, max_group_levels, offered_schema
from parrot.outputs.a2ui.models import Component

__all__ = [
    "COMMON_PROPS",
    "STRIP_COMPONENTS",
    "component_refs",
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
STRIP_COMPONENTS: Final[frozenset[str]] = frozenset({"KPICard", "InfoCard", "DataTable", "Chart"})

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
                if isinstance(fmt, dict) and fmt.get("kind") == "threshold":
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
    if resolved == DEFAULT_CATALOG_ID and name in STRIP_COMPONENTS:
        _check_props(comp, name, resolved, findings)
    return comp, findings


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
) -> list[dict[str, Any]]:
    """Check the props of ``components`` and return every issue (never logs, never raises on findings).

    Args:
        components: The proposed (or patch) components.
        origin: Who authored them; the ``Text`` extension allow-list binds ``LLM`` only.
        surface_catalog_id: The surface's default catalog id.
        is_update: Whether ``components`` is a partial ``UpdateComponents`` patch.
        existing_components: Trusted id->component snapshot of the surface (requires ``is_update``).
        props_mode: ``"report"`` keeps cosmetic findings ``soft``; ``"raise"`` marks them ``hard``.
            Diagnostics are never upgraded.
        allow_interactions: Used by the interaction checks (TASK-5969); unused here.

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
    for comp in merged:
        _, findings = _analyze(
            comp,
            origin=origin,
            surface_catalog_id=surface_catalog_id,
            check_origin_rules=comp.id in incoming_ids,
        )
        for f in findings:
            issues.append(
                {
                    "code": f["code"],
                    "message": f["message"],
                    "path": f["path"],
                    "severity": soft_severity if f["code"] in _SOFT_CODES else "hard",
                }
            )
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
    truncated. ``interactions``, structural fields and bindings are never touched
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
