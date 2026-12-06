"""FEAT-950 Module 3: strictness is chosen by call site (producer, inline emitter, builders)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from parrot.outputs.a2ui.builders import build_surface
from parrot.outputs.a2ui.catalog import validate_envelope
from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, CatalogValidationError, ProducerOrigin
from parrot.outputs.a2ui.inline.emitter import emit_inline_component
from parrot.outputs.a2ui.models import Component, CreateSurface
from parrot.outputs.a2ui.producer import generate_envelope

SET_FILTER = {"functionCall": {"call": "setFilter", "args": {"column": "s", "values": [{"path": "/$event/category"}]}}}


class FakeClient:
    def __init__(self, outputs):
        self._outputs = list(outputs)
        self.prompts: list[str] = []
        self.system_prompts: list[str] = []

    async def ask(self, prompt, *, model="", system_prompt=None, structured_output=None):
        self.prompts.append(prompt)
        self.system_prompts.append(system_prompt)
        out = self._outputs.pop(0) if self._outputs else "text"
        return SimpleNamespace(output=out, response="plain answer")


def _surface(*components: Component) -> CreateSurface:
    return CreateSurface(surfaceId="s", catalogId=DEFAULT_CATALOG_ID, components=list(components))


def _kpi(**extra) -> Component:
    return Component(id="root", component="KPICard", label="a", value=1, **extra)


def _chart_root(**extra) -> Component:
    return Component(id="root", component="Chart", type="bar", x="a", y=["b"], data={"path": "/rows"}, **extra)


@pytest.mark.asyncio
async def test_producer_strips_cosmetic_returns_warnings():
    result = await generate_envelope(FakeClient([_surface(_kpi(tonee="good"))]), "kpi")
    assert not result.degraded and result.attempts == 1 and result.warnings
    assert result.warnings[0]["code"] == "UNKNOWN_PROP" and result.warnings[0]["prop"] == "tonee"
    assert "tonee" not in (result.envelope.components[0].model_extra or {})


@pytest.mark.asyncio
async def test_producer_without_findings_has_no_warnings():
    result = await generate_envelope(FakeClient([_surface(_kpi(tone="good"))]), "kpi")
    assert result.warnings == [] and result.attempts == 1


@pytest.mark.asyncio
async def test_strip_preserves_surface_props(phase1):
    ok = _surface(_chart_root(interactions={"pointClick": SET_FILTER}, bogus=1))
    result = await generate_envelope(FakeClient([ok]), "chart")
    assert not result.degraded
    extra = result.envelope.components[0].model_extra
    assert extra["interactions"] == {"pointClick": SET_FILTER} and "bogus" not in extra
    assert result.envelope.catalog_id == DEFAULT_CATALOG_ID and result.envelope.surface_id == "s"


@pytest.mark.asyncio
async def test_hard_error_is_repaired_through_the_loop(phase1):
    bad = _surface(_chart_root(interactions={"pointClick": {"functionCall": {"call": "drillDown"}}}))
    good = _surface(_chart_root(interactions={"pointClick": SET_FILTER}))
    client = FakeClient([bad, good])
    result = await generate_envelope(client, "chart")
    assert result.attempts == 2 and not result.degraded
    assert "UNKNOWN_REACTION" in client.prompts[1] and "setFilter" in client.prompts[1]
    assert "openOverlay" not in client.prompts[1]


@pytest.mark.asyncio
async def test_hard_errors_degrade_after_budget(phase1):
    bad = _surface(_chart_root(interactions={"pointClick": {"functionCall": {"call": "drillDown"}}}))
    result = await generate_envelope(FakeClient([bad, bad, bad]), "chart")
    assert result.degraded and result.text is not None and result.attempts == 3


@pytest.mark.asyncio
async def test_overlay_clause_only_when_overlays_enabled(monkeypatch):
    from parrot.outputs.a2ui.catalog.parrot import _interactions

    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"cross-filter"}))
    client = FakeClient([_surface(_kpi())])
    await generate_envelope(client, "kpi")
    assert "openOverlay" not in client.system_prompts[0].split("Rule:")[-1]
    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset({"overlays"}))
    client = FakeClient([_surface(_kpi())])
    await generate_envelope(client, "kpi")
    assert "openOverlay contentId" in client.system_prompts[0]


def test_deterministic_callsites_use_report_mode():
    props = {"label": "a", "value": 1, "tonee": "x"}
    build_surface("KPICard", props, surface_id="s")  # report mode: logged, not raised
    build_surface("KPICard", props, surface_id="s", origin=ProducerOrigin.TOOL)
    with pytest.raises(CatalogValidationError):
        build_surface("KPICard", props, surface_id="s", props_mode="raise")


def test_build_surface_rejects_interactions_when_disallowed(phase1):
    props = {"type": "bar", "x": "a", "y": ["b"], "data": {"path": "/rows"}, "interactions": {"pointClick": SET_FILTER}}
    build_surface("Chart", props, surface_id="s")  # allowed by default
    with pytest.raises(CatalogValidationError) as exc:
        build_surface("Chart", props, surface_id="s", allow_interactions=False)
    assert {i["code"] for i in exc.value.issues} == {"INTERACTION_NOT_ALLOWED_INLINE"}


def test_report_mode_logs_soft_findings(caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        validate_envelope(_surface(_kpi(tonee="x")), origin=ProducerOrigin.TOOL)
    assert any("UNKNOWN_PROP" in r.getMessage() for r in caplog.records)


def _inline_response(config: dict) -> SimpleNamespace:
    return SimpleNamespace(
        output="```json\n" + json.dumps(config) + "\n```", content=None, structured_output=None, response="",
        data=None, metadata={}, a2ui_envelope=None, output_mode=None,
    )


def test_inline_emitter_strips_cosmetic_and_forbids_interactions(phase1):
    response = _inline_response({"label": "Hours", "value": 12, "tonee": "good"})
    outcome = emit_inline_component(response, "KPICard", surface_id="k1")
    assert outcome.status == "emitted"
    assert "tonee" not in json.dumps(response.a2ui_envelope, default=str) and "Hours" in json.dumps(
        response.a2ui_envelope, default=str
    )

    response = _inline_response({"label": "Hours", "value": 12, "interactions": {"kpiClick": SET_FILTER}})
    outcome = emit_inline_component(response, "KPICard", surface_id="k2")
    assert outcome.status == "degraded" and outcome.reason == "catalog_validation_failed"
