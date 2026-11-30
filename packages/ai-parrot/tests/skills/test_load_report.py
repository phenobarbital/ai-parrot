"""FEAT-910 focused regression tests."""

import logging
from pathlib import Path

import pytest

from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.loader import SkillsDirectoryLoader
from parrot.skills.parsers import discover_skills_in_dir


def _write_skill(path: Path, name: str, triggers: str | None, body: str) -> None:
    """Write one minimal skill file for discovery tests."""
    trigger_block = "" if triggers is None else f"triggers:\n  - {triggers}\n"
    path.write_text(
        "---\n"
        f"name: {name}\n"
        "description: Test skill\n"
        f"{trigger_block}"
        "---\n\n"
        f"{body}\n"
    )


def test_discover_collects_rejects(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Collect one structured record and warning for each skipped entry."""
    _write_skill(tmp_path / "valid.md", "valid", "/valid", "valid body")
    _write_skill(tmp_path / "oversized.md", "oversized", "/oversized", "OVER_LIMIT")
    _write_skill(tmp_path / "malformed.md", "malformed", None, "missing trigger")
    composite = tmp_path / "composite"
    composite.mkdir()
    _write_skill(composite / "SKILL.md", "composite", "/composite", "composite body")
    monkeypatch.setattr(
        "parrot.skills.parsers._count_tokens",
        lambda body: 3 if body == "OVER_LIMIT" else 1,
    )
    caplog.set_level(logging.WARNING, logger="parrot.skills.parsers")

    rejects = []
    skills = discover_skills_in_dir(tmp_path, max_tokens=2, rejects=rejects)

    assert [skill.name for skill in skills] == ["composite", "valid"]
    assert [(reject.name, reject.reason) for reject in rejects] == [
        (None, "invalid"),
        ("oversized", "token_limit"),
    ]
    token_reject = rejects[1]
    assert token_reject.token_count == 3
    assert token_reject.max_tokens == 2
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "parrot.skills.parsers" and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 2
    assert "malformed.md: invalid (Skill file missing 'triggers' field" in warnings[0]
    assert warnings[1] == (
        "Skill rejected: oversized: token_limit "
        "(Skill body exceeds 2 token limit (3 tokens))"
    )


@pytest.mark.asyncio
async def test_registry_and_loader_expose_rejects(tmp_path: Path) -> None:
    """Expose refreshed registry rejects and transfer explicit-loader rejects."""
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    learned_dir = skills_dir / "learned"
    learned_dir.mkdir()
    _write_skill(skills_dir / "first.md", "first", "/shared", "first")
    _write_skill(skills_dir / "second.md", "second", "/shared", "second")
    _write_skill(skills_dir / "alpha.md", "alpha", "/alpha", "authored")
    _write_skill(learned_dir / "alpha.md", "alpha", "/learned-alpha", "learned")
    registry = SkillFileRegistry(skills_dir, max_tokens=5)

    await registry.load()

    assert registry.max_tokens == 5
    assert registry.get("/shared").name == "first"
    assert registry.get_by_name("second") is not None
    assert [(reject.name, reject.reason) for reject in registry.rejects] == [
        ("alpha", "invalid"),
        ("alpha", "invalid"),
        ("second", "invalid"),
    ]
    copied_rejects = registry.rejects
    copied_rejects.clear()
    assert len(registry.rejects) == 3

    await registry.load()

    assert len(registry.rejects) == 3
    assert [skill.name for skill in registry.list_skills()] == ["first", "second"]

    external_dir = tmp_path / "external"
    external_dir.mkdir()
    _write_skill(external_dir / "external.md", "external", "/external", "external")
    _write_skill(external_dir / "over.md", "over", "/over", "over limit")
    loader = SkillsDirectoryLoader([external_dir], max_tokens=1)

    assert await loader.load_into(registry) == 1
    assert registry.get("/external") is not None
    assert registry.rejects[-1].name == "over"
    assert registry.rejects[-1].reason == "token_limit"
    assert registry.rejects[-1].max_tokens == 1
