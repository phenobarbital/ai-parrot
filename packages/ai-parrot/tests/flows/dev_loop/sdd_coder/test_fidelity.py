import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import BaseModel

from parrot.flows.dev_loop.sdd_coder.fidelity import (
    PATH_PLACEHOLDER_TOKEN,
    check_banned_imports,
    check_fidelity,
    has_path_placeholder,
    import_gate_diagnostic,
    is_declared_path,
    match_declared_paths,
    matches_declared_path,
    parse_task_files,
    partition_declared_paths,
    task_files_for_brief,
    validate_path_placeholder,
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
    for target in ("sdd/standing", "sdd/standing/notes/x.md", "sdd/standing/INDEX.md"):
        r = check_fidelity([target], [target])
        assert not r.ok and r.sdd_touched == [target] and r.unexpected == []
    # A declared sibling that merely shares the name prefix stays an ordinary deliverable.
    assert check_fidelity(["sdd/standing-orders.md"], ["sdd/standing-orders.md"]).ok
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


def _committed(tmp_path: Path, content: str) -> Path:
    """A git sandbox whose ``pkg/a.py`` is committed with ``content`` on ``HEAD``."""
    root = _sandbox(tmp_path)
    (root / "pkg" / "a.py").write_text(content)
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "base"]):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=root, check=True)
    return root


_PREEXISTING = "import requests  # noqa: TID251\nfrom os import (\n    path,\n)\n"


async def test_check_banned_imports_with_base_ignores_preexisting_ban(tmp_path):
    """A ban already on the base does not reject a delivery that adds other lines, even when they move it."""
    root = _committed(tmp_path, _PREEXISTING)
    (root / "pkg" / "a.py").write_text("x = 1\n" + _PREEXISTING + "y = 2\n")
    assert await check_banned_imports(str(root), ["pkg/a.py"], base="HEAD") == []
    # Without a base every finding is still reported.
    assert await check_banned_imports(str(root), ["pkg/a.py"])


async def test_check_banned_imports_with_base_reports_added_ban(tmp_path):
    """An added ban is reported, noqa or not, and the pre-existing one stays out."""
    root = _committed(tmp_path, _PREEXISTING)
    (root / "pkg" / "a.py").write_text(_PREEXISTING + "import httpx  # noqa: TID251\n")
    lines = await check_banned_imports(str(root), ["pkg/a.py"], base="HEAD")
    assert len(lines) == 1 and lines[0].startswith("pkg/a.py:5:")


async def test_check_banned_imports_with_base_reports_changed_module_of_multiline_import(tmp_path):
    """Changing only the module line of a multi-line import reports the member flagged on an unchanged line."""
    root = _committed(tmp_path, "from os import (\n    path,\n)\n")
    (root / "pkg" / "a.py").write_text("from requests import (\n    path,\n)\n")
    assert await check_banned_imports(str(root), ["pkg/a.py"], base="HEAD")


async def test_check_banned_imports_with_base_cannot_be_hidden(tmp_path):
    """A new file, a `-diff` attribute and an unknown base all still report the ban."""
    root = _committed(tmp_path, "x = 1\n")
    (root / "pkg" / "b.py").write_text("import requests\n")
    assert await check_banned_imports(str(root), ["pkg/b.py"], base="HEAD")
    (root / ".gitattributes").write_text("*.py -diff\n")
    (root / "pkg" / "a.py").write_text("x = 1\nimport requests\n")
    assert await check_banned_imports(str(root), ["pkg/a.py"], base="HEAD")
    assert await check_banned_imports(str(root), ["pkg/a.py"], base="no-such-ref")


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


# =============================================================================
# <NNN> Path Placeholder Tests (AC 1–6)
# =============================================================================


def test_has_path_placeholder():
    """AC 1: Detect <NNN> token in path."""
    assert has_path_placeholder("migrations/<NNN>_name.sql") is True
    assert has_path_placeholder("migrations/201_name.sql") is False
    assert has_path_placeholder("src/module.py") is False


def test_validate_path_placeholder_valid():
    """AC 1, AC 2: Valid <NNN> placement returns None."""
    # Valid: <NNN> in filename only, once
    assert validate_path_placeholder("migrations/<NNN>_name.sql") is None
    assert validate_path_placeholder("migrations/<NNN>.sql") is None
    assert validate_path_placeholder("migrations/prefix_<NNN>_suffix.sql") is None
    # No <NNN> is also valid
    assert validate_path_placeholder("migrations/201_name.sql") is None


def test_validate_path_placeholder_rejects_directory():
    """AC 2: <NNN> in directory component is rejected."""
    error = validate_path_placeholder("<NNN>/file.sql")
    assert error is not None
    assert "<NNN> in directory component" in error


def test_validate_path_placeholder_rejects_multiple():
    """AC 2: Multiple <NNN> tokens in filename are rejected."""
    error = validate_path_placeholder("migrations/<NNN>_<NNN>.sql")
    assert error is not None
    assert "multiple <NNN> tokens" in error


def test_matches_declared_path_exact():
    """AC 1, AC 4: Exact matches work."""
    assert matches_declared_path("src/module.py", "src/module.py") is True
    assert matches_declared_path("src/module.py", "src/other.py") is False


def test_matches_declared_path_placeholder():
    """AC 1: Placeholder matches ASCII digits."""
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/201_name.sql") is True
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/1_name.sql") is True
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/9999_name.sql") is True


def test_matches_declared_path_wrong_name():
    """AC 1: Wrong name after digits fails."""
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/201_other.sql") is False
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/201_name.txt") is False


def test_matches_declared_path_wrong_directory():
    """AC 1: Different directory fails."""
    assert matches_declared_path("migrations/<NNN>_name.sql", "other/201_name.sql") is False


def test_matches_declared_path_non_digits():
    """AC 2: Non-digits (letters, underscores) are rejected."""
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/abc_name.sql") is False
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/20a_name.sql") is False


def test_matches_declared_path_unicode_digits():
    """AC 2: Unicode digits (Arabic-Indic) are rejected - only ASCII [0-9] allowed."""
    # Arabic-Indic digit ٢ (U+0662)
    assert matches_declared_path("migrations/<NNN>_name.sql", "migrations/٢٠١_name.sql") is False


def test_matches_declared_path_globs_not_wildcards():
    """AC 2: *, ?, [] are not treated as wildcards (re.escape used)."""
    # These should not match because * and ? are escaped
    assert matches_declared_path("migrations/*.sql", "migrations/201.sql") is False
    assert matches_declared_path("migrations/?.sql", "migrations/a.sql") is False


def test_match_declared_paths_basic():
    """AC 1, AC 3: Basic placeholder matching."""
    expected = ["migrations/<NNN>_name.sql"]
    changed = ["migrations/201_name.sql"]
    matched = match_declared_paths(expected, changed)
    assert matched == {"migrations/201_name.sql": "migrations/<NNN>_name.sql"}


def test_match_declared_paths_two_files_one_placeholder():
    """AC 3: Two files for one placeholder fails (1-to-1 matching)."""
    expected = ["migrations/<NNN>_name.sql"]
    changed = ["migrations/201_name.sql", "migrations/202_name.sql"]
    matched = match_declared_paths(expected, changed)
    # Only one should match (first in order)
    assert len(matched) == 1
    # One of them should be in matched
    assert "migrations/201_name.sql" in matched or "migrations/202_name.sql" in matched


def test_match_declared_paths_exact_wins():
    """AC 4: Exact declaration wins over placeholder."""
    expected = ["migrations/201_name.sql", "migrations/<NNN>_other.sql"]
    changed = ["migrations/201_name.sql", "migrations/202_other.sql"]
    matched = match_declared_paths(expected, changed)
    # Exact match should be preserved
    assert matched["migrations/201_name.sql"] == "migrations/201_name.sql"
    # Placeholder should match the other file
    assert matched["migrations/202_other.sql"] == "migrations/<NNN>_other.sql"


def test_match_declared_paths_exact_does_not_consume_placeholder():
    """AC 4: Exact match does not consume placeholder slot."""
    expected = ["migrations/<NNN>_name.sql"]
    changed = ["migrations/201_name.sql"]
    matched = match_declared_paths(expected, changed)
    # The exact file should still match the placeholder
    assert matched == {"migrations/201_name.sql": "migrations/<NNN>_name.sql"}


def test_partition_declared_paths():
    """Partition splits exact and placeholder paths."""
    declared = ["src/a.py", "migrations/<NNN>_x.sql", "tests/test_a.py", "migrations/<NNN>_y.sql"]
    exact, placeholders = partition_declared_paths(declared)
    assert exact == ["src/a.py", "tests/test_a.py"]
    assert placeholders == ["migrations/<NNN>_x.sql", "migrations/<NNN>_y.sql"]


def test_is_declared_path():
    """is_declared_path checks against any declaration."""
    declared = ["src/a.py", "migrations/<NNN>_name.sql"]
    assert is_declared_path("src/a.py", declared) is True
    assert is_declared_path("migrations/201_name.sql", declared) is True
    assert is_declared_path("migrations/202_name.sql", declared) is True
    assert is_declared_path("src/b.py", declared) is False


def test_check_fidelity_with_placeholder():
    """AC 1, AC 6: check_fidelity accepts placeholder matches."""
    r = check_fidelity(["migrations/<NNN>_name.sql"], ["migrations/201_name.sql"])
    assert r.ok is True
    assert r.unexpected == []


def test_check_fidelity_rejects_two_files_one_placeholder():
    """AC 3, AC 6: Two files for one placeholder fails fidelity."""
    r = check_fidelity(["migrations/<NNN>_name.sql"], ["migrations/201_name.sql", "migrations/202_name.sql"])
    assert r.ok is False
    # One of them should be unexpected
    assert len(r.unexpected) == 1


def test_check_fidelity_exact_wins_over_placeholder():
    """AC 4, AC 6: Exact wins, placeholder available for other files."""
    expected = ["migrations/201_name.sql", "migrations/<NNN>_other.sql"]
    changed = ["migrations/201_name.sql", "migrations/202_other.sql"]
    r = check_fidelity(expected, changed)
    assert r.ok is True
    assert r.unexpected == []


def test_check_fidelity_protected_sdd_with_placeholder():
    """AC 5: Protected paths fail even if matched by placeholder."""
    # sdd/tasks/ is protected
    r = check_fidelity(["sdd/tasks/<NNN>.md"], ["sdd/tasks/001.md"])
    assert r.ok is False
    assert r.sdd_touched == ["sdd/tasks/001.md"]


def test_check_fidelity_protected_ledger_with_placeholder():
    """AC 5: sdd/ledger/ is protected."""
    r = check_fidelity(["sdd/ledger/<NNN>.jsonl"], ["sdd/ledger/001.jsonl"])
    assert r.ok is False
    assert r.sdd_touched == ["sdd/ledger/001.jsonl"]


def test_check_fidelity_protected_agent_config_with_placeholder():
    """AC 5: .claude/agents/ is protected."""
    r = check_fidelity([".claude/agents/<NNN>.md"], [".claude/agents/001.md"])
    assert r.ok is False
    assert r.host_protected == [".claude/agents/001.md"]


def test_check_fidelity_non_digits_rejected():
    """AC 2, AC 6: Non-digits are rejected."""
    r = check_fidelity(["migrations/<NNN>_name.sql"], ["migrations/abc_name.sql"])
    assert r.ok is False
    assert r.unexpected == ["migrations/abc_name.sql"]


def test_check_fidelity_unicode_digits_rejected():
    """AC 2, AC 6: Unicode digits are rejected."""
    r = check_fidelity(["migrations/<NNN>_name.sql"], ["migrations/٢٠١_name.sql"])
    assert r.ok is False
    assert r.unexpected == ["migrations/٢٠١_name.sql"]


def test_path_placeholder_token_constant():
    """PATH_PLACEHOLDER_TOKEN is <NNN>."""
    assert PATH_PLACEHOLDER_TOKEN == "<NNN>"


class _TaskBrief(BaseModel):
    task_file: str


class _PlainBrief(BaseModel):
    title: str = "no task file"


def test_task_files_for_brief_reads_declared_paths(tmp_path: Path) -> None:
    """A readable confined brief yields the declared paths, ordered and de-duplicated."""
    (tmp_path / "TASK.md").write_text(SECTION, encoding="utf-8")

    assert task_files_for_brief(_TaskBrief(task_file="TASK.md"), str(tmp_path)) == ["pkg/a.py", "tests/test_a.py"]


def test_task_files_for_brief_failures_return_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Task files for brief failures return empty."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    (checkout / "TASK.md").write_text(SECTION, encoding="utf-8")
    (checkout / "binary.md").write_bytes(b"\xff\xfe\x00")
    outside = tmp_path / "outside.md"
    outside.write_text(SECTION, encoding="utf-8")  # readable and parsable: only confinement can reject it
    (checkout / "alias.md").symlink_to(outside)
    (checkout / "loop.md").symlink_to(checkout / "loop.md")
    monkeypatch.chdir(checkout)  # an empty cwd would otherwise resolve TASK.md here

    assert task_files_for_brief(_PlainBrief(), str(checkout)) == []
    assert task_files_for_brief(_TaskBrief(task_file=""), str(checkout)) == []
    assert task_files_for_brief(_TaskBrief(task_file="TASK.md"), "") == []
    for task_file in ("../outside.md", str(outside), "alias.md", "loop.md", "missing.md", ".", "binary.md", "a\x00b"):
        assert task_files_for_brief(_TaskBrief(task_file=task_file), str(checkout)) == [], task_file
