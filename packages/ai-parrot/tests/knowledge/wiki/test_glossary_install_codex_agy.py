"""Glossary prompt hook install/uninstall for the codex and agy integrations (TASK-5795)."""

import json

import pytest

from parrot.knowledge.wiki.codex import installer as codex_installer
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND
from parrot.knowledge.wiki.google import installer as google_installer

CODEX_FOREIGN = {
    "hooks": {
        "PreToolUse": [
            {
                "matcher": "Bash",
                "hooks": [{"type": "command", "command": "sh scripts/sdd/codex_hook.sh", "timeout": 10}],
            }
        ],
        "PostToolUse": [{"hooks": [{"type": "command", "command": "sh scripts/sdd/codex_post.sh — é", "timeout": 10}]}],
    }
}
AGY_FOREIGN = {
    "parrot-sdd-permissions": {
        "PreToolUse": [
            {
                "matcher": "run_command",
                "hooks": [{"type": "command", "command": "sh ../scripts/sdd/agy_hook.sh", "timeout": 20}],
            }
        ]
    },
    "parrot-sdd-experience": {"PreInvocation": [{"type": "command", "command": "sh exp.sh", "timeout": 5}]},
}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _prompt_handlers(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    return [h for e in data["hooks"]["UserPromptSubmit"] for h in e["hooks"]]


def test_codex_hook_preserves_foreign(tmp_path):
    path = tmp_path / ".codex" / "hooks.json"
    _write(path, CODEX_FOREIGN)
    original = path.read_text(encoding="utf-8")
    status = codex_installer._install_glossary_hook(tmp_path, portable=True)
    assert status.endswith("(codex runs project hooks only in a trusted project)")
    installed = path.read_text(encoding="utf-8")
    codex_installer._install_glossary_hook(tmp_path, portable=True)
    assert path.read_text(encoding="utf-8") == installed
    data = json.loads(installed)
    assert data["hooks"]["PreToolUse"] == CODEX_FOREIGN["hooks"]["PreToolUse"]
    assert data["hooks"]["PostToolUse"] == CODEX_FOREIGN["hooks"]["PostToolUse"]
    handlers = _prompt_handlers(path)
    assert [h["command"] for h in handlers] == ["wikitoolkit glossary-hook --host codex"]
    assert HOOK_SUBCOMMAND in handlers[0]["command"].split()  # the runtime TASK-5790 dispatches on
    assert codex_installer._uninstall_glossary_hook(tmp_path)
    assert path.read_text(encoding="utf-8") == original


def test_codex_hook_upgraded_in_place_and_foreign_prompt_hook_kept(tmp_path):
    path = tmp_path / ".codex" / "hooks.json"
    foreign = {"type": "command", "command": "sh mine.sh"}
    stale = {"type": "command", "command": "/old/bin/wikitoolkit glossary-hook --host codex", "timeout": 5}
    _write(path, {"hooks": {"UserPromptSubmit": [{"hooks": [foreign, stale]}]}})
    codex_installer._install_glossary_hook(tmp_path, portable=True)
    assert [h["command"] for h in _prompt_handlers(path)] == ["sh mine.sh", "wikitoolkit glossary-hook --host codex"]
    assert codex_installer._uninstall_glossary_hook(tmp_path)
    assert _prompt_handlers(path) == [foreign]
    assert codex_installer._uninstall_glossary_hook(tmp_path) is None


def test_uninstall_deletes_a_file_holding_only_our_entry(tmp_path):
    codex_installer._install_glossary_hook(tmp_path, portable=True)
    google_installer._install_glossary_hook(tmp_path, portable=True)
    assert codex_installer._uninstall_glossary_hook(tmp_path)
    assert google_installer._uninstall_glossary_hook(tmp_path)
    assert not (tmp_path / ".codex" / "hooks.json").exists()
    assert not (tmp_path / ".agents" / "hooks.json").exists()
    assert codex_installer._uninstall_glossary_hook(tmp_path) is None
    assert google_installer._uninstall_glossary_hook(tmp_path) is None


def test_agy_group_exact_shape(tmp_path):
    path = tmp_path / ".agents" / "hooks.json"
    _write(path, AGY_FOREIGN)
    original = path.read_text(encoding="utf-8")
    google_installer._install_glossary_hook(tmp_path, portable=True)
    google_installer._install_glossary_hook(tmp_path, portable=True)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["parrot-wiki-glossary"] == {
        "PreInvocation": [{"type": "command", "command": "wikitoolkit glossary-hook --host agy", "timeout": 5}]
    }
    assert {k: v for k, v in data.items() if k != "parrot-wiki-glossary"} == AGY_FOREIGN
    assert google_installer._uninstall_glossary_hook(tmp_path)
    assert path.read_text(encoding="utf-8") == original


def test_baked_command_uses_resolved_binary(tmp_path, monkeypatch):
    monkeypatch.setattr(codex_installer.assets, "resolve_binary", lambda root, name: f"/venv/bin/{name}")
    monkeypatch.setattr(google_installer.assets, "resolve_binary", lambda root, name: f"/venv/bin/{name}")
    codex_installer._install_glossary_hook(tmp_path)
    google_installer._install_glossary_hook(tmp_path)
    handlers = _prompt_handlers(tmp_path / ".codex" / "hooks.json")
    assert handlers[0]["command"] == "/venv/bin/wikitoolkit glossary-hook --host codex"
    agy = json.loads((tmp_path / ".agents" / "hooks.json").read_text(encoding="utf-8"))
    command = agy["parrot-wiki-glossary"]["PreInvocation"][0]["command"]
    assert command == "/venv/bin/wikitoolkit glossary-hook --host agy"


@pytest.mark.parametrize(
    ("installer", "relative"),
    [(codex_installer, ".codex/hooks.json"), (google_installer, ".agents/hooks.json")],
)
@pytest.mark.parametrize("content", ["{not json", "[]"])
def test_malformed_file_not_overwritten(tmp_path, installer, relative, content):
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    with pytest.raises(RuntimeError):
        installer._install_glossary_hook(tmp_path)
    with pytest.raises(RuntimeError):
        installer._uninstall_glossary_hook(tmp_path)
    assert path.read_text(encoding="utf-8") == content


def test_integration_install_and_uninstall_wire_the_hooks(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    root = tmp_path / "repo"
    root.mkdir()
    mcp_path = tmp_path / "mcp_config.json"
    codex_installer.install_codex_integration(root, bookstore=False, portable=True)
    google_installer.install_google_integration(root, bookstore=False, mcp_config_path=mcp_path, portable=True)
    assert [h["command"] for h in _prompt_handlers(root / ".codex" / "hooks.json")] == [
        "wikitoolkit glossary-hook --host codex"
    ]
    agy_path = root / ".agents" / "hooks.json"
    assert "parrot-wiki-glossary" in json.loads(agy_path.read_text(encoding="utf-8"))
    codex_installer.uninstall_codex_integration(root)
    google_installer.uninstall_google_integration(root, mcp_config_path=mcp_path)
    assert not (root / ".codex" / "hooks.json").exists()
    assert not agy_path.exists()
