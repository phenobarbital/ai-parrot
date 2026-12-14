"""Engine-owned per-task lint pass (ruff --fix + formatter at the merge boundary)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine
from parrot.flows.dev_loop.sdd_coder.lint import (
    _JOURNAL_NAME,
    _apply_scoped_fixes,
    _blob_id,
    _changes_within_scope,
    _git_dir,
    _lint_deadline,
    _ruff_config,
    _write_journal,
    detect_formatter,
    parse_unified_hunks,
    resolve_bin,
    run_lint_pass,
)
from parrot.flows.dev_loop.sdd_coder.models import LintConfig, LintReport, RosterConfig, RosterSeat

pytestmark = pytest.mark.skipif(resolve_bin("ruff") is None, reason="ruff not installed")


async def _git(*args: str, cwd: Path) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(), err.decode()


async def _write_and_commit(repo: Path, filename: str, content: str, message: str) -> None:
    path = repo / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    assert (await _git("add", filename, cwd=repo))[0] == 0
    rc, _out, err = await _git("commit", "-m", message, cwd=repo)
    assert rc == 0, err


_RUFF_CFG = '[lint]\nselect = ["F401", "E9", "F63", "F7", "F82"]\n[format]\nquote-style = "double"\n'


def test_detect_formatter(tmp_path):
    assert detect_formatter(str(tmp_path), "auto") == "none"
    (tmp_path / "ruff.toml").write_text(_RUFF_CFG)
    assert detect_formatter(str(tmp_path), "auto") == "ruff"
    (tmp_path / "pyproject.toml").write_text("[tool.black]\nline-length = 120\n")
    assert detect_formatter(str(tmp_path), "auto") == "black"
    assert detect_formatter(str(tmp_path), "none") == "none"


async def test_lint_pass_no_python_files(tmp_path):
    report = await run_lint_pass(str(tmp_path), ["README.md"], config=LintConfig(), commit_message="x")
    assert report.commit == "" and report.errors == [] and report.residual_count == 0


async def test_merge_autofixes_formats_and_commits(git_sandbox_feature, noop_probe):
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    await _write_and_commit(worktree, "ruff.toml", _RUFF_CFG, "ruff config")
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")]),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0001")
    await _write_and_commit(Path(prep.worktree_path), "pkg/t1.py", "import os\nx = {'a':1}\n", "implement TASK-0001")

    result = await engine.merge("demo", str(worktree), "TASK-0001")

    assert result.outcome == "merged"
    assert result.lint is not None
    assert result.lint.formatter == "ruff"
    assert result.lint.fixed_files == ["pkg/t1.py"] and result.lint.commit
    assert result.lint.errors == [] and result.lint.residual_count == 1
    assert any(r.startswith("pkg/t1.py:1:") and "F401" in r for r in result.lint.residual)
    assert (worktree / "pkg/t1.py").read_text() == 'import os\n\nx = {"a": 1}\n'
    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=worktree)
    assert "TASK-0001 — engine lint autofix" in log
    assert (await _git("status", "--porcelain", cwd=worktree))[1].strip() == ""


async def test_merge_reports_correctness_errors_without_blocking(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, base_path, _index_path = git_sandbox_feature
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], lint=LintConfig(formatter="none")),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0002")
    await _write_and_commit(Path(prep.worktree_path), "pkg/t2.py", "print(undefined_name)\n", "implement TASK-0002")

    result = await engine.merge("demo", str(worktree), "TASK-0002")

    assert result.outcome == "merged"
    assert result.lint is not None and result.lint.commit == ""
    assert any("F821" in e and e.startswith("pkg/t2.py:1:") for e in result.lint.errors)
    assert all("F821" not in r for r in result.lint.residual)


async def test_merge_with_autofix_disabled_leaves_branch_untouched(git_sandbox_feature, noop_probe):
    worktree, feature_branch, base_path, _index_path = git_sandbox_feature
    await _write_and_commit(worktree, "ruff.toml", _RUFF_CFG, "ruff config")
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], lint=LintConfig(autofix=False)),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), "TASK-0003")
    await _write_and_commit(Path(prep.worktree_path), "pkg/t3.py", "import os\n", "implement TASK-0003")

    result = await engine.merge("demo", str(worktree), "TASK-0003")

    assert result.outcome == "merged" and result.lint is not None
    assert result.lint.commit == "" and result.lint.residual_count == 1
    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=worktree)
    assert "engine lint autofix" not in log


# --- FEAT-702: formatter scoped to the task's changed lines --------------------------------

_UNCLEAN_BASE = "y = {'b':2}\n"
_UNCLEAN_ADDED = "x = {'a':1}\n"


def test_parse_unified_hunks():
    diff = "@@ -1,0 +2,3 @@\n+a\n+b\n+c\n@@ -5 +5 @@\n-x\n+y\n@@ -7,2 +7,0 @@\n-p\n-q\n"
    assert parse_unified_hunks(diff) == [(2, 4), (5, 5)]
    assert parse_unified_hunks("") == []


_MODIFY_TASK = """# TASK-0006: Append to an existing file

**Feature**: FEAT-549 — demo
**Status**: pending
**Depends-on**: none

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `pkg/base.py` | MODIFY | append one line |

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "pkg/base.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Acceptance Criteria

- [ ] Line appended
"""


async def _merge_unclean_base_with_appended_line(git_sandbox_feature, noop_probe, lint: LintConfig):
    """Commit an unclean base file on the feature branch; a MODIFY task appends one unclean line; merge.

    The sandbox's stock tasks are all CREATE-shaped, so a sixth MODIFY task is added to the
    index (the planner routes a CREATE whose target already exists away from the native seat).
    """
    worktree, feature_branch, base_path, index_path = git_sandbox_feature
    filename, task_id = "pkg/base.py", "TASK-0006"
    await _write_and_commit(worktree, "ruff.toml", _RUFF_CFG, "ruff config")
    await _write_and_commit(worktree, filename, _UNCLEAN_BASE, "unclean base file")
    await _write_and_commit(worktree, f"sdd/tasks/active/{task_id}-demo.md", _MODIFY_TASK, f"add {task_id}")
    index = json.loads(index_path.read_text())
    index["tasks"].append(
        {
            "id": task_id,
            "feature_id": index["feature_id"],
            "feature": index["feature"],
            "status": "pending",
            "depends_on": [],
            "file": f"sdd/tasks/active/{task_id}-demo.md",
        }
    )
    await _write_and_commit(
        worktree, str(index_path.relative_to(worktree)), json.dumps(index, indent=2) + "\n", f"index {task_id}"
    )
    engine = SddCoderEngine(
        roster=RosterConfig(seats=[RosterSeat(label="h", kind="native")], lint=lint),
        probe=noop_probe,
        worktree_base_path=str(base_path),
    )
    prep = await engine.prepare_native("demo", str(worktree), task_id)
    await _write_and_commit(Path(prep.worktree_path), filename, _UNCLEAN_BASE + _UNCLEAN_ADDED, f"implement {task_id}")
    result = await engine.merge("demo", str(worktree), task_id)
    assert result.outcome == "merged", result.diagnostics
    assert result.lint is not None
    return worktree, feature_branch, filename, result


async def test_merge_formats_only_changed_lines(git_sandbox_feature, noop_probe):
    worktree, feature_branch, filename, result = await _merge_unclean_base_with_appended_line(
        git_sandbox_feature, noop_probe, LintConfig()
    )

    assert result.lint.formatter == "ruff"
    assert result.lint.fixed_files == [filename] and result.lint.commit
    assert result.lint.tool_error == ""
    # The task's line is formatted; the untouched unclean base line is left alone.
    assert (worktree / filename).read_text() == _UNCLEAN_BASE + 'x = {"a": 1}\n'
    _rc, log, _err = await _git("log", "--oneline", feature_branch, cwd=worktree)
    assert "TASK-0006 — engine lint autofix" in log
    assert (await _git("status", "--porcelain", cwd=worktree))[1].strip() == ""


async def test_merge_format_scope_file_reformats_whole_file(git_sandbox_feature, noop_probe):
    worktree, _feature_branch, filename, result = await _merge_unclean_base_with_appended_line(
        git_sandbox_feature, noop_probe, LintConfig(format_scope="file")
    )

    assert result.lint.fixed_files == [filename] and result.lint.commit
    assert (worktree / filename).read_text() == 'y = {"b": 2}\nx = {"a": 1}\n'


async def _repo_with_unclean_base(tmp_path: Path, config_name: str, config_text: str) -> tuple[Path, str]:
    """A throwaway repo: formatter config + an unclean ``t.py`` at the base, one unclean line appended on HEAD."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    await _write_and_commit(repo, config_name, config_text, "formatter config")
    await _write_and_commit(repo, "t.py", _UNCLEAN_BASE, "unclean base")
    _rc, base_sha, _err = await _git("rev-parse", "HEAD", cwd=repo)
    await _write_and_commit(repo, "t.py", _UNCLEAN_BASE + _UNCLEAN_ADDED, "append a line")
    return repo, base_sha.strip()


@pytest.mark.skipif(resolve_bin("black") is None, reason="black not installed")
async def test_black_formats_only_changed_lines(tmp_path):
    repo, base_sha = await _repo_with_unclean_base(tmp_path, "pyproject.toml", "[tool.black]\nline-length = 120\n")

    report = await run_lint_pass(str(repo), ["t.py"], config=LintConfig(), commit_message="style", diff_base=base_sha)

    assert report.formatter == "black"
    assert report.fixed_files == ["t.py"] and report.commit and report.tool_error == "", report
    assert (repo / "t.py").read_text() == _UNCLEAN_BASE + 'x = {"a": 1}\n'


async def test_unusable_diff_base_authorizes_no_writes(tmp_path: Path) -> None:
    repo, _base_sha = await _repo_with_unclean_base(tmp_path, "ruff.toml", _RUFF_CFG)
    before = (repo / "t.py").read_bytes()
    head = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()

    report = await run_lint_pass(
        str(repo), ["t.py"], config=LintConfig(), commit_message="style", diff_base="not-a-ref"
    )

    assert report.fixed_files == [] and report.commit == ""
    assert any("scope_unavailable" in reason for reason in report.skipped)
    assert (repo / "t.py").read_bytes() == before
    assert (await _git("rev-parse", "HEAD", cwd=repo))[1].strip() == head
    assert (await _git("status", "--porcelain", cwd=repo))[1] == ""


def _real_findings(tmp_path: Path, source: str, rules: str, extra: str = "") -> list[dict]:
    """Findings produced by the installed Ruff (real JSON shape), written without newline translation."""
    import subprocess

    work = tmp_path / "ruff-probe"
    work.mkdir(exist_ok=True)
    (work / "a.py").write_bytes(source.encode("utf-8"))
    (work / "ruff.toml").write_text(f'{extra}\n[lint]\nselect = ["{rules}"]\n')
    proc = subprocess.run(
        [resolve_bin("ruff"), "check", "--no-fix", "--output-format", "json", "--config", "ruff.toml", "a.py"],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )
    return json.loads(proc.stdout or "[]")


def _edit(content: str, start: tuple[int, int], end: tuple[int, int]) -> dict:
    return {
        "content": content,
        "location": {"row": start[0], "column": start[1]},
        "end_location": {"row": end[0], "column": end[1]},
    }


def _fix(*edits: dict, applicability: str = "safe", code: str = "X1") -> dict:
    return {"code": code, "fix": {"applicability": applicability, "message": "m", "edits": list(edits)}}


_UTC_SOURCE = 'import datetime\nx = datetime.timezone.utc\nu = "é"; v = datetime.timezone.utc\n'


def test_scoped_fix_group_is_atomic(tmp_path: Path) -> None:
    """One external import edit rejects the whole fix, not an independent fix."""
    findings = _real_findings(tmp_path, _UTC_SOURCE, "UP017", 'target-version = "py312"')
    assert len(findings) == 2 and all(len(f["fix"]["edits"]) == 2 for f in findings)

    # Both fixes also rewrite line 1 (`import datetime`), which is outside the owned line 2.
    candidate, skips = _apply_scoped_fixes(_UTC_SOURCE, findings, [(2, 2)])
    assert candidate == _UTC_SOURCE
    assert len(skips) == 2 and all(s.startswith("out_of_scope") for s in skips)

    # With line 1 owned too, the first fix applies; the second overlaps its import edit.
    candidate, skips = _apply_scoped_fixes(_UTC_SOURCE, findings, [(1, 3)])
    assert candidate == 'import datetime\nx = datetime.UTC\nu = "é"; v = datetime.timezone.utc\n'
    assert len(skips) == 1 and skips[0].startswith("conflicting_fixes")


def test_independent_in_scope_fix_survives(tmp_path: Path) -> None:
    source = "from typing import List\ndef f(x: List[int]): ...\ndef g(y: List[str]): ...\n"
    findings = _real_findings(tmp_path, source, "UP006")
    assert len(findings) == 2
    candidate, skips = _apply_scoped_fixes(source, findings, [(3, 3)])
    assert candidate == "from typing import List\ndef f(x: List[int]): ...\ndef g(y: list[str]): ...\n"
    assert len(skips) == 1 and skips[0].startswith("out_of_scope")


def test_unicode_columns_are_characters_and_bytes_are_kept(tmp_path: Path) -> None:
    """Ruff columns count characters; Unicode before the edit must not shift it."""
    findings = _real_findings(tmp_path, _UTC_SOURCE, "UP017", 'target-version = "py312"')
    candidate, _skips = _apply_scoped_fixes(_UTC_SOURCE, findings[1:], [(1, 3)])
    assert candidate == 'import datetime\nx = datetime.timezone.utc\nu = "é"; v = datetime.UTC\n'


_FOUR = "one\ntwo\nthree\nfour\n"


@pytest.mark.parametrize(
    ("source", "finding", "ranges", "expected"),
    [
        # Exclusive end: (2,1)-(3,1) removes line 2 only; it does not consume line 3.
        (_FOUR, _fix(_edit("", (2, 1), (3, 1))), [(2, 2)], "one\nthree\nfour\n"),
        (_FOUR, _fix(_edit("", (2, 1), (3, 1))), [(3, 3)], _FOUR),
        # Starting mid-line and ending at column 1 joins the next line: both must be owned.
        (_FOUR, _fix(_edit("", (2, 2), (3, 1))), [(2, 2)], _FOUR),
        (_FOUR, _fix(_edit("", (2, 2), (3, 1))), [(2, 3)], "one\ntthree\nfour\n"),
        # Zero-width insertion inside a line belongs to that line.
        (_FOUR, _fix(_edit("X", (2, 3), (2, 3))), [(2, 2)], "one\ntwXo\nthree\nfour\n"),
        (_FOUR, _fix(_edit("X", (2, 3), (2, 3))), [(3, 3)], _FOUR),
        # Insertion on a boundary needs both neighbours; one side is ambiguous.
        (_FOUR, _fix(_edit("X\n", (2, 1), (2, 1))), [(2, 2)], _FOUR),
        (_FOUR, _fix(_edit("X\n", (2, 1), (2, 1))), [(1, 2)], "one\nX\ntwo\nthree\nfour\n"),
        # File start and EOF have a single neighbour.
        (_FOUR, _fix(_edit("X\n", (1, 1), (1, 1))), [(1, 1)], "X\n" + _FOUR),
        (_FOUR, _fix(_edit("X\n", (5, 1), (5, 1))), [(4, 4)], _FOUR + "X\n"),
        (_FOUR, _fix(_edit("X\n", (5, 1), (5, 1))), [(3, 3)], _FOUR),
        # Explicit full-file scope vs none.
        (_FOUR, _fix(_edit("X", (3, 1), (3, 2))), None, "one\ntwo\nXhree\nfour\n"),
        (_FOUR, _fix(_edit("X", (3, 1), (3, 2))), [], _FOUR),
        # CRLF and a missing final newline are preserved byte for byte.
        ("a\r\nbb\r\nccc", _fix(_edit("X", (2, 2), (2, 3))), [(2, 2)], "a\r\nbX\r\nccc"),
        ("a\r\nbb\r\nccc", _fix(_edit("Z", (3, 3), (3, 4))), [(3, 3)], "a\r\nbb\r\ncc" + "Z"),
        # Unicode content in untouched lines.
        ("é\nñ\nü\n", _fix(_edit("n", (2, 1), (2, 2))), [(2, 2)], "é\nn\nü\n"),
    ],
)
def test_scope_preserves_original_bytes(source: str, finding: dict, ranges, expected: str) -> None:
    """Unicode, CRLF and no-final-newline retain untouched original content."""
    candidate, _skips = _apply_scoped_fixes(source, [finding], ranges)
    assert candidate == expected


def test_unsafe_malformed_and_invalid_fixes_are_never_applied() -> None:
    source = _FOUR
    unsafe = _fix(_edit("X", (1, 1), (1, 2)), applicability="unsafe")
    display = _fix(_edit("X", (1, 1), (1, 2)), applicability="display_only")
    no_fix = {"code": "E1", "fix": None}
    candidate, skips = _apply_scoped_fixes(source, [unsafe, display, no_fix], None)
    assert candidate == source and skips == []

    bad_findings = [
        _fix(_edit("X", (9, 1), (9, 2))),  # row outside the file
        _fix(_edit("X", (1, 9), (1, 10))),  # column beyond the line
        _fix(_edit("X", (2, 1), (1, 1))),  # ends before it starts
        {"code": "E1", "fix": {"applicability": "safe", "edits": []}},
        {"code": "E1", "fix": {"applicability": "safe", "edits": [{"content": 1}]}},
        {"code": "E1", "fix": "nope"},
        "not-a-dict",
    ]
    candidate, skips = _apply_scoped_fixes(source, bad_findings, None)
    assert candidate == source
    assert [s.split()[0] for s in skips] == [
        "unsupported_file",
        "unsupported_file",
        "unsupported_file",
        "tool_failed",
        "tool_failed",
        "tool_failed",
        "tool_failed",
    ]


def test_overlapping_and_internally_conflicting_groups_are_rejected() -> None:
    first = _fix(_edit("AA", (1, 1), (1, 3)), code="R1")
    second = _fix(_edit("BB", (1, 2), (1, 4)), code="R2")
    disjoint = _fix(_edit("CC", (3, 1), (3, 3)), code="R3")
    candidate, skips = _apply_scoped_fixes(_FOUR, [second, first, disjoint], None)
    assert candidate == "AAe\ntwo\nCCree\nfour\n"
    assert len(skips) == 1 and skips[0].startswith("conflicting_fixes R2")

    internal = _fix(_edit("A", (1, 1), (1, 3)), _edit("B", (1, 2), (1, 3)))
    candidate, skips = _apply_scoped_fixes(_FOUR, [internal], None)
    assert candidate == _FOUR and skips and skips[0].startswith("conflicting_fixes")


def test_changes_within_scope_validates_original_side_ranges() -> None:
    before = "a\nb\nc\nd\n"
    assert _changes_within_scope(before, before, [])
    assert _changes_within_scope(before, "a\nB\nc\nd\n", [(2, 2)])
    assert not _changes_within_scope(before, "a\nB\nc\nd\n", [(3, 3)])
    assert not _changes_within_scope(before, "a\nB\nC\nd\n", [(2, 2)])
    assert not _changes_within_scope(before, "a\nB\nc\nd\n", [])
    assert _changes_within_scope(before, "x\ny\nz\nw\n", None)
    # deletions of untouched lines
    assert _changes_within_scope(before, "a\nc\nd\n", [(2, 2)])
    assert not _changes_within_scope(before, "a\nb\nd\n", [(2, 2)])
    # insertion: boundary neighbours must both be owned
    assert _changes_within_scope(before, "a\nb\nNEW\nc\nd\n", [(2, 3)])
    assert not _changes_within_scope(before, "a\nb\nNEW\nc\nd\n", [(2, 2)])
    assert _changes_within_scope(before, before + "e\n", [(4, 4)])
    assert not _changes_within_scope(before, "NEW\n" + before, [(2, 4)])
    assert not _changes_within_scope("", "x\n", [(1, 1)])
    # malformed ranges authorize nothing
    assert not _changes_within_scope(before, "a\nB\nc\nd\n", [("2", 2)])  # type: ignore[list-item]


def test_changes_within_scope_sees_terminator_and_unicode_changes() -> None:
    assert not _changes_within_scope("a\r\nb\r\n", "a\nb\n", [(1, 1)])  # CRLF -> LF touches line 2
    assert _changes_within_scope("a\r\nb\r\n", "a\nb\n", [(1, 2)])
    assert not _changes_within_scope("a\nb", "a\nb\n", [(1, 1)])  # added final newline modifies line 2
    assert _changes_within_scope("a\nb", "a\nb\n", [(2, 2)])
    assert _changes_within_scope("é\nñ\n", "é\nn\n", [(2, 2)])
    assert not _changes_within_scope("é\nñ\n", "e\nñ\n", [(2, 2)])


def test_ruff_config_precedence_and_extend(tmp_path: Path) -> None:
    """Nearest declared local configuration wins and unsafe chains fail closed."""
    root = tmp_path / "repo"
    (root / "pkg" / "sub").mkdir(parents=True)
    (tmp_path / "ruff.toml").write_text("[lint]\nselect = ['E']\n")  # above the checkout: never used

    # nothing declared anywhere inside the checkout -> not configured, never the parent's file
    assert _ruff_config(str(root), "pkg/sub/a.py") == (None, "")

    # a pyproject without [tool.ruff] does not stop the upward search
    (root / "pyproject.toml").write_text("[tool.ruff.lint]\nselect = ['F']\n")
    (root / "pkg" / "pyproject.toml").write_text("[project]\nname = 'x'\n")
    assert _ruff_config(str(root), "pkg/sub/a.py") == (str(root / "pyproject.toml"), "")

    # precedence inside one directory: .ruff.toml > ruff.toml > pyproject.toml
    (root / "ruff.toml").write_text("[lint]\nselect = ['W']\n")
    assert _ruff_config(str(root), "pkg/sub/a.py")[0] == str(root / "ruff.toml")
    (root / ".ruff.toml").write_text("[lint]\nselect = ['B']\n")
    assert _ruff_config(str(root), "pkg/sub/a.py")[0] == str(root / ".ruff.toml")

    # a nearer nested configuration wins
    (root / "pkg" / "sub" / "ruff.toml").write_text("[lint]\nselect = ['I']\n")
    assert _ruff_config(str(root), "pkg/sub/a.py")[0] == str(root / "pkg" / "sub" / "ruff.toml")
    assert _ruff_config(str(root), "pkg/b.py")[0] == str(root / ".ruff.toml")

    # safe local extend chain
    (root / "base.toml").write_text("[lint]\nselect = ['E']\n")
    (root / "pkg" / "sub" / "ruff.toml").write_text("extend = '../../base.toml'\n")
    assert _ruff_config(str(root), "pkg/sub/a.py")[0] == str(root / "pkg" / "sub" / "ruff.toml")


def test_ruff_config_rejects_unsafe_configuration(tmp_path: Path) -> None:
    def fresh(name: str) -> Path:
        repo = tmp_path / name
        repo.mkdir()
        return repo

    # malformed
    repo = fresh("malformed")
    (repo / "ruff.toml").write_text("this is [not toml")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and error

    # malformed pyproject: cannot prove there is no table, so fail closed
    repo = fresh("bad-pyproject")
    (repo / "pyproject.toml").write_text("[tool.ruff\n")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and error

    # [tool.ruff] that is not a table
    repo = fresh("not-table")
    (repo / "pyproject.toml").write_text("[tool]\nruff = 3\n")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and error

    # cycle
    repo = fresh("cycle")
    (repo / "ruff.toml").write_text("extend = 'other.toml'\n")
    (repo / "other.toml").write_text("extend = 'ruff.toml'\n")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and "cyclic" in error

    # extend outside the checkout
    repo = fresh("outside")
    (tmp_path / "shared.toml").write_text("[lint]\nselect = ['E']\n")
    (repo / "ruff.toml").write_text("extend = '../shared.toml'\n")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and "outside" in error

    # missing extend target and non-string extend
    repo = fresh("missing")
    (repo / "ruff.toml").write_text("extend = 'nope.toml'\n")
    assert _ruff_config(str(repo), "a.py")[0] is None
    (repo / "ruff.toml").write_text("extend = 3\n")
    assert _ruff_config(str(repo), "a.py")[0] is None

    # symlinked configuration and symlinked extend target escaping the checkout
    repo = fresh("symlink")
    (repo / "ruff.toml").symlink_to(tmp_path / "shared.toml")
    path, error = _ruff_config(str(repo), "a.py")
    assert path is None and "outside" in error
    repo = fresh("symlink-extend")
    (repo / "link.toml").symlink_to(tmp_path / "shared.toml")
    (repo / "ruff.toml").write_text("extend = 'link.toml'\n")
    assert _ruff_config(str(repo), "a.py")[0] is None

    # a source path escaping the checkout
    repo = fresh("traversal")
    (repo / "ruff.toml").write_text("[lint]\nselect = ['E']\n")
    assert _ruff_config(str(repo), "../x.py")[0] is None
    assert _ruff_config(str(repo), str(tmp_path / "x.py"))[0] is None


def test_lint_report_skipped_defaults_are_independent() -> None:
    """Each report has a separate empty skip list and preserves old fields."""
    first, second = LintReport(), LintReport()
    first.skipped.append("a.py: out_of_scope x")
    assert second.skipped == [] and first.skipped == ["a.py: out_of_scope x"]
    dumped = LintReport(formatter="black", fixed_files=["a.py"], commit="abc", tool_error="e").model_dump()
    assert dumped == {
        "formatter": "black",
        "fixed_files": ["a.py"],
        "commit": "abc",
        "errors": [],
        "residual_count": 0,
        "residual": [],
        "tool_error": "e",
        "skipped": [],
    }
    assert LintReport.model_validate({"formatter": "none"}).skipped == []
    config = LintConfig()
    assert (config.autofix, config.formatter, config.format_scope) == (True, "auto", "changed-lines")
    assert config.error_select == ["E9", "F63", "F7", "F82"] and config.autofix_unfixable == ["F401"]


async def test_file_added_by_the_task_is_formatted_whole(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    await _write_and_commit(repo, "ruff.toml", _RUFF_CFG, "formatter config")
    _rc, base_sha, _err = await _git("rev-parse", "HEAD", cwd=repo)
    await _write_and_commit(repo, "new.py", _UNCLEAN_BASE + _UNCLEAN_ADDED, "add a file")

    report = await run_lint_pass(
        str(repo), ["new.py"], config=LintConfig(), commit_message="style", diff_base=base_sha.strip()
    )

    assert report.fixed_files == ["new.py"] and report.tool_error == ""
    assert (repo / "new.py").read_text() == 'y = {"b": 2}\nx = {"a": 1}\n'


# --- FEAT-946: the autofix never applies F401 (intentional re-exports survive) -------------


async def _repo_with_python_file(tmp_path: Path, ruff_cfg: str, content: str) -> Path:
    """A throwaway repo whose HEAD commits ``ruff.toml`` and ``t.py`` with ``content``."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    await _write_and_commit(repo, "ruff.toml", ruff_cfg, "ruff config")
    await _write_and_commit(repo, "t.py", content, "add t.py")
    return repo


def test_lint_config_autofix_unfixable_default():
    assert LintConfig().autofix_unfixable == ["F401"]


async def test_autofix_keeps_unused_import_and_reports_it(tmp_path):
    repo = await _repo_with_python_file(tmp_path, _RUFF_CFG, "from os import path\nx = {'a':1}\n")

    report = await run_lint_pass(str(repo), ["t.py"], config=LintConfig(format_scope="file"), commit_message="style")

    # The re-export-shaped import survives; formatting (incl. the blank line after imports) is committed.
    assert (repo / "t.py").read_text() == 'from os import path\n\nx = {"a": 1}\n'
    assert report.fixed_files == ["t.py"] and report.commit and report.tool_error == ""
    assert report.errors == []
    assert any(r.startswith("t.py:1:") and "F401" in r for r in report.residual)


async def test_autofix_unfixable_empty_restores_removal(tmp_path):
    repo = await _repo_with_python_file(tmp_path, _RUFF_CFG, "from os import path\nx = {'a':1}\n")

    report = await run_lint_pass(
        str(repo),
        ["t.py"],
        config=LintConfig(autofix_unfixable=[], format_scope="file"),
        commit_message="style",
    )

    assert (repo / "t.py").read_text() == 'x = {"a": 1}\n'
    assert report.commit and report.tool_error == ""
    assert not any("F401" in r for r in report.residual)


async def test_autofix_unfixable_keeps_repo_unfixable(tmp_path):
    # No [format] table: detect_formatter() returns "none", so only `ruff check --fix` can touch t.py.
    cfg = '[lint]\nselect = ["F401", "F541"]\nunfixable = ["F541"]\n'
    content = 'from os import path\ny = f"a"\n'
    repo = await _repo_with_python_file(tmp_path, cfg, content)

    report = await run_lint_pass(str(repo), ["t.py"], config=LintConfig(format_scope="file"), commit_message="style")

    # `--unfixable F401` adds to the repo's `unfixable = ["F541"]`; it never re-enables the F541 fix.
    assert (repo / "t.py").read_text() == content
    assert report.formatter == "none" and report.commit == "" and report.tool_error == ""
    assert {r.split(": ")[1].split(" ")[0] for r in report.residual} == {"F401", "F541"}


async def test_autofix_unknown_unfixable_code_is_reported(tmp_path):
    repo = await _repo_with_python_file(tmp_path, _RUFF_CFG, "from os import path\nx = {'a':1}\n")

    report = await run_lint_pass(
        str(repo),
        ["t.py"],
        config=LintConfig(autofix_unfixable=["BOGUS"], format_scope="file"),
        commit_message="style",
    )

    # ruff rejects the selector and fixes nothing: the pass records it instead of reporting a clean run.
    assert "ruff exit 2" in report.tool_error
    assert "from os import path" in (repo / "t.py").read_text()
    assert any(r.startswith("t.py:1:") and "F401" in r for r in report.residual)


# --- FEAT-1025: immutable delivery scope and exact-path transaction -------------------------


async def test_lint_pass_preserves_unrelated_original_bytes(tmp_path: Path) -> None:
    """A task-owned annotation changes while old import/datetime bytes remain exact."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    cfg = 'target-version = "py312"\n[lint]\nselect = ["UP006", "UP017", "I"]\n'
    await _write_and_commit(repo, "ruff.toml", cfg, "ruff config")
    old = "from typing import List\nimport datetime\n\nold = datetime.timezone.utc\nvalue: List[int] = []\n"
    await _write_and_commit(repo, "t.py", old, "old source")
    base = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    changed = old.replace("value: List[int]", "value: List[str]")
    await _write_and_commit(repo, "t.py", changed, "task annotation")

    report = await run_lint_pass(
        str(repo), ["t.py"], config=LintConfig(formatter="none"), commit_message="style", diff_base=base
    )

    assert (repo / "t.py").read_text() == changed.replace("List[str]", "list[str]")
    assert "from typing import List\nimport datetime\n" in (repo / "t.py").read_text()
    assert "datetime.timezone.utc" in (repo / "t.py").read_text()
    assert report.fixed_files == ["t.py"] and report.commit
    assert any("out_of_scope" in reason and "UP017" in reason for reason in report.skipped)


async def test_lint_pass_recovers_interrupted_write(tmp_path: Path) -> None:
    """An owned partial write is restored; foreign bytes make recovery refuse."""
    repo = await _repo_with_python_file(tmp_path, '[lint]\nselect = ["F821"]\n', "value = 1\n")
    head = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    before, candidate = b"value = 1\n", b"value = 2\n"
    journal, error = await _write_journal(str(repo), head, [("t.py", before, candidate)])
    assert journal is not None and error == ""
    (repo / "t.py").write_bytes(candidate)
    assert (await _git("add", "--", "t.py", cwd=repo))[0] == 0

    report = await run_lint_pass(
        str(repo), ["t.py"], config=LintConfig(formatter="none", format_scope="file"), commit_message="style"
    )

    assert report.commit == "" and (repo / "t.py").read_bytes() == before
    assert (await _git("status", "--porcelain", cwd=repo))[1] == ""
    assert journal is not None and not journal.exists()

    journal, error = await _write_journal(str(repo), head, [("t.py", before, candidate)])
    assert journal is not None and error == ""
    foreign = b"value = 3\n"
    assert _blob_id(foreign) not in {_blob_id(before), _blob_id(candidate)}
    (repo / "t.py").write_bytes(foreign)
    report = await run_lint_pass(
        str(repo), ["t.py"], config=LintConfig(formatter="none", format_scope="file"), commit_message="style"
    )
    assert any("interrupted_pass" in reason for reason in report.skipped)
    assert (repo / "t.py").read_bytes() == foreign and journal.exists()


async def test_lint_pass_drops_journal_after_landed_commit(tmp_path: Path) -> None:
    """A journal left behind after its commit landed is dropped instead of blocking every later pass."""
    repo = await _repo_with_python_file(tmp_path, '[lint]\nselect = ["F821"]\n', "value = 1\n")
    before, candidate = b"value = 1\n", b"value = 2\n"
    old_head = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    journal, error = await _write_journal(str(repo), old_head, [("t.py", before, candidate)])
    assert journal is not None and error == ""
    (repo / "t.py").write_bytes(candidate)
    assert (await _git("add", "--", "t.py", cwd=repo))[0] == 0
    assert (await _git("commit", "-q", "-m", "landed", cwd=repo))[0] == 0

    report = await run_lint_pass(
        str(repo), ["t.py"], config=LintConfig(formatter="none", format_scope="file"), commit_message="style"
    )

    assert not any("interrupted_pass" in reason for reason in report.skipped)
    assert not journal.exists() and (repo / "t.py").read_bytes() == candidate


async def test_lint_pass_nested_config_and_remerge(tmp_path: Path) -> None:
    """Nested policy is anchored locally and a sibling branch cannot grant ownership."""
    repo = tmp_path / "repo"
    (repo / "sub").mkdir(parents=True)
    assert (await _git("init", "-q", "-b", "main", cwd=repo))[0] == 0
    await _git("config", "user.email", "test@example.com", cwd=repo)
    await _git("config", "user.name", "Test", cwd=repo)
    nested = '[lint]\nselect = ["UP006"]\nper-file-ignores = { "ignored.py" = ["UP006"] }\n'
    await _write_and_commit(repo, "sub/ruff.toml", nested, "nested config")
    source = "from typing import List\na: List[int] = []\nb: List[int] = []\n"
    await _write_and_commit(repo, "sub/ignored.py", source, "common source")
    common = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    assert (await _git("switch", "-q", "-c", "sibling", cwd=repo))[0] == 0
    sibling_source = source.replace("a: List[int]", "a: List[str]")
    await _write_and_commit(repo, "sub/ignored.py", sibling_source, "sibling edit")
    sibling = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    assert (await _git("switch", "-q", "main", cwd=repo))[0] == 0
    task_source = source.replace("b: List[int]", "b: List[str]")
    await _write_and_commit(repo, "sub/ignored.py", task_source, "task edit")

    ignored = await run_lint_pass(
        str(repo),
        ["sub/ignored.py"],
        config=LintConfig(formatter="none"),
        commit_message="style",
        diff_base=sibling,
    )
    assert ignored.commit == "" and ignored.residual == []
    assert (repo / "sub/ignored.py").read_text() == task_source

    (repo / "sub/ruff.toml").write_text('[lint]\nselect = ["UP006"]\n')
    assert (await _git("add", "sub/ruff.toml", cwd=repo))[0] == 0
    assert (await _git("commit", "-m", "enable UP006", cwd=repo))[0] == 0
    report = await run_lint_pass(
        str(repo),
        ["sub/ignored.py"],
        config=LintConfig(formatter="none"),
        commit_message="style",
        diff_base=sibling,
    )
    assert report.commit
    assert (repo / "sub/ignored.py").read_text() == source.replace("b: List[int]", "b: list[str]")
    assert "a: List[int]" in (repo / "sub/ignored.py").read_text()
    assert common != sibling


async def test_lint_pass_dirty_and_expired_are_read_only(tmp_path: Path) -> None:
    """Dirty state and an elapsed overall deadline cannot start a transaction."""
    repo = await _repo_with_python_file(tmp_path, _RUFF_CFG, "x = {'a':1}\n")
    before = (repo / "t.py").read_bytes()
    head = (await _git("rev-parse", "HEAD", cwd=repo))[1].strip()
    (repo / "other.txt").write_text("staged\n")
    assert (await _git("add", "other.txt", cwd=repo))[0] == 0
    dirty = await run_lint_pass(str(repo), ["t.py"], config=LintConfig(format_scope="file"), commit_message="style")
    assert any("dirty_worktree" in reason for reason in dirty.skipped)
    assert (repo / "t.py").read_bytes() == before
    assert (await _git("diff", "--cached", "--name-only", cwd=repo))[1].strip() == "other.txt"
    assert (await _git("reset", "--quiet", "HEAD", "--", "other.txt", cwd=repo))[0] == 0
    (repo / "other.txt").unlink()

    with _lint_deadline(0):
        expired = await run_lint_pass(
            str(repo), ["t.py"], config=LintConfig(format_scope="file"), commit_message="style"
        )
    assert expired.skipped == [".: deadline_exceeded deadline elapsed before planning"]
    assert (repo / "t.py").read_bytes() == before
    assert (await _git("rev-parse", "HEAD", cwd=repo))[1].strip() == head
    git_dir, error = await _git_dir(str(repo))
    assert error == "" and git_dir is not None and not (git_dir / _JOURNAL_NAME).exists()
