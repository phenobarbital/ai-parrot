"""Validation of the entries of an ARRAY (FEAT-1083)."""

import pytest
from parrot_formdesigner.core import (
    DependencyRule,
    FieldCondition,
    FieldType,
    FormField,
    FormSchema,
    FormSection,
    RepeatConfig,
    resolve_rule_references,
)
from parrot_formdesigner.core.relations import EntityRef, RelationSpec
from parrot_formdesigner.services.entry_validation import EntryValidator, has_validated_rows
from parrot_formdesigner.services.validators import FormValidator


def _field(field_id: str, field_type: FieldType = FieldType.TEXT, **kwargs) -> FormField:
    kwargs.setdefault("label", field_id)
    return FormField(field_id=field_id, field_type=field_type, **kwargs)


def _loop_form(*children: FormField, **loop) -> FormSchema:
    """sales_count drives sales; ``children`` are the questions of each sale."""
    template = _field("sale", FieldType.GROUP, label="Sale entry", children=list(children))
    loop.setdefault("repeat", RepeatConfig(mode="number", count_field_id="sales_count", entry_label="Sale"))
    sales = _field("sales", FieldType.ARRAY, label="Sales", item_template=template, **loop)
    form = FormSchema(
        form_id="loop",
        title="Loop",
        sections=[FormSection(section_id="s", fields=[_field("sales_count", FieldType.INTEGER), sales])],
    )
    return resolve_rule_references(form)


@pytest.fixture
def loop_form() -> FormSchema:
    """The sales example: product_name is required and shown only when is_new is true."""
    return _loop_form(
        _field("item", label="Item", required=True),
        _field("value", FieldType.NUMBER, label="Value", required=True, constraints={"min_value": 1}),
        _field("is_new", FieldType.BOOLEAN),
        _field(
            "product_name",
            label="Product name",
            required=True,
            depends_on=DependencyRule(
                conditions=[FieldCondition(field_id="is_new", operator="eq", value=True)], effect="show"
            ),
        ),
    )


async def _check(form: FormSchema, rows: list, **overrides):
    """Run EntryValidator on the ARRAY of ``form``."""
    array = next(f for f in form.iter_fields_recursive() if f.field_type == FieldType.ARRAY)
    options = {
        "answers": {},
        "visible": True,
        "expected": None,
        "locale": "en",
        "auth_context": None,
        "location_vars": None,
        "visit_context": None,
    }
    return await EntryValidator(FormValidator()).validate(form, array, rows, **{**options, **overrides})


async def test_loop_required_and_types(loop_form: FormSchema) -> None:
    result = await _check(loop_form, [{}, {"item": "Ink", "value": "abc"}, {"item": "Ink", "value": 0}])

    assert set(result.errors) == {"sales[0].item", "sales[0].value", "sales[1].value", "sales[2].value"}
    assert result.errors["sales[0].item"] == ["Sale 1: Item is required"]
    assert result.errors["sales[2].value"] == ["Sale 3: Value must be at least 1.0"]


async def test_loop_error_names_entry(loop_form: FormSchema) -> None:
    rows = [{"item": "Ink", "value": 2}, {"value": 2}]
    result = await _check(loop_form, rows)
    assert result.errors == {"sales[1].item": ["Sale 2: Item is required"]}

    unnamed = _loop_form(_field("item", required=True), repeat=RepeatConfig())
    result = await _check(unnamed, [{}])
    assert result.errors == {"sales[0].item": ["Sale entry 1: item is required"]}


async def test_loop_hidden_child_not_required(loop_form: FormSchema) -> None:
    rows = [{"item": "a", "value": 1, "is_new": False}, {"item": "b", "value": 1, "is_new": True}]
    result = await _check(loop_form, rows)
    assert list(result.errors) == ["sales[1].product_name"]


async def test_loop_hidden_child_with_a_value_is_still_validated() -> None:
    hidden = _field(
        "n",
        FieldType.NUMBER,
        depends_on=DependencyRule(conditions=[FieldCondition(field_id="flag", operator="eq", value="yes")]),
    )
    result = await _check(_loop_form(_field("flag"), hidden), [{"flag": "no", "n": "abc"}])
    assert list(result.errors) == ["sales[0].n"]


async def test_loop_not_visible_requires_nothing(loop_form: FormSchema) -> None:
    result = await _check(loop_form, [{}], visible=False)
    assert result.errors == {}


async def test_loop_count_mismatch(loop_form: FormSchema) -> None:
    rows = [{"value": "abc"}]
    result = await _check(loop_form, rows, expected=3)
    assert result.errors == {"sales": ["Sales: 3 entries expected, 1 received"]}
    assert result.entries == rows
    assert (await _check(loop_form, rows, expected=0)).errors["sales"] == ["Sales: 0 entries expected, 1 received"]


@pytest.mark.parametrize("row", [None, 3, "text", [1], []])
async def test_loop_malformed_rows(loop_form: FormSchema, row) -> None:
    result = await _check(loop_form, [row, {"item": "a", "value": 1}])
    assert result.errors == {"sales[0]": ["Sale 1 is not valid"]}
    assert result.entries[0] == row


async def test_loop_sanitized_rows(loop_form: FormSchema) -> None:
    rows = [{"item": " Printer ", "value": "249", "stray": 1}, {"item": "Ink", "value": 18}]
    result = await _check(loop_form, rows)

    assert result.errors == {}
    assert result.entries == [{"item": "Printer", "value": 249.0, "stray": 1}, {"item": "Ink", "value": 18}]
    assert rows[0]["value"] == "249"


@pytest.mark.parametrize("blank", ["", "   ", None, {}])
async def test_loop_blank_optional_answer_is_omitted(blank) -> None:
    form = _loop_form(_field("qty", FieldType.INTEGER), _field("note"))
    result = await _check(form, [{"qty": blank, "note": blank}])
    assert result.errors == {}
    assert result.entries == [{}]


async def test_loop_voice_answer_that_cannot_be_stored_is_an_error() -> None:
    form = _loop_form(_field("qty", FieldType.INTEGER))
    result = await _check(form, [{"qty": {"answer": "", "blob_ref": "b"}}])
    assert list(result.errors) == ["sales[0].qty"]


async def test_loop_photo_answer_kept() -> None:
    photo = {
        "url": "https://example.com/p.png",
        "filename": "p.png",
        "content_type": "image/png",
        "size": 10,
        "photo_uuid": "7f9c2ba4-e88f-4a1b-9d3c-1f2a3b4c5d6e",
    }
    result = await _check(_loop_form(_field("photo", FieldType.IMAGE)), [{"photo": dict(photo)}])
    assert result.errors == {}
    assert result.entries == [{"photo": photo}]


async def test_loop_nested_group_answers_are_entry_keys() -> None:
    group = _field("extra", FieldType.GROUP, children=[_field("inner", required=True)])
    form = _loop_form(group)

    assert list((await _check(form, [{}])).errors) == ["sales[0].inner"]
    assert (await _check(form, [{"inner": "x"}])).entries == [{"inner": "x"}]


async def test_single_question_rows_keep_their_position() -> None:
    template = _field("name", label="Name")
    names = _field("names", FieldType.ARRAY, label="Names", item_template=template)
    form = FormSchema(form_id="p", title="P", sections=[FormSection(section_id="s", fields=[names])])

    result = await _check(form, ["", " ok "])
    assert result.entries == [None, "ok"]

    template.required = True
    result = await _check(form, ["", "ok"])
    assert result.errors == {"names[0]": ["Name 1: Name is required"]}
    assert result.entries == ["", "ok"]  # a refused answer is kept as it arrived


def test_has_validated_rows() -> None:
    template = _field("row", FieldType.GROUP, children=[_field("item")])
    target = EntityRef(namespace="db", entity="x")
    embed = RelationSpec(cardinality="many", mode="embed", target=target, inverse_field="item")

    assert has_validated_rows(_field("a", FieldType.ARRAY, item_template=template, repeat=RepeatConfig()))
    assert has_validated_rows(_field("a", FieldType.ARRAY, item_template=_field("x")))
    assert not has_validated_rows(_field("a", FieldType.ARRAY, item_template=template, relation=embed))
    assert not has_validated_rows(_field("a", FieldType.ARRAY))
    assert not has_validated_rows(_field("a"))
