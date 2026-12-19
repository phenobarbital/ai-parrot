"""FEAT-909 checks for mechanical Lean Review."""

from pathlib import Path
import json
import subprocess

import pytest

from parrot.sdd.cli import VERBS
from parrot.sdd.scripts import check_spec_ladder

LADDER_LINE = (
    "Ladder: reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 0 · est. new LOC 80"
)

_BASE = """# Spec

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none | ~0 |
| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |

Totals: 2 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 0 · est. new LOC ~80

### Module 1: Reused helper

- **Path**: `src/reused.py`

### Module 2: New helper

- **Path**: `src/new.py`

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_new_helper` | M2 | covers the new helper |

## 6. Codebase Contract

Verified: `src/reused.py`.

### Edit Sites

| File | Action |
|---|---|
| `src/reused.py` | MODIFY |
| `src/new.py` | CREATE |

## 7. External Dependencies

None.
"""


def _spec(tmp_path: Path, **overrides: str) -> Path:
    """Write a minimal valid spec with R2 and R7 modules and replace named sections."""
    (tmp_path / "src").mkdir(exist_ok=True)
    (tmp_path / "src/reused.py").write_text("def reused():\n    return 1\n", encoding="utf-8")
    text = _BASE
    for name, value in overrides.items():
        if name == "ladder_rows":
            lines = text.splitlines()
            start = next(i for i, line in enumerate(lines) if line.startswith("| M1:"))
            end = next(i for i, line in enumerate(lines) if line.startswith("Totals:"))
            lines[start:end] = value.splitlines()
            text = "\n".join(lines) + "\n"
        elif name == "totals":
            lines = text.splitlines()
            i = next(i for i, line in enumerate(lines) if line.startswith("Totals:"))
            if value:
                lines[i] = value
            else:
                del lines[i]
            text = "\n".join(lines) + "\n"
        elif name == "modules":
            start = text.index("### Module 1")
            end = text.index("## 4. Test Specification")
            text = text[:start] + value + text[end:]
        elif name == "unit_tests":
            start = text.index("### Unit Tests")
            end = text.index("## 6. Codebase Contract")
            text = text[:start] + value + text[end:]
        elif name == "edit_sites":
            start = text.index("### Edit Sites")
            end = text.index("## 7. External Dependencies")
            text = text[:start] + value + text[end:]
        elif name == "dependencies":
            start = text.index("## 7. External Dependencies")
            text = text[:start] + value
        else:  # pragma: no cover - unknown override is a test bug
            raise KeyError(name)
    spec = tmp_path / "spec.md"
    spec.write_text(text, encoding="utf-8")
    return spec


def _git_repo(root: Path, manifest: str = "") -> None:
    """Make ``root`` a disposable git repository with one tracked manifest."""
    subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
    (root / "pyproject.toml").write_text(manifest or "[project]\nname = 'demo'\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "pyproject.toml"], check=True, capture_output=True)


def _codes(report: check_spec_ladder.LadderReport) -> set[str]:
    return {finding.code for finding in report.findings}


def test_parse_ladder_returns_rows_in_order(tmp_path: Path) -> None:
    """Six cells per row, ids normalized, `~80` → 80."""
    spec = _spec(tmp_path)
    rows = check_spec_ladder.parse_ladder(spec.read_text(encoding="utf-8"))
    assert rows is not None
    assert [row.module for row in rows] == ["M1", "M2"]
    assert rows[0].name == "Reused helper"
    assert rows[0].rung == "R2"
    assert rows[1].est_loc == 80
    assert rows[0].est_loc == 0


def test_parse_ladder_none_without_heading(tmp_path: Path) -> None:
    """No heading → `None`."""
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\nNo ladder here.\n", encoding="utf-8")
    assert check_spec_ladder.parse_ladder(spec.read_text(encoding="utf-8")) is None


def test_parse_ladder_rejects_wrong_column_count(tmp_path: Path) -> None:
    """`ValueError`."""
    spec = _spec(
        tmp_path,
        ladder_rows="| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none |",
    )
    with pytest.raises(ValueError, match="expected 6"):
        check_spec_ladder.parse_ladder(spec.read_text(encoding="utf-8"))


def test_valid_spec_passes_and_prints_ladder_line(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Status `pass`, exit 0, exact `Ladder:` line."""
    _git_repo(tmp_path)
    spec = _spec(tmp_path)
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert f"{spec}: pass — 2 modules, 0 error(s), 0 warning(s)" in out
    assert out.rstrip().endswith(LADDER_LINE)


def test_spec_without_table_is_skipped(tmp_path: Path) -> None:
    """Status `skipped`, exit 0."""
    spec = tmp_path / "spec.md"
    spec.write_text("# Spec\n\nNo ladder here.\n", encoding="utf-8")
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path)]) == 0
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert report.status == "skipped"


def test_malformed_table_is_invalid(tmp_path: Path) -> None:
    """Status `invalid`, exit 2, no traceback."""
    spec = _spec(
        tmp_path,
        ladder_rows="| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none |",
    )
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path)]) == 2
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert report.status == "invalid"
    assert _codes(report) == {"malformed-table"}
    unreadable = tmp_path / "missing.md"
    assert check_spec_ladder.main([str(unreadable), "--root", str(tmp_path)]) == 2
    assert _codes(check_spec_ladder.check_ladder(unreadable, tmp_path)) == {"unreadable-spec"}


def test_coverage_findings(tmp_path: Path) -> None:
    """`module-without-row`, `row-without-module`, `duplicate-row`, `unknown-rung`."""
    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none | ~0 |\n"
            "| M1: Reused helper again | R2 | verified: `src/reused.py:2` | G1 | none | ~0 |\n"
            "| M9: Ghost | R8 | none | G1 | none | ~0 |"
        ),
        totals="Totals: 3 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 0 · new 0 · deferred 0 · est. new LOC ~0",
    )
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert report.status == "fail"
    assert {"module-without-row", "row-without-module", "duplicate-row", "unknown-rung"} <= _codes(report)


def test_reuse_evidence_findings(tmp_path: Path) -> None:
    """`evidence-missing`, `evidence-path-missing`, `evidence-line-out-of-range`, `evidence-not-in-contract`, `single-change-without-edit-site`."""
    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | no citation here | G1 | none | ~0 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |"
        ),
    )
    assert "evidence-missing" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | verified: `src/missing.py:2` | G1 | none | ~0 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |"
        ),
    )
    assert "evidence-path-missing" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | verified: `src/reused.py:2`, `:999` | G1 | none | ~0 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |"
        ),
    )
    assert "evidence-line-out-of-range" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | verified: `src/other.py:1` | G1 | none | ~0 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |"
        ),
    )
    (tmp_path / "src/other.py").write_text("x = 1\n", encoding="utf-8")
    assert "evidence-not-in-contract" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R6 | verified: `src/reused.py:2` | G1 | one-line change | ~1 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file) | G1 | one helper | ~80 |"
        ),
        totals="Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 1 · new 1 · deferred 0 · est. new LOC ~81",
        edit_sites="### Edit Sites\n\n| File | Action |\n|---|---|\n| `src/new.py` | CREATE |\n\n",
    )
    assert "single-change-without-edit-site" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_new_code_needs_proof(tmp_path: Path) -> None:
    """`new-code-without-proof` when either `Does NOT Exist` or `query:` is absent."""
    for reuses in (
        "Nothing covers it: `src/new.py` (query: `ls` -> no such file)",
        "Nothing covers it: Does NOT Exist `src/new.py`",
    ):
        spec = _spec(
            tmp_path,
            ladder_rows=(
                "| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none | ~0 |\n"
                f"| M2: New helper | R7 | {reuses} | G1 | one helper | ~80 |"
            ),
        )
        assert "new-code-without-proof" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_create_row_must_belong_to_new_module(tmp_path: Path) -> None:
    """`create-outside-new-module` for an R2 module and for an unowned path."""
    spec = _spec(
        tmp_path,
        edit_sites=(
            "### Edit Sites\n\n| File | Action |\n|---|---|\n"
            "| `src/reused.py` | CREATE |\n| `src/new.py` | CREATE |\n| `src/orphan.py` | CREATE |\n\n"
        ),
    )
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    findings = [f for f in report.findings if f.code == "create-outside-new-module"]
    assert len(findings) == 2
    assert findings[0].modules == ["M1"]
    assert findings[1].modules == []


def test_dependency_must_be_declared_or_justified(tmp_path: Path) -> None:
    """`undeclared-dependency`; passes when a tracked manifest names it or an R7 row does."""
    deps = (
        "## 7. External Dependencies\n\n### External Dependencies\n\n| Package | Why |\n|---|---|\n| `httpx` | demo |\n"
    )
    _git_repo(tmp_path)
    spec = _spec(tmp_path, dependencies=deps)
    assert "undeclared-dependency" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    _git_repo(tmp_path, manifest="[project]\nname = 'demo'\ndependencies = ['httpx']\n")
    spec = _spec(tmp_path, dependencies=deps)
    assert "undeclared-dependency" not in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    _git_repo(tmp_path)
    spec = _spec(
        tmp_path,
        ladder_rows=(
            "| M1: Reused helper | R2 | verified: `src/reused.py:2` | G1 | none | ~0 |\n"
            "| M2: New helper | R7 | Nothing covers it: Does NOT Exist `src/new.py` (query: `ls` -> no such file); "
            "adds httpx | G1 | one helper | ~80 |"
        ),
        dependencies=deps,
    )
    assert "undeclared-dependency" not in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_manifests_unreadable_is_a_warning(tmp_path: Path) -> None:
    """Outside a git repository L5 is skipped with the warning, exit unaffected."""
    spec = _spec(tmp_path)
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert report.status == "pass"
    findings = [f for f in report.findings if f.code == "manifests-unreadable"]
    assert len(findings) == 1 and findings[0].level == "warning"
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path)]) == 0


def test_test_rows_are_warnings(tmp_path: Path) -> None:
    """`new-code-without-test`, `test-for-reused-code`; exit 0."""
    _git_repo(tmp_path)
    spec = _spec(
        tmp_path,
        unit_tests="### Unit Tests\n\n| Test | Module | Description |\n|---|---|---|\n| `test_reused` | M1 | covers reused |\n\n",
    )
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert report.status == "pass"
    assert {"new-code-without-test", "test-for-reused-code"} <= _codes(report)
    assert all(f.level == "warning" for f in report.findings)
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path)]) == 0


def test_totals_mismatch(tmp_path: Path) -> None:
    """Wrong count, wrong LOC sum and missing line each raise `totals-mismatch`."""
    spec = _spec(
        tmp_path,
        totals="Totals: 3 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 0 · est. new LOC ~80",
    )
    assert "totals-mismatch" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(
        tmp_path,
        totals="Totals: 2 modules — reuse 1 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 0 · est. new LOC ~81",
    )
    assert "totals-mismatch" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))

    spec = _spec(tmp_path, totals="")
    assert "totals-mismatch" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_json_output_is_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`--json` prints `LadderReport.model_dump()`."""
    _git_repo(tmp_path)
    spec = _spec(tmp_path)
    assert check_spec_ladder.main([str(spec), "--root", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    report = check_spec_ladder.check_ladder(spec.resolve(), tmp_path.resolve())
    assert payload == json.loads(json.dumps(report.model_dump()))


def test_cli_dispatches_ladder() -> None:
    """`VERBS["spec"]["ladder"]` resolves to `check_spec_ladder`."""
    module, prefix, _help = VERBS["spec"]["ladder"]
    assert module == "check_spec_ladder"
    assert prefix == ()


def test_sdd_spec_twins_call_the_command() -> None:
    """Both full twins and the codex skill name `parrot sdd spec ladder`."""
    root = Path(__file__).resolve().parents[4]
    for relative in (
        ".claude/commands/sdd-spec.md",
        ".agent/workflows/sdd-spec.md",
        ".agents/skills/sdd-spec/SKILL.md",
    ):
        assert "parrot sdd spec ladder" in (root / relative).read_text(encoding="utf-8"), relative


def test_parse_ladder_keeps_pipes_inside_cells(tmp_path: Path) -> None:
    """An escaped pipe or a pipe inside backticks does not split a cell."""
    spec = _spec(tmp_path, ladder_rows=r"| M1: a \| b | R2 | `x|y` and a \| b | G1 | none | ~0 |")
    rows = check_spec_ladder.parse_ladder(spec.read_text(encoding="utf-8"))
    assert rows is not None
    assert rows[0].name == "a | b"
    assert rows[0].reuses == "`x|y` and a | b"


def test_heading_in_prose_or_fence_is_not_a_table(tmp_path: Path) -> None:
    """A spec that only mentions or quotes the heading stays `skipped`."""
    spec = tmp_path / "spec.md"
    spec.write_text(
        "Adds a `#### Necessity Ladder` table.\n\n```markdown\n#### Necessity Ladder\n| a |\n```\n",
        encoding="utf-8",
    )
    assert check_spec_ladder.check_ladder(spec, tmp_path).status == "skipped"


def test_unusable_inputs_never_traceback(tmp_path: Path) -> None:
    """A file as `--root`, an over-long path, a symlink loop and huge numbers all stay findings or exit 2."""
    spec = _spec(tmp_path)
    with pytest.raises(SystemExit) as excinfo:
        check_spec_ladder.main([str(spec), "--root", str(spec)])
    assert excinfo.value.code == 2
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    huge = "9" * 5000
    for citation in (f"src/{'a' * 300}.py:1", "loop/x.py:1", f"src/reused.py:{huge}"):
        spec = _spec(tmp_path, ladder_rows=f"| M1: a | R2 | `{citation}` | G1 | none | ~0 |")
        assert check_spec_ladder.check_ladder(spec, tmp_path).status == "fail"
    spec = _spec(tmp_path, totals=f"Totals: 2 modules — reuse {huge}")
    assert "totals-mismatch" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_comment_between_rows_keeps_the_table(tmp_path: Path) -> None:
    """An HTML comment line inside the table does not end it."""
    spec = _spec(tmp_path)
    text = spec.read_text(encoding="utf-8").replace("| M2: New helper", "<!-- note -->\n| M2: New helper")
    rows = check_spec_ladder.parse_ladder(text)
    assert rows is not None
    assert [row.module for row in rows] == ["M1", "M2"]


def test_inline_triple_backticks_do_not_open_a_fence(tmp_path: Path) -> None:
    """A prose line starting with inline triple backticks does not hide the ladder."""
    spec = _spec(tmp_path)
    spec.write_text("```ask()``` is the entry point.\n" + spec.read_text(encoding="utf-8"), encoding="utf-8")
    assert check_spec_ladder.check_ladder(spec, tmp_path).rows


def test_contract_match_is_a_whole_path(tmp_path: Path) -> None:
    """A longer path containing the cited one does not satisfy the §6 check."""
    spec = _spec(tmp_path, edit_sites="### Edit Sites\n\n| File | Action |\n|---|---|\n| `src/new.py` | CREATE |\n\n")
    text = spec.read_text(encoding="utf-8").replace("Verified: `src/reused.py`.", "Verified: `othersrc/reused.pyi`.")
    spec.write_text(text, encoding="utf-8")
    assert "evidence-not-in-contract" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


@pytest.mark.parametrize("action", ["**CREATE**", "M1 CREATE", "CREATE (new)"])
def test_decorated_create_action_is_still_checked(tmp_path: Path, action: str) -> None:
    """A module id, emphasis or note in the Action cell does not hide a CREATE row."""
    spec = _spec(
        tmp_path, edit_sites=f"### Edit Sites\n\n| File | Action |\n|---|---|\n| `src/orphan.py` | {action} |\n\n"
    )
    assert "create-outside-new-module" in _codes(check_spec_ladder.check_ladder(spec, tmp_path))


def test_module_heading_note_and_wrapped_path_bullet(tmp_path: Path) -> None:
    """`Module N (note):` is read, a wrapped Path bullet is whole, and an empty one borrows nothing."""
    modules = (
        "### Module 1 (Phase 3): Reused helper\n\n- **Path**:\n- **Responsibility**: replaces `old.py`\n\n"
        "### Module 2: New helper\n\n- **Path**: `src/first.py`,\n  `src/new.py`\n\n"
    )
    spec = _spec(tmp_path, modules=modules)
    report = check_spec_ladder.check_ladder(spec, tmp_path)
    assert not {"row-without-module", "create-outside-new-module"} & _codes(report)
    assert check_spec_ladder._read_modules(modules)["M1"] == []
