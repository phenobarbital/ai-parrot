"""RepeatConfig and FormField.repeat (FEAT-1083)."""

import uuid

import pytest
from pydantic import ValidationError

from parrot_formdesigner.core import FieldType, FormField, RepeatConfig
from parrot_formdesigner.core.relations import EntityRef, RelationSpec


def _item(**overrides) -> FormField:
    """One question of an entry."""
    values = {"field_id": "item", "field_type": FieldType.TEXT, "label": "Item", "required": True}
    return FormField(**{**values, **overrides})


def _group(children: list[FormField] | None) -> FormField:
    """The template of one entry."""
    return FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=children)


def _loop(**overrides) -> FormField:
    """A valid Loop; ``overrides`` replace FormField arguments."""
    values = {
        "field_id": "sales",
        "field_type": FieldType.ARRAY,
        "label": "Sales",
        "repeat": RepeatConfig(entry_label="Sale"),
        "item_template": _group([_item()]),
    }
    return FormField(**{**values, **overrides})


def test_repeat_config_modes() -> None:
    assert RepeatConfig().mode == "button"
    assert RepeatConfig(mode="number", count_field_id="n").count_field_uid is None
    assert RepeatConfig(mode="number", count_field_uid=uuid.uuid4()).count_field_id is None
    with pytest.raises(ValidationError, match="requires count_field_id"):
        RepeatConfig(mode="number")
    with pytest.raises(ValidationError, match="does not use a count field"):
        RepeatConfig(mode="button", count_field_id="n")
    with pytest.raises(ValidationError, match="Extra inputs"):
        RepeatConfig(max_entries=3)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"field_type": FieldType.TEXT}, "requires field_type=ARRAY"),
        (
            {
                "relation": RelationSpec(
                    cardinality="many", mode="embed", target=EntityRef(namespace="db", entity="x"), inverse_field="item"
                )
            },
            "cannot be combined with relation",
        ),
        ({"item_template": None}, "GROUP with at least one child"),
        ({"item_template": _item()}, "GROUP with at least one child"),
        ({"item_template": _group([])}, "GROUP with at least one child"),
        (
            {"item_template": _group([_item(field_type=FieldType.ARRAY, item_template=_item(field_id="x"))])},
            "ARRAY inside an entry",
        ),
        (
            {
                "item_template": _group(
                    [
                        FormField(
                            field_id="nested",
                            field_type=FieldType.GROUP,
                            label="N",
                            children=[_item(field_type=FieldType.ARRAY)],
                        )
                    ]
                )
            },
            "ARRAY inside an entry",
        ),
    ],
)
def test_repeat_requires_array_of_group(overrides: dict, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _loop(**overrides)


def test_field_without_repeat_unchanged() -> None:
    stored = _loop(repeat=None).model_dump(mode="json")
    del stored["repeat"]
    assert FormField.model_validate(stored).repeat is None


def test_loop_round_trip() -> None:
    loop = _loop(
        repeat=RepeatConfig(mode="number", count_field_id="n", entry_label="Sale"),
        constraints={"max_items": 5},
    )
    assert FormField.model_validate(loop.model_dump(mode="json")) == loop
