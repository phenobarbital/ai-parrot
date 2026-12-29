"""FEAT-1095: the `split-click` gate — pointClick per segment on variant 'split'."""

from __future__ import annotations

from typing import Any

import pytest

from parrot.outputs.a2ui.catalog._conformance import strip_unknown_props, validate_components
from parrot.outputs.a2ui.catalog._model import clear_model_cache
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions as ix
from parrot.outputs.a2ui.models import Component

LLM = ProducerOrigin.LLM


@pytest.fixture
def gate_open(monkeypatch: pytest.MonkeyPatch):
    """Enable `split-click` alongside the released features."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES | {ix.SPLIT_CLICK})
    yield
    clear_model_cache()


@pytest.fixture
def gate_closed(monkeypatch: pytest.MonkeyPatch):
    """Keep `split-click` closed even after catalog release."""
    clear_model_cache()
    monkeypatch.setattr(ix, "ENABLED_FEATURES", ix.ENABLED_FEATURES - {ix.SPLIT_CLICK})
    yield
    clear_model_cache()


def _split_chart(events: dict[str, Any] | None = None, **extra: Any) -> Component:
    """Build a minimal split horizontalBar chart component."""
    payload: dict[str, Any] = {
        "id": "events_split",
        "component": "Chart",
        "type": "horizontalBar",
        "variant": "split",
        "x": "status",
        "y": ["events"],
        **extra,
    }
    if events is not None:
        payload["interactions"] = events
    return Component.model_validate(payload)


def _codes(issues: list[dict[str, Any]]) -> set[str]:
    return {str(issue.get("code")) for issue in issues}


def test_gate_constant() -> None:
    """The gate constant matches the spec identifier."""
    assert ix.SPLIT_CLICK == "split-click"


def test_point_click_accepted_open(gate_open: None) -> None:
    """With `split-click` open, `pointClick` is accepted on `variant: 'split'` (AC11)."""
    chart = _split_chart({"pointClick": {"functionCall": {"call": "clear", "args": {}}}})
    cleaned, findings = strip_unknown_props([chart], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert not findings
    issues = validate_components(cleaned, origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert not issues


def test_blank_click_refused(gate_open: None) -> None:
    """`blankClick` stays refused on `variant: 'split'` even when `split-click` is open (AC11)."""
    chart = _split_chart({"blankClick": {"functionCall": {"call": "clear", "args": {}}}})
    issues = validate_components([chart], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _codes(issues)


def test_drill_refused_on_split(gate_open: None) -> None:
    """Drill uses `allow_tiles=False`, so `variant: 'split'` never drills."""
    chart = _split_chart(drill={"levels": ["status", "retailer"]})
    issues = validate_components([chart], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "DRILL_INVALID" in _codes(issues)


def test_point_click_refused_closed(gate_closed: None) -> None:
    """With `split-click` closed, `pointClick` on `variant: 'split'` is refused (AC11)."""
    chart = _split_chart({"pointClick": {"functionCall": {"call": "clear", "args": {}}}})
    issues = validate_components([chart], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _codes(issues)


def test_tiles_unchanged(gate_open: None) -> None:
    """`variant: 'tiles'` still accepts `pointClick` while other variants stay refused."""
    action = {"pointClick": {"functionCall": {"call": "clear", "args": {}}}}
    tiles = Component.model_validate(
        {
            "id": "tiles_chart",
            "component": "Chart",
            "type": "bar",
            "variant": "tiles",
            "x": "category",
            "y": ["total"],
            "interactions": action,
        }
    )
    ranked = Component.model_validate(
        {
            "id": "ranked_chart",
            "component": "Chart",
            "type": "horizontalBar",
            "variant": "ranked",
            "x": "retailer",
            "y": ["total"],
            "interactions": action,
        }
    )
    assert not validate_components([tiles], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    assert "EVENT_NOT_EMITTED_BY_VARIANT" in _codes(
        validate_components([ranked], origin=LLM, surface_catalog_id=DEFAULT_CATALOG_ID)
    )
