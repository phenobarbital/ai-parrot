"""FEAT-910 focused regression tests."""

import logging
from pathlib import Path

import pytest

from parrot.skills.file_registry import SkillFileRegistry
from parrot.skills.loader import SkillsDirectoryLoader
from parrot.skills.mixin import SkillRegistryMixin
from parrot.skills.parsers import discover_skills_in_dir
from parrot.skills.tenancy import SkillView


class _ReportHost(SkillRegistryMixin):
    """Small mixin host backed by real file registries."""

    name = "report-host"
    tenant_based = True
    skill_max_tokens = 2


@pytest.mark.asyncio
async def test_mixin_report_uses_current_view_and_live_rejects(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reports select tenant overlays and retain learned parse rejections."""
    global_dir = tmp_path / "global"
    tenant_dir = tmp_path / "tenant"
    global_dir.mkdir()
    tenant_dir.mkdir()
    _write_skill(global_dir / "global.md", "global", "/global", "global body")
    _write_skill(tenant_dir / "tenant.md", "tenant", "/tenant", "tenant body")
    global_registry = SkillFileRegistry(global_dir, max_tokens=2)
    tenant_registry = SkillFileRegistry(tenant_dir, max_tokens=2)
    await global_registry.load()
    await tenant_registry.load()

    host = _ReportHost()
    host._skill_file_registry = global_registry
    host._global_view = SkillView(global_registry)
    host._tenant_registries["acme"] = tenant_registry
    host._tenant_views["acme"] = SkillView(global_registry, tenant_registry, tenant="acme")
    host._known_tenants.add("acme")

    assert host.skill_load_report().loaded == ["global"]
    assert host.skill_load_report("acme").loaded == ["tenant", "global"]
    assert host.skill_load_report("unknown").loaded == ["global"]
    assert host.skill_load_report("acme").max_tokens == 2

    monkeypatch.setattr("parrot.skills.parsers._count_tokens", lambda _body: 3)
    caplog.set_level(logging.WARNING, logger="parrot.skills.mixin")
    learned = await host.save_learned_skill("too-large", "body", "learned", ["/too-large"])

    assert learned is None
    report = host.skill_load_report("acme")
    assert [(reject.name, reject.reason) for reject in report.rejected] == [("too-large", "token_limit")]
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "parrot.skills.mixin" and record.getMessage().startswith("Skill rejected:")
    ]
    assert warnings == ["Skill rejected: too-large: token_limit (Skill body exceeds 2 token limit (3 tokens))"]


def _write_skill(path: Path, name: str, triggers: str | None, body: str) -> None:
    """Write one minimal skill file for discovery tests."""
    trigger_block = "" if triggers is None else f"triggers:\n  - {triggers}\n"
    path.write_text("---\n" f"name: {name}\n" "description: Test skill\n" f"{trigger_block}" "---\n\n" f"{body}\n")


@pytest.mark.asyncio
async def test_partial_trigger_collision_reported_once(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Skill B shares two of three triggers with A -> B loaded, not in
    ``rejected``, one ``SkillTriggerConflict`` with both triggers and their
    owners, one WARNING."""
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    _write_skill(skills_dir / "alpha.md", "alpha", "/shared-one", "alpha body")
    # alpha gets /shared-one and /shared-two; beta shares both plus its own.
    (skills_dir / "alpha.md").write_text(
        "---\n"
        "name: alpha\n"
        "description: Test skill\n"
        "triggers:\n"
        "  - /shared-one\n"
        "  - /shared-two\n"
        "---\n\n"
        "alpha body\n"
    )
    (skills_dir / "beta.md").write_text(
        "---\n"
        "name: beta\n"
        "description: Test skill\n"
        "triggers:\n"
        "  - /shared-one\n"
        "  - /shared-two\n"
        "  - /beta-only\n"
        "---\n\n"
        "beta body\n"
    )
    registry = SkillFileRegistry(skills_dir, max_tokens=50)
    caplog.set_level(logging.WARNING, logger="parrot.skills.file_registry")

    await registry.load()

    assert registry.get_by_name("beta") is not None
    assert registry.get("/beta-only").name == "beta"
    assert registry.get("/shared-one").name == "alpha"
    assert registry.rejects == []
    conflicts = registry.trigger_conflicts
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict.name == "beta"
    assert conflict.path == skills_dir / "beta.md"
    assert conflict.skipped_triggers == ["/shared-one", "/shared-two"]
    assert conflict.owners == {"/shared-one": "alpha", "/shared-two": "alpha"}
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "parrot.skills.file_registry" and record.levelno == logging.WARNING
    ]
    assert len(warnings) == 1
    assert "beta" in warnings[0]
    assert "/shared-one" in warnings[0]
    assert "/shared-two" in warnings[0]

    # The mixin report surfaces the same single conflict.
    host = _ReportHost()
    host._skill_file_registry = registry
    host._global_view = SkillView(registry)
    report = host.skill_load_report()
    assert "beta" in report.loaded
    assert report.rejected == []
    assert len(report.trigger_conflicts) == 1
    assert report.trigger_conflicts[0].name == "beta"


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
    assert warnings[1] == ("Skill rejected: oversized: token_limit " "(Skill body exceeds 2 token limit (3 tokens))")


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
    ]
    # The partial trigger collision of "second" is a conflict, not a reject.
    assert [(conflict.name, conflict.skipped_triggers) for conflict in registry.trigger_conflicts] == [
        ("second", ["/shared"]),
    ]
    copied_rejects = registry.rejects
    copied_rejects.clear()
    assert len(registry.rejects) == 2

    await registry.load()

    assert len(registry.rejects) == 2
    assert len(registry.trigger_conflicts) == 1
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
