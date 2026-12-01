"""Tests for coding-host glossary prompt injection (FEAT-917)."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from parrot.knowledge.wiki import entry
from parrot.knowledge.wiki.glossary import hook
from parrot.knowledge.wiki.glossary.bank import write_bank

_SRC_ROOT = str(Path(__file__).resolve().parents[4] / "ai-parrot" / "src")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Create a Git repository containing a minimal glossary plane."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    plane = tmp_path / ".parrot" / "glossary"
    plane.mkdir(parents=True)
    write_bank(
        plane,
        {
            "schema_version": 1,
            "version": "1",
            "entries": [
                {
                    "term_id": "term:fast-lane",
                    "name": "Fast Lane",
                    "definition": "The quick SDD path.",
                    "aliases": ["fast lane"],
                    "case_sensitive": False,
                    "status": "active",
                    "replaced_by": None,
                    "related": [],
                    "layer": "repo",
                }
            ],
        },
    )
    (tmp_path / "sub").mkdir()
    return tmp_path


def _run(host: str, payload: dict[str, object]) -> str:
    """Run the hook with in-memory JSON streams."""
    out = io.StringIO()
    assert hook.run_prompt_hook(host, io.StringIO(json.dumps(payload)), out) == 0
    return out.getvalue()


def test_host_from_argv_and_envelopes() -> None:
    """The parser accepts both host option forms and each envelope is host-specific."""
    assert hook.host_from_argv(["--host", "claude"]) == "claude"
    assert hook.host_from_argv(["--host=codex"]) == "codex"
    assert hook.host_from_argv(["--host", "nope"]) is None
    assert hook.host_from_argv([]) is None
    assert hook.build_envelope("claude", "block")["hookSpecificOutput"]["additionalContext"] == "block"
    assert hook.build_envelope("codex", "block")["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert hook.build_envelope("agy", "block")["injectSteps"][0]["systemMessage"]["systemMessage"] == "block"


def test_hook_envelopes(repo: Path) -> None:
    """Claude, codex, and first-invocation agy payloads receive definitions."""
    cwd = str(repo / "sub")
    claude = json.loads(_run("claude", {"prompt": "use the fast lane", "cwd": cwd}))
    assert "Fast Lane" in claude["hookSpecificOutput"]["additionalContext"]
    codex = json.loads(_run("codex", {"prompt": "use the fast lane", "cwd": cwd}))
    assert codex["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    agy = json.loads(_run("agy", {"lastUserInput": "use the fast lane", "invocationNum": "0", "cwd": cwd}))
    assert "Fast Lane" in agy["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert _run("agy", {"lastUserInput": "use the fast lane", "invocationNum": "1", "cwd": cwd}) == ""
    assert _run("agy", {"lastUserInput": "use the fast lane", "invocationNum": 0, "cwd": cwd})


def test_hook_silent_paths(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Missing planes, unmatched prompts, unknown hosts, and invalid JSON are silent."""
    assert _run("claude", {"prompt": "nothing relevant", "cwd": str(repo)}) == ""
    assert _run("claude", {"prompt": "fast lane", "cwd": str(tmp_path_factory.mktemp("empty"))}) == ""
    assert _run("nope", {"prompt": "fast lane", "cwd": str(repo)}) == ""
    out = io.StringIO()
    assert hook.run_prompt_hook("claude", io.StringIO("not json"), out) == 0
    assert out.getvalue() == ""


def test_hook_entry_fast_path() -> None:
    """The glossary entry dispatch does not import click or the regular CLI."""
    assert entry.GLOSSARY_HOOK_SUBCOMMAND == hook.HOOK_SUBCOMMAND
    code = (
        "import sys, io\n"
        "sys.argv = ['wikitoolkit', 'glossary-hook', '--host', 'claude']\n"
        "sys.stdin = io.StringIO('{}')\n"
        "from parrot.knowledge.wiki.entry import main\n"
        "try:\n    main()\nexcept SystemExit:\n    pass\n"
        "print('parrot.knowledge.wiki.cli' in sys.modules, 'click' in sys.modules)\n"
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join([_SRC_ROOT, env["PYTHONPATH"]]) if env.get("PYTHONPATH") else _SRC_ROOT
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, env=env).stdout
    assert out.strip().splitlines()[-1] == "False False"
