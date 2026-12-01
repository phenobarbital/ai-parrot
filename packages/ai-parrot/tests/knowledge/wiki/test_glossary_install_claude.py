"""Tests for installing the Claude Code glossary prompt hook."""

from __future__ import annotations

import json
from pathlib import Path

from parrot.knowledge.wiki.claude_code import assets
from parrot.knowledge.wiki.claude_code.installer import _install_prompt_hook, _uninstall_prompt_hook
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND


def _settings(root: Path) -> dict:
    """Read the Claude settings written under ``root``."""
    return json.loads((root / ".claude" / "settings.json").read_text())


def test_subcommand_matches_runtime() -> None:
    """The installer and runtime use the same glossary hook subcommand."""
    assert assets.GLOSSARY_HOOK_SUBCOMMAND == HOOK_SUBCOMMAND


def test_claude_prompt_hook_install_idempotent(tmp_path: Path) -> None:
    """Install upgrades one managed entry without duplicating or changing foreign entries."""
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    foreign = {"hooks": [{"type": "command", "command": "echo hi"}]}
    settings.write_text(json.dumps({"hooks": {"UserPromptSubmit": [foreign]}}))

    _install_prompt_hook(tmp_path, portable=True)
    _install_prompt_hook(tmp_path, portable=True)

    entries = _settings(tmp_path)["hooks"]["UserPromptSubmit"]
    assert foreign in entries and len(entries) == 2
    assert entries[-1]["hooks"][0]["command"] == "wikitoolkit glossary-hook --host claude"
    assert _uninstall_prompt_hook(tmp_path)
    assert _settings(tmp_path)["hooks"]["UserPromptSubmit"] == [foreign]


def test_uninstall_preserves_foreign_prompt_and_pretool_hooks(tmp_path: Path) -> None:
    """Uninstall removes only glossary handlers from mixed and separate hook entries."""
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    settings.write_text(
        json.dumps(
            {
                "hooks": {
                    "PreToolUse": [{"hooks": [{"type": "command", "command": "echo pre"}]}],
                    "UserPromptSubmit": [
                        {
                            "hooks": [
                                {"type": "command", "command": "wikitoolkit glossary-hook --host claude"},
                                {"type": "command", "command": "echo prompt"},
                            ]
                        },
                        {"hooks": [{"type": "command", "command": "wikitoolkit glossary-hook --host claude"}]},
                    ],
                }
            }
        )
    )

    assert _uninstall_prompt_hook(tmp_path)

    result = _settings(tmp_path)
    assert result["hooks"]["PreToolUse"] == [{"hooks": [{"type": "command", "command": "echo pre"}]}]
    assert result["hooks"]["UserPromptSubmit"] == [{"hooks": [{"type": "command", "command": "echo prompt"}]}]
