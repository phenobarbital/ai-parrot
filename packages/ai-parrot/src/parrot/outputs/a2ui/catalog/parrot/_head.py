"""Head props shared by titled A2UI components (FEAT-1095): an icon chip and a data-driven note.

Declared once here and hand-added to the Chart, DataTable, InfoCard and Section schemas. Presentation only:
they never enter the ``Structured*Config`` models. Gated by ``head-icon`` / ``head-meta`` (``_interactions``).
"""

from __future__ import annotations

import copy
from typing import Any, Final

#: Same pattern as tile icons (``_conformance._ICON_NAME_RE``); copied, not imported, to avoid an import cycle.
HEAD_ICON_PATTERN: Final[str] = r"^[a-z0-9-]+:[a-z0-9-]+$"

HEAD_ICON_SCHEMA: Final[dict[str, Any]] = {
    "type": "string",
    "pattern": HEAD_ICON_PATTERN,
    "description": "Icon chip next to the title: an iconify name '<prefix>:<name>', e.g. 'tabler:map-pin'. Never a colour.",
}

#: Placeholders a ``meta.template`` may use.
HEAD_PLACEHOLDERS: Final[frozenset[str]] = frozenset({"value", "rows", "shown"})

HEAD_META_SCHEMA: Final[dict[str, Any]] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["template"],
    "properties": {
        "template": {
            "type": "string",
            "maxLength": 40,
            "description": "Note next to the title, e.g. '{value} stores' or 'Top {shown} of {value}'. "
            "{value} = the aggregate; {rows} = rows after filters; {shown} = rows on screen (paged tables).",
        },
        "aggregate": {
            "type": "object",
            "additionalProperties": False,
            "required": ["column", "fn"],
            "properties": {
                "source": {
                    "type": "string",
                    "description": "Component id on this surface or a '/path'; default: own rows.",
                },
                "column": {"type": "string"},
                "fn": {"enum": ["sum", "count", "avg", "min", "max", "countDistinct"]},
            },
        },
    },
    "description": "Data-driven note next to the title; the renderer fills it from the rows and re-computes it on filters.",
}


def head_props_schema() -> dict[str, Any]:
    """Return {'icon': ..., 'meta': ...} as deep copies, for hand-adding to a component schema."""
    return {"icon": copy.deepcopy(HEAD_ICON_SCHEMA), "meta": copy.deepcopy(HEAD_META_SCHEMA)}
