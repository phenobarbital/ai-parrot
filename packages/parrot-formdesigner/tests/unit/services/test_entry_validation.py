"""Validation of the entries of an ARRAY (FEAT-1083)."""

import pytest
from parrot_formdesigner.core import (
    DependencyRule,
    FieldCondition,
    FieldConstraints,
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


async def test_loop_spoken_answer_without_transcript_keeps_its_audio() -> None:
    answer = {"qty": {"answer": "", "blob_ref": "b"}}
    result = await _check(_loop_form(_field("qty", FieldType.INTEGER)), [answer])
    assert result.errors == {}
    assert result.entries[0]["qty"]["answer"] is None
    assert result.entries[0]["qty"]["blob_ref"] == "b"

    result = await _check(_loop_form(_field("qty", FieldType.INTEGER, required=True)), [answer])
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


# ---------------------------------------------------------------------------
# Through FormValidator.validate
# ---------------------------------------------------------------------------


def _sale(**overrides) -> dict:
    return {"item": "Ink", "value": 5, **overrides}


async def test_submit_checks_every_entry_and_sanitizes(loop_form: FormSchema) -> None:
    data = {"sales_count": "2", "sales": [_sale(value="249"), _sale(value="abc")]}
    result = await FormValidator().validate(loop_form, data)
    assert list(result.errors) == ["sales[1].value"]

    data["sales"][1]["value"] = "18"
    result = await FormValidator().validate(loop_form, data)
    assert result.errors == {}
    assert [row["value"] for row in result.sanitized_data["sales"]] == [249.0, 18.0]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"sales_count": 3, "sales": [_sale()]}, "Sales: 3 entries expected, 1 received"),
        ({"sales_count": 0, "sales": [_sale()]}, "Sales: 0 entries expected, 1 received"),
        ({"sales": [_sale()]}, "Sales: 0 entries expected, 1 received"),
        ({"sales_count": 2}, "Sales: 2 entries expected, 0 received"),
        ({"sales_count": {"answer": "2", "blob_ref": "b"}, "sales": []}, "Sales: 2 entries expected, 0 received"),
    ],
)
async def test_submit_count_mismatch(loop_form: FormSchema, data: dict, message: str) -> None:
    result = await FormValidator().validate(loop_form, data)
    assert result.errors == {"sales": [message]}


@pytest.mark.parametrize("data", [{}, {"sales_count": 0}, {"sales_count": 0, "sales": []}])
async def test_submit_zero_entries_of_a_required_loop(data: dict) -> None:
    """In number mode the number decides, so ``required`` is not enforced."""
    form = _loop_form(_field("item", required=True), required=True)
    result = await FormValidator().validate(form, data)
    assert result.errors == {}


async def test_submit_bad_driver_reports_only_the_driver(loop_form: FormSchema) -> None:
    result = await FormValidator().validate(loop_form, {"sales_count": "many", "sales": [_sale()]})
    assert list(result.errors) == ["sales_count"]


def _show_when_on() -> DependencyRule:
    return DependencyRule(conditions=[FieldCondition(field_id="on", operator="eq", value="yes")], effect="show")


@pytest.mark.parametrize("hidden", ["sales_count", "sales"])
async def test_submit_hidden_driver_or_loop_is_not_counted(hidden: str) -> None:
    form = _loop_form(_field("item", required=True))
    count, sales = form.sections[0].fields
    target = count if hidden == "sales_count" else sales
    target.depends_on = _show_when_on()
    form.sections[0].fields.insert(0, _field("on"))
    resolve_rule_references(form)

    result = await FormValidator().validate(form, {"on": "no", "sales_count": 3, "sales": [{}]})

    # A hidden Loop requires nothing; a hidden driver leaves the Loop itself visible.
    assert list(result.errors) == ([] if hidden == "sales" else ["sales[0].item"])


async def test_submit_required_loop_in_button_mode() -> None:
    form = _loop_form(_field("item"), repeat=RepeatConfig(), required=True)
    assert list((await FormValidator().validate(form, {"sales": []})).errors) == ["sales"]
    assert list((await FormValidator().validate(form, {})).errors) == ["sales"]

    optional = _loop_form(_field("item"), repeat=RepeatConfig())
    result = await FormValidator().validate(optional, {"sales": []})
    assert result.errors == {}
    assert result.sanitized_data["sales"] == []


async def test_submit_loop_refuses_a_single_value(loop_form: FormSchema) -> None:
    result = await FormValidator().validate(loop_form, {"sales_count": 1, "sales": "Printer"})
    assert result.errors == {"sales": ["Sales must be a list of entries"]}


async def test_submit_loop_max_items_skips_rows() -> None:
    form = _loop_form(_field("item", required=True), constraints={"max_items": 1})
    result = await FormValidator().validate(form, {"sales_count": 2, "sales": [{}, {}]})
    assert list(result.errors) == ["sales"]


def _names_form() -> FormSchema:
    names = _field("names", FieldType.ARRAY, label="Names", item_template=_field("name", required=True))
    return FormSchema(form_id="p", title="P", sections=[FormSection(section_id="s", fields=[names])])


async def test_submit_plain_array_rows_validated() -> None:
    result = await FormValidator().validate(_names_form(), {"names": ["", "ok"]})
    assert list(result.errors) == ["names[0]"]


async def test_submit_plain_array_still_wraps_a_single_value() -> None:
    result = await FormValidator().validate(_names_form(), {"names": "solo"})
    assert result.errors == {}
    assert result.sanitized_data == {"names": ["solo"]}


async def test_undeclared_root_keys_do_not_reach_the_entries(monkeypatch) -> None:
    """The work of one row must not grow with the size of the submitted body."""
    from parrot_formdesigner.core import FormSection
    from parrot_formdesigner.services import entry_validation

    seen: list[set[str]] = []
    real = entry_validation.entry_scope

    def spy(questions, answers, values):
        seen.append(set(answers))
        return real(questions, answers, values)

    monkeypatch.setattr(entry_validation, "entry_scope", spy)
    names = FormField(
        field_id="names",
        field_type=FieldType.ARRAY,
        label="Names",
        item_template=FormField(field_id="who", field_type=FieldType.TEXT, label="Who"),
    )
    other = FormField(field_id="other", field_type=FieldType.TEXT, label="Other")
    form = FormSchema(form_id="f", title="F", sections=[FormSection(section_id="s", fields=[other, names])])

    result = await FormValidator().validate(form, {"other": "x", "names": ["a", "b"], "junk1": 1, "junk2": 2})

    assert result.is_valid, result.errors
    assert seen == [{"other", "names"}, {"other", "names"}]


async def test_many_rows_let_other_tasks_run() -> None:
    import asyncio

    from parrot_formdesigner.core import FormSection

    names = FormField(
        field_id="names",
        field_type=FieldType.ARRAY,
        label="Names",
        item_template=FormField(field_id="who", field_type=FieldType.TEXT, label="Who"),
    )
    form = FormSchema(form_id="f", title="F", sections=[FormSection(section_id="s", fields=[names])])
    ticks = 0

    async def tick() -> None:
        nonlocal ticks
        while True:
            await asyncio.sleep(0)
            ticks += 1

    ticker = asyncio.create_task(tick())
    try:
        await FormValidator().validate(form, {"names": ["a"] * 1000})
    finally:
        ticker.cancel()
    assert ticks >= 5


@pytest.mark.parametrize("field_type", [FieldType.NUMBER, FieldType.INTEGER])
@pytest.mark.parametrize("value", [float("inf"), float("nan"), "1e999", "nan"])
async def test_non_finite_numbers_are_an_error(field_type: FieldType, value: object) -> None:
    from parrot_formdesigner.core import FormSection

    qty = FormField(field_id="qty", field_type=field_type, label="Qty")
    rows = FormField(field_id="rows", field_type=FieldType.ARRAY, label="Rows", item_template=qty)
    root = FormField(field_id="total", field_type=field_type, label="Total")
    form = FormSchema(form_id="f", title="F", sections=[FormSection(section_id="s", fields=[root, rows])])

    result = await FormValidator().validate(form, {"total": value, "rows": [value]})

    assert not result.is_valid
    assert set(result.errors) == {"total", "rows[0]"}


async def test_structured_row_is_not_turned_into_text() -> None:
    """A plain ARRAY kept such rows as sent before its rows were validated."""
    rows = [{"name": "bob"}, ["x"], "ann"]

    result = await FormValidator().validate(_names_form(), {"names": rows})

    assert result.is_valid
    assert result.sanitized_data["names"] == rows


async def test_spoken_answer_drives_a_condition_of_its_entry(loop_form: FormSchema) -> None:
    spoken = {"answer": True, "source": "speech"}

    result = await _check(loop_form, [{"item": "Ink", "value": 5, "is_new": spoken}])

    assert set(result.errors) == {"sales[0].product_name"}


def _remote(field_id: str = "lookup") -> FormField:
    return _field(field_id, FieldType.REMOTE_RESPONSE, meta={"endpoint": "https://example.com"})


def _array_form(template: FormField, **kwargs) -> FormSchema:
    array = _field("rows", FieldType.ARRAY, label="Rows", item_template=template, **kwargs)
    return FormSchema(form_id="a", title="A", sections=[FormSection(section_id="s", fields=[array])])


@pytest.mark.parametrize(
    ("constraints", "count", "ok"),
    [
        (None, 100, True),
        (None, 101, False),
        ({"max_items": 150}, 150, True),
        ({"max_items": 150}, 151, False),
        ({"max_items": 2}, 3, False),
        ({"min_items": 120}, 120, True),
    ],
)
async def test_loop_default_limit(constraints: dict | None, count: int, ok: bool) -> None:
    form = _loop_form(_field("item"), repeat=RepeatConfig(), constraints=constraints)

    result = await FormValidator().validate(form, {"sales": [{"item": "Ink"}] * count})

    assert result.is_valid is ok
    if not ok:
        assert result.errors == {"sales": [f"Sales must have at most {(constraints or {}).get('max_items', 100)} items"]}


@pytest.mark.parametrize("nested", [False, True])
async def test_remote_rows_are_capped_before_any_call(monkeypatch: pytest.MonkeyPatch, nested: bool) -> None:
    calls = []

    async def _resolve(self, field, value, *args, **kwargs):
        calls.append(value)
        return []

    monkeypatch.setattr(FormValidator, "_validate_remote_response", _resolve)
    template = _remote()
    if nested:
        template = _field("row", FieldType.GROUP, children=[_field("inner", FieldType.GROUP, children=[_remote()])])
    form = _array_form(template)
    row = {"lookup": "x"} if nested else "x"

    result = await FormValidator().validate(form, {"rows": [row] * 101})
    assert result.errors == {"rows": ["Rows must have at most 100 items"]}
    assert calls == []

    assert (await FormValidator().validate(form, {"rows": [row] * 3})).is_valid
    assert len(calls) == 3


async def test_plain_array_has_no_default_limit() -> None:
    result = await FormValidator().validate(_array_form(_field("name")), {"rows": ["x"] * 150})

    assert result.is_valid


@pytest.mark.parametrize("declared", [None, {"min_value": -5}])
async def test_negative_count_is_reported_on_the_driving_question(declared: dict | None) -> None:
    form = _loop_form(_field("item"))
    form.sections[0].fields[0] = form.sections[0].fields[0].model_copy(
        update={"constraints": FieldConstraints(**declared) if declared else None}
    )

    result = await FormValidator().validate(form, {"sales_count": -1, "sales": []})

    assert result.errors == {"sales_count": ["sales_count must be at least 0"]}


async def test_count_keeps_a_stricter_minimum_and_other_numbers_stay_free() -> None:
    form = _loop_form(_field("item"))
    count = form.sections[0].fields[0]
    form.sections[0].fields[0] = count.model_copy(update={"constraints": FieldConstraints(min_value=2)})
    form.sections[0].fields.append(_field("balance", FieldType.INTEGER))

    result = await FormValidator().validate(form, {"sales_count": 1, "sales": [{"item": "Ink"}], "balance": -3})

    assert result.errors == {"sales_count": ["sales_count must be at least 2.0"]}


@pytest.mark.parametrize("blank", [None, "", "  ", {}])
async def test_blank_driving_answer_counts_as_zero(blank: object) -> None:
    form = _loop_form(_field("item"))

    assert (await FormValidator().validate(form, {"sales_count": blank, "sales": []})).is_valid
    result = await FormValidator().validate(form, {"sales_count": blank, "sales": [{"item": "Ink"}]})
    assert result.errors == {"sales": ["Sales: 0 entries expected, 1 received"]}


@pytest.mark.parametrize("blank", ["", "  ", {}])
@pytest.mark.parametrize("field_type", list(FieldType))
async def test_blank_optional_answer_never_raises(field_type: FieldType, blank: object) -> None:
    form = FormSchema(
        form_id="b", title="B", sections=[FormSection(section_id="s", fields=[_field("x", field_type)])]
    )

    result = await FormValidator().validate(form, {"x": blank})

    if field_type in (FieldType.NUMBER, FieldType.INTEGER, FieldType.NPS, FieldType.PLACE, FieldType.MULTI_UPLOAD):
        assert result.is_valid
        assert "x" not in result.sanitized_data


async def test_blank_required_number_is_still_required() -> None:
    form = FormSchema(
        form_id="b",
        title="B",
        sections=[FormSection(section_id="s", fields=[_field("x", FieldType.INTEGER, required=True)])],
    )

    assert (await FormValidator().validate(form, {"x": ""})).errors == {"x": ["x is required"]}
