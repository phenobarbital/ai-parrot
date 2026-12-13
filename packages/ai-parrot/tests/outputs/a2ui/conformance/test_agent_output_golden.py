"""FEAT-950 TASK-5976: agent-output golden fixtures (valid + invalid) against the real validator.

The fixture set is read from ``fixtures/agent_output/`` and its ``expected.json``; nothing here counts files.
Valid fixtures whose ``requires`` are inside the enabled features must validate strictly (``props_mode='raise'``,
LLM origin) and, once lowered, satisfy the vendored ``agent_to_renderer.json``. Every invalid fixture must fail
with exactly its expected hard code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from parrot.outputs.a2ui.catalog import ProducerOrigin, validate_envelope, validate_message
from parrot.outputs.a2ui.catalog.base import CatalogValidationError
from parrot.outputs.a2ui.catalog.parrot import _interactions
from parrot.outputs.a2ui.catalog.parrot.guide_examples import EXAMPLES
from parrot.outputs.a2ui.models import A2UIAgentMessage

from .test_all_emitters import _lower_to_basic_components

ROOT = Path(__file__).resolve().parent.parent / "fixtures" / "agent_output"
EXPECTED: dict[str, Any] = json.loads((ROOT / "expected.json").read_text(encoding="utf-8"))
VALID: list[str] = sorted(EXPECTED["valid"])
INVALID: list[str] = sorted(EXPECTED["invalid"])
#: Phase-1 fixtures: ``requires`` inside what the first phase opens (derived, not counted).
VALID_PHASE1: list[str] = [n for n in VALID if set(EXPECTED["valid"][n]["requires"]) <= {"cross-filter"}]
#: Invalid fixtures whose defect only exists with a later phase open.
NEEDS_ALL_FLAGS = {"overlay_depth_5"}


def _load(kind: str, name: str) -> A2UIAgentMessage:
    document = json.loads((ROOT / kind / f"{name}.json").read_text(encoding="utf-8"))
    return A2UIAgentMessage.model_validate(document)


def _issue_codes(message: A2UIAgentMessage) -> list[str]:
    try:
        validate_envelope(message.create_surface, origin=ProducerOrigin.LLM, props_mode="raise")
    except CatalogValidationError as exc:
        return [issue["code"] for issue in exc.issues if issue.get("severity", "hard") == "hard"]
    return []


def _assert_valid_and_conformant(name: str) -> None:
    message = _load("valid", name)
    validate_envelope(message.create_surface, origin=ProducerOrigin.LLM, props_mode="raise")
    lowered = message.create_surface.model_copy(
        update={"components": _lower_to_basic_components(message.create_surface)}
    )
    validate_message(A2UIAgentMessage(version="v1.0", create_surface=lowered))


def test_directory_and_expected_agree():
    on_disk_valid = sorted(p.stem for p in (ROOT / "valid").glob("*.json"))
    on_disk_invalid = sorted(p.stem for p in (ROOT / "invalid").glob("*.json"))
    assert on_disk_valid == VALID
    assert on_disk_invalid == INVALID
    for name in INVALID:
        assert EXPECTED["invalid"][name]["codes"], name
    for name in VALID:
        assert set(EXPECTED["valid"][name]) == {"requires", "degrades"}


def test_phase1_set_is_never_empty_and_includes_the_hand_written_page():
    assert "system_a_page" in VALID_PHASE1 and "cross_filter" in VALID_PHASE1


def test_fixtures_equal_the_prompt_examples():
    """The prompt examples are the goldens: a rendered fixture must equal its ``EXAMPLES`` document."""
    for name in VALID:
        if name in EXAMPLES:
            assert json.loads((ROOT / "valid" / f"{name}.json").read_text(encoding="utf-8")) == EXAMPLES[name]["surface"]
            assert set(EXPECTED["valid"][name]["requires"]) == set(EXAMPLES[name]["requires"])


@pytest.mark.parametrize("name", VALID_PHASE1)
def test_valid_fixtures(phase1, name):
    _assert_valid_and_conformant(name)


@pytest.mark.parametrize("name", VALID)
def test_valid_fixtures_with_every_flag(enable_all_features, name):
    _assert_valid_and_conformant(name)


@pytest.mark.parametrize("name", [n for n in INVALID if n not in NEEDS_ALL_FLAGS])
def test_invalid_fixtures(phase1, name):
    assert _issue_codes(_load("invalid", name)) == EXPECTED["invalid"][name]["codes"]


@pytest.mark.parametrize("name", sorted(NEEDS_ALL_FLAGS))
def test_invalid_fixtures_needing_every_flag(enable_all_features, name):
    assert name in INVALID
    assert _issue_codes(_load("invalid", name)) == EXPECTED["invalid"][name]["codes"]


def test_the_gate_is_closed_by_default_so_phase1_fixtures_use_the_fixture():
    assert _interactions.ENABLED_FEATURES == frozenset({"cross-filter", "filterbar-v2"})
