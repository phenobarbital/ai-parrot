"""``export_catalog_definition`` — the parrot catalog's ``catalog_definition.json``
(Module 5, FEAT-470 TASK-2540); ``export_functions``/``agent_capabilities``
(FEAT-469 TASK-2571, spec §3 Module 4, goal G4).

Produces a document valid against the official ``catalog_definition.json``
schema (vendored, TASK-2534), describing the Parrot catalog
(:data:`~parrot.outputs.a2ui.catalog.base.DEFAULT_CATALOG_ID`) for consumption
by any A2UI-aware tool (LLM system prompt, external renderer catalog
resolution, ...). Basic Catalog components/functions are included by ``$ref``
(spec G2) rather than duplicated, so the Parrot catalog stays a thin overlay.

``export_functions()`` adds a THIRD source to the ``functions`` map: the
agent's own tools (a ``FunctionExecutor``, spec §2/G1). It never imports
``parrot.tools``/``parrot.memory`` — it only depends on the
``FunctionExecutor`` protocol's return type
(:class:`~parrot.outputs.a2ui.catalog.base.FunctionDefinition`), preserving
G8.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

from parrot.outputs.a2ui.catalog import (
    catalog_instructions,
    list_components,
    list_functions,
)
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, PARROT_CATALOG_VERSION
from parrot.outputs.a2ui.catalog.basic import (
    BASIC_CATALOG_ID,
    basic_components,
    load_spec,
)

if TYPE_CHECKING:  # pragma: no cover - import-rule guard (G8)
    from parrot.outputs.a2ui.runtime import FunctionExecutor

__all__ = [
    "agent_capabilities",
    "export_catalog_definition",
    "export_functions",
    "function_document",
    "write_catalog_definition",
]

logger = logging.getLogger(__name__)


def _is_xid_start_char(ch: str) -> bool:
    """True if ``ch`` alone is already a valid Python identifier (UAX #31 XID_Start-ish)."""
    return ch.isidentifier()


def _is_xid_continue_char(ch: str) -> bool:
    """True if ``ch`` is valid as a NON-leading identifier character (UAX #31 XID_Continue).

    A lone digit/combining char is not itself a valid identifier (fails
    ``isidentifier()``), but IS valid after a leading letter — probing with a
    harmless prefix (``"a"``) distinguishes "valid continuation char" from
    "not an identifier character at all" without hand-rolling Unicode tables.
    """
    probe = "a" + ch
    return len(probe) == 2 and probe.isidentifier()


def _sanitize_uax31_name(name: str) -> str:
    """Sanitize ``name`` into a UAX #31-conformant identifier.

    A2UI function names must be valid identifiers; ai-parrot tool names
    routinely contain ``-``/``.``. Every character that would break
    ``str.isidentifier()`` is replaced with ``_``, distinguishing the leading
    character (must satisfy XID_Start) from the rest (XID_Continue is more
    permissive — digits are fine there, not as the first character).

    Args:
        name: The original tool/function name.

    Returns:
        A UAX #31-conformant name. Idempotent: returns ``name`` unchanged if
        it is already a valid identifier.
    """
    if name.isidentifier():
        return name

    out: list[str] = []
    for index, ch in enumerate(name):
        if index == 0:
            out.append(ch if _is_xid_start_char(ch) else "_")
        else:
            out.append(ch if _is_xid_continue_char(ch) else "_")
    candidate = "".join(out)

    if not candidate or not candidate.isidentifier():
        # Extremely unlikely fallback (e.g. an empty/all-symbol name).
        candidate = f"fn_{abs(hash(name)) % 10**8}"
    return candidate


def function_document(
    name: str,
    args_schema: dict[str, Any],
    *,
    catalog_id: str,
    return_type: str,
    allowed_callers: str,
    requires_user_activation: bool,
) -> dict[str, Any]:
    """Build one catalog function entry (``FunctionCallValidationSchema`` wrapper).

    Shared by :func:`export_functions` and the catalog-function loop of
    :func:`export_catalog_definition`, so both produce identical entries.
    ``catalogId`` is optional but, when present, must equal ``catalog_id``;
    ``args`` is required whenever ``{}`` does not validate against
    ``args_schema``.

    Raises:
        ValueError: If ``requires_user_activation`` is set with a caller other
            than ``rendererOnly``.
    """
    if requires_user_activation and allowed_callers != "rendererOnly":
        raise ValueError(f"{name}: requiresUserActivation forces allowedCallers=rendererOnly")
    args = dict(args_schema) if args_schema else {"type": "object"}
    required = ["call"] if Draft202012Validator(args).is_valid({}) else ["call", "args"]
    return {
        "type": "object",
        "properties": {"call": {"const": name}, "catalogId": {"const": catalog_id}, "args": args},
        "required": required,
        "additionalProperties": False,
        "returnType": return_type,
        "allowedCallers": allowed_callers,
        "requiresUserActivation": requires_user_activation,
    }


def export_functions(executor: FunctionExecutor, *, catalog_id: str = DEFAULT_CATALOG_ID) -> dict[str, dict[str, Any]]:
    """Export ``executor``'s tools as A2UI ``functions`` (spec §2/G4).

    Names are sanitized to UAX #31 identifiers when needed (a warning is
    logged per sanitized name); the caller must NOT assume the returned keys
    equal ``FunctionDefinition.name`` verbatim. A tool whose (possibly
    sanitized) name collides with a Basic Catalog function, an existing
    parrot-catalog function, or another tool (post-sanitization) is a hard
    error — a silent overwrite would let a renderer invoke the wrong
    function.

    Tools already excluded from ``executor.list_functions()`` (i.e.
    ``a2ui_hidden=True``, TASK-2570) never reach this function at all.

    Args:
        executor: The agent's ``FunctionExecutor`` (``ToolManagerExecutor`` in
            production).

    Returns:
        ``{name: {..args schema.., "returnType", "allowedCallers",
        "requiresUserActivation"}}`` — the same flat shape
        :func:`export_catalog_definition` already uses for catalog-registered
        functions (``catalog_definition.json#/$defs/FunctionDefinition`` has
        ``unevaluatedProperties: false``, so the args schema keys and the
        three metadata keys must sit at the same level).

    Raises:
        ValueError: On any name collision (Basic Catalog, parrot catalog, or
            another tool after sanitization).
    """
    basic_names = set(load_spec("catalog")["functions"].keys())
    catalog_names = {definition.name for definition in list_functions()}

    functions: dict[str, dict[str, Any]] = {}
    sanitized_from: dict[str, str] = {}

    for definition in executor.list_functions():
        original_name = definition.name
        sanitized = _sanitize_uax31_name(original_name)
        if sanitized != original_name:
            logger.warning(
                "Sanitized A2UI function name %r -> %r to satisfy UAX #31 (Unicode identifier syntax).",
                original_name,
                sanitized,
            )

        if sanitized in basic_names or sanitized in catalog_names:
            raise ValueError(
                f"A2UI function name collision: tool {original_name!r} (exported as {sanitized!r}) "
                "collides with an existing Basic Catalog or parrot-catalog function."
            )
        if sanitized in sanitized_from:
            raise ValueError(
                f"A2UI function name collision after UAX #31 sanitization: "
                f"{sanitized_from[sanitized]!r} and {original_name!r} both sanitize to {sanitized!r}."
            )
        sanitized_from[sanitized] = original_name

        # `catalog_definition.json#/$defs/FunctionDefinition`'s third `allOf`
        # branch: `requiresUserActivation: true` FORCES `allowedCallers` to
        # `"rendererOnly"` (verified against the vendored schema AND the
        # Basic Catalog's own `openUrl`, which sets `requiresUserActivation:
        # true` and omits `allowedCallers` entirely, defaulting to
        # `"rendererOnly"`). A gesture-gated function has no "user
        # activation" context when the agent would invoke it itself, so this
        # is a real defense-in-depth constraint, not an arbitrary schema
        # quirk — do not set "rendererOrAgent" here when
        # `requires_user_activation` is true.
        allowed_callers = "rendererOnly" if definition.requires_user_activation else "rendererOrAgent"

        # `catalog_definition.json#/$defs/FunctionDefinition`'s FIRST `allOf`
        # branch is `FunctionCallValidationSchema` — a META-schema requiring
        # the flattened dict to describe a wire-level `{call, args}` FunctionCall
        # object (`properties.call = {"const": <name>}`, `properties.args` = the
        # tool's own argument schema), NOT a bare params schema at the top
        # level (verified: `{"type":"object","properties":{"location":...}}}`
        # alone fails `oneOf` — confirmed against the Basic Catalog's own
        # `openUrl`, which wraps its args the same way).
        functions[sanitized] = function_document(
            sanitized,
            definition.args_schema,
            catalog_id=catalog_id,
            return_type=definition.return_type,
            allowed_callers=allowed_callers,
            requires_user_activation=definition.requires_user_activation,
        )

    return functions


def agent_capabilities(catalog_ids: list[str]) -> dict[str, Any]:
    """Build the ``agent_capabilities`` document (spec §2, G5).

    Args:
        catalog_ids: The catalog ids this agent supports (e.g.
            ``[DEFAULT_CATALOG_ID, BASIC_CATALOG_ID]``).

    Returns:
        A dict valid against the vendored ``agent_capabilities.json`` schema.
        ``acceptsInlineCatalogs`` is hard ``False`` — spec §1 Non-Goals
        excludes the renderer's ``inlineCatalogs`` function.
    """
    return {
        "v1.0": {
            "supportedCatalogIds": list(catalog_ids),
            "acceptsInlineCatalogs": False,
        }
    }


def export_catalog_definition(
    *,
    catalog_id: str = DEFAULT_CATALOG_ID,
    include_basic: bool = True,
    executor: FunctionExecutor | None = None,
) -> dict[str, Any]:
    """Build the catalog definition document for ``catalog_id`` (spec §2).

    Args:
        catalog_id: The catalog to export. Defaults to the Parrot catalog.
        include_basic: If ``True`` (default), every official Basic Catalog
            component/function is included as a ``$ref`` to
            ``catalog.json#/components/<Name>``/``#/functions/<Name>`` — so a
            bare component name (``"Text"``, ``"Button"``, ...) resolves
            under the Parrot catalog too (spec G2).
        executor: Optional ``FunctionExecutor`` (spec §2/G4, FEAT-469). When
            given, :func:`export_functions` is merged into ``functions`` —
            the agent's own tools become part of the exported document. Any
            collision with an existing (Basic or parrot-catalog) function
            name is a hard error.

    Returns:
        A dict valid against the vendored ``catalog_definition.json`` schema
        (``protocolVersion``, ``catalogId``, ``instructions``, ``components``,
        ``functions``).

    Raises:
        ValueError: If ``executor`` is given and a tool function name
            collides with an existing catalog function.
    """
    from parrot.outputs.a2ui.catalog.parrot._interactions import (
        DEFINED_REACTIONS,
        component_offered,
        offered_reaction_args,
        offered_schema,
        shipped_reactions,
    )

    components: dict[str, Any] = {}
    functions: dict[str, Any] = {}

    if include_basic:
        for definition in basic_components():
            components[definition.name] = {"$ref": f"{BASIC_CATALOG_ID}#/components/{definition.name}"}
        # Functions' schema (`catalog_definition.json#/$defs/FunctionDefinition`)
        # requires an inline `returnType` (`unevaluatedProperties: false`) — a
        # bare `$ref` doesn't satisfy it the way a component `$ref` does.
        # Copy the official function definitions verbatim (known-valid, since
        # they ARE the schema's own source) instead.
        basic_functions_spec = load_spec("catalog")["functions"]
        for name, spec in basic_functions_spec.items():
            functions[name] = spec

    for definition in list_components():
        if definition.catalog_id != catalog_id or definition.is_primitive:
            continue
        if catalog_id == DEFAULT_CATALOG_ID and not component_offered(definition.name):
            continue  # FEAT-985 M10: a gated component is absent while its gate is closed
        schema: dict[str, Any] = dict(definition.schema_) if definition.schema_ else {"type": "object"}
        if catalog_id == DEFAULT_CATALOG_ID:
            schema = offered_schema(definition.name, schema)  # lazy phase gating (D16)
        if definition.allowed_parents is not None:
            schema["allowedParents"] = list(definition.allowed_parents)
        if definition.allowed_children is not None:
            schema["allowedChildren"] = list(definition.allowed_children)
        components[definition.name] = schema

    for fn_definition in list_functions():
        if fn_definition.catalog_id != catalog_id:
            continue
        if fn_definition.name in DEFINED_REACTIONS and fn_definition.name not in shipped_reactions():
            continue  # defined, not offered (D16)
        args_schema = (
            offered_reaction_args(fn_definition.name)
            if catalog_id == DEFAULT_CATALOG_ID and fn_definition.name in DEFINED_REACTIONS
            else fn_definition.args_schema
        )
        functions[fn_definition.name] = function_document(
            fn_definition.name,
            args_schema,
            catalog_id=catalog_id,
            return_type=fn_definition.return_type,
            allowed_callers=fn_definition.allowed_callers,
            requires_user_activation=fn_definition.requires_user_activation,
        )

    if executor is not None:
        for name, spec in export_functions(executor, catalog_id=catalog_id).items():
            if name in functions or (catalog_id == DEFAULT_CATALOG_ID and name in DEFINED_REACTIONS):
                raise ValueError(
                    f"A2UI function name collision: tool function {name!r} collides with an "
                    "existing Basic Catalog or parrot-catalog function."
                )
            functions[name] = spec

    document: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "protocolVersion": "1.0",
        "catalogId": catalog_id,
        "instructions": catalog_instructions(catalog_ids=[catalog_id]),
        "components": components,
        "functions": functions,
    }
    if catalog_id == DEFAULT_CATALOG_ID:
        document["title"] = f"parrot-catalog@{PARROT_CATALOG_VERSION}"
    return document


def write_catalog_definition(path: Path, *, catalog_id: str = DEFAULT_CATALOG_ID) -> None:
    """Write :func:`export_catalog_definition`'s output to ``path`` as JSON.

    Args:
        path: The destination file path.
        catalog_id: The catalog to export. Defaults to the Parrot catalog
            (FEAT-529 Module 0 — was previously hardcoded to the default;
            now forwarded so a caller can write the viz-core document too).
    """
    path.write_text(json.dumps(export_catalog_definition(catalog_id=catalog_id), indent=2, sort_keys=True) + "\n")


def schema_sha256(document: dict[str, Any]) -> str:
    """Canonical hash of ``document`` without its ``title`` (the version rides in the title)."""
    payload = {key: value for key, value in document.items() if key != "title"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def render_artifact(catalog_id: str = DEFAULT_CATALOG_ID) -> tuple[str, str]:
    """Return the ``(artifact_text, lock_text)`` pair for the current gate state."""
    document = export_catalog_definition(catalog_id=catalog_id)
    artifact = json.dumps(document, indent=2, sort_keys=True) + "\n"
    lock = {"version": PARROT_CATALOG_VERSION, "schema_sha256": schema_sha256(document)}
    return artifact, json.dumps(lock, indent=2, sort_keys=True) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """``--write PATH`` writes the artifact + sibling ``version.lock``; ``--check PATH`` returns 1 on drift.

    The two flags are mutually exclusive: a run either writes or checks, never both.
    """
    parser = argparse.ArgumentParser(prog="parrot.outputs.a2ui.catalog.export", description=main.__doc__)
    parser.add_argument("--write", metavar="PATH", help="write the artifact (and the sibling version.lock)")
    parser.add_argument(
        "--check", nargs="?", const=True, metavar="PATH", help="compare the committed artifact and lock; 1 on drift"
    )
    args = parser.parse_args(argv)
    if args.write and args.check:
        parser.error("--write and --check are mutually exclusive (run --write PATH, then --check PATH)")
    target_arg = args.write or (args.check if isinstance(args.check, str) else None)
    if target_arg is None:
        parser.error("a PATH is required (--write PATH or --check PATH)")
    target = Path(target_arg)
    lock_path = target.with_name("version.lock")
    artifact, lock = render_artifact()
    if args.check:
        stale = [
            str(path)
            for path, text in ((target, artifact), (lock_path, lock))
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            logger.error("A2UI catalog artifact out of date: %s (regenerate with --write)", ", ".join(stale))
            return 1
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(artifact, encoding="utf-8")
    lock_path.write_text(lock, encoding="utf-8")
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
