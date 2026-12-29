"""A2UI ``InfoCard`` catalog component (Module 5, FEAT-470 TASK-2539).

Renamed from the pre-v1.0 ``Card`` (spec G9) — the Basic Catalog already owns
the name ``Card`` (a single-child container primitive); this component's
lowering wraps its content in exactly that Basic ``Card`` primitive.
``metadata.extensions.parrot_variant = "card"`` records the parrot semantic
kind for renderers that want to style parrot cards distinctly.
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.catalog.parrot._interactions import LENGTH_CAPS
from parrot.outputs.a2ui.catalog.parrot._head import head_props_schema
from parrot.outputs.a2ui.models import Component

INFOCARD_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "body": {"type": "string"},
        "image": {"type": "string", "description": "Image URL or data-model binding."},
        "badge": {"type": "string"},
        "footer": {"type": "string"},
        "variant": {
            "type": "string",
            "enum": ["default", "hero", "banner"],
            "description": (
                "`hero` = page header block rendered without a card frame; use one per page, first. "
                "`banner` = a full-width section title strip; any number per page; `asOf`/`asOfLabel` apply."
            ),
        },
        "titleStyle": {
            "type": "string",
            "enum": ["editorial", "plain"],
            "description": (
                "Hero title face. plain = the sans heading, upright, no underline; "
                "editorial = serif italic bold underlined. Omitted = plain under System A."
            ),
        },
        "eyebrow": {
            "type": "string",
            "maxLength": LENGTH_CAPS["InfoCard.eyebrow"],
            "description": "Small uppercase line above the title (hero).",
        },
        "asOf": {
            "type": "string",
            "description": "ISO-8601 'data as of' stamp or a binding; unparseable renders nothing.",
        },
        "asOfLabel": {
            "type": "string",
            "maxLength": LENGTH_CAPS["InfoCard.asOfLabel"],
            "description": "Label before the stamp; default 'Data as of'.",
        },
        "logo": {
            "type": "string",
            "enum": ["tenant", "none"],
            "description": (
                "Hero only. tenant = the program's logo from its branding (the app-header logo), at the left of "
                "the title; none or omitted = no logo. Never a URL."
            ),
        },
    },
    "required": ["title"],
}
# FEAT-1095: head icon chip + data-driven head note (presentation-only, hand-added; gated in offered_schema).
INFOCARD_SCHEMA["properties"].update(head_props_schema())

INFOCARD_INSTRUCTIONS = (
    "Use InfoCard to group a titled block of content. Provide `title` and any of "
    "`subtitle`, `body`, `image`, `badge`, `footer`. "
    "Page header: `variant`='hero' renders a frameless header block (exactly one hero per page, first); "
    "add `eyebrow` (short uppercase line above the title, <= 48 chars), `asOf` (ISO-8601 'data as of' "
    "stamp or a binding) and `asOfLabel` (default 'Data as of', <= 32 chars). "
    "`variant`='banner' is a full-width section title strip (any number per page, e.g. "
    "'Actuals as of October 2026'). "
    "On a hero, set `titleStyle` 'editorial' only when the source's title is serif italic underlined; "
    "omitted means 'plain' (sans, upright) under System A. "
    "On a hero, set `logo` 'tenant' to show the program's logo left of the title (never an image URL). "
    "⟦head-icon|On a banner or hero, set `icon` ('prefix:name', e.g. 'tabler:star') for the icon chip next to the title.⟧"
    "⟦head-meta|On a banner or hero, set `meta` {template, aggregate?} for a data-driven note next to the title.⟧"
    "Display-only."
)


@register_component("InfoCard")
class InfoCardComponent:
    """The ``InfoCard`` catalog component (display-only)."""

    SCHEMA = INFOCARD_SCHEMA
    INSTRUCTIONS = INFOCARD_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower an InfoCard to a Basic Catalog ``Card{child: Column}`` tree."""
        props = component.model_extra or {}
        children: list[BasicNode] = []
        if props.get("image") is not None:
            children.append(BasicNode(component="Image", url=props["image"]))
        for role in ("eyebrow", "title", "subtitle", "badge", "body", "footer", "asof"):
            value = props.get("asOf" if role == "asof" else role)
            if value is not None:
                children.append(
                    BasicNode(
                        component="Text",
                        text=value,
                        metadata={"extensions": {"parrot_role": role}},
                    )
                )
        return BasicNode(
            id=component.id,
            component="Card",
            child=BasicNode(component="Column", children=children),
            metadata={"extensions": {"parrot_variant": "card"}},
        )
