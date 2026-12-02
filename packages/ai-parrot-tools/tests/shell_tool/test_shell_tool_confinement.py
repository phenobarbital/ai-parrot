"""ShellTool work_dir / env confinement under a sandbox_dir policy (FEAT-939, TASK-5879).

Regression tests for issue:3620bd888c1c: ShellTool validated only the command
string, while the LLM-supplied ``work_dir`` and ``env`` decided where and how it
ran. The process ``HOME`` is pinned to a temp dir in every test, so the
``/bin/sh -lc`` login shell never sources the developer's real ``~/.profile``.
"""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from parrot.tools.shell_tool import CommandSecurityError, SecurityPolicy, ShellTool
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
