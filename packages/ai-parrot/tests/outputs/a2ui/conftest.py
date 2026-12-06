"""Shared fixtures for the ``tests/outputs/a2ui`` suite (FEAT-469 TASK-2576).

Consolidates ``v1_schemas`` so both the unit suites (``runtime/``,
``catalog/``) and this task's new conformance sweep share one definition,
per the task's own scope: "Shared fixtures (v1_schemas, memory_store,
a2ui_call_ctx) consolidated so unit and integration suites share one
definition."
"""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def v1_schemas() -> dict:
    """The four vendored A2UI v1.0 JSON Schemas, keyed by their ``load_spec`` name."""
    from parrot.outputs.a2ui.catalog.basic import load_spec

    return {
        name: load_spec(name)
        for name in ("agent_to_renderer", "renderer_to_agent", "agent_capabilities", "catalog_definition")
    }


@pytest.fixture
def phase1(monkeypatch):
    """Open the phase-1 gate for one test (the real gate stays closed until TASK-5979)."""
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    yield
    monkeypatch.undo()
    clear_model_cache()


@pytest.fixture
def filterbar_v2(monkeypatch):
    """Open the filterbar-v2 gate for one test, on top of whatever is enabled (F1); clears the model cache."""
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", _interactions.ENABLED_FEATURES | {"filterbar-v2"})
    yield
    monkeypatch.undo()
    clear_model_cache()


@pytest.fixture
def filterbar_v2_disabled(monkeypatch):
    """Remove only filterbar-v2 for one test; restore flags and clear the model cache on teardown."""
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    clear_model_cache()
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", _interactions.ENABLED_FEATURES - {"filterbar-v2"})
    yield
    monkeypatch.undo()
    clear_model_cache()


@pytest.fixture
def enable_all_features(monkeypatch):
    """Enable every feature plus a test-only Chart ``drill`` property."""
    from parrot.outputs.a2ui.catalog._model import clear_model_cache
    from parrot.outputs.a2ui.catalog.parrot import _interactions
    from parrot.outputs.a2ui.catalog.parrot.chart import CHART_SCHEMA

    clear_model_cache()
    monkeypatch.setattr(
        _interactions,
        "ENABLED_FEATURES",
        frozenset(_interactions.FEATURE_REACTIONS)
        | {"nested-grouping", "filterbar-v2", "ratio-subtotals", "grouped-interactions", "map-regions", "micro-charts"},
    )
    monkeypatch.setitem(
        CHART_SCHEMA["properties"],
        "drill",
        {
            "type": "object",
            "properties": {
                "levels": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 4},
                "breadcrumb": {"type": "boolean", "default": True},
            },
            "required": ["levels"],
        },
    )
    yield
    monkeypatch.undo()
    clear_model_cache()
