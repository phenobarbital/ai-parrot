"""FEAT-910 focused regression tests."""

import builtins
from pathlib import Path

import pytest

from parrot.skills.models import SkillDefinition, SkillTokenLimitError
from parrot.skills.parsers import parse_skill_directory, parse_skill_file, resolve_skill_max_tokens


def _body_with_token_count(token_count: int) -> str:
    """Build a body whose cl100k_base token count is the requested value."""
    return "word" + " word" * (token_count - 1)


def _write_skill(path: Path, body: str, extra_metadata: str = "") -> None:
    """Write a minimal skill fixture with optional frontmatter fields."""
    path.write_text(
        "---\n"
        "name: sample\n"
        "description: Sample skill\n"
        "triggers:\n"
        "  - /sample\n"
        f"{extra_metadata}"
        "---\n\n"
        f"{body}\n"
    )


def test_default_limit_is_1500(tmp_path: Path) -> None:
    """Parse exact default-limit boundaries using the real local encoder."""
    exact_limit = tmp_path / "exact-limit.md"
    _write_skill(exact_limit, _body_with_token_count(1500))

    skill = parse_skill_file(exact_limit)

    assert skill.token_count == 1500
    assert parse_skill_file(exact_limit, max_tokens=1500).token_count == 1500

    over_limit = tmp_path / "over-limit.md"
    _write_skill(over_limit, _body_with_token_count(1501))

    with pytest.raises(SkillTokenLimitError) as error_info:
        parse_skill_file(over_limit)

    error = error_info.value
    assert error.name == "sample"
    assert error.token_count == 1501
    assert error.max_tokens == 1500
    assert str(error) == "Skill body exceeds 1500 token limit (1501 tokens)"


def test_limit_from_conf_and_explicit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Resolve fallback, deployment, and explicit limits without masking invalid values."""
    original_import = builtins.__import__

    def no_conf_import(name: str, *args: object, **kwargs: object) -> object:
        if name == "parrot.conf":
            raise ImportError("configuration unavailable")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_conf_import)
    assert resolve_skill_max_tokens() == SkillDefinition.MAX_TOKENS
    monkeypatch.undo()

    monkeypatch.setattr("parrot.conf.SKILL_MAX_TOKENS", 7)
    assert resolve_skill_max_tokens() == 7
    assert resolve_skill_max_tokens(9) == 9

    skill_file = tmp_path / "configured.md"
    _write_skill(skill_file, "A small body.")
    monkeypatch.setattr("parrot.skills.parsers._count_tokens", lambda body: 8)
    with pytest.raises(SkillTokenLimitError) as error_info:
        parse_skill_file(skill_file)
    assert error_info.value.token_count == 8
    assert error_info.value.max_tokens == 7
    assert parse_skill_file(skill_file, max_tokens=8).token_count == 8

    for invalid_limit in (False, 0, -1, "1500"):
        with pytest.raises(ValueError, match="positive integer"):
            resolve_skill_max_tokens(invalid_limit)

    monkeypatch.setattr("parrot.conf.SKILL_MAX_TOKENS", "invalid")
    with pytest.raises(ValueError, match="positive integer"):
        resolve_skill_max_tokens()


def test_model_no_longer_validates_tokens(tmp_path: Path) -> None:
    """Keep direct construction independent while composite parsing retains enforcement."""
    direct = SkillDefinition(
        name="big",
        description="Large direct model",
        triggers=["/big"],
        template_body="body",
        token_count=5000,
        file_path=Path("big.md"),
    )
    assert direct.token_count == 5000

    skill_dir = tmp_path / "composite"
    skill_dir.mkdir()
    (skill_dir / "example.txt").write_text("asset")
    _write_skill(
        skill_dir / "SKILL.md",
        "Follow these instructions.",
        "version: '2.0'\ncategory: support\npriority: 80\nglobal_only: true\n"
        "suggestions:\n  - label: Follow up\n    prompt: Continue\nprocedure: {mode: advisory}\n",
    )

    with pytest.raises(SkillTokenLimitError):
        parse_skill_directory(skill_dir, max_tokens=1)

    skill = parse_skill_directory(skill_dir, max_tokens=20)
    assert skill.assets_dir == skill_dir
    assert skill.version == "2.0"
    assert skill.category == "support"
    assert skill.priority == 80
    assert skill.global_only is True
    assert skill.suggestions[0].label == "Follow up"
    assert skill.procedure == {"mode": "advisory"}
