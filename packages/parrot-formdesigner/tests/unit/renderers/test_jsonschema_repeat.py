"""x-repeat in the JSON Schema output (FEAT-1083)."""

import uuid

import pytest
from parrot_formdesigner.core import (
    FieldConstraints,
    FieldType,
    FormField,
    FormSchema,
    FormSection,
    RepeatConfig,
    resolve_rule_references,
)
from parrot_formdesigner.renderers import JsonSchemaRenderer


async def test_jsonschema_emits_x_repeat() -> None:
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Item")
    loop = FormField(
        field_id="sales",
        field_type=FieldType.ARRAY,
        label="Sales",
        item_template=FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item]),
        repeat=RepeatConfig(mode="number", count_field_id="n", entry_label="Sale"),
    )
    plain = FormField(
        field_id="names",
        field_type=FieldType.ARRAY,
        label="Names",
        item_template=FormField(field_id="name", field_type=FieldType.TEXT, label="Name"),
    )
    count = FormField(field_id="n", field_type=FieldType.INTEGER, label="N")
    form = resolve_rule_references(
        FormSchema(form_id="j", title="J", sections=[FormSection(section_id="s", fields=[count, loop, plain])])
    )

    properties = (await JsonSchemaRenderer().render(form)).content["properties"]

    assert properties["sales"]["x-repeat"] == {
        "mode": "number",
        "count_field_id": "n",
        "count_field_uid": str(count.field_uid),
        "entry_label": "Sale",
    }
    assert "x-repeat" not in properties["names"]


def _loop(**kwargs) -> FormField:
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Item")
    return FormField(
        field_id="sales",
        field_type=FieldType.ARRAY,
        label="Sales",
        item_template=FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item]),
        **kwargs,
    )


@pytest.mark.parametrize("grouped", [False, True])
async def test_x_repeat_follows_a_renamed_driving_question(grouped: bool) -> None:
    count = FormField(field_id="n", field_type=FieldType.INTEGER, label="N")
    loop = _loop(repeat=RepeatConfig(mode="number", count_field_id="n"))
    if grouped:
        loop = FormField(field_id="block", field_type=FieldType.GROUP, label="Block", children=[loop])
    form = resolve_rule_references(
        FormSchema(form_id="j", title="J", sections=[FormSection(section_id="s", fields=[count, loop])])
    )
    form.sections[0].fields[0].field_id = "how_many"

    properties = (await JsonSchemaRenderer().render(form)).content["properties"]
    if grouped:
        properties = {**properties, **properties["block"]["properties"]}

    assert properties["sales"]["x-repeat"]["count_field_id"] == "how_many"
    assert "how_many" in properties


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"repeat": RepeatConfig()}, 100),
        ({"repeat": RepeatConfig(), "constraints": FieldConstraints(max_items=7)}, 7),
        ({}, None),
    ],
)
async def test_max_items_publishes_the_limit_the_server_applies(kwargs: dict, expected: int | None) -> None:
    form = FormSchema(form_id="j", title="J", sections=[FormSection(section_id="s", fields=[_loop(**kwargs)])])

    prop = (await JsonSchemaRenderer().render(form)).content["properties"]["sales"]

    assert prop.get("maxItems") == expected


async def test_nested_array_does_not_publish_a_limit_the_server_does_not_apply() -> None:
    lookup = FormField(field_id="lookup", field_type=FieldType.REMOTE_RESPONSE, label="Lookup")
    inner = FormField(field_id="inner", field_type=FieldType.ARRAY, label="Inner", item_template=lookup)
    row = FormField(field_id="row", field_type=FieldType.GROUP, label="Row", children=[inner])
    outer = FormField(field_id="outer", field_type=FieldType.ARRAY, label="Outer", item_template=row)
    direct = inner.model_copy(update={"field_id": "direct", "field_uid": uuid.uuid4()})
    form = FormSchema(form_id="j", title="J", sections=[FormSection(section_id="s", fields=[outer])])
    root = FormSchema(form_id="k", title="K", sections=[FormSection(section_id="s", fields=[direct])])

    nested = (await JsonSchemaRenderer().render(form)).content["properties"]["outer"]["items"]["properties"]["inner"]
    prop = (await JsonSchemaRenderer().render(root)).content["properties"]["direct"]

    assert "maxItems" not in nested
    assert prop["maxItems"] == 100
