"""FEAT-910 focused regression tests."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.models import SkillDefinition
from parrot.skills.resolver import SkillTurnResolver, detect_trigger
from parrot.skills.routing import RoutedSkill
from parrot.skills.tenancy import (
    current_active_skill,
    enter_active_skill_scope,
    exit_active_skill_scope,
    set_active_skill,
)


@pytest.fixture(autouse=True)
def isolated_active_skill() -> Iterator[None]:
    """Reset each test's active state and restore its caller's scope."""
    token = enter_active_skill_scope()
    set_active_skill(None)
    try:
        yield
    finally:
        exit_active_skill_scope(token)


def _skill(tmp_path: Path, name: str) -> SkillDefinition:
    """Build a minimal file-backed skill definition."""
    return SkillDefinition(
        name=name,
        description=f"{name} description",
        triggers=[f"/{name}"],
        template_body=f"{name} body",
        token_count=2,
        file_path=tmp_path / f"{name}.md",
    )


class RecordingRouter:
    """Return deterministic routed skills and record resolver arguments."""

    def __init__(self, result: list[RoutedSkill]) -> None:
        """Store the result returned by every route call."""
        self.result = result
        self.calls: list[tuple[str, set[str]]] = []

    async def route(self, question: str, *, exclude: Any = ()) -> list[RoutedSkill]:
        """Record one route call and return the configured result."""
        self.calls.append((question, set(exclude)))
        return self.result


def test_detect_trigger_matches_middleware(tmp_path: Path) -> None:
    """Preserve hits, whitespace, reserved listings and unknown input."""
    registry = SkillFileRegistry(tmp_path)
    resumen = _skill(tmp_path, "resumen")
    registry.add(resumen)
    listing = "Available skills:\n- /resumen: resumen description"

    cases = (
        ("", None, ""),
        ("  /resumen texto", None, "  /resumen texto"),
        ("texto /resumen", None, "texto /resumen"),
        ("/unknown texto", None, "/unknown texto"),
        ("/resumen", "resumen", ""),
        ("/resumen   texto restante", "resumen", "texto restante"),
        ("/skills", None, listing),
        ("/help ignored", None, listing),
    )
    for query, expected_name, expected_question in cases:
        match = detect_trigger(query, registry)
        assert (match.skill.name if match.skill is not None else None) == expected_name
        assert match.question == expected_question

    empty_registry = SkillFileRegistry(tmp_path / "empty")
    assert detect_trigger("/skills", empty_registry).question == "No skills available."
    assert detect_trigger("/resumen texto", None).question == "/resumen texto"


@pytest.mark.asyncio
async def test_resolver_sets_active_skill_and_strips(tmp_path: Path) -> None:
    """Set one active skill, strip it, and exclude it from routing."""
    registry = SkillFileRegistry(tmp_path)
    resumen = _skill(tmp_path, "resumen")
    registry.add(resumen)
    routed_skill = RoutedSkill(
        name="factura",
        source="file",
        similarity=0.9,
        token_count=2,
        content="factura body",
    )
    router = RecordingRouter([routed_skill])
    resolver = SkillTurnResolver(view_provider=lambda: registry, router=router)

    turn = await resolver.resolve("/resumen   informe Q4")

    assert turn.question == "informe Q4"
    assert turn.triggered == "resumen"
    assert current_active_skill() is resumen
    assert router.calls == [("informe Q4", {"resumen"})]
    assert turn.routed == [routed_skill]
    assert turn.routed_context == "<relevant_skills>\n\n### factura\n\nfactura body\n\n</relevant_skills>"

    set_active_skill(None)
    listing_turn = await resolver.resolve("/help")
    assert listing_turn.question.startswith("Available skills:\n")
    assert listing_turn.direct_response == listing_turn.question
    assert listing_turn.routed == []
    assert listing_turn.routed_context == ""
    assert router.calls == [("informe Q4", {"resumen"})]

    skills_turn = await resolver.resolve("/skills")
    assert skills_turn.direct_response == "Available skills:\n- /resumen: resumen description"
    assert skills_turn.triggered is None

    normal_turn = await resolver.resolve("/resumen   informe Q4")
    assert normal_turn.direct_response is None


@pytest.mark.asyncio
async def test_resolver_respects_preset_active_skill(tmp_path: Path) -> None:
    """Keep integration state, skip re-detection, and handle a missing view."""
    preset = _skill(tmp_path, "resumen")
    set_active_skill(preset)
    router = RecordingRouter([])

    def forbidden_view() -> Any:
        raise AssertionError("preset active skill must bypass trigger detection")

    resolver = SkillTurnResolver(view_provider=forbidden_view, router=router)
    turn = await resolver.resolve("/factura x")

    assert turn.question == "/factura x"
    assert turn.triggered == "resumen"
    assert current_active_skill() is preset
    assert router.calls == [("/factura x", {"resumen"})]

    set_active_skill(None)
    missing_view_turn = await SkillTurnResolver(view_provider=lambda: None).resolve("/resumen untouched")
    assert missing_view_turn.question == "/resumen untouched"
    assert missing_view_turn.triggered is None
    assert missing_view_turn.routed == []
    assert missing_view_turn.routed_context == ""
