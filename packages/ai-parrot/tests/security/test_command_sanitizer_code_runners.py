"""CommandSanitizer rev 0.8 (FEAT-939, TASK-5933, issue:96ae06853ba1): code runners and their options.

- PERMISSIVE under a ``sandbox_dir`` denies the interpreters, package and build runners, ``rg``, ``fd``,
  ``man``, ``ag``, ``ack``, the vi family and ``ed``, a caller's ``denied_commands`` set included.
- At every level: the ``rg``/``fd``/``man``/``ag``/``ack`` options that run a command, the vi family and
  ``ed`` (editor commands, ``!cmd`` included), and the variables that set those options.

Every deny case was ALLOWED on ``f5fe016825``, the FEAT-939 tip before rev 0.8, except ``fd --exec id``
(the ``exec`` pattern already refused it).
"""

from __future__ import annotations

import pytest

from parrot.security.command_sanitizer import (
    CommandSanitizer,
    CommandVerdict,
    SecurityPolicy,
    ValidationResult,
    secure_pager_environment,
)

# Spec rev 0.8, item 1: the names PERMISSIVE denies under a sandbox_dir.
SANDBOX_PERMISSIVE_DENIED = (
    "python python2 python2.7 python3 python3.0 python3.12 python3.19 pypy pypy3 pip pip2 pip3 pip3.0 pip3.19"
    " pipx uv uvx node nodejs npm npx pnpm yarn deno bun make gmake cmake ninja rg fd fdfind man ag ack ack-grep"
    " ed vi vim nvim ex view vimdiff rvim rview gvim gview evim eview gvimdiff vim.basic vim.tiny vim.nox vim.gtk3"
).split()
VI_FAMILY = (
    "vi vim nvim ex view vimdiff rvim rview gvim gview evim eview gvimdiff vim.basic vim.tiny vim.nox vim.gtk3"
).split()
RUNNERS = {"rg", "fd", "fdfind", "man", "ag", "ack", "ack-grep", "vim", "ex", "ed"}
EXEC_MARKER = "runs a command the sanitizer does not check"
EDITOR_MARKER = "reads editor commands"
VARIABLE_MARKER = "can make a program run a command"
DENIED_MARKER = "is explicitly denied"


def _verdict(sanitizer: CommandSanitizer, command: str) -> ValidationResult:
    return sanitizer.validate(command)


def _refused(result: ValidationResult, marker: str) -> bool:
    """DENIED, with ``marker`` in one of the reasons."""
    return result.verdict is CommandVerdict.DENIED and any(marker in reason for reason in result.reasons)


class TestPermissiveSandboxDenied:
    """PERMISSIVE with a ``sandbox_dir`` denies the code runners (issue:96ae06853ba1)."""

    DENIED = [
        # The issue's repros.
        "rg --pre sh foo .",
        "fd -x id",
        "man -P sh ls",
        "ag --pager sh foo",
        "ack --pager=sh foo",
        "vim -c ':!id' x",
        # Interpreters and runners, also behind a launcher.
        "node -e \"require('child_process').execSync('id')\"",
        "python3 x.py",
        "python3.12 x.py",
        "make",
        "npx x",
        "env node -v",
        "timeout 5 python3 x.py",
    ]
    ALLOWED_WITHOUT_SANDBOX = ["python3 x.py", "node -v", "make", "rg foo"]

    @pytest.mark.parametrize("command", DENIED)
    def test_denied_under_sandbox(self, tmp_path, command):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = _verdict(sanitizer, command)
        assert _refused(result, DENIED_MARKER), (command, result.reasons)

    @pytest.mark.parametrize("name", SANDBOX_PERMISSIVE_DENIED)
    def test_every_listed_name_is_denied(self, tmp_path, name):
        assert name in SecurityPolicy.permissive(sandbox_dir=str(tmp_path)).denied_commands

    @pytest.mark.parametrize("command", ALLOWED_WITHOUT_SANDBOX)
    def test_allowed_without_sandbox(self, command):
        result = _verdict(CommandSanitizer(SecurityPolicy.permissive()), command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    @pytest.mark.parametrize("command", ["ls", "cat notes.txt", "grep -n x notes.txt"])
    def test_ordinary_commands_stay_allowed_under_sandbox(self, tmp_path, command):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = _verdict(sanitizer, command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    def test_custom_denied_set_gets_the_sandbox_names_and_is_not_mutated(self, tmp_path):
        denied = {"foo"}
        policy = SecurityPolicy.permissive(denied_commands=denied, sandbox_dir=str(tmp_path))
        assert denied == {"foo"}
        assert {"foo", "python3", "make", "vim"} <= policy.denied_commands

    def test_custom_denied_set_without_sandbox_is_used_as_is(self):
        denied = {"foo"}
        policy = SecurityPolicy.permissive(denied_commands=denied)
        assert policy.denied_commands == {"foo"}


@pytest.mark.parametrize("sandboxed", [False, True], ids=["no-sandbox", "sandbox"])
class TestCodeRunnerOptions:
    """Options that run a command, the vi family and ``ed``: refused at every level (allowlisted here)."""

    DENIED = [
        ("rg --pre sh foo", EXEC_MARKER),
        ("rg --pre=./x foo", EXEC_MARKER),
        ("rg --hostname-bin=sh foo", EXEC_MARKER),
        ("rg --host sh foo", EXEC_MARKER),
        ("fd -x id", EXEC_MARKER),
        ("fd -X id", EXEC_MARKER),
        ("fd --exec id", ""),
        ("fd --exec=id", EXEC_MARKER),
        ("fd --exec-batch id", EXEC_MARKER),
        ("fd --exec-b id", EXEC_MARKER),
        ("fd -Hx id", EXEC_MARKER),
        ("fdfind -x id", EXEC_MARKER),
        ("man -P sh ls", EXEC_MARKER),
        ("man --pager=sh ls", EXEC_MARKER),
        ("man --pag sh ls", EXEC_MARKER),
        ("man -Hfirefox ls", EXEC_MARKER),
        ("man --html ls", EXEC_MARKER),
        ("man -C cfg ls", EXEC_MARKER),
        ("man --conf=cfg ls", EXEC_MARKER),
        ("man -kP sh ls", EXEC_MARKER),
        ("ag --pager sh foo", EXEC_MARKER),
        ("ag --pag=sh foo", EXEC_MARKER),
        ("ack --pager=sh foo", EXEC_MARKER),
        ("ack-grep --pager=sh foo", EXEC_MARKER),
        ("vim x", EDITOR_MARKER),
        ("ex x", EDITOR_MARKER),
        ("ed x", EDITOR_MARKER),
    ]
    ALLOWED = [
        "rg --pre-glob '*.gz' foo",
        "rg -n foo",
        "fd -e py",
        "fd -tx",
        "fd -H foo",
        "man ls",
        "man -k printf",
        "ag --nopager foo",
        "ack --nopager foo",
    ]

    @staticmethod
    def _sanitizer(sandboxed: bool, tmp_path) -> CommandSanitizer:
        sandbox_dir = str(tmp_path) if sandboxed else None
        return CommandSanitizer(SecurityPolicy.restrictive(allowed_commands=set(RUNNERS), sandbox_dir=sandbox_dir))

    @pytest.mark.parametrize("command, marker", DENIED)
    def test_denied(self, sandboxed, tmp_path, command, marker):
        result = _verdict(self._sanitizer(sandboxed, tmp_path), command)
        assert _refused(result, marker), (command, result.reasons)

    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, sandboxed, tmp_path, command):
        result = _verdict(self._sanitizer(sandboxed, tmp_path), command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    @pytest.mark.parametrize("name", VI_FAMILY)
    def test_vi_family_refused_at_permissive(self, sandboxed, tmp_path, name):
        sandbox_dir = str(tmp_path) if sandboxed else None
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=sandbox_dir))
        result = _verdict(sanitizer, f"{name} notes.txt")
        assert result.verdict is CommandVerdict.DENIED, (name, result.reasons)
        if not sandboxed:
            assert _refused(result, EDITOR_MARKER), (name, result.reasons)


class TestCodeRunnerVariables:
    """Variables that set rg/ack/man options or programs (PERMISSIVE without a sandbox_dir runs these programs)."""

    VARIABLES = [
        "RIPGREP_CONFIG_PATH",
        "ACK_OPTIONS",
        "ACKRC",
        "ACK_PAGER",
        "ACK_PAGER_COLOR",
        "MANROFFOPT",
        "GROFF_BIN_PATH",
        "GROFF_COMMAND_PREFIX",
    ]

    @pytest.mark.parametrize("name", VARIABLES)
    def test_prefix_assignment_refused(self, name):
        result = _verdict(CommandSanitizer(SecurityPolicy.permissive()), f"{name}=x rg foo")
        assert _refused(result, VARIABLE_MARKER), (name, result.reasons)

    @pytest.mark.parametrize("name", VARIABLES)
    def test_export_refused(self, name):
        result = _verdict(CommandSanitizer(SecurityPolicy.permissive()), f"export {name}=x; ack foo")
        assert _refused(result, f"sets '{name}'"), (name, result.reasons)

    def test_env_launcher_assignment_refused_when_allowlisted(self):
        sanitizer = CommandSanitizer(SecurityPolicy.moderate(allowed_commands={"env", "ack"}))
        result = _verdict(sanitizer, "env ACK_OPTIONS=--pager=sh ack foo")
        assert _refused(result, VARIABLE_MARKER), result.reasons

    def test_unrelated_assignment_still_allowed(self):
        result = _verdict(CommandSanitizer(SecurityPolicy.permissive()), "LC_ALL=C rg foo")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


# Spec rev 0.9, Module 21 (TASK-5935): the code runners rev 0.8 missed. "setarch", "fakeroot" and
# "dbus-run-session" wrote outside the sandbox through ShellTool on 30fc6b19e8.
MORE_RUNNERS = (
    "tclsh wish julia R Rscript guile racket pwsh java jshell groovy scala kotlin erl escript elixir iex ghci runghc"
    " runhaskell ocaml swipl emacs m4 lua5.1 lua5.2 lua5.3 lua5.4 luajit sqlite3 psql mysql mariadb ftp lftp mail"
    " mailx pg cargo rustc go gcc cc c++ g++ clang clang++ javac mvn gradle sbt ant rake just bundle gem composer"
    " dotnet swift meson scons bazel setarch linux32 linux64 i386 x86_64 uname26 fakeroot fakeroot-sysv"
    " fakeroot-tcp dbus-run-session dbus-launch valgrind faketime xvfb-run catchsegv proot firejail bwrap nsenter"
    " runuser chroot capsh tmux screen byobu dtach abduco gcc-4 gcc-13 gcc-19 g++-13 clang-3 clang-18 clang-24"
    " clang++-18"
).split()
# Denied without a sandbox_dir already (PERMISSIVE's base denylist).
BASE_DENIED = {"nsenter", "runuser", "chroot"}


class TestPermissiveSandboxMoreRunners:
    """Rev 0.9: PERMISSIVE with a ``sandbox_dir`` also denies these code runners (issue:96ae06853ba1)."""

    @pytest.mark.parametrize("name", MORE_RUNNERS)
    def test_denied_under_sandbox(self, tmp_path, name):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = _verdict(sanitizer, f"{name} x")
        assert _refused(result, DENIED_MARKER), (name, result.reasons)

    @pytest.mark.parametrize(
        "command",
        [
            "setarch x86_64 sh -c 'touch /tmp/x'",
            "fakeroot sh -c id",
            "dbus-run-session sh -c id",
            "env tmux new -d id",
            "timeout 5 cargo run",
            "ls | sqlite3 db",
        ],
    )
    def test_denied_in_context(self, tmp_path, command):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = _verdict(sanitizer, command)
        assert _refused(result, DENIED_MARKER), (command, result.reasons)

    @pytest.mark.parametrize("name", sorted(set(MORE_RUNNERS) - BASE_DENIED))
    def test_allowed_without_sandbox(self, name):
        result = _verdict(CommandSanitizer(SecurityPolicy.permissive()), f"{name} x")
        assert result.verdict is CommandVerdict.ALLOWED, (name, result.reasons)

    @pytest.mark.parametrize("command", ["cat go.mod", "grep cargo notes.txt", "ls tmux"])
    def test_names_as_arguments_stay_allowed(self, tmp_path, command):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = _verdict(sanitizer, command)
        assert result.verdict is CommandVerdict.ALLOWED, (command, result.reasons)

    def test_custom_denied_set_gets_them(self, tmp_path):
        policy = SecurityPolicy.permissive(denied_commands={"foo"}, sandbox_dir=str(tmp_path))
        assert {"foo", "setarch", "fakeroot", "chroot", "tmux", "gcc"} <= policy.denied_commands


LESS_MARKER = "keeps less from running commands"


@pytest.mark.parametrize("sandboxed", [False, True], ids=["no-sandbox", "sandbox"])
@pytest.mark.parametrize("level", ["moderate", "permissive"])
class TestLessSecureMode:
    """Rev 0.9 (TASK-5936, issue:6bfbae368128): ShellTool runs every command with LESSSECURE=1.

    ``env -u LESSSECURE`` was ALLOWED at MODERATE and PERMISSIVE on 30fc6b19e8.
    """

    @staticmethod
    def _sanitizer(level: str, sandboxed: bool, tmp_path) -> CommandSanitizer:
        factory = getattr(SecurityPolicy, level)
        return CommandSanitizer(factory(sandbox_dir=str(tmp_path)) if sandboxed else factory())

    @pytest.mark.parametrize(
        "command",
        [
            "env -u LESSSECURE less f",
            "env --unset=LESSSECURE git log",
            "env -uLESSSECURE less f",
            "env -u LC_ALL -u LESSSECURE less f",
        ],
    )
    def test_unset_refused(self, level, sandboxed, tmp_path, command):
        result = _verdict(self._sanitizer(level, sandboxed, tmp_path), command)
        assert _refused(result, LESS_MARKER), (command, result.reasons)

    def test_unrelated_unset_keeps_its_verdict(self, level, sandboxed, tmp_path):
        result = _verdict(self._sanitizer(level, sandboxed, tmp_path), "env -u LC_ALL less f")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


def test_secure_pager_environment():
    env = secure_pager_environment()
    assert env == {"LESSSECURE": "1"}
    env["LESSSECURE"] = "0"
    assert secure_pager_environment() == {"LESSSECURE": "1"}
