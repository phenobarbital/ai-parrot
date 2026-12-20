import sys
from pathlib import Path

import pytest

from parrot.flows.dev_loop.sdd_coder.fidelity import (
    check_banned_imports,
    check_fidelity,
    import_gate_diagnostic,
    parse_task_files,
)
from parrot.flows.dev_loop.sdd_coder import lint

SECTION = """## Scope
x
## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `pkg/a.py` | CREATE | a |
| `tests/test_a.py` | CREATE | t |
| `pkg/a.py` | MODIFY | dup |

## Codebase Contract
- `not/this.py`
"""


def test_parse_task_files_from_template_section():
    assert parse_task_files(SECTION) == ["pkg/a.py", "tests/test_a.py"]
    assert parse_task_files("no section") == []


def test_fidelity_rejects_unexpected_and_sdd():
    r = check_fidelity(["a.py"], ["a.py", "b.py", "sdd/x.json"])
    assert not r.ok and r.unexpected == ["b.py", "sdd/x.json"] and r.sdd_touched == ["sdd/x.json"]
    assert check_fidelity(["a.py"], ["a.py"]).ok


def test_fidelity_allows_declared_sdd_docs_never_protected_state():
    """Declared `sdd/` docs pass; `sdd/tasks/`/`sdd/ledger/` fail even when declared (FEAT-597 AC4/AC5)."""
    docs = ["sdd/WORKFLOW.md", "sdd/templates/spec.md"]
    assert check_fidelity(docs, docs).ok
    r = check_fidelity(["sdd/tasks/index/x.json"], ["sdd/tasks/index/x.json"])
    assert not r.ok and r.sdd_touched == ["sdd/tasks/index/x.json"] and r.unexpected == []
    r = check_fidelity(["sdd/ledger/issues.jsonl"], ["sdd/ledger/issues.jsonl"])
    assert not r.ok and r.sdd_touched == ["sdd/ledger/issues.jsonl"]
    # An undeclared sdd/ path is still reported in BOTH lists.
    r = check_fidelity(["sdd/WORKFLOW.md"], ["sdd/WORKFLOW.md", "sdd/x.json"])
    assert not r.ok and r.unexpected == ["sdd/x.json"] and r.sdd_touched == ["sdd/x.json"]


def test_fidelity_never_accepts_agent_configuration():
    """Declaring `.claude/` agent configuration does not let a coder change it (issue:5c75ea61aceb)."""
    paths = [".claude/agents/sdd-worker.md", ".claude/commands/sdd-brief.md", ".claude/settings.json"]
    r = check_fidelity(paths, paths)
    assert not r.ok and r.host_protected == paths and r.unexpected == []
    assert check_fidelity([".claude/rules/x.md", ".agents/skills/x/SKILL.md"], [".claude/rules/x.md"]).ok


_BANNED_CFG = '[lint]\nselect = ["TID251"]\n[lint.flake8-tidy-imports.banned-api]\n"requests".msg = "use aiohttp"\n"httpx".msg = "use aiohttp"\n'


def _sandbox(tmp_path: Path) -> Path:
    (tmp_path / "ruff.toml").write_text(_BANNED_CFG)  # ruff discovers the nearest ruff.toml above cwd
    (tmp_path / "pkg").mkdir()
    return tmp_path


async def test_check_banned_imports_flags_requests(tmp_path):
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("import requests\n")
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    assert len(lines) == 1 and lines[0].startswith("pkg/a.py:1:")


async def test_check_banned_imports_clean_and_empty(tmp_path):
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("x = 1\n")
    # Clean file → []
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    assert lines == []
    # Empty changed list → [] (ruff not spawned)
    lines = await check_banned_imports(str(root), [], ruff_bin="/nonexistent")
    assert lines == []


async def test_check_banned_imports_skips_non_python(tmp_path):
    root = _sandbox(tmp_path)
    # Non-Python files → [] without spawning ruff
    lines = await check_banned_imports(str(root), ["README.md", "cfg.toml"], ruff_bin="/nonexistent")
    assert lines == []


async def test_check_banned_imports_fails_closed_without_ruff(tmp_path):
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("x = 1\n")
    lines = await check_banned_imports(str(root), ["pkg/a.py"], ruff_bin="/nonexistent/ruff")
    assert lines and lines[0].startswith("ruff:")


async def test_check_banned_imports_ignores_noqa_suppression(tmp_path):
    """A bare `# noqa: TID251` must NOT defeat the gate (spec G5: deterministic backstop
    that does not depend on any model reading anything, or on it NOT adding a suppression
    comment)."""
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("import requests  # noqa: TID251\n")
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    assert len(lines) == 1 and lines[0].startswith("pkg/a.py:1:")


async def test_check_banned_imports_missing_ruff_names_the_install(tmp_path, monkeypatch):
    """issue:e6118efc7c50: an unresolvable ruff fails closed with the install command, without spawning."""
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("x = 1\n")
    monkeypatch.setattr(lint, "resolve_bin", lambda name: None)
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    assert len(lines) == 1
    assert lines[0].startswith("ruff: not installed")
    assert "ruff>=0.4" in lines[0]


async def test_check_banned_imports_finds_ruff_next_to_interpreter(tmp_path, monkeypatch):
    """issue:e6118efc7c50: with ruff off PATH, the merge gate still finds the interpreter's own ruff."""
    if not (Path(sys.executable).parent / "ruff").is_file():
        pytest.skip("no ruff next to the interpreter")
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("import requests\n")
    monkeypatch.setenv("PATH", "")
    lines = await check_banned_imports(str(root), ["pkg/a.py"])
    assert len(lines) == 1 and lines[0].startswith("pkg/a.py:1:")


async def test_unparsable_delivery_is_not_labelled_a_banned_import(tmp_path):
    """A syntax error still fails the gate, but is not reported as a banned import."""
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text("def broken(:\n")
    (root / "pkg" / "b.py").write_text("import requests\n")
    syntax = await check_banned_imports(str(root), ["pkg/a.py"])
    assert syntax and import_gate_diagnostic(syntax).startswith("DeliverySyntaxError: ")
    banned = await check_banned_imports(str(root), ["pkg/b.py"])
    assert import_gate_diagnostic(banned).startswith("BannedImport: ")
    assert import_gate_diagnostic(syntax + banned).startswith("BannedImport: ")
