"""x-repeat in the JSON Schema output (FEAT-1083)."""

from parrot_formdesigner.core import (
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
