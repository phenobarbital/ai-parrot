"""Tests for FEAT-234 TASK-1530: RuleEvaluator service."""

import pytest

from parrot_formdesigner.core import (
    ConditionOperator,
    DependencyOperation,
    DependencyRule,
    FieldCondition,
    LogicGroup,
    FieldType,
    FormField,
    FormSchema,
    FormSection,
    PostDependency,
    resolve_rule_references,
    walk_fields,
)
from parrot_formdesigner.services import RuleEvaluator, RuleResolution
from parrot_formdesigner.services.rule_evaluator import entry_scope


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _field(field_id: str, field_type: FieldType = FieldType.TEXT, **kwargs) -> FormField:
    return FormField(field_id=field_id, field_type=field_type, label=field_id, **kwargs)


def _form(*fields: FormField) -> FormSchema:
    """Build a FormSchema and resolve its rule references (FEAT-393).

    RuleEvaluator reads conditions/operations via field_uid — every test
    form must go through resolve_rule_references() before evaluation, same
    as any real build boundary (extractors, CreateFormTool, edit APIs).
    """
    form = FormSchema(
        form_id="test",
        title="Test",
        sections=[FormSection(section_id="s1", fields=list(fields))],
    )
    return resolve_rule_references(form)


def _cond(field_id: str, operator: str = "eq", value: str = "yes") -> FieldCondition:
    return FieldCondition(field_id=field_id, operator=operator, value=value)


# ---------------------------------------------------------------------------
# Basic resolution
# ---------------------------------------------------------------------------


class TestBasicResolution:
    @pytest.mark.asyncio
    async def test_resolve_returns_rule_resolution(self) -> None:
        evaluator = RuleEvaluator()
        form = _form(_field("f1"), _field("f2"))
        result = await evaluator.resolve(form, {})
        assert isinstance(result, RuleResolution)

    @pytest.mark.asyncio
    async def test_all_fields_visible_by_default(self) -> None:
        evaluator = RuleEvaluator()
        form = _form(_field("f1"), _field("f2"))
        result = await evaluator.resolve(form, {})
        assert result.visible["f1"] is True
        assert result.visible["f2"] is True

    @pytest.mark.asyncio
    async def test_no_rules_empty_computed_and_cleared(self) -> None:
        evaluator = RuleEvaluator()
        form = _form(_field("f1"), _field("f2"))
        result = await evaluator.resolve(form, {})
        assert result.computed == {}
        assert result.cleared == []


# ---------------------------------------------------------------------------
# Pre-dependency (depends_on) — logic gates
# ---------------------------------------------------------------------------


class TestPreDependencyLogicGates:
    @pytest.mark.asyncio
    async def test_and_logic_show_when_all_true(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1"), _cond("f2")],
                logic="and",
                effect="show",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes", "f2": "yes"})
        assert result.visible["f3"] is True

    @pytest.mark.asyncio
    async def test_and_logic_hides_when_not_all_true(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1"), _cond("f2")],
                logic="and",
                effect="show",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes", "f2": "no"})
        assert result.visible["f3"] is False

    @pytest.mark.asyncio
    async def test_or_logic_show_when_any_true(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1"), _cond("f2")],
                logic="or",
                effect="show",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes", "f2": "no"})
        assert result.visible["f3"] is True

    @pytest.mark.asyncio
    async def test_xor_logic_visible_when_exactly_one_true(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1"), _cond("f2")],
                logic="xor",
                effect="show",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()

        # Exactly one true → visible
        result = await evaluator.resolve(form, {"f1": "yes", "f2": "no"})
        assert result.visible["f3"] is True

        # Both true → NOT visible (xor fails)
        result2 = await evaluator.resolve(form, {"f1": "yes", "f2": "yes"})
        assert result2.visible["f3"] is False

    @pytest.mark.asyncio
    async def test_not_logic_negates_and_group(self) -> None:
        """NOT negates the AND-combination of conditions (spec §8)."""
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1")],
                logic="not",
                effect="show",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()

        # f1 = "yes" → AND-group = True → NOT → False → f3 hidden
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.visible["f3"] is False

        # f1 = "no" → AND-group = False → NOT → True → f3 shown
        result2 = await evaluator.resolve(form, {"f1": "no"})
        assert result2.visible["f3"] is True


# ---------------------------------------------------------------------------
# Pre-dependency — effects
# ---------------------------------------------------------------------------


class TestPreDependencyEffects:
    @pytest.mark.asyncio
    async def test_hide_effect(self) -> None:
        f1 = _field("f1")
        f2 = FormField(
            field_id="f2",
            field_type=FieldType.TEXT,
            label="f2",
            depends_on=DependencyRule(
                conditions=[_cond("f1")],
                logic="and",
                effect="hide",
            ),
        )
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.visible["f2"] is False

    @pytest.mark.asyncio
    async def test_require_effect(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        f3 = FormField(
            field_id="f3",
            field_type=FieldType.TEXT,
            label="f3",
            depends_on=DependencyRule(
                conditions=[_cond("f1")],
                logic="and",
                effect="require",
            ),
        )
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.required["f3"] is True


# ---------------------------------------------------------------------------
# Operations (computed values)
# ---------------------------------------------------------------------------


class TestOperations:
    @pytest.mark.asyncio
    async def test_copy_operation(self) -> None:
        f1 = _field("f1")
        f2 = FormField(
            field_id="f2",
            field_type=FieldType.TEXT,
            label="f2",
            depends_on=DependencyRule(
                conditions=[_cond("f1")],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="copy", operands=["f1"], target="f3")
                ],
            ),
        )
        f3 = _field("f3")
        form = _form(f1, f2, f3)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.computed.get("f3") == "yes"

    @pytest.mark.asyncio
    async def test_add_operation(self) -> None:
        f_price = _field("price", FieldType.NUMBER)
        f_qty = _field("qty", FieldType.INTEGER)
        f_total = FormField(
            field_id="total",
            field_type=FieldType.NUMBER,
            label="total",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="add", operands=["price", "qty"], target="total")
                ],
            ),
        )
        form = _form(f_price, f_qty, f_total)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"price": 10, "qty": 5})
        assert result.computed.get("total") == 15.0

    @pytest.mark.asyncio
    async def test_subtract_operation(self) -> None:
        fa = _field("a", FieldType.NUMBER)
        fb = _field("b", FieldType.NUMBER)
        fc = FormField(
            field_id="c",
            field_type=FieldType.NUMBER,
            label="c",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="subtract", operands=["a", "b"], target="c")
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"a": 20, "b": 8})
        assert result.computed.get("c") == 12.0

    @pytest.mark.asyncio
    async def test_multiply_operation(self) -> None:
        fa = _field("a", FieldType.NUMBER)
        fb = _field("b", FieldType.NUMBER)
        fc = FormField(
            field_id="c",
            field_type=FieldType.NUMBER,
            label="c",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="multiply", operands=["a", "b"], target="c")
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"a": 3, "b": 4})
        assert result.computed.get("c") == 12.0

    @pytest.mark.asyncio
    async def test_divide_operation(self) -> None:
        fa = _field("a", FieldType.NUMBER)
        fb = _field("b", FieldType.NUMBER)
        fc = FormField(
            field_id="c",
            field_type=FieldType.NUMBER,
            label="c",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="divide", operands=["a", "b"], target="c")
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"a": 10, "b": 4})
        assert result.computed.get("c") == 2.5

    @pytest.mark.asyncio
    async def test_divide_by_zero_is_safe(self) -> None:
        fa = _field("a", FieldType.NUMBER)
        fb = _field("b", FieldType.NUMBER)
        fc = FormField(
            field_id="c",
            field_type=FieldType.NUMBER,
            label="c",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="divide", operands=["a", "b"], target="c")
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        # No exception, computed is absent (None skipped)
        result = await evaluator.resolve(form, {"a": 10, "b": 0})
        assert "c" not in result.computed

    @pytest.mark.asyncio
    async def test_percent_operation(self) -> None:
        fa = _field("a", FieldType.NUMBER)
        fb = _field("b", FieldType.NUMBER)
        fc = FormField(
            field_id="c",
            field_type=FieldType.NUMBER,
            label="c",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="percent", operands=["a", "b"], target="c")
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"a": 200, "b": 50})
        assert result.computed.get("c") == 100.0

    @pytest.mark.asyncio
    async def test_concat_operation(self) -> None:
        fa = _field("first")
        fb = _field("last")
        fc = FormField(
            field_id="full",
            field_type=FieldType.TEXT,
            label="full",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(
                        op="concat",
                        operands=["first", "last"],
                        target="full",
                        options={"sep": " "},
                    )
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"first": "Jane", "last": "Doe"})
        assert result.computed.get("full") == "Jane Doe"

    @pytest.mark.asyncio
    async def test_date_diff_operation(self) -> None:
        fa = _field("start", FieldType.DATE)
        fb = _field("end", FieldType.DATE)
        fc = FormField(
            field_id="days",
            field_type=FieldType.INTEGER,
            label="days",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(
                        op="date_diff",
                        operands=["start", "end"],
                        target="days",
                        options={"unit": "days"},
                    )
                ],
            ),
        )
        form = _form(fa, fb, fc)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"start": "2026-01-01", "end": "2026-01-11"})
        assert result.computed.get("days") == 10


# ---------------------------------------------------------------------------
# Post-dependencies
# ---------------------------------------------------------------------------


class TestPostDependencies:
    @pytest.mark.asyncio
    async def test_post_show_effect(self) -> None:
        f1 = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            post_depends=[
                PostDependency(
                    target="f2",
                    effect="show",
                    conditions=[_cond("f1")],
                    logic="and",
                )
            ],
        )
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.visible["f2"] is True

    @pytest.mark.asyncio
    async def test_post_hide_effect(self) -> None:
        f1 = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            post_depends=[
                PostDependency(
                    target="f2",
                    effect="hide",
                    conditions=[_cond("f1")],
                    logic="and",
                )
            ],
        )
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.visible["f2"] is False

    @pytest.mark.asyncio
    async def test_post_require_effect(self) -> None:
        f1 = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            post_depends=[
                PostDependency(
                    target="f2",
                    effect="require",
                    conditions=[_cond("f1")],
                    logic="and",
                )
            ],
        )
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "yes"})
        assert result.required["f2"] is True

    @pytest.mark.asyncio
    async def test_post_cascade_clear(self) -> None:
        f1 = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            post_depends=[
                PostDependency(target="f2", effect="cascade_clear")
            ],
        )
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        # f1 has a non-empty answer → cascade fires
        result = await evaluator.resolve(form, {"f1": "changed"})
        assert "f2" in result.cleared

    @pytest.mark.asyncio
    async def test_post_cascade_clear_no_duplicate(self) -> None:
        """cascade_clear adds the target only once even if two rules fire."""
        f1 = FormField(
            field_id="f1",
            field_type=FieldType.TEXT,
            label="f1",
            post_depends=[
                PostDependency(target="f2", effect="cascade_clear"),
                PostDependency(target="f2", effect="cascade_clear"),
            ],
        )
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"f1": "value"})
        assert result.cleared.count("f2") == 1

    @pytest.mark.asyncio
    async def test_post_calc_effect(self) -> None:
        f_price = _field("price", FieldType.NUMBER)
        f_qty = FormField(
            field_id="qty",
            field_type=FieldType.INTEGER,
            label="qty",
            post_depends=[
                PostDependency(
                    target="total",
                    effect="calc",
                    operation=DependencyOperation(
                        op="multiply",
                        operands=["price", "qty"],
                        target="total",
                    ),
                )
            ],
        )
        f_total = _field("total", FieldType.NUMBER)
        form = _form(f_price, f_qty, f_total)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {"price": 5, "qty": 3})
        assert result.computed.get("total") == 15.0

    @pytest.mark.asyncio
    async def test_post_calc_does_not_fire_when_condition_false(self) -> None:
        """ISSUE-1: calc effect must NOT fire when its conditions evaluate to False."""
        f_trigger = _field("trigger")
        f_qty = FormField(
            field_id="qty",
            field_type=FieldType.INTEGER,
            label="qty",
            post_depends=[
                PostDependency(
                    target="total",
                    effect="calc",
                    conditions=[_cond("trigger", "eq", "yes")],
                    logic="and",
                    operation=DependencyOperation(
                        op="copy",
                        operands=["qty"],
                        target="total",
                    ),
                )
            ],
        )
        f_total = _field("total", FieldType.NUMBER)
        form = _form(f_trigger, f_qty, f_total)
        evaluator = RuleEvaluator()

        # trigger = "no" → condition is False → calc must NOT fire → total absent
        result = await evaluator.resolve(form, {"trigger": "no", "qty": 42})
        assert "total" not in result.computed, (
            "calc must not fire when its condition evaluates to False (ISSUE-1)"
        )

        # trigger = "yes" → condition is True → calc fires → total == 42
        result2 = await evaluator.resolve(form, {"trigger": "yes", "qty": 42})
        assert result2.computed.get("total") == 42

    @pytest.mark.asyncio
    async def test_post_reload_options_sets_sentinel(self) -> None:
        """reload_options sets __reload__ sentinel in computed (open question placeholder)."""
        f1 = FormField(
            field_id="country",
            field_type=FieldType.SELECT,
            label="country",
            post_depends=[
                PostDependency(
                    target="city",
                    effect="reload_options",
                    conditions=[],
                    logic="and",
                )
            ],
        )
        f_city = _field("city", FieldType.SELECT)
        form = _form(f1, f_city)
        evaluator = RuleEvaluator()
        # country has a non-empty answer → reload fires
        result = await evaluator.resolve(form, {"country": "ES"})
        assert result.computed.get("city") == "__reload__"


# ---------------------------------------------------------------------------
# Safe-on-missing behaviour
# ---------------------------------------------------------------------------


class TestSafeOnMissingValues:
    @pytest.mark.asyncio
    async def test_no_crash_on_missing_condition_field(self) -> None:
        """A condition whose field_uid was never resolved (form skipped
        core.resolution.resolve_rule_references()) must not crash the
        evaluator — it degrades to "no answer" (condition false).

        A genuinely dangling field_id reference is instead caught much
        earlier, at resolution time (FEAT-393) — see
        test_resolution.py::test_unknown_reference_errors. Deliberately
        NOT using the _form() helper here (it auto-resolves), so
        condition.field_uid stays None, exercising this exact fallback.
        """
        f1 = _field("f1")
        f2 = FormField(
            field_id="f2",
            field_type=FieldType.TEXT,
            label="f2",
            depends_on=DependencyRule(
                conditions=[_cond("f_ghost")],
                logic="and",
                effect="show",
            ),
        )
        form = FormSchema(
            form_id="test",
            title="Test",
            sections=[FormSection(section_id="s1", fields=[f1, f2])],
        )
        evaluator = RuleEvaluator()
        # No answers at all — should not raise
        result = await evaluator.resolve(form, {})
        assert isinstance(result, RuleResolution)
        assert result.visible["f2"] is False  # condition not met (missing → False)

    @pytest.mark.asyncio
    async def test_operation_with_missing_operand_is_noop(self) -> None:
        """An operand reference that was never resolved to a field_uid is
        treated as missing — the operation still completes using the
        values it CAN find. Deliberately NOT using the _form() helper
        (see test_no_crash_on_missing_condition_field for why)."""
        fa = _field("a", FieldType.NUMBER)
        fb = FormField(
            field_id="b",
            field_type=FieldType.NUMBER,
            label="b",
            depends_on=DependencyRule(
                conditions=[],
                logic="and",
                effect="show",
                operations=[
                    DependencyOperation(op="add", operands=["a", "ghost"], target="result")
                ],
            ),
        )
        form = FormSchema(
            form_id="test",
            title="Test",
            sections=[FormSection(section_id="s1", fields=[fa, fb])],
        )
        evaluator = RuleEvaluator()
        # "ghost" is missing — add should still work with available values
        result = await evaluator.resolve(form, {"a": 10})
        # "ghost" is None, float(None) raises → sum of non-None = [10.0]
        assert result.computed.get("result") == 10.0

    @pytest.mark.asyncio
    async def test_no_crash_on_empty_answers(self) -> None:
        f1 = _field("f1")
        f2 = _field("f2")
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        result = await evaluator.resolve(form, {})
        assert isinstance(result, RuleResolution)

    @pytest.mark.asyncio
    async def test_is_empty_operator_on_missing(self) -> None:
        f1 = _field("f1")
        f2 = FormField(
            field_id="f2",
            field_type=FieldType.TEXT,
            label="f2",
            depends_on=DependencyRule(
                conditions=[
                    FieldCondition(
                        field_id="f1",
                        operator=ConditionOperator.IS_EMPTY,
                        value=None,
                    )
                ],
                logic="and",
                effect="show",
            ),
        )
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        # f1 has no answer → is_empty is True → f2 shows
        result = await evaluator.resolve(form, {})
        assert result.visible["f2"] is True

    @pytest.mark.asyncio
    async def test_gt_operator_on_non_numeric_is_safe(self) -> None:
        f1 = _field("f1")
        f2 = FormField(
            field_id="f2",
            field_type=FieldType.TEXT,
            label="f2",
            depends_on=DependencyRule(
                conditions=[
                    FieldCondition(
                        field_id="f1",
                        operator=ConditionOperator.GT,
                        value=5,
                    )
                ],
                logic="and",
                effect="show",
            ),
        )
        form = _form(f1, f2)
        evaluator = RuleEvaluator()
        # Non-numeric answer → gt returns False, no exception
        result = await evaluator.resolve(form, {"f1": "not-a-number"})
        assert isinstance(result, RuleResolution)
        assert result.visible["f2"] is False


# ---------------------------------------------------------------------------
# Section-level visibility
# ---------------------------------------------------------------------------


def _gated_form(section_rule: DependencyRule, *fields: FormField) -> FormSchema:
    """Driver field in an open section, `fields` in a section behind a rule."""
    form = FormSchema(
        form_id="test",
        title="Test",
        sections=[
            FormSection(section_id="open", fields=[_field("driver")]),
            FormSection(section_id="gated", fields=list(fields),
                        depends_on=section_rule),
        ],
    )
    return resolve_rule_references(form)


class TestSectionVisibility:
    """`FormSection.depends_on` was populated by the designer and the
    networkninja importer but evaluated by nothing on the server."""

    async def test_unfired_section_hides_its_fields(self) -> None:
        form = _gated_form(
            DependencyRule(conditions=[_cond("driver")], logic="and", effect="show"),
            _field("inside", required=True),
        )

        res = await RuleEvaluator().resolve(form, {})

        assert res.visible["inside"] is False

    async def test_unfired_section_also_clears_required(self) -> None:
        """The pairing is the point: FormValidator reads `required`."""
        form = _gated_form(
            DependencyRule(conditions=[_cond("driver")], logic="and", effect="show"),
            _field("inside", required=True),
        )

        res = await RuleEvaluator().resolve(form, {})

        assert res.required["inside"] is False

    async def test_fired_section_leaves_its_fields_alone(self) -> None:
        form = _gated_form(
            DependencyRule(conditions=[_cond("driver")], logic="and", effect="show"),
            _field("inside", required=True),
        )

        res = await RuleEvaluator().resolve(form, {"driver": "yes"})

        assert res.visible["inside"] is True
        assert res.required["inside"] is True

    async def test_section_gate_does_not_unhide_what_a_field_rule_hid(self) -> None:
        """Section gating only ever hides."""
        inside = _field("inside", required=True, depends_on=DependencyRule(
            conditions=[_cond("driver", value="never")], logic="and", effect="show",
        ))
        form = _gated_form(
            DependencyRule(conditions=[_cond("driver")], logic="and", effect="show"),
            inside,
        )

        res = await RuleEvaluator().resolve(form, {"driver": "yes"})

        assert res.visible["inside"] is False

    async def test_hide_effect_on_a_section_is_honoured(self) -> None:
        form = _gated_form(
            DependencyRule(conditions=[_cond("driver")], logic="and", effect="hide"),
            _field("inside", required=True),
        )

        assert (await RuleEvaluator().resolve(form, {"driver": "yes"})).visible["inside"] is False
        assert (await RuleEvaluator().resolve(form, {})).visible["inside"] is True

    async def test_section_without_a_rule_is_untouched(self) -> None:
        form = _form(_field("plain", required=True))

        res = await RuleEvaluator().resolve(form, {})

        assert res.visible["plain"] is True
        assert res.required["plain"] is True


# ---------------------------------------------------------------------------
# Store context: CONTAINS + logic groups
# ---------------------------------------------------------------------------


def _ctx_cond(key: str, value: str, op: str = "contains") -> FieldCondition:
    return FieldCondition(source="visit_context", key=key, operator=op, value=value)


class TestContainsOperator:
    """`IN` asks whether the answer is one of several values; `CONTAINS` asks
    whether a multi-valued source holds one — the shape a store's group
    membership takes."""

    async def test_list_source_holding_the_value(self) -> None:
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Ring of Fire")], effect="show")))

        res = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Best Buy", "Ring of Fire"]})

        assert res.visible["f"] is True

    async def test_list_source_without_the_value(self) -> None:
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Ring of Fire")], effect="show")))

        res = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Best Buy"]})

        assert res.visible["f"] is False

    async def test_scalar_source_counts_as_a_one_element_collection(self) -> None:
        """A store in exactly one group still matches."""
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Ring of Fire")], effect="show")))

        res = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": "Ring of Fire"})

        assert res.visible["f"] is True

    async def test_a_string_source_is_not_walked_character_by_character(self) -> None:
        """The trap in using `in` directly: "Ring of Fire" contains "Fire"."""
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Fire")], effect="show")))

        res = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": "Ring of Fire"})

        assert res.visible["f"] is False

    async def test_missing_context_does_not_reveal(self) -> None:
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Ring of Fire")], effect="show")))

        res = await RuleEvaluator().resolve(form, {})

        assert res.visible["f"] is False

    async def test_not_contains_is_the_negation(self) -> None:
        form = _form(_field("f", depends_on=DependencyRule(
            conditions=[_ctx_cond("store_groups", "Ring of Fire", "not_contains")],
            effect="show")))

        yes = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Best Buy"]})
        no = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Ring of Fire"]})

        assert yes.visible["f"] is True
        assert no.visible["f"] is False


class TestLogicGroups:
    """Groups are alternatives: AND inside, OR between. A flat list under a
    single gate cannot express "in one of these stores AND one of these visit
    types" — `and` demands all of them, `or` settles for one."""

    def _gated(self) -> FormSchema:
        rule = DependencyRule(conditions=[], effect="show", groups=[
            LogicGroup(conditions=[
                _ctx_cond("store_groups", "Ring of Fire"),
                _cond("visit_type", "in", ["Brand Ambassador", "Assisted Sales"]),
            ]),
        ])
        return _form(_field("visit_type"), _field("photo", depends_on=rule))

    async def test_both_halves_satisfied(self) -> None:
        res = await RuleEvaluator().resolve(
            self._gated(), {"visit_type": "Brand Ambassador"},
            visit_context={"store_groups": ["Ring of Fire"]})

        assert res.visible["photo"] is True

    async def test_right_store_wrong_visit_type(self) -> None:
        res = await RuleEvaluator().resolve(
            self._gated(), {"visit_type": "Time Off"},
            visit_context={"store_groups": ["Ring of Fire"]})

        assert res.visible["photo"] is False

    async def test_right_visit_type_wrong_store(self) -> None:
        res = await RuleEvaluator().resolve(
            self._gated(), {"visit_type": "Brand Ambassador"},
            visit_context={"store_groups": ["Best Buy"]})

        assert res.visible["photo"] is False

    async def test_a_second_group_is_an_alternative(self) -> None:
        rule = DependencyRule(conditions=[], effect="show", groups=[
            LogicGroup(conditions=[_ctx_cond("store_groups", "Ring of Fire")]),
            LogicGroup(conditions=[_ctx_cond("store_groups", "Epson Test Store")]),
        ])
        form = _form(_field("f", depends_on=rule))

        a = await RuleEvaluator().resolve(form, {}, visit_context={"store_groups": ["Ring of Fire"]})
        b = await RuleEvaluator().resolve(form, {}, visit_context={"store_groups": ["Epson Test Store"]})
        c = await RuleEvaluator().resolve(form, {}, visit_context={"store_groups": ["Costco"]})

        assert a.visible["f"] is True
        assert b.visible["f"] is True
        assert c.visible["f"] is False

    async def test_groups_replace_the_flat_list(self) -> None:
        """A rule carrying groups must ignore `conditions`/`logic` entirely."""
        rule = DependencyRule(
            conditions=[_cond("driver", value="never")], logic="and", effect="show",
            groups=[LogicGroup(conditions=[_ctx_cond("store_groups", "Ring of Fire")])])
        form = _form(_field("driver"), _field("f", depends_on=rule))

        res = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Ring of Fire"]})

        assert res.visible["f"] is True

    async def test_an_empty_group_list_falls_back_to_the_flat_pair(self) -> None:
        rule = DependencyRule(conditions=[_cond("driver")], logic="and",
                              effect="show", groups=[])
        form = _form(_field("driver"), _field("f", depends_on=rule))

        assert (await RuleEvaluator().resolve(form, {"driver": "yes"})).visible["f"] is True
        assert (await RuleEvaluator().resolve(form, {})).visible["f"] is False

    async def test_section_rules_honour_groups_too(self) -> None:
        rule = DependencyRule(conditions=[], effect="show", groups=[
            LogicGroup(conditions=[_ctx_cond("store_groups", "Ring of Fire")])])
        form = resolve_rule_references(FormSchema(
            form_id="t", title="T",
            sections=[FormSection(section_id="gated", fields=[_field("inside")],
                                  depends_on=rule)]))

        shown = await RuleEvaluator().resolve(
            form, {}, visit_context={"store_groups": ["Ring of Fire"]})
        hidden = await RuleEvaluator().resolve(form, {})

        assert shown.visible["inside"] is True
        assert hidden.visible["inside"] is False


# ---------------------------------------------------------------------------
# Rules inside one entry of an ARRAY (FEAT-1083)
# ---------------------------------------------------------------------------


def _show_when(field_id: str) -> DependencyRule:
    return DependencyRule(conditions=[_cond(field_id)], effect="show")


def _entry_form(*children: FormField) -> FormSchema:
    """A root ``store`` question and a Loop with ``children`` as the questions of each entry."""
    template = _field("row", FieldType.GROUP, children=list(children))
    return _form(_field("store"), _field("rows", FieldType.ARRAY, item_template=template))


def _template_fields(form: FormSchema) -> list[FormField]:
    """Every question of the entry, nested GROUP containers and their children included."""
    return list(walk_fields(form.sections[0].fields[1].item_template.children))


class TestEntryRules:
    def test_entry_scope_isolation(self) -> None:
        form = _entry_form(_field("item"), _field("value"))
        answers = {"store": "s1", "item": "stray"}

        scope = entry_scope(_template_fields(form), answers, {"value": 2, "store": "shadow"})

        assert scope == {"store": "s1", "value": 2}
        assert answers == {"store": "s1", "item": "stray"}

    @pytest.mark.asyncio
    async def test_resolve_entry_per_row(self) -> None:
        form = _entry_form(
            _field("is_new"),
            _field("name", required=True, depends_on=_show_when("is_new")),
            _field("note", depends_on=_show_when("store")),
        )
        fields = _template_fields(form)
        evaluator = RuleEvaluator()

        results = [
            await evaluator.resolve_entry(form, fields, entry_scope(fields, {"store": "yes"}, entry))
            for entry in ({"is_new": "yes"}, {"is_new": "no"})
        ]

        assert [r.visible["name"] for r in results] == [True, False]
        assert [r.visible["note"] for r in results] == [True, True]
        assert set(results[0].visible) == set(results[0].required) == {"is_new", "name", "note"}

    @pytest.mark.asyncio
    async def test_resolve_entry_hidden_group(self) -> None:
        inner = _field("inner", required=True)
        deeper = _field("deeper", FieldType.GROUP, children=[_field("deep", required=True)])
        nested = _field("nested", FieldType.GROUP, children=[inner, deeper], depends_on=_show_when("flag"))
        form = _entry_form(_field("flag"), nested)
        fields = _template_fields(form)

        result = await RuleEvaluator().resolve_entry(form, fields, {"flag": "no"})

        for field_id in ("nested", "inner", "deeper", "deep"):
            assert result.visible[field_id] is False
            assert result.required[field_id] is False

    @pytest.mark.asyncio
    async def test_resolve_entry_discards_outside_effects(self) -> None:
        pusher = _field("flag", post_depends=[PostDependency(target="total", effect="require")])
        template = _field("row", FieldType.GROUP, children=[pusher])
        form = _form(_field("rows", FieldType.ARRAY, item_template=template), _field("total"))
        fields = [pusher]

        result = await RuleEvaluator().resolve_entry(form, fields, {"flag": "yes"})

        assert set(result.visible) == set(result.required) == {"flag"}
        assert result.computed == {}
        assert result.cleared == []
