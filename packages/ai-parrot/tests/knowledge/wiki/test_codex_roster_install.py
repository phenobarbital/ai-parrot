"""Regression tests for Codex installer migration of existing sdd-coder rosters."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from click.testing import CliRunner

from parrot.flows.dev_loop.sdd_coder import codex_catalog
from parrot.knowledge.wiki.codex.cli import codex
from parrot.knowledge.wiki.codex.installer import install_codex_integration

_CATALOG = """{"models":[
    {"slug":"gpt-6.1-terra"}, {"slug":"gpt-6.2-sol"}, {"slug":"gpt-6.1-sol"},
    {"slug":"gpt-6.3-sol", "visibility":"hide"}, {"slug":"gpt-5.6-luna"}, {"slug":"gpt-6-luna"}
]}"""
_CONFIG = """toolkits:
  sdd-coder:
    class: parrot.flows.dev_loop.sdd_coder.toolkit.SddCoderToolkit
    kwargs:
      roster:
        - {label: gpt-5.6-terra, backend: codex, model: 'gpt-5.6-terra', weight: 2}
        - label: reviewer
          backend: codex
          model: "gpt-5.6-sol"  # keep gpt-5.6-sol in this comment
          effort: high
        - {label: luna, backend: codex, model: gpt-5.6-luna}
        - {label: other, backend: nova, model: gpt-5.6-sol}
      complexity:
        strong_models:
          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
        cheap_models:
          - {canonical_model: budget, backend: codex, model: gpt-5.6-terra}
  other:
    class: local.Other
    kwargs: {model: gpt-5.6-sol}
"""


@pytest.fixture
def config(tmp_path: Path) -> Path:
    """Write a customized roster using both flow and block YAML."""
    path = tmp_path / ".parrot" / "mcp-toolkits.yaml"
    path.parent.mkdir()
    path.write_text(_CONFIG)
    return path


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Stub only the external Codex process."""
    process = AsyncMock(return_value=(0, _CATALOG, ""))
    monkeypatch.setattr(codex_catalog, "run_bounded", process)
    return process


def test_install_updates_roster_and_policy_once(tmp_path: Path, config: Path, run: AsyncMock) -> None:
    """Repeated installs preserve custom fields, comments, CRLF and available IDs."""
    config.write_bytes(_CONFIG.replace("\n", "\r\n").encode())
    args = ["install", "--path", str(tmp_path), "--no-build", "--no-bookstore"]
    result = CliRunner().invoke(codex, args)
    assert result.exit_code == 0, (result.output, result.exception)
    run.assert_awaited_once_with(["codex", "debug", "models"], cwd=str(tmp_path), timeout_s=4.0)
    assert "replaced gpt-5.6-terra with gpt-6.1-terra" in result.output
    assert "replaced gpt-5.6-sol with gpt-6.2-sol" in result.output
    expected = (
        _CONFIG.replace("gpt-5.6-terra", "gpt-6.1-terra")
        .replace('"gpt-5.6-sol"', '"gpt-6.2-sol"')
        .replace("canonical_model: gpt-5.6-sol", "canonical_model: gpt-6.2-sol")
        .replace("backend: codex, model: gpt-5.6-sol", "backend: codex, model: gpt-6.2-sol")
        .replace("\n", "\r\n")
    )
    assert config.read_bytes() == expected.encode()
    stat = config.stat()
    again = CliRunner().invoke(codex, args)
    assert again.exit_code == 0 and "replaced gpt-" not in again.output
    assert config.read_bytes() == expected.encode() and config.stat().st_ino == stat.st_ino


@pytest.mark.parametrize("rc,body", [(124, ""), (127, ""), (1, _CATALOG), (0, "broken"), (0, '{"models":[]}')])
def test_catalog_failure_preserves_roster(tmp_path: Path, config: Path, run: AsyncMock, rc: int, body: str) -> None:
    """Missing CLI, timeout and invalid results never rewrite YAML or abort installation."""
    run.return_value = (rc, body, "private stderr")
    actions = install_codex_integration(tmp_path, bookstore=False)
    assert any("roster unchanged" in action and "codex debug models" in action for action in actions)
    assert "private stderr" not in str(actions)
    assert config.read_text() == _CONFIG
    assert "parrot-sdd-coder" in (tmp_path / ".codex/config.toml").read_text()


@pytest.mark.parametrize("change", ["disabled", "missing", "other"])
def test_install_skips_irrelevant_toolkits(tmp_path: Path, config: Path, run: AsyncMock, change: str) -> None:
    """Only enabled sdd-coder sections with Codex seats require a catalog."""
    content = {
        "disabled": _CONFIG.replace("    kwargs:", "    enabled: false\n    kwargs:"),
        "missing": "toolkits: {}\n",
        "other": _CONFIG.replace("backend: codex", "backend: nova"),
    }[change]
    config.write_text(content)
    install_codex_integration(tmp_path, bookstore=False)
    run.assert_not_awaited()
    assert config.read_text() == content


def test_install_fallback_and_numeric_order(tmp_path: Path, config: Path, run: AsyncMock) -> None:
    """A newer fallback follows numeric ordering while unknown and newer pins remain."""
    run.return_value = (0, '{"models":[{"slug":"gpt-6.10-sol"},{"slug":"gpt-6.9-sol"}]}', "")
    content = _CONFIG.replace("gpt-5.6-terra", "gpt-7-sol").replace("gpt-5.6-sol", "custom")
    config.write_text(content.replace("effort: high", "fallback_model: gpt-5.6-sol"))
    actions = install_codex_integration(tmp_path, bookstore=False)
    assert "fallback_model: gpt-6.10-sol" in config.read_text()
    assert "gpt-7-sol" in config.read_text() and 'model: "custom"' in config.read_text()
    assert any("custom" in action and "unavailable" in action for action in actions)


def test_install_preserves_colliding_identity(tmp_path: Path, config: Path, run: AsyncMock) -> None:
    """Avoid mapping different seats or policy tiers to the same backend/model."""
    content = _CONFIG.replace("gpt-5.6-terra", "gpt-6.2-sol")
    config.write_text(content)
    actions = install_codex_integration(tmp_path, bookstore=False)
    assert any("already configured" in action for action in actions)
    assert config.read_text() == content


def test_install_preserves_shared_yaml(tmp_path: Path, config: Path, run: AsyncMock) -> None:
    """A shared seat must never change another toolkit through a YAML alias."""
    content = _CONFIG.replace("- {label: gpt-5.6-terra", "- &shared {label: gpt-5.6-terra")
    content = content.replace("kwargs: {model: gpt-5.6-sol}", "kwargs: {seat: *shared}")
    config.write_text(content)
    actions = install_codex_integration(tmp_path, bookstore=False)
    assert any("could not be safely updated" in action for action in actions)
    assert config.read_text() == content


def test_install_preserves_concurrent_edit(tmp_path: Path, config: Path, run: AsyncMock) -> None:
    """A change while the CLI is running must survive."""

    def edit(*args: object, **kwargs: object) -> tuple[int, str, str]:
        """Simulate an operator edit during discovery."""
        config.write_text(_CONFIG + "# edited\n")
        return 0, _CATALOG, ""

    run.side_effect = edit
    actions = install_codex_integration(tmp_path, bookstore=False)
    assert any("unchanged" in action for action in actions)
    assert config.read_text() == _CONFIG + "# edited\n"
