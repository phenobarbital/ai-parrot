"""sdd-worker post-run hook: one bounded call to the shared diff-scoped lint CLI.

Runs the shipped asset for real (bash + git + jq) in a throwaway repository on a
feature branch. A fake ``parrot`` records its argv and prints a controlled report; a
fake ``black`` rewrites every file it is given, so any direct-formatter fallback would
be visible as a changed file or a recorded call. The hook itself must never edit,
stage or commit: the shared CLI is the only writer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

HOOK = (
    Path(__file__).resolve().parents[2]
    / "src/parrot/sdd/_assets/claude/hooks/sdd-worker-format.sh"
)
SOURCE_HOOK = Path(__file__).resolve().parents[4] / ".claude/hooks/sdd-worker-format.sh"

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("git") and shutil.which("jq")),
    reason="needs bash, git and jq",
)

BRANCH = "feat-FEAT-999-demo"
CLEAN_REPORT = {"errors": [], "skipped": [], "tool_error": None}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout


def _executable(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def _fake_parrot(path: Path) -> Path:
    return _executable(
        path,
        "#!/usr/bin/env bash\n"
        'printf "CALL\\n" >> "$FAKE_PARROT_LOG"\n'
        'for a in "$@"; do printf "%s\\n" "$a" >> "$FAKE_PARROT_LOG"; done\n'
        'echo "banner line before the report"\n'
        'sleep "${FAKE_PARROT_SLEEP:-0}"\n'
        'cat "$FAKE_PARROT_OUT"\n'
        'exit "${FAKE_PARROT_RC:-0}"\n',
    )


def _index(repo: Path, rel: str, *, feature_id: str, feature: str, base: str | None) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    header: dict[str, object] = {"feature_id": feature_id, "feature": feature, "tasks": []}
    if base is not None:
        header["base_branch"] = base
    path.write_text(json.dumps(header))


def _repo(
    tmp_path: Path,
    pyproject: str,
    *,
    branch: str = BRANCH,
    index: str | None = "sdd/tasks/index/demo.json",
    index_base: str | None = "staging",
    origin_ref: bool = True,
    parrot_on_path: bool = True,
    report: dict[str, object] | None = None,
    rc: int = 0,
) -> tuple[Path, dict[str, str]]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "dev")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    (repo / "pyproject.toml").write_text(pyproject)
    (repo / "mod.py").write_text("x = 1\n")
    if index is not None:
        _index(repo, index, feature_id="FEAT-999", feature="demo", base=index_base)
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    if origin_ref:
        _git(repo, "update-ref", "refs/remotes/origin/staging", "HEAD")
    _git(repo, "checkout", "-q", "-b", branch)
    (repo / "mod.py").write_text("x = 2\n")
    _git(repo, "commit", "-q", "-am", "worker change")

    bindir = tmp_path / "bin"
    bindir.mkdir()
    _executable(
        bindir / "black",
        '#!/usr/bin/env bash\necho BLACK >> "$FAKE_BLACK_LOG"\n'
        'for f in "$@"; do [[ "$f" == -* ]] && continue; echo "# reformatted" >> "$f"; done\n',
    )
    if parrot_on_path:
        _fake_parrot(bindir / "parrot")
    out = tmp_path / "report.json"
    out.write_text(json.dumps(CLEAN_REPORT if report is None else report))
    env = {
        **os.environ,
        "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "PARROT_SKIP_SDD_FORMAT": "",
        "FAKE_PARROT_LOG": str(tmp_path / "parrot.log"),
        "FAKE_PARROT_OUT": str(out),
        "FAKE_PARROT_RC": str(rc),
        "FAKE_BLACK_LOG": str(tmp_path / "black.log"),
    }
    env.pop("CLAUDE_PROJECT_DIR", None)
    return repo, env


def _run(
    repo: Path, env: dict[str, str], *, agent: str = "sdd-worker", cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    payload = json.dumps({"agent_type": agent, "cwd": str(cwd or repo)})
    return subprocess.run(
        ["bash", str(HOOK)], input=payload, env=env, capture_output=True, text=True, timeout=120
    )


def _calls(env: dict[str, str]) -> list[list[str]]:
    log = Path(env["FAKE_PARROT_LOG"])
    if not log.exists():
        return []
    calls: list[list[str]] = []
    for line in log.read_text().splitlines():
        if line == "CALL":
            calls.append([])
        else:
            calls[-1].append(line)
    return calls


def _message(result: subprocess.CompletedProcess[str]) -> str:
    return json.loads(result.stdout.strip().splitlines()[-1])["systemMessage"]


def _assert_untouched(repo: Path, env: dict[str, str], head: str) -> None:
    assert _git(repo, "rev-parse", "HEAD") == head, "the hook may not commit"
    assert (repo / "mod.py").read_text() == "x = 2\n", "the hook may not edit source"
    assert _git(repo, "status", "--porcelain") == "", "the hook may not stage or edit"
    assert not Path(env["FAKE_BLACK_LOG"]).exists(), "no direct Black fallback"


def test_hook_uses_flow_base_and_deadline(tmp_path: Path) -> None:
    """A staging-based flow overrides the repository dev and receives 120 seconds."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n\n[tool.black]\nline-length = 120\n")
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert _calls(env) == [
        ["sdd", "lint", "apply", "--worktree", str(repo), "--base", "origin/staging", "--deadline-s", "120"]
    ]
    _assert_untouched(repo, env, head)
    assert "completed" in _message(result)


def test_hook_from_a_subdirectory_targets_the_checkout_root(tmp_path: Path) -> None:
    """Changed paths are root-relative: a payload cwd below the root must not become the lint root."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    _executable(
        tmp_path / "bin" / "pylint",
        '#!/usr/bin/env bash\necho "$PWD $*" > "$FAKE_PYLINT_LOG"\necho "Your code has been rated at 9.50/10"\n',
    )
    env["FAKE_PYLINT_LOG"] = str(tmp_path / "pylint.log")
    subdir = repo / "pkg"
    subdir.mkdir()

    result = _run(repo, env, cwd=subdir)

    assert result.returncode == 0
    assert [c[3:5] for c in _calls(env)] == [["--worktree", str(repo)]]
    pylint_call = Path(env["FAKE_PYLINT_LOG"]).read_text()
    assert pylint_call.startswith(f"{repo} ") and "mod.py" in pylint_call


def test_hook_hung_cli_is_killed_and_reported(tmp_path: Path) -> None:
    """A CLI that hangs before its own deadline applies is killed by the outer cap, never waited for."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    real_timeout = shutil.which("timeout")
    assert real_timeout, "coreutils timeout is required by the hook"
    # Same call shape as production (`timeout -k <grace> <cap> parrot ...`) with the cap shortened to 1 s.
    _executable(
        tmp_path / "bin" / "timeout",
        f'#!/usr/bin/env bash\n[[ "$1" == "-k" ]] && exec {real_timeout} -k 1 1 "${{@:4}}"\nexec {real_timeout} "$@"\n',
    )
    env["FAKE_PARROT_SLEEP"] = "20"
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert len(_calls(env)) == 1, "exactly one CLI invocation, no retry"
    _assert_untouched(repo, env, head)
    message = _message(result)
    assert "not performed" in message and "timed out" in message


def test_hook_brief_index_resolves_base(tmp_path: Path) -> None:
    """A brief branch finds its base in sdd/briefs/<slug>.index.json."""
    repo, env = _repo(
        tmp_path,
        "[project]\nname = 'x'\n",
        branch="fix-KEY-1-demo",
        index="sdd/briefs/demo.index.json",
    )

    result = _run(repo, env)

    assert result.returncode == 0
    assert [c[5:7] for c in _calls(env)] == [["--base", "origin/staging"]]


def test_hook_finds_shared_venv_cli(tmp_path: Path) -> None:
    """A linked worktree without parrot on PATH uses the shared venv."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n", parrot_on_path=False)
    _fake_parrot(repo / ".venv/bin/parrot")
    _git(repo, "checkout", "-q", "dev")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", str(wt), BRANCH)
    head = _git(wt, "rev-parse", "HEAD")

    result = _run(wt, env)

    assert result.returncode == 0
    calls = _calls(env)
    assert len(calls) == 1
    assert calls[0][:2] == ["sdd", "lint"] and calls[0][4] == str(wt)
    assert _git(wt, "rev-parse", "HEAD") == head
    assert not Path(env["FAKE_BLACK_LOG"]).exists()


@pytest.mark.parametrize(
    "kwargs, expected",
    [
        pytest.param({"index": None}, "no flow index", id="missing-index"),
        pytest.param({"index_base": None}, "no base_branch", id="index-without-base"),
        pytest.param({"origin_ref": False}, "does not resolve", id="unresolved-ref"),
        pytest.param({"parrot_on_path": False}, "not found", id="missing-cli"),
    ],
)
def test_hook_refusals_before_cli_never_mutate(tmp_path: Path, kwargs: dict[str, object], expected: str) -> None:
    """Missing base, index, ref or CLI is a reported skip: no CLI call, no fallback."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n\n[tool.black]\nline-length = 120\n", **kwargs)
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert _calls(env) == []
    _assert_untouched(repo, env, head)
    assert expected in _message(result)


def test_hook_ambiguous_index_never_mutates(tmp_path: Path) -> None:
    """Two indexes claiming the same branch skip the pass instead of guessing."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    _index(repo, "sdd/tasks/index/demo-twin.json", feature_id="FEAT-999", feature="demo", base="dev")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "twin index")
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert _calls(env) == []
    _assert_untouched(repo, env, head)
    assert "ambiguous" in _message(result)


@pytest.mark.parametrize(
    "report, rc",
    [
        pytest.param({"errors": [], "skipped": [".: dirty_worktree 2 paths"]}, 2, id="dirty-tree-exit-2"),
        pytest.param({"errors": [], "skipped": [], "tool_error": "ruff crashed"}, 2, id="tool-error-exit-2"),
        pytest.param(
            {"errors": ["mod.py:1: E999"], "skipped": ["mod.py: tool_failed black exited 1"]},
            1,
            id="exit-1-with-failure-reason",
        ),
        pytest.param({"errors": [], "skipped": [".: deadline_exceeded"]}, 0, id="failure-reason-on-exit-0"),
    ],
)
def test_hook_failure_reports_are_not_a_performed_pass(tmp_path: Path, report: dict[str, object], rc: int) -> None:
    """Failure-class reports are read on every exit code and never claim a pass ran."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n", report=report, rc=rc)
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert len(_calls(env)) == 1, "exactly one CLI invocation, no retry"
    _assert_untouched(repo, env, head)
    assert "not performed" in _message(result)


def test_hook_exit_1_with_policy_skip_is_still_a_pass(tmp_path: Path) -> None:
    """Correctness errors plus only policy skips: the pass ran and the errors are reported."""
    report = {"errors": ["mod.py:1: E999"], "skipped": ["a.py: out_of_scope not in diff"]}
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n", report=report, rc=1)

    result = _run(repo, env)

    assert result.returncode == 0
    message = _message(result)
    assert "1 correctness error" in message and "not performed" not in message


def test_hook_guards_never_call_the_cli(tmp_path: Path) -> None:
    """Non-worker agents, the skip switch and protected branches are no-ops."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")

    assert _run(repo, env, agent="other-agent").returncode == 0
    assert _run(repo, {**env, "PARROT_SKIP_SDD_FORMAT": "1"}).returncode == 0
    assert _calls(env) == []

    _git(repo, "checkout", "-q", "dev")
    result = _run(repo, env)
    assert result.returncode == 0
    assert _calls(env) == []
    assert "protected branch" in result.stderr


def test_hook_skips_during_unfinished_git_operation(tmp_path: Path) -> None:
    """A merge in progress is never touched."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    (repo / ".git" / "MERGE_HEAD").write_text(_git(repo, "rev-parse", "HEAD"))

    result = _run(repo, env)

    assert result.returncode == 0
    assert _calls(env) == []
    assert "in progress" in result.stderr


def test_hook_runs_pylint_read_only_with_cap(tmp_path: Path) -> None:
    """pylint still runs on the diff against the flow base and never edits files."""
    repo, env = _repo(tmp_path, "[project]\nname = 'x'\n")
    bindir = Path(env["PATH"].split(os.pathsep)[0])
    _executable(
        bindir / "pylint",
        '#!/usr/bin/env bash\necho "$@" > "$FAKE_PYLINT_LOG"\n' 'echo "Your code has been rated at 9.50/10"\n',
    )
    env["FAKE_PYLINT_LOG"] = str(tmp_path / "pylint.log")
    head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, env)

    assert result.returncode == 0
    assert "mod.py" in Path(env["FAKE_PYLINT_LOG"]).read_text()
    assert "pylint 9.50/10" in _message(result)
    _assert_untouched(repo, env, head)


def test_hook_budget_is_unchanged() -> None:
    """Outer lint cap (over the 120 s deadline) + 150 s pylint cap stay under the 300 s hook timeout."""
    text = HOOK.read_text()
    assert "--deadline-s 120" in text
    assert "timeout 150" in text
    lint_cap = re.search(r'timeout -k (\d+) (\d+) "\$PARROT"', text)
    assert lint_cap, "the lint call needs an outer timeout"
    grace, cap = map(int, lint_cap.groups())
    assert cap > 120, "the engine's own deadline must be able to report first"
    assert grace + cap + 150 < 300
    for forbidden in ("git add", "git commit", '"$BLACK"', "ruff", "HEAD~1", "origin/HEAD"):
        assert forbidden not in text.replace("git commit-tree", ""), forbidden


@pytest.mark.skipif(not SOURCE_HOOK.is_file(), reason="not a repo checkout")
def test_packaged_hook_matches_source() -> None:
    """The shipped hook is byte-identical to its repository source."""
    assert HOOK.read_bytes() == SOURCE_HOOK.read_bytes()
