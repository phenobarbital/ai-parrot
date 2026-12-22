"""Display-hint fields on infographic blocks (FEAT-623, TASK-3994)."""
import pytest
from pydantic import ValidationError

from parrot.models.infographic import (
    ChartBlock,
    ChartDataSeries,
    ColumnDef,
    HeroCardBlock,
    TableBlock,
)


def test_columndef_accepts_type_format():
    col = ColumnDef(header="MRR", type="number", format="currency")
    assert col.type == "number" and col.format == "currency"
    bare = ColumnDef(header="Name")
    assert bare.type is None and bare.format is None


def test_hero_value_str_or_number():
    assert HeroCardBlock(label="R", value="$3.7M").value == "$3.7M"
    assert HeroCardBlock(label="R", value=1203456, format="currency").value == 1203456
    zero = HeroCardBlock(label="R", value=0.0, format="number", unit="visits")
    assert zero.value == 0 and zero.unit == "visits"
    assert HeroCardBlock(label="R").value == ""


def test_hero_format_rejects_unknown():
    with pytest.raises(ValidationError):
        HeroCardBlock(label="R", value=1, format="compact")


def test_series_axis_literal():
    assert ChartDataSeries(name="a", values=[1], axis="right").axis == "right"
    assert ChartDataSeries(name="a", values=[1]).axis is None
    with pytest.raises(ValidationError):
        ChartDataSeries(name="a", values=[1], axis="middle")


def test_chart_y_axis_labels_and_series_axis_survive_normalizer():
    block = ChartBlock(
        chart_type="bar",
        labels=["a", "b"],
        series=[
            {"name": "x", "values": [1, 2]},
            {"name": "y", "data": [3, 4], "axis": "right"},
        ],
        y_axis_labels=["Left", None],
    )
    assert block.series[1].axis == "right"
    assert block.series[1].values == [3, 4]
    assert block.y_axis_labels == ["Left", None]


def test_table_columndef_hints_survive_normalizer():
    block = TableBlock(
        columns=[
            {"header": "MRR", "type": "number", "format": "currency"},
            {"header": "Name"},
        ],
        rows=[[1.5, "a"]],
    )
    assert block.columns[0].type == "number"
    assert block.columns[0].format == "currency"
    assert block.columns[1].type is None


@pytest.mark.parametrize("label_key", [None, "categories", "x_axis_labels", "labels"])
def test_comparison_chart_recovers_labels(label_key: str | None) -> None:
    """Validate the JSON document returned by get_infographic before rendering."""
    import json

    from parrot.models.infographic import InfographicResponse

    chart = {
        "type": "chart",
        "chart_type": "bar",
        "series": [{"name": "Previous", "values": [4]}, {"name": "Current", "data": [169, 10, 19, 2, 45]}],
    }
    categories = ["North", "South", "East", "West", "Central"]
    if label_key:
        chart[label_key] = categories
    document = InfographicResponse.model_validate_json(json.dumps({"layout": "comparison", "blocks": [chart]}))
    block = document.blocks[0]
    assert block.labels == (categories if label_key else ["1", "2", "3", "4", "5"])
    assert block.series[1].values == [169, 10, 19, 2, 45]


def test_old_payloads_unchanged():
    table = TableBlock(columns=["A", "B"], rows=[["x", "y"]])
    assert table.columns == ["A", "B"]
    dumped = ChartDataSeries(name="n", values=[1]).model_dump()
    assert dumped == {"name": "n", "values": [1], "color": None, "axis": None}


def test_mixed_or_narrative_grid_still_requires_card_titles() -> None:
    from parrot.models.infographic import InfographicResponse

    with pytest.raises(ValidationError, match="title"):
        InfographicResponse.model_validate({"blocks": [{"type": "card_grid", "cards": [{"body": "Untitled"}]}]})
    document = InfographicResponse.model_validate({"blocks": [{"type": "card_grid", "cards": [{"title": "Notes"}]}]})
    assert document.blocks[0].type == "card_grid"


@pytest.mark.asyncio
@pytest.mark.parametrize("accept", ["text/html", "application/json"])
async def test_infographic_endpoint_renders_wrapped_hero_cards_without_artifact_mode(accept: str) -> None:
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from parrot.bots.abstract import AbstractBot
    from parrot.models.infographic import InfographicResponse
    from parrot.models.outputs import OutputMode

    cards = [
        {"type": "hero_card", "label": "Visits", "value": 123, "format": "number", "trend": "up", "trend_value": "+5.2%"},
        {"type": "hero_card", "label": "Stores", "value": 17, "trend": "stable"},
        {"type": "hero_card", "label": "Accounts", "value": 9, "trend": "up"},
        {"type": "hero_card", "label": "Sales seen", "value": 0.6, "format": "percent", "trend_value": "+0.8%"},
    ]
    blocks = [{"type": "title", "title": "Report"}, {"type": "card_grid", "cards": cards}]
    answer = SimpleNamespace(structured_output=None, output=json.dumps({"blocks": blocks}))
    agent = SimpleNamespace(ask=AsyncMock(return_value=answer))
    result = await AbstractBot.get_infographic(agent, "Visits", template="executive", theme="light", accept=accept)

    assert agent.ask.await_args.kwargs["output_mode"] == OutputMode.DEFAULT
    assert agent.ask.await_args.kwargs["structured_output"] is InfographicResponse
    assert [card.label for card in result.structured_output.blocks[1:]] == [card["label"] for card in cards]
    assert result.structured_output.blocks[1].trend_value == "+5.2%"
    if accept == "text/html":
        assert result.output_mode == OutputMode.HTML
        assert "+5.2%" in result.content
        assert "Visits" in result.content


def test_executive_blocks_normalize_model_field_names() -> None:
    from parrot.models.infographic import InfographicResponse

    document = InfographicResponse.model_validate(
        {
            "template": "executive",
            "theme": "corporate",
            "blocks": [
                {"type": "summary", "summary": "461 new accounts opened."},
                {
                    "type": "table",
                    "columns": ["Region", "Visits", "VHI Blitz"],
                    "data": [{"Visits": 720, "VHI Blitz": 245, "Region": "Mountain"}],
                },
                {"type": "callout", "title": "Coverage", "message": "Consider reporting factors."},
            ],
        }
    )
    summary, table, callout = document.model_dump()["blocks"]
    assert summary["content"] == "461 new accounts opened."
    assert table["rows"] == [["Mountain", 720, 245]]
    assert callout["content"] == "Consider reporting factors."


def test_canonical_infographic_fields_take_priority() -> None:
    from parrot.models.infographic import CalloutBlock, SummaryBlock

    assert SummaryBlock(content="canonical", summary="alias").content == "canonical"
    assert CalloutBlock(content="canonical", text="alias").content == "canonical"
    assert TableBlock(columns=["Visits"], rows=[], data=[{"Visits": 720}]).rows == []
    with pytest.raises(ValidationError):
        CalloutBlock(title="Missing body")
