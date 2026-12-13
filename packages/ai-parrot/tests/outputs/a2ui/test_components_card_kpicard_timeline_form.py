"""Golden + contract tests for InfoCard/KPICard/Timeline (FEAT-470 TASK-2539, v1.0).

``Form`` is intentionally NOT covered here anymore — it is retired as a
registered component (spec G6); see TASK-2540's ``build_form()`` tests.
"""

import json
from pathlib import Path

import pytest
from parrot.outputs.a2ui.catalog import get_component, validate_envelope
from parrot.outputs.a2ui.catalog.base import to_components
from parrot.outputs.a2ui.catalog.parrot import infocard, kpicard, timeline
from parrot.outputs.a2ui.models import Component, CreateSurface

GOLDEN_DIR = Path(__file__).parent / "golden"


def _dump(tree) -> bytes:
    return json.dumps(tree.model_dump(mode="json", exclude_none=True), sort_keys=True, indent=2).encode() + b"\n"


def _validates(tree) -> None:
    flat = to_components(tree)
    root = Component(id="root", component="Column", children=[c.id for c in flat])
    surface = CreateSurface(surfaceId="s", catalogId="https://parrot.dev/catalogs/v1", components=[root, *flat])
    validate_envelope(surface)


def _infocard() -> Component:
    return Component(
        id="blk-000",
        component="InfoCard",
        title="Summary",
        subtitle="Q1",
        body="All good.",
        image="https://example.com/x.png",
        footer="footer",
    )


def _kpicard() -> Component:
    return Component(
        id="blk-001",
        component="KPICard",
        label="Revenue",
        value=1200,
        unit="USD",
        delta=5,
        trend="up",
    )


def _timeline() -> Component:
    return Component(
        id="blk-002",
        component="Timeline",
        title="History",
        events=[
            {"timestamp": "2026-01", "title": "Kickoff", "description": "start"},
            {"timestamp": "2026-02", "title": "Milestone"},
        ],
    )


class TestInfoCardComponent:
    def test_infocard_registered_card_resolves_basic(self):
        assert get_component("InfoCard").definition.requires_actions is False
        assert get_component("InfoCard").definition.catalog_id == "https://parrot.dev/catalogs/v1"
        # "Card" itself resolves to the OFFICIAL Basic Catalog primitive, not parrot.
        from parrot.outputs.a2ui.catalog.basic import BASIC_CATALOG_ID

        assert get_component("Card").definition.catalog_id == BASIC_CATALOG_ID

    def test_infocard_lowering_golden(self):
        one = _dump(infocard.InfoCardComponent().lower(_infocard(), {}))
        two = _dump(infocard.InfoCardComponent().lower(_infocard(), {}))
        assert one == two == (GOLDEN_DIR / "infocard_lowered.json").read_bytes()

    def test_infocard_emits_v1_primitives(self):
        tree = infocard.InfoCardComponent().lower(_infocard(), {})
        assert tree.component == "Card"
        _validates(tree)


class TestKPICardComponent:
    def test_kpicard_registered_in_catalog(self):
        assert get_component("KPICard").definition.requires_actions is False

    def test_kpicard_lowering_golden(self):
        one = _dump(kpicard.KPICardComponent().lower(_kpicard(), {}))
        two = _dump(kpicard.KPICardComponent().lower(_kpicard(), {}))
        assert one == two == (GOLDEN_DIR / "kpicard_lowered.json").read_bytes()

    def test_kpicard_schema_accepts_icon_color_comparison_period(self):
        """FEAT-527."""
        props = kpicard.KPICARD_SCHEMA["properties"]
        assert {"icon", "color", "comparisonPeriod"} <= set(props)

    def test_kpicard_lower_emits_icon_color_comparison_period_as_extensions(self):
        """FEAT-527: presentation-only, ride on the Card's extensions — never
        a new visible Text node."""
        comp = Component(
            id="blk-003",
            component="KPICard",
            label="Revenue",
            value=1200,
            icon="💰",
            color="#0a0",
            comparisonPeriod="vs Q2",
        )
        tree = kpicard.KPICardComponent().lower(comp, {})
        assert tree.component == "Card"
        extensions = tree.metadata.extensions.root
        assert extensions["parrot_icon"] == "💰"
        assert extensions["parrot_color"] == "#0a0"
        assert extensions["parrot_comparison_period"] == "vs Q2"
        # Never a new visible Text node for these.
        text_roles = {n.metadata.extensions.root.get("parrot_role") for n in tree.child.children if n.metadata}
        assert "icon" not in text_roles and "color" not in text_roles

    def test_kpicard_lower_omits_extensions_when_absent(self):
        tree = kpicard.KPICardComponent().lower(_kpicard(), {})
        extensions = tree.metadata.extensions.root
        assert "parrot_icon" not in extensions
        assert "parrot_color" not in extensions
        assert "parrot_comparison_period" not in extensions

    def test_kpicard_emits_v1_primitives(self):
        _validates(kpicard.KPICardComponent().lower(_kpicard(), {}))


class TestKPICardPeriods:
    """FEAT-667: `periods`, `series`, `defaultPeriod`, `seriesNote` -- an
    interactive card for the Svelte front; the lowered tree never sees them."""

    PERIODS = {
        "report": {"value": 9, "previous": 0, "delta": "from 0", "deltaAbs": 9,
                   "trend": "up", "label": "9 days", "from": "2026-09-01", "to": "2026-09-09"},
        "1w": {"value": 6, "previous": 5, "delta": "+20.0%", "deltaAbs": 1,
               "trend": "up", "label": "week", "from": "2026-09-03", "to": "2026-09-09"},
    }
    SERIES = [{"date": "2026-09-01", "value": 2}, {"date": "2026-09-02", "value": 0}]

    @staticmethod
    def _validate(**props) -> None:
        import jsonschema

        jsonschema.validate({"label": "Events", "value": 9, **props}, kpicard.KPICARD_SCHEMA)

    def test_kpicard_schema_declares_the_interactive_fields(self):
        # The schema has no `additionalProperties: false`, so validation alone
        # would pass without them; agents learn the fields from the catalog.
        props = kpicard.KPICARD_SCHEMA["properties"]
        assert {"periods", "series", "defaultPeriod", "seriesNote"} <= set(props)
        assert props["defaultPeriod"]["enum"] == ["report", "1w", "1m", "3m", "ty", "1y"]

    def test_kpicard_schema_accepts_periods_series(self):
        self._validate(
            periods=self.PERIODS, series=self.SERIES, defaultPeriod="report",
            seriesNote="Shifts count on their clock-in day.",
        )
        # As bindings, which is how a recipe sends them.
        self._validate(periods={"path": "/kpi_periods/events_total/periods"},
                       series={"path": "/kpi_periods/events_total/series"})

    def test_kpicard_schema_still_valid_without_new_fields(self):
        self._validate()
        assert kpicard.KPICARD_SCHEMA["required"] == ["label", "value"]

    def test_kpicard_schema_rejects_an_unknown_default_period(self):
        import jsonschema

        with pytest.raises(jsonschema.ValidationError):
            self._validate(defaultPeriod="all")

    def test_kpicard_lower_ignores_the_interactive_fields(self):
        bare = _dump(kpicard.KPICardComponent().lower(_kpicard(), {}))
        rich = _kpicard()
        for key, value in {
            "periods": self.PERIODS, "series": self.SERIES,
            "defaultPeriod": "1w", "seriesNote": "note",
        }.items():
            setattr(rich, key, value)
        assert set(rich.model_extra) >= {"periods", "series", "defaultPeriod", "seriesNote"}
        assert _dump(kpicard.KPICardComponent().lower(rich, {})) == bare

    def test_kpicard_with_periods_emits_v1_primitives(self):
        component = Component(
            id="blk-001", component="KPICard", label="Events", value=9,
            periods=self.PERIODS, series=self.SERIES, defaultPeriod="report",
        )
        _validates(kpicard.KPICardComponent().lower(component, {}))

    def test_instructions_say_the_producer_computes_every_figure(self):
        text = kpicard.KPICARD_INSTRUCTIONS
        assert "`periods`" in text and "`series`" in text
        assert "renderer only selects" in text


class TestTimelineComponent:
    def test_timeline_registered_in_catalog(self):
        assert get_component("Timeline").definition.requires_actions is False

    def test_timeline_lowering_golden(self):
        one = _dump(timeline.TimelineComponent().lower(_timeline(), {}))
        two = _dump(timeline.TimelineComponent().lower(_timeline(), {}))
        assert one == two == (GOLDEN_DIR / "timeline_lowered.json").read_bytes()

    def test_timeline_preserves_event_order(self):
        tree = timeline.TimelineComponent().lower(_timeline(), {})
        rows = [c for c in tree.children if c.metadata.extensions.root.get("parrot_role") == "event"]
        titles = [
            grandchild.model_extra["text"]
            for row in rows
            for grandchild in row.children
            if grandchild.metadata.extensions.root.get("parrot_role") == "event-title"
        ]
        assert titles == ["Kickoff", "Milestone"]

    def test_timeline_emits_v1_primitives(self):
        _validates(timeline.TimelineComponent().lower(_timeline(), {}))


class TestFormRetired:
    def test_form_not_registered(self):
        with pytest.raises(KeyError):
            get_component("Form")


class TestKPICardSentiment:
    """The delta's colour. The arrow reports the DIRECTION the number moved;
    `parrot_sentiment` is the separate question of whether that is good news,
    and the two are opposites for a metric where up is worse.
    """

    @staticmethod
    def _sentiment_of(tree) -> str | None:
        """The delta node's `parrot_sentiment`, read off the serialised tree.

        Serialised rather than walked as models: the node types differ by
        level (`child` vs `children`, `ComponentMetadata` vs `Extensions`),
        and the wire shape is what a renderer actually receives anyway.
        """

        def walk(node):
            if isinstance(node, list):
                for each in node:
                    found = walk(each)
                    if found is not None:
                        return found
                return None
            if not isinstance(node, dict):
                return None
            extensions = (node.get("metadata") or {}).get("extensions") or {}
            if extensions.get("parrot_role") == "delta":
                return extensions.get("parrot_sentiment")
            for key in ("child", "children"):
                found = walk(node.get(key))
                if found is not None:
                    return found
            return None

        return walk(tree.model_dump(mode="json"))

    def _lowered(self, **props):
        component = Component(
            id="blk-001", component="KPICard", label="Metric", value=10, delta=5, **props
        )
        return kpicard.KPICardComponent().lower(component, {})

    def test_a_rise_is_good_news_by_default(self):
        assert self._sentiment_of(self._lowered(trend="up")) == "good"

    def test_a_rise_in_a_metric_where_up_is_worse_is_bad_news(self):
        # Missed visits, defects, cost: the arrow still points up.
        assert self._sentiment_of(self._lowered(trend="up", higherIsBetter=False)) == "bad"
        assert self._sentiment_of(self._lowered(trend="down", higherIsBetter=False)) == "good"

    def test_a_metric_with_no_good_direction_is_not_judged(self):
        # `higherIsBetter=None` is the author saying the question has no
        # answer -- hours worked is an input, not an outcome, and fewer of
        # them is efficiency or under-coverage depending on what was
        # achieved. Neither colour would be true.
        assert self._sentiment_of(self._lowered(trend="down", higherIsBetter=None)) == "neutral"
        assert self._sentiment_of(self._lowered(trend="up", higherIsBetter=None)) == "neutral"

    def test_omitted_and_null_are_not_the_same_thing(self):
        # The distinction the `_UNDECLARED` sentinel exists for: `.get()`
        # alone collapses them, and a metric that asked not to be judged
        # would silently be painted as though rising were good.
        assert self._sentiment_of(self._lowered(trend="down")) == "bad"
        assert self._sentiment_of(self._lowered(trend="down", higherIsBetter=None)) == "neutral"


# --- InfoCard (TASK-5965) -------------------------------------------------------------------

from parrot.outputs.a2ui.catalog.parrot.infocard import (  # noqa: E402
    INFOCARD_INSTRUCTIONS,
    INFOCARD_SCHEMA,
    InfoCardComponent,
)


def _lower_info(**props):
    return InfoCardComponent().lower(Component(id="i", component="InfoCard", **props), {})


def test_infocard_schema_new_props():
    p = INFOCARD_SCHEMA["properties"]
    assert p["eyebrow"]["maxLength"] == 48 and p["asOfLabel"]["maxLength"] == 32
    assert p["variant"]["enum"] == ["default", "hero"]
    assert "asOf" in p


def test_infocard_prose_names_props():
    for tok in ("`variant`", "`eyebrow`", "`asOf`", "`asOfLabel`"):
        assert tok in INFOCARD_INSTRUCTIONS


def test_infocard_lower_backward_compatible_and_static_content():
    base = _lower_info(title="T", body="B")
    assert base.model_dump() == _lower_info(title="T", body="B", variant="hero", asOfLabel="As of").model_dump()
    tree = _lower_info(title="T", eyebrow="E", asOf="2026-12-03")
    roles = [c.metadata.extensions.model_dump()["parrot_role"] for c in tree.child.children]
    assert roles == ["eyebrow", "title", "asof"]


class TestKPICardBindableProps:
    """FEAT-972 M8: ``trend`` / ``comparisonPeriod`` accept exactly ``{"path": <string>}``."""

    def test_kpicard_trend_and_comparison_period_accept_binding(self):
        from parrot.outputs.a2ui.catalog._model import component_model

        model = component_model("KPICard")
        bound = model.model_validate(
            {"label": "L", "value": {"path": "/k/v"}, "trend": {"path": "/k/t"}, "comparisonPeriod": {"path": "/k/p"}}
        )
        assert bound.model_dump(exclude_none=True)["trend"] == {"path": "/k/t"}
        surface = CreateSurface(
            surfaceId="s",
            catalogId="https://parrot.dev/catalogs/v1",
            components=[
                Component(
                    id="root", component="KPICard", label="L", value=1, trend={"path": "/k/t"},
                    comparisonPeriod={"path": "/k/p"},
                )
            ],
            dataModel={"k": {"t": "up", "p": "vs Q2"}},
        )
        validate_envelope(surface)

    @pytest.mark.parametrize("prop", ["trend", "comparisonPeriod"])
    def test_kpicard_binding_schema_is_path_string_only(self, prop):
        import jsonschema

        schema = kpicard.KPICARD_SCHEMA["properties"][prop]
        valid = jsonschema.Draft202012Validator(schema)
        assert valid.is_valid({"path": "/a/b"})
        for bad in ({"path": 1}, {"path": "/a", "extra": 1}, {}, {"call": "f"}, ["x"], 5):
            assert not valid.is_valid(bad), bad

    def test_kpicard_malformed_binding_degrades(self):
        """A malformed binding is never rendered and never raises: it is absent for the Text fallback / extensions."""
        comp = Component(
            id="root", component="KPICard", label="L", value=1, trend={"path": 1}, comparisonPeriod={"path": 1}
        )
        tree = kpicard.KPICardComponent().lower(comp, {})
        assert "parrot_comparison_period" not in tree.metadata.extensions.root
        roles = {n.metadata.extensions.root.get("parrot_role") for n in tree.child.children if n.metadata}
        assert "delta" not in roles

    def test_kpicard_trend_literal_still_enum_checked(self):
        from parrot.outputs.a2ui.catalog._conformance import validate_components
        from parrot.outputs.a2ui.catalog.base import DEFAULT_CATALOG_ID, ProducerOrigin

        def run(trend):
            return validate_components(
                [Component(id="k", component="KPICard", label="L", value=1, trend=trend)],
                origin=ProducerOrigin.LLM,
                surface_catalog_id=DEFAULT_CATALOG_ID,
                props_mode="raise",
            )

        assert [i["code"] for i in run("sideways")] == ["INVALID_PROP_VALUE"]
        assert run("up") == []
        assert run({"path": "/k/t"}) == []

    def test_kpicard_lower_never_stringifies_binding(self):
        comp = Component(
            id="root", component="KPICard", label="L", value=1, delta=2, trend={"path": "/k/t"},
            comparisonPeriod={"path": "/k/p"}, higherIsBetter=False,
        )
        tree = kpicard.KPICardComponent().lower(comp, {})
        dumped = json.dumps(tree.model_dump(mode="json", exclude_none=True))
        assert "/k/t" not in dumped and "/k/p" not in dumped
        delta = next(n for n in tree.child.children if n.metadata and n.metadata.extensions.root.get("parrot_role") == "delta")
        assert delta.metadata.extensions.root.get("parrot_trend") is None

    def test_kpicard_bound_props_bake_then_lower(self):
        from parrot.outputs.a2ui.baking import bake_envelope

        surface = CreateSurface(
            surfaceId="s",
            catalogId="https://parrot.dev/catalogs/v1",
            components=[
                Component(
                    id="root", component="KPICard", label="L", value=1, delta=2, trend={"path": "/k/t"},
                    comparisonPeriod={"path": "/k/p"},
                )
            ],
            dataModel={"k": {"t": "up", "p": "vs Q2"}},
        )
        baked = bake_envelope(surface)[0]
        assert baked["trend"] == "up" and baked["comparisonPeriod"] == "vs Q2"
        tree = kpicard.KPICardComponent().lower(Component.model_validate(baked), {})
        assert tree.metadata.extensions.root["parrot_comparison_period"] == "vs Q2"
        delta = next(n for n in tree.child.children if n.metadata and n.metadata.extensions.root.get("parrot_role") == "delta")
        assert delta.metadata.extensions.root["parrot_trend"] == "up"
