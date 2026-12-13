"""SkillRegistryMixin must not load a skills directory twice.

When ``skill_paths`` names the same directory the ``AGENTS_DIR/{agent_id}/skills``
convention already loaded, every skill in it used to be rejected as a duplicate
name ("Skill rejected: <name>: invalid (Duplicate skill name ...)").
"""

import logging
from pathlib import Path
from typing import Any, List

import pytest

from parrot.skills.mixin import SkillRegistryMixin


def _skill(path: Path, name: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nname: {name}\ndescription: {name} desc\ntriggers:\n  - /{name}\n---\n\nBody of {name}\n")


def make_host(agents_dir: Path, skill_paths: List[Any]) -> SkillRegistryMixin:
    class Host(SkillRegistryMixin):
        name = "finance"
        enable_skill_registry = False

    host = Host()
    host.skill_paths = skill_paths
    host._agents_dir = agents_dir
    return host


def _duplicate_warnings(caplog: pytest.LogCaptureFixture) -> List[str]:
    return [r.getMessage() for r in caplog.records if "Duplicate skill name" in r.getMessage()]


@pytest.mark.asyncio
async def test_skill_path_equal_to_convention_dir_is_not_reloaded(tmp_path, caplog):
    skills_dir = tmp_path / "finance" / "skills"
    _skill(skills_dir / "pnl_summary" / "SKILL.md", "pnl_summary")
    host = make_host(tmp_path, [skills_dir])

    with caplog.at_level(logging.WARNING):
        await host._configure_skill_file_registry()

    assert _duplicate_warnings(caplog) == []
    assert host._skill_file_registry.rejects == []
    assert [s.name for s in host._skill_file_registry.list_skills()] == ["pnl_summary"]


@pytest.mark.asyncio
async def test_equivalent_spellings_of_convention_dir_are_skipped(tmp_path, caplog):
    skills_dir = tmp_path / "finance" / "skills"
    _skill(skills_dir / "pnl_summary.md", "pnl_summary")
    host = make_host(tmp_path, [str(skills_dir), tmp_path / "finance" / "other" / ".." / "skills"])

    with caplog.at_level(logging.WARNING):
        await host._configure_skill_file_registry()

    assert _duplicate_warnings(caplog) == []
    assert host._skill_file_registry.rejects == []


@pytest.mark.asyncio
async def test_repeated_extra_path_loads_once_and_distinct_paths_still_load(tmp_path, caplog):
    _skill(tmp_path / "finance" / "skills" / "local.md", "local")
    extra = tmp_path / "shared_skills"
    _skill(extra / "shared.md", "shared")
    host = make_host(tmp_path, [extra, extra])

    with caplog.at_level(logging.WARNING):
        await host._configure_skill_file_registry()

    assert _duplicate_warnings(caplog) == []
    assert sorted(s.name for s in host._skill_file_registry.list_skills()) == ["local", "shared"]


@pytest.mark.asyncio
async def test_skill_paths_without_agents_dir_still_load(tmp_path, monkeypatch):
    extra = tmp_path / "shared_skills"
    _skill(extra / "shared.md", "shared")
    host = make_host(tmp_path, [extra])
    monkeypatch.setattr(type(host), "_resolve_agents_dir", lambda self: None)

    await host._configure_skill_file_registry()

    assert [s.name for s in host._skill_file_registry.list_skills()] == ["shared"]
