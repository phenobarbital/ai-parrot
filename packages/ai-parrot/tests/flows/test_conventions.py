"""Loader contract for parrot.flows.conventions (FEAT-553, spec AC-4/AC-14)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

from parrot.flows.conventions import CODER_RULE_NAMES, _glob_match, load_project_conventions

# packages/ai-parrot/tests/flows/test_conventions.py -> packages/ai-parrot/src
_AI_PARROT_SRC = Path(__file__).resolve().parents[2] / "src"


@pytest.fixture
def rules_worktree(tmp_path: Path) -> Path:
    d = tmp_path / ".agent" / "rules"
    d.mkdir(parents=True)
    (d / "codebase-conventions.md").write_text("---\nname: x\n---\nSENTINEL-WORKTREE-RULE\n")
    return tmp_path


def test_conventions_prefer_worktree_copy(rules_worktree):
    out = load_project_conventions(rules_worktree, names=("codebase-conventions",))
    assert "SENTINEL-WORKTREE-RULE" in out and "name: x" not in out


def test_conventions_without_repo_rule_use_neutral_block(tmp_path):
    """A repository without .agent/rules gets the neutral block, never ai-parrot's rules."""
    out = load_project_conventions(tmp_path)
    assert "## Project rule: codebase-conventions" in out
    assert "`.agent/rules/codebase-conventions.md`" in out
    assert "`sdd/CONVENTIONS.md`" in out
    assert "AI-Parrot" not in out
    assert "uv workspace" not in out
    assert out != load_project_conventions(None)


def test_conventions_without_cwd_use_package_copy():
    """No working directory: still the package copy."""
    text = load_project_conventions(None)
    assert "# Codebase conventions" in text
    assert "navigator-api" in text
    assert "<!-- standing:section" not in text


def test_conventions_missing_rule_logs_warning(tmp_path, rules_worktree, caplog):
    """One WARNING for a missing rule; none when the rule exists."""
    empty = tmp_path / "no-rules"
    empty.mkdir()
    with caplog.at_level(logging.WARNING, logger="parrot.flows.conventions"):
        load_project_conventions(empty)
        records = [r for r in caplog.records if r.name == "parrot.flows.conventions"]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        assert ".agent/rules/codebase-conventions.md" in records[0].getMessage()
        caplog.clear()
        load_project_conventions(rules_worktree)
        assert [r for r in caplog.records if r.name == "parrot.flows.conventions"] == []


def test_conventions_strip_frontmatter_and_join():
    # Every name in CODER_RULE_NAMES yields a "## Project rule: <name>" heading
    out = load_project_conventions()
    for name in CODER_RULE_NAMES:
        assert f"## Project rule: {name}" in out
    # Blocks are separated by the separator — one per boundary, none for a single rule
    assert out.count("\n\n---\n\n") == len(CODER_RULE_NAMES) - 1
    # Frontmatter is stripped - "trigger: always_on" should not survive
    assert "trigger: always_on" not in out
    # The single consolidated rule carries every language section
    for section in ("## Python", "## Cython", "## Rust", "## TypeScript + Svelte"):
        assert section in out, section


def test_conventions_reject_unknown_name():
    with pytest.raises(ValueError):
        load_project_conventions(names=("nope",))


def test_conventions_module_is_import_light():
    """`import parrot.flows.conventions` must never pull in `parrot.flows.dev_loop`.

    The subprocess is spawned with a bare environment (no ambient `sys.path`
    manipulation this repo's root `conftest.py` applies in-process for pytest
    runs), so its own `PYTHONPATH` must point at THIS worktree's package
    source explicitly — otherwise, in a multi-worktree shared-venv setup, the
    subprocess can resolve `parrot` via whichever checkout the shared venv's
    editable install happens to point at (which may not have this module at
    all), turning a false ModuleNotFoundError into a spurious test failure
    unrelated to the import-lightness property under test.
    """
    code = "import sys, parrot.flows.conventions; assert 'parrot.flows.dev_loop' not in sys.modules"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_AI_PARROT_SRC), env.get("PYTHONPATH", "")]))
    result = subprocess.run([sys.executable, "-c", code], check=False, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def scoped_rules(rules_worktree: Path) -> Path:
    """Provide marked and unmarked sections in an isolated checkout."""
    rule = rules_worktree / ".agent" / "rules" / "codebase-conventions.md"
    rule.write_text(
        "Introduction\n"
        '<!-- standing:section applies_to="**/*.pyx,**/*.pxd" -->\n'
        "## Cython\nCython rules\n"
        "## General\nGeneral rules\n"
        '<!-- standing:section applies_to="**/*.py" -->\n'
        '<!-- standing:section applies_to="**/*.svelte" -->\n'
        "## Svelte\nSvelte rules\n"
        "## Closing\nClosing rules\n",
        encoding="utf-8",
    )
    return rules_worktree


def test_conventions_markers_always_stripped(scoped_rules: Path) -> None:
    """Markers disappear regardless of whether files are supplied."""
    for selected in (None, [], ["src/App.svelte"]):
        assert "<!-- standing:section" not in load_project_conventions(scoped_rules, files=selected)


def test_conventions_files_drop_unmatched_sections(scoped_rules: Path) -> None:
    """Keep matching and unmarked sections after excluding a Cython section."""
    result = load_project_conventions(scoped_rules, files=["src/App.svelte"])
    assert "Cython" not in result
    for text in ("Introduction", "General rules", "Svelte rules", "Closing rules"):
        assert text in result
    assert "Cython rules" in load_project_conventions(scoped_rules, files=["root.pyx"])


def test_conventions_empty_files_filter_nothing(scoped_rules: Path) -> None:
    """Both empty forms retain every section."""
    result = load_project_conventions(scoped_rules, files=[])
    assert result == load_project_conventions(scoped_rules, files=None)
    assert "Cython rules" in result and "Svelte rules" in result


def test_glob_match_double_star_and_single_star(tmp_path: Path) -> None:
    """Recursive globs include root files while a single star stays in a segment."""
    assert _glob_match("a.py", "**/*.py")
    assert _glob_match("x/y/a.py", "**/*.py")
    assert not _glob_match("x/a.py", "*.py")
    assert _glob_match("a.py", "*.py")
    assert not _glob_match("x/a.pyx", "**/*.py")


def test_conventions_marker_without_heading_keeps_following_section(rules_worktree: Path) -> None:
    """A headingless marked block ends at the next heading, which is unmarked and kept."""
    rule = rules_worktree / ".agent" / "rules" / "codebase-conventions.md"
    rule.write_text(
        '<!-- standing:section applies_to="**/*.pyx" -->\nCython only text\n## General\nGeneral rules\n',
        encoding="utf-8",
    )
    result = load_project_conventions(rules_worktree, files=["a.py"])
    assert "Cython only text" not in result
    assert "General rules" in result
