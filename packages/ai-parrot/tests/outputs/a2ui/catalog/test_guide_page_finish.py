"""FEAT-980 TASK-6186: the guide teaches ``logo``, ``pageSize`` and ``showCount`` within GUIDE_MAX_CHARS."""

from __future__ import annotations

from parrot.outputs.a2ui.catalog.parrot.guide import GUIDE_MAX_CHARS, build_guide


def test_guide_names_new_props(enable_all_features):
    guide = build_guide()
    for phrase in ("`logo` 'tenant'", "`pageSize`", "`showCount`", "never with `truncated`"):
        assert phrase in guide, phrase


def test_guide_within_budget_all_phases(enable_all_features):
    assert len(build_guide()) <= GUIDE_MAX_CHARS
    assert len(build_guide(frozenset())) <= GUIDE_MAX_CHARS


def test_budget_constant_not_raised():
    assert GUIDE_MAX_CHARS == 10_500
