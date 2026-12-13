"""A2UI ``Narrative`` catalog component (FEAT-985 D16; gated by ``dashboard-parity``).

Static report text (sections with an accent tone) or an agent-generated analysis that the renderer runs only when the
viewer presses Generate. Display-only: no events. The catalog names no agent, URL or credential — the renderer takes the
agent from the host's allow-listed ``explain`` capability.
"""

from __future__ import annotations

from typing import Any

from parrot.outputs.a2ui.catalog import register_component
from parrot.outputs.a2ui.catalog.base import INVALID_PROP_VALUE, BasicNode, BasicTree
from parrot.outputs.a2ui.models import Component

_STR = {"type": "string", "maxLength": 2000}
_TONES = ["primary", "positive", "negative"]
_ID = {"type": "string"}

NARRATIVE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "title": {"type": "string"},
        "subtitle": {"type": "string"},
        "eyebrow": {"type": "string"},
        "meta": {"type": "string"},
        "sections": {
            "type": "array",
            "maxItems": 24,
            "items": {
                "type": "object",
                "required": ["heading"],
                "additionalProperties": False,
                "properties": {
                    "heading": {"type": "string", "maxLength": 120},
                    "tone": {"enum": _TONES, "default": "primary", "description": "Accent bar colour role."},
                    "paragraphs": {"type": "array", "maxItems": 20, "items": _STR},
                    "bullets": {"type": "array", "maxItems": 20, "items": _STR},
                },
            },
        },
        "disclaimer": {"type": "string"},
        "agent": {
            "type": "object",
            "required": ["sections"],
            "additionalProperties": False,
            "properties": {
                "instructions": {"type": "string", "maxLength": 4000},
                "sections": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 12,
                    "items": {
                        "type": "object",
                        "required": ["label", "instruction"],
                        "additionalProperties": False,
                        "properties": {
                            "label": {"type": "string", "maxLength": 80},
                            "instruction": {"type": "string", "maxLength": 4000},
                        },
                    },
                },
                "concurrency": {"type": "integer", "minimum": 1, "maximum": 4, "default": 3},
                "retry": {"type": "integer", "minimum": 0, "maximum": 2, "default": 1},
                "retryDelayMs": {"type": "integer", "minimum": 0, "maximum": 10000, "default": 2500},
                "context": {"type": "string", "maxLength": 24000},
                "contextIntro": {"type": "string", "maxLength": 500},
                "contextFrom": {"type": "array", "maxItems": 16, "items": _ID},
                "restrictions": {"type": "array", "maxItems": 4, "items": {"type": "string", "maxLength": 300}},
                "exportRecordsFrom": _ID,
                "exportFileName": {"type": "string", "maxLength": 120},
                "generateLabel": {"type": "string", "maxLength": 40},
                "periodLabel": {"type": "string", "maxLength": 80},
            },
            "description": "Generated analysis: runs only when the viewer presses Generate.",
        },
    },
}

NARRATIVE_INSTRUCTIONS = (
    "Report text. Static `sections` [{heading, tone primary|positive|negative, paragraphs, bullets}] are plain text "
    "(no HTML, no Markdown). Or `agent` {sections [{label, instruction}], instructions, context / contextFrom "
    "[component ids], restrictions, generateLabel, periodLabel, exportFileName}: the analysis is generated only when "
    "the viewer presses Generate, never on open or on a filter change. Never name an agent, URL or credential."
)

#: Agent keys limited by a maximum string length.
_AGENT_STR_CAPS: dict[str, int] = {
    "instructions": 4000,
    "context": 24000,
    "contextIntro": 500,
    "exportFileName": 120,
    "generateLabel": 40,
    "periodLabel": 80,
}
#: Agent integer keys with their inclusive range.
_AGENT_INT_RANGES: dict[str, tuple[int, int]] = {"concurrency": (1, 4), "retry": (0, 2), "retryDelayMs": (0, 10000)}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _too_long(value: Any, cap: int) -> bool:
    return isinstance(value, str) and len(value) > cap


def _section_problem(section: Any) -> str | None:
    """Why a static section is dropped (D16 caps), else None."""
    if not isinstance(section, dict):
        return "a section must be an object"
    if set(section) - {"heading", "tone", "paragraphs", "bullets"}:
        return "a section holds an unknown key"
    if not isinstance(section.get("heading"), str):
        return "a section needs a string heading"
    if _too_long(section.get("heading"), 120):
        return "heading is longer than 120 characters"
    for key in ("paragraphs", "bullets"):
        items = section.get(key)
        if key in section and not isinstance(items, list):
            return f"{key} must be a list"
        if isinstance(items, list) and (
            len(items) > 20 or any(not isinstance(item, str) or len(item) > 2000 for item in items)
        ):
            return f"{key} holds more than 20 items, a non-string or a string over 2,000 characters"
    return None


def _agent_problem(agent: Any) -> str | None:
    """Why the whole ``agent`` prop is dropped (G5: a malformed ``sections`` entry drops it), else None."""
    if not isinstance(agent, dict):
        return "agent must be an object"
    if set(agent) - set(NARRATIVE_SCHEMA["properties"]["agent"]["properties"]):
        return "agent holds an unknown key (the catalog names no agent, URL or credential)"
    sections = agent.get("sections")
    if not isinstance(sections, list) or not 1 <= len(sections) <= 12:
        return "agent.sections must hold 1-12 entries"
    for entry in sections:
        if (
            not isinstance(entry, dict)
            or set(entry) != {"label", "instruction"}
            or not isinstance(entry["label"], str)
            or not isinstance(entry["instruction"], str)
            or len(entry["label"]) > 80
            or len(entry["instruction"]) > 4000
        ):
            return "an agent.sections entry needs a label (<= 80) and an instruction (<= 4,000) and nothing else"
    return None


def _agent_key_problem(agent: dict[str, Any], key: str) -> str | None:
    """Why one optional ``agent`` key is dropped, else None."""
    value = agent[key]
    if key in _AGENT_STR_CAPS and _too_long(value, _AGENT_STR_CAPS[key]):
        return f"{key} is longer than {_AGENT_STR_CAPS[key]} characters"
    if key in _AGENT_INT_RANGES:
        low, high = _AGENT_INT_RANGES[key]
        if not _is_int(value) or not low <= value <= high:
            return f"{key} must be an integer {low}..{high}"
    if key in _AGENT_STR_CAPS and not isinstance(value, str):
        return f"{key} must be a string"
    if key in ("exportRecordsFrom",) and not isinstance(value, str):
        return f"{key} must be a component id"
    if key == "contextFrom" and (
        not isinstance(value, list) or len(value) > 16 or any(not isinstance(i, str) for i in value)
    ):
        return "contextFrom must be a list of at most 16 component ids"
    if key == "restrictions" and (
        not isinstance(value, list)
        or len(value) > 4
        or any(not isinstance(item, str) or len(item) > 300 for item in value)
    ):
        return "restrictions must hold at most 4 entries of at most 300 characters"
    return None


def _check_narrative(comp: dict[str, Any], findings: list[Any]) -> None:
    """D16 caps (gate open): truncate/drop per the caps table, one finding each."""
    from parrot.outputs.a2ui.catalog import _conformance as _c  # local: _conformance imports the catalog package

    def _record(why: str, path: str, action: str) -> None:
        message = f"Narrative (id={comp.get('id')!r}) {path} {action}: {why}."
        findings.append(_c._finding(INVALID_PROP_VALUE, message, comp, path, action))

    sections = comp.get("sections")
    if isinstance(sections, list) and not _c._is_binding(sections):
        if len(sections) > 24:
            del sections[24:]
            _record("more than 24 sections", "sections", "truncated")
        for index in range(len(sections) - 1, -1, -1):
            section = sections[index]
            problem = _section_problem(section)
            if problem is not None:
                sections.pop(index)
                _record(problem, f"sections.{index}", "dropped")
            elif "tone" in section and section["tone"] not in _TONES and not _c._is_binding(section["tone"]):
                _c._drop_nested(comp, section, "tone", INVALID_PROP_VALUE,
                                f"tone {section['tone']!r} is not one of {', '.join(_TONES)}",
                                f"sections.{index}.tone", findings)
    agent = comp.get("agent")
    if "agent" not in comp or _c._is_binding(agent):
        return
    problem = _agent_problem(agent)
    if problem is not None:
        _c._drop_nested(comp, comp, "agent", INVALID_PROP_VALUE, problem, "agent", findings)
        return
    for key in [k for k in agent if k != "sections"]:
        problem = _agent_key_problem(agent, key)
        if problem is not None:
            _c._drop_nested(comp, agent, key, INVALID_PROP_VALUE, problem, f"agent.{key}", findings)


def _text(text: Any, role: str) -> BasicNode:
    value = text if isinstance(text, dict) else str(text)  # a binding/call passes through unchanged
    return BasicNode(component="Text", text=value, metadata={"extensions": {"parrot_role": role}})


@register_component("Narrative")
class NarrativeComponent:
    """The ``Narrative`` catalog component (display-only; gated by ``dashboard-parity``)."""

    SCHEMA = NARRATIVE_SCHEMA
    INSTRUCTIONS = NARRATIVE_INSTRUCTIONS

    def lower(self, component: Component, data_model: dict[str, Any]) -> BasicTree:
        """Lower to a ``Column`` of plain ``Text`` nodes (title, sections, disclaimer; placeholder for agent-only)."""
        props = component.model_extra or {}
        children: list[BasicNode] = []
        for key in ("title", "subtitle", "eyebrow", "meta"):
            if props.get(key) is not None:
                children.append(_text(props[key], key))
        sections = props.get("sections")
        for section in sections if isinstance(sections, list) else []:
            if not isinstance(section, dict):
                continue
            children.append(_text(section.get("heading", ""), "heading"))
            for paragraph in section.get("paragraphs") or []:
                children.append(_text(paragraph, "paragraph"))
            for bullet in section.get("bullets") or []:
                children.append(_text(bullet, "bullet"))
        if props.get("disclaimer") is not None:
            children.append(_text(props["disclaimer"], "disclaimer"))
        if props.get("agent") is not None and not sections:
            children.append(_text("Analysis generated on demand.", "placeholder"))
        return BasicNode(
            id=component.id,
            component="Column",
            children=children,
            metadata={"extensions": {"parrot_variant": "narrative"}},
        )
