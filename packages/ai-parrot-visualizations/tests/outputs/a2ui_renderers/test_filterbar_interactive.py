"""Unit tests for the FilterBar interactive multiselect + client-side
dataModel filtering runtime (FEAT-493, TASK-2716).

interactive-html intercepts the ``filter-bar`` variant (a Row lowered by
``FilterBarComponent``, see ``catalog/parrot/filterbar.py``) and emits the
reference searchable-multiselect control, wiring it to a dependency-free
filtering runtime in ``_BEHAVIOR_JS`` that filters the already-embedded
``dataModel`` client-side — never a data re-fetch.
"""

import re

import pytest

pytest.importorskip("jsonpointer")

# Ensure the FilterBar catalog component self-registers.
import parrot.outputs.a2ui.catalog.parrot  # noqa: F401
from parrot.outputs.a2ui.models import Component, CreateSurface
from parrot.outputs.a2ui_renderers.interactive_html import InteractiveHTMLRenderer

pytestmark = pytest.mark.asyncio


def _envelope(*components: Component, data_model=None) -> CreateSurface:
    return CreateSurface(
        surfaceId="main",
        catalogId="https://parrot.dev/catalogs/v1",
        components=list(components),
        dataModel=data_model or {},
    )


def _filterbar_and_table_envelope() -> CreateSurface:
    """A FilterBar over ``division`` alongside a DataTable bound to rows
    that carry that column — the case where a filter DOES apply."""
    return _envelope(
        Component(
            id="fb",
            component="FilterBar",
            filters=[
                {
                    "column": "division",
                    "label": "Division",
                    "options": [
                        {"label": "Sales", "value": "Sales"},
                        {"label": "Ops", "value": "Ops"},
                    ],
                    "multiple": True,
                },
            ],
        ),
        Component(
            id="tbl",
            component="DataTable",
            title="Ledger",
            columns=[{"name": "division", "title": "Division"}, {"name": "rev"}],
            data={"path": "/rows"},
        ),
        data_model={"rows": [{"division": "Sales", "rev": 100}, {"division": "Ops", "rev": 50}]},
    )


class TestFilterBarMarkup:
    async def test_multiselect_rendered(self):
        """Button, panel, search input, options, actions and reset all present."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert 'data-filterbar="filterbar-fb"' in doc
        assert "msf-btn" in doc  # toggle button
        assert "msf-panel" in doc  # dropdown panel
        assert "msf-search" in doc  # per-filter search input
        assert "msf-opt" in doc  # per-option checkbox row
        assert 'data-act="all"' in doc  # select-all
        assert 'data-act="none"' in doc  # clear
        assert "reset-btn" in doc  # global reset
        assert "Sales" in doc and "Ops" in doc  # option labels rendered

    async def test_filter_column_reaches_the_dom(self):
        """Each control carries its parrot_filter_column as a data attribute."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert 'data-filter-column="division"' in doc

    async def test_chips_and_summary_present(self):
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert re.search(r'data-filter-chips="filterbar-fb"', doc)
        assert re.search(r'data-filter-summary="filterbar-fb"', doc)
        assert "filter-summary" in doc

    async def test_untouched_section_still_renders_normally(self):
        """A component whose data does not carry the filter column renders
        unaffected — no filter markup leaks onto it."""
        env = _envelope(
            Component(
                id="fb",
                component="FilterBar",
                filters=[{"column": "division", "label": "Division", "options": []}],
            ),
            Component(id="k0", component="KPICard", label="Revenue", value=100),
        )
        art = await InteractiveHTMLRenderer().render(env)
        doc = art.content.decode()

        assert "Revenue" in doc


class TestFilteringRuntime:
    async def test_behaviour_js_references_filter_hooks(self):
        """The runtime is wired by data-* hook names, not by dashboard-specific ids."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert "[data-filterbar]" in doc
        assert "data-filter-column" in doc
        assert "data-filter-reset" in doc
        assert "data-filter-chips" in doc
        assert "data-filter-summary" in doc
        assert "data-msf-toggle" in doc
        assert "data-msf-search" in doc
        assert "table[data-table]" in doc

    async def test_no_external_references(self):
        """test_interactive_html.py:64-67's invariant, re-asserted with a FilterBar present."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        externals = re.findall(r'(?:src|href)="https?://[^"]+"', doc)
        assert externals == []
        assert "@import" not in doc
        assert "<script src=" not in doc
        assert "<link " not in doc

    async def test_table_rows_carry_raw_row_data_for_client_side_filtering(self):
        """Pre-rendered <tr> rows carry their raw row values so filtering
        toggles visibility instead of re-rendering from scratch."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert "data-row=" in doc
        assert "Sales" in doc and "Ops" in doc

    async def test_empty_result_notice_helper_wired(self):
        """The runtime carries an explicit no-rows-match notice path, not a
        bare empty canvas/table."""
        art = await InteractiveHTMLRenderer().render(_filterbar_and_table_envelope())
        doc = art.content.decode()

        assert "No rows match the current filters." in doc

    async def test_filtering_delegates_to_pagination_instead_of_fighting_it(self):
        """A table large enough to trigger TASK-2711's search/pagination
        registers itself in `tablePaginators`, and the FilterBar runtime
        (TASK-2716) looks it up before touching `<tr>.style.display`
        directly — regression guard: FilterBar's initial no-op
        `applyFilters()` call must not force every row's display back to
        "" and silently undo pagination's page-1-only visibility."""
        env = _envelope(
            Component(
                id="fb",
                component="FilterBar",
                filters=[{"column": "division", "label": "Division", "options": []}],
            ),
            Component(
                id="tbl",
                component="DataTable",
                title="Ledger",
                columns=[{"name": "division"}, {"name": "rev"}],
                data={"path": "/rows"},
            ),
            data_model={"rows": [{"division": "Sales", "rev": i} for i in range(101)]},
        )
        art = await InteractiveHTMLRenderer().render(env)
        doc = art.content.decode()

        assert "data-table-search" in doc  # pagination present (>100 rows)
        assert "tablePaginators" in doc  # the shared coordination registry
        assert "tablePaginators[tableId](rowPasses)" in doc


# --- FEAT-967 TASK-6094: v2 controls implement-or-degrade (real lowering) ---------------------------------
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES  # noqa: E402

_OPTS = [{"label": "A", "value": "a"}, {"label": "B", "value": "b"}]


def _bar_envelope(filters, *, extra=(), data_model=None, **bar):
    return _envelope(Component(id="fb", component="FilterBar", filters=filters, **bar), *extra, data_model=data_model)


async def _render(envelope):
    art = await InteractiveHTMLRenderer().render(envelope)
    doc = art.content.decode()
    degraded = [d for d in art.metadata.get("degraded", []) if str(d.get("id", "")).startswith("fb")]
    return doc, degraded


def _active(doc: str) -> bool:
    return 'data-filterbar="filterbar-fb"' in doc


def _columns(doc: str) -> list[str]:
    return re.findall(r'<div class="msf" data-filter-column="([^"]*)"', doc)


class TestFilterBarV2:
    async def test_v2_controls_implement_or_degrade(self):
        implemented = [
            {"control": "chips", "column": "c1", "label": "L", "options": _OPTS, "multiple": True},
            {"control": "select", "column": "c2", "label": "L", "options": _OPTS, "multiple": True, "sort": "none"},
            {"control": "checkboxes", "column": "c3", "label": "L", "options": _OPTS, "multiple": True},
            {"control": "toggle", "column": "c4", "label": "T", "value": "y"},
        ]
        doc, degraded = await _render(_bar_envelope(implemented))
        assert _columns(doc) == ["c1", "c2", "c3", "c4"] and degraded == []
        degrades = [
            {"control": "select", "column": "d1", "label": "L", "options": _OPTS},  # multiple omitted
            {"control": "chips", "column": "d2", "label": "L", "options": _OPTS, "multiple": True, "default": ["a"]},
            {"control": "chips", "column": "d3", "label": "L", "options": _OPTS, "multiple": True, "sort": "alpha"},
            {"control": "chips", "column": "d4", "label": "L", "options": _OPTS, "multiple": True, "counts": True},
            {
                "control": "chips",
                "column": "d5",
                "label": "L",
                "options": _OPTS,
                "multiple": True,
                "param": {"source": "s", "name": "n"},
            },
            {"control": "chips", "column": "d6", "label": "L", "optionsFrom": {}, "multiple": True},
            {"control": "dateRange", "column": "d7", "label": "L"},
            {"control": "search", "id": "q", "columns": ["a"], "label": "S"},
        ]
        doc, degraded = await _render(_bar_envelope(degrades))
        assert _columns(doc) == [] and len(degraded) == len(degrades)
        assert not _active(doc)
        # mixed: only the degraded ones are recorded and the implemented one stays active
        doc, degraded = await _render(_bar_envelope([implemented[0], degrades[0]]))
        assert _columns(doc) == ["c1"] and len(degraded) == 1 and _active(doc)

    async def test_lowered_descriptors_implement_or_degrade(self):
        legacy_empty = {"column": "c", "label": "L", "options": []}
        doc, degraded = await _render(_bar_envelope([legacy_empty]))
        assert _columns(doc) == ["c"] and degraded == []
        for derived in ({}, {"source": "visits"}):
            doc, degraded = await _render(_bar_envelope([{"control": "chips", "column": "c", "label": "L", "optionsFrom": derived}]))
            assert _columns(doc) == [] and len(degraded) == 1
            assert "derived from data" in degraded[0]["reason"]
        on = {"control": "toggle", "column": "t", "label": "T", "value": "y", "default": True}
        off = {"control": "toggle", "column": "u", "label": "U", "value": "y"}
        doc, degraded = await _render(_bar_envelope([on, off]))
        assert degraded == [] and _columns(doc) == ["t", "u"]
        assert doc.count('value="y" checked') == 1
        # the shared golden: cascade degrades the whole bar with exactly one record
        comps = EXAMPLES["filterbar_derived"]["surface"]["createSurface"]
        env = CreateSurface.model_validate(comps)
        art = await InteractiveHTMLRenderer().render(env)
        recs = [d for d in art.metadata["degraded"] if d["id"] == "fb"]
        assert len(recs) == 1 and 'data-filterbar="filterbar-fb"' not in art.content.decode()

    async def test_scoped_bar_never_filters_globally(self):
        rows = [{"division": "Sales", "rev": 1}, {"division": "Ops", "rev": 2}]

        def tables():
            return [
                Component(
                    id=ident,
                    component="DataTable",
                    columns=[{"name": "division"}, {"name": "rev"}],
                    data={"path": "/rows"},
                )
                for ident in ("tbl_a", "tbl_b")
            ]

        flt = {"control": "chips", "column": "division", "label": "D", "options": _OPTS, "multiple": True}
        baseline_doc, _ = await _render(_envelope(*tables(), data_model={"rows": rows}))
        for bar in ({"targets": ["tbl_a"]}, {"targets": []}, {"cascade": True}, {"collapsible": True}, {"summary": False}):
            env = _bar_envelope([flt], extra=tables(), data_model={"rows": rows}, **bar)
            doc, degraded = await _render(env)
            assert len(degraded) == 1, bar
            assert not _active(doc) and '<div class="msf"' not in doc and '<button class="msf-btn"' not in doc, bar
            assert doc.count('data-table="') == baseline_doc.count('data-table="') >= 2
            assert "Sales" in doc and "Ops" in doc
        # summary: true alone is not a scoping trigger
        doc, degraded = await _render(_bar_envelope([flt], summary=True))
        assert degraded == [] and _active(doc)
