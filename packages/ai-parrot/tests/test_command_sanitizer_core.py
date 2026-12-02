"""Tests for the relocated CommandSanitizer engine (FEAT-252 / TASK-1611).

Verifies:
- Import resolves from parrot.security.command_sanitizer (new home)
- Re-export shim from parrot_tools.shell_tool.security yields the same objects
- Verdict parity: RESTRICTIVE / MODERATE / PERMISSIVE behaviour is unchanged
"""

from __future__ import annotations

import time

import pytest

from parrot.security.command_sanitizer import (
    CommandSanitizer,
    CommandVerdict,
    SecurityLevel,
    SecurityPolicy,
    ValidationResult,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_sanitizer(level: str = "restrictive", allowed=None) -> CommandSanitizer:
    if level == "restrictive":
        return CommandSanitizer(SecurityPolicy.restrictive(allowed_commands=allowed or set()))
    if level == "moderate":
        return CommandSanitizer(SecurityPolicy.moderate())
    if level == "permissive":
        return CommandSanitizer(SecurityPolicy.permissive())
    raise ValueError(level)


# ---------------------------------------------------------------------------
# Test suite
# ---------------------------------------------------------------------------


class TestRelocatedEngine:
    """Smoke tests for the relocated core engine."""

    def test_core_import_resolves(self):
        """The relocated module is importable from its new location."""
        assert SecurityLevel.RESTRICTIVE.value == "restrictive"
        assert SecurityLevel.MODERATE.value == "moderate"
        assert SecurityLevel.PERMISSIVE.value == "permissive"

    def test_shell_tool_reexport_is_same_object(self):
        """parrot_tools.shell_tool.security re-exports the same class objects."""
        from parrot_tools.shell_tool.security import CommandSanitizer as ShimCS
        from parrot_tools.shell_tool.security import SecurityPolicy as ShimSP

        assert ShimCS is CommandSanitizer
        assert ShimSP is SecurityPolicy

    def test_shell_tool_shim_all_symbols(self):
        """All expected symbols are re-exported from the shim."""
        import parrot_tools.shell_tool.security as shim

        for name in (
            "SecurityLevel",
            "CommandVerdict",
            "ValidationResult",
            "CommandRule",
            "CommandSecurityError",
            "SecurityPolicy",
            "CommandSanitizer",
            "SecureShellMixin",
        ):
            assert hasattr(shim, name), f"missing {name!r} in shim"


class TestVerdictParity:
    """Verify RESTRICTIVE / MODERATE / PERMISSIVE produce identical verdicts before and after relocation."""

    def test_restrictive_denies_unlisted(self):
        """RESTRICTIVE policy denies any command not in the explicit allowlist."""
        pol = SecurityPolicy.restrictive(allowed_commands={"ls"})
        san = CommandSanitizer(pol)
        assert san.validate("rm -rf /").is_denied
        assert san.validate("ls").is_allowed

    def test_restrictive_only_allows_listed(self):
        pol = SecurityPolicy.restrictive(allowed_commands={"ls", "git"})
        san = CommandSanitizer(pol)
        assert san.validate("git status").is_allowed
        assert san.validate("curl http://example.com").is_denied

    def test_moderate_allows_safe_defaults(self):
        san = _make_sanitizer("moderate")
        assert san.validate("ls -la").is_allowed
        assert san.validate("grep foo bar.txt").is_allowed

    def test_moderate_denies_dangerous(self):
        san = _make_sanitizer("moderate")
        result = san.validate("sudo rm -rf /")
        assert result.is_denied

    def test_permissive_allows_most(self):
        san = _make_sanitizer("permissive")
        assert san.validate("cat /etc/hostname").is_allowed

    def test_permissive_still_denies_hardcoded(self):
        san = _make_sanitizer("permissive")
        # sudo is in the default denied set even for permissive
        result = san.validate("sudo bash")
        assert result.is_denied

    def test_validation_result_shape(self):
        """ValidationResult has the expected attributes."""
        pol = SecurityPolicy.restrictive(allowed_commands={"ls"})
        san = CommandSanitizer(pol)
        result = san.validate("ls")
        assert isinstance(result, ValidationResult)
        assert result.verdict == CommandVerdict.ALLOWED
        assert result.is_allowed
        assert not result.is_denied
        assert result.risk_score == 0.0

    def test_risk_score_nonzero_on_deny(self):
        pol = SecurityPolicy.restrictive(allowed_commands=set())
        san = CommandSanitizer(pol)
        result = san.validate("rm -rf /")
        assert result.is_denied
        assert result.risk_score > 0.0

    def test_validate_batch(self):
        san = _make_sanitizer("moderate")
        results = san.validate_batch(["ls", "sudo rm"])
        assert results[0].is_allowed
        assert results[1].is_denied


class TestSecureShellMixin:
    """SecureShellMixin stays in shell_tool and still works via re-export."""

    def test_mixin_validate_without_policy(self):
        from parrot_tools.shell_tool.security import SecureShellMixin, CommandVerdict

        class FakeShell(SecureShellMixin):
            pass

        shell = FakeShell()
        result = shell.validate_command("rm -rf /")
        assert result.verdict == CommandVerdict.ALLOWED  # no policy → all allowed

    def test_mixin_with_policy_denies(self):
        from parrot_tools.shell_tool.security import SecureShellMixin, CommandSecurityError

        class FakeShell(SecureShellMixin):
            pass

        shell = FakeShell()
        shell.set_security_policy(SecurityPolicy.restrictive(allowed_commands={"ls"}))
        with pytest.raises(CommandSecurityError):
            shell.assert_command_safe("rm -rf /")


# ---------------------------------------------------------------------------
# FEAT-939 / TASK-5880: the sandbox layer checks the paths the shell words name
# (issue:0cbd4c82688f, issue:5ecad43d6fe7, issue:7f05aaf6b531, issue:303def078376)
# ---------------------------------------------------------------------------


@pytest.fixture(params=["moderate", "permissive"])
def sandboxed(request, tmp_path, monkeypatch):
    """Return ``(sanitizer, sandbox)`` with the sandbox at ``$HOME/work``."""
    home = tmp_path / "home"
    sandbox = home / "work"
    sandbox.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    factory = getattr(SecurityPolicy, request.param)
    return CommandSanitizer(factory(sandbox_dir=str(sandbox))), sandbox


def _outside(result: ValidationResult) -> bool:
    return any("resolves outside sandbox" in r for r in result.reasons)


class TestSandboxGluedPaths:
    """Paths glued to a flag, after ``=``, or a bare ``..`` (issue:0cbd4c82688f)."""

    @pytest.mark.parametrize(
        "command",
        [
            "sort -o/opt/out x.txt",
            "grep -f/opt/patterns x.txt",
            "grep --file=/opt/patterns x.txt",
            "grep -rf/opt/patterns x.txt",
            "cat x=/opt/y",
            "sort -o~/.profile x.txt",
            "cp x.txt of=~/.profile",
            "sort -o.. x.txt",
            "ls ..",
            "grep -r token ..",
        ],
    )
    def test_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    @pytest.mark.parametrize(
        "command",
        [
            "sort -o./out.txt x.txt",
            "grep --file=patterns/list.txt x.txt",
            "cut -d/ -f2 paths.txt",
            "sort -t/ -k2 paths.txt",
            "ls -la",
            "head -n5 x.txt",
            "ls .",
            "grep -r token .",
            "git log --since=2.weeks",
            "curl --url=https://example.com/x",
        ],
    )
    def test_inside_allowed(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_parent_dir_inside_sandbox_from_subdir(self, sandboxed):
        """``..`` from a working directory one level down stays inside."""
        sanitizer, sandbox = sandboxed
        (sandbox / "sub").mkdir()
        assert sanitizer.validate("ls ..", cwd=str(sandbox / "sub")).verdict is CommandVerdict.ALLOWED

    def test_validate_path_parent_dir(self, sandboxed):
        sanitizer, _ = sandboxed
        assert sanitizer.validate_path("..").is_denied
        assert sanitizer.validate_path("sub/file.txt").is_allowed


class TestSandboxShellExpansion:
    """``$``-expansions: the target cannot be known, so deny (issue:0cbd4c82688f)."""

    @pytest.mark.parametrize("command", ["cat $HOME/x", "cat ${HOME}/x", "ls $HOME", 'cp x.txt "$HOME"'])
    def test_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("shell expansion" in r for r in result.reasons)

    @pytest.mark.parametrize(
        "command",
        ["awk '{print $1}' f.txt", "grep 'end$' f.txt", 'grep "end$" f.txt', "grep end\\$ f.txt"],
    )
    def test_quoted_dollar_allowed(self, sandboxed, command):
        sanitizer, _ = sandboxed
        assert sanitizer.validate(command).verdict is CommandVerdict.ALLOWED


class TestSandboxGlobs:
    """Globs the shell expands to ``..`` or through a symlink (issue:5ecad43d6fe7)."""

    @pytest.mark.parametrize(
        "command", ["cat ./.[.]/x", "cat .?/x", "ls .*", "cat ~/work/.[.]/.bashrc", "cat sub/.*/x"]
    )
    def test_dot_component_globs_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("can match '..'" in r for r in result.reasons)

    def test_bracket_glob_denied(self, sandboxed):
        sanitizer, _ = sandboxed
        result = sanitizer.validate("cat [a]/x")
        assert result.verdict is CommandVerdict.DENIED
        assert any("bracket glob" in r for r in result.reasons)

    @pytest.mark.parametrize("command", ["cat {.,}./x", "cat {/opt/x,y}", "ls {a..c}"])
    def test_brace_expansion_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("brace expansion" in r for r in result.reasons)

    def test_glob_through_symlink_denied(self, sandboxed, tmp_path):
        """Each glob match is resolved, so a symlink leaving the sandbox is caught."""
        sanitizer, sandbox = sandboxed
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("s")
        (sandbox / "link").symlink_to(outside, target_is_directory=True)
        result = sanitizer.validate("cat l*/secret.txt")
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    def test_globs_inside_allowed(self, sandboxed):
        sanitizer, sandbox = sandboxed
        (sandbox / "a.txt").write_text("a")
        (sandbox / "sub").mkdir()
        (sandbox / "sub" / "b.txt").write_text("b")
        for command in ["cat *.txt", "cat sub/*.txt", "ls ./*", "find . -name '*.py'"]:
            assert sanitizer.validate(command).verdict is CommandVerdict.ALLOWED, command

    @pytest.mark.parametrize("command", ["grep '.*err' log.txt", 'grep -E ".*err" log.txt', "grep '[.][.]' x"])
    def test_quoted_patterns_allowed(self, sandboxed, command):
        sanitizer, _ = sandboxed
        assert sanitizer.validate(command).verdict is CommandVerdict.ALLOWED


class TestSandboxRedirections:
    """Redirection targets glued to their operator (issue:7f05aaf6b531)."""

    @pytest.mark.parametrize(
        "command",
        [
            "echo x >/opt/out",
            "echo x>/opt/out",
            "echo x >~/.profile",
            "echo x >>../log",
            "cat </opt/x",
            "cat x.txt|tee>/opt/y",
            ">/opt/out echo x",
        ],
    )
    def test_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    @pytest.mark.parametrize(
        "command", ["echo x >out.txt", "ls x 2>/dev/null", "ls x 2> /dev/null", "ls x 2>&1", "echo x >>sub/log"]
    )
    def test_allowed(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestSandboxBareSymlinks:
    """A bare name that is a symlink in the working directory (issue:303def078376)."""

    @pytest.fixture
    def linked(self, sandboxed, tmp_path):
        sanitizer, sandbox = sandboxed
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "secret.txt").write_text("s")
        (sandbox / "x.txt").write_text("x")
        (sandbox / "evil").symlink_to(outside / "secret.txt")
        (sandbox / "evildir").symlink_to(outside, target_is_directory=True)
        (sandbox / "inner").symlink_to(sandbox / "x.txt")
        return sanitizer, sandbox

    @pytest.mark.parametrize(
        "command",
        [
            "cat evil",
            "cat -- evil",
            "head -n1 evil",
            "sort -oevil x.txt",
            "cp x.txt evil",
            "cp -t evildir x.txt",
            "ls evildir",
            "grep --file=evil x.txt",
        ],
    )
    def test_denied(self, linked, command):
        sanitizer, _ = linked
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    def test_cd_into_link_denied(self, linked):
        sanitizer, _ = linked
        assert sanitizer.validate("cd evildir").is_denied

    @pytest.mark.parametrize("command", ["cat inner", "cat x.txt", "echo hello", "grep -c token x.txt"])
    def test_inside_allowed(self, linked, command):
        sanitizer, _ = linked
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_link_resolved_in_working_directory(self, sandboxed, tmp_path):
        """The name is looked up in the command's working directory, not the sandbox root."""
        sanitizer, sandbox = sandboxed
        (sandbox / "sub").mkdir()
        (sandbox / "sub" / "evil").symlink_to(tmp_path)
        assert sanitizer.validate("ls evil", cwd=str(sandbox / "sub")).is_denied
        assert sanitizer.validate("ls evil").verdict is CommandVerdict.ALLOWED


class TestSandboxGlobBudget:
    """Glob expansion is bounded and never recurses (review of TASK-5880)."""

    def test_looping_symlinks_bounded(self, sandboxed):
        sanitizer, sandbox = sandboxed
        for name in ("a", "b", "c"):
            (sandbox / name).symlink_to(sandbox, target_is_directory=True)
        start = time.monotonic()
        result = sanitizer.validate("ls " + "*/" * 12 + "missing")
        assert time.monotonic() - start < 5.0
        assert not result.is_allowed
        assert any("directory entries" in r for r in result.reasons)

    def test_deep_pattern_returns_a_verdict(self, sandboxed):
        sanitizer, _ = sandboxed
        result = sanitizer.validate("ls " + "*/" * 1000 + "*")
        assert isinstance(result, ValidationResult)

    @pytest.mark.parametrize("command", ["cat ~a\x00b/x", "cat ~root\x00/x", "ls a\x00b/*"])
    def test_nul_byte_denied_without_raising(self, sandboxed, command):
        """A NUL byte cannot reach a real path; it is refused, never raised (issue:9a24af5f15a8)."""
        sanitizer, _ = sandboxed
        assert sanitizer.validate(command).verdict is not CommandVerdict.ALLOWED


class TestSandboxHereDocuments:
    """A quoted here-document body is stdin, not arguments (review of TASK-5880)."""

    @pytest.mark.parametrize(
        "command",
        ["cat <<'EOF'\nsee *.txt and /opt/y\nEOF", 'cat <<"EOF"\n/opt/y\nEOF', "cat <<-\\END\n\t/opt/y\n\tEND"],
    )
    def test_body_not_checked(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_quoted_body_keeps_dollar_literal(self, tmp_path):
        sanitizer = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(tmp_path)))
        result = sanitizer.validate("cat <<'EOF'\n$HOME\nEOF")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "cat <<EOF\n/opt/y\nEOF",  # unquoted: the shell expands the body, so it is checked
            "cat x.txt # <<'EOF'\ncat /opt/y\nEOF",  # "<<" inside a comment starts no body
            "(( n <<'EOF' ))\ncat /opt/y\nEOF",  # bash arithmetic: "<<" is a shift
            "cat <<'EOF'\r\nx\nEOF\r\ncat /opt/y",  # the delimiter is "EOF\r" to the shell
            "cat <<$'EOF'\nx\nEOF\ncat /opt/y",  # bash decodes $'…' delimiters
            "cat <<EOF\nEO\\\nF\ncat /opt/y\nEOF",  # unquoted body: backslash-newline joins lines
        ],
    )
    def test_ambiguous_bodies_checked(self, tmp_path, command):
        """Only a quoted, plain delimiter skips the body; every other line stays checked."""
        sandbox = tmp_path / "work"
        sandbox.mkdir()
        result = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(sandbox))).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    def test_bash_arithmetic_expansion_denied(self, sandboxed):
        sanitizer, _ = sandboxed
        result = sanitizer.validate("echo $[1<<2]")
        assert result.verdict is CommandVerdict.DENIED
        assert any("shell expansion" in r for r in result.reasons)

    @pytest.mark.parametrize(
        "command", ["cat <<EOF\n$(cat /opt/y)\nEOF", "cat <<EOF\n`cat /opt/y`\nEOF", "<<EOF\n$(cat /opt/y)\nEOF"]
    )
    def test_unquoted_command_substitution_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("shell expansion" in r for r in result.reasons)

    @pytest.mark.parametrize("command", ["cat <<'EOF' >/opt/out\nx\nEOF", "cat <<'EOF'\nx\nEOF\ncat /opt/y"])
    def test_paths_outside_the_body_still_checked(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)


class TestSandboxComments:
    """A quote or backslash inside a ``#`` comment cannot hide the next line (review of TASK-5880)."""

    @pytest.mark.parametrize(
        "command",
        [
            "cat f # it's\ncat /opt/y #'",  # the comment's quote would run across the newline
            'cat f # say "hi\ncat /opt/y #"',
            "cat f;# it's\ncat /opt/y #'",  # a comment right after an operator
            "# it's\ncat /opt/y #'",  # a comment as the first line
            "cat f # x\\\n/opt/y",  # a comment ends at the newline: its backslash joins nothing
        ],
    )
    def test_line_after_comment_checked(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    @pytest.mark.parametrize("command", ["echo ${a:- #}; cat /opt/y", "cat <(true)#x /opt/y"])
    def test_literal_hash_keeps_its_line_checked(self, sandboxed, command):
        """A ``#`` the shell reads literally does not drop the rest of its line."""
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    @pytest.mark.parametrize(
        "command", ["(cat f)#it's\ncat /opt/y #'", "cat f;(true)#it's\ncat /opt/y #'", "(cat f) #it's\ncat /opt/y #'"]
    )
    def test_comment_after_subshell_checked(self, tmp_path, command):
        """After a subshell's ``)`` the shell starts a comment too (PERMISSIVE allows the subshell)."""
        sandbox = tmp_path / "work"
        sandbox.mkdir()
        result = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(sandbox))).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    def test_plain_comment_allowed(self, sandboxed):
        sanitizer, _ = sandboxed
        result = sanitizer.validate('cat f # say "hi"')
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestSandboxLineContinuation:
    """The shell removes an unquoted backslash-newline before splitting words (review of TASK-5880)."""

    @pytest.mark.parametrize(
        "command",
        [
            "cat f \\\n#it's\ncat /opt/y #'",  # "\<newline>#" still starts a comment
            "echo \\\n#it's\ncat /opt/y #'",
            "cat <<\\\n-'E'\n\tE\ncat /opt/y\nE",  # "<<\<newline>-" is "<<-": the body ends at "\tE"
        ],
    )
    def test_line_after_continuation_checked(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    @pytest.mark.parametrize(
        "command",
        [
            'cat f; \\\n#x "\ncat /opt/y #"',
            '(\\\n(x<<"E"))\ncat /opt/y\nE',  # "(\<newline>(" is arithmetic: "<<" is a shift, no body
        ],
    )
    def test_line_after_continuation_checked_permissive(self, tmp_path, command):
        sandbox = tmp_path / "work"
        sandbox.mkdir()
        result = CommandSanitizer(SecurityPolicy.permissive(sandbox_dir=str(sandbox))).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _outside(result)

    def test_continued_expansion_denied(self, sandboxed):
        """``$\\<newline>HOME`` is ``$HOME`` to the shell."""
        sanitizer, _ = sandboxed
        result = sanitizer.validate("cat $\\\nHOME/x")
        assert result.verdict is CommandVerdict.DENIED
        assert any("shell expansion" in r for r in result.reasons)

    def test_continued_arguments_allowed(self, sandboxed):
        sanitizer, _ = sandboxed
        result = sanitizer.validate("cat f \\\n  g")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestNoSandboxUnchanged:
    """Without ``sandbox_dir`` none of the new checks apply."""

    @pytest.mark.parametrize("command", ["sort -o/opt/out x", "ls ..", "cat ./.[.]/x", "echo x >/opt/out"])
    def test_permissive_without_sandbox_allows(self, command):
        assert CommandSanitizer(SecurityPolicy.permissive()).validate(command).verdict is CommandVerdict.ALLOWED


# ---------------------------------------------------------------------------
# Rev 0.5 (TASK-5897): every simple command passes Layers 3 and 4
# ---------------------------------------------------------------------------


def _policy(level: str, sandbox=None) -> CommandSanitizer:
    factory = getattr(SecurityPolicy, level)
    return CommandSanitizer(factory(sandbox_dir=str(sandbox) if sandbox else None))


class TestEveryCommandChecked:
    """A command after ``;``, ``&``, ``|``, ``&&``, ``||`` or a newline is checked (issue:41a3a446883b)."""

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize(
        "command",
        [
            "ls & bash -c 'cat /etc/hostname'",
            "ls\nbash -c 'cat /etc/hostname'",
            "ls & find . -delete",
            "ls\nfind . -delete",
            "ls\nsed -i s/a/b/ f",
            "ls | sed -i s/a/b/ f",
            "ls\n! bash -c x",
            "cat <<EOF\nit's\nEOF\nbash -c x\necho '",  # a quote in an unquoted body hid the next command
        ],
    )
    def test_later_command_denied(self, tmp_path, level, sandboxed_policy, command):
        result = _policy(level, tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "ls; bash -c 'cat /etc/hostname'",
            "ls && find . -delete",
            "ls && sed -i s/a/b/ f",
            "true || python3 -c 'import os'",
            "X=1 bash -c x",
            "if true; then bash -c x; fi",
            "{ bash -c x; }",
            "(ls; bash -c x)",
            "ls |& bash",
            "$X -c 'cat /etc/hostname'",
            "/bin/ba?h -c x",
            "/bin/{bash,true} -c x",
        ],
    )
    def test_later_command_denied_permissive(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "ls | grep x",
            "cat f | sort | uniq -c",
            "ls\ncat f",
            "ls\n# a note\ncat f",
            "cat <<EOF\nimport os\nhello world\nEOF",
            "cat <<'EOF' > out.txt\nrm -rf /\nEOF",
            "ls 2>/dev/null",
            "ls 2>&1 | head",
        ],
    )
    def test_allowed_lines_stay_allowed_moderate(self, command):
        result = _policy("moderate").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["ls; echo done", "ls && cat f || true", "X=1 ls", "ls & wait"])
    def test_allowed_lines_stay_allowed_permissive(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["cat <<EOF # note\nx\nEOF", "cat <<'E O F'\nx\nE O F"])
    def test_undelimited_here_document_denied(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("cannot split the command line" in r for r in result.reasons)


# ---------------------------------------------------------------------------
# Rev 0.5 (TASK-5898): NAME=value assignments in the command string
# ---------------------------------------------------------------------------


class TestSandboxAssignments:
    """Under a sandbox_dir, assignments need ``env_assignment_allowed`` (issue:cb66794dbfa5)."""

    @pytest.mark.parametrize(
        "command",
        [
            "PATH=./bin\nls",  # an assignment-only command sets PATH for the next line
            "export PATH=./bin\nls",
            "declare -x HOME=.\ngit status",
            "LC_ALL=C sort f",  # a bare sanitizer has no allowlist: every assignment is refused
        ],
    )
    def test_assignment_denied(self, sandboxed, command):
        sanitizer, _ = sandboxed
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("assignment to environment variable" in r for r in result.reasons)

    @pytest.mark.parametrize(
        "command",
        ["PATH=./bin ls", "HOME=. git status", "LD_PRELOAD=./x.so ls", "export PATH=./bin; ls"],
    )
    def test_assignment_denied_permissive(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("assignment to environment variable" in r for r in result.reasons)

    def test_allowlist_hook_decides(self, tmp_path):
        sanitizer = CommandSanitizer(
            SecurityPolicy.permissive(sandbox_dir=str(tmp_path)),
            env_assignment_allowed=lambda key, value: key == "LC_ALL",
        )
        assert sanitizer.validate("LC_ALL=C sort f").verdict is CommandVerdict.ALLOWED
        assert sanitizer.validate("PATH=./bin ls").verdict is CommandVerdict.DENIED

    def test_expanding_value_denied(self, tmp_path):
        sanitizer = CommandSanitizer(
            SecurityPolicy.permissive(sandbox_dir=str(tmp_path)), env_assignment_allowed=lambda key, value: True
        )
        result = sanitizer.validate("LANG=$X ls")
        assert result.verdict is CommandVerdict.DENIED
        assert any("holds an expansion" in r for r in result.reasons)

    @pytest.mark.parametrize("command", ["PATH=./bin ls", "export PATH=./bin; ls"])
    def test_no_sandbox_unchanged(self, command):
        assert _policy("permissive").validate(command).verdict is CommandVerdict.ALLOWED


# ---------------------------------------------------------------------------
# Rev 0.5 (TASK-5899): launchers, interpreters and programs inside the sandbox
# ---------------------------------------------------------------------------


class TestLaunchers:
    """The command a launcher runs is checked like any other (issue:d0afd898c480)."""

    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize(
        "level, command",
        [
            ("moderate", 'env sh -c "cat /etc/hostname"'),  # env is a MODERATE default
            ("moderate", "ls | env bash -c x"),
            ("moderate", "env -i -u X sh"),
            ("permissive", 'env sh -c "cat /etc/hostname"'),
            ("permissive", 'timeout 5 sh -c "cat x"'),
            ("permissive", "timeout -k5 --signal=KILL 5 bash"),
            ("permissive", "nice -n 5 env sh"),
            ("permissive", "nice -10 sh"),
            ("permissive", "nohup bash"),
            ("permissive", "stdbuf -oL sh"),
            ("permissive", "setsid -w sh"),
            ("permissive", "command sh -c x"),
            ("permissive", "builtin command sh -c x"),
            ("permissive", "env -- sh"),
        ],
    )
    def test_launched_command_denied(self, tmp_path, level, sandboxed_policy, command):
        result = _policy(level, tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("is explicitly denied" in r for r in result.reasons)

    @pytest.mark.parametrize(
        "command, reason",
        [
            ('env -S "sh -c x"', "runs a command string"),
            ('env -iS"sh -c x"', "runs a command string"),
            ('env --split-string="sh -c x"', "runs a command string"),
            ('flock -c "cat x" lk', "runs a command string"),
            ('flock lk -c "cat x"', "runs a command string"),  # the string may follow the operand
            ("env --sp=x ls", "unknown option"),  # getopt would take the abbreviation for --split-string
            ("timeout --bogus 5 ls", "unknown option"),
            ("env " * 9 + "ls", "nested more than 8 deep"),
        ],
    )
    def test_launcher_options_denied(self, command, reason):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any(reason in r for r in result.reasons)

    def test_expanding_launched_name_denied(self):
        result = _policy("permissive").validate("env $X ls")
        assert result.verdict is CommandVerdict.DENIED
        assert any("is an expansion or pattern" in r for r in result.reasons)

    @pytest.mark.parametrize("command", ["env FOO=1 ls", "env -i PATH=./bin ls", "timeout 5 env HOME=. git status"])
    def test_env_assignment_denied_in_sandbox(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("assignment to environment variable" in r for r in result.reasons)

    def test_env_assignment_follows_hook(self, tmp_path):
        sanitizer = CommandSanitizer(
            SecurityPolicy.permissive(sandbox_dir=str(tmp_path)),
            env_assignment_allowed=lambda key, value: key == "LANG",
        )
        assert sanitizer.validate("env LANG=C ls").verdict is CommandVerdict.ALLOWED
        assert sanitizer.validate("env PATH=./bin ls").verdict is CommandVerdict.DENIED

    def test_env_assignment_without_sandbox_unchanged(self):
        assert _policy("permissive").validate("env FOO=1 ls").verdict is CommandVerdict.ALLOWED

    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize(
        "command",
        [
            "timeout 5 ls",
            "timeout --preserve-status 5 ls -la",
            "env",
            # "env -i" drops the sandbox environment: refused under a sandbox_dir (TASK-5912).
            "env -u LC_ALL ls",
            "nice -n 5 ls",
            "nice -10 ls",
            "command -v git",
            "command -v sh",  # a lookup launches nothing
            "stdbuf -oL grep a f",
            "env " * 7 + "ls",
        ],
    )
    def test_allowed_controls(self, tmp_path, sandboxed_policy, command):
        result = _policy("permissive", tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_moderate_env_allowed(self, tmp_path):
        assert _policy("moderate", tmp_path).validate("env").verdict is CommandVerdict.ALLOWED
        assert _policy("moderate").validate("env ls").verdict is CommandVerdict.ALLOWED


class TestSandboxInterpreters:
    """Under a sandbox_dir, code the argument checks never see does not run (issue:d0afd898c480)."""

    @pytest.mark.parametrize(
        "command",
        ["python3 -c \"print(open('/etc/hostname').read())\"", "python3 x.py", "python x.py", "node x.js", "pip list"],
    )
    def test_interpreter_denied_at_sandboxed_moderate(self, tmp_path, command):
        result = _policy("moderate", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("not in allowlist" in r for r in result.reasons)

    def test_interpreter_allowed_when_listed(self, tmp_path):
        policy = SecurityPolicy.moderate(allowed_commands={"python3"}, sandbox_dir=str(tmp_path))
        assert CommandSanitizer(policy).validate("python3 x.py").verdict is CommandVerdict.ALLOWED

    def test_interpreter_default_without_sandbox_unchanged(self):
        assert "python3" in SecurityPolicy.moderate().allowed_commands
        assert _policy("moderate").validate("python3 x.py").verdict is CommandVerdict.ALLOWED

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("command", ["./x.py", "bin/tool", "env ./x.py", "timeout 5 ./x.py"])
    def test_program_inside_sandbox_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("lies inside sandbox" in r for r in result.reasons)

    def test_symlink_in_sandbox_denied(self, tmp_path):
        (tmp_path / "link").symlink_to("/bin/sh")
        result = _policy("permissive", tmp_path).validate('"./link" -c id')
        assert result.verdict is CommandVerdict.DENIED
        assert any("lies inside sandbox" in r for r in result.reasons)

    def test_program_from_working_directory(self, tmp_path):
        (tmp_path / "sub").mkdir()
        # '".."/x.py' is "../x.py" to the shell, without the "../" that Layer 2 refuses.
        result = _policy("permissive", tmp_path).validate('".."/x.py', cwd="sub")
        assert result.verdict is CommandVerdict.DENIED
        assert any("lies inside sandbox" in r for r in result.reasons)

    def test_program_under_proc_denied(self, tmp_path):
        result = _policy("permissive", tmp_path).validate('/pro"c"/self/cwd/x.py')
        assert result.verdict is CommandVerdict.DENIED
        assert any("lies under /proc" in r for r in result.reasons)

    def test_program_outside_sandbox_allowed(self, tmp_path):
        assert _policy("permissive", tmp_path).validate("/usr/bin/ls").verdict is CommandVerdict.ALLOWED

    def test_program_without_sandbox_unchanged(self):
        assert _policy("permissive").validate("./x.py").verdict is CommandVerdict.ALLOWED


# ---------------------------------------------------------------------------
# Rev 0.5 (TASK-5900): directory changes inside a sandboxed command line
# ---------------------------------------------------------------------------


def _chdir_refused(result: ValidationResult) -> bool:
    return any("working directory" in r or "changes the directory" in r for r in result.reasons)


class TestSandboxDirectoryChanges:
    """Under a sandbox_dir, a command line cannot move its own directory (issue:289c322ea84c)."""

    @pytest.mark.parametrize(
        "command",
        [
            "cd; cat .ssh/id_rsa",
            "cd && cat .ssh/id_rsa",
            "cd sub && cat evil",
            "(cd sub; cat evil)",
            "pushd sub; cat evil",
            "ls\ncd sub",
            "builtin cd sub; cat evil",
        ],
    )
    def test_permissive_only_denied(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _chdir_refused(result), result.reasons

    # PERMISSIVE denies make outright under a sandbox_dir (TASK-5933); a caller that
    # allowlists it still gets the directory check.
    @pytest.mark.parametrize(
        "command",
        [
            "make -C sub",
            "make -sC sub",
            "make --directory=sub",
            "make --dir sub",  # getopt takes the abbreviation
            "make all -C sub",  # make permutes its arguments
            # "--" may be an option's value (-o FILE), so the check reads past it.
            "make -o -- -C sub",
            "make -- -C sub",
        ],
    )
    def test_allowlisted_make_denied(self, tmp_path, command):
        sanitizer = CommandSanitizer(SecurityPolicy.moderate(allowed_commands={"make"}, sandbox_dir=str(tmp_path)))
        result = sanitizer.validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _chdir_refused(result), result.reasons

    def test_allowlisted_make_control(self, tmp_path):
        sanitizer = CommandSanitizer(SecurityPolicy.moderate(allowed_commands={"make"}, sandbox_dir=str(tmp_path)))
        result = sanitizer.validate("make")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "env -C sub cat evil",
            "env --chdir=sub cat evil",
            "env -iC sub cat evil",
            "git -C sub show HEAD:evil",
            "git -c a=b -C sub status",
            "git --git-dir=.git -C sub status",
            "tar -C sub -xf a.tar",
            "tar -Csub -xf a.tar",
            "tar -xC sub -f a.tar",
            "tar --directory=sub -xf a.tar",
            "tar xCf sub a.tar",  # old-style first argument
            "tar xf a.tar -C sub",
            "tar --exclude -- -xf a.tar -C sub",  # "--" is the --exclude value
        ],
    )
    def test_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert _chdir_refused(result), result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "cd sub",
            "git log -C",
            "git -c user.name=x log -C",
            "git status",
            "tar xf a.tar",
            "tar -xf a.tar",
        ],
    )
    def test_allowed_controls(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command", ["cd sub && cat evil", "env -C sub cat evil", "git -C sub status", "tar -C sub -xf a.tar"]
    )
    def test_no_sandbox_unchanged(self, command):
        assert _policy("permissive").validate(command).verdict is CommandVerdict.ALLOWED


# ---------------------------------------------------------------------------
# Rev 0.5 (TASK-5901): sed and awk program text
# ---------------------------------------------------------------------------


class TestSandboxSedAwk:
    """Under a sandbox_dir, sed and awk programs cannot run commands or open files (issue:41eebc05bb80)."""

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "sed 'e cat /etc/hostname' f",
            "sed '1r /etc/hostname' f",
            "sed -n 'w /etc/zz' f",
            "awk '{print > \"/etc/zz\"}' f",
        ],
    )
    def test_issue_repros_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any(r.startswith(("sed ", "awk ")) for r in result.reasons), result.reasons

    @pytest.mark.parametrize(
        "command, reason",
        [
            ("sed 's/a/b/e' f", "flag 'e' of 's' runs a command"),
            ("sed 's/x/y/w out' f", "flag 'w' of 's' writes a file"),
            ("sed '1R x' f", "command 'R' reads or writes a file"),
            ("sed '1W x' f", "command 'W' reads or writes a file"),
            ("sed -f script.sed f", "reads a script the sanitizer cannot check"),
            ("sed --file=script.sed f", "reads a script the sanitizer cannot check"),
            ("sed --expression='e id' f", "command 'e' runs a command"),
            ("sed -ne 'e id' f", "command 'e' runs a command"),
            ("sed -n -e p -e '1!G;e id' f", "command 'e' runs a command"),
            ("sed 't;e id' f", "command 'e' runs a command"),  # a label ends at ";"
            ("sed '$!{N;e id' -e '}' f", "command 'e' runs a command"),  # -e scripts are joined
            ("sed 's/[/]/x/;e id' f", "sed command"),  # GNU and BSD find the delimiter differently
            ("sed t* f", "holds an expansion or pattern"),  # a file named "t;e id" would become the script
            ("sed --expr='e id' f", "is not understood"),  # getopt would take the abbreviation
            ("sed -ni s/a/b/p f", "disagree on which word is the script"),  # BSD: "s/a/b/p" is the suffix
            ("sed 'k' f", "is not recognised"),
            ("sed 's/a/b/x' f", "followed by unexpected text"),
            ("sed 's/a/b' f", "is unterminated"),
        ],
    )
    def test_sed_denied(self, tmp_path, command, reason):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any(reason in r for r in result.reasons), result.reasons

    @pytest.mark.parametrize(
        "command, reason",
        [
            ("awk '{print $1 >> \"out\"}' f", "redirects print/printf output"),
            ('awk \'{printf "%s", $1 > "o"}\' f', "redirects print/printf output"),
            ('awk \'{printf("%s", $1) > "o"}\' f', "redirects print/printf output"),
            ('awk \'{print "a",\n"b" > "o"}\' f', "redirects print/printf output"),  # args continue after ","
            ('awk \'$0 ~ /[/"]/ {print > "x"} /"/\' f', "redirects print/printf output"),  # bracket-aware awk
            ("awk '{print | \"sh\"}' f", "pipes to or from a command"),
            ("awk '{print |& \"sh\"}' f", "pipes to or from a command"),
            ("awk 'BEGIN{system\\\n(\"id\")}'", "uses 'system'"),  # a continuation hides it from the rule
            ("awk 'BEGIN{ARGV[1]=\"x\"; ARGC=2} {print}'", "uses 'ARGV'"),
            ("awk '@include \"x\"'", "uses '@'"),
            ('awk \'BEGIN{f="system"; @f("id")}\'', "uses '@'"),
            ("awk -f prog.awk f", "option '-f' is not allowed"),
            ("awk -e 'BEGIN{}' f", "option '-e' is not allowed"),
            ("awk --source='BEGIN{}' f", "option '--source' is not allowed"),
            ("awk --load=x f", "option '--load' is not allowed"),
            ("awk -dvars f", "option '-d' is not allowed"),
            ("gawk '{print > \"o\"}' f", "redirects print/printf output"),
            ("env awk '{print > \"o\"}' f", "redirects print/printf output"),
        ],
    )
    def test_awk_denied(self, tmp_path, command, reason):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any(reason in r for r in result.reasons), result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "sed -n 's/a/b/p' f",
            "sed '1i header' f",
            "sed '1,/re/d' f",
            "sed -e 's/a/b/' report.txt",
            "sed -E 's/(a|b)+/X/g' f",
            "awk '{print $1}' f",
            "awk '$1 > 5' f",
            "awk '{print ($1 > 5)}' f",
            "awk -F: '{print $1}' f",
        ],
    )
    def test_allowed_controls_moderate(self, tmp_path, command):
        # MODERATE's own raw-string checks (";", "&&", "$VAR", "|") refuse the other controls.
        result = _policy("moderate", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "sed -n 's/a/b/p' f",
            "sed 's|/x|/y|g' f",
            "sed '1i header' f",
            "sed '1,/re/d' f",
            "sed '\\%re%d' f",
            "sed ':a;N;$!ba;s/\\n/ /g' f",
            "sed -e 's/a/b/' report.txt",  # with -e, operands are files
            "sed -n '$p' f",
            "sed '2,4d;y/abc/xyz/' f",
            "sed -E 's/(a|b)+/X/g' f",
            "sed '$a\\\nlast line' f",
            "sed '# comment\ns/a/b/' f",
            "awk '{print $1}' f",
            "awk '$1 > 5' f",
            "awk '{print ($1 > 5)}' f",
            "awk -F: '{print $1}' f",
            "awk -v x=1 '{print x, $0}' f",
            "awk 'NR > 1 && $3 ~ /x/ {n++} END {print n}' f",
            "awk '{a[$1] += $2} END {for (k in a) print k, a[k]}' f",
            "awk 'BEGIN {FS=\",\"} {print $2 / 2}' f",
        ],
    )
    def test_allowed_controls(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["sed '1r x' f", "awk '{print > \"o\"}' f"])
    def test_no_sandbox_unchanged(self, command):
        # The file checks stay sandbox-only; rev 0.6 runs the command checks
        # (sed "e", awk "system") at every level (TestSedEveryLevel, TestAwkEveryLevel).
        assert _policy("permissive").validate(command).verdict is CommandVerdict.ALLOWED


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5903): "source" and "." are denylisted
# ---------------------------------------------------------------------------


class TestSourceDot:
    """Quoted ``source`` / ``.`` names reach Layer 4b, which now refuses them (issue:5a16bd2cd057)."""

    @pytest.mark.parametrize("sandboxed", [False, True])
    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("command", ['"source" x.sh', "'.' x.sh", "\\. x.sh", "source x.sh", ". ./x.sh"])
    def test_denied(self, tmp_path, level, sandboxed, command):
        result = _policy(level, tmp_path if sandboxed else None).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize("command", ['"source" x.sh', "'.' x.sh", "\\. x.sh"])
    def test_reason_names_the_command(self, command):
        result = _policy("permissive").validate(command)
        assert any("is explicitly denied" in r for r in result.reasons), result.reasons

    @pytest.mark.parametrize("command", ["./x.sh", "ls .", "cat ./f", "echo source"])
    def test_allowed_controls(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5904): awk at every level; RESTRICTIVE carries the default rules
# ---------------------------------------------------------------------------


def _any_level(level: str, sandbox=None, allowed: frozenset[str] | set[str] = frozenset()) -> CommandSanitizer:
    """A sanitizer at ``level``; at RESTRICTIVE ``allowed`` is the allowlist."""
    if level == "restrictive":
        return CommandSanitizer(
            SecurityPolicy.restrictive(allowed_commands=set(allowed), sandbox_dir=str(sandbox) if sandbox else None)
        )
    return _policy(level, sandbox)


class TestAwkEveryLevel:
    """The awk reader's command checks run without a sandbox_dir too (issue:bdef9404cd5a)."""

    @pytest.mark.parametrize("level", ["restrictive", "moderate", "permissive"])
    @pytest.mark.parametrize(
        "command, reason",
        [
            ("awk 'BEGIN{system(\"id\")}'", "uses 'system'"),
            ("awk 'BEGIN{system\\\n(\"id\")}'", "uses 'system'"),  # awk joins the continuation
            ('awk \'BEGIN{print "id" | "sh"}\'', "pipes to or from a command"),
            ("awk 'BEGIN{\"id\" | getline x}'", "pipes to or from a command"),
            ("awk '{print |& \"sh\"}' f", "pipes to or from a command"),
            ("awk '@include \"x\"'", "uses '@'"),
            ("awk -f prog.awk f", "option '-f' is not allowed"),
            ("awk --source='BEGIN{}' f", "option '--source' is not allowed"),
            ("awk -E prog.awk f", "option '-E' is not allowed"),
            ("gawk 'BEGIN{system(\"id\")}'", "uses 'system'"),
            ("env awk 'BEGIN{system(\"id\")}'", "uses 'system'"),
        ],
    )
    def test_denied_without_sandbox(self, level, command, reason):
        result = _any_level(level, allowed={"awk", "gawk", "env"}).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any(reason in r for r in result.reasons), result.reasons

    _ALLOWED = [
        "awk '{print $1}' f",
        "awk -F: '{print $1}' f",
        "awk -v x=1 '{print x}' f",
        "gawk -o '{print}' f",
        "gawk --profile=prof.out '{print}' f",
        "gawk -dvars.out '{print}' f",
    ]

    @pytest.mark.parametrize("level", ["restrictive", "permissive"])
    @pytest.mark.parametrize("command", _ALLOWED)
    def test_allowed_without_sandbox(self, level, command):
        result = _any_level(level, allowed={"awk", "gawk"}).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "awk '{print > \"o\"}' f",  # a file write: sandbox-only
            "awk 'BEGIN{ARGV[1]=\"x\"; ARGC=2} {print}' f",
            "awk 'NR > 1 || $1 ~ /x/' f",
        ],
    )
    def test_file_parts_allowed_without_sandbox(self, command):
        # RESTRICTIVE's raw-string Layer 2 refuses ">", ";" and "||" on its own.
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["gawk -o '{print}' f", "gawk --profile=p '{print}' f", "awk -dv '{print}' f"])
    def test_file_options_still_denied_in_sandbox(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("under a sandbox_dir" in r for r in result.reasons), result.reasons


class TestRestrictiveDefaultRules:
    """``restrictive()`` with no ``command_rules`` carries the default rules of its allowed commands."""

    @pytest.mark.parametrize(
        "allowed, command",
        [
            ({"find"}, "find . -exec cat /etc/hostname ;"),
            ({"find"}, "find . -delete"),
            ({"rm"}, "rm -rf x"),
            ({"curl"}, "curl file:///etc/hostname"),
            ({"python3"}, "python3 -c 'import os; os.system(\"id\")'"),
            ({"sed"}, "sed -i s/a/b/ f"),
        ],
    )
    def test_rule_refuses(self, allowed, command):
        result = _any_level("restrictive", allowed=allowed).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize(
        "allowed, command",
        [
            ({"find"}, "find . -name x"),
            ({"rm"}, "rm f"),
            ({"python3"}, "python3 x.py"),
            ({"curl"}, "curl https://example.com"),
            ({"git"}, "git status"),
        ],
    )
    def test_allowed_command_keeps_allowed_verdict(self, allowed, command):
        result = _any_level("restrictive", allowed=allowed).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_no_rules_without_allowed_commands(self):
        assert SecurityPolicy.restrictive().command_rules == {}

    def test_only_allowed_commands_carry_rules(self):
        policy = SecurityPolicy.restrictive(allowed_commands={"find", "ls"})
        assert set(policy.command_rules) == {"find"}
        assert policy.command_rules["find"].risk_base == 0.0

    def test_explicit_rules_kept(self):
        assert SecurityPolicy.restrictive(allowed_commands={"find"}, command_rules={}).command_rules == {}


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5905): sed at every level
# ---------------------------------------------------------------------------


class TestSedEveryLevel:
    """The sed reader's command checks run without a sandbox_dir too (issue:ecec1c099eb7)."""

    @pytest.mark.parametrize("level", ["restrictive", "moderate", "permissive"])
    @pytest.mark.parametrize(
        "command, reason",
        [
            ("sed 's/x/id/e' f", "flag 'e' of 's' runs a command"),
            ("sed '1e id' f", "command 'e' runs a command"),
            ("sed 'e' f", "command 'e' runs a command"),
            ("sed -n -e p -e '1e id' f", "command 'e' runs a command"),
            ("sed -f script.sed f", "reads a script the sanitizer cannot check"),
            ("sed --expr='e id' f", "is not understood"),
            ("sed -i.bak 's/a/b/' f", "disagree on which word is the script"),
            ("gsed '1e id' f", "command 'e' runs a command"),
            ("env sed '1e id' f", "command 'e' runs a command"),
        ],
    )
    def test_denied_without_sandbox(self, level, command, reason):
        result = _any_level(level, allowed={"sed", "gsed", "env"}).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any(reason in r for r in result.reasons), result.reasons

    @pytest.mark.parametrize("level", ["restrictive", "moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "sed -n 's/a/b/p' f",
            "sed '1r x' f",
            "sed '1R x' f",
            "sed -n '/re/w out' f",
            "sed 's/a/b/w out' f",
            "sed 's/a/b/gw out' f",
            "sed -e '1w out' -e 's/a/b/' f",
        ],
    )
    def test_file_commands_allowed_without_sandbox(self, level, command):
        result = _any_level(level, allowed={"sed"}).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["sed '1r x\ne id' f", "sed 's/a/b/w out\n1e id' f"])
    def test_command_after_file_name_line_denied(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any("command 'e' runs a command" in r for r in result.reasons), result.reasons

    def test_file_name_runs_to_end_of_line(self):
        # GNU sed reads the file name "x;e id"; MODERATE's raw-string ";" check refuses it anyway.
        result = _policy("permissive").validate("sed '1r x;e id' f")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_reason_without_sandbox_has_no_sandbox_wording(self):
        result = _policy("permissive").validate("sed --bogus 's/a/b/' f")
        assert any(r == "sed option '--bogus' is not understood" for r in result.reasons), result.reasons


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5906): sed scripts, awk programs and grep patterns skip Layer 5
# ---------------------------------------------------------------------------


class TestSandboxPatternWords:
    """A pattern that starts with "/" is not read as a path (issue:7cde092900f9)."""

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "sed '/re/d' f",
            "sed '/start/,/end/{/x/d}' f",
            "sed -n -e '/re/p' f",
            "sed -e '/a/d' -e '/b/d' f",
            "sed -e/re/d f",
            "sed --expression=/re/d f",
            "awk '/x/ {print}' f",
            "awk -F: '/x/ {print $1}' f",
            "grep -E '/api/' f",
            "grep -e /api/ f",
            "grep -e/api/ f",
            "grep --regexp=/api/ f",
            "grep -c /x/ f",
            "grep -A2 -n /x/ f",
            "grep -rn '/api/' .",
            "grep -- /x/ f",
        ],
    )
    def test_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["egrep '/a/' f", "fgrep /a/ f"])
    def test_egrep_fgrep_allowed(self, tmp_path, command):
        # Not MODERATE defaults.
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "sed '/re/d' /etc/passwd",
            "sed -e p /re/d",  # with -e, the operand is a file
            "sed /etc/p -e p f",  # GNU sed permutes: /etc/p is a file
            "sed '1r /etc/x' f",
            "awk '/x/ {print}' /etc/passwd",
            "grep -f /etc/x f",
            "grep --file=/etc/x f",
            "grep -e x /etc/passwd",
            "grep -e /x/ -f /etc/x f",
            "grep /x/ /etc/passwd",
            "grep x f /etc/passwd",
            "grep -r /x/ /etc",
            "grep -E /api/ f -e x",  # an option after the first operand: nothing is skipped
            "grep --reg=/x/ f",  # an abbreviation the reader does not know
            "timeout 5 sed '/re/d' /etc/x",
            "cat /re/d | sed '/re/d' f",  # the same text as a file elsewhere is still checked
        ],
    )
    def test_still_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    def test_same_text_as_file_after_chaining(self, tmp_path):
        result = _policy("permissive", tmp_path).validate("sed '/re/d' f; cat /re/d")
        assert result.verdict is CommandVerdict.DENIED
        assert any("'/re/d'" in r and "outside sandbox" in r for r in result.reasons), result.reasons

    def test_launched_form_still_path_checked(self, tmp_path):
        # Known over-denial: only a command run directly has its pattern words skipped.
        result = _policy("permissive", tmp_path).validate("timeout 5 sed '/re/d' f")
        assert result.verdict is CommandVerdict.DENIED, result.reasons


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5907): options that read file names from a file or stdin
# ---------------------------------------------------------------------------


class TestSandboxNameLists:
    """A list of file names never appears as a word (issue:5182993c8f59)."""

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            # The issue's repros.
            r"printf '\057etc\057hostname\0' | sort --files0-from=-",
            r"printf '\057etc\057hostname\n' | tar -cf out.tar -T -",
            r"printf '\057etc\057hostname\n' | zip -q out.zip -@",
            # sort, wc, du: --files0-from and its abbreviations.
            "sort --files0-from=list",
            "sort --files0-from list",
            "sort --fil=list",
            "wc -l --files0-from=list",
            "du --f=list",
            # tar: -T anywhere in a short word, --files-from, old style, absolute names.
            "tar -cf out.tar -T list",
            "tar -cTlist -f out.tar",
            "tar -cvT list -f out.tar",
            "tar --files-from=list -cf out.tar",
            "tar --files list -cf out.tar",
            "tar --fil=out.tar",
            "tar cTf list out.tar",
            "tar -xPf a.tar",
            "tar xPf a.tar",
            "tar --absolute-names -xf a.tar",
            "tar --ab -xf a.tar",
            "tar -cf out.tar @other.tar",
            # "--" may be an option's value, so a later word is still read as an option.
            "tar --exclude -- -cf out.tar --files-from=list",
            "sort -T -- --files0-from=-",
            "tar -cf out.tar -- -T",
            # zip: @ in a short word, a word starting with @, --names-stdin.
            "zip -q out.zip -@",
            "zip -q@ out.zip",
            "zip out.zip . -i@list",
            "zip out.zip . -x@list",
            "zip out.zip @list",
            "zip --names-stdin out.zip",
            "zip --names out.zip",
            # file, the checksum programs.
            "file -f list",
            "file -bf list",
            "file --files-from list",
            "md5sum -c sums",
            "sha256sum --check sums",
            "sha256sum --che sums",
            "sha256sum -wc sums",
            # find, git.
            "find -files0-from list",
            "find . -files0-from list",
            "git add --pathspec-from-file=list",
            "git commit --pathspec-from-file list -m x",
            "git restore --pathspec-fr=list",
            "git hash-object -w --stdin-paths",
            "git hash-object --stdin-p",
            # A launched program counts.
            "timeout 5 sort --files0-from=-",
            "env tar -cf out.tar -T list",
        ],
    )
    def test_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any("file names" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "cpio -o",
            "cpio -i",
            "pax -w",
            "7z a out.7z @list",
            "7z a out.7z -i!/etc/hostname",
            "7z a out.7z f",
            "7za x a.7z",
        ],
    )
    def test_refused_outright(self, tmp_path, command):
        # Not MODERATE defaults: PERMISSIVE allows them without a sandbox_dir.
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
        assert any("sandbox check cannot see" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "sort f",
            "sort -t: -k2 f",
            "sort --field-separator=: f",
            "tar -cf out.tar f",
            "tar -czf out.tgz f",
            "tar --file=a.tar -x",
            "tar -xf a.tar",
            "tar xf a.tar",
            "tar -tf a.tar",
            "tar -cfTodo.tar f",  # the rest of "-cf..." is the archive name
            "tar -cf a.tar f --mtime=@0",  # a long value starting with "@" is not an @archive
            "file -mfoo f",
            "zip -q out.zip f",
            "zip -r out.zip .",
            "sha256sum f",
            "md5sum f g",
            "wc -l f",
            "du -sh .",
            "file -b f",
            "find . -name x",
            "git add f",
            "git add --pathspec-file-nul f",
            "git hash-object --stdin",
        ],
    )
    def test_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "sort --files0-from=list",
            "tar -cf out.tar -T list",
            "zip -q out.zip -@",
            "sha256sum -c sums",
            "cpio -o",
            "7z a out.7z @list",
        ],
    )
    def test_no_sandbox_unchanged(self, command):
        result = CommandSanitizer(SecurityPolicy.permissive()).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


# ---------------------------------------------------------------------------
# Rev 0.6 (TASK-5908): options that run commands, git config, builtins
# ---------------------------------------------------------------------------

_EXEC_REASONS = ("runs a command", "run commands", "may write configuration", "run its commands")


def _exec_refused(result: ValidationResult) -> bool:
    return result.verdict is CommandVerdict.DENIED and any(
        marker in reason for reason in result.reasons for marker in _EXEC_REASONS
    )


class TestExecOptions:
    """Options that make an allowed program run a command (issue:16bd7cc9020d)."""

    DENIED = [
        # The issue's repros.
        "git -c alias.x='!cat /etc/hostname' x",
        "git -c core.pager='cat /etc/hostname' log",
        "tar --to-command='cat /etc/hostname' -xf a.tar",
        "tar -I 'cat /etc/hostname' -xf a.tar",
        "zip -T -TT 'cat /etc/hostname' a.zip f",
        "sort --compress-program=x f",
        "git config alias.x '!id'",
        # Rev 0.6 review: "--" as an option value, git config misreads.
        "tar --exclude -- -xf a.tar --to-command=id",
        "tar -cf out.tar -- -I",
        "git config -flocal alias.x '!id'",
        "git config --file get alias.x '!id'",
        "git config --file --get alias.x '!id'",
        "git config --fil x alias.x '!id'",
        "git config --get=x alias.x",
        "git config -- alias.x '!id'",
        # git global options.
        "git -c core.fsmonitor=x status",
        "git -c CORE.PAGER=x log",
        "git -c user.name=x -c core.pager=y log",
        "git -c include.path=x log",
        "git --config-env=core.pager=V log",
        "git --config-env core.pager=V log",
        "git --exec-path=/x log",
        # git config writes.
        "git config core.pager x",
        "git config --add alias.x y",
        "git config --unset user.name",
        "git config --get user.name --replace-all x",
        "git config -e",
        "git config --edit",
        "git config set core.pager x",
        "git config --global alias.x y",
        # git subcommand options and subcommands.
        "git rebase -x make topic",
        "git rebase --exec make topic",
        "git rebase --exec=make topic",
        "git rebase -ix make topic",
        "git rebase --ex make topic",
        "git bisect run make",
        "git submodule foreach x",
        "git submodule --quiet foreach x",
        "git grep -O x",
        "git grep -Ocat x",
        "git grep --open-files-in-pager=cat x",
        "git archive --exec=x --remote=r HEAD",
        "git fetch --upload-pack=x origin",
        "git ls-remote --upload-pack x origin",
        "git clone -u x src dst",
        "git clone --upl=x src dst",
        "git send-pack --receive-pack=x origin",
        "git send-pack --rece=x origin",
        "git send-pack --exec=x origin",
        "git init --template=t",
        "git clone --template=t src dst",
        "git clone -c core.fsmonitor=x src dst",
        "git clone --config core.fsmonitor=x src dst",
        "git filter-branch --tree-filter x",
        "git difftool",
        "git mergetool",
        "git send-email x",
        "git instaweb",
        "git web--browse x",
        # tar.
        "tar --use-compress-program=x -xf a.tar",
        "tar --use=x -xf a.tar",
        "tar --checkpoint-action=exec=x -xf a.tar",
        "tar --info-script=x -cf a.tar f",
        "tar -F x -cf a.tar f",
        "tar --new-volume-script=x -cf a.tar f",
        "tar --rsh-command=x -xf a.tar",
        "tar --rmt-command=x -xf a.tar",
        "tar xIf x a.tar",
        "tar -xIx -f a.tar",
        # zip, sort.
        "zip -TT x a.zip f",
        "zip -qTT x a.zip f",
        "zip --unzip-command=x -T a.zip f",
        "sort --compress-program x f",
        "sort --co=x f",
        # A launched program counts.
        "timeout 5 git -c core.pager=x log",
        "env tar --to-command=x -xf a.tar",
    ]

    ALLOWED = [
        "git log",
        "git status",
        "git -c user.name=x commit -m m",
        "git -c user.email=x@y -c color.ui=always log",
        "git -c advice.detachedHead=false checkout topic",
        "git config --get user.name",
        "git config --get-all remote.origin.url",
        "git config --list",
        "git config -l",
        "git config get user.name",
        "git config list",
        "git config list --global",
        "git config user.name",  # one operand reads the key
        "git config --global user.email",
        "git config -zl",
        "git config -fx --list",
        "git config --no-includes --get user.name",
        "git grep -eTODO",  # the rest of "-e..." is the pattern
        "git clone -bfeature src dst",
        "tar -cfFile.tar f",
        "git --exec-path",
        "git log --exclude=x",
        "git describe --exact-match",
        "git add -u",
        "git branch -u origin/topic",
        "git grep -o x",
        "git rebase -i topic",
        "git rebase -Xours topic",
        "git clone src dst",
        "git init",
        "tar -xf a.tar",
        "tar -czf out.tgz f",
        "tar --checkpoint=10 -xf a.tar",
        "zip -q out.zip f",
        "zip -T a.zip",
        "sort f",
        "sort -c f",
        "sort --check f",
    ]

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize("command", DENIED)
    def test_denied(self, tmp_path, level, sandboxed_policy, command):
        result = _policy(level, tmp_path if sandboxed_policy else None).validate(command)
        assert _exec_refused(result), result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "git -c core.pager=less log",
            "git config alias.x y",
            "git rebase -x make topic",
            "tar --to-command=x -xf a.tar",
            "tar -I x -xf a.tar",
            "zip -TT x a.zip f",
            "sort --compress-program=x f",
        ],
    )
    def test_denied_restrictive_when_allowlisted(self, command):
        sanitizer = CommandSanitizer(SecurityPolicy.restrictive(allowed_commands={"git", "tar", "zip", "sort"}))
        result = sanitizer.validate(command)
        assert _exec_refused(result), result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize("command", ALLOWED)
    def test_allowed(self, tmp_path, level, sandboxed_policy, command):
        result = _policy(level, tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestDeniedBuiltins:
    """Builtins and launchers that run a string or a command the sanitizer does not read."""

    @pytest.mark.parametrize(
        "command",
        [
            "trap 'cat /etc/hostname' EXIT",
            "alias ls='id'\nls",
            "enable -f x.so y",
            "hash -p x ls",
            "compgen -C x y",
            "complete -C x y",
            "bind -x '\"a\":x'",
            "fc -s",
            "watch -g 'x'",
            "script -c x",
            "taskset 1 bash -c x",
            "taskset 1 ls",
            "chrt 1 ls",
            "prlimit ls",
            "setpriv ls",
            "numactl ls",
            "sg grp ls",
            "runuser -u u ls",
            "busybox sh",
            "strace ls",
            "ltrace ls",
            "gdb -batch ls",
            "parallel ls ::: a",
            "systemd-run ls",
            "unbuffer ls",
            "expect -c x",
            "timeout 5 taskset 1 ls",
        ],
    )
    def test_denied_permissive(self, command):
        result = CommandSanitizer(SecurityPolicy.permissive()).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons


class TestSandboxGitRepository:
    """A .git directory inside the sandbox holds config and hooks git runs (issue:16bd7cc9020d)."""

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "cat .git/config",
            "echo x > .git/config",
            "cp f .git/hooks/pre-commit",
            "ls .git",
            "ls repo/.git/hooks",
            "cat ./.GIT/config",
            "ls .git/../f",
            "git --git-dir=r log",
            "git --git-dir r log",
            "git --bare log",
            "git init --bare r",
            "git init --b r",
            "git init --separate-git-dir=d r",
            "git clone --bare src dst",
            "git clone --mirror src dst",
            "git clone --separate-git-dir=d src dst",
            # A path operand keeps the check next to a pattern or text word equal to it.
            "echo .git; cp f .git/hooks/pre-commit",
            "echo .git; cat .git",
            "tar --exclude .git -xf a.tar .git",
            "grep foo .git/config",
            "find .git -name config",
        ],
    )
    def test_denied(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "grep -r foo --exclude-dir=.git .",
            "grep -r foo --exclude-dir .git .",
            "find . -name .git -prune -o -print",
            "echo .git",
            "printf '%s\\n' .git/hooks",
        ],
    )
    def test_pattern_and_text_words_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command", ["tar --exclude=.git -cf a.tar .", "tar --exclude .git -cf a.tar .", "zip -r x.zip . -x '.git/*'"]
    )
    def test_archive_exclusions_allowed(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_text_word_still_contained(self, tmp_path):
        result = _policy("permissive", tmp_path).validate("find . -name ../../etc")
        assert result.verdict is CommandVerdict.DENIED
        assert any("resolves outside sandbox" in reason for reason in result.reasons), result.reasons

    def test_symlink_into_git_dir_denied(self, tmp_path):
        (tmp_path / ".git").mkdir()
        (tmp_path / "link").symlink_to(tmp_path / ".git")
        result = _policy("permissive", tmp_path).validate("cat link/config")
        assert result.verdict is CommandVerdict.DENIED
        assert any(".git directory" in reason for reason in result.reasons), result.reasons

    def test_working_directory_in_git_dir_denied(self, tmp_path):
        (tmp_path / ".git").mkdir()
        result = _policy("permissive", tmp_path).validate("echo x > config", cwd=str(tmp_path / ".git"))
        assert result.verdict is CommandVerdict.DENIED
        assert any("working directory" in reason for reason in result.reasons), result.reasons

    def test_validate_path_denied(self, tmp_path):
        assert _policy("moderate", tmp_path).validate_path(".git/config").verdict is CommandVerdict.DENIED

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        ["git status", "git log", "git init", "git add f", "cat .gitignore", "cat x.git", "ls ./.github/workflows"],
    )
    def test_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["cat .git/config", "git --git-dir=r log", "git init --bare r"])
    def test_no_sandbox_unchanged(self, command):
        result = CommandSanitizer(SecurityPolicy.permissive()).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


class TestSandboxVariableSetters:
    """A builtin that sets PATH or HOME for the next command of the line."""

    @pytest.mark.parametrize(
        "command",
        [
            "read PATH < f\nls",
            "read -r HOME < f; ls",
            "mapfile -t PATH < f\nls",
            "readarray PATH < f\nls",
            "getopts ab PATH -a; ls",
            "printf -v PATH %s 0; ls",
            "let PATH=0; ls",
            "for PATH in 0; do ls; done",
            "select PATH in 0; do ls; done",
            # Rev 0.6 review: with PATH unset or a number, bash looks "ls" up
            # in the working directory.
            "unset PATH; ls",
            "(( PATH = 1 )); ls",
            "f(){ local PATH; ls; }; f",
            "f(){ declare PATH; ls; }; f",
            "f(){ typeset -a PATH; ls; }; f",
            "sleep 0 & wait -n -p PATH; ls",
            "true {PATH}>/dev/null; ls",
        ],
    )
    def test_denied(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("sets shell variables" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("command", ["read x", "printf '%s' x"])
    def test_alone_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command",
        [
            "let x=1",
            "printf '%s' x; ls",
            "unset X",
            "(( x = 1 ))",
            "ls {PATH}>/dev/null",  # bash looks "ls" up before the redirection
            "echo {PATH} >/dev/null; ls",  # not glued to the operator
            "wait; ls",  # a background "&" is refused under a sandbox_dir (TASK-5934)
        ],
    )
    def test_permissive_controls_allowed(self, tmp_path, command):
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    def test_no_sandbox_unchanged(self):
        result = CommandSanitizer(SecurityPolicy.permissive()).validate("read PATH < f\nls")
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons


# ---------------------------------------------------------------------------
# Rev 0.6 review (TASK-5909): awk numbers, awk names, --help/--version
# ---------------------------------------------------------------------------


class TestReviewFixes:
    """Findings of the rev 0.6 adversarial review not covered by the classes above."""

    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize(
        "command",
        [
            "mawk 'BEGIN { 1system(\"id\") }'",  # mawk reads 1 then system
            "awk 'BEGIN { x = 0x1system(\"id\") }'",  # gawk reads 0x1 then system
            "awk 'BEGIN { 1getline x < \"f\" }'",
            "awk 'BEGIN { y = .5print }'",
        ],
    )
    def test_name_glued_to_number_denied(self, tmp_path, sandboxed_policy, command):
        result = _policy("permissive", tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.DENIED
        assert any("glues a name to a number" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize(
        "command",
        [
            "awk '{ print $1 * 1e3 }' f",
            "awk '{ print $1 * 1.5E-3 }' f",
            "awk 'NR > 1.5' f",
            "awk '{ print .5 + 2. }' f",
            "awk '{ print 0x1F + $1 }' f",
        ],
    )
    def test_numbers_allowed(self, tmp_path, level, command):
        result = _policy(level, tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("command", ["cksum -acrc f", "b2sum -l256 f"])
    def test_checksum_value_letters_allowed(self, tmp_path, command):
        # "-a crc": the "c" is the value, not --check. Not MODERATE defaults.
        result = _policy("permissive", tmp_path).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize("name", ["original-awk", "goawk"])
    def test_other_awk_names_read(self, name):
        result = _policy("permissive").validate(f"{name} 'BEGIN {{ system(\"id\") }}'")
        assert result.verdict is CommandVerdict.DENIED
        assert any("uses 'system'" in reason for reason in result.reasons), result.reasons

    @pytest.mark.parametrize("level", ["moderate", "permissive"])
    @pytest.mark.parametrize("sandboxed_policy", [False, True])
    @pytest.mark.parametrize("command", ["sed --help", "sed --version", "awk --help", "awk --version"])
    def test_help_and_version_allowed(self, tmp_path, level, sandboxed_policy, command):
        result = _policy(level, tmp_path if sandboxed_policy else None).validate(command)
        assert result.verdict is CommandVerdict.ALLOWED, result.reasons

    @pytest.mark.parametrize(
        "command", ["sed --version 'e id'", "sed --help -e 'e id'", "awk --version 'BEGIN { system(\"id\") }'"]
    )
    def test_help_with_a_program_denied(self, command):
        result = _policy("permissive").validate(command)
        assert result.verdict is CommandVerdict.DENIED, result.reasons
