"""Typed deterministic A2UI v1.0 envelope builders (Module 5, decision D1a).

Tools emit A2UI envelopes **deterministically from their own data — zero LLM tokens,
zero HTML string assembly** (spec G2/D1a). These builders construct catalog-valid
``CreateSurface`` envelopes from structured Python data and validate them against the
catalog allowlist (display-only: ``requires_actions`` components are rejected here).
Every envelope carries a component with ``id="root"`` (spec G6) and top-level props
(no ``properties`` nesting, no ``$bind`` — v1.0 wire throughout).

Pure functions: same input → byte-identical envelope. No clocks, except the
``snapshot_at`` fallback of :func:`build_linked_surface`, no uuids inside the
component tree (artifact ids live outside the payload), no network, no LLM.

One-way import rule (G8): this module imports only the a2ui core; never agents,
DatasetManager, LLM clients, or the satellite renderers.
"""

from __future__ import annotations

import logging

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    import pandas as pd

    from parrot.outputs.a2ui.linked.models import LinkedSource

# Ensure the v1 parrot catalog is registered so allowlist validation resolves components.
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401

# Ensure viz-core (and its Graph registration) is registered too — same
# reasoning as the parrot import above (FEAT-529).
import parrot.outputs.a2ui.catalog.viz_core  # noqa: F401
from parrot.outputs.a2ui.catalog import (
    DEFAULT_CATALOG_ID,
    ProducerOrigin,
    validate_envelope,
)
from parrot.outputs.a2ui.catalog.viz_core import VIZ_CORE_CATALOG_ID
from parrot.outputs.a2ui.graph import (
    C4Level,
    Direction,
    GraphEdge,
    GraphGroup,
    GraphKind,
    GraphLayout,
    GraphNode,
    GraphSelection,
    GraphSpec,
    VizSize,
    compute_positions,
)
from parrot.outputs.a2ui.graph.mermaid_source import detect_diagram_type, normalize_mermaid_source
from parrot.outputs.a2ui.models import Action, Component, ComponentMetadata, CreateSurface, Extensions, SurfaceMetadata

__all__ = [
    "build_c4_diagram",
    "build_card",
    "build_chart",
    "build_datatable",
    "build_graph",
    "build_html_document",
    "build_mermaid_diagram",
    "build_infographic",
    "build_kpicard",
    "build_linked_surface",
    "build_map",
    "build_surface",
]

#: Every builder emits its single top-level component under this id (spec G6:
#: builders guarantee a component with id="root").
_ROOT_COMPONENT_ID = "root"


def _binding(pointer: str | None) -> dict[str, str] | None:
    return {"path": pointer} if pointer else None


def build_surface(
    component: str,
    properties: dict[str, Any],
    *,
    surface_id: str,
    component_id: str = _ROOT_COMPONENT_ID,
    data_model: dict[str, Any] | None = None,
    origin: ProducerOrigin = ProducerOrigin.LLM,
    props_mode: Literal["report", "raise"] = "report",
    allow_interactions: bool = True,
    metadata: ComponentMetadata | None = None,
    surface_metadata: SurfaceMetadata | None = None,
) -> CreateSurface:
    """Build and validate a single-component display ``CreateSurface``.

    Display-only by default (``origin=LLM``): the envelope is validated with
    LLM-origin semantics so any ``requires_actions``/``action``-bearing
    component, any unknown component, and (FEAT-473 G8) any inlined ``data``/
    ``datasets`` row list on a Chart/DataTable/Map is rejected. Pass
    ``origin=ProducerOrigin.TOOL`` for deterministic tool-built surfaces
    (e.g. the FEAT-473 structured-output adapter), which MAY inline rows
    directly. ``component_id`` defaults to ``"root"`` so the envelope
    satisfies the v1.0 wire's root requirement (spec G6) out of the box.

    Args:
        props_mode: ``"report"`` (default) only logs cosmetic prop findings, so every
            deterministic wrapper keeps working; tests pass ``"raise"`` (FEAT-950 D8).
        allow_interactions: ``False`` for inline-authored surfaces: ``interactions`` is
            rejected with ``INTERACTION_NOT_ALLOWED_INLINE`` (D14).
        metadata: Optional component-level metadata (e.g. carrying
            ``extensions.parrot_optional``) to attach to the root component
            (FEAT-499). Wins over any ``"metadata"`` key inside
            ``properties``. Omitted entirely (no key emitted) when ``None``.
        surface_metadata: Optional SURFACE-level metadata (FEAT-598) set on
            ``CreateSurface.metadata``; independent of the root component's metadata.

    Raises:
        CatalogValidationError: If the component is unknown, action-bearing
            (LLM origin), or inlines rows on a structured component (LLM origin).
    """
    component_kwargs: dict[str, Any] = {"id": component_id, "component": component}
    remaining_properties = properties
    if metadata is not None:
        remaining_properties = dict(properties)
        remaining_properties.pop("metadata", None)
        component_kwargs["metadata"] = metadata
    envelope = CreateSurface(
        surfaceId=surface_id,
        catalogId=DEFAULT_CATALOG_ID,
        components=[Component(**component_kwargs, **remaining_properties)],
        dataModel=data_model or {},
        metadata=surface_metadata,
    )
    validate_envelope(envelope, origin=origin, props_mode=props_mode, allow_interactions=allow_interactions)
    return envelope


def build_chart(
    *,
    chart_type: str,
    x: str,
    y: Sequence[str],
    title: str | None = None,
    data_binding: str | None = None,
    show_legend: bool = True,
    surface_id: str = "chart",
    data_model: dict[str, Any] | None = None,
) -> CreateSurface:
    """Build a display envelope carrying a single Chart component."""
    props: dict[str, Any] = {"type": chart_type, "x": x, "y": list(y), "showLegend": show_legend}
    if title is not None:
        props["title"] = title
    binding = _binding(data_binding)
    if binding is not None:
        props["data"] = binding
    return build_surface("Chart", props, surface_id=surface_id, data_model=data_model)


def build_kpicard(
    *,
    label: str,
    value: Any,
    unit: str | None = None,
    delta: Any = None,
    trend: str | None = None,
    surface_id: str = "kpi",
) -> CreateSurface:
    """Build a display envelope carrying a single KPICard component."""
    props: dict[str, Any] = {"label": label, "value": value}
    if unit is not None:
        props["unit"] = unit
    if delta is not None:
        props["delta"] = delta
    if trend is not None:
        props["trend"] = trend
    return build_surface("KPICard", props, surface_id=surface_id)


def build_card(
    *,
    title: str,
    subtitle: str | None = None,
    body: str | None = None,
    image: str | None = None,
    footer: str | None = None,
    surface_id: str = "card",
) -> CreateSurface:
    """Build a display envelope carrying a single InfoCard component.

    Public API name is kept as ``build_card`` (no breaking change to callers);
    the emitted component type is ``InfoCard`` (spec G9 — ``Card`` is now the
    official Basic Catalog primitive).
    """
    props: dict[str, Any] = {"title": title}
    for key, val in (("subtitle", subtitle), ("body", body), ("image", image), ("footer", footer)):
        if val is not None:
            props[key] = val
    return build_surface("InfoCard", props, surface_id=surface_id)


def build_datatable(
    *,
    columns: Sequence[dict[str, Any]],
    data_binding: str | None = None,
    title: str | None = None,
    total_rows: int | None = None,
    truncated: bool = False,
    surface_id: str = "table",
    data_model: dict[str, Any] | None = None,
) -> CreateSurface:
    """Build a display envelope carrying a single DataTable component."""
    props: dict[str, Any] = {"columns": [dict(c) for c in columns]}
    if title is not None:
        props["title"] = title
    if total_rows is not None:
        props["totalRows"] = total_rows
    if truncated:
        props["truncated"] = True
    binding = _binding(data_binding)
    if binding is not None:
        props["data"] = binding
    return build_surface("DataTable", props, surface_id=surface_id, data_model=data_model)


def build_map(
    *,
    layers: Sequence[dict[str, Any]],
    viewport: dict[str, Any] | None = None,
    base_layer: str | None = None,
    title: str | None = None,
    description: str | None = None,
    query: dict[str, Any] | None = None,
    data_model: dict[str, Any] | None = None,
    surface_id: str = "map",
) -> CreateSurface:
    """Build a display envelope carrying a single Map component.

    Mirrors :func:`build_chart`/:func:`build_datatable`. ``layers`` is a
    sequence of ``MapLayer``-shaped dicts (camelCase props: ``layer``,
    ``columns``, ``tooltipTemplate``, ``labelField``, ``dataShape``,
    ``totalCount``, ``capped``, ``geodesic``, ``markerColor``).
    """
    props: dict[str, Any] = {"layers": [dict(layer) for layer in layers]}
    if viewport is not None:
        props["viewport"] = dict(viewport)
    if base_layer is not None:
        props["baseLayer"] = base_layer
    if title is not None:
        props["title"] = title
    if description is not None:
        props["description"] = description
    if query is not None:
        props["query"] = dict(query)
    return build_surface("Map", props, surface_id=surface_id, data_model=data_model)


def build_infographic(
    *,
    title: str,
    sections: Sequence[dict[str, Any]],
    subtitle: str | None = None,
    theme: str | None = None,
    surface_id: str = "infographic",
    data_model: dict[str, Any] | None = None,
    metadata: ComponentMetadata | None = None,
) -> CreateSurface:
    """Build a display envelope carrying a single Infographic composite component.

    ``sections`` is a list of ``{"heading": ..., "text"?: ..., "components"?: [...]}``
    dicts (nested ``components`` are ``{"component": name, "properties": {...}}``).

    Args:
        metadata: Optional component-level metadata (e.g. carrying
            ``extensions.parrot_optional``) forwarded to the underlying
            ``build_surface`` call and attached to the root component
            (FEAT-499).
    """
    props: dict[str, Any] = {"title": title, "sections": [dict(s) for s in sections]}
    if subtitle is not None:
        props["subtitle"] = subtitle
    if theme is not None:
        props["theme"] = theme
    return build_surface("Infographic", props, surface_id=surface_id, data_model=data_model, metadata=metadata)


def build_html_document(
    *,
    title: str,
    html: str | None = None,
    src_url: str | None = None,
    theme: str | None = None,
    surface_id: str = "html-document",
    metadata: ComponentMetadata | None = None,
) -> CreateSurface:
    """Build a tool-only display envelope carrying a single HtmlDocument component.

    Wraps a TRUSTED, already-rendered HTML document (e.g. the Jinja
    ``render_template`` lane, FEAT-527 spec G5) as an opaque A2UI surface.
    Always emitted with ``origin=ProducerOrigin.TOOL`` — ``HtmlDocument`` is
    registered ``tool_only=True`` (TASK-2862) and an LLM-origin envelope
    containing it fails :func:`~parrot.outputs.a2ui.catalog.validate_envelope`.

    Args:
        title: Document title.
        html: Trusted, fully rendered HTML (inline when < 50 KB). Exactly
            one of ``html``/``src_url`` must be given.
        src_url: Signed artifact URL when the document is too large to inline.
        theme: Optional theme hint.
        surface_id: Envelope surface id.
        metadata: Optional component-level metadata (e.g. carrying
            ``extensions.parrot_optional``) forwarded to the underlying
            ``build_surface`` call and attached to the root component.

    Returns:
        The validated ``CreateSurface``.

    Raises:
        ValueError: If neither or both of ``html``/``src_url`` are given.
    """
    if (html is None) == (src_url is None):
        raise ValueError("build_html_document requires exactly one of 'html' or 'src_url'.")
    props: dict[str, Any] = {"title": title}
    if html is not None:
        props["html"] = html
    if src_url is not None:
        props["srcUrl"] = src_url
    if theme is not None:
        props["theme"] = theme
    return build_surface(
        "HtmlDocument",
        props,
        surface_id=surface_id,
        origin=ProducerOrigin.TOOL,
        metadata=metadata,
    )


def build_mermaid_diagram(
    *,
    source: str,
    title: str | None = None,
    caption: str | None = None,
    theme: str | None = None,
    accessible_description: str | None = None,
    diagram_type: str | None = None,
    surface_id: str = "mermaid-diagram",
    origin: ProducerOrigin = ProducerOrigin.TOOL,
    metadata: ComponentMetadata | None = None,
) -> CreateSurface:
    """Build a validated single-component ``MermaidDiagram`` ``CreateSurface`` (FEAT-753).

    Normalizes ``source`` first (directives stripped, ``theme`` lifted — an explicit ``theme`` wins),
    fills ``diagramType`` from :func:`detect_diagram_type` unless given, then delegates to
    :func:`build_surface`. Pure: same input -> byte-identical envelope.

    Args:
        source: Mermaid source.
        title: Optional title.
        caption: Optional caption.
        theme: Optional theme hint (``default``/``neutral``/``dark``/``forest``/``base``).
        accessible_description: One-sentence screen-reader summary.
        diagram_type: Declared type; a mismatch with the detected one fails validation.
        surface_id: Envelope surface id.
        origin: Producer origin (default TOOL; pass ``ProducerOrigin.LLM`` to apply the LLM gates).
        metadata: Optional component-level metadata forwarded to ``build_surface``.

    Returns:
        The validated ``CreateSurface``.

    Raises:
        CatalogValidationError: size cap, unsafe statement, or declared ``diagram_type`` mismatch.
    """
    normalized, lifted_theme = normalize_mermaid_source(source)
    props: dict[str, Any] = {
        "source": normalized,
        "diagramType": diagram_type or detect_diagram_type(normalized),
    }
    if title is not None:
        props["title"] = title
    if caption is not None:
        props["caption"] = caption
    effective_theme = theme if theme is not None else lifted_theme
    if effective_theme is not None:
        props["theme"] = effective_theme
    if accessible_description is not None:
        props["accessibleDescription"] = accessible_description
    return build_surface("MermaidDiagram", props, surface_id=surface_id, origin=origin, metadata=metadata)


def build_graph(
    *,
    nodes: Sequence[GraphNode | dict[str, Any]],
    edges: Sequence[GraphEdge | dict[str, Any]],
    kind: GraphKind = "flowchart",
    direction: Direction = "TB",
    title: str | None = None,
    accessible_description: str | None = None,
    size: VizSize = "tile",
    groups: Sequence[GraphGroup | dict[str, Any]] | None = None,
    layout: GraphLayout | dict[str, Any] | None = None,
    selection: GraphSelection | dict[str, Any] | None = None,
    level: C4Level | None = None,
    data_binding: str | None = None,
    data_model: dict[str, Any] | None = None,
    action: Action | None = None,
    compute_layout: bool = True,
    surface_id: str = "graph",
    origin: ProducerOrigin = ProducerOrigin.TOOL,
) -> CreateSurface:
    """Build a display (or action-bearing, TOOL-origin) envelope carrying a
    single viz-core ``Graph`` component.

    Unlike every other ``build_*`` helper, the emitted ``Graph`` component
    carries its OWN ``catalogId`` (:data:`~parrot.outputs.a2ui.catalog.
    viz_core.VIZ_CORE_CATALOG_ID`) — the surface's default ``catalogId``
    stays the Parrot catalog (every public builder does this, spec §2 New
    Public Interfaces), so ``Graph`` resolves under viz-core purely via its
    own component-level override (spec §2 G2 resolution rule).

    Args:
        nodes: The graph's nodes (:class:`~parrot.outputs.a2ui.graph.
            GraphNode` instances or equivalent wire-shaped dicts).
        edges: The graph's edges.
        kind: ``GraphSpec.kind``.
        direction: ``GraphSpec.direction``.
        title: Optional display title.
        accessible_description: viz-core common prop; also the lowered
            fallback's first line and the SVG ``<title>`` on static lanes.
        size: viz-core common prop (layout intent, never pixels).
        groups: Optional node groupings.
        layout: Optional layout configuration. When given WITHOUT
            ``positions`` and ``compute_layout=True`` (default), positions
            are filled in (see ``compute_layout`` below); its own
            ``rank_sep``/``node_sep`` (if set) are honoured.
        selection: Optional selection state.
        level: ``GraphSpec.level`` — required when ``kind="c4"`` (validated by the model).
        data_binding: Optional data-model pointer (e.g. ``"/nodes"``) —
            becomes ``{"path": "/nodes"}`` on the wire, overlaying each
            node's ``state``/``label``/``meta`` at render time.
        data_model: The envelope's ``dataModel`` (forwarded to
            :func:`build_surface`).
        action: Optional component-level action. TOOL origin (this
            function's default) may carry one; ``origin=ProducerOrigin.LLM``
            with an ``action`` set is rejected by the existing
            ``ACTION_NOT_ALLOWED_FOR_LLM`` gate (spec G3 — no new gate).
        compute_layout: When ``True`` (default) and the (implicit or
            explicit) layout engine is ``"layered"`` with no ``positions``
            already given, fills ``layout.positions`` via
            :func:`~parrot.outputs.a2ui.graph.compute_positions`. ``False``
            leaves ``layout.positions`` absent (renderers without native
            layout call ``compute_positions`` themselves at render time).
        surface_id: Envelope surface id.
        origin: Producer origin forwarded to :func:`build_surface`'s
            :func:`~parrot.outputs.a2ui.catalog.validate_envelope` call.
            Defaults to ``TOOL`` (unlike every other ``build_*`` helper,
            which default to ``LLM``) since a builder-authored ``Graph`` —
            positions, `action` — is deterministic tool output by
            construction (spec's "authoring tiers": the LLM path never
            calls this builder with positions/`action` set).

    Returns:
        The validated :class:`~parrot.outputs.a2ui.models.CreateSurface`.
    """

    def _model(value, model_cls):
        if value is None or isinstance(value, model_cls):
            return value
        return model_cls(**value)

    node_models = [_model(n, GraphNode) for n in nodes]
    edge_models = [_model(e, GraphEdge) for e in edges]
    group_models = [_model(g, GraphGroup) for g in groups] if groups else None
    layout_model = _model(layout, GraphLayout)
    selection_model = _model(selection, GraphSelection)

    spec = GraphSpec(
        kind=kind,
        direction=direction,
        title=title,
        accessible_description=accessible_description,
        size=size,
        nodes=node_models,
        edges=edge_models,
        groups=group_models,
        layout=layout_model,
        selection=selection_model,
        level=level,
    )

    if compute_layout:
        engine = spec.layout.engine if spec.layout else "layered"
        positions_present = spec.layout.positions is not None if spec.layout else False
        if engine == "layered" and not positions_present:
            layout_kwargs: dict[str, float] = {}
            if spec.layout and spec.layout.rank_sep is not None:
                layout_kwargs["rank_sep"] = spec.layout.rank_sep
            if spec.layout and spec.layout.node_sep is not None:
                layout_kwargs["node_sep"] = spec.layout.node_sep
            result = compute_positions(spec, **layout_kwargs)
            base = spec.layout.model_dump(exclude_none=True) if spec.layout else {}
            spec = spec.model_copy(update={"layout": GraphLayout(**{**base, "positions": result.positions})})

    props = spec.model_dump(by_alias=True, exclude_none=True)
    props["catalogId"] = VIZ_CORE_CATALOG_ID

    binding = _binding(data_binding)
    if binding is not None:
        props["data"] = binding
    if action is not None:
        props["action"] = action

    return build_surface(
        "Graph",
        props,
        surface_id=surface_id,
        data_model=data_model,
        origin=origin,
    )


def build_c4_diagram(
    *,
    level: C4Level,
    nodes: Sequence[GraphNode | dict[str, Any]],
    edges: Sequence[GraphEdge | dict[str, Any]],
    boundaries: Sequence[GraphGroup | dict[str, Any]] | None = None,
    direction: Direction = "TB",
    title: str | None = None,
    accessible_description: str | None = None,
    size: VizSize = "tile",
    layout: GraphLayout | dict[str, Any] | None = None,
    selection: GraphSelection | dict[str, Any] | None = None,
    data_binding: str | None = None,
    data_model: dict[str, Any] | None = None,
    action: Action | None = None,
    compute_layout: bool = True,
    surface_id: str = "c4-diagram",
    origin: ProducerOrigin = ProducerOrigin.TOOL,
) -> CreateSurface:
    """Build a viz-core ``Graph`` envelope with ``kind="c4"``.

    Thin wrapper over :func:`build_graph` (``groups=boundaries``); every validation, layout and origin
    rule is ``build_graph``'s.

    Args:
        level: C4 abstraction level (``GraphSpec.level``).
        nodes: The diagram's elements.
        edges: The diagram's relationships.
        boundaries: Optional C4 boundaries (forwarded as ``groups``).
        direction: ``GraphSpec.direction``.
        title: Optional display title.
        accessible_description: viz-core common prop.
        size: viz-core common prop.
        layout: Optional layout configuration.
        selection: Optional selection state.
        data_binding: Optional data-model pointer.
        data_model: The envelope's ``dataModel``.
        action: Optional component-level action (TOOL origin only).
        compute_layout: Whether to fill ``layout.positions``.
        surface_id: Envelope surface id.
        origin: Producer origin.

    Returns:
        The validated :class:`~parrot.outputs.a2ui.models.CreateSurface`.
    """
    return build_graph(
        nodes=nodes,
        edges=edges,
        kind="c4",
        level=level,
        direction=direction,
        title=title,
        accessible_description=accessible_description,
        size=size,
        groups=boundaries,
        layout=layout,
        selection=selection,
        data_binding=data_binding,
        data_model=data_model,
        action=action,
        compute_layout=compute_layout,
        surface_id=surface_id,
        origin=origin,
    )


logger = logging.getLogger(__name__)

_LINKED_SOURCES_KEY = "parrot_data_sources"


def _rows_key(binding: Any, keys: Collection[str]) -> tuple[str, str | None] | None:
    """Return the data-model root key and optional column from a rows binding (``/<key>/rows[/0/<col>]``)."""
    if not isinstance(binding, Mapping):
        return None
    path = binding.get("path")
    if not isinstance(path, str) or not path.startswith("/"):
        return None
    tokens = path[1:].split("/")
    if len(tokens) < 2 or tokens[1] != "rows" or tokens[0] not in keys:
        return None
    if len(tokens) == 2:
        return tokens[0], None
    if len(tokens) == 4 and tokens[2] == "0":
        return tokens[0], tokens[3]
    return None


def _validate_axes(component: dict[str, Any], keys: Collection[str], frames: Mapping[str, Any]) -> None:
    """Check bound component axes and columns against the frame of the data-model root they bind to.

    ``keys`` are the roots that carry rows (linked sources, derived views and inline data alike); a binding
    to any other root is left to ``validate_envelope``.
    """
    import pandas as pd

    component_type = component.get("component")
    binding = component.get("data") if component_type in {"Chart", "DataTable"} else component.get("value")
    rows_key = _rows_key(binding, keys)
    if rows_key is None:
        return
    key, value_column = rows_key
    if key not in frames:
        raise ValueError(f"source '{key}' has no frame")
    frame = frames[key]
    columns = list(frame.columns)
    if not columns:
        # A definition-only probe that matched no row (executor.is_empty_result): nothing to validate against.
        logger.warning("source '%s' returned no columns; axes of %s left unvalidated", key, component.get("id"))
        return

    def validate_column(prop: str, column: Any, *, numeric: bool = False) -> None:
        if not isinstance(column, str) or column not in frame.columns:
            raise ValueError(f"{prop} '{column}' not in source '{key}' columns {columns}")
        series = frame[column]
        if numeric and not (pd.api.types.is_numeric_dtype(series) or pd.api.types.is_bool_dtype(series)):
            if series.isna().all():
                return  # a one-row probe whose value is NULL carries no dtype; pandas types it object
            raise ValueError(f"{prop} '{column}' in source '{key}' is not numeric (dtype {series.dtype})")

    if component_type == "Chart":
        validate_column("x", component.get("x"))
        y_values = component.get("y")
        if isinstance(y_values, str):
            y_values = [y_values]
        if isinstance(y_values, list):
            for column in y_values:
                validate_column("y", column, numeric=True)
    elif component_type == "DataTable":
        for column in component.get("columns", []):
            if isinstance(column, Mapping):
                validate_column("columns.name", column.get("name"))
    elif component_type == "KPICard" and value_column is not None:
        validate_column("value", value_column)


def _mark_row_scalars_optional(component: dict[str, Any], keys: Collection[str]) -> dict[str, Any]:
    """Return ``component`` with its row-scalar bindings listed in ``metadata.extensions.parrot_optional``.

    A top-level ``{"path": "/<key>/rows/<n>/..."}`` binding (e.g. ``KPICard.value``) cannot resolve when the
    source carries no rows (no snapshot, or an empty result); marking it optional makes ``bake_envelope`` omit
    it instead of raising, so every linked envelope stays bakeable (FEAT-598 M4 / AC16).
    """
    pointers: list[str] = []
    for prop, binding in component.items():
        if prop in {"id", "component", "metadata"} or not isinstance(binding, Mapping):
            continue
        path = binding.get("path")
        if not isinstance(path, str) or not path.startswith("/"):
            continue
        tokens = path[1:].split("/")
        if len(tokens) >= 3 and tokens[0] in keys and tokens[1] == "rows":
            pointers.append(path)
    if not pointers:
        return component
    metadata = dict(component.get("metadata") or {})
    extensions = dict(metadata.get("extensions") or {})
    optional = list(extensions.get("parrot_optional") or [])
    optional.extend(pointer for pointer in pointers if pointer not in optional)
    extensions["parrot_optional"] = optional
    metadata["extensions"] = extensions
    return {**component, "metadata": metadata}


def build_linked_surface(
    components: Sequence[dict[str, Any]],
    sources: Mapping[str, "LinkedSource"],
    frames: Mapping[str, "pd.DataFrame"],
    *,
    surface_id: str,
    snapshot: bool = True,
    max_snapshot_rows: int = 500,
    catalog_id: str = DEFAULT_CATALOG_ID,
    inline: Mapping[str, Sequence[Mapping[str, Any]]] | None = None,
) -> CreateSurface:
    """Build a TOOL-origin linked ``CreateSurface`` (FEAT-598 M4; linked dashboards).

    Axis props are validated against fetched frames — ``frames`` must carry one frame per source, derived
    views included (the executor computes them). When ``snapshot`` is false, every source still receives an
    empty rows collection so bindings resolve. ``inline`` embeds extra data-model roots
    (``dataModel[key] = {"rows": rows}``) that carry no descriptor: widgets whose data is baked into the
    dashboard; their axes are validated too.

    Raises:
        ValueError: A bound axis is missing, non-numeric, has no frame, or an inline key collides with a source.
        CatalogValidationError: The generated envelope fails TOOL-origin validation.
    """
    inline = dict(inline or {})
    collisions = sorted(set(inline) & set(sources))
    if collisions:
        raise ValueError(f"inline data keys collide with source keys: {collisions}")
    all_frames: dict[str, Any] = dict(frames)
    if inline:
        import pandas as pd

        for key, rows in inline.items():
            all_frames[key] = pd.DataFrame.from_records(list(rows))
    keys = set(sources) | set(inline)
    for component in components:
        _validate_axes(component, keys, all_frames)

    data_model: dict[str, Any] = {key: {"rows": [dict(row) for row in rows]} for key, rows in inline.items()}
    stamped: dict[str, Any] = {}
    for key, source in sources.items():
        if key not in frames:
            raise ValueError(f"source '{key}' has no frame")
        frame = frames[key]
        if snapshot:
            from parrot.outputs.a2ui.linked.dsl import frame_to_records

            rows = frame_to_records(frame.head(max_snapshot_rows))
            snapshot_at = source.snapshot_at if source.snapshot_at is not None else datetime.now(timezone.utc)
            snapshot_truncated = len(frame) > max_snapshot_rows
        else:
            rows = []
            snapshot_at = None
            snapshot_truncated = False
        data_model[key] = {"rows": rows}
        stamped[key] = source.model_copy(update={"snapshot_at": snapshot_at, "snapshot_truncated": snapshot_truncated})

    metadata = SurfaceMetadata(
        extensions=Extensions(
            {
                _LINKED_SOURCES_KEY: {
                    key: source.model_dump(mode="json", by_alias=True, exclude_none=False)
                    for key, source in stamped.items()
                }
            }
        )
    )
    envelope = CreateSurface(
        surfaceId=surface_id,
        catalogId=catalog_id,
        components=[Component(**_mark_row_scalars_optional(component, keys)) for component in components],
        dataModel=data_model,
        metadata=metadata,
    )
    validate_envelope(envelope, origin=ProducerOrigin.TOOL)
    return envelope
