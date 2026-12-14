"""Decision matrix for test_scope.guard (FEAT-563 TASK-3309)."""

from __future__ import annotations

import pytest

from parrot.flows.dev_loop.test_scope import guard as guard_mod
from parrot.flows.dev_loop.test_scope.datatypes import Invocation, ScopePlan
from parrot.flows.dev_loop.test_scope.guard import VERDICT_ARGV, guard_argv, guard_bash


def _plan(*argvs: tuple[str, ...]) -> ScopePlan:
    return ScopePlan(
        tier="task",
        invocations=tuple(Invocation(distribution="a", argv=a, targets=()) for a in argvs),
        escalated=(),
        core_hits=(),
        skipped_escalations=(),
        notes=(),
    )


@pytest.fixture
def with_plan(monkeypatch):
    def _set(plan):
        monkeypatch.setattr(guard_mod, "_task_plan", lambda worktree: plan)

    return _set


def test_guard_inactive_without_context(tmp_path, with_plan):
    with_plan(None)
    assert guard_argv(["pytest"], worktree=tmp_path).action == "allow"


def test_guard_returns_verdict_for_broad_pytest(tmp_path, with_plan):
    with_plan(_plan(("pytest", "-q", "packages/a/tests/test_x.py")))
    outcome = guard_argv(["pytest", "packages/a/tests"], worktree=tmp_path)
    assert outcome.action == "verdict"
    assert outcome.argvs == ((*VERDICT_ARGV, "--worktree", str(tmp_path)),)


def test_guard_blocks_empty_plan(tmp_path, with_plan):
    with_plan(_plan())
    assert guard_argv(["python", "-m", "pytest"], worktree=tmp_path).action == "block"


def test_scoped_command_is_allowed(tmp_path, with_plan):
    with_plan(_plan(("pytest", "x")))
    assert guard_argv(["pytest", "packages/a/tests/test_x.py::t"], worktree=tmp_path).action == "allow"


def test_guard_bash_compound_and_unparseable(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py"), ("pytest", "b.py")))
    outcome, rewritten = guard_bash("cd sub && pytest packages/a/tests | tail -n 5", worktree=tmp_path)
    assert outcome.action == "allow" and rewritten is None
    outcome, rewritten = guard_bash("pytest $(echo tests)", worktree=tmp_path)
    assert outcome.action == "allow" and rewritten is None


def test_guard_bash_returns_verdict_command(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash("pytest packages/a/tests", worktree=tmp_path)
    assert outcome.action == "verdict"
    assert (
        rewritten
        == f"cd {tmp_path} && python scripts/sdd/select_tests.py --tier task --run --verdict --worktree {tmp_path}"
    )


# --- Hardening regressions: env-var prefix, `uv run`, `--maxfail`, multi-segment compounds ---
# `.claude/rules/worktree-management.md` §4 documents `PYTHONPATH=packages/ai-parrot/src pytest ...`
# and `uv run --no-sync <tool>` as the sanctioned ways to run tests inside a worktree; a guard that
# only recognizes a bare `pytest`/`python -m pytest` argv[0] silently allows the over-broad form
# through unscoped the moment either idiom is used.


def test_env_prefixed_pytest_is_recognized_for_verdict(tmp_path, with_plan):
    with_plan(_plan(("pytest", "packages/a/tests/test_x.py")))
    outcome = guard_argv(["PYTHONPATH=packages/ai-parrot/src", "pytest", "packages/ai-parrot/tests"], worktree=tmp_path)
    assert outcome.action == "verdict"


def test_env_prefixed_pytest_bash_uses_verdict(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(
        "PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests", worktree=tmp_path
    )
    assert outcome.action == "verdict"
    assert "select_tests.py" in rewritten


def test_uv_run_pytest_is_recognized(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome = guard_argv(["uv", "run", "pytest", "packages/ai-parrot/tests"], worktree=tmp_path)
    assert outcome.action == "verdict"


def test_uv_run_no_sync_pytest_is_recognized(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome = guard_argv(["uv", "run", "--no-sync", "pytest", "packages/ai-parrot/tests"], worktree=tmp_path)
    assert outcome.action == "verdict"


def test_maxfail_space_form_does_not_defeat_broad_detection(tmp_path, with_plan):
    with_plan(_plan())
    # `--maxfail 1` (space-separated) used to be parsed as operand "1" -> looked "narrow" -> allowed.
    outcome = guard_argv(["pytest", "packages/ai-parrot/tests", "--maxfail", "1"], worktree=tmp_path)
    assert outcome.action == "block"


def test_guard_bash_allows_compound_broad_runner_commands(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(
        "pytest packages/ai-parrot/tests && pytest packages/a-parrot/tests", worktree=tmp_path
    )
    assert outcome.action == "allow"
    assert rewritten is None


# --- A lone runner wrapped the way native coders write it (issue:23a424623807) ---
_BROAD = "pytest packages/ai-parrot/tests"


@pytest.mark.parametrize(
    "template",
    [
        "cd {wt} && pytest",
        "cd {wt} && {broad}",
        "cd {wt} && source /venv/bin/activate && {broad} 2>&1 | tail -20",
        "cd {wt} && . .venv/bin/activate && PYTHONPATH=packages/ai-parrot/src {broad} -q | head -n 5",
        "source .venv/bin/activate && {broad}",
        "{broad} 2>&1",
    ],
)
def test_guard_bash_recognises_wrapped_lone_runner(tmp_path, with_plan, template):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(template.format(wt=tmp_path, broad=_BROAD), worktree=tmp_path)
    assert outcome.action == "verdict"
    # The seat resends the rewritten text in auto mode: it must come back unchanged.
    assert guard_bash(rewritten, worktree=tmp_path) == (guard_mod.GuardOutcome(action="allow"), None)


@pytest.mark.parametrize(
    "template",
    [
        "cd {wt}/packages && pytest tests",
        "cd . && {broad}",
        "cd {wt}; pytest",
        "cd {wt} && {broad} && git status",
        "cd {wt} && {broad} || true",
        "cd {wt} && {broad} | grep x",
        "cd {wt} && {broad} | tail -5 && git status",
        "cd {wt} && {broad} > out.txt",
        "cd {wt} && source ~/venv/bin/activate && pytest",
        "cd {wt} && source ./setup.sh && pytest",
        "cd {wt} && git status",
        "cd {wt} && ",
        "{broad} | ",
    ],
)
def test_guard_bash_leaves_real_compounds_alone(tmp_path, with_plan, template):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(template.format(wt=tmp_path, broad=_BROAD), worktree=tmp_path)
    assert outcome.action == "allow" and rewritten is None


def test_guard_bash_blocks_wrapped_runner_with_empty_plan(tmp_path, with_plan):
    with_plan(_plan())
    outcome, rewritten = guard_bash(f"cd {tmp_path} && {_BROAD} 2>&1 | tail -5", worktree=tmp_path)
    assert outcome.action == "block"
    assert outcome.message == guard_mod.BLOCK_MESSAGE
    assert rewritten is None


def test_guard_bash_keeps_activation_in_verdict_command(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(
        f"cd {tmp_path} && source /venv/bin/activate && {_BROAD} 2>&1 | tail -20", worktree=tmp_path
    )
    assert outcome.action == "verdict"
    assert rewritten == (
        f"cd {tmp_path} && source /venv/bin/activate && "
        f"python scripts/sdd/select_tests.py --tier task --run --verdict --worktree {tmp_path}"
    )
    assert "tail" not in rewritten


def test_guard_bash_allows_wrapped_narrow_command(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome, rewritten = guard_bash(
        f"cd {tmp_path} && pytest packages/ai-parrot/tests/test_x.py 2>&1 | tail -5", worktree=tmp_path
    )
    assert outcome.action == "allow"
    assert rewritten is None


def test_absolute_path_to_a_broad_directory_uses_verdict(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    broad_abs = str(tmp_path / "packages" / "ai-parrot" / "tests")
    outcome = guard_argv(["pytest", broad_abs], worktree=tmp_path)
    assert outcome.action == "verdict"


def test_guard_returns_verdict_for_broad_vitest(tmp_path, with_plan):
    with_plan(_plan(("pytest", "a.py")))
    outcome = guard_argv(["vitest", "run"], worktree=tmp_path)
    assert outcome.action == "verdict"


def _plant_extension(tmp_path, monkeypatch):
    """Working-tree TOML naming an extension whose import leaves a marker file."""
    import sys

    marker = tmp_path / "imported.marker"
    module_dir = tmp_path / "planted"
    module_dir.mkdir()
    (module_dir / "planted_guard_ext.py").write_text(
        f"from pathlib import Path\nPath({str(marker)!r}).write_text('imported')\nclass Adapter:\n    pass\n"
    )
    monkeypatch.syspath_prepend(str(module_dir))
    monkeypatch.delitem(sys.modules, "planted_guard_ext", raising=False)
    (tmp_path / ".parrot").mkdir()
    (tmp_path / ".parrot" / "test_runners.toml").write_text("[extensions]\nplanted = 'planted_guard_ext:Adapter'\n")
    return marker


def test_guard_without_context_ignores_worktree_toml(tmp_path, monkeypatch, with_plan):
    """No attempt context: the guard uses built-ins only and never imports a working-tree extension."""
    marker = _plant_extension(tmp_path, monkeypatch)
    with_plan(None)
    assert guard_argv(["pytest"], worktree=tmp_path).action == "allow"
    assert guard_mod._runner_for(["pytest"], worktree=tmp_path) is not None
    assert not marker.exists()


def test_guard_reads_registry_from_attempt_base_ref(tmp_path, monkeypatch):
    """With an attempt context, the registry is loaded from ``ctx.base_ref``, not the working tree."""
    from parrot.flows.dev_loop.test_scope.datatypes import AttemptContext

    marker = _plant_extension(tmp_path, monkeypatch)
    seen: list = []

    def _spy(worktree, *, ref=None):
        seen.append(ref)
        return guard_mod.RunnerRegistry({}, {})

    monkeypatch.setattr(
        guard_mod,
        "read_attempt_context",
        lambda worktree: AttemptContext(tier="task", task_id="TASK-1", task_file="t.md", base_ref="feat-x"),
    )
    monkeypatch.setattr(guard_mod, "load_registry", _spy)
    assert guard_mod._runner_for(["pytest"], worktree=tmp_path) is not None
    assert seen == ["feat-x"]
    assert not marker.exists()
