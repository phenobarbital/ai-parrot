"""Conformance and packaging tests for the bundled parrot-a2ui-authoring skill."""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from parrot.outputs.a2ui.catalog import basic, parrot, validate_envelope, validate_message, viz_core  # noqa: F401
from parrot.outputs.a2ui.catalog.base import ProducerOrigin
from parrot.outputs.a2ui.catalog.parrot import _interactions
from parrot.outputs.a2ui.models import A2UIAgentMessage
from parrot.outputs.a2ui.renderers import get_a2ui_renderer
from parrot.skills.models import SkillDefinition
from parrot.skills.parsers import parse_skill_directory, resolve_skill_max_tokens

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = PACKAGE_ROOT / "src" / "parrot_tools" / "a2ui_authoring" / "skills" / "parrot-a2ui-authoring"
EXPECTED_ASSETS = (
    "adaptive-cards.json",
    "adaptive-cards.md",
    "dashboard.json",
    "dashboard.md",
    "infographic.json",
    "infographic.md",
    "widget.json",
    "widget.md",
)
EXAMPLE_FILES = ("widget.json", "dashboard.json", "infographic.json", "adaptive-cards.json")


def _load_example(path: Path) -> A2UIAgentMessage:
    """Load one bundled example as a current-wire agent message."""
    return A2UIAgentMessage.model_validate(json.loads(path.read_text(encoding="utf-8")))


def test_skill_frontmatter_token_budget_and_manifest() -> None:
    """Bundled SKILL.md parses cleanly, respects token limits, and exposes all 8 flat assets."""
    skill = parse_skill_directory(SKILL_DIR)

    assert isinstance(skill, SkillDefinition)
    assert skill.name == "parrot-a2ui-authoring"
    assert skill.triggers == []
    assert skill.category == "tool_usage"
    assert skill.token_count <= min(2_000, resolve_skill_max_tokens())
    assert skill.assets_dir == SKILL_DIR
    assert tuple(sorted(path.name for path in SKILL_DIR.iterdir() if path.name != "SKILL.md")) == EXPECTED_ASSETS
    assert not any(path.is_dir() for path in SKILL_DIR.iterdir())

    prose = "\n".join(path.read_text(encoding="utf-8") for path in SKILL_DIR.glob("*.md")).lower()
    prohibited_discovery = ("run python", "python -", "shell command", "browse repository", "inspect repository")
    assert not any(phrase in prose for phrase in prohibited_discovery)
    assert '"$defs"' not in prose
    assert "|---" not in prose


@pytest.mark.parametrize("filename", EXAMPLE_FILES)
def test_example_validates_current_and_closed_gates(filename: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each packaged JSON passes wire and strict LLM-origin checks under current and closed optional gates."""
    message = _load_example(SKILL_DIR / filename)
    assert message.create_surface is not None

    validate_message(message)
    validate_envelope(
        message.create_surface,
        origin=ProducerOrigin.LLM,
        props_mode="raise",
        allow_interactions=False,
    )

    monkeypatch.setattr(_interactions, "ENABLED_FEATURES", frozenset())
    validate_message(message)
    validate_envelope(
        message.create_surface,
        origin=ProducerOrigin.LLM,
        props_mode="raise",
        allow_interactions=False,
    )


@pytest.mark.asyncio
async def test_adaptive_cards_example_renders_when_visualizations_installed() -> None:
    """Render adaptive-cards.json through the registered adaptive_cards renderer when available."""
    try:
        renderer_class = get_a2ui_renderer("adaptive_cards")
    except ImportError as exc:
        pytest.skip(f"Adaptive Cards renderer is not installed: {exc}")

    message = _load_example(SKILL_DIR / "adaptive-cards.json")
    assert message.create_surface is not None
    artifact = await renderer_class().render(message.create_surface)
    assert artifact.content
    card = json.loads(artifact.content)
    assert card.get("type") == "AdaptiveCard" or card.get("body")


def test_wheel_packages_all_nine_assets(tmp_path: Path) -> None:
    """Offline wheel build ships all nine assets and parses them from an isolated extraction."""
    package_data_entry = '"parrot_tools.a2ui_authoring" = ["skills/*/*.md", "skills/*/*.json"]'
    assert package_data_entry in (PACKAGE_ROOT / "pyproject.toml").read_text(encoding="utf-8")

    subprocess.run(
        [
            sys.executable,
            "-m",
            "build",
            "--wheel",
            "--no-isolation",
            "--outdir",
            str(tmp_path),
            str(PACKAGE_ROOT),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    wheels = tuple(tmp_path.glob("*.whl"))
    assert len(wheels) == 1

    package_dir = "parrot_tools/a2ui_authoring/skills/parrot-a2ui-authoring"
    expected_entries = {f"{package_dir}/SKILL.md", *(f"{package_dir}/{name}" for name in EXPECTED_ASSETS)}
    extraction_dir = tmp_path / "extracted"
    with zipfile.ZipFile(wheels[0]) as wheel:
        assert expected_entries <= set(wheel.namelist())
        wheel.extractall(extraction_dir)

    extracted_skill_dir = extraction_dir / package_dir
    extracted_skill = parse_skill_directory(extracted_skill_dir)
    assert extracted_skill.name == "parrot-a2ui-authoring"
    for filename in EXAMPLE_FILES:
        _load_example(extracted_skill_dir / filename)
