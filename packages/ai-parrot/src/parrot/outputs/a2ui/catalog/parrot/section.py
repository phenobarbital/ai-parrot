"""A gated Section card grouping existing components by reference."""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema
from parrot.outputs.a2ui.models import Component

SECTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    # No additionalProperties=False: like every other component, the shared props (metadata, weight) pass and the
    # conformance strip (STRIP_COMPONENTS) drops unknown ones.
    "required": ["title", "children"],
    "properties": {
        "title": {"type": "string", "maxLength": 80},
        **head_props_schema(),
        "children": {
            "type": "array",
            "minItems": 1,
            "maxItems": 8,
            "items": {"type": "string"},
            "description": "Ids of the Chart / DataTable / KPICard / Row components this card holds, in order.",
        },
    },
}

SECTION_INSTRUCTIONS = (
    "⟦section-cards|Use Section to group several pieces under one title. It holds Chart, DataTable, KPICard, or a Row of "
    "KPICards by component id, never another Section. List each child in exactly one Section. "
    "A Section meta aggregate requires a source.⟧"
)


@register_component("Section", allowed_children=["Chart", "DataTable", "KPICard", "Row"])
class SectionComponent:
    """A display-only card grouping existing components under one head."""

    SCHEMA = SECTION_SCHEMA
    INSTRUCTIONS = SECTION_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower to a Card containing a title and references to existing children."""
        props = component.model_extra or {}
        children: list[BasicNode | str] = [
            BasicNode(component="Text", text=props.get("title", ""), metadata={"extensions": {"parrot_role": "title"}})
        ]
        children.extend(c for c in (component.children or []) if isinstance(c, str))
        extensions: dict[str, Any] = {"parrot_variant": "section"}
        if "icon" in props:
            extensions["parrot_icon"] = props["icon"]
        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=children),
            metadata={"extensions": extensions},
        )
