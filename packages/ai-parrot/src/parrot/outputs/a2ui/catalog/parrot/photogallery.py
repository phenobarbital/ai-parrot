"""A2UI ``PhotoGallery`` catalog component (FEAT-981).

A captioned photo grid bound to dataset rows (``data``), with lazy-loading hints and a lightbox
contract rendered by navigator-svelte. Display-only, ungated (spec D7). The Basic Catalog
lowering is a ``Column`` of ``Image`` + caption groups, in input order (Timeline rule).
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import BasicNode, BasicTree
from parrot.outputs.a2ui.models import Component

_DEFAULT_PAGE_SIZE = 24

PHOTOGALLERY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "data": {"description": "Data-model binding ({'path': '/pointer'}) to the row set."},
        "urlField": {"type": "string", "description": "Column holding the absolute http(s) image url (v1)."},
        "captionField": {"type": "string"},
        "subtitleField": {"type": "string"},
        "groupField": {"type": "string", "description": "Section headers, input order kept."},
        "detailFields": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["field"],
                "additionalProperties": False,
                "properties": {"field": {"type": "string"}, "label": {"type": "string"}, "format": {"type": "string"}},
            },
        },
        "analysisField": {
            "type": "string",
            "description": "Markdown shown in the lightbox pane (sanitised by the renderer).",
        },
        "pageSize": {"type": "integer", "minimum": 1, "default": _DEFAULT_PAGE_SIZE},
        "lazy": {"type": "string", "enum": ["viewport", "sequential"], "default": "viewport"},
        "concurrency": {
            "type": "integer",
            "minimum": 1,
            "maximum": 6,
            "default": 2,
            "description": "Images in flight with lazy 'sequential'; ignored for 'viewport'.",
        },
        "thumbAspect": {"type": "string", "enum": ["1:1", "4:3", "3:4", "16:9"], "default": "4:3"},
        "lightbox": {"type": "boolean", "default": True},
        "zoom": {"type": "boolean", "default": True},
    },
    "required": ["data", "urlField"],
}

PHOTOGALLERY_INSTRUCTIONS = (
    "Use PhotoGallery to show photos from a dataset: bind `data` to the rows and name the url column "
    "(absolute http(s) urls) in `urlField`. Add `captionField`/`subtitleField` for labels, `groupField` "
    "for section headers, `detailFields` and `analysisField` (markdown) for what the lightbox shows next "
    "to the enlarged photo. Use `lazy`: \"sequential\" for large photo sets (loads a few at a time); "
    "otherwise leave the default. Never put image urls in a DataTable column when the user wants to see "
    "the photos."
)


def _rows_at(data_model: dict[str, Any], binding: Any) -> list[dict[str, Any]] | None:
    """Resolve ``{"path": "/a/b"}`` (RFC 6901) against the raw data model; ``None`` when unresolvable."""
    path = binding.get("path") if isinstance(binding, dict) else None
    if not isinstance(path, str) or (path and not path.startswith("/")):
        return None
    node: Any = data_model
    for raw in path.split("/")[1:] if path else []:
        token = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and token in node:
            node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            node = node[int(token)]
        else:
            return None
    if isinstance(node, dict):
        node = node.get("rows")
    return node if isinstance(node, list) else None


def _text(text: Any, role: str) -> BasicNode:
    return BasicNode(component="Text", text=str(text), metadata={"extensions": {"parrot_role": role}})


def _photo_node(row: dict[str, Any], url: str, props: dict[str, Any]) -> BasicNode:
    """One ``Column(Image, caption Text)`` group tagged ``parrot_role: "photo"``."""
    caption = row.get(props["captionField"]) if props.get("captionField") else None
    image = BasicNode(
        component="Image",
        url=url,
        description=str(caption) if caption is not None else "",
        fit="cover",
        variant="mediumFeature",
    )
    kids = [image]
    if caption is not None:
        kids.append(BasicNode(component="Text", text=str(caption)))
    return BasicNode(component="Column", children=kids, metadata={"extensions": {"parrot_role": "photo"}})


def _photo_nodes(rows: list[Any], props: dict[str, Any]) -> list[BasicNode]:
    """Photos (with group headers on change) in input order, url-less rows skipped, capped at ``pageSize``."""
    limit = props.get("pageSize") or _DEFAULT_PAGE_SIZE
    group_field = props.get("groupField")
    out: list[BasicNode] = []
    shown = 0
    last_group: Any = object()
    for row in rows:
        if shown >= limit:
            break
        url = row.get(props["urlField"]) if isinstance(row, dict) else None
        if not isinstance(url, str) or not url:
            continue
        if group_field and row.get(group_field) != last_group:
            last_group = row.get(group_field)
            if last_group is not None:
                out.append(_text(last_group, "group"))
        out.append(_photo_node(row, url, props))
        shown += 1
    return out


@register_component("PhotoGallery")
class PhotoGalleryComponent:
    """The ``PhotoGallery`` catalog component (display-only, ungated)."""

    SCHEMA = PHOTOGALLERY_SCHEMA
    INSTRUCTIONS = PHOTOGALLERY_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower to ``Column`` → title ``Text`` → per photo ``Column(Image, caption Text)``, input order."""
        props = component.model_extra or {}
        children: list[BasicNode] = []
        title = props.get("title")
        if title is not None:
            children.append(_text(title, "title"))
        rows = _rows_at(data_model, props.get("data"))
        if rows is None or "urlField" not in props:
            children.append(_text("No photos", "empty"))
        else:
            children.extend(_photo_nodes(rows, props))
        return BasicNode(
            id=component.id,
            component="Column",
            children=children,
            metadata={"extensions": {"parrot_variant": "photo-gallery"}},
        )
