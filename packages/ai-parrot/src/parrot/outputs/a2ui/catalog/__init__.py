"""A2UI component catalog — public decorator, lookup, and envelope validation.

Registration pattern mirrors :func:`parrot.outputs.formats.register_renderer`
(module-level registry dict + decorator that inserts and returns the class), with
the added registration-time enforcement of the mandatory ``lower()`` contract.

A registrable component class MUST:

* implement a callable ``lower(self, component, data_model) -> BasicTree``
  (pure and deterministic — golden-file tested in Module 3), UNLESS it
  registers with ``is_primitive=True`` (the 18 official Basic Catalog
  primitives, TASK-2536, which ARE the lowering target); and
* optionally expose class attributes ``SCHEMA`` (dict) and ``INSTRUCTIONS`` (str),
  which the decorator folds into the component's :class:`ComponentDefinition`.

v1.0 catalog resolution (spec §2 G2): a component without an explicit
``catalogId`` resolves against its surface's default ``catalogId``
(:func:`resolve_catalog`). The Parrot catalog (:data:`DEFAULT_CATALOG_ID`)
``$ref``-includes the official Basic Catalog by design, so a bare component
name (``"Text"``, ``"Button"``, ...) resolves under either — until TASK-2539
migrates the Parrot catalog's own components into the Python registry, the
Basic Catalog's 18 names are checked directly against the vendored
``catalog.json`` (the source of truth), not the (currently basic-empty)
Python registry.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

import jsonschema

from parrot.outputs.a2ui.catalog.base import (
    ACTION_NOT_ALLOWED_FOR_LLM,
    CATALOG_UNRESOLVED,
    DANGLING_CHILD,
    DATA_SOURCE_INVALID,
    DATA_SOURCES_NOT_ALLOWED_FOR_LLM,
    DEFAULT_CATALOG_ID,
    DUPLICATE_ID,
    FILTER_COLUMN_ABSENT,
    FILTER_DATE_RANGE_SOURCE,
    FILTER_SOURCE_AMBIGUOUS,
    INLINE_DATA_NOT_ALLOWED_FOR_LLM,
    MISSING_ROOT,
    TOOL_ONLY_NOT_ALLOWED_FOR_LLM,
    TRANSFORM_REF_UNKNOWN,
    UNALLOWED_CHILD,
    UNALLOWED_PARENT,
    UNKNOWN_COMPONENT,
    BasicNode,
    BasicTree,
    CatalogError,
    CatalogValidationError,
    ComponentContractError,
    ComponentDefinition,
    FunctionDefinition,
    ProducerOrigin,
    RegisteredComponent,
)
from parrot.outputs.a2ui.graph.mermaid_source import check_mermaid_source
from parrot.outputs.a2ui.models import (
    A2UIAgentMessage,
    A2UIRendererMessage,
    ChildTemplate,
    Component,
    CreateSurface,
    UpdateComponents,
)

__all__ = [
    "DEFAULT_CATALOG_ID",
    "instructions_text",
    "BasicNode",
    "BasicTree",
    "CatalogError",
    "CatalogValidationError",
    "ComponentContractError",
    "ComponentDefinition",
    "FunctionDefinition",
    "ProducerOrigin",
    "RegisteredComponent",
    "catalog_header_instructions",
    "catalog_instructions",
    "get_component",
    "get_function",
    "list_components",
    "list_functions",
    "log_catalog_summary",
    "register_component",
    "register_function",
    "resolve_catalog",
    "unregister_component",
    "validate_envelope",
    "validate_message",
]

logger = logging.getLogger(__name__)

#: Global component allowlist, keyed by ``(catalog_id, name)`` (FEAT-529 Module 0 —
#: was bare-name keyed; rekeyed so a second catalog may register the same name,
#: e.g. a future viz-core ``Chart`` alongside the Parrot ``Chart``).
_CATALOG: dict[tuple[str, str], RegisteredComponent] = {}

#: Global function allowlist, keyed by function name.
_FUNCTIONS: dict[str, FunctionDefinition] = {}

#: Structured-output components whose ``data``/``datasets`` prop MUST be a
#: ``{"path": ...}`` data-model binding — never an inline list — when the
#: envelope originates from the LLM producer (FEAT-473 G8). TOOL-origin
#: surfaces (the FEAT-473 core adapter) are exempt; they inline rows directly.
_STRUCTURED_INLINE_DATA_COMPONENTS = frozenset({"Chart", "DataTable", "Map"})
_STRUCTURED_INLINE_DATA_FIELDS = ("data", "datasets")


def register_component(
    name: str,
    *,
    requires_actions: bool = False,
    catalog_id: str = DEFAULT_CATALOG_ID,
    is_primitive: bool = False,
    allowed_parents: list[str] | None = None,
    allowed_children: list[str] | None = None,
    tool_only: bool = False,
) -> Callable[[type], type]:
    """Register a catalog component under ``name``.

    Enforces the mandatory lowering contract at registration time: a class without
    a callable ``lower()`` cannot register (raises :class:`ComponentContractError`)
    UNLESS ``is_primitive=True`` (spec G4).

    Args:
        name: The component type name used in envelopes (e.g. ``"Chart"``).
        requires_actions: Marks the component as action-bearing (D10b). LLM-produced
            envelopes containing it are rejected by :func:`validate_envelope`.
        catalog_id: Owning catalog id; defaults to the Parrot custom catalog.
        is_primitive: ``True`` for an official Basic Catalog primitive — no
            ``lower()`` is required.
        allowed_parents: If set, restricts which component types this one may
            appear under.
        allowed_children: If set, restricts which component types this one
            may contain as ``child``/``children``.
        tool_only: Marks the component as tool-only (FEAT-527). LLM-produced
            envelopes containing it are rejected by :func:`validate_envelope`
            (same gate mechanism as ``requires_actions``).

    Returns:
        The class decorator.

    Raises:
        ComponentContractError: If the decorated class lacks a callable ``lower()``
            and is not registered with ``is_primitive=True``.
        CatalogError: If ``(catalog_id, name)`` is already registered to a
            DIFFERENT class (FEAT-529 Module 0 — the SAME name in a
            DIFFERENT catalog is allowed and does not raise; re-registering
            the identical ``(catalog_id, name, cls)`` triple is a no-op,
            preserving the Basic Catalog's idempotent re-registration
            pattern, e.g. ``basic_components()`` calling
            ``_register_primitives()`` on every invocation).
    """

    def decorator(cls: type) -> type:
        lower = getattr(cls, "lower", None)
        if not is_primitive and not callable(lower):
            raise ComponentContractError(
                f"Component {name!r} ({cls.__name__}) cannot register: it must "
                "implement a callable lower(self, component, data_model) -> BasicTree "
                "(spec G4 — lowering is enforced, not conventional), unless "
                "registered with is_primitive=True."
            )
        key = (catalog_id, name)
        existing = _CATALOG.get(key)
        if existing is not None and existing.component_cls is not cls:
            raise CatalogError(
                f"Component {name!r} is already registered under catalog {catalog_id!r} "
                f"(by {existing.component_cls.__name__!r})."
            )
        definition = ComponentDefinition(
            name=name,
            catalog_id=catalog_id,
            schema=dict(getattr(cls, "SCHEMA", {}) or {}),
            instructions=str(getattr(cls, "INSTRUCTIONS", "") or ""),
            requires_actions=requires_actions,
            is_primitive=is_primitive,
            allowed_parents=allowed_parents,
            allowed_children=allowed_children,
            tool_only=tool_only,
        )
        _CATALOG[key] = RegisteredComponent(definition=definition, component_cls=cls)
        # Attach for convenient access from instances / renderers. No per-component log line: a
        # catalog package reports once via log_catalog_summary() after its import-time registration.
        cls.definition = definition  # type: ignore[attr-defined]
        return cls

    return decorator


def unregister_component(name: str, catalog_id: str = DEFAULT_CATALOG_ID) -> None:
    """Remove a component from the catalog (primarily for test isolation).

    Args:
        name: The component name.
        catalog_id: The catalog it was registered under. Defaults to the
            Parrot catalog (matches :func:`register_component`'s default),
            so existing bare ``unregister_component(name)`` call sites keep
            working unchanged.
    """
    _CATALOG.pop((catalog_id, name), None)


def get_component(name: str, catalog_id: str | None = None) -> RegisteredComponent:
    """Return the registered component for ``name``.

    Args:
        name: The component name.
        catalog_id: When given, an exact ``(catalog_id, name)`` lookup. When
            omitted (the default — every pre-FEAT-529 call site), resolves
            to the unique catalog registering ``name``; if more than one
            catalog does, raises :class:`CatalogError` naming the candidates
            (FEAT-529 Module 0 — no name is ambiguous today; the
            ``a2ui-viz-core-charts`` sibling spec is expected to introduce
            the first one, at which point its call sites must pass
            ``catalog_id`` explicitly).

    Raises:
        KeyError: If ``name`` is not registered under ``catalog_id`` (when
            given), or not registered under ANY catalog (when omitted).
        CatalogError: If ``catalog_id`` is omitted and ``name`` is registered
            under more than one catalog.
    """
    if catalog_id is not None:
        try:
            return _CATALOG[(catalog_id, name)]
        except KeyError as exc:
            raise KeyError(f"No component {name!r} registered under catalog {catalog_id!r}.") from exc

    matches = [(cid, entry) for (cid, nm), entry in _CATALOG.items() if nm == name]
    if not matches:
        raise KeyError(name)
    if len(matches) > 1:
        candidates = sorted(cid for cid, _ in matches)
        error = CatalogError(
            f"Component name {name!r} is ambiguous: registered under multiple "
            f"catalogs {candidates}. Pass catalog_id= explicitly."
        )
        # Set post-construction (not a `CatalogError.__init__` kwarg — that
        # class is shared, untouched, base-catalog machinery, spec §7 out of
        # scope for this task) so callers can inspect the candidate ids
        # without parsing the message.
        error.candidates = candidates
        raise error
    return matches[0][1]


def list_components(catalog_id: str | None = None) -> list[ComponentDefinition]:
    """Return the definitions of registered components (name-sorted).

    Args:
        catalog_id: When given, only components registered under this
            catalog. ``None`` (default) returns every registered component
            across every catalog (today's behavior, preserved).
    """
    entries = _CATALOG.values()
    if catalog_id is not None:
        entries = [entry for entry in entries if entry.definition.catalog_id == catalog_id]
    return [entry.definition for entry in sorted(entries, key=lambda e: (e.definition.name, e.definition.catalog_id))]


def register_function(definition: FunctionDefinition) -> None:
    """Register a catalog function definition (primarily the Basic Catalog's 14).

    Args:
        definition: The function's :class:`FunctionDefinition`.
    """
    _FUNCTIONS[definition.name] = definition


def log_catalog_summary(catalog_id: str) -> None:
    """Log ONE debug line with what ``catalog_id`` has registered so far.

    Called once by each catalog package (``basic``, ``parrot``, ``viz_core``) at the end of its
    import-time registration, instead of one line per component and per function.

    Args:
        catalog_id: The catalog to summarise.
    """
    components = sum(1 for cid, _ in _CATALOG if cid == catalog_id)
    functions = sum(1 for d in _FUNCTIONS.values() if d.catalog_id == catalog_id)
    logger.debug("Registered A2UI catalog %r: %d components, %d functions", catalog_id, components, functions)


def get_function(name: str) -> FunctionDefinition:
    """Return the registered function definition for ``name``.

    Raises:
        KeyError: If ``name`` is not registered.
    """
    return _FUNCTIONS[name]


def list_functions() -> list[FunctionDefinition]:
    """Return all registered function definitions (name-sorted)."""
    return [d for _, d in sorted(_FUNCTIONS.items())]


def catalog_header_instructions(catalog_id: str) -> str | None:
    """Return ``catalog_id``'s own header-level instructions block, if any.

    Unlike a component's per-name ``instructions`` (folded into
    :func:`catalog_instructions` as ``"<name>: <instructions>"`` lines), a
    catalog HEADER is guidance that applies to the whole catalog regardless
    of which (or how many) of its components are registered — e.g. the
    viz-core catalog's nine guideline rules (FEAT-529 Module 0). The Parrot
    catalog's header is its agent guide (FEAT-950), rebuilt on every call so a
    flipped phase gate shows up at once; the Basic catalog has none.

    Args:
        catalog_id: The catalog id.

    Returns:
        The header text, or ``None`` if that catalog declares no header.
    """
    from parrot.outputs.a2ui.catalog import viz_core  # local: see _component_exists note

    if catalog_id == viz_core.VIZ_CORE_CATALOG_ID:
        return viz_core.VIZ_CORE_INSTRUCTIONS
    if catalog_id == DEFAULT_CATALOG_ID:
        # Local import: the guide imports the Parrot components, which import this module.
        from parrot.outputs.a2ui.catalog.parrot.guide import build_guide

        return build_guide()
    return None


def instructions_text(definition: ComponentDefinition) -> str:
    """A component's instructions with the Parrot phase-gated prose resolved against the current gate."""
    if definition.catalog_id != DEFAULT_CATALOG_ID:
        return definition.instructions
    from parrot.outputs.a2ui.catalog.parrot._interactions import render_instructions

    return render_instructions(definition.instructions)


def catalog_instructions(catalog_ids: Sequence[str] | None = None) -> str:
    """Aggregate registered components' embedded ``instructions`` for the LLM producer.

    Args:
        catalog_ids: When given, scopes the aggregate to only these catalogs:
            each catalog's own header block (:func:`catalog_header_instructions`,
            if any) followed by ``"<name>: <instructions>"`` lines for
            components registered under one of these ids. ``None`` (default)
            aggregates every registered catalog (today's behavior), prefixed
            by the header of every catalog that declares one.

    Returns:
        A newline-joined instructions block.
    """
    # NOTE (bug fix, TASK-2535): a prior `.rstrip(": ")` here would silently
    # eat a legitimate trailing colon/space from an instructions string that
    # happened to end that way — `list_components()` is already filtered to
    # `d.instructions` truthy, so no stripping is needed at all.
    if catalog_ids is None:
        defs = list_components()
        header_ids = sorted({d.catalog_id for d in defs})
    else:
        catalog_id_set = set(catalog_ids)
        defs = [d for d in list_components() if d.catalog_id in catalog_id_set]
        header_ids = list(catalog_ids)

    headers = [h for h in (catalog_header_instructions(cid) for cid in header_ids) if h]
    from parrot.outputs.a2ui.catalog.parrot._interactions import component_offered  # local: import cycle

    defs = [d for d in defs if d.catalog_id != DEFAULT_CATALOG_ID or component_offered(d.name)]
    lines = [f"{d.name}: {instructions_text(d)}" for d in defs if d.instructions]
    return "\n".join([*headers, *lines])


def resolve_catalog(component_catalog_id: str | None, surface_catalog_id: str | None) -> str:
    """Resolve the effective catalog id for a component (spec §2 G2).

    Precedence: the component's own ``catalogId`` wins; otherwise the
    surface's default ``catalogId`` applies.

    Args:
        component_catalog_id: The component's own ``catalogId``, if any.
        surface_catalog_id: The surface's default ``catalogId``, if any.

    Returns:
        The resolved catalog id.

    Raises:
        CatalogValidationError: (code ``CATALOG_UNRESOLVED``) if neither is set.
    """
    resolved = component_catalog_id or surface_catalog_id
    if not resolved:
        raise CatalogValidationError(
            "Component has no catalogId and its surface has no default "
            "catalogId — cannot resolve which catalog to validate against.",
            code=CATALOG_UNRESOLVED,
        )
    return resolved


def _basic_component_names() -> frozenset[str]:
    """The 18 official Basic Catalog primitive names (source of truth: vendored JSON)."""
    from parrot.outputs.a2ui.catalog import basic  # local: see note below

    return frozenset(basic.load_spec("catalog")["components"].keys())


def _component_exists(name: str, resolved_catalog_id: str) -> bool:
    """Whether ``name`` is a known component under ``resolved_catalog_id``.

    Checks the vendored Basic Catalog JSON directly (source of truth, since
    the Python registry has no basic primitives registered until TASK-2536)
    and/or the Python registry (Parrot catalog components, TASK-2539+).
    Per spec G2, the Parrot catalog `$ref`-includes the Basic Catalog, so a
    component resolved against :data:`DEFAULT_CATALOG_ID` may be either.

    NOTE: ``parrot.outputs.a2ui.catalog.basic`` is imported LOCALLY (here and
    in :func:`_basic_component_names`/:func:`validate_message`), never at
    this module's top level. ``catalog.basic`` (TASK-2536) registers its 18
    primitives via ``register_component`` from THIS module at its own
    import time — a top-level ``from parrot.outputs.a2ui.catalog import
    basic`` here would deadlock that as a circular import (this module
    would not yet have defined ``register_component`` when ``catalog.basic``
    tries to import it back).
    """
    from parrot.outputs.a2ui.catalog import basic

    if resolved_catalog_id == basic.BASIC_CATALOG_ID:
        return name in _basic_component_names()
    if resolved_catalog_id == DEFAULT_CATALOG_ID:
        if name in _basic_component_names():
            return True
        from parrot.outputs.a2ui.catalog.parrot._interactions import component_offered  # local: import cycle

        return (DEFAULT_CATALOG_ID, name) in _CATALOG and component_offered(name)
    return (resolved_catalog_id, name) in _CATALOG


#: Serializes access to :func:`_unicode_aware_jsonschema`'s module-global patch
#: (jsonschema itself has no per-call regex-engine hook — see its docstring).
_UNICODE_JSONSCHEMA_LOCK = threading.Lock()


@contextlib.contextmanager
def _unicode_aware_jsonschema():
    """Patch ``jsonschema``'s internal ``re`` references to a Unicode-property-aware engine.

    The vendored ``common_types.json#/$defs/Extensions`` pattern
    (``^[\\p{XID_Start}_][\\p{XID_Continue}]*$``, spec §7 "claves UAX #31")
    uses PCRE/ECMA-style ``\\p{}`` Unicode property escapes that Python's
    stdlib ``re`` module does not support (``re.error: bad escape \\p``).
    ``jsonschema``'s ``pattern``/``patternProperties``/``additionalProperties``/
    ``unevaluatedProperties`` keywords all resolve this pattern via plain
    module-level ``re`` references in ``jsonschema._keywords``/
    ``jsonschema._utils`` — with no per-call regex-engine hook to override
    instead. Every envelope carrying a non-empty ``metadata.extensions``
    (i.e. virtually every LOWERED Parrot-catalog component — this is how
    presentation semantics like ``parrot_role``/``parrot_variant`` are
    carried, spec G4) would otherwise crash validation entirely instead of
    passing/failing it (surfaced by TASK-2548's conformance sweep — this was
    never previously exercised because ``test_validate_message_agent_to_renderer``,
    TASK-2535, only ever validated a plain ``BASIC_CATALOG_ID`` envelope with
    no ``metadata.extensions``).

    Swaps in the ``regex`` package (drop-in ``re``-API-compatible, supports
    ``\\p{}``) for the duration of one ``validate_message`` call when
    importable — restored in a ``finally`` (lock-serialized: this mutates
    shared module state, so concurrent callers must not interleave the
    swap). A no-op when ``regex`` is unavailable (only patterns that use
    ``\\p{}`` were ever broken; everything else validates exactly as before).
    """
    try:
        import regex as _regex
    except ImportError:
        yield
        return

    import jsonschema._keywords as _kw
    import jsonschema._utils as _ut

    with _UNICODE_JSONSCHEMA_LOCK:
        original = (_kw.re, _ut.re)
        _kw.re, _ut.re = _regex, _regex
        try:
            yield
        finally:
            _kw.re, _ut.re = original


def validate_message(message: A2UIAgentMessage | A2UIRendererMessage) -> None:
    """Validate a full v1.0 envelope against the official wire JSON Schemas.

    Args:
        message: An :class:`A2UIAgentMessage` or :class:`A2UIRendererMessage`.

    Raises:
        TypeError: If ``message`` is neither envelope type.
        jsonschema.exceptions.ValidationError: If it does not match the
            corresponding official schema (``agent_to_renderer.json`` /
            ``renderer_to_agent.json``).
    """
    from parrot.outputs.a2ui.catalog import basic
    from parrot.outputs.a2ui.serialization import serialize

    if isinstance(message, A2UIAgentMessage):
        schema_name = "agent_to_renderer"
    elif isinstance(message, A2UIRendererMessage):
        schema_name = "renderer_to_agent"
    else:
        raise TypeError(
            f"validate_message expects an A2UIAgentMessage or A2UIRendererMessage, " f"got {type(message)!r}."
        )

    payload = serialize(message)
    schema = basic.load_spec(schema_name)
    registry = basic.schema_registry()
    validator_cls = jsonschema.validators.validator_for(schema)
    with _unicode_aware_jsonschema():
        validator_cls(schema, registry=registry).validate(payload)


def _child_ids(component: Component) -> list[str]:
    """Every child component id ``component`` references (``child``/``children``)."""
    ids: list[str] = []
    if component.child is not None:
        ids.append(component.child)
    if isinstance(component.children, list):
        ids.extend(component.children)
    elif isinstance(component.children, ChildTemplate):
        ids.append(component.children.component_id)
    return ids


_DATA_SOURCES_KEY = "parrot_data_sources"
#: A FilterBar ``filters[].param.source`` names no key of ``parrot_data_sources`` (FEAT-611 M4).
FILTER_PARAM_UNKNOWN_SOURCE = "FILTER_PARAM_UNKNOWN_SOURCE"
#: A FilterBar ``filters[].param.name`` is not declared in that source's ``params``, or is ``locked`` (FEAT-611 M4).
FILTER_PARAM_UNDECLARED = "FILTER_PARAM_UNDECLARED"


def _binding_paths(value: Any) -> list[str]:
    """Collect every ``{"path": "..."}`` binding pointer nested in a prop value."""
    if isinstance(value, dict):
        paths = [value["path"]] if isinstance(value.get("path"), str) else []
        for child in value.values():
            paths.extend(_binding_paths(child))
        return paths
    if isinstance(value, list):
        return [path for child in value for path in _binding_paths(child)]
    return []


def _host_param_not_editable(source: Any, name: str) -> bool:
    """FEAT-972: a host source's declared parameter with ``editable: false`` cannot be a FilterBar target."""
    return (
        getattr(source, "kind", None) == "host_endpoint"
        and name in source.params
        and source.params[name].editable is False
    )


def _validate_filter_params(
    envelope: CreateSurface,
    sources: dict[str, Any],
    issues: list[dict[str, Any]],
) -> None:
    """Append FilterBar ``filters[].param`` binding issues without raising.

    Emits ``FILTER_PARAM_UNKNOWN_SOURCE`` when ``param.source`` is not a parsed
    source key, and ``FILTER_PARAM_UNDECLARED`` when ``param.name`` is not in that
    source's ``params`` or is ``locked``. At most one issue is emitted per filter.
    Malformed filters/params are skipped: the FilterBar JSON schema owns shape errors.

    Args:
        envelope: The ``createSurface`` envelope being validated.
        sources: The parsed ``LinkedSources(...).root`` mapping (key -> LinkedDataSource).
        issues: Accumulator that receives issue dicts (``code``, ``path``, ``message``).
    """
    from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix  # local: gate read at call time

    gate_open = _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES
    for comp in envelope.components:
        if comp.component != "FilterBar":
            continue
        filters = (comp.model_extra or {}).get("filters") or []
        if not isinstance(filters, list):
            continue
        for index, flt in enumerate(filters):
            param = flt.get("param") if isinstance(flt, dict) else None
            if not isinstance(param, dict):
                continue
            if gate_open and flt.get("control") == "dateRange":
                _validate_date_range_param(comp.id, index, param, sources, issues)
                continue
            source_key, name = param.get("source"), param.get("name")
            if not isinstance(source_key, str) or not isinstance(name, str):
                continue
            path = f"{comp.id}.filters[{index}].param"
            if source_key not in sources:
                issues.append(
                    {
                        "code": FILTER_PARAM_UNKNOWN_SOURCE,
                        "path": path,
                        "message": f"FilterBar param source {source_key!r} is not a key of {_DATA_SOURCES_KEY}.",
                    }
                )
                continue
            source = sources[source_key]
            if getattr(source, "kind", "query_slug") == "derived":
                issues.append(
                    {
                        "code": FILTER_PARAM_UNDECLARED,
                        "path": path,
                        "message": f"FilterBar param {name!r} targets derived source {source_key!r}, which takes no params.",
                    }
                )
            elif name in source.locked:
                issues.append(
                    {
                        "code": FILTER_PARAM_UNDECLARED,
                        "path": path,
                        "message": f"FilterBar param {name!r} is locked on source {source_key!r}.",
                    }
                )
            elif name not in source.params:
                issues.append(
                    {
                        "code": FILTER_PARAM_UNDECLARED,
                        "path": path,
                        "message": f"FilterBar param {name!r} is undeclared on source {source_key!r}.",
                    }
                )
            elif _host_param_not_editable(source, name):
                issues.append(
                    {
                        "code": FILTER_PARAM_UNDECLARED,
                        "path": path,
                        "message": f"FilterBar param {name!r} is not editable on source {source_key!r}.",
                    }
                )


def _validate_date_range_param(
    comp_id: str, index: int, param: dict[str, Any], sources: dict[str, Any], issues: list[dict[str, Any]]
) -> None:
    """Validate a ``dateRange`` filter's ``param: {source, from, to}`` (FEAT-967); at most one issue per filter.

    Malformed shapes (non-string source/endpoints) are skipped: ``FILTER_SHAPE_INVALID`` owns them.
    """
    source_key, endpoints = param.get("source"), (("from", param.get("from")), ("to", param.get("to")))
    if not isinstance(source_key, str) or not all(isinstance(value, str) for _, value in endpoints):
        return
    path = f"{comp_id}.filters[{index}].param"
    if source_key not in sources:
        issues.append(
            {
                "code": FILTER_PARAM_UNKNOWN_SOURCE,
                "path": path,
                "message": f"FilterBar param source {source_key!r} is not a key of {_DATA_SOURCES_KEY}.",
            }
        )
        return
    source = sources[source_key]
    if getattr(source, "kind", "query_slug") == "derived":
        issues.append(
            {
                "code": FILTER_PARAM_UNDECLARED,
                "path": path,
                "message": f"FilterBar dateRange param targets derived source {source_key!r}, which takes no params.",
            }
        )
        return
    for label, endpoint in endpoints:
        if endpoint in source.locked:
            problem = "is locked"
        elif endpoint not in source.params:
            problem = "is undeclared"
        elif _host_param_not_editable(source, endpoint):
            problem = "is not editable"
        else:
            continue
        issues.append(
            {
                "code": FILTER_PARAM_UNDECLARED,
                "path": path,
                "message": f"FilterBar dateRange param '{label}' {endpoint!r} {problem} on source {source_key!r}.",
            }
        )
        return


def _normalise_filter_source(written: Any) -> str | None:
    """Normalise a FilterBar ``source`` to a bare key (FEAT-1078 parity; spec §2 table).

    ``/data/<id>`` → ``<id>``; ``/<key>/rows`` → ``<key>``; a bare ``<key>`` → itself; anything else → ``None``.
    """
    if not isinstance(written, str) or not written:
        return None
    if not written.startswith("/"):
        return written
    parts = [p.replace("~1", "/").replace("~0", "~") for p in written[1:].split("/")]
    if len(parts) == 2 and parts[0] == "data" and parts[1]:
        return parts[1]
    if len(parts) == 2 and parts[1] == "rows" and parts[0]:
        return parts[0]
    return None


def _resolve_filter_source(key: str, lanes: Mapping[str, Any], data_model: Mapping[str, Any]) -> tuple[str, Any] | None:
    """Resolve a bare key in svelte's order: lane, ``dataModel.data.<k>``, ``dataModel.<k>.rows``."""
    if key in lanes:
        return "lane", lanes[key]
    baked = data_model.get("data")
    if isinstance(baked, dict) and isinstance(baked.get(key), list):
        return "baked", baked[key]
    inline = data_model.get(key)
    if isinstance(inline, dict) and isinstance(inline.get("rows"), list):
        return "inline", inline["rows"]
    return None


def _filter_row_candidates(envelope: CreateSurface, data_model: Mapping[str, Any]) -> dict[str, list[Any]]:
    """Inspectable non-empty inline row lists usable for source inference, keyed by pointer.

    Excludes pointers bound only by ``Chart.data.path`` (chart row sets never count) and counts an aliased
    list once.
    """
    chart_ptrs: set[str] = set()
    other_ptrs: set[str] = set()
    for comp in envelope.components:
        for value in (comp.model_extra or {}).values():
            (chart_ptrs if comp.component == "Chart" else other_ptrs).update(_binding_paths(value))
    chart_only = chart_ptrs - other_ptrs
    found: dict[str, list[Any]] = {}
    baked = data_model.get("data")
    if isinstance(baked, dict):
        for ident, rows in baked.items():
            if isinstance(rows, list):
                found[f"/data/{ident}"] = rows
    for key, value in data_model.items():
        if key == "data":
            continue
        if isinstance(value, list):
            found[f"/{key}"] = value
        elif isinstance(value, dict) and isinstance(value.get("rows"), list):
            found[f"/{key}/rows"] = value["rows"]
    seen: set[int] = set()
    out: dict[str, list[Any]] = {}
    for pointer, rows in found.items():
        if not rows or pointer in chart_only or id(rows) in seen:
            continue
        seen.add(id(rows))
        out[pointer] = rows
    return out


def _validate_filter_sources(envelope: CreateSurface, issues: list[dict[str, Any]]) -> None:
    """Append FILTER_SOURCE_AMBIGUOUS / FILTER_COLUMN_ABSENT / FILTER_DATE_RANGE_SOURCE for opted-in FilterBars.

    Raises only what the envelope proves (spec §2): an unresolvable source is not an error; unknown lane
    columns and incomplete inventories never produce a hard finding. Never raises.
    """
    from pydantic import ValidationError

    from parrot.outputs.a2ui.catalog._conformance import _is_opted_in
    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedSources

    meta = envelope.metadata
    raw = meta.extensions.root.get(_DATA_SOURCES_KEY) if meta is not None and meta.extensions is not None else None
    try:
        lanes = LinkedSources.model_validate(raw).root if raw else {}
    except ValidationError:
        return  # DATA_SOURCE_INVALID is already reported; lane precedence cannot be proven
    data_model = envelope.data_model if isinstance(envelope.data_model, dict) else {}
    candidates: dict[str, list[Any]] | None = None
    for comp in envelope.components:
        if comp.component != "FilterBar":
            continue
        props = comp.model_extra or {}
        if not _is_opted_in(props):
            continue
        filters = props.get("filters") if isinstance(props.get("filters"), list) else []
        for index, flt in enumerate(filters):
            if not isinstance(flt, dict):
                continue
            is_range = flt.get("control") == "dateRange"
            ref = flt.get("boundsFrom") if is_range else flt.get("optionsFrom")
            if not isinstance(ref, dict):
                ref = flt.get("optionsFrom") or flt.get("boundsFrom")
            if not isinstance(ref, dict):
                continue
            column = ref.get("column") if isinstance(ref.get("column"), str) else flt.get("column")
            if not isinstance(column, str) or not column:
                continue
            path = f"{comp.id}.filters[{index}]"
            written = ref.get("source")
            if written is None:
                if candidates is None:
                    candidates = _filter_row_candidates(envelope, data_model)
                proven = [
                    pointer
                    for pointer, rows in candidates.items()
                    if any(isinstance(row, dict) and column in row for row in rows)
                ]
                if len(proven) >= 2:
                    issues.append(
                        {
                            "code": FILTER_SOURCE_AMBIGUOUS,
                            "path": path,
                            "message": (
                                f"FilterBar column {column!r} is carried by several row sets ({', '.join(sorted(proven))}); "
                                "name one with `source`."
                            ),
                        }
                    )
                continue
            key = _normalise_filter_source(written)
            resolved = _resolve_filter_source(key, lanes, data_model) if key is not None else None
            if resolved is None:
                continue  # unresolvable is not an error here: baked rows may come later, the renderer degrades
            kind, target = resolved
            if kind == "lane":
                if is_range and (isinstance(target, DerivedDataSource) or getattr(target.transform, "python", None) is not None):
                    issues.append(
                        {
                            "code": FILTER_DATE_RANGE_SOURCE,
                            "path": path,
                            "message": f"FilterBar dateRange source {key!r} is not offered for date ranges (derived or python-transformed).",
                        }
                    )
                continue
            if isinstance(target, list) and target and not any(isinstance(r, dict) and column in r for r in target):
                issues.append(
                    {
                        "code": FILTER_COLUMN_ABSENT,
                        "path": path,
                        "message": f"FilterBar source {key!r} has rows but none carries column {column!r}.",
                    }
                )


def _validate_mermaid_sources(envelope: CreateSurface | UpdateComponents, issues: list[dict[str, Any]]) -> None:
    """Append one issue per :func:`check_mermaid_source` finding for every ``MermaidDiagram`` component.

    Runs for EVERY origin and for BOTH CreateSurface and UpdateComponents (FEAT-753 G2). Each issue is
    ``{"code", "message", "path": <component id>}``. A missing/non-string ``source`` is reported as
    ``MERMAID_SOURCE_TOO_LARGE`` ("empty source").
    """
    for comp in envelope.components:
        if comp.component != "MermaidDiagram":
            continue
        props = comp.model_extra or {}
        source = props.get("source")
        if not isinstance(source, str):
            source = ""
        declared = props.get("diagramType")
        for finding in check_mermaid_source(source, declared_type=declared if isinstance(declared, str) else None):
            issues.append({"code": finding["code"], "message": finding["message"], "path": comp.id})


def _validate_linked_sources(
    envelope: CreateSurface,
    *,
    origin: ProducerOrigin,
    issues: list[dict[str, Any]],
) -> None:
    """Append surface-level linked-source validation issues without raising."""
    meta = envelope.metadata
    raw = meta.extensions.root.get(_DATA_SOURCES_KEY) if meta is not None and meta.extensions is not None else None
    if not raw:
        return
    if origin is ProducerOrigin.LLM:
        issues.append(
            {
                "code": DATA_SOURCES_NOT_ALLOWED_FOR_LLM,
                "path": _DATA_SOURCES_KEY,
                "message": "LLM-produced envelopes may not carry linked data-source descriptors.",
            }
        )
        return

    from pydantic import ValidationError

    from parrot.outputs.a2ui.linked.conditions import derive_conditions
    from parrot.outputs.a2ui.linked.models import DerivedDataSource, LinkedDataSource, LinkedSources

    try:
        sources = LinkedSources.model_validate(raw).root
    except ValidationError as exc:
        for err in exc.errors():
            issues.append(
                {
                    "code": DATA_SOURCE_INVALID,
                    "path": _DATA_SOURCES_KEY,
                    "message": f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}",
                }
            )
        return

    bound_roots = {
        path.split("/")[1]
        for component in envelope.components
        for value in (component.model_extra or {}).values()
        for path in _binding_paths(value)
        if path.startswith("/") and len(path.split("/")) > 1
    }
    manifest = None
    for key, source in sources.items():
        path = f"{_DATA_SOURCES_KEY}.{key}"
        target_root = source.target.split("/")[1].replace("~1", "/").replace("~0", "~")
        if target_root not in envelope.data_model and target_root not in bound_roots:
            issues.append(
                {
                    "code": DATA_SOURCE_INVALID,
                    "path": path,
                    "message": f"Source target root {target_root!r} is not present in dataModel or a component binding.",
                }
            )
        if isinstance(source, DerivedDataSource):
            parent = sources.get(source.from_)
            if parent is None or source.from_ == key:
                issues.append(
                    {
                        "code": DATA_SOURCE_INVALID,
                        "path": path,
                        "message": f"Derived source names an invalid parent key: {source.from_!r}.",
                    }
                )
            elif parent.transform is not None and parent.transform.ref is not None:
                issues.append(
                    {
                        "code": DATA_SOURCE_INVALID,
                        "path": path,
                        "message": f"Derived source parent {source.from_!r} uses a renderer-side transform ref.",
                    }
                )
        else:
            missing_locked = [name for name in source.locked if name not in source.params]
            if missing_locked:
                issues.append(
                    {
                        "code": DATA_SOURCE_INVALID,
                        "path": path,
                        "message": f"Locked parameter names are not declared in params: {missing_locked}.",
                    }
                )
        if source.transform is not None and source.transform.ops is not None:
            for operation in source.transform.ops:
                if operation.op == "join":
                    sibling_keys = [operation.with_]
                elif operation.op == "union":
                    sibling_keys = operation.sources
                else:
                    continue
                unknown_keys = [sibling for sibling in sibling_keys if sibling not in sources or sibling == key]
                if unknown_keys:
                    issues.append(
                        {
                            "code": DATA_SOURCE_INVALID,
                            "path": path,
                            "message": f"Source transform names invalid sibling keys: {unknown_keys}.",
                        }
                    )
        if isinstance(source, DerivedDataSource):
            continue  # no request/conditions/ref on a derived source (its model already enforces ops-only)
        if isinstance(source, LinkedDataSource):  # a host source carries no request/conditions (FEAT-972)
            locked = {name: source.conditions.get(name) for name in source.locked}
            if source.conditions != derive_conditions(source.request, locked=locked):
                issues.append(
                    {
                        "code": DATA_SOURCE_INVALID,
                        "path": path,
                        "message": "Source conditions do not match the derived request conditions.",
                    }
                )
        if source.transform is not None and source.transform.ref is not None:
            if manifest is None:
                from parrot.outputs.a2ui.linked.manifest import load_manifest

                manifest = load_manifest() or False
            if manifest is False or source.transform.ref.name not in manifest.entries:
                issues.append(
                    {
                        "code": TRANSFORM_REF_UNKNOWN,
                        "path": path,
                        "message": f"Transform reference {source.transform.ref.name!r} is not in the manifest.",
                    }
                )
    # Dependency cycles (derived `from`, join.with, union.sources) can never execute on any lane: report every
    # member once. Missing/self references are already reported above (and taint their transitive dependents), so
    # only the remaining structurally-failed keys are cycle members.
    from parrot.outputs.a2ui.linked.executor import dependencies_of, execution_order

    _, failed = execution_order(sources)
    tainted = {
        key for key in sources if any(ref not in sources or ref == key for ref in dependencies_of(sources[key]))
    }
    changed = True
    while changed:
        changed = False
        for key in sources:
            if key not in tainted and any(ref in tainted for ref in dependencies_of(sources[key])):
                tainted.add(key)
                changed = True
    for key in failed:
        if key not in tainted:
            issues.append(
                {
                    "code": DATA_SOURCE_INVALID,
                    "path": f"{_DATA_SOURCES_KEY}.{key}",
                    "message": f"Source {key!r} is part of a dependency cycle (or depends on one).",
                }
            )
    _validate_filter_params(envelope, sources, issues)


def validate_envelope(
    envelope: CreateSurface | UpdateComponents,
    *,
    origin: ProducerOrigin = ProducerOrigin.TOOL,
    surface_catalog_id: str | None = None,
    props_mode: Literal["report", "raise"] = "report",
    allow_interactions: bool = True,
    existing_components: Mapping[str, Component] | None = None,
) -> None:
    """Validate a v1.0 envelope's components against the catalog + structure rules.

    Reports ALL problems found (not just the first), so a producer's retry
    loop can re-prompt with full error context (spec §7).

    Checks:

    * Every component's ``catalogId`` resolves (:func:`resolve_catalog`) and
      names a known component (``UNKNOWN_COMPONENT``/``CATALOG_UNRESOLVED``).
    * Exactly one component has ``id == "root"`` (``MISSING_ROOT``).
    * No two components share an ``id`` (``DUPLICATE_ID``).
    * Every ``child``/``children`` reference points at an existing id
      (``DANGLING_CHILD``).
    * ``allowed_parents``/``allowed_children`` (when declared) are respected
      (``UNALLOWED_PARENT``/``UNALLOWED_CHILD``).
    * For ``origin=LLM``, no component carries a non-null ``action`` OR is
      registered with ``requires_actions=True``
      (``ACTION_NOT_ALLOWED_FOR_LLM`` — G2/D10b gate).
    * For ``origin=LLM``, no component is registered with ``tool_only=True``
      (``TOOL_ONLY_NOT_ALLOWED_FOR_LLM`` — FEAT-527 gate; e.g.
      ``HtmlDocument``, which carries raw HTML and may only be emitted by
      deterministic tool producers).
    * For ``origin=LLM``, ``Chart``/``DataTable``/``Map`` components do not
      inline a ``data``/``datasets`` row list — only a ``{"path": ...}``
      data-model binding is allowed (``INLINE_DATA_NOT_ALLOWED_FOR_LLM`` —
      FEAT-473 G8 gate; ``origin=TOOL`` surfaces, e.g. the structured-output
      adapter, are exempt and may inline rows directly).
    * Surface-level linked data-source descriptors are TOOL-origin only and
      structurally consistent with bindings, conditions, and transform refs.
    * FEAT-950 conformance (:mod:`parrot.outputs.a2ui.catalog._conformance`):
      reactions, events, targets, ``KPICard.aggregate`` and overlay chains are
      **hard** (always raised); cosmetic props are **soft** (logged in
      ``props_mode="report"``, raised in ``"raise"``).

    **Partial updates (D24).** For an :class:`UpdateComponents` with a trusted
    ``existing_components`` snapshot (id -> component), the patch is merged over
    it without mutating either input and the structural gates (root, references,
    parents/children, targets, overlays) run on the merged state; the origin
    gates (action, tool-only, inline data, ``Text`` extensions, ``event``
    actions) apply to the incoming components only, so unchanged TOOL-authored
    state is never retroactively rejected. Without a snapshot the root and
    references outside the patch are not provable: they are not raised, a
    ``VALIDATION_CONTEXT_INCOMPLETE`` diagnostic is logged, and locally provable
    errors still raise. Creates keep today's strict checks.

    Args:
        envelope: The :class:`CreateSurface`/:class:`UpdateComponents` envelope.
        origin: Producer origin. The action gate applies ONLY to
            :attr:`ProducerOrigin.LLM` envelopes.
        surface_catalog_id: The owning surface's default ``catalogId``. If
            omitted, falls back to ``envelope.catalog_id`` when present
            (``CreateSurface`` carries it; ``UpdateComponents`` does not, so
            callers updating an existing surface should pass it explicitly).
        props_mode: ``"report"`` (default) logs cosmetic findings; ``"raise"``
            raises them. Chosen by call site, never inferred from ``origin``.
        allow_interactions: ``False`` (inline surfaces) rejects ``interactions``
            on incoming components (``INTERACTION_NOT_ALLOWED_INLINE``).
        existing_components: Update-only: the surface's complete id -> component
            snapshot (D24).

    Raises (in addition to below):
        ValueError: If ``existing_components`` is given for a ``CreateSurface``.

    Raises:
        CatalogValidationError: Aggregating every problem found, via ``.issues``.
    """
    effective_surface_catalog_id = surface_catalog_id or getattr(envelope, "catalog_id", None)

    is_update = isinstance(envelope, UpdateComponents)
    if existing_components is not None and not is_update:
        raise ValueError("existing_components is only valid for an UpdateComponents envelope.")
    #: A partial update without a snapshot proves nothing about the root or outside references.
    partial_without_state = is_update and existing_components is None

    components = envelope.components  # incoming (the patch, or the whole create)
    ids = [c.id for c in components]
    id_counts: dict[str, int] = {}
    for cid in ids:
        id_counts[cid] = id_counts.get(cid, 0) + 1
    if existing_components is not None:
        merged_state: dict[str, Component] = dict(existing_components)
        for c in components:
            merged_state[c.id] = c
        all_components: list[Component] = list(merged_state.values())
    else:
        all_components = list(components)
    all_ids = [c.id for c in all_components]

    issues: list[dict[str, Any]] = []
    unknown_components: list[str] = []
    action_components: list[str] = []
    #: component id -> its resolved catalog id (FEAT-529 Module 0 — populated
    #: below as each component's catalog is resolved, so the keyed registry
    #: lookups later in this function use the SAME resolution instead of a
    #: bare-name `_CATALOG.get`, which would silently pick whichever catalog
    #: happened to insert last once names may collide across catalogs).
    resolved_catalog_by_id: dict[str, str] = {}

    if "root" not in all_ids and not partial_without_state:
        issues.append(
            {
                "code": MISSING_ROOT,
                "message": "No component with id 'root' found in the envelope.",
                "path": None,
            }
        )
    for cid, count in id_counts.items():
        if count > 1:
            issues.append(
                {
                    "code": DUPLICATE_ID,
                    "message": f"Component id {cid!r} is used {count} times.",
                    "path": cid,
                }
            )

    id_set = set(all_ids)
    if not partial_without_state:
        for comp in all_components:
            for child_id in _child_ids(comp):
                if child_id not in id_set:
                    issues.append(
                        {
                            "code": DANGLING_CHILD,
                            "message": f"Component {comp.id!r} references nonexistent child {child_id!r}.",
                            "path": comp.id,
                        }
                    )

    # Unchanged (snapshot) components only feed the keyed lookups below; the origin and
    # catalog findings concern the incoming components.
    for comp in all_components:
        if comp.id in id_counts:
            continue
        try:
            resolved_catalog_by_id[comp.id] = resolve_catalog(comp.catalog_id, effective_surface_catalog_id)
        except CatalogValidationError:
            pass

    for comp in components:
        resolved_catalog_id: str | None
        try:
            resolved_catalog_id = resolve_catalog(comp.catalog_id, effective_surface_catalog_id)
        except CatalogValidationError as exc:
            resolved_catalog_id = None
            issues.append({"code": exc.code, "message": str(exc), "path": comp.id})
        else:
            resolved_catalog_by_id[comp.id] = resolved_catalog_id
            if not _component_exists(comp.component, resolved_catalog_id):
                unknown_components.append(comp.component)
                issues.append(
                    {
                        "code": UNKNOWN_COMPONENT,
                        "message": (
                            f"Component {comp.component!r} (id={comp.id!r}) is not "
                            f"registered under catalog {resolved_catalog_id!r}."
                        ),
                        "path": comp.id,
                    }
                )

        # Keyed lookup (FEAT-529 Module 0): resolve against the SAME catalog id
        # just computed above, not a bare-name `_CATALOG.get` — a name may now
        # be registered under more than one catalog.
        entry_for_gate = _CATALOG.get((resolved_catalog_id, comp.component)) if resolved_catalog_id else None
        is_action_bearing = comp.action is not None or (
            entry_for_gate is not None and entry_for_gate.definition.requires_actions
        )
        if origin is ProducerOrigin.LLM and is_action_bearing:
            action_components.append(comp.component)
            issues.append(
                {
                    "code": ACTION_NOT_ALLOWED_FOR_LLM,
                    "message": (
                        f"LLM-produced envelopes may not contain an 'action' "
                        f"(component {comp.component!r}, id={comp.id!r})."
                    ),
                    "path": comp.id,
                }
            )

        if origin is ProducerOrigin.LLM and entry_for_gate is not None and entry_for_gate.definition.tool_only:
            issues.append(
                {
                    "code": TOOL_ONLY_NOT_ALLOWED_FOR_LLM,
                    "message": (
                        f"Component {comp.component!r} (id={comp.id!r}) is tool-only and "
                        "cannot appear in an LLM-produced envelope."
                    ),
                    "path": comp.id,
                }
            )

        if origin is ProducerOrigin.LLM and comp.component in _STRUCTURED_INLINE_DATA_COMPONENTS:
            extra = comp.model_extra or {}
            for field in _STRUCTURED_INLINE_DATA_FIELDS:
                if isinstance(extra.get(field), list):
                    issues.append(
                        {
                            "code": INLINE_DATA_NOT_ALLOWED_FOR_LLM,
                            "message": (
                                f"LLM-produced envelopes may not inline '{field}' rows on "
                                f"{comp.component!r} (id={comp.id!r}); use a "
                                '{"path": "/pointer"} data-model binding instead.'
                            ),
                            "path": comp.id,
                        }
                    )
            # Bug fix (post-review): a Map's OWN top-level `data`/`datasets`
            # is rarely used — the real per-component row binding for Map
            # lives PER-LAYER at `layers[i].data` (spec §2, /layers/<i>/features).
            # The top-level-only check above never inspected this nested
            # binding, so an LLM-origin envelope inlining rows under
            # `layers[i].data` was never rejected. Check it explicitly.
            if comp.component == "Map":
                for i, layer in enumerate(extra.get("layers") or []):
                    if isinstance(layer, dict) and isinstance(layer.get("data"), list):
                        issues.append(
                            {
                                "code": INLINE_DATA_NOT_ALLOWED_FOR_LLM,
                                "message": (
                                    f"LLM-produced envelopes may not inline 'data' rows on "
                                    f"Map layer {i} (id={comp.id!r}); use a "
                                    '{"path": "/pointer"} data-model binding instead.'
                                ),
                                "path": comp.id,
                            }
                        )

    by_id = {c.id: c for c in all_components}
    for comp in all_components:
        resolved = resolved_catalog_by_id.get(comp.id)
        entry = _CATALOG.get((resolved, comp.component)) if resolved else None
        allowed_children = entry.definition.allowed_children if entry else None
        for child_id in _child_ids(comp):
            child_comp = by_id.get(child_id)
            if child_comp is None:
                continue  # already reported as DANGLING_CHILD
            if allowed_children is not None and child_comp.component not in allowed_children:
                issues.append(
                    {
                        "code": UNALLOWED_CHILD,
                        "message": (
                            f"Component {comp.component!r} (id={comp.id!r}) does not "
                            f"allow child {child_comp.component!r} (id={child_id!r})."
                        ),
                        "path": comp.id,
                    }
                )
            child_resolved = resolved_catalog_by_id.get(child_comp.id)
            child_entry = _CATALOG.get((child_resolved, child_comp.component)) if child_resolved else None
            allowed_parents = child_entry.definition.allowed_parents if child_entry else None
            if allowed_parents is not None and comp.component not in allowed_parents:
                issues.append(
                    {
                        "code": UNALLOWED_PARENT,
                        "message": (
                            f"Component {child_comp.component!r} (id={child_id!r}) does "
                            f"not allow parent {comp.component!r} (id={comp.id!r})."
                        ),
                        "path": child_id,
                    }
                )

    if isinstance(envelope, CreateSurface):
        _validate_linked_sources(envelope, origin=origin, issues=issues)

    from parrot.outputs.a2ui.catalog.parrot import _interactions as _ix

    if isinstance(envelope, CreateSurface) and _ix.FILTERBAR_V2 in _ix.ENABLED_FEATURES:
        _validate_filter_sources(envelope, issues)

    _validate_mermaid_sources(envelope, issues)

    # FEAT-950: props (soft), interactions / aggregate / overlay chains (hard). Imported lazily:
    # `_conformance` imports this module.
    from parrot.outputs.a2ui.catalog._conformance import validate_components

    for finding in validate_components(
        components,
        origin=origin,
        surface_catalog_id=effective_surface_catalog_id,
        is_update=is_update,
        existing_components=existing_components,
        props_mode=props_mode,
        allow_interactions=allow_interactions,
        data_model=getattr(envelope, "data_model", None),
    ):
        if finding["severity"] == "hard":
            issues.append({k: finding[k] for k in ("code", "message", "path")})
        else:
            logger.warning("A2UI conformance %s: %s", finding["code"], finding["message"])

    if issues:
        summary = "; ".join(f"{i['code']}: {i['message']}" for i in issues)
        raise CatalogValidationError(
            summary,
            issues=issues,
            unknown_components=sorted(set(unknown_components)),
            action_components=sorted(set(action_components)),
        )
