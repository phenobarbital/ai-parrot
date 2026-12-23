"""Tests for FEAT-234 TASK-1526: rule-integrity pass + extended cycle detection."""

import uuid

import pytest

from parrot_formdesigner.core import (
    ConditionOperator,
    DependencyOperation,
    DependencyRule,
    FieldCondition,
    FieldType,
    FormField,
    FormSchema,
    FormSection,
    FormSubsection,
    LogicGroup,
    PostDependency,
    RepeatConfig,
    resolve_rule_references,
)
from parrot_formdesigner.services import FormValidator


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _field(
    field_id: str,
    field_type: FieldType = FieldType.TEXT,
    *,
    depends_on: DependencyRule | None = None,
    post_depends: list[PostDependency] | None = None,
) -> FormField:
    return FormField(
        field_id=field_id,
        field_type=field_type,
        label=field_id,
        depends_on=depends_on,
        post_depends=post_depends,
    )


def _form(*fields: FormField) -> FormSchema:
    """Build a FormSchema and resolve its rule references (FEAT-393).

    FormValidator reads conditions/operations via field_uid — every test
    form must go through resolve_rule_references() before validation, same
    as any real build boundary.
    """
    form = FormSchema(
        form_id="test",
        title="Test",
        sections=[FormSection(section_id="s1", fields=list(fields))],
    )
    return resolve_rule_references(form)


def _cond(field_id: str, op: ConditionOperator = ConditionOperator.EQ, value: str = "x") -> FieldCondition:
    return FieldCondition(field_id=field_id, operator=op, value=value)


@pytest.fixture
def validator() -> FormValidator:
    return FormValidator()


# ---------------------------------------------------------------------------
# TASK-1526 — rule-integrity: unknown references
# ---------------------------------------------------------------------------


class TestUnknownReferences:
    def test_depends_on_references_unknown_field(self, validator: FormValidator) -> None:
        """A resolved condition whose field_uid matches no field in the
        form (e.g. orphaned by a later edit) is caught by validate_rules
        itself. Genuinely dangling AUTHORED field_id references are instead
        caught earlier, at resolve_rule_references() time (FEAT-393) — see
        test_resolution.py::test_unknown_reference_errors — so this test
        constructs an already-"resolved" (field_uid-only) condition
        directly rather than going through the auto-resolving _form()."""
        orphan_uid = uuid.uuid4()
        cond = FieldCondition(field_uid=orphan_uid, operator=ConditionOperator.EQ, value="x")
        f = _field("f1", depends_on=DependencyRule(conditions=[cond]))
        form = FormSchema(
            form_id="test", title="Test", sections=[FormSection(section_id="s1", fields=[f])]
        )
        errors = validator.validate_rules(form)
        assert any("unknown field" in e for e in errors), errors

    def test_post_depends_targets_unknown_field(self, validator: FormValidator) -> None:
        """A dangling ``target`` (never resolved to a real field_uid) is
        caught by validate_rules itself. Built without the auto-resolving
        _form() — resolve_rule_references() would already raise for a
        genuinely-authored dangling target (FEAT-393)."""
        f = _field("f1", post_depends=[PostDependency(target="ghost", effect="show")])
        form = FormSchema(
            form_id="test", title="Test", sections=[FormSection(section_id="s1", fields=[f])]
        )
        errors = validator.validate_rules(form)
        assert any("ghost" in e for e in errors)

    def test_operation_references_unknown_operand(self, validator: FormValidator) -> None:
        """Same as above, for an operation operand — built without the
        auto-resolving _form() (FEAT-393)."""
        f1 = _field("f1", field_type=FieldType.NUMBER)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(
                conditions=[FieldCondition(field_uid=f1.field_uid, operator=ConditionOperator.EQ, value="x")],
                operations=[DependencyOperation(op="copy", operands=["phantom"], target="f2")],
            ),
        )
        form = FormSchema(
            form_id="test", title="Test", sections=[FormSection(section_id="s1", fields=[f1, f2])]
        )
        errors = validator.validate_rules(form)
        assert any("phantom" in e for e in errors)

    def test_post_depends_condition_references_unknown(self, validator: FormValidator) -> None:
        """Same orphaned-field_uid scenario as
        test_depends_on_references_unknown_field, for a post_depends
        condition (FEAT-393 — see that test's docstring for why this
        constructs a "resolved" condition directly, WITHOUT going through
        resolve_rule_references() — that function now validates an
        already-set field_uid against the form's known UIDs too (code
        review fix), so it would correctly raise on this orphan UID
        earlier than this test intends to exercise; validate_rules() is
        the layer under test here, not resolve_rule_references())."""
        orphan_uid = uuid.uuid4()
        cond = FieldCondition(field_uid=orphan_uid, operator=ConditionOperator.EQ, value="x")
        f1 = _field("f1")
        f2 = _field(
            "f2",
            post_depends=[
                PostDependency(target="f3", effect="show", conditions=[cond])
            ],
        )
        f3 = _field("f3")
        form = FormSchema(
            form_id="test",
            title="Test",
            sections=[FormSection(section_id="s1", fields=[f1, f2, f3])],
        )
        errors = validator.validate_rules(form)
        assert any("unknown field" in e for e in errors), errors


# ---------------------------------------------------------------------------
# TASK-1526 — rule-integrity: ordering violations
# ---------------------------------------------------------------------------


class TestOrderingViolations:
    def test_depends_on_referencing_later_field(self, validator: FormValidator) -> None:
        """depends_on must only reference fields declared earlier."""
        f1 = _field("f1")
        f2 = _field(
            "f2",
            depends_on=DependencyRule(conditions=[_cond("f3")]),
        )
        f3 = _field("f3")
        form = _form(f1, f2, f3)
        errors = validator.validate_rules(form)
        assert any("f3" in e and "earlier" in e.lower() for e in errors), errors

    def test_post_depends_targeting_earlier_field(self, validator: FormValidator) -> None:
        """post_depends.target must only reference fields declared later."""
        f1 = _field("f1")
        f2 = _field(
            "f2",
            post_depends=[PostDependency(target="f1", effect="show")],
        )
        f3 = _field("f3")
        form = _form(f1, f2, f3)
        errors = validator.validate_rules(form)
        assert any("f1" in e and "later" in e.lower() for e in errors), errors

    def test_valid_pre_post_ordering_passes(self, validator: FormValidator) -> None:
        """A form with correct pre+post ordering has no rule errors."""
        f1 = _field("f1", field_type=FieldType.TEXT)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(conditions=[_cond("f1")]),
        )
        f3 = _field(
            "f3",
            post_depends=[PostDependency(target="f4", effect="cascade_clear")],
        )
        f4 = _field("f4")
        form = _form(f1, f2, f3, f4)
        errors = validator.validate_rules(form)
        assert errors == [], errors


# ---------------------------------------------------------------------------
# TASK-1526 — rule-integrity: operator/type compatibility
# ---------------------------------------------------------------------------


class TestOperatorTypeCompatibility:
    def test_numeric_operator_on_text_field_errors(self, validator: FormValidator) -> None:
        f1 = _field("f1", field_type=FieldType.TEXT)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(
                conditions=[_cond("f1", ConditionOperator.GT, "5")]
            ),
        )
        form = _form(f1, f2)
        errors = validator.validate_rules(form)
        assert any("numeric operator" in e and "f1" in e for e in errors), errors

    def test_numeric_operator_on_number_field_passes(self, validator: FormValidator) -> None:
        f1 = _field("f1", field_type=FieldType.NUMBER)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(
                conditions=[_cond("f1", ConditionOperator.GT, "5")]
            ),
        )
        form = _form(f1, f2)
        errors = validator.validate_rules(form)
        assert errors == [], errors

    def test_arithmetic_op_on_text_operand_errors(self, validator: FormValidator) -> None:
        f1 = _field("f1", field_type=FieldType.TEXT)
        f2 = _field("f2", field_type=FieldType.NUMBER)
        f3 = _field(
            "f3",
            depends_on=DependencyRule(
                conditions=[_cond("f2")],
                operations=[DependencyOperation(op="add", operands=["f1", "f2"], target="f3")],
            ),
        )
        form = _form(f1, f2, f3)
        errors = validator.validate_rules(form)
        assert any("arithmetic" in e and "f1" in e for e in errors), errors

    def test_eq_operator_on_text_field_passes(self, validator: FormValidator) -> None:
        """Non-numeric operators (eq/neq/in) on text fields are fine."""
        f1 = _field("f1", field_type=FieldType.TEXT)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(
                conditions=[_cond("f1", ConditionOperator.EQ, "hello")]
            ),
        )
        form = _form(f1, f2)
        errors = validator.validate_rules(form)
        assert errors == [], errors


# ---------------------------------------------------------------------------
# TASK-1526 — extended cycle detection
# ---------------------------------------------------------------------------


class TestExtendedCycleDetection:
    def test_classic_depends_on_cycle(self, validator: FormValidator) -> None:
        """Pre-dependency cycle (A depends on B, B depends on A) is detected."""
        f1 = _field(
            "f1",
            depends_on=DependencyRule(conditions=[_cond("f2")]),
        )
        f2 = _field(
            "f2",
            depends_on=DependencyRule(conditions=[_cond("f1")]),
        )
        form = _form(f1, f2)
        cycles = validator._detect_circular_dependencies(form)
        assert len(cycles) > 0
        assert any("f1" in c and "f2" in c for c in cycles)

    def test_cycle_via_post_depends(self, validator: FormValidator) -> None:
        """A cycle introduced via post_depends (f1 -> f2 -> f1) is detected."""
        f1 = _field(
            "f1",
            post_depends=[PostDependency(target="f2", effect="show")],
        )
        f2 = _field(
            "f2",
            post_depends=[PostDependency(target="f1", effect="show")],
        )
        form = _form(f1, f2)
        cycles = validator._detect_circular_dependencies(form)
        # A mutual post_depends creates a cycle in the extended graph
        assert len(cycles) > 0

    def test_no_cycle_clean_form(self, validator: FormValidator) -> None:
        """A clean form with no circular dependencies returns empty list."""
        f1 = _field("f1")
        f2 = _field("f2", depends_on=DependencyRule(conditions=[_cond("f1")]))
        f3 = _field("f3", post_depends=[PostDependency(target="f4", effect="cascade_clear")])
        f4 = _field("f4")
        form = _form(f1, f2, f3, f4)
        cycles = validator._detect_circular_dependencies(form)
        assert cycles == []

    def test_legacy_form_unchanged(self, validator: FormValidator) -> None:
        """An existing form using only depends_on (no post_depends) validates as before."""
        f1 = _field("f1")
        f2 = _field("f2", depends_on=DependencyRule(conditions=[_cond("f1")]))
        form = _form(f1, f2)
        cycles = validator._detect_circular_dependencies(form)
        assert cycles == []
        rule_errors = validator.validate_rules(form)
        assert rule_errors == []


# ---------------------------------------------------------------------------
# Integration: clean form passes full validate()
# ---------------------------------------------------------------------------


class TestCleanFormPassesValidate:
    @pytest.mark.asyncio
    async def test_clean_form_with_pre_post_rules_validates(
        self, validator: FormValidator
    ) -> None:
        """A clean form with valid pre+post rules validates with no errors."""
        f1 = _field("f1", field_type=FieldType.TEXT)
        f2 = _field(
            "f2",
            depends_on=DependencyRule(conditions=[_cond("f1")], logic="xor"),
        )
        f3 = _field(
            "f3",
            post_depends=[PostDependency(target="f4", effect="cascade_clear")],
        )
        f4 = _field("f4")
        form = _form(f1, f2, f3, f4)
        result = await validator.validate(form, {"f1": "hello", "f2": "world"})
        assert "__circular__" not in result.errors
        assert "__rules__" not in result.errors

    @pytest.mark.asyncio
    async def test_form_with_invalid_rule_fails_validate(
        self, validator: FormValidator
    ) -> None:
        """A form with an ordering violation surfaces __rules__ error key."""
        f1 = _field("f1")
        # f1 depends_on f2 which is declared LATER — ordering violation
        f2 = _field("f2")
        f1_bad = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            depends_on=DependencyRule(conditions=[_cond("f2")]),
        )
        form = FormSchema(
            form_id="bad",
            title="Bad",
            sections=[FormSection(section_id="s1", fields=[f1_bad, f2])],
        )
        result = await validator.validate(form, {})
        assert "__rules__" in result.errors


# ---------------------------------------------------------------------------
# Messages of root rules (pinned before the FEAT-1083 extractions)
# ---------------------------------------------------------------------------


def _uid(number: int) -> uuid.UUID:
    return uuid.UUID(int=number)


def _every_broken_rule() -> FormSchema:
    """One form that triggers every message of ``check_schema``; references are uids, so nothing is resolved."""

    def ref(number: int, operator: str = "eq") -> FieldCondition:
        return FieldCondition(field_uid=_uid(number), operator=operator, value="1")

    def add(operand: int, target: int) -> DependencyOperation:
        return DependencyOperation(op="add", operands=[str(_uid(operand))], target=str(_uid(target)))

    fields = [
        _field(
            "a",
            depends_on=DependencyRule(conditions=[ref(99), ref(2, "gt")], operations=[add(98, 97), add(2, 2)]),
        ),
        _field(
            "b",
            post_depends=[
                PostDependency(target=str(_uid(96)), effect="show", conditions=[ref(95), ref(1, "lt")]),
                PostDependency(target=str(_uid(1)), effect="set", operation=add(94, 93)),
            ],
        ),
    ]
    for number, field in enumerate(fields, start=1):
        field.field_uid = _uid(number)
    return FormSchema(form_id="broken", title="Broken", sections=[FormSection(section_id="s", fields=fields)])


def test_check_schema_messages_unchanged() -> None:
    unknown = {n: repr(str(_uid(n))) for n in range(93, 100)}

    assert FormValidator().check_schema(_every_broken_rule()) == [
        "Circular dependency detected: a -> b -> a",
        f"Field 'a': depends_on condition references unknown field {unknown[99]}",
        "Field 'a': depends_on condition references field 'b' which is declared at the same position or later"
        " (pre-dependency must reference earlier fields)",
        "Field 'a': depends_on uses numeric operator 'gt' on non-numeric field 'b' (type='text')",
        f"Field 'a': operation 'add' references unknown operand field {unknown[98]}",
        f"Field 'a': operation 'add' targets unknown field {unknown[97]}",
        "Field 'a': arithmetic operation 'add' references non-numeric operand field 'b' (type='text')",
        f"Field 'b': post_depends targets unknown field {unknown[96]}",
        f"Field 'b': post_depends condition references unknown field {unknown[95]}",
        "Field 'b': post_depends condition uses numeric operator 'lt' on non-numeric field 'a' (type='text')",
        "Field 'b': post_depends targets field 'a' which is declared at the same position or earlier"
        " (post-dependency must target a later field)",
        f"Field 'b': operation 'add' references unknown operand field {unknown[94]}",
        f"Field 'b': operation 'add' targets unknown field {unknown[93]}",
    ]


# ---------------------------------------------------------------------------
# Loop checks (FEAT-1083)
# ---------------------------------------------------------------------------


def _show_when(field_id: str) -> DependencyRule:
    return DependencyRule(conditions=[FieldCondition(field_id=field_id, operator="eq", value="yes")], effect="show")


def _loop(field_id: str, *children: FormField, driver: str | None = "n", **kwargs) -> FormField:
    template = FormField(field_id=f"{field_id}_row", field_type=FieldType.GROUP, label="Row", children=list(children))
    repeat = RepeatConfig(mode="number", count_field_id=driver) if driver else RepeatConfig()
    return FormField(
        field_id=field_id, field_type=FieldType.ARRAY, label=field_id, item_template=template, repeat=repeat, **kwargs
    )


def _checked(*fields: FormField) -> list[str]:
    form = _form(*fields)
    return FormValidator().check_schema(form)


def test_check_schema_valid_loop() -> None:
    loop = _loop(
        "sales",
        _field("is_new"),
        _field("name", depends_on=_show_when("is_new")),
        _field("note", depends_on=_show_when("store")),
    )
    assert _checked(_field("store"), _field("n", FieldType.INTEGER), loop) == []


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            [_loop("sales", _field("item"), driver="nope")],
            "Field 'sales': repeat count field is unknown",
        ),
        (
            [_field("n"), _loop("sales", _field("item"))],
            "Field 'sales': repeat count field 'n' must be of type integer (got 'text')",
        ),
        (
            [
                _field("n", FieldType.INTEGER),
                _loop("other", _field("m", FieldType.INTEGER)),
                _loop("sales", _field("item"), driver="m"),
            ],
            "Field 'sales': repeat count field 'm' must not be inside a repeated entry",
        ),
        (
            [_loop("sales", _field("item")), _field("n", FieldType.INTEGER)],
            "Field 'sales': repeat count field 'n' must be declared before the Loop",
        ),
    ],
)
def test_check_schema_driver(fields: list[FormField], message: str) -> None:
    form = FormSchema(form_id="t", title="T", sections=[FormSection(section_id="s", fields=fields)])
    if message.endswith("unknown"):
        errors = FormValidator().check_schema(form)  # resolving would already refuse it
    else:
        errors = FormValidator().check_schema(resolve_rule_references(form))
    assert errors == [message]


@pytest.mark.parametrize(
    ("children", "after", "message"),
    [
        (
            [_field("x", depends_on=_show_when("y")), _field("y")],
            [],
            "Field 'x': depends_on condition references field 'y' which is declared at the same position or later",
        ),
        (
            [_field("x", depends_on=_show_when("late"))],
            [_field("late")],
            "Field 'x': depends_on condition references field 'late' which is declared at the same position or later",
        ),
        (
            [
                _field("x", post_depends=[PostDependency(target="y", effect="show")]),
                _field("y", post_depends=[PostDependency(target="x", effect="show")]),
            ],
            [],
            "Circular dependency detected: x -> y -> x",
        ),
        (
            [
                _field(
                    "x",
                    depends_on=DependencyRule(
                        conditions=[], operations=[DependencyOperation(op="copy", operands=["x"], target="y")]
                    ),
                ),
                _field("y"),
            ],
            [],
            "Field 'x': calculations are not supported inside a repeated entry",
        ),
        (
            [
                _field(
                    "x",
                    post_depends=[
                        PostDependency(
                            target="y",
                            effect="set",
                            operation=DependencyOperation(op="copy", operands=["x"], target="y"),
                        )
                    ],
                ),
                _field("y"),
            ],
            [],
            "Field 'x': calculations are not supported inside a repeated entry",
        ),
        (
            [_field("x", post_depends=[PostDependency(target="y", effect="reload_options")]), _field("y")],
            [],
            "Field 'x': calculations are not supported inside a repeated entry",
        ),
    ],
)
def test_check_schema_children_rules(children: list[FormField], after: list[FormField], message: str) -> None:
    errors = _checked(_field("n", FieldType.INTEGER), _loop("sales", *children), *after)
    assert any(error.startswith(message) for error in errors), errors


@pytest.mark.parametrize("grouped", [False, True])
def test_check_schema_rule_across_loops(grouped: bool) -> None:
    rule = _show_when("item")
    if grouped:
        rule = DependencyRule(conditions=[], groups=[LogicGroup(conditions=rule.conditions)])
    errors = _checked(
        _field("n", FieldType.INTEGER),
        _loop("first", _field("item")),
        _loop("second", _field("x", depends_on=rule)),
    )
    assert any("'x': depends_on condition references unknown field" in error for error in errors), errors


def test_check_schema_root_rule_into_a_loop_is_unknown() -> None:
    errors = _checked(
        _field("n", FieldType.INTEGER), _loop("sales", _field("item")), _field("z", depends_on=_show_when("item"))
    )
    assert any("'z': depends_on condition references unknown field" in error for error in errors), errors


def test_check_schema_loop_in_plain_array() -> None:
    template = FormField(
        field_id="outer_row",
        field_type=FieldType.GROUP,
        label="Row",
        children=[_loop("inner", _field("a"), driver=None)],
    )
    outer = FormField(field_id="outer", field_type=FieldType.ARRAY, label="Outer", item_template=template)

    assert _checked(outer) == ["Field 'inner': repeat is not supported inside another repeated entry"]


def test_check_schema_plain_array_children_unchanged() -> None:
    """A rule error blocks every submission, so existing ARRAY fields get no new one."""
    template = FormField(
        field_id="row",
        field_type=FieldType.GROUP,
        label="Row",
        children=[_field("x", depends_on=_show_when("y")), _field("y")],
    )
    plain = FormField(field_id="plain", field_type=FieldType.ARRAY, label="Plain", item_template=template)

    assert _checked(plain) == []


@pytest.mark.parametrize(
    "rules",
    [
        {"depends_on": _show_when("n")},
        {"post_depends": [PostDependency(target="n", effect="hide")]},
    ],
)
def test_check_schema_refuses_a_rule_on_the_repeated_group(rules: dict) -> None:
    loop = _loop("sales", _field("item"))
    loop = loop.model_copy(update={"item_template": loop.item_template.model_copy(update=rules)})

    errors = _checked(_field("n", FieldType.INTEGER), loop)

    assert len([error for error in errors if "rule on the repeated group is not applied" in error]) == 1
