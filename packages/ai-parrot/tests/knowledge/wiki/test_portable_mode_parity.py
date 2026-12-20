"""FEAT-633 R4: Claude and Codex infer the sticky portable mode with the same truth table.

A baked install whose ``wikitoolkit`` binary resolves nowhere (no project venv, nothing on PATH) falls back
to the bare ``wikitoolkit`` command — the same text as the portable form. That bare entry is therefore
ambiguous; the managed ``parrot-*`` entries (absolute vs relative ``--config``) break the tie, and with none
of them the bare entry means portable. Both hosts must agree, so a plain re-install never silently converts
a baked install to portable.
"""

from __future__ import annotations

import dataclasses
import json
import sys
import tomllib
from pathlib import Path

import pytest
from parrot.knowledge.wiki.claude_code import assets as claude_assets
from parrot.knowledge.wiki.claude_code import installer as claude
from parrot.knowledge.wiki.codex import assets as codex_assets
from parrot.knowledge.wiki.codex import installer as codex
from parrot.knowledge.wiki.google import installer as google
from parrot.mcp import portability

_TOOLKITS = "toolkits:\n  memory:\n    class: tests.mcp.stub_toolkit.StubToolkit\n    enabled: true\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repo with no project venv and no binaries on PATH: baked emission falls back to bare names."""
    monkeypatch.setattr("shutil.which", lambda *_args, **_kwargs: None)
    (tmp_path / ".git").mkdir()
    (tmp_path / ".parrot").mkdir()
    (tmp_path / ".parrot" / "mcp-toolkits.yaml").write_text(_TOOLKITS)
    return tmp_path


def _install_claude(root: Path, portable: bool | None) -> None:
    claude.install_claude_integration(root, git_hook=False, gitignore=False, bookstore=False, portable=portable)


def _install_codex(root: Path, portable: bool | None) -> None:
    codex.install_codex_integration(root, gitignore=False, bookstore=False, portable=portable)


def _install_google(root: Path, portable: bool | None) -> None:
    """Install Google against a test-local user-global MCP config."""
    google.install_google_integration(
        root,
        gitignore=False,
        bookstore=False,
        mcp_config_path=root / "google-mcp.json",
        portable=portable,
    )


def _claude_servers(root: Path) -> dict:
    return json.loads((root / ".mcp.json").read_text())["mcpServers"]


def _codex_servers(root: Path) -> dict:
    return tomllib.loads((root / ".codex" / "config.toml").read_text())["mcp_servers"]


def test_baked_install_falls_back_to_the_bare_wikitoolkit_command(root: Path) -> None:
    """Precondition of the ambiguity: the baked wikitoolkit entry IS the bare command on both hosts."""
    _install_claude(root, False)
    _install_codex(root, False)
    assert _claude_servers(root)["wikitoolkit"]["command"] == "wikitoolkit"
    assert _codex_servers(root)["wikitoolkit"]["command"] == "wikitoolkit"
    assert _claude_servers(root)["parrot-memory"]["args"][-1] != claude_assets.PORTABLE_TOOLKIT_CONFIG
    assert _codex_servers(root)["parrot-memory"]["args"][-1] != codex_assets.PORTABLE_TOOLKIT_CONFIG


@pytest.mark.parametrize(
    "first, expected",
    [
        (False, False),  # bare wikitoolkit + baked parrot-* → baked (the R4 regression on Claude)
        (True, True),  # bare wikitoolkit + portable parrot-* → portable
    ],
)
def test_bare_wikitoolkit_tie_broken_by_toolkit_entries(root: Path, first: bool, expected: bool) -> None:
    _install_claude(root, first)
    _install_codex(root, first)
    assert claude._current_portable_mode(root) is expected
    assert codex._current_portable_mode(root) is expected


def test_plain_reinstall_keeps_a_baked_install_baked(root: Path) -> None:
    """Re-running install without --portable on a bare+baked install must not migrate it to portable."""
    _install_claude(root, False)
    _install_codex(root, False)
    _install_claude(root, None)
    _install_codex(root, None)
    assert "cwd" in _claude_servers(root)["parrot-memory"]
    assert _claude_servers(root)["parrot-memory"]["args"][-1] != claude_assets.PORTABLE_TOOLKIT_CONFIG
    assert _codex_servers(root)["parrot-memory"]["args"][-1] != codex_assets.PORTABLE_TOOLKIT_CONFIG


def test_explicit_portable_migrates_a_baked_install(root: Path) -> None:
    """--portable on a baked install migrates every managed entry, on both hosts."""
    _install_claude(root, False)
    _install_codex(root, False)
    _install_claude(root, True)
    _install_codex(root, True)
    assert claude._current_portable_mode(root) is True and codex._current_portable_mode(root) is True
    assert "cwd" not in _claude_servers(root)["parrot-memory"]
    assert _claude_servers(root)["parrot-memory"]["args"][-1] == claude_assets.PORTABLE_TOOLKIT_CONFIG
    assert _codex_servers(root)["parrot-memory"]["args"][-1] == codex_assets.PORTABLE_TOOLKIT_CONFIG


def test_bare_wikitoolkit_without_toolkit_entries_is_portable(root: Path) -> None:
    (root / ".parrot" / "mcp-toolkits.yaml").write_text("toolkits: {}\n")
    _install_claude(root, True)
    _install_codex(root, True)
    assert claude._current_portable_mode(root) is True
    assert codex._current_portable_mode(root) is True


def test_mixed_toolkit_entries_are_portable(root: Path) -> None:
    """Sticky: ANY portable managed parrot-* entry keeps the install portable."""
    _install_claude(root, True)
    servers = _claude_servers(root)
    baked = dict(servers["parrot-memory"])
    baked["args"] = [*baked["args"][:3], str(root / ".parrot" / "mcp-toolkits.yaml")]
    baked["cwd"] = str(root)
    servers["parrot-other"] = {**baked, "args": ["mcp-local", "other", *baked["args"][2:]]}
    (root / ".mcp.json").write_text(json.dumps({"mcpServers": servers}))
    assert claude._current_portable_mode(root) is True


@pytest.mark.parametrize("launcher", [False, True])
def test_no_config_follows_launcher_rule(root: Path, monkeypatch: pytest.MonkeyPatch, launcher: bool) -> None:
    """Fresh hosts use launcher availability, then preserve and explicitly change that form."""
    google_path = root / "google-mcp.json"
    assert claude._current_portable_mode(root) is None
    assert codex._current_portable_mode(root) is None
    assert google._current_portable_mode(root, google_path) is None

    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: launcher)
    actions = [
        *claude.install_claude_integration(root, git_hook=False, gitignore=False, bookstore=False, portable=None),
        *codex.install_codex_integration(root, gitignore=False, bookstore=False, portable=None),
        *google.install_google_integration(
            root, gitignore=False, bookstore=False, mcp_config_path=google_path, portable=None
        ),
    ]
    expected = launcher
    assert claude._current_portable_mode(root) is expected
    assert codex._current_portable_mode(root) is expected
    assert google._current_portable_mode(root, google_path) is expected
    notes = [action for action in actions if action.startswith("note: host config baked to absolute paths")]
    assert len(notes) == (0 if launcher else 3)

    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: not launcher)
    _install_claude(root, None)
    _install_codex(root, None)
    _install_google(root, None)
    assert claude._current_portable_mode(root) is expected
    assert codex._current_portable_mode(root) is expected
    assert google._current_portable_mode(root, google_path) is expected

    _install_claude(root, not expected)
    _install_codex(root, not expected)
    _install_google(root, not expected)
    assert claude._current_portable_mode(root) is not expected
    assert codex._current_portable_mode(root) is not expected
    assert google._current_portable_mode(root, google_path) is not expected


@pytest.mark.parametrize("explicit", [None, False, True])
@pytest.mark.parametrize("current", [None, False, True])
@pytest.mark.parametrize("launcher", [False, True])
def test_resolve_portable_mode_truth_table(
    explicit: bool | None, current: bool | None, launcher: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """All precedence combinations produce the expected form, reason and note."""
    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: launcher)
    decision = portability.resolve_portable_mode(explicit, current=current)

    expected = {
        (True, None, False): (True, "explicit", None),
        (True, None, True): (True, "explicit", None),
        (True, False, False): (True, "explicit", None),
        (True, False, True): (True, "explicit", None),
        (True, True, False): (True, "explicit", None),
        (True, True, True): (True, "explicit", None),
        (False, None, False): (False, "explicit", None),
        (False, None, True): (False, "explicit", None),
        (False, False, False): (False, "explicit", None),
        (False, False, True): (False, "explicit", None),
        (False, True, False): (False, "explicit", None),
        (False, True, True): (False, "explicit", None),
        (None, False, False): (False, "sticky", None),
        (None, False, True): (False, "sticky", None),
        (None, True, False): (True, "sticky", None),
        (None, True, True): (True, "sticky", None),
        (None, None, True): (True, "launcher", None),
        (
            None,
            None,
            False,
        ): (
            False,
            "baked-fallback",
            portability.BAKED_NOTE_TEMPLATE.format(prefix=sys.prefix),
        ),
    }[(explicit, current, launcher)]

    assert (decision.portable, decision.reason, decision.note) == expected


def test_project_venv_active(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """sys.prefix inside root → True; outside → False; root None → False."""
    root = tmp_path / "repo"
    (root / ".venv").mkdir(parents=True)
    monkeypatch.setattr(portability.sys, "prefix", str(root / ".venv"))
    assert portability.project_venv_active(root) is True
    assert portability.project_venv_active(None) is False
    sibling = tmp_path / "repo-other"
    sibling.mkdir()
    assert portability.project_venv_active(sibling) is False
    monkeypatch.setattr(portability.sys, "prefix", str(tmp_path / "elsewhere" / ".venv"))
    assert portability.project_venv_active(root) is False
    monkeypatch.setattr(portability.sys, "prefix", str(root))
    assert portability.project_venv_active(root) is True


def test_resolve_portable_mode_project_venv_rung(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Launcher off + project venv → (True, "project-venv", None); launcher on → "launcher"; venv off → baked."""
    root = tmp_path / "repo"
    (root / ".venv").mkdir(parents=True)
    monkeypatch.setattr(portability.sys, "prefix", str(root / ".venv"))
    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: False)
    decision = portability.resolve_portable_mode(None, current=None, root=root)
    assert (decision.portable, decision.reason, decision.note) == (True, "project-venv", None)
    assert portability.resolve_portable_mode(False, current=None, root=root).portable is False
    assert portability.resolve_portable_mode(None, current=False, root=root).reason == "sticky"

    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: True)
    assert portability.resolve_portable_mode(None, current=None, root=root).reason == "launcher"

    monkeypatch.setattr(portability, "managed_launcher_on_path", lambda: False)
    monkeypatch.setattr(portability.sys, "prefix", str(tmp_path / "elsewhere"))
    baked = portability.resolve_portable_mode(None, current=None, root=root)
    assert (baked.portable, baked.reason) == (False, "baked-fallback")
    assert baked.note is not None
    assert "re-run with --portable" in baked.note
    assert "this repository's venv active" in baked.note
    assert "install-parrot.sh --global" not in baked.note


def test_portable_decision_is_immutable() -> None:
    """Portable decisions cannot be altered after the emitter consumes them."""
    decision = portability.PortableDecision(True, "explicit", None)

    with pytest.raises(dataclasses.FrozenInstanceError):
        decision.portable = False
