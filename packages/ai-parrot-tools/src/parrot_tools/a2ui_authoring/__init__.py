"""Read-only A2UI authoring toolkit backed by the packaged skill and live catalog."""
from __future__ import annotations

import asyncio
import copy
from pathlib import Path
from typing import Any, Literal

import jsonschema
from pydantic import ValidationError

from parrot.outputs.a2ui.catalog import (
    basic,
    catalog_header_instructions,
    list_components,
    parrot,  # noqa: F401
    validate_envelope,
    validate_message,
    viz_core,
)
from parrot.outputs.a2ui.catalog.base import (
    CatalogValidationError,
    DEFAULT_CATALOG_ID,
    PARROT_CATALOG_VERSION,
    ProducerOrigin,
)
from parrot.outputs.a2ui.catalog.export import export_catalog_definition, schema_sha256
from parrot.outputs.a2ui.models import A2UIAgentMessage
from parrot.outputs.a2ui.renderers import get_a2ui_renderer
from parrot.outputs.a2ui.serialization import serialize
from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.parsers import parse_skill_directory
from parrot.skills.tools import SkillFileToolkit
from parrot.tools.abstract import ToolResult

__all__ = ["A2UIAuthoringToolkit"]

_SKILL_NAME = "parrot-a2ui-authoring"
_SKILLS_DIR = Path(__file__).resolve().parent / "skills"
_KNOWN_CATALOG_IDS = frozenset({DEFAULT_CATALOG_ID, basic.BASIC_CATALOG_ID, viz_core.VIZ_CORE_CATALOG_ID})

#: Error codes surfaced by this toolkit (spec §2 Catalog access / Validation contracts).
A2UI_CATALOG_UNKNOWN = "A2UI_CATALOG_UNKNOWN"
A2UI_RENDERER_UNAVAILABLE = "A2UI_RENDERER_UNAVAILABLE"
A2UI_WIRE_INVALID = "A2UI_WIRE_INVALID"
A2UI_EXPECTED_CREATE = "A2UI_EXPECTED_CREATE"


def _json_pointer(parts: tuple[Any, ...]) -> str:
    """Format a Pydantic/jsonschema location tuple as a JSON-pointer-like path."""
    if not parts:
        return "/"
    return "/" + "/".join(str(part) for part in parts)


def _error_result(code: str, summary: str, issues: list[dict[str, Any]]) -> ToolResult:
    """Build a normalized failure ToolResult carrying structured issues only."""
    return ToolResult(
        success=False,
        status="error",
        result=None,
        error=f"{code}: {summary}",
        metadata={"issues": issues},
    )


class A2UIAuthoringToolkit(SkillFileToolkit):
    """Read-only package skill and live A2UI contract; no publishing or execution."""

    tool_prefix: str = "a2ui"
    auto_open: bool = True

    def __init__(self, *, skill_max_tokens: int | None = None) -> None:
        """Own one package registry; no disk reads, tenant state or learned-skill writes."""
        self._skill_dir: Path = _SKILLS_DIR / _SKILL_NAME
        self._skill_max_tokens: int | None = skill_max_tokens
        registry = SkillFileRegistry(skills_dir=_SKILLS_DIR, learned_dir=None, max_tokens=skill_max_tokens)
        super().__init__(file_registry=registry, learned_dir=None)
        # Must follow super().__init__ because SkillFileToolkit sets exclude_tools when learned_dir is None.
        self.exclude_tools = ("save_learned_skill", "list_skill_commands")

    async def _open(self) -> None:
        """Parse the bundled skill off-loop, add it once; fail for missing/invalid/oversize assets."""
        if self._file_registry.get_by_name(_SKILL_NAME) is not None:
            return  # idempotent: the bundled skill is registered at most once per instance
        try:
            skill = await asyncio.to_thread(
                parse_skill_directory,
                self._skill_dir,
                max_tokens=self._skill_max_tokens,
            )
        except FileNotFoundError as exc:
            raise RuntimeError(
                f"A2UI authoring skill bundle is missing: {exc}. "
                "Reinstall ai-parrot-tools with the packaged skills data."
            ) from exc
        except Exception as exc:
            raise RuntimeError(
                f"A2UI authoring skill bundle at {self._skill_dir} is invalid: {exc}"
            ) from exc
        if skill.name != _SKILL_NAME:
            raise RuntimeError(
                f"A2UI authoring skill bundle declares name {skill.name!r}; expected {_SKILL_NAME!r}."
            )
        self._file_registry.add(skill)

    async def describe_catalog(
        self,
        catalog_id: str = DEFAULT_CATALOG_ID,
        detail: Literal["guide", "schema"] = "guide",
        renderer: Literal["interactive-html", "ssr_html", "pdf", "adaptive_cards"] | None = None,
    ) -> ToolResult:
        """Return current locally registered guidance/schema and optional declared renderer capabilities.

        Unknown catalog or unavailable renderer returns an error ToolResult; no external URI fetches.
        """
        if catalog_id not in _KNOWN_CATALOG_IDS:
            return _error_result(
                A2UI_CATALOG_UNKNOWN,
                f"Catalog {catalog_id!r} is not registered locally.",
                [
                    {
                        "code": A2UI_CATALOG_UNKNOWN,
                        "path": "/catalog_id",
                        "message": (
                            f"Unknown catalog {catalog_id!r}. Locally registered catalogs: "
                            f"{sorted(_KNOWN_CATALOG_IDS)}. Never fetch a catalog URI over the network."
                        ),
                    }
                ],
            )

        # Recompute live on every call: gate flips must show up without recreating the toolkit.
        if catalog_id == basic.BASIC_CATALOG_ID:
            # basic.load_spec is functools.cache'd read-only; deepcopy so callers cannot mutate it.
            document = copy.deepcopy(basic.load_spec("catalog"))
        else:
            document = export_catalog_definition(catalog_id=catalog_id)

        components = [
            {
                "name": definition.name,
                "catalog_id": definition.catalog_id,
                "tool_only": definition.tool_only,
                "requires_actions": definition.requires_actions,
            }
            for definition in list_components(catalog_id)
        ]
        result: dict[str, Any] = {
            "catalog_id": catalog_id,
            "protocol_version": document.get("protocolVersion", "1.0"),
            "catalog_version": PARROT_CATALOG_VERSION if catalog_id == DEFAULT_CATALOG_ID else None,
            "schema_sha256": schema_sha256(document),
            "instructions": catalog_header_instructions(catalog_id),
            "components": components,
        }
        if detail == "schema":
            result["catalog_document"] = document

        if renderer is not None:
            try:
                renderer_cls = get_a2ui_renderer(renderer)
            except ImportError as exc:
                return _error_result(
                    A2UI_RENDERER_UNAVAILABLE,
                    f"Renderer {renderer!r} is unavailable: {exc}",
                    [
                        {
                            "code": A2UI_RENDERER_UNAVAILABLE,
                            "path": "/renderer",
                            "message": str(exc),
                        }
                    ],
                )
            # Declared capabilities only: never instantiate or render.
            result["renderer"] = {
                "name": renderer,
                "capabilities": renderer_cls.capabilities.model_dump(mode="json"),
            }

        return ToolResult(status="done", result=result)

    async def validate_surface(self, envelope: dict[str, Any], inline: bool = False) -> ToolResult:
        """Validate one create through wire and LLM-origin catalog checks; return normalized success or issues.

        Never accept an origin override, execute actions, fetch linked data, persist or render the input.
        """
        try:
            message = A2UIAgentMessage.model_validate(envelope)
        except ValidationError as exc:
            issues = [
                {
                    "code": A2UI_WIRE_INVALID,
                    "path": _json_pointer(err["loc"]),
                    "message": err["msg"],
                }
                for err in exc.errors()
            ]
            return _error_result(A2UI_WIRE_INVALID, "Envelope is not a valid A2UI v1.0 agent message.", issues)

        if message.create_surface is None:
            return _error_result(
                A2UI_EXPECTED_CREATE,
                "Expected a createSurface envelope.",
                [
                    {
                        "code": A2UI_EXPECTED_CREATE,
                        "path": "/",
                        "message": (
                            "a2ui_validate_surface accepts exactly one full createSurface envelope; "
                            "updates, deletes, function calls and bare components are not accepted."
                        ),
                    }
                ],
            )

        try:
            validate_message(message)
        except jsonschema.exceptions.ValidationError as exc:
            # Report the most specific sub-failures (never the top-level anyOf
            # message, which dumps the whole envelope into the error text).
            leaf_errors = list(exc.context) or [exc]
            issues = [
                {
                    "code": A2UI_WIRE_INVALID,
                    "path": _json_pointer(tuple(err.absolute_path)),
                    "message": err.message,
                }
                for err in leaf_errors
            ]
            return _error_result(A2UI_WIRE_INVALID, "Envelope fails the A2UI v1.0 wire schema.", issues)

        try:
            validate_envelope(
                message.create_surface,
                origin=ProducerOrigin.LLM,
                props_mode="raise",
                allow_interactions=not inline,
            )
        except CatalogValidationError as exc:
            issues = [
                {
                    "code": issue.get("code"),
                    "path": issue.get("path"),
                    "message": issue.get("message"),
                }
                for issue in exc.issues
            ]
            summary = issues[0]["message"] if issues else str(exc)
            return _error_result(exc.code or "CATALOG_VALIDATION", summary, issues)

        return ToolResult(status="done", result={"valid": True, "envelope": serialize(message)})
