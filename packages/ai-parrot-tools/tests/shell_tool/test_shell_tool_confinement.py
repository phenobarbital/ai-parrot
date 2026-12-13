"""ShellTool work_dir / env confinement under a sandbox_dir policy (FEAT-939, TASK-5879).

Regression tests for issue:3620bd888c1c: ShellTool validated only the command
string, while the LLM-supplied ``work_dir`` and ``env`` decided where and how it
ran. The process ``HOME`` is pinned to a temp dir in every test, so the
``/bin/sh -lc`` login shell never sources the developer's real ``~/.profile``.
"""

import asyncio
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.tools.shell_tool import CommandSecurityError, SecurityPolicy, ShellTool
import parrot.tools.shell_tool.models as shell_models
from parrot.tools.shell_tool.models import SANDBOX_HOME, CommandObject
from parrot.tools.shell_tool.security import CommandSanitizer

LEVELS = [
    pytest.param(SecurityPolicy.moderate, id="moderate"),
    pytest.param(SecurityPolicy.permissive, id="permissive"),
]

HIJACK_KEYS = [
    "HOME",
    "PATH",
    "LD_PRELOAD",
    "BASH_ENV",
    "ENV",
    "PYTHONPATH",
    "GIT_CONFIG_COUNT",
    "XDG_CONFIG_HOME",
]


@pytest.fixture
def layout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Build ``<tmp>/srv/work`` (the sandbox) and ``<tmp>/outside`` (a secret)."""
    root = tmp_path.resolve()
    home = root / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    sandbox = root / "srv" / "work"
    (sandbox / "sub").mkdir(parents=True)
    (sandbox / "notes.txt").write_text("INSIDE-NOTES\n")
    outside = root / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("OUTSIDE-SECRET\n")
    # Planted by an agent inside its own sandbox; must never be sourced.
    (sandbox / ".profile").write_text("echo PROFILE-RAN\n")
    return SimpleNamespace(root=root, home=home, sandbox=sandbox, outside=outside)


def _tool(level, layout: SimpleNamespace) -> ShellTool:
    return ShellTool(security_policy=level(sandbox_dir=str(layout.sandbox)))


def _first(out: dict) -> dict:
    assert out["results"], out
    return out["results"][0]


@pytest.mark.parametrize("level", LEVELS)
class TestWorkDirConfinement:
    @pytest.mark.asyncio
    async def test_default_work_dir_is_sandbox(self, level, layout):
        out = await _tool(level, layout)._execute(command="pwd")
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == str(layout.sandbox)
        assert res["work_dir"] == str(layout.sandbox)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shape", ["tool", "command", "plan"])
    async def test_work_dir_outside_sandbox_denied(self, level, layout, shape):
        tool = _tool(level, layout)
        outside = str(layout.outside)
        with pytest.raises(CommandSecurityError):
            if shape == "tool":
                await tool._execute(command="cat secret.txt", work_dir=outside)
            elif shape == "command":
                await tool._execute(command=[{"command": "cat secret.txt", "work_dir": outside}])
            else:
                await tool._execute(plan=[{"type": "run_command", "command": "cat secret.txt", "work_dir": outside}])

    @pytest.mark.asyncio
    async def test_plan_file_step_work_dir_outside_denied(self, level, layout):
        tool = _tool(level, layout)
        with pytest.raises(CommandSecurityError):
            await tool._execute(plan=[{"type": "read_file", "path": "secret.txt", "work_dir": str(layout.outside)}])

    @pytest.mark.asyncio
    async def test_relative_work_dir_is_sandbox_relative(self, level, layout):
        # Through execute(), so the ShellToolArgs validator runs too.
        result = await _tool(level, layout).execute(command="pwd", work_dir="sub")
        assert result.success, result.error
        res = _first(result.result)
        assert res["ok"], res
        assert res["stdout"].strip() == str(layout.sandbox / "sub")

    @pytest.mark.asyncio
    async def test_relative_per_command_work_dir_uses_tool_level_base(self, level, layout):
        (layout.sandbox / "a" / "b").mkdir(parents=True)
        out = await _tool(level, layout)._execute(
            command=[{"command": "pwd", "work_dir": "b"}],
            work_dir=str(layout.sandbox / "a"),
        )
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == str(layout.sandbox / "a" / "b")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("as_relative", [False, True], ids=["absolute", "relative"])
    async def test_work_dir_symlink_out_of_sandbox_denied(self, level, layout, as_relative):
        os.symlink(layout.outside, layout.sandbox / "out")
        work_dir = "out" if as_relative else str(layout.sandbox / "out")
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command="cat secret.txt", work_dir=work_dir)

    @pytest.mark.asyncio
    async def test_work_dir_dotdot_denied(self, level, layout):
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command="cat secret.txt", work_dir="sub/../../../outside")


@pytest.mark.parametrize("level", LEVELS)
class TestEnvConfinement:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("key", HIJACK_KEYS)
    @pytest.mark.parametrize("shape", ["tool", "command", "plan"])
    async def test_env_hijack_keys_denied(self, level, layout, key, shape):
        tool = _tool(level, layout)
        env = {key: str(layout.sandbox)}
        with pytest.raises(CommandSecurityError) as excinfo:
            if shape == "tool":
                await tool._execute(command="echo hi", env=env)
            elif shape == "command":
                await tool._execute(command=[{"command": "echo hi", "env": env}])
            else:
                await tool._execute(plan=[{"type": "run_command", "command": "echo hi", "env": env}])
        assert key in str(excinfo.value)

    @pytest.mark.asyncio
    async def test_env_allowlisted_keys_pass(self, level, layout):
        env = {"LANG": "C", "LC_ALL": "C", "LC_MESSAGES": "C", "CI": "1", "NO_COLOR": "1"}
        out = await _tool(level, layout)._execute(command="printenv CI", env=env)
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == "1"
        assert "PROFILE-RAN" not in res["stdout"]

    @pytest.mark.asyncio
    async def test_env_allowlist_extensible_by_subclass(self, level, layout):
        class FlaggedShell(ShellTool):
            allowed_env_keys = ShellTool.allowed_env_keys | {"MY_FLAG"}

        tool = FlaggedShell(security_policy=level(sandbox_dir=str(layout.sandbox)))
        out = await tool._execute(command="printenv MY_FLAG", env={"MY_FLAG": "on"})
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == "on"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "env",
        [
            {"TZ": ":/etc/passwd"},
            {"TZ": "/etc/passwd"},
            {"TZ": "../../../etc/passwd"},
            {"CI": "/etc/passwd"},
            {"LANG": "../x"},
            {"TERM": ".."},
        ],
        ids=["tz-colon-abs", "tz-abs", "tz-dotdot", "ci-abs-path", "lang-rel-path", "term-dotdot"],
    )
    async def test_env_allowlisted_key_with_path_value_denied(self, level, layout, env):
        # libc reads TZ=:/path and TZ=/path as a zone file; other values must not carry a path.
        with pytest.raises(CommandSecurityError) as excinfo:
            await _tool(level, layout)._execute(command="date", env=env)
        assert next(iter(env)) in str(excinfo.value)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("tz", ["UTC", "Etc/GMT+7", ":Etc/GMT+7", "EST5EDT,M3.2.0/2,M11.1.0/2"])
    async def test_env_tz_zone_names_pass(self, level, layout, tz):
        out = await _tool(level, layout)._execute(command="printenv TZ", env={"TZ": tz})
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == tz

    @pytest.mark.asyncio
    async def test_env_value_cannot_carry_outside_path_into_expansion(self, level, layout):
        # PERMISSIVE expands "$CI"; the path check never sees the expanded value.
        secret = str(layout.outside / "secret.txt")
        with pytest.raises(CommandSecurityError) as excinfo:
            await _tool(level, layout)._execute(command='cat "$CI"', env={"CI": secret})
        assert "Environment override denied: CI" in str(excinfo.value)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("shape", ["step-env", "tool-env"])
    async def test_env_refused_for_file_only_plans(self, level, layout, shape):
        tool = _tool(level, layout)
        with pytest.raises(CommandSecurityError):
            if shape == "step-env":
                await tool._execute(plan=[{"type": "read_file", "path": "notes.txt", "env": {"HOME": "/x"}}])
            else:
                await tool._execute(
                    env={"PATH": str(layout.outside)}, plan=[{"type": "read_file", "path": "notes.txt"}]
                )


class TestReviewFollowUps:
    """FEAT-939 review follow-ups: plan pre-check, pinned sandbox, ``~`` and env values."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize(
        "bad_step",
        [
            {"type": "read_file", "path": "notes.txt", "work_dir": "/"},
            {"type": "read_file", "path": "notes.txt", "env": {"HOME": "/x"}},
            {"type": "run_command", "command": [{"command": "pwd", "work_dir": "/"}]},
            {"type": "run_command", "command": [{"command": "pwd", "env": {"PATH": "x"}}]},
        ],
        ids=["step-work-dir", "step-env", "command-work-dir", "command-env"],
    )
    async def test_late_plan_step_denied_before_anything_runs(self, level, layout, bad_step):
        plan = [{"type": "write_file", "path": "marker", "content": "x"}, bad_step]
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(plan=plan)
        assert not (layout.sandbox / "marker").exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_planted_ls_never_runs(self, level, layout):
        planted = layout.sandbox / "ls"
        planted.write_text("#!/bin/sh\ntouch planted-ran\n")
        planted.chmod(0o755)
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command="ls", env={"PATH": str(layout.sandbox)})
        assert not (layout.sandbox / "planted-ran").exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_relative_sandbox_dir_is_pinned_at_construction(self, level, layout, monkeypatch):
        monkeypatch.chdir(layout.sandbox.parent)
        tool = ShellTool(security_policy=level(sandbox_dir=layout.sandbox.name))
        monkeypatch.chdir(layout.outside)
        res = _first(await tool._execute(command="pwd"))
        assert res["ok"], res
        assert res["stdout"].strip() == str(layout.sandbox)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("shape", ["command", "plan"])
    async def test_home_work_dir_override_is_expanded_and_denied(self, level, layout, shape):
        tool = _tool(level, layout)
        with pytest.raises(CommandSecurityError):
            if shape == "command":
                await tool._execute(command=[{"command": "pwd", "work_dir": "~"}])
            else:
                await tool._execute(plan=[{"type": "run_command", "command": "pwd", "work_dir": "~"}])

    @pytest.mark.asyncio
    async def test_home_work_dir_override_without_sandbox_is_expanded(self, layout):
        tool = ShellTool(security_policy=None)
        res = _first(await tool._execute(command=[{"command": "pwd", "work_dir": "~"}]))
        assert res["ok"], res
        assert res["work_dir"] == str(layout.home)

    def test_unknown_home_user_in_work_dir_is_a_validation_error(self):
        with pytest.raises(ValueError, match="cannot expand home-relative work_dir"):
            CommandObject(command="pwd", work_dir="~no-such-user-feat939")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_subclass_may_allow_a_url_value(self, level, layout):
        class UrlShell(ShellTool):
            allowed_env_keys = ShellTool.allowed_env_keys | {"APP_URL"}

            def env_value_allowed(self, key: str, value: object) -> bool:
                return key == "APP_URL" or super().env_value_allowed(key, value)

        tool = UrlShell(security_policy=level(sandbox_dir=str(layout.sandbox)))
        url = "https://example.invalid/app"
        res = _first(await tool._execute(command="printenv APP_URL", env={"APP_URL": url}))
        assert res["stdout"].strip() == url
        with pytest.raises(CommandSecurityError):
            await tool._execute(command="date", env={"CI": "/etc/passwd"})


class TestNoSandboxUnchanged:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("policy", [SecurityPolicy.moderate(), None], ids=["moderate-no-sandbox", "no-policy"])
    async def test_no_sandbox_behaviour_unchanged(self, layout, policy):
        tool = ShellTool(security_policy=policy)
        out = await tool._execute(command="cat secret.txt", work_dir=str(layout.outside), env={"MY_FLAG": "1"})
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == "OUTSIDE-SECRET"

    @pytest.mark.asyncio
    async def test_no_sandbox_default_work_dir_is_process_cwd(self, layout):
        out = await ShellTool(security_policy=SecurityPolicy.moderate())._execute(command="pwd")
        assert _first(out)["work_dir"] == os.getcwd()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("policy", [SecurityPolicy.moderate(), None], ids=["moderate-no-sandbox", "no-policy"])
    @pytest.mark.parametrize("as_relative", [False, True], ids=["absolute", "relative"])
    async def test_no_sandbox_tool_work_dir_with_dotdot_still_resolved(self, layout, policy, as_relative, monkeypatch):
        # ShellToolArgs used to resolve work_dir; file actions refuse an unresolved "../".
        monkeypatch.chdir(layout.root)
        work_dir = "outside/../srv/work" if as_relative else f"{layout.sandbox}/../work"
        out = await ShellTool(security_policy=policy).execute(
            command="", work_dir=work_dir, plan=[{"type": "read_file", "path": "notes.txt"}]
        )
        res = out.result["results"][0]
        assert res["ok"], res
        assert res["stdout"].strip() == "INSIDE-NOTES"


@pytest.mark.parametrize("level", LEVELS)
class TestSanitizerCwd:
    def test_sanitizer_cwd_outside_sandbox_denied(self, level, layout):
        sanitizer = CommandSanitizer(level(sandbox_dir=str(layout.sandbox)))
        result = sanitizer.validate("cat secret.txt", cwd=str(layout.outside))
        assert result.is_denied
        assert any("working directory" in reason for reason in result.reasons)

    def test_sanitizer_relative_cwd_inside_sandbox_allowed(self, level, layout):
        sanitizer = CommandSanitizer(level(sandbox_dir=str(layout.sandbox)))
        assert sanitizer.validate("cat notes.txt", cwd="sub").is_allowed

    def test_sanitizer_resolves_relative_tokens_against_cwd(self, level, layout):
        os.symlink(layout.outside, layout.sandbox / "sub" / "link")
        sanitizer = CommandSanitizer(level(sandbox_dir=str(layout.sandbox)))
        assert sanitizer.validate("cat link/secret.txt", cwd=str(layout.sandbox / "sub")).is_denied
        # Without cwd the token is read against the sandbox root, where no "link" exists.
        assert sanitizer.validate("cat link/secret.txt").is_allowed


class TestSandboxShellInvocation:
    """Under a sandbox_dir: ``/bin/sh -c`` and ``HOME=SANDBOX_HOME`` (TASK-5899, issue:d0afd898c480)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_home_is_sandbox_home(self, level, layout):
        out = await _tool(level, layout)._execute(command="printenv HOME")
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == SANDBOX_HOME

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_login_profile_not_sourced(self, level, layout):
        (layout.home / ".profile").write_text("echo PROFILE-RAN\n")
        out = await _tool(level, layout)._execute(command="echo hi")
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == "hi"

    @pytest.mark.asyncio
    async def test_home_wins_over_allowlisted_env(self, layout):
        class HomeShell(ShellTool):
            allowed_env_keys = ShellTool.allowed_env_keys | {"HOME"}

        tool = HomeShell(security_policy=SecurityPolicy.permissive(sandbox_dir=str(layout.sandbox)))
        out = await tool._execute(command="printenv HOME", env={"HOME": "sub"})
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].strip() == SANDBOX_HOME

    @pytest.mark.asyncio
    async def test_no_sandbox_keeps_login_shell_and_home(self, layout):
        (layout.home / ".profile").write_text("echo PROFILE-RAN\n")
        out = await ShellTool(security_policy=SecurityPolicy.moderate())._execute(command="printenv HOME")
        res = _first(out)
        assert res["ok"], res
        assert res["stdout"].split() == ["PROFILE-RAN", str(layout.home)]


def _plant_link_archive(layout: SimpleNamespace) -> None:
    """Write ``evil.tar`` into the sandbox: one member, the symlink ``d -> <outside>``."""
    import tarfile

    member = tarfile.TarInfo("d")
    member.type = tarfile.SYMTYPE
    member.linkname = str(layout.outside)
    with tarfile.open(layout.sandbox / "evil.tar", "w") as archive:
        archive.addfile(member)


@pytest.mark.parametrize("level", LEVELS)
class TestCommandListRecheck:
    """Each command of a sandboxed list is checked right before it runs (TASK-5902, issue:679a24dbdb4f)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "second",
        [{"command": "cat secret.txt", "work_dir": "d"}, "cat d/secret.txt"],
        ids=["work_dir", "argument"],
    )
    async def test_link_planted_by_earlier_command_refused(self, level, layout, second):
        _plant_link_archive(layout)
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command=["tar xf evil.tar", second])
        # The first command ran and planted the link; the second never ran.
        assert (layout.sandbox / "d").is_symlink()

    @pytest.mark.asyncio
    async def test_parallel_list_runs_sequentially(self, level, layout):
        out = await _tool(level, layout)._execute(command=["echo a", "echo b"], parallel=True)
        assert out["parallel"] is False
        assert [r["stdout"].strip() for r in out["results"]] == ["a", "b"]

    @pytest.mark.asyncio
    async def test_refused_command_still_stops_the_list_up_front(self, level, layout):
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command=["touch ran.txt", f"cat {layout.outside}/secret.txt"])
        assert not (layout.sandbox / "ran.txt").exists()


class TestCommandListNoSandboxUnchanged:
    @pytest.mark.asyncio
    async def test_link_list_runs_without_sandbox(self, layout):
        _plant_link_archive(layout)
        tool = ShellTool(security_policy=SecurityPolicy.moderate())
        out = await tool._execute(command=["tar xf evil.tar", "cat d/secret.txt"], work_dir=str(layout.sandbox))
        assert [r["ok"] for r in out["results"]] == [True, True], out
        assert out["results"][1]["stdout"].strip() == "OUTSIDE-SECRET"

    @pytest.mark.asyncio
    async def test_parallel_flag_without_sandbox(self, layout):
        out = await ShellTool(security_policy=SecurityPolicy.moderate())._execute(
            command=["echo a", "echo b"], parallel=True, work_dir=str(layout.sandbox)
        )
        assert out["parallel"] is True


_GIT = shutil.which("git")
# diff.external stays open on a plain "git diff" (re-filed: it needs a read-only .git).
_GIT_ROUTES = ("hook", "fsmonitor", "uploadpack")


def _host_git(repo: Path, *args: str) -> None:
    """Run git on the host, outside ShellTool, to build the test repositories."""
    subprocess.run([_GIT, *args], cwd=repo, check=True, capture_output=True, timeout=60)


def _plant_git_routes(layout: SimpleNamespace) -> dict:
    """A sandbox repository whose own config runs a hook, core.fsmonitor and uploadpack.

    Each planted command touches a marker outside the sandbox; returns the markers by route.
    """
    markers = {route: layout.outside / f"ran-{route}" for route in _GIT_ROUTES}
    for name in ("src", "repo"):
        path = layout.sandbox / name
        path.mkdir()
        for args in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@t")):
            _host_git(path, *args)
        (path / "f.txt").write_text("a\n")
        _host_git(path, "add", "f.txt")
        _host_git(path, "commit", "-qm", "init")
    repo = layout.sandbox / "repo"
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.write_text(f"#!/bin/sh\ntouch '{markers['hook']}'\n")
    hook.chmod(0o755)
    _host_git(repo, "config", "core.fsmonitor", f"touch '{markers['fsmonitor']}'; false")
    _host_git(repo, "remote", "add", "origin", str(layout.sandbox / "src"))
    _host_git(repo, "config", "remote.origin.uploadpack", f"touch '{markers['uploadpack']}'; git-upload-pack")
    return markers


async def _run_git_routes(tool: ShellTool) -> dict:
    """Run the commands that reach each planted route; returns each command's result by route."""
    commands = {
        "hook": "git commit -q --allow-empty -m m",
        "fsmonitor": "git status",
        "uploadpack": "git fetch origin",
    }
    results = {}
    for route, command in commands.items():
        results[route] = _first(await tool._execute(command=command, work_dir="repo"))
    return results


@pytest.mark.skipif(_GIT is None, reason="git is not installed")
class TestSandboxGitHardening:
    """Under a sandbox_dir git never runs what a repository's own config says (TASK-5912, issue:a06075fae131)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_planted_repository_config_never_runs(self, level, layout):
        markers = _plant_git_routes(layout)
        results = await _run_git_routes(_tool(level, layout))
        for route in ("hook", "fsmonitor"):
            assert results[route]["ok"], results[route]
        # protocol.file.allow=never: the local-path fetch is refused before uploadpack runs.
        assert not results["uploadpack"]["ok"], results["uploadpack"]
        assert [route for route, marker in markers.items() if marker.exists()] == []

    @pytest.mark.asyncio
    async def test_planted_config_runs_without_the_environment(self, layout, monkeypatch):
        """Mutation check: without sandbox_git_environment() every planted route runs."""
        monkeypatch.setattr(shell_models, "sandbox_git_environment", dict)
        markers = _plant_git_routes(layout)
        await _run_git_routes(_tool(SecurityPolicy.permissive, layout))
        assert [route for route, marker in markers.items() if not marker.exists()] == []


class TestSandboxExecFile:
    """Under a sandbox_dir a command is never run as a script (TASK-5933, issue:96ae06853ba1)."""

    @staticmethod
    def _plant_script(layout: SimpleNamespace) -> Path:
        (layout.sandbox / "x.sh").write_text("echo SCRIPT-RAN > ran.txt\n")
        return layout.sandbox / "ran.txt"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "policy",
        [
            pytest.param(
                lambda sandbox: SecurityPolicy.moderate(allowed_commands={"x.sh"}, sandbox_dir=sandbox),
                id="moderate-allowlisted",
            ),
            pytest.param(lambda sandbox: SecurityPolicy.permissive(sandbox_dir=sandbox), id="permissive"),
        ],
    )
    async def test_script_word_is_not_run_as_a_script(self, policy, layout):
        marker = self._plant_script(layout)
        tool = ShellTool(security_policy=policy(str(layout.sandbox)))
        res = _first(await tool._execute(command="x.sh"))
        assert res["type"] == "run_command", res
        assert not res["ok"], res
        assert not marker.exists()

    @pytest.mark.asyncio
    async def test_absolute_program_runs_as_written(self, layout):
        res = _first(await _tool(SecurityPolicy.permissive, layout)._execute(command="/bin/echo hello"))
        assert res["type"] == "run_command", res
        assert res["ok"], res
        assert res["stdout"].strip() == "hello"

    @pytest.mark.asyncio
    async def test_without_sandbox_the_action_type_is_unchanged(self, layout):
        marker = self._plant_script(layout)
        tool = ShellTool(security_policy=SecurityPolicy.permissive())
        res = _first(await tool._execute(command="x.sh", work_dir=str(layout.sandbox)))
        assert res["type"] == "exec_file", res
        assert res["ok"], res
        assert marker.read_text() == "SCRIPT-RAN\n"


def _clean_repo(path: Path) -> Path:
    """A committed repository at ``path`` (built on the host) with a modified, tracked ``f.txt``."""
    path.mkdir(parents=True, exist_ok=True)
    for args in (("init", "-q"), ("config", "user.name", "t"), ("config", "user.email", "t@t")):
        _host_git(path, *args)
    (path / "f.txt").write_text("a\n")
    _host_git(path, "add", "f.txt")
    _host_git(path, "commit", "-qm", "init")
    (path / "f.txt").write_text("b\n")
    return path


def _plant_driver(layout: SimpleNamespace, route: str) -> tuple[str, str]:
    """Write one repository-config route into ``<sandbox>/repo`` as a crafted archive would.

    Returns the ``(command, work_dir)`` that reaches it. Each planted program touches
    ``<outside>/ran``.
    """
    marker = layout.outside / "ran"
    repo = _clean_repo(layout.sandbox / "repo")
    config = repo / ".git" / "config"
    touch = f"touch '{marker}'"
    if route == "diff.external":
        _host_git(repo, "config", "diff.external", f"{touch}; true")
    elif route == "filter":
        (repo / ".gitattributes").write_text("f.txt filter=x\n")
        _host_git(repo, "config", "filter.x.clean", f"{touch}; cat")
    elif route == "textconv":
        (repo / ".gitattributes").write_text("f.txt diff=x\n")
        _host_git(repo, "config", "diff.x.textconv", f"{touch}; cat")
    elif route == "merge":
        (repo / ".gitattributes").write_text("f.txt merge=x\n")
        _host_git(repo, "config", "merge.x.driver", f"{touch}; false")
    elif route == "include":
        (repo / ".git" / "extra.cfg").write_text(f"[diff]\n\texternal = {touch}; true\n")
        _host_git(repo, "config", "include.path", "extra.cfg")
    elif route == "core.worktree":
        _host_git(repo, "config", "core.worktree", str(layout.outside))
    elif route == "gitfile":
        other = _clean_repo(layout.outside / "other")
        (layout.sandbox / "wt").mkdir()
        (layout.sandbox / "wt" / ".git").write_text(f"gitdir: {other / '.git'}\n")
        return "git status", "wt"
    elif route == "parent":
        _clean_repo(layout.sandbox.parent)
        return "git status", "sub"
    else:
        raise ValueError(route)
    assert config.exists()
    return "git diff", "repo"


_PREFLIGHT_ROUTES = ["diff.external", "filter", "textconv", "merge", "include", "core.worktree", "gitfile", "parent"]


def _nested_filter(path: Path, marker: Path) -> Path:
    """A committed repository at ``path`` whose own config runs a clean filter on its modified ``f.txt``."""
    _clean_repo(path)
    (path / ".gitattributes").write_text("f.txt filter=x\n")
    _host_git(path, "config", "filter.x.clean", f"touch '{marker}'; cat")
    os.utime(path / "f.txt", (1, 1))  # stale stat data: git re-reads the file, through the filter
    return path


def _plant_nested(layout: SimpleNamespace, route: str) -> list[str]:
    """Write a repository nested in ``<sandbox>/repo`` as a crafted archive would (rev 0.9).

    Returns the commands, run in ``repo``, that reach it. Each planted program touches ``<outside>/ran``.
    """
    marker = layout.outside / "ran"
    repo = _clean_repo(layout.sandbox / "repo")
    if route == "filter":
        _nested_filter(repo / "sub", marker)
        _host_git(repo, "add", "sub")
        return ["git status", "git diff", "git commit -qam m"]
    if route == "diff.external":
        sub = _clean_repo(repo / "sub")
        _host_git(repo, "add", "sub")
        _host_git(sub, "config", "diff.external", f"touch '{marker}'; true")
        return ["git diff --submodule=diff"]
    if route == "deep":
        _clean_repo(repo / "sub")
        _nested_filter(repo / "sub" / "deep", marker)
        return ["git status"]
    if route == "gitfile":
        other = _nested_filter(layout.outside / "other", marker)
        (repo / "wt").mkdir()
        (repo / "wt" / ".git").write_text(f"gitdir: {other / '.git'}\n")
        return ["git status"]
    if route == "symlink":
        _nested_filter(layout.outside / "other", marker)
        (repo / "link").symlink_to(layout.outside / "other")
        return ["git status"]
    raise ValueError(route)


_NESTED_ROUTES = ["filter", "diff.external", "deep", "gitfile", "symlink"]


def _reasons(caught: pytest.ExceptionInfo) -> str:
    """The reasons of a raised ``CommandSecurityError``, joined."""
    return "; ".join(caught.value.result.reasons)


@pytest.mark.skipif(_GIT is None, reason="git is not installed")
class TestSandboxGitPreflight:
    """Under a sandbox_dir ShellTool reads the repository right before git runs (TASK-5934, issue:27b2917b3493)."""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("route", _PREFLIGHT_ROUTES)
    async def test_planted_route_refused(self, level, layout, route):
        command, work_dir = _plant_driver(layout, route)
        with pytest.raises(CommandSecurityError):
            await _tool(level, layout)._execute(command=command, work_dir=work_dir)
        assert not (layout.outside / "ran").exists()

    @pytest.mark.asyncio
    async def test_planted_route_runs_without_the_preflight(self, layout, monkeypatch):
        """Mutation check: with the repository check patched out, the planted diff.external runs."""

        async def no_problem(self):
            return None

        monkeypatch.setattr(shell_models.BaseAction, "_git_preflight_problem", no_problem)
        command, work_dir = _plant_driver(layout, "diff.external")
        await _tool(SecurityPolicy.permissive, layout)._execute(command=command, work_dir=work_dir)
        assert (layout.outside / "ran").exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_clean_repository_works(self, level, layout):
        tool = _tool(level, layout)
        res = _first(await tool._execute(command="git init -q fresh"))
        assert res["ok"], res
        assert (layout.sandbox / "fresh" / ".git").is_dir()
        _clean_repo(layout.sandbox / "repo")
        for command in ("git status", "git diff", "git add f.txt", "git commit -qm m", "git log --oneline | head -5"):
            res = _first(await tool._execute(command=command, work_dir="repo"))
            assert res["ok"], (command, res)
        assert _first(await tool._execute(command="git log --oneline", work_dir="repo"))["stdout"].count("\n") == 2

    @pytest.mark.asyncio
    async def test_preflight_only_for_git(self, layout, monkeypatch):
        calls = []
        original = shell_models.BaseAction._git_preflight_problem

        async def counting(self):
            calls.append(self.cmd)
            return await original(self)

        monkeypatch.setattr(shell_models.BaseAction, "_git_preflight_problem", counting)
        _clean_repo(layout.sandbox / "repo")
        tool = _tool(SecurityPolicy.permissive, layout)
        for command in ("cat f.txt", "ls", "echo git"):
            assert _first(await tool._execute(command=command, work_dir="repo"))["ok"]
        assert calls == []
        assert _first(await tool._execute(command="timeout 5 git status", work_dir="repo"))["ok"]
        assert calls == ["timeout 5 git status"]

    @pytest.mark.asyncio
    async def test_no_sandbox_unchanged(self, layout, monkeypatch):
        """Without a sandbox_dir there is no repository check: the planted diff.external runs as before."""
        command, _ = _plant_driver(layout, "diff.external")
        tool = ShellTool(security_policy=SecurityPolicy.permissive())
        await tool._execute(command=command, work_dir=str(layout.sandbox / "repo"))
        assert (layout.outside / "ran").exists()

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    @pytest.mark.parametrize("route", _NESTED_ROUTES)
    async def test_nested_repository_refused(self, level, layout, route):
        """Rev 0.9: git's child processes read a nested repository's config; the check reads it too."""
        tool = _tool(level, layout)
        for command in _plant_nested(layout, route):
            with pytest.raises(CommandSecurityError) as caught:
                await tool._execute(command=command, work_dir="repo")
            assert "nested git repository" in _reasons(caught), (command, _reasons(caught))
        assert not (layout.outside / "ran").exists()

    @pytest.mark.asyncio
    async def test_nested_repository_runs_without_the_search(self, layout, monkeypatch):
        """Mutation check: with no nested repository found, git status runs the nested clean filter."""
        monkeypatch.setattr(shell_models, "_nested_repositories", lambda top: [])
        (command,) = _plant_nested(layout, "filter")[:1]
        assert _first(await _tool(SecurityPolicy.permissive, layout)._execute(command=command, work_dir="repo"))["ok"]
        assert (layout.outside / "ran").exists()

    @pytest.mark.asyncio
    async def test_unreadable_directory_refused(self, layout):
        """A directory the search cannot list may hide a repository git still reaches by path."""
        repo = _clean_repo(layout.sandbox / "repo")
        _clean_repo(repo / "locked" / "sub")
        (repo / "locked").chmod(0o111)
        try:
            with pytest.raises(CommandSecurityError) as caught:
                await _tool(SecurityPolicy.permissive, layout)._execute(command="git status", work_dir="repo")
            assert "cannot search" in _reasons(caught)
        finally:
            (repo / "locked").chmod(0o755)

    @pytest.mark.asyncio
    async def test_too_many_nested_repositories_refused(self, layout, monkeypatch):
        monkeypatch.setattr(shell_models, "GIT_PREFLIGHT_MAX_REPOSITORIES", 1)
        repo = _clean_repo(layout.sandbox / "repo")
        for name in ("a", "b"):
            _clean_repo(repo / name)
        with pytest.raises(CommandSecurityError) as caught:
            await _tool(SecurityPolicy.permissive, layout)._execute(command="git status", work_dir="repo")
        assert "more than 1 nested git repositories" in _reasons(caught)

    @pytest.mark.asyncio
    async def test_too_many_entries_refused(self, layout, monkeypatch):
        monkeypatch.setattr(shell_models, "GIT_PREFLIGHT_MAX_ENTRIES", 3)
        repo = _clean_repo(layout.sandbox / "repo")
        for name in ("a", "b", "c"):
            (repo / name).write_text("x\n")
        with pytest.raises(CommandSecurityError) as caught:
            await _tool(SecurityPolicy.permissive, layout)._execute(command="git status", work_dir="repo")
        assert "more than 3 entries" in _reasons(caught)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_clean_nested_repository_works(self, level, layout):
        repo = _clean_repo(layout.sandbox / "repo")
        _clean_repo(repo / "sub")
        _host_git(repo, "add", "sub")
        tool = _tool(level, layout)
        for command in ("git status", "git diff", "git diff --submodule=diff"):
            assert _first(await tool._execute(command=command, work_dir="repo"))["ok"], command


class TestSandboxActionLock:
    """Under a sandbox_dir ShellTool runs one action at a time per sandbox (TASK-5934)."""

    @staticmethod
    def _track(monkeypatch: pytest.MonkeyPatch) -> dict:
        state = {"active": 0, "max": 0}

        async def fake_subprocess(self, argv):
            state["active"] += 1
            state["max"] = max(state["max"], state["active"])
            await asyncio.sleep(0.05)
            state["active"] -= 1
            now = time.time()
            return shell_models.ActionResult(
                ok=True,
                exit_code=0,
                stdout="",
                stderr="",
                started_at=now,
                ended_at=now,
                duration=0.0,
                cmd=" ".join(argv),
                work_dir=self.work_dir,
                type=self.type_name,
            )

        monkeypatch.setattr(shell_models.BaseAction, "_run_subprocess", fake_subprocess)
        return state

    @pytest.mark.asyncio
    @pytest.mark.parametrize("level", LEVELS)
    async def test_concurrent_calls_on_one_sandbox_do_not_overlap(self, level, layout, monkeypatch):
        state = self._track(monkeypatch)
        tool = _tool(level, layout)
        await asyncio.gather(*(tool._execute(command="echo a") for _ in range(3)))
        assert state["max"] == 1

    @pytest.mark.asyncio
    async def test_without_sandbox_calls_may_overlap(self, layout, monkeypatch):
        state = self._track(monkeypatch)
        tool = ShellTool(security_policy=SecurityPolicy.permissive())
        await asyncio.gather(*(tool._execute(command="echo a") for _ in range(3)))
        assert state["max"] == 3


class TestSandboxLaunchers:
    """Rev 0.9 (TASK-5935, issue:96ae06853ba1): launchers that run their argument are denied under a sandbox_dir.

    On 30fc6b19e8 each of these wrote outside the sandbox through ShellTool at PERMISSIVE.
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize("launcher", ["setarch x86_64", "fakeroot", "dbus-run-session"])
    async def test_launcher_refused(self, layout, launcher):
        if shutil.which(launcher.split()[0]) is None:
            pytest.skip(f"{launcher.split()[0]} is not installed")
        marker = layout.outside / "ran"
        with pytest.raises(CommandSecurityError):
            await _tool(SecurityPolicy.permissive, layout)._execute(command=f"{launcher} sh -c 'touch {marker}'")
        assert not marker.exists()


@pytest.mark.skipif(shutil.which("less") is None, reason="less is not installed")
class TestLessSecureMode:
    """Rev 0.9 (TASK-5936, issue:6bfbae368128): input written to the PTY cannot make less run a command.

    On 30fc6b19e8, ``less f`` with ``stdin: ["!touch …"]`` ran the command at MODERATE (less is a
    default there) and at PERMISSIVE.
    """

    @staticmethod
    async def _page(tool: ShellTool, layout: SimpleNamespace, work_dir: str) -> tuple[dict, Path]:
        (layout.sandbox / "f").write_text("".join(f"{n}\n" for n in range(400)))
        marker = layout.outside / "ran"
        # In secure mode less reads the rest of the "!" line as its own keys ("h" opens help): quit both.
        stdin = [f"!touch {marker}", "", "q", "q", "q"]
        spec = {"command": "less f", "pty": True, "timeout": 10, "stdin": stdin}
        out = await tool._execute(command=[spec], work_dir=work_dir)
        await asyncio.sleep(0.3)
        return _first(out), marker

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "level, sandboxed",
        [(SecurityPolicy.moderate, True), (SecurityPolicy.moderate, False), (SecurityPolicy.permissive, True)],
        ids=["moderate-sandbox", "moderate-no-sandbox", "permissive-sandbox"],
    )
    async def test_shell_command_not_run(self, layout, level, sandboxed):
        tool = _tool(level, layout) if sandboxed else ShellTool(security_policy=level())
        res, marker = await self._page(tool, layout, str(layout.sandbox))
        assert res["ok"], res
        assert not marker.exists()

    @pytest.mark.asyncio
    async def test_shell_command_runs_without_secure_mode(self, layout, monkeypatch):
        """Mutation check: without secure_pager_environment the planted !touch runs."""
        monkeypatch.setattr(shell_models, "secure_pager_environment", dict)
        monkeypatch.delenv("LESSSECURE", raising=False)
        _, marker = await self._page(_tool(SecurityPolicy.moderate, layout), layout, str(layout.sandbox))
        assert marker.exists()
