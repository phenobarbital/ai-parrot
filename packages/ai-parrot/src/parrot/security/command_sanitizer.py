"""Command Sanitizer — Shared Security Engine (FEAT-252).

Relocated from ``parrot_tools.shell_tool.security`` into core so that both
``shell_tool`` (via re-export shim) and the new ``PythonCodeSanitizer`` /
``OutputScrubber`` can depend on it without requiring core to import
``parrot_tools``.

Architecture:
    SecurityPolicy (config) → CommandSanitizer (validator) → consumer

Layers (when used via CommandSanitizer.validate):
    0. Basic sanity (empty, length)
    1. Parse & extract base command
    2. Dangerous pattern detection (metacharacters, injection vectors)
    3. Command allow/deny list enforcement by SecurityLevel
    4. Per-command argument restrictions (CommandRule)
    5. Path traversal / sandbox enforcement
    6. Custom denied patterns

Note: ``SecureShellMixin`` is kept in ``parrot_tools.shell_tool.security``
because it is shell-specific.  The generic primitives here are intentionally
stdlib-only (logging, os, re, shlex, glob, dataclasses, enum, pathlib, typing).
"""

from __future__ import annotations

import fnmatch
import glob
import logging
import os
import re
import shlex
from dataclasses import dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Callable, Dict, FrozenSet, List, Optional, Set, Tuple

# =============================================================================
# Enums
# =============================================================================


class SecurityLevel(str, Enum):
    """Security policy levels."""

    RESTRICTIVE = "restrictive"  # Only explicitly allowed commands
    MODERATE = "moderate"  # Allowed commands + safe defaults
    PERMISSIVE = "permissive"  # Everything except explicitly denied


class CommandVerdict(str, Enum):
    """Result of command validation."""

    ALLOWED = "allowed"
    DENIED = "denied"
    NEEDS_REVIEW = "needs_review"  # Treated as DENIED in automated contexts


# =============================================================================
# ValidationResult
# =============================================================================


@dataclass(frozen=True)
class ValidationResult:
    """Immutable result of command validation.

    Attributes:
        verdict: Final decision for the command.
        command: The original command string that was validated.
        reasons: Tuple of human-readable reasons for the verdict.
        sanitized_command: Optional cleaned version of the command (reserved for future use).
        risk_score: Aggregate risk score in range [0.0, 1.0].
            0.0 = completely safe, 1.0 = critical danger.
    """

    verdict: CommandVerdict
    command: str
    reasons: Tuple[str, ...] = ()
    sanitized_command: Optional[str] = None
    risk_score: float = 0.0

    @property
    def is_allowed(self) -> bool:
        """Return True if the command is allowed to execute."""
        return self.verdict == CommandVerdict.ALLOWED

    @property
    def is_denied(self) -> bool:
        """Return True if the command was denied."""
        return self.verdict == CommandVerdict.DENIED

    def __str__(self) -> str:
        """Return a human-readable summary with status indicator."""
        status = "[OK]" if self.is_allowed else "[DENIED]"
        reasons_str = "; ".join(self.reasons) if self.reasons else "OK"
        return f"{status} [{self.verdict.value}] {self.command!r} — {reasons_str}"


# =============================================================================
# CommandRule
# =============================================================================


@dataclass
class CommandRule:
    """Per-command security rule for argument-level restrictions.

    Attributes:
        name: The command this rule applies to (e.g. "curl", "find").
        allowed_args: If set, only these flags/subcommands are permitted.
        denied_args: These flags are always denied regardless of context.
        denied_patterns: Regex patterns applied to the full command string.
            Any match denies the command.
        max_args: Maximum number of arguments (excluding the command itself).
        require_absolute_path: If True, path arguments must be absolute.
        sandbox_paths: If set, path arguments must be under one of these dirs.
            Inherits global sandbox_dir if None.
        allow_pipe: Allow this command to appear in pipe chains.
        allow_redirect: Allow output redirection for this command.
        risk_base: Base risk score contribution (0.0–1.0) added when this
            command is used. Individual violations add on top of this.
    """

    name: str
    allowed_args: Optional[Set[str]] = None
    denied_args: Set[str] = field(default_factory=set)
    denied_patterns: List[str] = field(default_factory=list)
    max_args: Optional[int] = None
    require_absolute_path: bool = False
    sandbox_paths: Optional[List[str]] = None
    allow_pipe: bool = False
    allow_redirect: bool = False
    risk_base: float = 0.0


# =============================================================================
# CommandSecurityError
# =============================================================================


class CommandSecurityError(Exception):
    """Raised when a command fails security validation.

    Attributes:
        result: The ValidationResult that triggered the denial.

    Example:
        try:
            shell_tool.assert_command_safe("rm -rf /")
        except CommandSecurityError as exc:
            print(exc.result.reasons)
            print(exc.result.risk_score)
    """

    def __init__(self, message: str, result: ValidationResult) -> None:
        """Initialise with a message and the validation result.

        Args:
            message: Human-readable description of the denial.
            result: The ValidationResult that caused the error.
        """
        super().__init__(message)
        self.result = result


# =============================================================================
# Default denied commands
# =============================================================================


_DEFAULT_DENIED_COMMANDS: Set[str] = {
    # Destructive / system-altering
    "rm",
    "rmdir",
    "shred",
    "dd",
    "mkfs",
    "fdisk",
    "parted",
    "mount",
    "umount",
    "wipefs",
    # Privilege escalation
    "sudo",
    "su",
    "doas",
    "pkexec",
    "chown",
    "chgrp",
    "chmod",
    # Network attack surface
    "nc",
    "ncat",
    "netcat",
    "nmap",
    "socat",
    "telnet",
    "ssh",
    "scp",
    "sftp",
    "rsync",
    # Interpreters / shells (prevent shell escape)
    "bash",
    "sh",
    "zsh",
    "fish",
    "csh",
    "tcsh",
    "ksh",
    "dash",
    "perl",
    "ruby",
    "lua",
    "php",
    # Run a script in the calling shell. The raw-string Layer 2 pattern misses
    # the quoted names ("source" x.sh, '.' x.sh, \. x.sh); Layer 4b does not.
    "source",
    ".",
    # Builtins and launchers that run a string or a command the sanitizer does
    # not read, or change which program a name runs (TASK-5908).
    "trap",
    "alias",
    "enable",
    "hash",
    "coproc",
    "compgen",
    "complete",
    "bind",
    "fc",
    "watch",
    "script",
    "taskset",
    "chrt",
    "prlimit",
    "setpriv",
    "numactl",
    "sg",
    "runuser",
    "busybox",
    "strace",
    "ltrace",
    "gdb",
    "parallel",
    "systemd-run",
    "unbuffer",
    "expect",
    # System management
    "systemctl",
    "service",
    "init",
    "reboot",
    "shutdown",
    "halt",
    "poweroff",
    "kill",
    "killall",
    "pkill",
    # Package managers (prevent installing backdoors)
    "apt",
    "apt-get",
    "dpkg",
    "yum",
    "dnf",
    "pacman",
    "snap",
    "flatpak",
    "brew",
    # Credential / config access
    "passwd",
    "chpasswd",
    "useradd",
    "userdel",
    "usermod",
    "groupadd",
    "groupdel",
    "groupmod",
    "visudo",
    "crontab",
    "at",
    # Dangerous data exfiltration / encoding
    "base64",
    "xxd",
    "od",
    # Container / VM escape
    "docker",
    "podman",
    "lxc",
    "lxd",
    "qemu",
    "qemu-system-x86_64",
    "nsenter",
    "unshare",
    "chroot",
    # Filesystem / disk
    "losetup",
    "cryptsetup",
    "lvm",
    "vgcreate",
    "lvcreate",
    # Dangerous utilities
    "eval",
    "exec",
    "xargs",
}

# =============================================================================
# Safe default commands for MODERATE policy
# =============================================================================

_MODERATE_SAFE_DEFAULTS: Set[str] = {
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "grep",
    "find",
    "echo",
    "date",
    "whoami",
    "pwd",
    "env",
    "printenv",
    "uname",
    "sort",
    "uniq",
    "cut",
    "awk",
    "sed",
    "tr",
    "tee",
    "diff",
    "md5sum",
    "sha256sum",
    "file",
    "stat",
    "python3",
    "python",
    "pip",
    "node",
    "npm",
    "git",
    "curl",
    "wget",
    "mkdir",
    "cp",
    "mv",
    "touch",
    "which",
    "type",
    "true",
    "false",
    "test",
    "[",
    "printf",
    "read",
    "basename",
    "dirname",
    "realpath",
    "zip",
    "unzip",
    "tar",
    "gzip",
    "gunzip",
    "jq",
    "column",
    "less",
    "more",
    "strings",
    "ps",
    "top",
    "df",
    "du",
    "free",
    "hostname",
    "id",
}


# =============================================================================
# Default per-command rules
# =============================================================================


def _default_command_rules() -> Dict[str, CommandRule]:
    """Return default per-command security rules for MODERATE/PERMISSIVE policies.

    Returns:
        Mapping of command name to its CommandRule.
    """
    return {
        "curl": CommandRule(
            name="curl",
            denied_args={"-o", "--output", "-O", "--remote-name"},
            denied_patterns=[
                r"file://",  # Local file access via curl
                r"gopher://",  # SSRF vector
                r"dict://",  # SSRF vector
                r"ldap://",  # SSRF vector
            ],
            risk_base=0.3,
        ),
        "wget": CommandRule(
            name="wget",
            denied_patterns=[
                r"file://",
                r"--post-data",
                r"--post-file",
            ],
            risk_base=0.3,
        ),
        "git": CommandRule(
            name="git",
            risk_base=0.1,
        ),
        "find": CommandRule(
            name="find",
            denied_args={"-exec", "-execdir", "-ok", "-okdir", "-delete"},
            risk_base=0.2,
        ),
        "cp": CommandRule(
            name="cp",
            sandbox_paths=None,  # Inherits global sandbox_dir
            risk_base=0.2,
        ),
        "mv": CommandRule(
            name="mv",
            sandbox_paths=None,
            risk_base=0.3,
        ),
        "python3": CommandRule(
            name="python3",
            denied_patterns=[
                r"-c\s+.*(?:import\s+os|import\s+subprocess|shutil\.rmtree|exec\s*\(|eval\s*\()",
            ],
            risk_base=0.4,
        ),
        "python": CommandRule(
            name="python",
            denied_patterns=[
                r"-c\s+.*(?:import\s+os|import\s+subprocess|shutil\.rmtree|exec\s*\(|eval\s*\()",
            ],
            risk_base=0.4,
        ),
        "pip": CommandRule(
            name="pip",
            allowed_args={"install", "list", "show", "freeze", "search", "download", "check"},
            denied_args={"--target", "--prefix", "--root"},
            risk_base=0.3,
        ),
        "sed": CommandRule(
            name="sed",
            denied_args={"-i"},  # In-place editing can be destructive
            risk_base=0.2,
        ),
        "awk": CommandRule(
            name="awk",
            denied_patterns=[r"system\s*\(", r"\bgetline\b"],
            risk_base=0.3,
        ),
        "rm": CommandRule(
            name="rm",
            # Explicit single-flag denylist
            denied_args={"-r", "-R", "--recursive", "-f", "--force"},
            # Catch combined flags containing r, R, or f (e.g. -rf, -fr, -rfi)
            denied_patterns=[r"-[a-zA-Z]*[rRf]"],
            risk_base=0.6,  # Elevated but below denial threshold when args pass
        ),
    }


# =============================================================================
# SecurityPolicy
# =============================================================================


@dataclass
class SecurityPolicy:
    """Configurable security policy for command execution.

    Three preset factory methods are available covering the most common
    use cases. For fine-grained control, instantiate directly and set
    individual fields.

    Attributes:
        level: The broad security level governing default allow/deny behaviour.
        allowed_commands: Commands explicitly permitted. In RESTRICTIVE mode
            only these commands may run. In MODERATE mode these are merged
            with the safe defaults.
        denied_commands: Commands explicitly denied regardless of level.
        command_rules: Per-command argument restrictions keyed by command name.
        sandbox_dir: If set, all path arguments must resolve under this directory.
            This is a check of the command's words, not a containment boundary:
            a program that is allowed to run code (an interpreter, a
            PERMISSIVE policy) reaches every file the process can. Under a
            ``sandbox_dir`` a program inside the sandbox cannot run, and
            ``moderate()`` leaves the interpreters out of its defaults.
        max_command_length: Maximum number of characters in a single command.
        max_output_bytes: Maximum stdout bytes collected before truncation.
        max_stderr_bytes: Maximum stderr bytes collected before truncation.
        allow_shell_operators: Allow pipe (|) and output redirect (>, >>).
        allow_chaining: Allow command chaining (;, &&, ||).
        allow_env_expansion: Allow environment variable expansion ($VAR, ${VAR}).
        allow_command_substitution: Allow $(...) and backtick substitution.
        allow_glob: Allow glob patterns (*, ?, [...]).
        denied_patterns: Extra regex patterns applied to every command string.
        audit_log: Log all validation decisions at WARNING level when denied.

    Example:
        >>> policy = SecurityPolicy.restrictive(
        ...     allowed_commands={"git", "python3", "ls"},
        ...     sandbox_dir="/home/agent/workspace",
        ... )
        >>> sanitizer = CommandSanitizer(policy)
        >>> result = sanitizer.validate("rm -rf /")
        >>> result.is_denied
        True
    """

    level: SecurityLevel = SecurityLevel.MODERATE

    # Command access control
    allowed_commands: Set[str] = field(default_factory=set)
    denied_commands: Set[str] = field(default_factory=lambda: _DEFAULT_DENIED_COMMANDS.copy())
    command_rules: Dict[str, CommandRule] = field(default_factory=_default_command_rules)

    # Sandbox
    sandbox_dir: Optional[str] = None

    # Resource limits
    max_command_length: int = 4096
    max_output_bytes: int = 1_048_576  # 1 MB
    max_stderr_bytes: int = 262_144  # 256 KB

    # Shell feature toggles
    allow_shell_operators: bool = False  # pipes and redirects
    allow_chaining: bool = False  # ;, &&, ||
    allow_env_expansion: bool = False  # $VAR, ${VAR}
    allow_command_substitution: bool = False  # $(...), `...`
    allow_glob: bool = True

    # Custom denied patterns (regex strings)
    denied_patterns: List[str] = field(default_factory=list)

    # Audit
    audit_log: bool = True

    # ------------------------------------------------------------------
    # Factory methods
    # ------------------------------------------------------------------

    @classmethod
    def restrictive(
        cls,
        allowed_commands: Optional[Set[str]] = None,
        sandbox_dir: Optional[str] = None,
        command_rules: Optional[Dict[str, CommandRule]] = None,
    ) -> "SecurityPolicy":
        """Create a restrictive policy — only explicitly allowed commands run.

        This is the recommended default for AI agent tools where the set of
        permitted operations is known in advance.

        Args:
            allowed_commands: Exact set of commands the agent may execute.
            sandbox_dir: All path arguments must resolve under this directory.
            command_rules: Per-command argument rules, used as given. ``None``
                carries the default rule (``_default_command_rules``) of each
                allowed command, without its ``risk_base``: the allowlist already
                decides that the command may run, while the rule still refuses
                the arguments that make it run something else (``find -exec``,
                ``rm -rf``).

        Returns:
            A SecurityPolicy configured for maximum restriction.
        """
        allowed = allowed_commands or set()
        if command_rules is None:
            command_rules = {
                name: replace(rule, risk_base=0.0) for name, rule in _default_command_rules().items() if name in allowed
            }
        return cls(
            level=SecurityLevel.RESTRICTIVE,
            allowed_commands=allowed,
            denied_commands=set(),  # Denylist is irrelevant; allowlist wins
            command_rules=command_rules,
            sandbox_dir=sandbox_dir,
            max_command_length=2048,
            allow_shell_operators=False,
            allow_chaining=False,
            allow_env_expansion=False,
            allow_command_substitution=False,
            allow_glob=False,
            denied_patterns=[],
            audit_log=True,
        )

    @classmethod
    def moderate(
        cls,
        allowed_commands: Optional[Set[str]] = None,
        sandbox_dir: Optional[str] = None,
    ) -> "SecurityPolicy":
        """Create a moderate policy — safe defaults plus user-specified commands.

        Pipes are permitted but chaining (;, &&, ||) and variable/command
        expansion are blocked. Per-command argument rules apply.

        Args:
            allowed_commands: Additional commands to permit on top of the
                built-in safe defaults. Merged with ``_MODERATE_SAFE_DEFAULTS``.
            sandbox_dir: All path arguments must resolve under this directory.
                With one, the interpreters (``python``, ``python3``, ``pip``,
                ``node``, ``npm``) leave the defaults: their code reaches files
                the argument checks never see. List them in
                ``allowed_commands`` to allow them anyway.

        Returns:
            A SecurityPolicy configured for moderate restriction.
        """
        merged = _MODERATE_SAFE_DEFAULTS.copy()
        if sandbox_dir:
            merged -= _SANDBOX_INTERPRETERS
        if allowed_commands:
            merged.update(allowed_commands)
        return cls(
            level=SecurityLevel.MODERATE,
            allowed_commands=merged,
            denied_commands=_DEFAULT_DENIED_COMMANDS.copy(),
            command_rules=_default_command_rules(),
            sandbox_dir=sandbox_dir,
            max_command_length=4096,
            allow_shell_operators=True,  # pipes allowed
            allow_chaining=False,
            allow_env_expansion=False,
            allow_command_substitution=False,
            allow_glob=True,
            denied_patterns=[],
            audit_log=True,
        )

    @classmethod
    def permissive(
        cls,
        denied_commands: Optional[Set[str]] = None,
        sandbox_dir: Optional[str] = None,
    ) -> "SecurityPolicy":
        """Create a permissive policy — everything allowed except denied commands.

        Chaining and environment variable expansion are permitted. Command
        substitution remains blocked. Use only in trusted environments: a
        denylist is not a containment boundary.

        Args:
            denied_commands: Commands to deny. Defaults to
                ``_DEFAULT_DENIED_COMMANDS``.
            sandbox_dir: All path arguments must resolve under this directory.
                With one, ``_SANDBOX_PERMISSIVE_DENIED`` is denied too (the
                Python and JavaScript interpreters and package runners, the
                build runners, ``rg``, ``fd``, ``man``, ``ag``, ``ack``, the vi
                family and ``ed``), a custom ``denied_commands`` set included;
                that set is copied, never changed. A caller that needs one of
                them under a sandbox builds its ``SecurityPolicy`` itself.

        Returns:
            A SecurityPolicy configured for minimal restriction.
        """
        # Build the effective denied set; if the caller passes a custom set,
        # use it as-is. Otherwise start from the defaults and remove "rm" so
        # that single-file deletion is permitted (guarded by CommandRule below).
        if denied_commands is not None:
            effective_denied = denied_commands
        else:
            effective_denied = _DEFAULT_DENIED_COMMANDS.copy()
            effective_denied.discard("rm")
        # Code runners reach files the sandbox check never sees (TASK-5933).
        if sandbox_dir:
            effective_denied = set(effective_denied) | _SANDBOX_PERMISSIVE_DENIED

        # Extend command rules with the rm rule so permissive mode still
        # enforces restrictions on recursive/force flags.
        rules = _default_command_rules()  # rm CommandRule is already included

        return cls(
            level=SecurityLevel.PERMISSIVE,
            allowed_commands=set(),
            denied_commands=effective_denied,
            command_rules=rules,
            sandbox_dir=sandbox_dir,
            max_command_length=8192,
            allow_shell_operators=True,
            allow_chaining=True,
            allow_env_expansion=True,
            allow_command_substitution=False,  # Still dangerous even in permissive
            allow_glob=True,
            denied_patterns=[],
            audit_log=True,
        )


# =============================================================================
# Dangerous shell patterns registry
# =============================================================================

# Each entry: (regex_pattern, human_description, risk_score)
_DANGEROUS_PATTERNS: List[Tuple[str, str, float]] = [
    # Command substitution
    (r"\$\(", "command substitution $(…)", 0.9),
    (r"`[^`]+`", "backtick command substitution", 0.9),
    # Process substitution
    (r"<\(", "process substitution <(…)", 0.8),
    (r">\(", "process substitution >(…)", 0.8),
    # Command chaining
    (r";\s*\S", "command chaining with ;", 0.7),
    (r"\|\|", "OR chaining ||", 0.6),
    (r"&&", "AND chaining &&", 0.6),
    # Pipes and redirects
    (r"\|(?!\|)", "pipe operator |", 0.3),
    (r">\s*>?", "output redirection >/ >>", 0.5),
    # Environment expansion
    (r"\$\{[^}]+\}", "variable expansion ${…}", 0.5),
    (r"\$[A-Za-z_][A-Za-z0-9_]*", "environment variable $VAR", 0.4),
    # Path traversal
    (r"\.\./", "path traversal ../", 0.7),
    # Sensitive system files
    (r"/etc/(?:passwd|shadow|sudoers|gshadow|master\.passwd)", "sensitive system files", 0.95),
    # Kernel / device filesystem access
    (r"/proc/", "kernel filesystem /proc/", 0.8),
    (r"/sys/", "kernel filesystem /sys/", 0.8),
    (r"/dev/(?!null|zero|urandom|random)", "device filesystem /dev/", 0.8),
    # Dangerous builtins
    (r"\beval\s", "eval builtin", 0.9),
    (r"\bexec\s", "exec builtin", 0.9),
    (r"\bsource\s|(?:^|;|&&|\|\|)\s*\.\s+\S", "source/dot command", 0.8),
    # Arbitrary execution helpers
    (r"\bxargs\s", "xargs (can execute arbitrary commands)", 0.7),
    # Device node creation
    (r"(?:mk|mknod)\s+.*/dev/", "device node creation", 0.95),
    # Escape sequences that could obfuscate commands
    (r"\\x[0-9a-fA-F]{2}", "hex escape sequences", 0.6),
]


# =============================================================================
# Shell words for the path sandbox (Layer 5)
# =============================================================================

# "\r" is an ordinary character to /bin/sh, not a blank.
_SHELL_BLANKS = frozenset(" \t\n")
# Outside single quotes the shell deletes a backslash-newline before splitting words.
_LINE_CONTINUATION = "\\\n"
# Unquoted, these end a word: control operators and redirections.
_SHELL_OPERATOR_CHARS = frozenset("|&;<>()")
_GLOB_CHARS = frozenset("*?[")
# A glob pattern component holding an active (or escaped "[*]") metacharacter.
_GLOB_MAGIC = re.compile(r"[*?[]")
# A "$" followed by one of these starts an expansion: $NAME, $1, $@, ${…}, $(…),
# bash $[…] arithmetic, and (bash, unquoted only) $'…' / $"…".
_EXPANSION_START = re.compile(r"[A-Za-z0-9_@*#?$!{(\[\-'\"]")
_EXPANSION_START_DQ = re.compile(r"[A-Za-z0-9_@*#?$!{(\[\-]")
# A here-document delimiter plain enough that every shell ends the body at the same line.
_PLAIN_DELIMITER = re.compile(r"[A-Za-z0-9_.\-]+")
# Directory entries the globs of one command may examine. Past this the glob is
# not expanded and the command is refused, so validation stays fast and bounded.
_GLOB_SCAN_LIMIT = 10_000
# Harmless outside any sandbox, and the usual target of "2>/dev/null".
_DEV_NULL = Path(os.devnull)
# Operator runs that only redirect a file descriptor. Every other run of
# "| & ; < > ( )" ("|", "||", "&&", ";", "&", "(", ")", "|&", ...) ends a simple command.
_REDIRECTION_OPERATORS = frozenset({"<", ">", ">>", "<<", "<<<", "<>", ">|", ">&", "<&", "&>", "&>>"})
# Reserved words that may come before the command name of a simple command.
_LEADING_RESERVED_WORDS = frozenset({"!", "{", "}", "if", "then", "else", "elif", "fi", "do", "done", "while", "until"})
# A shell variable assignment: an unquoted NAME followed by "=".
_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
# "{NAME}" glued to a redirection operator: bash stores the descriptor number in NAME.
_FD_VARIABLE_WORD = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")
# Unquoted, these make the shell expand a command name into something else.
_NAME_PATTERN_CHARS = frozenset("*?[{")
# Builtins whose NAME=value arguments set (and may export) shell variables.
_DECLARATION_COMMANDS = frozenset({"export", "readonly", "declare", "typeset", "local"})
# Builtins that move the shell, so the later commands of the line resolve
# relative paths in another directory.
_DIRECTORY_CHANGERS = frozenset({"cd", "pushd", "popd"})
# git global options whose value is the next word (the subcommand comes after).
_GIT_VALUE_OPTIONS = frozenset(
    {"-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix", "--list-cmds", "--attr-source"}
)
# Interpreters run code the argument checks never see. Under a sandbox_dir,
# SecurityPolicy.moderate() leaves them out unless the caller lists them.
_SANDBOX_INTERPRETERS: FrozenSet[str] = frozenset({"python", "python3", "pip", "node", "npm"})
# The vi family and ed read editor commands, "!cmd" included, from their
# arguments and their input (TASK-5933): refused at every level.
_VI_FAMILY: FrozenSet[str] = frozenset(
    "vi vim nvim ex view vimdiff rvim rview gvim gview evim eview gvimdiff vim.basic vim.tiny vim.nox vim.gtk3".split()
)
# Programs that run code or commands the argument checks never see. Under a
# sandbox_dir, SecurityPolicy.permissive() denies them, a caller's set included
# (TASK-5933). The denylist matches the exact basename, so versioned names are
# listed. A denylist is never complete.
_SANDBOX_PERMISSIVE_DENIED: FrozenSet[str] = (
    frozenset(
        # Python and JavaScript interpreters and package runners.
        "python python2 python2.7 python3 pypy pypy3 pip pip2 pip3 pipx uv uvx".split()
        + [f"python3.{minor}" for minor in range(20)]
        + [f"pip3.{minor}" for minor in range(20)]
        + "node nodejs npm npx pnpm yarn deno bun".split()
        # Build runners.
        + "make gmake cmake ninja".split()
        # Programs with options that run a command.
        + "rg fd fdfind man ag ack ack-grep ed".split()
        # Other interpreters and REPLs, and programs that evaluate code (TASK-5935).
        + "tclsh wish julia R Rscript guile racket pwsh java jshell groovy scala kotlin".split()
        + "erl escript elixir iex ghci runghc runhaskell ocaml swipl emacs m4".split()
        + "lua5.1 lua5.2 lua5.3 lua5.4 luajit".split()
        # Clients with a shell escape (ftp's "!", psql's backslash-!, sqlite3's ".shell").
        + "sqlite3 psql mysql mariadb ftp lftp mail mailx pg".split()
        # Toolchains and build or package runners: they run project code, build
        # scripts or the programs their options name (gcc -B/-wrapper).
        + "cargo rustc go gcc cc c++ g++ clang clang++ javac".split()
        + "mvn gradle sbt ant rake just bundle gem composer dotnet swift meson scons bazel".split()
        + [f"{compiler}-{major}" for compiler in ("gcc", "g++") for major in range(4, 20)]
        + [f"{compiler}-{major}" for compiler in ("clang", "clang++") for major in range(3, 25)]
        # Launchers that run their argument as a program.
        + "setarch linux32 linux64 i386 x86_64 uname26 fakeroot fakeroot-sysv fakeroot-tcp".split()
        + "dbus-run-session dbus-launch valgrind faketime xvfb-run catchsegv proot firejail bwrap".split()
        + "nsenter runuser chroot capsh".split()
        # Terminal multiplexers: their server runs commands and outlives the action.
        + "tmux screen byobu dtach abduco".split()
    )
    | _VI_FAMILY
)
# Launchers nested deeper than this are refused.
_MAX_LAUNCH_DEPTH = 8


@dataclass(frozen=True)
class _Launcher:
    """How the arguments of a launcher (``env``, ``timeout``, ...) reach the command it runs.

    Only the options listed here are understood; any other option is refused,
    so a mis-read can never make the sanitizer check a word other than the
    command that runs.

    Attributes:
        flags: Options that take no value (a long one may still carry ``=value``).
        value_options: Options that take a value, glued or as the next word.
        operands: Positional operands before the command (``timeout DURATION``).
        code_options: Options whose value is a command string: refused.
        chdir_options: Options that change the command's working directory.
        lookup_options: Options after which nothing is launched (``command -v``).
        assignments: ``NAME=value`` operands set the command's environment (``env``).
        numeric_flags: ``-N`` is a flag (obsolete ``nice -10``).
        clear_options: Options that empty the command's environment (``env -i``).
        unset_options: Options whose value names a variable removed from it (``env -u``).
    """

    flags: FrozenSet[str] = frozenset()
    value_options: FrozenSet[str] = frozenset()
    operands: int = 0
    code_options: FrozenSet[str] = frozenset()
    chdir_options: FrozenSet[str] = frozenset()
    lookup_options: FrozenSet[str] = frozenset()
    assignments: bool = False
    numeric_flags: bool = False
    clear_options: FrozenSet[str] = frozenset()
    unset_options: FrozenSet[str] = frozenset()


_LAUNCHERS: Dict[str, _Launcher] = {
    "env": _Launcher(
        flags=frozenset(
            {
                "-",
                "-i",
                "--ignore-environment",
                "-0",
                "--null",
                "-v",
                "--debug",
                "--block-signal",
                "--default-signal",
                "--ignore-signal",
                "--list-signal-handling",
            }
        ),
        value_options=frozenset({"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}),
        code_options=frozenset({"-S", "--split-string"}),
        chdir_options=frozenset({"-C", "--chdir"}),
        assignments=True,
        clear_options=frozenset({"-", "-i", "--ignore-environment"}),
        unset_options=frozenset({"-u", "--unset"}),
    ),
    "timeout": _Launcher(
        flags=frozenset({"--preserve-status", "--foreground", "-v", "--verbose"}),
        value_options=frozenset({"-s", "--signal", "-k", "--kill-after"}),
        operands=1,
    ),
    "nice": _Launcher(value_options=frozenset({"-n", "--adjustment"}), numeric_flags=True),
    "nohup": _Launcher(),
    "stdbuf": _Launcher(value_options=frozenset({"-i", "-o", "-e", "--input", "--output", "--error"})),
    "setsid": _Launcher(flags=frozenset({"-c", "--ctty", "-f", "--fork", "-w", "--wait"})),
    "time": _Launcher(
        flags=frozenset({"-p", "--portability", "-v", "--verbose", "-a", "--append", "-q", "--quiet"}),
        value_options=frozenset({"-f", "--format", "-o", "--output"}),
    ),
    "ionice": _Launcher(
        flags=frozenset({"-t", "--ignore"}),
        value_options=frozenset({"-c", "--class", "-n", "--classdata", "-p", "--pid", "-P", "--pgid", "-u", "--uid"}),
    ),
    "flock": _Launcher(
        flags=frozenset(
            {
                "-s",
                "--shared",
                "-x",
                "-e",
                "--exclusive",
                "-u",
                "--unlock",
                "-n",
                "--nb",
                "--nonblock",
                "-o",
                "--close",
                "-F",
                "--no-fork",
                "--verbose",
            }
        ),
        value_options=frozenset({"-w", "--wait", "--timeout", "-E", "--conflict-exit-code", "-c", "--command"}),
        code_options=frozenset({"-c", "--command"}),
        operands=1,
    ),
    "command": _Launcher(flags=frozenset({"-p"}), lookup_options=frozenset({"-v", "-V"})),
    "builtin": _Launcher(),
}


@dataclass
class _LaunchedCommand:
    """What a launcher's arguments say it runs.

    Attributes:
        words: The launched command and its arguments (empty: nothing is launched).
        assignments: ``NAME=value`` operands (``env``).
        problems: Reasons to refuse the launcher outright.
        chdir: The launcher changes the working directory (``env -C``).
        cleared: The launcher empties the command's environment (``env -i``).
        unset: Variables the launcher removes from it (``env -u NAME``).
    """

    words: List["_ShellWord"] = field(default_factory=list)
    assignments: List["_ShellWord"] = field(default_factory=list)
    problems: List[str] = field(default_factory=list)
    chdir: bool = False
    cleared: bool = False
    unset: List[str] = field(default_factory=list)


def _launched_command(name: str, launcher: _Launcher, args: List["_ShellWord"]) -> _LaunchedCommand:
    """Parse a launcher's options and return the command it launches.

    Args:
        name: The launcher's name, for the reason strings.
        launcher: Its option table.
        args: The words after the launcher's name.

    Returns:
        The launched command, its ``env`` assignments, and any reason to refuse.
    """
    found = _LaunchedCommand()
    known = launcher.flags | launcher.value_options | launcher.lookup_options
    index = 0
    while index < len(args):
        text = args[index].text
        if text == "--":
            index += 1
            break
        if text == "-" and "-" in launcher.flags:
            found.cleared = found.cleared or "-" in launcher.clear_options
            index += 1
            continue
        if not text.startswith("-") or text == "-":
            break
        if launcher.numeric_flags and text[1:].isdigit():
            index += 1
            continue
        if text.startswith("--"):
            option, glued, _ = text.partition("=")
            if option not in known:
                found.problems.append(f"launcher '{name}': unknown option '{option}'")
                return found
            options = [option]
            takes_next = option in launcher.value_options and not glued
            value = text.partition("=")[2] if glued else None
        else:
            options, takes_next, value = [], False, None
            for position, letter in enumerate(text[1:], start=1):
                option = f"-{letter}"
                if option not in known:
                    found.problems.append(f"launcher '{name}': unknown option '{option}'")
                    return found
                options.append(option)
                if option in launcher.value_options:
                    # The rest of the cluster, or else the next word, is the value.
                    takes_next = position == len(text) - 1
                    value = text[position + 1 :] or None
                    break
        if takes_next:
            value = args[index + 1].text if index + 1 < len(args) else ""
        for option in options:
            if option in launcher.clear_options:
                found.cleared = True
            if option in launcher.unset_options and value is not None:
                found.unset.append(value)
            if option in launcher.code_options:
                found.problems.append(f"launcher '{name}': option '{option}' runs a command string")
            if option in launcher.chdir_options:
                found.chdir = True
            if option in launcher.lookup_options:
                return found  # nothing is launched
        index += 2 if takes_next else 1
    index += launcher.operands
    if index < len(args) and args[index].text.partition("=")[0] in launcher.code_options:
        # "flock FILE -c CMD": the command string may follow the operand.
        found.problems.append(f"launcher '{name}': option '{args[index].text}' runs a command string")
        return found
    if launcher.assignments:
        while index < len(args) and "=" in args[index].text:
            found.assignments.append(args[index])
            index += 1
    found.words = list(args[index:])
    return found


def _chdir_option_problem(name: str, args: List[str]) -> Optional[str]:
    """Tell whether ``git``, ``make`` or ``tar`` is told to change its working directory.

    A program that changes directory resolves the relative words the sandbox
    check resolved against the command's working directory somewhere else.

    - ``git``: a ``-C`` global option, before the subcommand (``git log -C``
      detects copies and stays allowed).
    - ``make``, ``tar``: ``-C``, ``-C<dir>``, a short-option cluster holding
      ``C``, ``--directory`` (or an abbreviation of it, with or without
      ``=``), anywhere, since both programs permute their arguments and a
      ``--`` may be an option's value (``make -o -- -C dir``); for ``tar``
      also an old-style first argument holding ``C``.

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    if name == "git":
        index = 0
        while index < len(args):
            arg = args[index]
            if arg == "--" or not arg.startswith("-"):
                return None  # the subcommand
            if arg.startswith("-C"):
                return f"'git {arg}' changes the working directory"
            index += 2 if arg in _GIT_VALUE_OPTIONS else 1
        return None
    if name not in ("make", "tar"):
        return None
    for position, arg in enumerate(args):
        if arg.startswith("--"):
            option = arg.partition("=")[0]
            if len(option) > 2 and "--directory".startswith(option):
                return f"'{name} {option}' changes the working directory"
        elif arg.startswith("-"):
            if "C" in arg[1:]:
                return f"'{name} {arg}' changes the working directory"
        elif name == "tar" and position == 0 and "C" in arg:
            return f"'tar {arg}' changes the working directory"
    return None


# --- Option tables (TASK-5907, TASK-5908) -------------------------------------


@dataclass(frozen=True)
class _OptionTable:
    """Options of one program that the sanitizer refuses, read the way getopt reads them.

    No check stops at ``--``: it may be an option's value (``tar --exclude --
    --to-command=id``), so a file operand after it that looks like an option
    is refused too, fail-closed.

    Attributes:
        long: Refused long options, each with the length of its shortest
            abbreviation that counts (getopt accepts a unique prefix; an
            ambiguous one fails, so refusing it costs nothing).
        exceptions: Real long options of the program that are prefixes of a
            refused one (``tar --file``, ``tar --checkpoint``).
        short: Letters (or letter runs) refused in a short-option word
            (``-cT``, ``-T-``, zip ``-TT``), up to the first ``short_values``
            letter.
        short_values: Letters whose value is the rest of the word in every
            implementation the table covers (tar ``-cfFile.tar``): the letters
            after one are its value, not options.
        old_style: Letters refused in an old-style first argument (``tar cT``).
        single_dash: Single-dash words refused (``find -files0-from``).
        at_operand: Refuse a word starting with ``@`` (bsdtar ``@archive``, zip ``@``).
        at_options: Refuse a short option holding ``@`` and a long option whose
            value starts with it (zip ``-@``, ``-i@list``).
        refused: Why the program is refused outright; empty when it is not.
    """

    long: Tuple[Tuple[str, int], ...] = ()
    exceptions: FrozenSet[str] = frozenset()
    short: Tuple[str, ...] = ()
    short_values: str = ""
    old_style: Tuple[str, ...] = ()
    single_dash: Tuple[str, ...] = ()
    at_operand: bool = False
    at_options: bool = False
    refused: str = ""


def _short_option_letters(arg: str, values: str) -> str:
    """Return the option letters of a short-option word: up to and including the first letter in ``values``.

    Args:
        arg: The word, starting with ``-``.
        values: Letters whose value is the rest of the word.

    Returns:
        The letters after the ``-`` that are options, not a glued value.
    """
    letters = arg[1:]
    for position, letter in enumerate(letters):
        if letter in values:
            return letters[: position + 1]
    return letters


def _refused_option(args: List[str], table: _OptionTable) -> Optional[str]:
    """Return the first argument (a long option without its value) that ``table`` refuses.

    Args:
        args: The program's arguments, after quote removal.
        table: What to refuse.

    Returns:
        The refused word, or ``None``.
    """
    for position, arg in enumerate(args):
        if table.at_operand and arg.startswith("@"):
            return arg
        if arg.startswith("--"):
            option, _, value = arg.partition("=")
            if option in table.exceptions:
                continue
            if any(len(option) >= shortest and refused.startswith(option) for refused, shortest in table.long):
                return option
            if table.at_options and value.startswith("@"):
                return arg
        elif arg.startswith("-") and arg != "-":
            if any(arg.startswith(word) for word in table.single_dash):
                return arg
            letters = _short_option_letters(arg, table.short_values)
            if table.at_options and "@" in letters:
                return arg
            if any(refused in letters for refused in table.short):
                return arg
        elif position == 0 and any(letter in arg for letter in table.old_style):
            return arg
    return None


# Options with which a program opens file names read from a file, stdin or an
# archive (TASK-5907). Layer 5 checks the words of the command line; these
# names never appear as a word (a printf octal escape writes such a list
# without a "/" in the line). Under a sandbox_dir they are refused, a list file
# inside the sandbox included: the list is read when the command runs, after
# validation.
_FILES0_FROM = _OptionTable(long=(("--files0-from", 3),))
# "-f ARCHIVE" and "-b BLOCKS" take a value in GNU tar and bsdtar alike.
_TAR_SHORT_VALUES = "fb"
_TAR_NAME_LISTS = _OptionTable(
    long=(("--files-from", 3), ("--absolute-names", 3), ("--absolute-paths", 3)),
    exceptions=frozenset({"--file"}),
    short=("T", "P"),
    short_values=_TAR_SHORT_VALUES,
    old_style=("T", "P"),
    at_operand=True,
)
# "-a ALGORITHM" (cksum), "-l BITS" (b2sum, cksum).
_CHECKSUM_LISTS = _OptionTable(long=(("--check", 3),), short=("c",), short_values="al")
_SEVEN_ZIP_LISTS = _OptionTable(
    refused="reads file names from @listfiles and from paths glued to its switches ('-i!PATH')"
)
_NAME_LIST_OPTIONS: Dict[str, _OptionTable] = {
    "sort": _FILES0_FROM,
    "gsort": _FILES0_FROM,
    "wc": _FILES0_FROM,
    "du": _FILES0_FROM,
    "tar": _TAR_NAME_LISTS,
    "gtar": _TAR_NAME_LISTS,
    "bsdtar": _TAR_NAME_LISTS,
    "zip": _OptionTable(long=(("--names-stdin", 3),), at_operand=True, at_options=True),
    "file": _OptionTable(long=(("--files-from", 3),), short=("f",), short_values="eFmP"),
    **dict.fromkeys(
        ("md5sum", "sha1sum", "sha224sum", "sha256sum", "sha384sum", "sha512sum", "b2sum", "cksum", "shasum"),
        _CHECKSUM_LISTS,
    ),
    "find": _OptionTable(single_dash=("-files0-from",)),
    "rsync": _OptionTable(long=(("--files-from", 3),)),
    # "--pathspec-f" is the shortest prefix that is not also "--pathspec-file-nul",
    # "--stdin-" the shortest that is not the harmless "--stdin".
    "git": _OptionTable(long=(("--pathspec-from-file", len("--pathspec-f")), ("--stdin-paths", len("--stdin-")))),
    "cpio": _OptionTable(refused="reads file names from stdin"),
    "pax": _OptionTable(refused="reads file names from stdin"),
    "7z": _SEVEN_ZIP_LISTS,
    "7za": _SEVEN_ZIP_LISTS,
    "7zr": _SEVEN_ZIP_LISTS,
}


def _name_list_problem(name: str, args: List[str]) -> Optional[str]:
    """Tell whether a program is told to read file names from a file or stdin.

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    table = _NAME_LIST_OPTIONS.get(name)
    if table is None:
        return None
    if table.refused:
        return f"'{name}' {table.refused}, which the sandbox check cannot see"
    word = _refused_option(args, table)
    if word is None:
        return None
    return (
        f"'{name} {word}' makes '{name}' open file names read from a file, stdin or an archive, "
        "which the sandbox check cannot see"
    )


# A ".git" directory inside the sandbox holds the config and hooks git runs
# commands from (TASK-5908): Layer 5 refuses every word that names one.
_GIT_DIRECTORY_RISK = "writing there can make git run commands"


def _has_git_component(parts: Tuple[str, ...]) -> bool:
    """Tell whether a path's components include a ``.git`` directory (any case)."""
    return any(part.casefold() == ".git" for part in parts)


def _parts_below(path: Path, root: Path) -> Tuple[str, ...]:
    """Return the components of ``path`` below ``root``, or all of them when it does not start there.

    The path is not normalized, so ``.git/..`` keeps its ``.git``.
    """
    parts, root_parts = path.parts, root.parts
    if parts[: len(root_parts)] == root_parts:
        return parts[len(root_parts) :]
    return parts


# Builtins that set or unset shell variables. Next to another command of the
# line they can rewrite PATH, HOME or IFS for it (``read PATH < f; ls``,
# ``let PATH=0``, ``unset PATH; ls``: with PATH unset, bash and dash look a
# command up in the working directory; ``for PATH in 0; do ls; done``: the
# parser reads "for"/"select" as command names). A useful loop expands its
# variable, which the sandbox check refuses anyway.
_VARIABLE_SETTERS = frozenset({"read", "mapfile", "readarray", "getopts", "let", "for", "select", "unset"})
# In a function these declare a local variable, unset until assigned ("local PATH").
_LOCAL_DECLARATIONS = frozenset({"local", "declare", "typeset"})
_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _variable_setter_problem(name: str, args: List[str], total: int, sets_variable: bool = False) -> Optional[str]:
    """Tell whether a command sets shell variables that another command of the line uses (``sandbox_dir`` only).

    Besides ``_VARIABLE_SETTERS``: ``printf -v``, ``wait -p``, a bare name in
    ``local``/``declare``/``typeset``, and what the word splitter marks
    (``_ShellWord.sets_variable``): an arithmetic command ``(( PATH = 1 ))``
    and a ``{NAME}>file`` redirection, which stores a descriptor number in NAME.

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.
        total: How many simple commands the line holds.
        sets_variable: A word of the command is marked ``sets_variable``.

    Returns:
        The reason string, or ``None``.
    """
    if total < 2:
        return None
    if name in _VARIABLE_SETTERS:
        what = f"'{name}'"
    elif name == "printf" and args and args[0].startswith("-v"):
        what = f"'printf {args[0]}'"
    elif name == "wait" and any(arg.startswith("-") and not arg.startswith("--") and "p" in arg for arg in args):
        what = "'wait -p'"
    elif name in _LOCAL_DECLARATIONS and any(_VARIABLE_NAME.fullmatch(arg) for arg in args):
        what = f"'{name}' with a bare name"
    elif sets_variable:
        what = "an arithmetic command '((…))' or a '{NAME}>' redirection"
    else:
        return None
    return f"{what} sets shell variables (PATH, HOME, ...) that the other commands of the line use"


# --- Variables that make a program run a command (TASK-5911) -------------------
# Refused at every level, with or without a sandbox_dir: the command a value
# carries gets past the allowlist and the denylist (env GIT_PAGER=x git log,
# TAR_OPTIONS=--to-command=x tar ..., LESSOPEN='|x %s' less f). A plain
# assignment is enough when the variable is already exported (distros export
# LESSOPEN): the shell hands the new value to every later command, and so do
# read, for and printf -v. A name list is never complete; under a sandbox_dir
# the env allowlist (env_assignment_allowed) still decides first.
_EXEC_VARIABLES = frozenset(
    # Pagers, editors, browsers and password prompts.
    "PAGER MANPAGER MANOPT SYSTEMD_PAGER BROWSER EDITOR VISUAL SUDO_EDITOR FCEDIT SSH_ASKPASS SUDO_ASKPASS".split()
    # Option variables of archivers and downloaders; remote shells.
    + "TAR_OPTIONS ZIPOPT ZIP UNZIP UNZIPOPT GZIP WGETRC SYSTEM_WGETRC RSYNC_RSH RSYNC_CONNECT_PROG CVS_RSH".split()
    # Shell start-up and tracing.
    + "BASH_ENV ENV PROMPT_COMMAND PS4 SHELLOPTS BASHOPTS SHELL EXINIT VIMINIT".split()
    # Code that the C library or an interpreter loads.
    + "GCONV_PATH PERL5OPT PERL5LIB PERLLIB PERL5DB RUBYOPT RUBYLIB NODE_OPTIONS NODE_PATH".split()
    + "PYTHONPATH PYTHONHOME PYTHONSTARTUP PYTHONUSERBASE PYTHONWARNINGS PYTHONBREAKPOINT".split()
    # Option, pager and program variables of rg, ack and man/groff (TASK-5933).
    + "RIPGREP_CONFIG_PATH ACK_OPTIONS ACKRC ACK_PAGER ACK_PAGER_COLOR".split()
    + "MANROFFOPT GROFF_BIN_PATH GROFF_COMMAND_PREFIX".split()
)
_EXEC_VARIABLE_PREFIXES = ("GIT_", "LD_", "DYLD_", "LESS", "BASH_FUNC_")
# git reads these as an identity, a date or a yes/no flag, never as a program or a path.
_GIT_SAFE_VARIABLES = frozenset(
    {
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_AUTHOR_DATE",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
        "GIT_COMMITTER_DATE",
        "GIT_TERMINAL_PROMPT",
    }
)
# Builtins whose operands name the variables they set (besides for, select, printf -v).
_EXEC_SETTER_BUILTINS = frozenset({"read", "mapfile", "readarray", "getopts", "let"})
# NAME, NAME=value, NAME+=value and NAME[i]=value (bash).
_VARIABLE_TARGET = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[[^\]]*\])?(?:\+?=|$)")
# A command name that bash reads as NAME+=value or NAME[i]=value.
_BASH_ASSIGNMENT = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[[^\]]*\])?\+?=")


def _is_exec_variable(name: str) -> bool:
    """Tell whether a variable can make a program run a command (``_EXEC_VARIABLES``, ``_EXEC_VARIABLE_PREFIXES``).

    Args:
        name: The variable name.

    Returns:
        ``True`` unless the name is neither listed nor prefixed, or is a git identity name.
    """
    if name in _GIT_SAFE_VARIABLES:
        return False
    return name in _EXEC_VARIABLES or name.startswith(_EXEC_VARIABLE_PREFIXES)


def _exec_assignment_problem(text: str) -> Optional[str]:
    """Tell why an assignment (a leading ``NAME=value`` or an ``env`` operand) may not stand, at every level.

    The name is what precedes ``=``, without bash's ``+`` or ``[i]``: an ``env``
    operand may name a variable no shell assignment can (``BASH_FUNC_ls%%``).

    Args:
        text: The assignment, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    name = text.partition("=")[0].partition("[")[0].rstrip("+")
    if not _is_exec_variable(name):
        return None
    return f"assignment to '{name}' can make a program run a command the sanitizer does not check"


def _variable_targets(name: str, args: List[str]) -> List[str]:
    """Return the variables a declaration command or a variable-setting builtin may set.

    Fail-closed: an operand that only looks like a name counts too (the prompt
    of ``read -p PAGER x``).

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.

    Returns:
        The variable names, possibly empty.
    """
    targets: List[str] = []
    if name in _DECLARATION_COMMANDS:
        for arg in args:
            if arg.startswith(("-", "+")):
                continue
            match = _VARIABLE_TARGET.match(arg)
            if match:
                targets.append(match.group(1))
            value = arg.partition("=")[2]
            if _VARIABLE_NAME.fullmatch(value):
                targets.append(value)  # the target of declare -n REF=NAME
    elif name in ("for", "select"):
        targets.extend(args[:1])
    elif name == "printf":
        for index, arg in enumerate(args):
            if arg == "-v":
                targets.extend(args[index + 1 : index + 2])
            elif arg.startswith("-v"):
                targets.append(arg[2:])
            elif arg == "--" or not arg.startswith("-"):
                break
    elif name in _EXEC_SETTER_BUILTINS:
        for arg in args:
            if arg.startswith("-"):
                if name == "read" and "a" in arg[1:]:
                    targets.append(arg[arg.index("a", 1) + 1 :])  # read -aNAME
                continue
            match = _VARIABLE_TARGET.match(arg)
            if match:
                targets.append(match.group(1))
    return targets


def _exec_variable_problem(name: str, args: List[str]) -> Optional[str]:
    """Tell whether a declaration command or a builtin sets a variable in ``_is_exec_variable``, at every level.

    Covers ``export``/``readonly``/``declare``/``typeset``/``local``, ``read``,
    ``mapfile``/``readarray``, ``getopts``, ``let``, ``for``, ``select`` and
    ``printf -v``.

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    for target in _variable_targets(name, args):
        if _is_exec_variable(target):
            return f"'{name}' sets '{target}', which can make a program run a command the sanitizer does not check"
    return None


# --- Options that run commands (TASK-5908) -------------------------------------
# Refused at every level: the command string such an option carries never
# reaches the command checks. Routes through files these checks cannot see (a
# .git/config or hook written by another program) are issue:a06075fae131.
_TAR_EXEC_OPTIONS = _OptionTable(
    long=(
        ("--to-command", 3),
        ("--use-compress-program", 3),
        ("--checkpoint-action", 3),
        ("--info-script", 3),
        ("--new-volume-script", 3),
        ("--rsh-command", 3),
        ("--rmt-command", 3),
    ),
    exceptions=frozenset({"--checkpoint"}),
    short=("I", "F"),
    short_values=_TAR_SHORT_VALUES,
    old_style=("I", "F"),
)
_SORT_EXEC_OPTIONS = _OptionTable(long=(("--compress-program", 3),))
# Options with which rg, fd, man, ag and ack run a command (TASK-5933). Each
# long option counts down to its shortest unique abbreviation; rg's "--pre" is
# exact (rg also has --pre-glob), and so is fd's "--exec" (fd also has
# --exec-batch). fd -t, -e, ... take the rest of the word as a value (fd -tx).
_RG_EXEC_OPTIONS = _OptionTable(long=(("--pre", len("--pre")), ("--hostname-bin", len("--host"))))
_FD_EXEC_OPTIONS = _OptionTable(
    long=(("--exec", len("--exec")), ("--exec-batch", len("--exec-b"))), short=("x", "X"), short_values="dteEcjSo"
)
# man -P names the pager, -H a browser (glued, optional), -C a man-db config,
# which names the programs man runs.
_MAN_EXEC_OPTIONS = _OptionTable(
    long=(("--pager", len("--pag")), ("--html", len("--ht")), ("--config-file", len("--conf"))),
    short=("P", "H", "C"),
    short_values="CMPrELmSsepRTHX",
)
_PAGER_EXEC_OPTIONS = _OptionTable(long=(("--pager", len("--pag")),))
_EDITOR_REFUSED = _OptionTable(refused="reads editor commands, '!cmd' included, from its arguments and its input")
_EXEC_OPTIONS: Dict[str, _OptionTable] = {
    "tar": _TAR_EXEC_OPTIONS,
    "gtar": _TAR_EXEC_OPTIONS,
    "bsdtar": _TAR_EXEC_OPTIONS,
    "zip": _OptionTable(long=(("--unzip-command", 3),), short=("TT",)),
    "sort": _SORT_EXEC_OPTIONS,
    "gsort": _SORT_EXEC_OPTIONS,
    "rg": _RG_EXEC_OPTIONS,
    "fd": _FD_EXEC_OPTIONS,
    "fdfind": _FD_EXEC_OPTIONS,
    "man": _MAN_EXEC_OPTIONS,
    "ag": _PAGER_EXEC_OPTIONS,
    "ack": _PAGER_EXEC_OPTIONS,
    "ack-grep": _PAGER_EXEC_OPTIONS,
    "ed": _EDITOR_REFUSED,
    **dict.fromkeys(_VI_FAMILY, _EDITOR_REFUSED),
}

# git global options whose value is the next word (or glued after "=").
_GIT_GLOBAL_VALUE_OPTIONS = _GIT_VALUE_OPTIONS | {"-C"}
# The only keys "git -c" may set: none of them names a program or a path git runs.
_GIT_SAFE_CONFIG_KEYS = frozenset(
    {"user.name", "user.email", "core.quotepath", "init.defaultbranch", "commit.gpgsign", "tag.gpgsign"}
)
_GIT_SAFE_CONFIG_PREFIXES = ("color.", "advice.")
_GIT_REFUSED_SUBCOMMANDS = frozenset(
    {"filter-branch", "difftool", "mergetool", "send-email", "instaweb", "web--browse"}
)
# Subcommands whose first operand runs the rest of the line as a command.
_GIT_EXEC_OPERANDS = {"bisect": "run", "submodule": "foreach"}
# "--upl" and "--rece" are the shortest prefixes that are not also
# "--update-*" or "--recurse-submodules"; "--ex" is not also "--exclude".
_GIT_ANY_EXEC_OPTIONS = _OptionTable(
    long=(("--upload-pack", len("--upl")), ("--receive-pack", len("--rece")), ("--exec", len("--ex")))
)
# short_values: the letters whose value is the rest of the word ("git grep -eTODO").
_GIT_EXEC_OPTIONS: Dict[str, _OptionTable] = {
    "rebase": _OptionTable(short=("x",), short_values="Xs"),
    "grep": _OptionTable(long=(("--open-files-in-pager", 3),), short=("O",), short_values="ef"),
    "clone": _OptionTable(long=(("--template", 3), ("--config", 3)), short=("u", "c"), short_values="bo"),
    "init": _OptionTable(long=(("--template", 3),)),
}
# git config, read with git's own option rules: a long option is matched
# exactly (an abbreviation is refused), a short one may be clustered ("-zl")
# or carry its value glued ("-fFILE").
_GIT_CONFIG_VALUE_OPTIONS = frozenset({"--file", "--blob", "--type", "--default", "--comment", "--url", "--value"})
_GIT_CONFIG_SHORT_VALUES = "ft"
_GIT_CONFIG_READ_OPTIONS = frozenset(
    {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool", "--list"}
)
# Flags that neither write nor take a value; each also has a "--no-" form.
_GIT_CONFIG_FLAGS = frozenset(
    {
        "--global",
        "--system",
        "--local",
        "--worktree",
        "--fixed-value",
        "--bool",
        "--int",
        "--bool-or-int",
        "--bool-or-str",
        "--path",
        "--expiry-date",
        "--null",
        "--name-only",
        "--includes",
        "--show-origin",
        "--show-scope",
        "--show-names",
        "--all",
        "--regexp",
    }
)
# Subcommands (git 2.46 and later) that only read; anything else may write.
_GIT_CONFIG_READ_SUBCOMMANDS = frozenset({"get", "list"})
_GIT_CONFIG_WRITE_SUBCOMMANDS = frozenset({"set", "unset", "rename-section", "remove-section", "edit"})
# Under a sandbox_dir: options that make git use a repository whose config and
# hooks need not lie in a ".git" directory, which Layer 5 refuses.
_GIT_REPOSITORY_OPTIONS: Dict[str, _OptionTable] = {
    "init": _OptionTable(long=(("--bare", 3), ("--separate-git-dir", 3))),
    "clone": _OptionTable(long=(("--bare", 3), ("--mirror", 3), ("--separate-git-dir", 3))),
}


def _split_git_arguments(args: List[str]) -> Tuple[List[str], Optional[str], List[str]]:
    """Split git's arguments into its global options, the subcommand and the subcommand's arguments.

    Args:
        args: git's arguments, after quote removal.

    Returns:
        Tuple of (global option words, subcommand or ``None``, subcommand arguments).
    """
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--":
            index += 1
            break
        if not arg.startswith("-"):
            break
        index += 2 if arg in _GIT_GLOBAL_VALUE_OPTIONS else 1
    if index >= len(args):
        return list(args), None, []
    return list(args[:index]), args[index], list(args[index + 1 :])


def _git_config_key_allowed(setting: str) -> bool:
    """Tell whether ``git -c KEY[=VALUE]`` sets a key that cannot make git run anything."""
    key = setting.partition("=")[0].lower()
    return key in _GIT_SAFE_CONFIG_KEYS or key.startswith(_GIT_SAFE_CONFIG_PREFIXES)


def _git_config_problem(args: List[str]) -> Optional[str]:
    """Tell whether ``git config`` may write the configuration.

    The arguments are read the way git reads them: the value of ``-f``/``--file``,
    ``--blob``, ``-t``/``--type``, ``--default``, ``--comment``, ``--url`` and
    ``--value`` is the glued rest or the next word, whatever it looks like
    (``--file --get`` names a file). Allowed: a ``get``/``list`` subcommand as
    the first argument, a read option (``--get``, ``--get-all``,
    ``--get-regexp``, ``--get-urlmatch``, ``--get-color(bool)``,
    ``--list``/``-l``), or at most one operand (``git config user.name`` reads
    it). Every other option, an abbreviation included, is refused.

    Args:
        args: The arguments after ``config``.

    Returns:
        The reason string, or ``None``.
    """

    def refusal(word: str) -> str:
        return (
            f"'git config {word}' may write configuration that makes git run commands; "
            "only its read forms (--get, --list, get, list, one key) are allowed"
        )

    if args and args[0] in _GIT_CONFIG_WRITE_SUBCOMMANDS:
        return refusal(args[0])
    read = bool(args) and args[0] in _GIT_CONFIG_READ_SUBCOMMANDS
    index = 1 if read else 0
    operands: List[str] = []
    options_done = False
    while index < len(args):
        arg = args[index]
        index += 1
        if options_done or arg == "-" or not arg.startswith("-"):
            operands.append(arg)
            continue
        if arg == "--":
            options_done = True
            continue
        if arg.startswith("--"):
            option, glued, _ = arg.partition("=")
            if option in _GIT_CONFIG_VALUE_OPTIONS:
                index += 0 if glued else 1
                continue
            negated = "--" + option[len("--no-") :] if option.startswith("--no-") else ""
            if not glued and option in _GIT_CONFIG_READ_OPTIONS:
                read = True
            elif glued or not (
                option in _GIT_CONFIG_FLAGS or negated in _GIT_CONFIG_FLAGS or negated in _GIT_CONFIG_VALUE_OPTIONS
            ):
                return refusal(arg)
            continue
        letters = _short_option_letters(arg, _GIT_CONFIG_SHORT_VALUES)
        for letter in letters:
            if letter == "l":
                read = True
            elif letter not in "z" + _GIT_CONFIG_SHORT_VALUES:
                return refusal(arg)
        if letters[-1] in _GIT_CONFIG_SHORT_VALUES and len(letters) == len(arg) - 1:
            index += 1  # the value is the next word
    if read or len(operands) <= 1:
        return None
    return refusal(" ".join(args[:3]))


def _git_exec_problem(args: List[str]) -> Optional[str]:
    """Tell whether a git command line carries a command for git to run.

    Args:
        args: git's arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    options, subcommand, rest = _split_git_arguments(args)
    index = 0
    while index < len(options):
        arg = options[index]
        if arg == "-c" or (arg.startswith("-c") and not arg.startswith("--")):
            setting = arg[2:] or (options[index + 1] if index + 1 < len(options) else "")
            if not _git_config_key_allowed(setting):
                key = setting.partition("=")[0]
                return (
                    f"'git -c {key}' can make git run commands; -c may only set "
                    f"{', '.join(sorted(_GIT_SAFE_CONFIG_KEYS))}, color.* and advice.*"
                )
        elif arg.partition("=")[0] == "--config-env":
            return "'git --config-env' sets configuration that can make git run commands"
        elif arg.startswith("--exec-path="):
            return f"'git {arg}' makes git run its commands from another directory"
        index += 2 if arg in _GIT_GLOBAL_VALUE_OPTIONS else 1
    if subcommand is None:
        return None
    if subcommand in _GIT_REFUSED_SUBCOMMANDS:
        return f"'git {subcommand}' runs a command the sanitizer does not check (a tool, filter or browser)"
    if subcommand == "config":
        return _git_config_problem(rest)
    operand = _GIT_EXEC_OPERANDS.get(subcommand)
    if operand is not None:
        operands = [arg for arg in rest if not arg.startswith("-")]
        if operands and operands[0] == operand:
            return f"'git {subcommand} {operand}' runs a command the sanitizer does not check"
    for table in (_GIT_ANY_EXEC_OPTIONS, _GIT_EXEC_OPTIONS.get(subcommand)):
        word = _refused_option(rest, table) if table is not None else None
        if word is not None:
            return f"'git {subcommand} {word}' runs a command the sanitizer does not check"
    return None


# --- wget options that run a program (TASK-5910) --------------------------------
# wget (1.19+) runs the --use-askpass program to read a password; -e/--execute
# runs a wgetrc command (use_askpass=CMD is one) and --config reads wgetrc
# commands from a file. Each long option counts down to its shortest unique
# getopt abbreviation: "--use" is also "--user", "--con" also
# "--connect-timeout" and "--content-*", "--ex" also "--exclude-*".
_WGET_EXEC_LONG_OPTIONS = (("--use-askpass", len("--use-")), ("--config", len("--conf")))
_WGET_EXECUTE = ("--execute", len("--exe"))
# wgetrc command names ignore case, "-" and "_" (use_askpass, useAskPass).
_WGET_EXEC_COMMANDS = frozenset({"useaskpass"})


def _wgetrc_command_runs_program(command: str) -> bool:
    """Tell whether a wgetrc command (``NAME = VALUE``) names a program wget runs."""
    name = command.partition("=")[0]
    return "".join(ch for ch in name.lower() if ch not in "-_ \t") in _WGET_EXEC_COMMANDS


def _wget_exec_problem(args: List[str]) -> Optional[str]:
    """Tell whether ``wget`` is told to run a program or to read wgetrc commands.

    Refuses ``--use-askpass`` and ``--config`` (and their abbreviations), and an
    ``-e``/``--execute`` wgetrc command that names a program, glued or as the
    next word, also inside a short-option cluster (``-qe CMD``). The scan does
    not stop at ``--``: an option's value may be ``--`` (``-O -- -e CMD``), and a
    word after a real ``--`` that looks like these options is refused,
    fail-closed.

    Args:
        args: wget's arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    for index, arg in enumerate(args):
        following = args[index + 1] if index + 1 < len(args) else ""
        command: Optional[str] = None
        if arg.startswith("--"):
            option, glued, value = arg.partition("=")
            for refused, shortest in _WGET_EXEC_LONG_OPTIONS:
                if len(option) >= shortest and refused.startswith(option):
                    return f"'wget {option}' runs a program or reads wgetrc commands the sanitizer does not check"
            execute, shortest = _WGET_EXECUTE
            if len(option) >= shortest and execute.startswith(option):
                command = value if glued else following
        elif arg.startswith("-") and "e" in arg[1:]:
            command = arg[arg.index("e", 1) + 1 :] or following
        if command is not None and _wgetrc_command_runs_program(command):
            return f"'wget -e {command}' runs a program the sanitizer does not check"
    return None


def _exec_option_problem(name: str, args: List[str]) -> Optional[str]:
    """Tell whether an option makes a program run a command, or the program is refused outright.

    ``git``, ``wget`` and the ``_EXEC_OPTIONS`` programs (``tar``, ``zip``,
    ``sort``, ``rg``, ``fd``, ``man``, ``ag``, ``ack``) are read option by
    option; the vi family and ``ed`` are refused whatever their arguments.

    Args:
        name: The program's name.
        args: Its arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    if name == "git":
        return _git_exec_problem(args)
    if name == "wget":
        return _wget_exec_problem(args)
    table = _EXEC_OPTIONS.get(name)
    if table is None:
        return None
    if table.refused:
        return f"'{name}' {table.refused}"
    word = _refused_option(args, table)
    if word is None:
        return None
    return f"'{name} {word}' runs a command the sanitizer does not check"


def _git_repository_problem(args: List[str]) -> Optional[str]:
    """Tell whether git is pointed at a repository outside a ``.git`` directory (``sandbox_dir`` only).

    Layer 5 refuses words in a ``.git`` directory of the sandbox, where a
    config or hook would make git run commands. ``--git-dir``, a global
    ``--bare`` and bare or separate repositories (``init --bare``,
    ``--separate-git-dir``, ``clone --bare``/``--mirror``) put that config
    elsewhere.

    Args:
        args: git's arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    options, subcommand, rest = _split_git_arguments(args)
    for arg in options:
        if arg.partition("=")[0] in ("--git-dir", "--bare"):
            return f"'git {arg}' uses a repository whose configuration the sandbox check cannot see"
    table = _GIT_REPOSITORY_OPTIONS.get(subcommand or "")
    word = _refused_option(rest, table) if table is not None else None
    if word is None:
        return None
    return f"'git {subcommand} {word}' creates a repository whose configuration the sandbox check cannot see"


# --- git under a sandbox_dir (TASK-5912) --------------------------------------
# A program that never names ".git" can still write there (cp -r, tar or unzip
# members, a symlink), and the next git command runs what that config says.
# Under a sandbox_dir, git runs with sandbox_git_environment(), whose
# command-line configuration outranks every config file, and only with one of
# the subcommands below: git's built-in commands, which an alias cannot shadow,
# less those that run a program a config, a remote or their arguments name
# (help viewers, submodule update commands, maintenance schedulers, hooks,
# merge programs, difftools, archive filters, trailer commands, transport and
# credential plumbing, daemons).
_GIT_SANDBOX_SUBCOMMANDS = frozenset(
    {
        "add",
        "am",
        "annotate",
        "apply",
        "bisect",
        "blame",
        "branch",
        "bugreport",
        "bundle",
        "cat-file",
        "check-attr",
        "check-ignore",
        "check-mailmap",
        "check-ref-format",
        "checkout",
        "checkout-index",
        "cherry",
        "cherry-pick",
        "clean",
        "clone",
        "column",
        "commit",
        "commit-graph",
        "commit-tree",
        "config",
        "count-objects",
        "describe",
        "diagnose",
        "diff",
        "diff-files",
        "diff-index",
        "diff-tree",
        "fast-export",
        "fast-import",
        "fetch",
        "fmt-merge-msg",
        "for-each-ref",
        "format-patch",
        "fsck",
        "fsck-objects",
        "gc",
        "get-tar-commit-id",
        "grep",
        "hash-object",
        "index-pack",
        "init",
        "init-db",
        "log",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "mailinfo",
        "mailsplit",
        "merge",
        "merge-base",
        "merge-file",
        "merge-ours",
        "merge-recursive",
        "merge-recursive-ours",
        "merge-recursive-theirs",
        "merge-subtree",
        "merge-tree",
        "mktag",
        "mktree",
        "multi-pack-index",
        "mv",
        "name-rev",
        "notes",
        "pack-objects",
        "pack-redundant",
        "pack-refs",
        "patch-id",
        "pickaxe",
        "prune",
        "prune-packed",
        "pull",
        "push",
        "range-diff",
        "read-tree",
        "rebase",
        "reflog",
        "remote",
        "repack",
        "replace",
        "rerere",
        "reset",
        "restore",
        "rev-list",
        "rev-parse",
        "revert",
        "rm",
        "shortlog",
        "show",
        "show-branch",
        "show-index",
        "show-ref",
        "sparse-checkout",
        "stage",
        "stash",
        "status",
        "stripspace",
        "switch",
        "symbolic-ref",
        "tag",
        "unpack-file",
        "unpack-objects",
        "update-index",
        "update-ref",
        "update-server-info",
        "var",
        "verify-commit",
        "verify-pack",
        "verify-tag",
        "version",
        "whatchanged",
        "worktree",
        "write-tree",
    }
)
# Under a sandbox_dir: options that run a program a repository config names.
# --ext-diff runs diff.external or a .gitattributes diff.<driver>.command for
# any diff-producing subcommand; "--ext" is its shortest prefix.
_GIT_SANDBOX_ANY_OPTIONS = _OptionTable(long=(("--ext-diff", len("--ext")),))
_GIT_SANDBOX_OPTIONS: Dict[str, _OptionTable] = {
    # trailer.<token>.cmd runs for a --trailer naming its token; "--tr" is the
    # shortest prefix that is not also "--template".
    "commit": _OptionTable(long=(("--trailer", len("--tr")),)),
}
# Set through GIT_CONFIG_COUNT under a sandbox_dir: command-line configuration,
# read after every config file, so a repository's own config cannot change
# these. An empty credential.helper resets the list of helpers read before it.
_SANDBOX_GIT_CONFIG: Tuple[Tuple[str, str], ...] = (
    ("core.hooksPath", "/dev/null"),
    ("core.fsmonitor", "false"),
    ("core.pager", "cat"),
    ("core.editor", "true"),
    ("sequence.editor", "true"),
    ("core.sshCommand", "ssh"),
    ("core.alternateRefsCommand", "true"),
    ("safe.bareRepository", "explicit"),
    ("credential.helper", ""),
    ("log.showSignature", "false"),
    ("commit.gpgSign", "false"),
    ("tag.gpgSign", "false"),
    ("gpg.program", "gpg"),
    ("gpg.ssh.program", "ssh-keygen"),
    ("gpg.x509.program", "gpgsm"),
    ("protocol.ext.allow", "never"),
    # A repository's remote.<name>.uploadpack runs on a local-path fetch.
    ("protocol.file.allow", "never"),
    # core.gitProxy runs a command for git:// URLs.
    ("protocol.git.allow", "never"),
)
# An empty GIT_ASKPASS stops git from falling back to core.askPass and SSH_ASKPASS.
_SANDBOX_GIT_VARIABLES: Dict[str, str] = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_PAGER": "cat",
    "GIT_EDITOR": "true",
    "GIT_SEQUENCE_EDITOR": "true",
    "GIT_ASKPASS": "",
    "GIT_TERMINAL_PROMPT": "0",
    "GIT_SSH_COMMAND": "ssh",
}


def sandbox_git_environment() -> Dict[str, str]:
    """Return the environment variables git must run with under a ``sandbox_dir``.

    Commands under a ``sandbox_dir`` may write a repository's ``.git``
    directory without naming it, so its config is untrusted. These variables
    keep git from running the programs a config file names: hooks,
    ``core.fsmonitor``, pagers, editors, credential helpers, signing programs,
    ``core.alternateRefsCommand`` and the ``ext``, ``file`` and ``git``
    transports. An executor that runs commands under a ``sandbox_dir`` must
    add them to every command's environment, after the variables a caller
    supplied. They do not cover ``diff.external`` (an empty value makes every
    ``git diff`` fail), ``filter``/``diff``/``merge`` drivers selected by
    ``.gitattributes`` or ``core.worktree``: the executor reads the repository
    right before git runs instead (``git_config_problem``).

    Returns:
        A new dict of variable names and values.
    """
    env = dict(_SANDBOX_GIT_VARIABLES)
    for index, (key, value) in enumerate(_SANDBOX_GIT_CONFIG):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    env["GIT_CONFIG_COUNT"] = str(len(_SANDBOX_GIT_CONFIG))
    return env


# less's secure mode: no shell commands ("!"), pipes ("|"), editor ("v"), log
# files or LESSOPEN. An executor can feed a command's input to its terminal, and
# less reads its commands from there (TASK-5936).
_SECURE_PAGER_VARIABLES: Dict[str, str] = {"LESSSECURE": "1"}


def secure_pager_environment() -> Dict[str, str]:
    """Return the environment variables every command must run with when a sanitizer checks it.

    ``less`` reads commands from its terminal, ``!cmd`` and ``|cmd``
    included, and an executor that writes a command's input to a PTY lets
    that input reach it. In secure mode (``LESSSECURE=1``) ``less`` runs no
    command, pipe or editor and opens no log file. An executor must add these
    variables after the ones a caller supplied, at every security level; the
    sanitizer refuses ``env -u`` of them, and refuses assigning them.

    Returns:
        A new dict of variable names and values.
    """
    return dict(_SECURE_PAGER_VARIABLES)


# Repository config keys that name a program git runs and that no variable or
# "git -c" setting can neutralize (TASK-5934): section -> variables, for keys
# with a subsection ("filter.<driver>.clean").
_GIT_DRIVER_VARIABLES: Dict[str, FrozenSet[str]] = {
    "diff": frozenset({"command", "textconv"}),
    "filter": frozenset({"clean", "smudge", "process"}),
    "merge": frozenset({"driver"}),
}


def git_config_problem(listing: bytes) -> Optional[str]:
    """Tell whether a repository config names a program git would run, from ``git config --list``.

    ``listing`` is the output of ``git config --list --show-scope --includes -z``
    (``scope NUL key LF value NUL`` per entry; ``key NUL`` for a key without a
    value). Entries of the ``command`` scope (an executor's own
    ``GIT_CONFIG_KEY_<n>`` settings) are ignored. Refused, with a non-empty
    value: ``diff.external``, ``diff.<driver>.command``/``textconv``,
    ``filter.<driver>.clean``/``smudge``/``process``, ``merge.<driver>.driver``,
    and a ``submodule.<name>.update`` starting with ``!``.

    Args:
        listing: The raw output.

    Returns:
        The reason string, or ``None``. A listing that cannot be read is refused.
    """
    fields = listing.split(b"\0")
    if fields[-1] != b"" or len(fields) % 2 != 1:
        return "cannot read the repository's git config listing"
    for scope, entry in zip(fields[0:-1:2], fields[1:-1:2], strict=True):
        if not scope or not entry:
            return "cannot read the repository's git config listing"
        if scope == b"command":
            continue
        key_bytes, _, value_bytes = entry.partition(b"\n")
        key = key_bytes.decode("utf-8", "surrogateescape")
        value = value_bytes.decode("utf-8", "surrogateescape")
        if not value:
            continue
        section, _, rest = key.partition(".")
        subsection, _, variable = rest.rpartition(".")
        section, variable = section.lower(), variable.lower()
        named = (
            (section == "diff" and not subsection and variable == "external")
            or (bool(subsection) and variable in _GIT_DRIVER_VARIABLES.get(section, frozenset()))
            or (section == "submodule" and bool(subsection) and variable == "update" and value.startswith("!"))
        )
        if named:
            return (
                f"the repository's git config sets '{key}' ({scope.decode(errors='replace')} scope), "
                "a program git would run (not allowed under a sandbox_dir)"
            )
    return None


def _git_sandbox_subcommand_problem(args: List[str]) -> Optional[str]:
    """Tell whether git runs a subcommand a repository config can turn into a command (``sandbox_dir`` only).

    Allowed: ``git`` with no subcommand (``git --version``) and the
    subcommands in ``_GIT_SANDBOX_SUBCOMMANDS``. Refused: any other
    subcommand (an alias, an external ``git-*`` program), ``--help`` anywhere
    (the help viewer comes from config), ``--ext-diff`` and the options in
    ``_GIT_SANDBOX_OPTIONS``.

    Args:
        args: git's arguments, after quote removal.

    Returns:
        The reason string, or ``None``.
    """
    if "--help" in args:
        return "'git --help' runs the help viewer a git config names (not allowed under a sandbox_dir)"
    _, subcommand, rest = _split_git_arguments(args)
    if subcommand is None:
        return None
    if subcommand not in _GIT_SANDBOX_SUBCOMMANDS:
        return (
            f"'git {subcommand}' is not a git built-in command allowed under a sandbox_dir "
            "(an alias or a program a repository config can make git run)"
        )
    table = _GIT_SANDBOX_OPTIONS.get(subcommand)
    word = _refused_option(rest, _GIT_SANDBOX_ANY_OPTIONS)
    if word is None and table is not None:
        word = _refused_option(rest, table)
    if word is not None:
        return f"'git {subcommand} {word}' runs a command a repository config names (not allowed under a sandbox_dir)"
    return None


class _UnclearCommandLine(ValueError):
    """The command line cannot be split into simple commands with certainty."""


# --- sed and awk program text (TASK-5901) -------------------------------------
# A quoted sed script or awk program is one literal word to Layer 5, so the
# commands inside it that run programs or open files are refused here, under a
# sandbox_dir. Every reader fails closed: when it cannot tell where a command,
# a regular expression or a string ends, the program is refused.

_SED_NAMES = frozenset({"sed", "gsed"})
_AWK_NAMES = frozenset({"awk", "gawk", "mawk", "nawk", "original-awk", "goawk"})
# A numeric constant as awk programs write it: decimal with an optional
# fraction and exponent (its sign is the next token), or hexadecimal.
_AWK_NUMBER = re.compile(r"0[xX][0-9A-Fa-f]+|(?:\d+\.?\d*|\.\d+)(?:[eE]\d*)?")
# The only words with which sed or awk prints a text and exits, running nothing.
_SED_AWK_INFO_OPTIONS = frozenset({"--help", "--version"})
# Unquoted, these make the shell replace a script word with file names.
_SCRIPT_PATTERN_CHARS = frozenset("*?[")
# How a reader treats "[" inside a regular expression: not at all (the first
# delimiter ends it), as a POSIX bracket expression (backslash literal), or as
# a bracket expression in which a backslash still escapes the next character.
# sed and awk implementations differ, so every program is read all three ways.
_BRACKET_READINGS = ("", "posix", "escaped")

_SED_SHORT_FLAGS = frozenset("nrEsuzab")
_SED_LONG_FLAGS = frozenset(
    {
        "--quiet",
        "--silent",
        "--regexp-extended",
        "--separate",
        "--unbuffered",
        "--null-data",
        "--zero-terminated",
        "--posix",
        "--debug",
        "--sandbox",
        "--follow-symlinks",
        "--binary",
        "--in-place",
    }
)
_SED_SIMPLE_COMMANDS = frozenset("=dDgGhHnNpPxzF")
_SED_COUNT_COMMANDS = frozenset("lqQL")
_SED_TEXT_COMMANDS = frozenset("aic")
_SED_LABEL_COMMANDS = frozenset(":btTv")
_SED_FILE_COMMANDS = frozenset("rRwW")
_SED_S_FLAGS = frozenset("gpiImM0123456789")

_AWK_SHORT_FLAGS = frozenset("bcnNOPrsStM")
_AWK_SHORT_VALUE_OPTIONS = frozenset("Fv")
_AWK_LONG_VALUE_OPTIONS = frozenset({"--field-separator", "--assign"})
# gawk options that write a file (an optional value, glued): refused only under a sandbox_dir.
_AWK_SHORT_FILE_OPTIONS = frozenset("dop")
_AWK_LONG_FILE_OPTIONS = frozenset({"--dump-variables", "--pretty-print", "--profile"})
_AWK_LONG_FLAGS = frozenset(
    {
        "--posix",
        "--traditional",
        "--re-interval",
        "--sandbox",
        "--characters-as-bytes",
        "--non-decimal-data",
        "--bignum",
        "--optimize",
        "--no-optimize",
        "--lint-old",
        "--use-lc-numeric",
    }
)
# system() and getline run commands or open files; assigning ARGV makes awk
# read the files it names.
_AWK_DENIED_NAMES = frozenset({"system", "getline", "ARGV"})
# The denied names that only open files: refused only under a sandbox_dir.
_AWK_FILE_NAMES = frozenset({"ARGV"})
# After these words a "/" starts a regular expression, not a division.
_AWK_OPERAND_KEYWORDS = frozenset({"print", "printf", "return", "case", "do", "else", "in"})


def _has_active_pattern(word: "_ShellWord") -> bool:
    """Tell whether a word holds an unquoted ``*``, ``?`` or ``[`` the shell would glob."""
    return any(ch in _SCRIPT_PATTERN_CHARS for ch, active in zip(word.text, word.unquoted, strict=True) if active)


def _bracket_end(text: str, start: int, brackets: str) -> int:
    """Return the index after the bracket expression starting at ``text[start]``.

    Args:
        text: The program text.
        start: Index of the opening ``[``.
        brackets: ``"posix"`` (backslash literal) or ``"escaped"``.

    Returns:
        The index after the closing ``]``, or ``-1`` when it is not closed on the line.
    """
    index = start + 1
    if index < len(text) and text[index] == "^":
        index += 1
    if index < len(text) and text[index] == "]":
        index += 1
    while index < len(text):
        ch = text[index]
        if ch == "\n":
            return -1
        if ch == "\\" and brackets == "escaped":
            index += 2
            continue
        if ch == "[" and index + 1 < len(text) and text[index + 1] in ".:=":
            close = text.find(text[index + 1] + "]", index + 2)
            if close < 0:
                return -1
            index = close + 2
            continue
        if ch == "]":
            return index + 1
        index += 1
    return -1


def _delimited_end(text: str, start: int, delimiter: str, brackets: str) -> int:
    """Return the index after the unescaped ``delimiter`` that ends a regex or replacement.

    Args:
        text: The program text.
        start: Index just after the opening delimiter.
        delimiter: The closing character.
        brackets: A ``_BRACKET_READINGS`` value.

    Returns:
        The index after the delimiter, or ``-1`` when the line ends first.
    """
    index = start
    while index < len(text):
        ch = text[index]
        if ch == "\\":
            index += 2
            continue
        if ch == "\n":
            return -1
        if brackets and ch == "[" and delimiter != "[":
            index = _bracket_end(text, index, brackets)
            if index < 0:
                return -1
            continue
        if ch == delimiter:
            return index + 1
        index += 1
    return -1


def _skip_blanks(text: str, index: int) -> int:
    """Return the index of the first character at or after ``index`` that is not a space or tab."""
    while index < len(text) and text[index] in " \t":
        index += 1
    return index


def _sed_address_end(script: str, index: int, brackets: str) -> int:
    """Return the index after a sed address at ``index`` (``index`` itself when there is none).

    Args:
        script: The sed script.
        index: Where the address may start.
        brackets: A ``_BRACKET_READINGS`` value.

    Returns:
        The index after the address, or ``-1`` for an unterminated regex address.
    """
    if index >= len(script):
        return index
    ch = script[index]
    if ch.isdigit():
        while index < len(script) and script[index].isdigit():
            index += 1
        if index < len(script) and script[index] == "~":
            index += 1
            while index < len(script) and script[index].isdigit():
                index += 1
        return index
    if ch == "$":
        return index + 1
    if ch not in "/\\":
        return index
    if ch == "\\":
        if index + 1 >= len(script) or script[index + 1] in "\n\\":
            return -1
        delimiter, index = script[index + 1], index + 2
    else:
        delimiter, index = "/", index + 1
    index = _delimited_end(script, index, delimiter, brackets)
    while 0 <= index < len(script) and script[index] in "IM":
        index += 1
    return index


def _sed_text_end(script: str, index: int) -> int:
    """Return the index after the text of an ``a``, ``i`` or ``c`` command (to an unescaped newline)."""
    while index < len(script):
        if script[index] == "\\":
            index += 2
            continue
        if script[index] == "\n":
            return index + 1
        index += 1
    return len(script)


def _sed_script_problem(script: str, brackets: str, files: bool = True) -> Optional[str]:
    """Tell why a sed script may not run.

    The script is split into commands (addresses, ``!``, the command letter and
    its arguments). ``e`` and the ``e`` flag of ``s`` (they run a command), a
    command the reader does not know, and any unterminated command are refused
    at every level. ``r``, ``R``, ``w``, ``W`` and the ``w`` flag of ``s`` are
    refused with ``files``; without it their file name, which runs to the end of
    the line as in GNU sed, is skipped. Text of ``a``/``i``/``c`` runs to the end
    of the line, labels to ``;`` or the end of the line.

    Args:
        script: The sed script (``-e`` scripts joined by newlines, as sed does).
        brackets: How regex addresses and ``s`` patterns treat ``[``
            (a ``_BRACKET_READINGS`` value).
        files: Also refuse what reads or writes a file (under a ``sandbox_dir``).

    Returns:
        The reason string, or ``None``.
    """
    end = len(script)
    index = 0
    while True:
        while index < end and script[index] in " \t\n;":
            index += 1
        if index >= end:
            return None
        if script[index] == "#":
            newline = script.find("\n", index)
            index = end if newline < 0 else newline
            continue
        start = index
        index = _sed_address_end(script, index, brackets)
        if index < 0:
            return "sed script has an unterminated address"
        index = _skip_blanks(script, index)
        if index > start and index < end and script[index] == ",":
            index = _skip_blanks(script, index + 1)
            if index < end and script[index] in "+~":
                digits = index + 1
                while digits < end and script[digits].isdigit():
                    digits += 1
                if digits == index + 1:
                    return "sed script has a malformed address range"
                index = digits
            else:
                second = _sed_address_end(script, index, brackets)
                if second <= index:
                    return "sed script has a malformed address range"
                index = second
            index = _skip_blanks(script, index)
        while index < end and script[index] == "!":
            index = _skip_blanks(script, index + 1)
        if index >= end:
            return "sed script has an address without a command"
        command = script[index]
        index += 1
        if command in "{}":
            continue
        if command == "e":
            return "sed command 'e' runs a command"
        if command in _SED_FILE_COMMANDS:
            if files:
                return f"sed command '{command}' reads or writes a file the sandbox check cannot see"
            newline = script.find("\n", index)
            index = end if newline < 0 else newline + 1
            continue
        if command in _SED_TEXT_COMMANDS:
            index = _sed_text_end(script, index)
            continue
        if command in _SED_LABEL_COMMANDS:
            while index < end and script[index] not in ";\n":
                index += 1
            continue
        if command in _SED_COUNT_COMMANDS:
            index = _skip_blanks(script, index)
            while index < end and script[index].isdigit():
                index += 1
        elif command in "sy":
            if index >= end or script[index] in "\n\\":
                return f"sed command '{command}' has no delimiter"
            delimiter = script[index]
            index = _delimited_end(script, index + 1, delimiter, brackets if command == "s" else "")
            if index >= 0:
                index = _delimited_end(script, index, delimiter, "")
            if index < 0:
                return f"sed command '{command}' is unterminated"
            if command == "s":
                while index < end and script[index] in _SED_S_FLAGS:
                    index += 1
                if index < end and script[index] == "e":
                    return "sed flag 'e' of 's' runs a command"
                if index < end and script[index] == "w":
                    if files:
                        return "sed flag 'w' of 's' writes a file the sandbox check cannot see"
                    newline = script.find("\n", index)
                    index = end if newline < 0 else newline + 1
                    continue
        elif command not in _SED_SIMPLE_COMMANDS:
            return f"sed command '{command}' is not recognised"
        index = _skip_blanks(script, index)
        if index < end and script[index] not in ";\n}#":
            return f"sed command '{command}' is followed by unexpected text"


def _sed_scripts(
    args: List["_ShellWord"], files: bool = True
) -> Tuple[Optional[str], List[Tuple[str, "_ShellWord"]], Optional["_ShellWord"], bool]:
    """Read a ``sed`` invocation's options: its ``-e`` scripts and its first operand.

    Args:
        args: The words after ``sed``.
        files: Word the reasons for a ``sandbox_dir``.

    Returns:
        ``(problem, scripts, first_operand, operand_first)``: the reason an option
        is refused (then the rest is empty), each ``-e``/``--expression`` script
        with the word it came from, the first operand, and whether that operand
        came before the first ``-e``.
    """
    where = " under a sandbox_dir" if files else ""
    scripts: List[Tuple[str, "_ShellWord"]] = []
    first_operand: Optional["_ShellWord"] = None
    operand_first = False
    options_done = False
    index = 0
    while index < len(args):
        word = args[index]
        text = word.text
        if options_done or text == "-" or not text.startswith("-"):
            if first_operand is None:
                first_operand = word
                operand_first = not scripts
            index += 1
            continue
        if text == "--":
            options_done = True
            index += 1
            continue
        if text.startswith("--"):
            option, glued, value = text.partition("=")
            if option == "--expression":
                if glued:
                    scripts.append((value, word))
                elif index + 1 < len(args):
                    index += 1
                    scripts.append((args[index].text, args[index]))
                else:
                    return "sed --expression has no script", [], None, False
            elif option == "--file":
                return "sed --file reads a script the sanitizer cannot check", [], None, False
            elif option == "--line-length":
                index += 0 if glued else 1
            elif option not in _SED_LONG_FLAGS:
                return f"sed option '{option}' is not understood{where}", [], None, False
            index += 1
            continue
        for position in range(1, len(text)):
            letter = text[position]
            if letter == "e":
                rest = text[position + 1 :]
                if rest:
                    scripts.append((rest, word))
                elif index + 1 < len(args):
                    index += 1
                    scripts.append((args[index].text, args[index]))
                else:
                    return "sed -e has no script", [], None, False
                break
            if letter == "f":
                return "sed -f reads a script the sanitizer cannot check", [], None, False
            if letter in "iIl":
                return f"sed -{letter}: GNU and BSD sed disagree on which word is the script", [], None, False
            if letter not in _SED_SHORT_FLAGS:
                return f"sed option '-{letter}' is not understood{where}", [], None, False
        index += 1
    return None, scripts, first_operand, operand_first


def _sed_problem(args: List["_ShellWord"], files: bool = True) -> Optional[str]:
    """Tell why a ``sed`` invocation may not run.

    The script comes from every ``-e``/``--expression`` (joined by newlines,
    as sed does), else from the first operand. GNU sed reads options after an
    operand and BSD sed does not, so an operand before the first ``-e`` is also
    read as a script. ``-f``/``--file`` is refused (the script is in a file),
    and so are ``-i``, ``-I`` and ``-l``, which GNU and BSD sed read
    differently, so the script word is unknown. Unknown options are refused.
    These option checks apply at every level; ``files`` is passed on to
    ``_sed_script_problem``.

    Args:
        args: The words after ``sed``.
        files: Also refuse what reads or writes a file (under a ``sandbox_dir``).

    Returns:
        The reason string, or ``None``.
    """
    if len(args) == 1 and args[0].text in _SED_AWK_INFO_OPTIONS:
        return None  # "sed --help" alone prints and exits
    problem, scripts, first_operand, operand_first = _sed_scripts(args, files)
    if problem:
        return problem
    readings: List[Tuple[str, List["_ShellWord"]]] = []
    if scripts:
        readings.append(("\n".join(text for text, _ in scripts), [word for _, word in scripts]))
    if first_operand is not None and (not scripts or operand_first):
        readings.append((first_operand.text, [first_operand]))
    for script, words in readings:
        for word in words:
            if word.expands or _has_active_pattern(word):
                return f"sed script '{word.text}' holds an expansion or pattern the sanitizer cannot check"
        for brackets in _BRACKET_READINGS:
            problem = _sed_script_problem(script, brackets, files)
            if problem:
                return problem
    return None


def _awk_string_end(text: str, start: int) -> int:
    """Return the index after the awk string literal starting at ``text[start]``, or ``-1``."""
    index = start + 1
    while index < len(text):
        ch = text[index]
        if ch == "\\":
            index += 2
            continue
        if ch == '"':
            return index + 1
        if ch == "\n":
            return -1
        index += 1
    return -1


def _awk_program_problem(program: str, brackets: str = "", files: bool = True) -> Optional[str]:
    """Tell why an awk program may not run.

    Strings, comments and regex literals are skipped; a ``/`` starts a regex
    only where an operand is expected, and is read as a division elsewhere, so
    a wrong guess scans text instead of skipping it. Refused: ``>``/``>>`` at
    the top parenthesis level of a ``print``/``printf`` statement (which runs to
    ``;``, ``{`` or ``}``, since its arguments may continue on the next line),
    any ``|`` that is not ``||`` (pipes and ``|&``), ``@`` (``@include``,
    ``@load``, indirect calls), and the names ``system``, ``getline`` and
    ``ARGV``. Backslash-newline continuations are joined first.

    The checks for what runs a command (``system``, ``getline``, pipes, ``@``)
    apply at every level. The checks for what opens a file (``>``/``>>``,
    ``ARGV``) apply only with ``files``, i.e. under a ``sandbox_dir``.

    Args:
        program: The awk program text.
        brackets: How regex literals treat ``[`` (a ``_BRACKET_READINGS`` value).
        files: Also refuse what reads or writes a file the words do not name.

    Returns:
        The reason string, or ``None``.
    """
    text = re.sub(r"\\\r?\n", "", program)
    end = len(text)
    index = 0
    depth = 0
    print_depth: Optional[int] = None
    operand = True
    while index < end:
        ch = text[index]
        if ch in " \t\r":
            index += 1
            continue
        if ch == "#":
            newline = text.find("\n", index)
            index = end if newline < 0 else newline
            continue
        if ch == "\\":
            return "awk program has a backslash outside a string or regex"
        if ch == '"':
            index = _awk_string_end(text, index)
            if index < 0:
                return "awk program has an unterminated string"
            operand = False
            continue
        if ch == "/" and operand:
            index = _delimited_end(text, index + 1, "/", brackets)
            if index < 0:
                return "awk program has an unterminated regular expression"
            operand = False
            continue
        if ch.isalpha() or ch == "_":
            start = index
            while index < end and (text[index].isalnum() or text[index] == "_"):
                index += 1
            name = text[start:index]
            if name in _AWK_DENIED_NAMES and (files or name not in _AWK_FILE_NAMES):
                return f"awk program uses '{name}', which runs a command or opens a file the sandbox check cannot see"
            if name in ("print", "printf"):
                print_depth = depth
            operand = name in _AWK_OPERAND_KEYWORDS
            continue
        if ch.isdigit() or ch == ".":
            start = index
            index += 1
            while index < end and (text[index].isalnum() or text[index] in "._"):
                index += 1
            run = text[start:index]
            if run != "." and not _AWK_NUMBER.fullmatch(run):
                # mawk reads "1system" as 1 then system, gawk "0x1system" as
                # 0x1 then system: a name glued to a number is not read here.
                return f"awk program glues a name to a number ('{run}'), which awk implementations read differently"
            operand = False
            continue
        if ch == "@":
            return "awk program uses '@' (@include, @load or an indirect function call)"
        if ch == "|":
            if text.startswith("||", index):
                index += 2
                operand = True
                continue
            return "awk program pipes to or from a command ('|' or '|&')"
        if files and ch == ">" and print_depth is not None and depth == print_depth:
            return "awk program redirects print/printf output to a file ('>' or '>>')"
        if ch in "([":
            depth += 1
            operand = True
        elif ch in ")]":
            depth -= 1
            operand = False
        elif ch in ";{}":
            print_depth = None
            operand = True
        elif ch == "$" or text.startswith(("++", "--"), index):
            operand = False
            index += 1 if ch == "$" else 2
            continue
        else:
            operand = True
        index += 1
    return None


def _awk_program_word(args: List["_ShellWord"], files: bool = True) -> Tuple[Optional[str], Optional["_ShellWord"]]:
    """Read an ``awk`` invocation's options and return its program word.

    Args:
        args: The words after ``awk``.
        files: Accept the file-writing options only without a ``sandbox_dir``.

    Returns:
        ``(problem, program)``: the reason an option is refused (then no
        program), else the first operand, or ``None`` when there is none.
    """
    if files:
        where = " under a sandbox_dir (it may load a program or write a file)"
    else:
        where = " (it may load a program the sanitizer cannot check)"
    index = 0
    while index < len(args):
        text = args[index].text
        if text == "--":
            index += 1
            break
        if text == "-" or not text.startswith("-"):
            break
        if text.startswith("--"):
            option, glued, _ = text.partition("=")
            if option in _AWK_LONG_VALUE_OPTIONS:
                index += 1 if glued else 2
                continue
            if option in _AWK_LONG_FLAGS and not glued:
                index += 1
                continue
            if option in _AWK_LONG_FILE_OPTIONS and not files:
                index += 1  # the optional value is glued ("--profile=x")
                continue
            return f"awk option '{option}' is not allowed{where}", None
        if text[1] in _AWK_SHORT_VALUE_OPTIONS:
            index += 1 if len(text) > 2 else 2
            continue
        for letter in text[1:]:
            if letter in _AWK_SHORT_FILE_OPTIONS and not files:
                break  # the rest of the cluster is its optional value
            if letter not in _AWK_SHORT_FLAGS:
                return f"awk option '-{letter}' is not allowed{where}", None
        index += 1
    return None, (args[index] if index < len(args) else None)


def _awk_problem(args: List["_ShellWord"], files: bool = True) -> Optional[str]:
    """Tell why an ``awk`` invocation may not run.

    Only ``-F``, ``-v`` (and their long forms) and a few flags that neither
    load code nor write files are accepted: ``-f``, ``-e``, ``-E``, ``-i``,
    ``-l``, ``--file``, ``--exec``, ``--include``, ``--load``, ``--source`` and
    any unknown option are refused at every level, since the program they load
    is never read. The file-writing ``-d``/``-o``/``-p`` (and
    ``--dump-variables``, ``--pretty-print``, ``--profile``) are refused only
    with ``files``. The program is the first operand and is read with
    ``_awk_program_problem``.

    Args:
        args: The words after ``awk``.
        files: Also refuse what reads or writes a file the words do not name
            (under a ``sandbox_dir``).

    Returns:
        The reason string, or ``None``.
    """
    if len(args) == 1 and args[0].text in _SED_AWK_INFO_OPTIONS:
        return None  # "awk --version" alone prints and exits
    problem, word = _awk_program_word(args, files)
    if problem or word is None:
        return problem
    if word.expands or _has_active_pattern(word):
        return f"awk program '{word.text}' holds an expansion or pattern the sanitizer cannot check"
    for brackets in _BRACKET_READINGS:
        problem = _awk_program_problem(word.text, brackets, files)
        if problem:
            return problem
    return None


# --- Pattern words (TASK-5906) ----------------------------------------------
# A sed script, an awk program or a grep pattern is never opened as a file, so
# Layer 5 leaves it out (sed '/re/d' f). The sed/awk readers above have refused
# the program parts that open files or run commands.

_GREP_NAMES = frozenset({"grep", "egrep", "fgrep"})
_GREP_SHORT_FLAGS = frozenset("EFGPiyvwxcoqsbHhnTZzaIrRlLUV")
_GREP_SHORT_VALUE_OPTIONS = frozenset("efmABCdD")
_GREP_LONG_FLAGS = frozenset(
    {
        "--extended-regexp",
        "--fixed-strings",
        "--basic-regexp",
        "--perl-regexp",
        "--ignore-case",
        "--no-ignore-case",
        "--invert-match",
        "--word-regexp",
        "--line-regexp",
        "--count",
        "--only-matching",
        "--quiet",
        "--silent",
        "--no-messages",
        "--byte-offset",
        "--with-filename",
        "--no-filename",
        "--line-number",
        "--initial-tab",
        "--null",
        "--null-data",
        "--text",
        "--recursive",
        "--dereference-recursive",
        "--files-with-matches",
        "--files-without-match",
        "--binary",
        "--line-buffered",
        "--no-group-separator",
    }
)
_GREP_LONG_VALUE_OPTIONS = frozenset(
    {
        "--regexp",
        "--file",
        "--max-count",
        "--after-context",
        "--before-context",
        "--context",
        "--directories",
        "--devices",
        "--label",
        "--include",
        "--exclude",
        "--exclude-from",
        "--exclude-dir",
        "--binary-files",
        "--group-separator",
    }
)
# Their value is optional and only ever glued ("--color=never").
_GREP_LONG_OPTIONAL_OPTIONS = frozenset({"--color", "--colour"})


def _grep_pattern_words(args: List["_ShellWord"]) -> List["_ShellWord"]:
    """Return the words a ``grep`` invocation reads as patterns, never as files.

    The patterns are the ``-e``/``--regexp`` values (the whole word when the
    value is glued); without one, and without ``-f``/``--file``, the first
    operand. Nothing is returned when the reading is not certain: an unknown
    option or abbreviation, a value option at the end, or an option after the
    first operand (GNU grep permutes its arguments, a POSIX one does not).

    Args:
        args: The words after ``grep``.

    Returns:
        The pattern words, possibly empty.
    """
    patterns: List["_ShellWord"] = []
    files_option = False
    first_operand: Optional["_ShellWord"] = None
    options_done = False
    index = 0
    while index < len(args):
        word = args[index]
        text = word.text
        if options_done or text == "-" or not text.startswith("-"):
            if first_operand is None:
                first_operand = word
            index += 1
            continue
        if first_operand is not None:
            return []
        if text == "--":
            options_done = True
            index += 1
            continue
        if text.startswith("--"):
            option, glued, _ = text.partition("=")
            if option in _GREP_LONG_FLAGS and not glued:
                index += 1
                continue
            if option in _GREP_LONG_OPTIONAL_OPTIONS:
                index += 1
                continue
            if option not in _GREP_LONG_VALUE_OPTIONS:
                return []
            files_option = files_option or option == "--file"
            if glued:
                if option == "--regexp":
                    patterns.append(word)
                index += 1
                continue
            if index + 1 >= len(args):
                return []
            if option == "--regexp":
                patterns.append(args[index + 1])
            index += 2
            continue
        takes_next = False
        for position in range(1, len(text)):
            letter = text[position]
            if letter.isdigit() or letter in _GREP_SHORT_FLAGS:
                continue  # "-5" is a context length
            if letter not in _GREP_SHORT_VALUE_OPTIONS:
                return []
            files_option = files_option or letter == "f"
            if position + 1 < len(text):
                if letter == "e":
                    patterns.append(word)
            elif index + 1 < len(args):
                if letter == "e":
                    patterns.append(args[index + 1])
                takes_next = True
            else:
                return []
            break
        index += 2 if takes_next else 1
    if patterns:
        return patterns
    if files_option or first_operand is None:
        return []
    return [first_operand]


def _pattern_words(name: str, args: List["_ShellWord"]) -> List["_ShellWord"]:
    """Return the words of a ``sed``, ``awk`` or ``grep`` command that hold program text or patterns.

    A sed script or awk program counts only when its reader, as Layer 4b runs
    it under a ``sandbox_dir``, finds no problem. With a ``-e`` script, sed's
    first operand is a file to GNU sed (it permutes), so only the ``-e`` words
    count; without one, the first operand is the script to every sed.

    Args:
        name: The command name (basename).
        args: The words after it.

    Returns:
        The words Layer 5 may leave out, possibly empty.
    """
    if name in _SED_NAMES:
        problem, scripts, first_operand, _ = _sed_scripts(args)
        if problem or _sed_problem(args) is not None:
            return []
        if scripts:
            return [word for _, word in scripts]
        return [first_operand] if first_operand is not None else []
    if name in _AWK_NAMES:
        problem, program = _awk_program_word(args)
        if problem or program is None or _awk_problem(args) is not None:
            return []
        return [program]
    if name in _GREP_NAMES:
        return _grep_pattern_words(args)
    return []


# Options whose value is a name pattern, never a file the program opens or writes.
_GREP_NAME_PATTERN_OPTIONS = frozenset({"--exclude-dir", "--exclude", "--include"})
_FIND_NAME_PATTERN_TESTS = frozenset(
    {"-name", "-iname", "-path", "-ipath", "-wholename", "-iwholename", "-regex", "-iregex", "-lname", "-ilname"}
)
_TAR_NAME_PATTERN_OPTIONS = frozenset({"--exclude"})
_ZIP_PATTERN_LISTS = frozenset({"-x", "-i", "--exclude", "--include"})


def _option_value_words(args: List["_ShellWord"], options: FrozenSet[str]) -> List["_ShellWord"]:
    """Return the value word of each option in ``options``: the word itself when glued (``--x=v``), else the next one."""
    found: List["_ShellWord"] = []
    index = 0
    while index < len(args):
        option, glued, _ = args[index].text.partition("=")
        if option in options:
            if glued:
                found.append(args[index])
            elif index + 1 < len(args):
                index += 1
                found.append(args[index])
        index += 1
    return found


def _git_text_words(name: str, args: List["_ShellWord"]) -> List["_ShellWord"]:
    """Return the words of a command that are printed text or name patterns, for Layer 5's ``.git`` check.

    Such a word may name ``.git`` without the command opening or writing
    anything there: every argument of ``echo``/``printf``, a grep
    ``--exclude-dir``/``--exclude``/``--include`` value, a ``find`` name test
    (``-name .git``), a tar ``--exclude`` value, and the words of a zip
    ``-x``/``-i`` list. The containment check still applies to them.

    Args:
        name: The command name (basename).
        args: The words after it.

    Returns:
        The words that skip the ``.git`` check, possibly empty.
    """
    if name in ("echo", "printf"):
        return list(args)
    if name in _GREP_NAMES:
        return _option_value_words(args, _GREP_NAME_PATTERN_OPTIONS)
    if name == "find":
        return _option_value_words(args, _FIND_NAME_PATTERN_TESTS)
    if name in ("tar", "gtar", "bsdtar"):
        return _option_value_words(args, _TAR_NAME_PATTERN_OPTIONS)
    if name == "zip":
        found: List["_ShellWord"] = []
        in_list = False
        for word in args:
            if word.text.startswith("-"):
                in_list = word.text in _ZIP_PATTERN_LISTS
            elif in_list:
                found.append(word)
        return found
    return []


@dataclass(frozen=True)
class _ShellWord:
    """One shell word, after quote removal, as Layer 5 sees it.

    Attributes:
        text: The word with quotes and backslash escapes removed.
        unquoted: Per character of ``text``: ``True`` when the shell sees it
            unquoted, so a ``*``, ``?``, ``[``, ``{`` or ``,`` there is active.
        expands: The word holds a parameter, arithmetic or command expansion
            (``$NAME``, ``${…}``, ``$(…)``, a backtick) that the shell performs.
        is_path: The word is known to be a path: a redirection target, or the
            argument of ``validate_path``.
        command: Index of the simple command the word belongs to: a control
            operator (``;``, ``&``, ``|``, ``&&``, ``||``, ``(``, ``)``) or an
            unquoted newline starts the next one. Not part of equality, so the
            same word read twice is still checked once by Layer 5.
        sets_variable: The word sets a shell variable without an assignment
            word: it belongs to an arithmetic command (``(( PATH = 1 ))``,
            opened by an operator run holding ``((``) or is a ``{NAME}`` glued to
            a redirection (``{PATH}>f`` stores a descriptor number in PATH). Not
            part of equality.
    """

    text: str
    unquoted: Tuple[bool, ...]
    expands: bool = False
    is_path: bool = False
    command: int = field(default=0, compare=False)
    sets_variable: bool = field(default=False, compare=False)

    @classmethod
    def literal_path(cls, path: str) -> "_ShellWord":
        """Wrap a path that never passes through a shell (``validate_path``)."""
        return cls(path, (False,) * len(path), False, True)


def _starts_expansion(command: str, index: int, in_double_quotes: bool) -> bool:
    """Tell whether the ``$`` at ``command[index]`` starts a shell expansion."""
    pattern = _EXPANSION_START_DQ if in_double_quotes else _EXPANSION_START
    # "$\<newline>HOME" is "$HOME": the shell removes the continuation first.
    return pattern.match(command, _skip_line_continuations(command, index + 1)) is not None


def _skip_line_continuations(command: str, index: int) -> int:
    """Return the first offset at or after ``index`` that does not start a backslash-newline."""
    while command.startswith(_LINE_CONTINUATION, index):
        index += len(_LINE_CONTINUATION)
    return index


def _skip_heredoc_bodies(command: str, start: int, pending: List[Tuple[str, bool]]) -> int:
    """Return the offset just after the here-document bodies that start at ``command[start]``.

    Only bodies ``_shell_words`` decided to skip reach here: a quoted, plain
    delimiter, so the shell keeps the body literal and ends it at the same line.

    Args:
        command: The raw command string.
        start: Offset just after the newline that ends the ``<<`` line.
        pending: ``(delimiter, strip_tabs)`` per skipped ``<<`` on that line, in order.

    Returns:
        The offset after the last body's terminator line, or the end of ``command``.
    """
    pos, n = start, len(command)
    for delimiter, strip_tabs in pending:
        while pos < n:
            line_end = command.find("\n", pos)
            line_end = n if line_end < 0 else line_end
            line = command[pos:line_end]
            pos = line_end + 1
            if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                break
    return min(pos, n)


def _shell_words(
    command: str,
    skip_comments: bool = False,
    for_commands: bool = False,
    operator_runs: Optional[List[str]] = None,
) -> List[_ShellWord]:
    """Split a command line into words with ``/bin/sh`` quoting rules.

    Unlike ``shlex.split``, unquoted ``| & ; < > ( )`` end a word, so a
    redirection target glued to its operator (``>/abs``, ``x>/abs``) is a word
    of its own and is marked ``is_path``. Each word also records which of its
    characters were unquoted and whether it holds an expansion.

    An unquoted backslash-newline is removed first, as the shell removes it
    before splitting words (also inside an operator and after ``$``); a
    comment still ends at its newline.

    A here-document body is stdin, not arguments, so it is skipped, but only
    when every shell ends it at the same line and keeps it literal: the
    delimiter is quoted and plain (``<<'EOF'``, ``<<-"END"``), and neither a
    ``((`` (bash arithmetic, where ``<<`` is a shift) nor a comment (a ``#``
    starting a word on that line) has been seen. Any other body is scanned like
    ordinary words, which fails closed. The skipped delimiter is not a word.

    Comments are kept as words unless ``skip_comments`` is set, because this
    parser does not follow every construct (``${…}``, ``((…))``) inside which
    the shell reads a ``#`` literally; ``_sandbox_argument_words`` checks both
    readings.

    Args:
        command: The raw command string (already accepted by ``shlex.split``).
        skip_comments: Drop a comment, from any ``#`` that starts a word up to
            the next newline, the way ``/bin/sh`` does. Quotes and backslashes
            inside the comment are then inert, so they cannot hide the next
            line. A ``#`` the shell may read literally at a word start (bash
            ``<(true)#x``) is still checked by the reading that keeps comments.
        for_commands: Read the line to split it into simple commands. The body
            of an unquoted plain delimiter (``<<EOF``) is skipped too, since it
            is stdin, never a command; it ends at the same line as a quoted one.
            A body this reading cannot delimit (``((`` or a comment on the
            ``<<`` line, a delimiter that is not plain) raises instead of being
            read as words, because a quote inside it could hide the next command.
        operator_runs: When given, every unquoted run of operator characters
            (``&&``, ``2>&``, ``&>``, ``|&``, ...) is appended to it, in order, as
            read, line continuations removed.

    Returns:
        The words in order. Operators themselves are not returned.

    Raises:
        _UnclearCommandLine: With ``for_commands``, when a here-document body
            cannot be delimited the way the shell delimits it.
    """
    words: List[_ShellWord] = []
    chars: List[str] = []
    unquoted: List[bool] = []
    expands = False
    quoted = False
    open_word = False
    redirect_target = False
    # When not None, the next word is a "<<" delimiter; the value is "<<-" (strip tabs).
    heredoc_delimiter: Optional[bool] = None
    pending_heredocs: List[Tuple[str, bool]] = []
    arithmetic_seen = False
    # The current simple command was opened by an operator run holding "((".
    arithmetic_command = False
    comment_on_line = False
    command_index = 0
    i, n = 0, len(command)

    def close_word() -> None:
        nonlocal chars, unquoted, expands, quoted, open_word, redirect_target, heredoc_delimiter
        if open_word:
            text = "".join(chars)
            if heredoc_delimiter is not None and (quoted or for_commands) and _PLAIN_DELIMITER.fullmatch(text):
                pending_heredocs.append((text, heredoc_delimiter))
            elif heredoc_delimiter is not None and for_commands:
                raise _UnclearCommandLine(f"here-document delimiter '{text}' is not plain")
            else:
                words.append(
                    _ShellWord(text, tuple(unquoted), expands, redirect_target, command_index, arithmetic_command)
                )
            heredoc_delimiter = None
            redirect_target = False
        chars, unquoted, expands, quoted, open_word = [], [], False, False, False

    while i < n:
        ch = command[i]
        if command.startswith(_LINE_CONTINUATION, i):
            # Removed before the shell splits words: it neither opens nor quotes
            # a word, so "\<newline>#" still starts a comment and "<<\<newline>E"
            # is an unquoted delimiter.
            i += len(_LINE_CONTINUATION)
            continue
        if ch in _SHELL_BLANKS:
            close_word()
            i += 1
            if ch == "\n":
                heredoc_delimiter = None
                if pending_heredocs and not arithmetic_seen and not comment_on_line:
                    i = _skip_heredoc_bodies(command, i, pending_heredocs)
                elif pending_heredocs and for_commands:
                    raise _UnclearCommandLine("here-document body after '((' or a comment cannot be delimited")
                pending_heredocs.clear()
                comment_on_line = False
                command_index += 1
                arithmetic_command = False
            continue
        if ch in _SHELL_OPERATOR_CHARS:
            # A word glued to the operator: "{NAME}>f" when it is a redirection.
            glued = open_word
            close_word()
            # An operator right after "<<" is a syntax error: drop the pending
            # delimiter so no later line is skipped as a body.
            heredoc_delimiter = None
            end = _skip_line_continuations(command, i)
            run_chars: List[str] = []
            while end < n and command[end] in _SHELL_OPERATOR_CHARS:
                run_chars.append(command[end])
                # "(\<newline>(" is "((" and "<<\<newline>-" is "<<-" to the shell.
                end = _skip_line_continuations(command, end + 1)
            run = "".join(run_chars)
            if operator_runs is not None:
                operator_runs.append(run)
            if run not in _REDIRECTION_OPERATORS:
                # A control operator: the next word starts another simple command.
                command_index += 1
                arithmetic_command = "((" in run
            elif glued and words and _FD_VARIABLE_WORD.fullmatch(words[-1].text) and all(words[-1].unquoted):
                words[-1] = replace(words[-1], sets_variable=True)
            if "((" in run:
                arithmetic_seen = True
            if "<<" in run and "<<<" not in run:
                # A here-document: the next word is its delimiter, not a file.
                heredoc_delimiter = end < n and command[end] == "-"
                if heredoc_delimiter:
                    end += 1
            elif "<" in run or ">" in run:
                # The next word is opened, written or duplicated by the shell.
                redirect_target = True
            i = end
            continue
        if ch == "#" and not open_word:
            comment_on_line = True
            if skip_comments:
                # Up to, not past, the newline: its branch above resets the line state.
                newline = command.find("\n", i)
                i = n if newline < 0 else newline
                continue
        open_word = True
        if ch in "\\'\"":
            quoted = True
        if ch == "\\":
            if i + 1 < n:  # never a newline: line continuations are removed above
                chars.append(command[i + 1])
                unquoted.append(False)
                i += 2
            else:
                chars.append(ch)
                unquoted.append(False)
                i += 1
            continue
        if ch == "'":
            end = command.find("'", i + 1)
            end = n if end < 0 else end
            segment = command[i + 1 : end]
            chars.extend(segment)
            unquoted.extend([False] * len(segment))
            i = end + 1
            continue
        if ch == '"':
            i += 1
            while i < n and command[i] != '"':
                inner = command[i]
                if inner == "\\" and i + 1 < n and command[i + 1] in '$`"\\\n':
                    if command[i + 1] != "\n":
                        chars.append(command[i + 1])
                        unquoted.append(False)
                    i += 2
                    continue
                if inner == "`" or (inner == "$" and _starts_expansion(command, i, True)):
                    expands = True
                chars.append(inner)
                unquoted.append(False)
                i += 1
            i += 1  # closing quote
            continue
        if ch == "`" or (ch == "$" and _starts_expansion(command, i, False)):
            expands = True
        chars.append(ch)
        unquoted.append(True)
        i += 1
    close_word()
    return words


def _sandbox_argument_words(command: str) -> Tuple[List[_ShellWord], FrozenSet[_ShellWord]]:
    """Return the words Layer 5 checks (every word but the command name), and those it reads as text.

    The command name is the first word that is not a redirection target; a
    leading ``>/abs`` is still checked. The sed script, awk program and grep
    pattern words of a simple command are left out (``_pattern_words``): they
    are never opened as files.

    A command holding ``#`` is read twice: with comments kept as words, and
    with them dropped as ``/bin/sh`` drops them. The words of both readings
    are checked, so a quote inside a comment (``# it's``) cannot swallow the
    next line, and a ``#`` the shell reads literally still has its line checked.

    Returns:
        ``(words, text)``: the words to check, without duplicates, and those of
        them that are only patterns or printed text (``_git_text_words``), which
        skip the ``.git`` check but not the containment check. Equal words are
        checked once, so a word counts as text only when every occurrence of it
        is (``echo .git; cp f .git`` checks ``.git``).
    """
    readings = [_shell_words(command)]
    if "#" in command:
        readings.append(_shell_words(command, skip_comments=True))
    try:
        read_commands = {_command_key(words) for words in _simple_commands(command)}
    except _UnclearCommandLine:
        read_commands = set()
    checked: List[_ShellWord] = []
    is_text: Dict[_ShellWord, bool] = {}
    for words in readings:
        name = next((index for index, word in enumerate(words) if not word.is_path), None)
        skipped = _pattern_word_ids(words, read_commands)
        text_ids = _pattern_word_ids(words, read_commands, _git_text_words)
        for index, word in enumerate(words):
            if index != name and id(word) not in skipped:
                checked.append(word)
                is_text[word] = is_text.get(word, True) and id(word) in text_ids
    # The same word from both readings is checked once.
    return list(dict.fromkeys(checked)), frozenset(word for word, text in is_text.items() if text)


def _command_key(words: List[_ShellWord]) -> Tuple[Tuple[str, Tuple[bool, ...], bool], ...]:
    """Return what identifies a simple command across readings: its words' text, quoting and expansion."""
    return tuple((word.text, word.unquoted, word.expands) for word in words)


def _pattern_word_ids(
    words: List[_ShellWord],
    read_commands: Set[Tuple[Tuple[str, Tuple[bool, ...], bool], ...]],
    select: Callable[[str, List[_ShellWord]], List[_ShellWord]] = _pattern_words,
) -> Set[int]:
    """Return the ``id`` of each word of one reading that ``select`` picks.

    Only a simple command that Layer 4b read with the same words counts
    (``read_commands``): its sed/awk reader then ran on exactly these words. A
    word is matched by position, never by value, so an equal word elsewhere in
    the line (a file operand ``/re/d``) is still checked.

    Args:
        words: One reading of the line (``_shell_words``).
        read_commands: ``_command_key`` of every command ``_simple_commands`` returned.
        select: Picks words from a command's name and arguments: the pattern
            words Layer 5 leaves out (``_pattern_words``), or the text words that
            skip its ``.git`` check (``_git_text_words``).

    Returns:
        The ``id()`` of each word picked.
    """
    grouped: Dict[int, List[_ShellWord]] = {}
    for word in words:
        if not word.is_path:
            grouped.setdefault(word.command, []).append(word)
    skipped: Set[int] = set()
    for simple in grouped.values():
        if _command_key(simple) not in read_commands:
            continue
        _, command_words = _split_command_words(simple)
        if not command_words or command_words[0].expands:
            continue
        name = os.path.basename(command_words[0].text)
        skipped.update(id(word) for word in select(name, command_words[1:]))
    return skipped


def _simple_commands(command: str) -> List[List[_ShellWord]]:
    """Split a command line into the simple commands the shell runs.

    Words are grouped by ``_ShellWord.command``; redirection targets are left
    out (they are files, not arguments). A command whose first word starts with
    an unquoted ``#`` is a comment to the shell and is left out too.

    Like ``_sandbox_argument_words``, a line holding ``#`` is read with comments
    kept and with them dropped, and the commands of both readings are returned,
    so a quote inside a comment cannot hide the command on the next line.

    Args:
        command: The raw command string (already accepted by ``shlex.split``).

    Returns:
        The words of each simple command, in order, without duplicates.

    Raises:
        _UnclearCommandLine: When a here-document body cannot be delimited.
    """
    readings = [_shell_words(command, for_commands=True)]
    if "#" in command:
        readings.append(_shell_words(command, skip_comments=True, for_commands=True))
    found: Dict[Tuple[Tuple[str, Tuple[bool, ...], bool], ...], List[_ShellWord]] = {}
    for words in readings:
        grouped: Dict[int, List[_ShellWord]] = {}
        for word in words:
            if not word.is_path:
                grouped.setdefault(word.command, []).append(word)
        for index in sorted(grouped):
            simple = grouped[index]
            first = simple[0]
            if first.text.startswith("#") and first.unquoted[:1] == (True,):
                continue
            found.setdefault(tuple((w.text, w.unquoted, w.expands) for w in simple), simple)
    return list(found.values())


def _is_assignment(word: _ShellWord) -> bool:
    """Tell whether the shell reads ``word`` as a ``NAME=value`` variable assignment."""
    match = _ASSIGNMENT.match(word.text)
    return match is not None and all(word.unquoted[: match.end()])


def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]:
    """Separate the leading assignments of a simple command from the command itself.

    Leading reserved words (``!``, ``{``, ``if``, ``then``, ``do``, ...) are
    dropped first, then every leading ``NAME=value`` word is taken as an
    assignment.

    Args:
        words: The words of one simple command.

    Returns:
        ``(assignments, command_words)``; ``command_words[0]``, when present,
        is the command name.
    """
    start = 0
    while start < len(words) and words[start].text in _LEADING_RESERVED_WORDS and all(words[start].unquoted):
        start += 1
    end = start
    while end < len(words) and _is_assignment(words[end]):
        end += 1
    return words[start:end], words[end:]


def _leaf_program(words: List[_ShellWord]) -> Optional[str]:
    """Return the program a simple command runs, launchers (``env``, ``timeout``, ...) looked through.

    Args:
        words: The words of one simple command: leading reserved words and
            ``NAME=value`` assignments come first.

    Returns:
        The program's basename; the launcher's when it launches nothing or its
        options cannot be read (``env``, ``command -v git``); ``None`` when the
        command holds only assignments.
    """
    _, command_words = _split_command_words(words)
    name: Optional[str] = None
    for _ in range(_MAX_LAUNCH_DEPTH + 1):
        if not command_words:
            return name
        name = os.path.basename(command_words[0].text)
        launcher = _LAUNCHERS.get(name)
        if launcher is None:
            return name
        launched = _launched_command(name, launcher, command_words[1:])
        if launched.problems:
            return name
        command_words = launched.words
    return name


def command_programs(command: str) -> FrozenSet[str]:
    """Return the programs the simple commands of a command line run, launchers looked through.

    An executor reads it to tell whether a command it is about to run starts
    git (``git log | head``, ``timeout 5 git status``, ``env git diff``).

    Args:
        command: The raw command string.

    Returns:
        The program basenames.

    Raises:
        ValueError: When the line cannot be split into simple commands with
            certainty; a caller must then assume any program runs.
    """
    programs = (_leaf_program(words) for words in _simple_commands(command))
    return frozenset(program for program in programs if program is not None)


# Under a sandbox_dir, the only programs that may share a line with git
# (TASK-5934): output filters that write no file except one named on the line,
# which the path checks see. Any other program (tar -x, unzip, cp -r, mv, ...)
# could write a repository's config between ShellTool's check and git.
_GIT_LINE_COMPANIONS: FrozenSet[str] = frozenset(
    "cat head tail grep egrep fgrep wc sort uniq cut tr sed awk gawk mawk nawk tee jq nl column fold fmt rev".split()
    + "echo printf true false test [ pwd basename dirname ls date".split()
)


def _background_operator(run: str) -> bool:
    """Tell whether an operator run holds an ``&`` that ``/bin/sh`` reads as "run in the background".

    ``&&`` and the ``&`` of a ``>&``/``<&`` duplication do not; ``/bin/sh``
    (dash) reads ``&>`` as ``&`` then ``>`` and ``|&`` as ``|`` then ``&``.

    Args:
        run: One unquoted run of operator characters (``_shell_words``).

    Returns:
        Whether the run starts a background job.
    """
    index = 0
    while index < len(run):
        if run[index] == "&":
            if index and run[index - 1] in "<>":
                pass  # ">&" / "<&": a descriptor duplication.
            elif run.startswith("&&", index):
                index += 2
                continue
            else:
                return True
        index += 1
    return False


def _looks_like_path(text: str) -> bool:
    """Tell whether an argument (or a value glued into one) names a path."""
    return "/" in text or text.startswith((".", "~"))


def _is_glued_path(value: str) -> bool:
    """Tell whether a value glued to a flag or after ``=`` must be checked.

    A value made only of ``/`` is a separator (``cut -d/``, ``sort -t/``), not a
    path, and a URL is skipped unless it starts with ``~``.
    """
    if not value.strip("/") or not _looks_like_path(value):
        return False
    return "://" not in value or value.startswith("~")


def _is_link_name(base: Optional[Path], name: str) -> bool:
    """Tell whether a bare name is a symlink in ``base``, which may point anywhere.

    A bare name (no ``/``, not ``.``/``..``) under a directory inside the
    sandbox can only leave the sandbox through a symlink, such as one unpacked
    by ``git clone`` or ``tar x``; a name that does not exist is not a path.
    """
    if base is None or not name or "/" in name or name in (".", ".."):
        return False
    return os.path.islink(os.path.join(base, name))


def _path_candidates(word: _ShellWord, base: Optional[Path] = None) -> List[int]:
    """Return the offsets in ``word.text`` where a path to check starts.

    Offset 0 is the word itself. Programs also read paths glued to a short
    flag (``-o/abs``, ``-rf/abs``: every split after a run of option letters)
    and after any ``=`` (``--file=/abs``, ``of=/abs``). With ``base``, a bare
    name at any of those offsets that is a symlink in ``base`` is a candidate too.
    """
    text = word.text
    if word.is_path:
        return [0]
    starts: List[int] = []
    has_glob = any(u and c in _GLOB_CHARS for c, u in zip(text, word.unquoted, strict=True))
    if (_looks_like_path(text) or has_glob) and ("://" not in text or text.startswith("~")):
        starts.append(0)
    elif _is_link_name(base, text):
        starts.append(0)
    if text.startswith("-") and not text.startswith("--"):
        for index in range(2, len(text)):
            if not text[1:index].isalnum():
                break
            if _is_glued_path(text[index:]) or _is_link_name(base, text[index:]):
                starts.append(index)
    for index, ch in enumerate(text):
        if ch == "=" and (_is_glued_path(text[index + 1 :]) or _is_link_name(base, text[index + 1 :])):
            starts.append(index + 1)
    return sorted(set(starts))


def _has_brace_expansion(word: _ShellWord) -> bool:
    """Tell whether bash would brace-expand the word (``{a,b}``, ``{a..b}``)."""
    text, unquoted = word.text, word.unquoted
    for open_at, ch in enumerate(text):
        if ch != "{" or not unquoted[open_at]:
            continue
        for index in range(open_at + 1, len(text)):
            if not unquoted[index]:
                continue
            if text[index] == "}":
                break
            if text[index] == ",":
                return True
            if text[index : index + 2] == ".." and unquoted[index + 1]:
                return True
    return False


def _glob_problem(text: str, unquoted: Tuple[bool, ...]) -> Optional[Tuple[str, float]]:
    """Reject glob forms whose shell matches cannot be reproduced here.

    ``/bin/sh`` lets a component that starts with ``.`` match ``.`` and ``..``
    (``.*``, ``.[.]``, ``.?``), and bracket expressions differ between shells
    and Python (``[^…]``, ``[[:class:]]``).

    Args:
        text: The candidate path.
        unquoted: Per character of ``text``, whether the shell sees it unquoted.

    Returns:
        ``(reason, risk)`` for a rejected form, else ``None``.
    """
    position = 0
    for component in text.split("/"):
        end = position + len(component)
        if component.startswith(".") and any(
            u and c in _GLOB_CHARS for c, u in zip(component, unquoted[position:end], strict=True)
        ):
            return (
                f"glob component '{component}' in '{text}' can match '..' in the shell; "
                "it cannot be checked against the sandbox",
                0.8,
            )
        position = end + 1
    if any(u and c == "[" for c, u in zip(text, unquoted, strict=True)):
        return (f"bracket glob in '{text}' cannot be checked against the sandbox", 0.8)
    return None


def _glob_pattern(text: str, unquoted: Tuple[bool, ...]) -> str:
    """Build a ``glob`` pattern: active ``*``/``?`` stay, quoted ones are escaped."""
    return "".join(c if u or c not in _GLOB_CHARS else glob.escape(c) for c, u in zip(text, unquoted, strict=True))


class _ScanBudget:
    """Directory entries the globs of one command may still examine."""

    def __init__(self, limit: int) -> None:
        """Start with ``limit`` entries.

        Args:
            limit: Entries all globs of the command may examine together.
        """
        self.remaining = limit

    def spend(self) -> bool:
        """Take one entry; return ``False`` once the budget is used up."""
        self.remaining -= 1
        return self.remaining >= 0


def _expand_glob(pattern: str, base: Path, budget: _ScanBudget) -> Optional[List[str]]:
    """Expand a glob as ``/bin/sh`` does, one component at a time, within a budget.

    Unlike ``glob.iglob`` this never recurses, and it stops once ``budget`` is
    spent, so neither a deep pattern (``*/*/…/*``) nor symlinks that loop back
    into the sandbox can stall or crash validation.

    Args:
        pattern: A ``glob`` pattern with quoted metacharacters escaped (``[*]``);
            a relative one expands under ``base``.
        base: Directory relative patterns expand against.
        budget: Directory entries left for the whole command; spent here.

    Returns:
        The existing paths the pattern matches, or ``None`` when the budget ran
        out before the expansion finished.
    """
    frontier = ["/" if pattern.startswith("/") else str(base)]
    components = [component for component in pattern.split("/") if component]
    for position, component in enumerate(components):
        if not _GLOB_MAGIC.search(component):
            frontier = [os.path.join(directory, component) for directory in frontier]
            continue
        last = position == len(components) - 1
        matches: List[str] = []
        for directory in frontier:
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        if not budget.spend():
                            return None
                        # The shell never matches a leading "." with a glob; a
                        # component starting with "." was refused by _glob_problem.
                        if entry.name.startswith(".") or not fnmatch.fnmatchcase(entry.name, component):
                            continue
                        try:
                            keep = last or entry.is_dir()
                        except OSError:
                            keep = False
                        if keep:
                            matches.append(os.path.join(directory, entry.name))
            except (OSError, ValueError):  # unreadable, or a NUL byte in the path
                continue
        frontier = matches
        if not frontier:
            return []
    return [path for path in frontier if os.path.lexists(path)]


# =============================================================================
# CommandSanitizer
# =============================================================================

_logger = logging.getLogger(__name__)


class CommandSanitizer:
    """Multi-layered command sanitizer for shell / agent tool integration.

    Runs a 6-layer validation pipeline to check a command string against the
    configured ``SecurityPolicy`` before it reaches the subprocess.

    Architecture:
        SecurityPolicy (config) → CommandSanitizer (validator) → consumer

    Layers:
        0. Basic sanity (empty, length)
        1. Parse & extract base command (shlex)
        2. Dangerous pattern detection (metacharacters, injection vectors)
        3. Command allow/deny list enforcement by SecurityLevel
        4. Per-command argument restrictions (CommandRule)
        5. Path traversal / sandbox enforcement
        6. Custom denied patterns

    Example:
        >>> policy = SecurityPolicy.moderate(sandbox_dir="/home/agent/workspace")
        >>> sanitizer = CommandSanitizer(policy)
        >>> result = sanitizer.validate("rm -rf /")
        >>> result.is_denied
        True
        >>> result = sanitizer.validate("git status")
        >>> result.is_allowed
        True
    """

    def __init__(
        self,
        policy: SecurityPolicy,
        env_assignment_allowed: Optional[Callable[[str, str], bool]] = None,
    ) -> None:
        """Initialise the sanitizer, pre-compiling all regex patterns.

        Args:
            policy: The security policy governing validation behaviour.
            env_assignment_allowed: Under a ``sandbox_dir``, decides whether a
                ``NAME=value`` assignment written in the command string (a
                leading assignment, an ``env`` operand, an ``export`` argument)
                may stand. ``SecureShellMixin`` passes its environment allowlist.
                ``None`` refuses every assignment under a ``sandbox_dir``.
        """
        self.policy = policy
        self.env_assignment_allowed = env_assignment_allowed
        # Pre-compile dangerous patterns for performance
        self._compiled_patterns: List[Tuple[re.Pattern, str, float]] = [
            (re.compile(pat), desc, score) for pat, desc, score in _DANGEROUS_PATTERNS
        ]
        # Pre-compile custom denied patterns
        self._compiled_denied: List[re.Pattern] = [re.compile(pat) for pat in self.policy.denied_patterns]
        # Pre-resolve sandbox dir once
        self._sandbox_resolved: Optional[Path] = None
        if self.policy.sandbox_dir:
            self._sandbox_resolved = Path(self.policy.sandbox_dir).resolve()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    @property
    def sandbox_root(self) -> Optional[Path]:
        """The ``sandbox_dir`` resolved when the sanitizer was built, or ``None``.

        A relative ``sandbox_dir`` is pinned to the working directory of that
        moment, so a later ``chdir`` does not move the sandbox.
        """
        return self._sandbox_resolved

    def validate(self, command: str, cwd: Optional[str] = None) -> ValidationResult:
        """Validate a command string through all 6 security layers.

        Args:
            command: The raw command string to validate.
            cwd: The directory the command will run in. Used only with a
                ``sandbox_dir``: it must resolve inside the sandbox (a relative
                ``cwd`` is taken relative to ``sandbox_dir``), and relative path
                arguments are resolved against it instead of ``sandbox_dir``.
                ``None`` keeps the sandbox root as the base.

        Returns:
            A ``ValidationResult`` with the verdict, reasons, and risk score.
        """
        reasons: List[str] = []
        risk_score: float = 0.0
        raw = command.strip()

        # ------------------------------------------------------------------
        # Layer 0: Basic sanity
        # ------------------------------------------------------------------
        if not raw:
            return ValidationResult(
                verdict=CommandVerdict.ALLOWED,
                command=raw,
                reasons=("empty command",),
                risk_score=0.0,
            )

        if len(raw) > self.policy.max_command_length:
            return self._deny(
                raw,
                [f"command exceeds max length ({len(raw)} > {self.policy.max_command_length})"],
                0.8,
            )

        # ------------------------------------------------------------------
        # Layer 1: Parse & extract base command
        # ------------------------------------------------------------------
        try:
            tokens = shlex.split(raw)
        except ValueError as exc:
            return self._deny(
                raw,
                [f"malformed command (shlex parse error: {exc})"],
                0.7,
            )

        if not tokens:
            return ValidationResult(
                verdict=CommandVerdict.ALLOWED,
                command=raw,
                risk_score=0.0,
            )

        base_cmd = self._extract_base_command(tokens[0])

        # ------------------------------------------------------------------
        # Layer 2: Dangerous pattern detection
        # ------------------------------------------------------------------
        pattern_reasons, pattern_risk = self._check_patterns(raw)
        for reason in pattern_reasons:
            if not self._is_pattern_allowed(reason):
                reasons.append(reason)
                risk_score = max(risk_score, pattern_risk)

        # ------------------------------------------------------------------
        # Layer 3: Command access control
        # ------------------------------------------------------------------
        cmd_reasons, cmd_risk = self._check_command_access(base_cmd)
        if cmd_reasons:
            reasons.extend(cmd_reasons)
            risk_score = max(risk_score, cmd_risk)
            # Hard deny: known-dangerous command — no need to check further
            if cmd_risk >= 0.9:
                result = self._deny(raw, reasons, risk_score)
                self._audit(result)
                return result

        # Pipe-chain per-segment validation
        if self.policy.allow_shell_operators and "|" in raw:
            pipe_reasons, pipe_risk = self._check_pipe_segments(raw)
            if pipe_reasons:
                reasons.extend(pipe_reasons)
                risk_score = max(risk_score, pipe_risk)

        # ------------------------------------------------------------------
        # Layer 4: Per-command argument rules
        # ------------------------------------------------------------------
        rule = self.policy.command_rules.get(base_cmd)
        if rule:
            arg_reasons, arg_risk = self._check_command_rule(rule, tokens[1:], raw)
            if arg_reasons:
                reasons.extend(arg_reasons)
                risk_score = max(risk_score, arg_risk)

        # ------------------------------------------------------------------
        # Layer 4b: Layers 3 and 4 for every simple command, not only the first
        # ------------------------------------------------------------------
        base, cwd_reasons = self._sandbox_cwd(cwd)
        simple_reasons, simple_risk = self._check_simple_commands(raw, base=base)
        if simple_reasons:
            reasons.extend(reason for reason in simple_reasons if reason not in reasons)
            risk_score = max(risk_score, simple_risk)

        # ------------------------------------------------------------------
        # Layer 5: Path sandbox enforcement
        # ------------------------------------------------------------------
        if self._sandbox_resolved:
            if cwd_reasons:
                reasons.extend(cwd_reasons)
                risk_score = max(risk_score, 0.8)
            path_words, git_text = _sandbox_argument_words(raw)
            path_reasons, path_risk = self._check_path_sandbox(path_words, base=base, git_text=git_text)
            if path_reasons:
                reasons.extend(path_reasons)
                risk_score = max(risk_score, path_risk)

        # ------------------------------------------------------------------
        # Layer 6: Custom denied patterns
        # ------------------------------------------------------------------
        for idx, compiled in enumerate(self._compiled_denied):
            if compiled.search(raw):
                reasons.append(f"matches custom denied pattern #{idx}")
                risk_score = max(risk_score, 0.8)

        # ------------------------------------------------------------------
        # Final verdict
        # ------------------------------------------------------------------
        if risk_score >= 0.7:
            result = self._deny(raw, reasons, risk_score)
        elif risk_score >= 0.4:
            result = ValidationResult(
                verdict=CommandVerdict.NEEDS_REVIEW,
                command=raw,
                reasons=tuple(reasons),
                risk_score=risk_score,
            )
        else:
            result = ValidationResult(
                verdict=CommandVerdict.ALLOWED,
                command=raw,
                reasons=tuple(reasons),
                risk_score=risk_score,
            )

        self._audit(result)
        return result

    def validate_batch(self, commands: List[str]) -> List[ValidationResult]:
        """Validate multiple commands, returning one result per command.

        Args:
            commands: List of raw command strings to validate.

        Returns:
            List of ``ValidationResult`` in the same order as ``commands``.
        """
        return [self.validate(cmd) for cmd in commands]

    # ------------------------------------------------------------------
    # Internal validation layers
    # ------------------------------------------------------------------

    def _extract_base_command(self, token: str) -> str:
        """Extract the base command name from a token, stripping leading path.

        Args:
            token: The first shell token (may be an absolute path like
                ``/usr/bin/ls``).

        Returns:
            The basename, e.g. ``"ls"``.
        """
        return os.path.basename(token)

    def _check_patterns(self, command: str) -> Tuple[List[str], float]:
        """Layer 2: match command against pre-compiled dangerous patterns.

        Args:
            command: The raw command string.

        Returns:
            Tuple of (list of triggered reason strings, max risk score seen).
        """
        reasons: List[str] = []
        max_risk = 0.0
        for compiled, desc, risk in self._compiled_patterns:
            if compiled.search(command):
                reasons.append(f"dangerous pattern: {desc}")
                max_risk = max(max_risk, risk)
        return reasons, max_risk

    def _is_pattern_allowed(self, reason: str) -> bool:
        """Check whether a triggered pattern is permitted by the current policy.

        Args:
            reason: The human-readable reason string from pattern detection.

        Returns:
            True if the policy explicitly allows this pattern type.
        """
        p = self.policy
        if "pipe operator" in reason and p.allow_shell_operators:
            return True
        if "output redirection" in reason and p.allow_shell_operators:
            return True
        if "chaining" in reason and p.allow_chaining:
            return True
        if ("OR chaining" in reason or "AND chaining" in reason) and p.allow_chaining:
            return True
        if "environment variable" in reason and p.allow_env_expansion:
            return True
        if "variable expansion" in reason and p.allow_env_expansion:
            return True
        if "command substitution" in reason and p.allow_command_substitution:
            return True
        if "backtick" in reason and p.allow_command_substitution:
            return True
        return False

    def _check_command_access(self, base_cmd: str) -> Tuple[List[str], float]:
        """Layer 3: enforce command allow/deny list based on SecurityLevel.

        Args:
            base_cmd: The base command name (already basename-stripped).

        Returns:
            Tuple of (list of reason strings, risk score).
        """
        reasons: List[str] = []
        risk = 0.0
        level = self.policy.level

        if level == SecurityLevel.RESTRICTIVE:
            if base_cmd not in self.policy.allowed_commands:
                reasons.append(f"command '{base_cmd}' not in allowlist")
                risk = 0.9
        elif level == SecurityLevel.MODERATE:
            if base_cmd in self.policy.denied_commands:
                reasons.append(f"command '{base_cmd}' is explicitly denied")
                risk = 0.9
            elif base_cmd not in self.policy.allowed_commands:
                reasons.append(f"command '{base_cmd}' not in allowlist (moderate mode)")
                risk = 0.7
        elif level == SecurityLevel.PERMISSIVE:
            if base_cmd in self.policy.denied_commands:
                reasons.append(f"command '{base_cmd}' is explicitly denied")
                risk = 0.9

        return reasons, risk

    def _check_pipe_segments(self, command: str) -> Tuple[List[str], float]:
        """Validate each segment of a pipe chain against the command access list.

        Called only when ``allow_shell_operators=True`` (MODERATE / PERMISSIVE).
        Splits on ``|`` and validates the base command of each segment.

        Args:
            command: The full raw command string containing ``|``.

        Returns:
            Tuple of (reason strings, max risk score) for any denied segments.
        """
        reasons: List[str] = []
        max_risk = 0.0
        for segment in command.split("|"):
            segment = segment.strip()
            if not segment:
                continue
            try:
                seg_tokens = shlex.split(segment)
            except ValueError:
                continue
            if not seg_tokens:
                continue
            seg_cmd = self._extract_base_command(seg_tokens[0])
            seg_reasons, seg_risk = self._check_command_access(seg_cmd)
            if seg_reasons:
                reasons.extend(seg_reasons)
                max_risk = max(max_risk, seg_risk)
        return reasons, max_risk

    def _check_command_rule(
        self,
        rule: CommandRule,
        args: List[str],
        raw_command: str,
    ) -> Tuple[List[str], float]:
        """Layer 4: enforce per-command argument restrictions from a CommandRule.

        Args:
            rule: The ``CommandRule`` for the current command.
            args: Argument tokens (everything after the command name).
            raw_command: The full raw command string (for pattern matching).

        Returns:
            Tuple of (reason strings, risk score).
        """
        reasons: List[str] = []
        risk = rule.risk_base

        # Max args check
        if rule.max_args is not None and len(args) > rule.max_args:
            reasons.append(f"too many arguments for '{rule.name}' ({len(args)} > {rule.max_args})")
            risk = max(risk, 0.5)

        # Argument denylist
        for arg in args:
            clean_arg = arg.split("=")[0] if "=" in arg else arg
            if clean_arg in rule.denied_args:
                reasons.append(f"denied argument '{clean_arg}' for '{rule.name}'")
                risk = max(risk, 0.8)

        # Per-command denied patterns (applied to full raw command)
        for pattern in rule.denied_patterns:
            if re.search(pattern, raw_command):
                reasons.append(f"matches denied pattern for '{rule.name}': {pattern}")
                risk = max(risk, 0.7)

        return reasons, risk

    def _check_simple_commands(self, command: str, base: Optional[Path] = None) -> Tuple[List[str], float]:
        """Layer 4b: run Layers 3 and 4 on every simple command of the line.

        Layers 3 and 4 above look at the first command only. A command after
        ``;``, ``&``, ``|``, ``&&``, ``||``, ``(`` or a newline runs too, so the
        allowlist, the denylist and the per-command rules must reach it.

        Args:
            command: The raw command string (already accepted by ``shlex.split``).
            base: The command's working directory under a ``sandbox_dir``, which
                a command name holding ``/`` resolves against.

        Returns:
            Tuple of (reason strings, max risk score).
        """
        try:
            simple_commands = _simple_commands(command)
        except _UnclearCommandLine as exc:
            return [f"cannot split the command line into commands: {exc}"], 0.8
        reasons: List[str] = []
        max_risk = 0.0
        for words in simple_commands:
            cmd_reasons, cmd_risk = self._check_simple_command(words, base=base, total=len(simple_commands))
            if cmd_reasons:
                reasons.extend(reason for reason in cmd_reasons if reason not in reasons)
                max_risk = max(max_risk, cmd_risk)
        if self._sandbox_resolved is not None:
            line_reasons = self._sandbox_line_problems(command, simple_commands)
            if line_reasons:
                reasons.extend(reason for reason in line_reasons if reason not in reasons)
                max_risk = max(max_risk, 0.8)
        return reasons, max_risk

    def _sandbox_line_problems(self, command: str, simple_commands: List[List[_ShellWord]]) -> List[str]:
        """Rules for the whole line under a ``sandbox_dir`` (TASK-5934).

        An executor checks a repository's config right before a line that runs
        git (``git_config_problem``), and runs one command at a time per sandbox.
        So a line that runs git may hold besides it only ``_GIT_LINE_COMPANIONS``,
        which write no repository file the path checks miss; and no command may
        run in the background, where it would outlive that order.

        Args:
            command: The raw command string.
            simple_commands: Its simple commands (``_simple_commands``).

        Returns:
            Reason strings.
        """
        reasons: List[str] = []
        programs = {program for program in map(_leaf_program, simple_commands) if program is not None}
        if "git" in programs:
            others = sorted(programs - _GIT_LINE_COMPANIONS - {"git"})
            if others:
                reasons.append(
                    f"under a sandbox_dir git runs only with output filters on its line; '{others[0]}' could write "
                    "the repository's config between the repository check and git"
                )
        runs: List[str] = []
        _shell_words(command, for_commands=True, operator_runs=runs)
        if "#" in command:
            _shell_words(command, skip_comments=True, for_commands=True, operator_runs=runs)
        for run in runs:
            if _background_operator(run):
                reasons.append(
                    f"'{run}' runs a command in the background, which outlives the command under a sandbox_dir"
                )
                break
        return reasons

    def _check_simple_command(
        self, words: List[_ShellWord], depth: int = 0, base: Optional[Path] = None, total: int = 1
    ) -> Tuple[List[str], float]:
        """Check one simple command against the command access list and its rule.

        A launcher (``env``, ``timeout``, ``nice``, ... — ``_LAUNCHERS``) runs
        another command: its options are read by ``_launched_command`` and the
        command it runs is checked here again, at most ``_MAX_LAUNCH_DEPTH``
        launchers deep.

        Args:
            words: The words of the simple command (no redirection targets). At
                ``depth`` 0 they are shell words, which may start with reserved
                words and ``NAME=value`` assignments; deeper they are the argv a
                launcher executes, so its first word is the program.
            depth: How many launchers run this command.
            base: The command's working directory under a ``sandbox_dir``.
            total: How many simple commands the line holds. Under a
                ``sandbox_dir`` a ``cd``/``pushd``/``popd`` is refused when
                another command follows or precedes it; alone it changes nothing
                that outlives the shell.

        Returns:
            Tuple of (reason strings, risk score).
        """
        if depth:
            assignments: List[_ShellWord] = []
            command_words = words
        else:
            assignments, command_words = _split_command_words(words)
        reasons: List[str] = []
        risk = 0.0
        sandboxed = self._sandbox_resolved is not None
        # A variable that makes a program run a command: refused at every level.
        for word in assignments:
            problem = _exec_assignment_problem(word.text)
            if problem:
                reasons.append(problem)
                risk = max(risk, 0.8)
        if sandboxed:
            # A leading assignment changes the environment of the command it
            # precedes; on its own it sets a shell variable (PATH, HOME, ...)
            # that every later command of the line uses.
            for word in assignments:
                problem = self._assignment_problem(word.text, word.expands)
                if problem:
                    reasons.append(problem)
                    risk = max(risk, 0.8)
        if not command_words:
            return reasons, risk
        name_word = command_words[0]
        # dash runs "PAGER+=x" as a command name; bash reads it as an assignment.
        problem = _exec_assignment_problem(name_word.text) if _BASH_ASSIGNMENT.match(name_word.text) else None
        if problem:
            reasons.append(problem)
            risk = max(risk, 0.8)
        if name_word.expands or any(
            ch in _NAME_PATTERN_CHARS for ch, active in zip(name_word.text, name_word.unquoted, strict=True) if active
        ):
            reasons.append(f"command name '{name_word.text}' is an expansion or pattern the sanitizer cannot check")
            return reasons, 0.8
        name = self._extract_base_command(name_word.text)
        if sandboxed and name == "setsid":
            reasons.append("'setsid' starts a process that outlives the command under a sandbox_dir")
            risk = max(risk, 0.8)
        if sandboxed and "/" in name_word.text:
            problem = self._sandbox_program_problem(name_word.text, base)
            if problem:
                reasons.append(problem)
                risk = max(risk, 0.8)
        access_reasons, access_risk = self._check_command_access(name)
        if access_reasons:
            reasons.extend(access_reasons)
            risk = max(risk, access_risk)
        rule = self.policy.command_rules.get(name)
        if rule:
            args = [word.text for word in command_words[1:]]
            rule_reasons, rule_risk = self._check_command_rule(
                rule, args, " ".join(word.text for word in command_words)
            )
            if rule_reasons:
                reasons.extend(rule_reasons)
                risk = max(risk, rule_risk)
        if sandboxed and name in _DECLARATION_COMMANDS:
            for word in command_words[1:]:
                if _ASSIGNMENT.match(word.text):
                    problem = self._assignment_problem(word.text, word.expands)
                    if problem:
                        reasons.append(problem)
                        risk = max(risk, 0.8)
        arg_texts = [word.text for word in command_words[1:]]
        if sandboxed:
            if name in _DIRECTORY_CHANGERS and total > 1:
                reasons.append(f"'{name}' changes the directory the other commands of the line resolve paths in")
                risk = max(risk, 0.8)
            for problem in (
                _chdir_option_problem(name, arg_texts),
                _name_list_problem(name, arg_texts),
                _git_repository_problem(arg_texts) if name == "git" else None,
                _git_sandbox_subcommand_problem(arg_texts) if name == "git" else None,
                _variable_setter_problem(name, arg_texts, total, any(word.sets_variable for word in words)),
            ):
                if problem:
                    reasons.append(problem)
                    risk = max(risk, 0.8)
        # Options and variables that make a program run a command: refused at every level.
        for problem in (_exec_option_problem(name, arg_texts), _exec_variable_problem(name, arg_texts)):
            if problem:
                reasons.append(problem)
                risk = max(risk, 0.8)
        # sed and awk: what runs a command is refused at every level, what opens
        # a file only under a sandbox_dir.
        problem = None
        if name in _SED_NAMES:
            problem = _sed_problem(command_words[1:], files=sandboxed)
        elif name in _AWK_NAMES:
            problem = _awk_problem(command_words[1:], files=sandboxed)
        if problem:
            reasons.append(problem)
            risk = max(risk, 0.8)
        launcher = _LAUNCHERS.get(name)
        if launcher is not None:
            launch_reasons, launch_risk = self._check_launched(name, launcher, command_words[1:], depth, base, total)
            if launch_reasons:
                reasons.extend(reason for reason in launch_reasons if reason not in reasons)
                risk = max(risk, launch_risk)
        return reasons, risk

    def _check_launched(
        self,
        name: str,
        launcher: "_Launcher",
        args: List[_ShellWord],
        depth: int,
        base: Optional[Path],
        total: int = 1,
    ) -> Tuple[List[str], float]:
        """Check what a launcher runs: its options, its ``env`` assignments, its command.

        Args:
            name: The launcher's name.
            launcher: Its option table.
            args: The words after the launcher's name.
            depth: How many launchers run the launcher itself.
            base: The command's working directory under a ``sandbox_dir``.
            total: How many simple commands the line holds.

        Returns:
            Tuple of (reason strings, risk score).
        """
        if depth >= _MAX_LAUNCH_DEPTH:
            return [f"launchers nested more than {_MAX_LAUNCH_DEPTH} deep"], 0.8
        launched = _launched_command(name, launcher, args)
        reasons = list(launched.problems)
        for word in launched.assignments:
            problem = _exec_assignment_problem(word.text)
            if problem:
                reasons.append(problem)
        risk = 0.8 if reasons else 0.0
        # The executor sets secure_pager_environment() at every level.
        for variable in launched.unset:
            if variable in _SECURE_PAGER_VARIABLES:
                reasons.append(f"launcher '{name}' unsets '{variable}', which keeps less from running commands")
                risk = max(risk, 0.8)
        if self._sandbox_resolved is not None:
            if launched.chdir:
                reasons.append(f"launcher '{name}' changes the working directory (-C/--chdir)")
                risk = max(risk, 0.8)
            # The executor's sandbox environment (HOME, sandbox_git_environment)
            # must reach the command.
            if launched.cleared:
                reasons.append(f"launcher '{name}' empties the environment the sandbox_dir sets (env -i)")
                risk = max(risk, 0.8)
            for variable in launched.unset:
                if variable == "HOME" or variable.startswith("GIT_"):
                    reasons.append(f"launcher '{name}' unsets '{variable}', which the sandbox_dir sets")
                    risk = max(risk, 0.8)
            for word in launched.assignments:
                problem = self._assignment_problem(word.text, word.expands)
                if problem:
                    reasons.append(problem)
                    risk = max(risk, 0.8)
        if launched.words:
            sub_reasons, sub_risk = self._check_simple_command(launched.words, depth + 1, base, total)
            if sub_reasons:
                reasons.extend(sub_reasons)
                risk = max(risk, sub_risk)
        return reasons, risk

    def _sandbox_program_problem(self, program: str, base: Optional[Path]) -> Optional[str]:
        """Tell why a command name holding ``/`` may not run under a ``sandbox_dir``.

        The sandbox is where commands may write, so a program there may be one a
        command wrote, and the sanitizer never sees its code. The path counts as
        typed (a symlink planted in the sandbox, a quoted ``~``) and as resolved.
        A program under ``/proc`` or ``/dev`` is refused too: ``/proc/self/cwd/x``
        names the command's own working directory.

        Args:
            program: The command name, after quote removal.
            base: The command's working directory; ``None`` means the sandbox root.

        Returns:
            The reason string, or ``None`` when the program lies outside the sandbox.
        """
        sandbox = self._sandbox_resolved
        if sandbox is None:
            return None
        path = Path(program)
        if not path.is_absolute():
            path = (base or sandbox) / path
        typed = Path(os.path.normpath(path))
        if typed.parts[1:2] in (("proc",), ("dev",)):
            return f"program '{program}' lies under /{typed.parts[1]} (not allowed under a sandbox_dir)"
        try:
            resolved = path.resolve()
        except (OSError, RuntimeError):
            return f"cannot resolve program '{program}'"
        for candidate in (typed, resolved):
            if candidate.is_relative_to(sandbox):
                return f"program '{program}' lies inside sandbox '{sandbox}'; programs written there cannot be checked"
        return None

    def _assignment_problem(self, text: str, expands: bool) -> Optional[str]:
        """Tell why a ``NAME=value`` assignment may not stand under a ``sandbox_dir``.

        Args:
            text: The assignment, after quote removal.
            expands: The word holds an expansion, so its value is unknown.

        Returns:
            The reason string, or ``None`` when ``env_assignment_allowed`` accepts it.
        """
        key, _, value = text.partition("=")
        if expands:
            return f"assignment to '{key}' holds an expansion the sanitizer cannot check under a sandbox_dir"
        allowed = self.env_assignment_allowed
        if allowed is None or not allowed(key, value):
            return f"assignment to environment variable '{key}' is not allowed under a sandbox_dir policy"
        return None

    def _sandbox_cwd(self, cwd: Optional[str]) -> Tuple[Optional[Path], List[str]]:
        """Resolve the working directory a command will run in, for Layer 5.

        Args:
            cwd: The command's working directory, or ``None`` for the sandbox root.
                A relative value is taken relative to ``sandbox_dir``.

        Returns:
            Tuple of (base directory for relative path arguments, reason strings).
            When ``cwd`` is outside the sandbox or cannot be resolved, the base
            falls back to the sandbox root and the reasons explain the denial.
            The base is ``None`` only when no sandbox is configured.
        """
        sandbox = self._sandbox_resolved
        if sandbox is None or cwd is None:
            return sandbox, []
        candidate = Path(cwd)
        if not candidate.is_absolute():
            candidate = sandbox / candidate
        try:
            resolved = candidate.resolve()
            resolved.relative_to(sandbox)
        except ValueError:
            return sandbox, [f"working directory '{cwd}' resolves outside sandbox '{sandbox}'"]
        except (OSError, RuntimeError):
            return sandbox, [f"cannot resolve working directory '{cwd}'"]
        return resolved, []

    def _check_path_sandbox(
        self, words: List[_ShellWord], base: Optional[Path] = None, git_text: FrozenSet[_ShellWord] = frozenset()
    ) -> Tuple[List[str], float]:
        """Layer 5: check that the paths a command names resolve inside sandbox_dir.

        Each word yields path candidates: the word itself when it names a path
        (contains ``/``, starts with ``.`` or ``~``, is a redirection target,
        holds an unquoted glob, or is a bare name that is a symlink in ``base``),
        the value glued to a short flag (``-o/abs``) and every value after an
        ``=`` (``--file=/abs``, ``of=/abs``), each with the same symlink rule.

        A candidate that starts with ``~`` is checked both as the shell's
        expansion and literally, since the shell keeps a quoted ``~`` literal; a
        ``~`` form that cannot be expanded here (unknown user, ``~+``, ``~-``,
        ``~N``) is denied. Whatever the shell would rewrite into a path this layer
        cannot see is denied too: ``$``/backtick expansions, brace expansion, a
        bracket glob, and a glob component starting with ``.`` (``.*``, ``.[.]``
        match ``..`` in ``/bin/sh``). Other globs are expanded and every match is
        checked; all globs of one command share a budget of ``_GLOB_SCAN_LIMIT``
        directory entries, and a glob that needs more is refused. A here-document
        body with a quoted, plain delimiter is stdin and is skipped; any other
        body is checked like ordinary words (``_shell_words``). ``/dev/null`` is
        always allowed.

        This is a check of the words the shell passes, not a containment
        boundary. It does not see paths inside program text (``-c`` strings; the
        ``sed``/``awk`` commands that run programs or open files are refused by
        Layer 4b) or paths a program takes from its environment or reads from a
        file.
        A directory change inside the command would move where relative words
        resolve: Layer 4b refuses ``cd``/``pushd``/``popd`` next to another
        command, ``env -C`` and ``git``/``make``/``tar`` ``-C`` under a
        ``sandbox_dir``; other programs' directory options are not seen.

        A word that names a ``.git`` directory of the sandbox is refused too,
        unless it is in ``git_text``: printed text or a name pattern
        (``_git_text_words``). Redirection targets and the working directory
        are always checked.

        Args:
            words: The words to check (``_sandbox_argument_words``, or one
                ``_ShellWord.literal_path``).
            base: Directory relative path arguments are resolved against: the
                command's working directory. ``None`` means the sandbox root.
            git_text: Words of ``words`` that skip the ``.git`` check.

        Returns:
            Tuple of (reason strings, max risk score) for out-of-sandbox paths.
        """
        if not self._sandbox_resolved:
            return [], 0.0

        base = base or self._sandbox_resolved
        budget = _ScanBudget(_GLOB_SCAN_LIMIT)
        reasons: List[str] = []
        risk = 0.0
        if _has_git_component(_parts_below(base, self._sandbox_resolved)):
            # Bare names there are not path candidates ("> config").
            reasons.append(f"working directory '{base}' lies in a .git directory of the sandbox; {_GIT_DIRECTORY_RISK}")
            risk = 0.8

        for word in words:
            problem = self._word_sandbox_problem(word, base, budget, word.is_path or word not in git_text)
            if problem:
                reasons.append(problem[0])
                risk = max(risk, problem[1])

        return reasons, risk

    def _word_sandbox_problem(
        self, word: _ShellWord, base: Path, budget: _ScanBudget, git_check: bool = True
    ) -> Optional[Tuple[str, float]]:
        """Return the first sandbox violation in one word, or ``None``.

        Args:
            word: The shell word to check.
            base: Directory relative paths resolve against.
            budget: Directory entries the command's globs may still examine.
            git_check: Also refuse a path in a ``.git`` directory of the sandbox.

        Returns:
            ``(reason, risk)`` for the first violation found, else ``None``.
        """
        if word.expands:
            return (
                f"argument '{word.text}' uses shell expansion ($ or `); "
                "its path cannot be checked against the sandbox",
                0.8,
            )
        if _has_brace_expansion(word):
            return (
                f"argument '{word.text}' uses brace expansion; its paths cannot be checked against the sandbox",
                0.8,
            )
        for start in _path_candidates(word, base):
            candidate = word.text[start:]
            # The shell globs whole words only; a glued value reaches the program as typed.
            unquoted = word.unquoted if start == 0 else (False,) * len(candidate)
            problem = self._candidate_sandbox_problem(candidate, unquoted, base, budget, git_check)
            if problem:
                return problem
        return None

    def _candidate_sandbox_problem(
        self, candidate: str, unquoted: Tuple[bool, ...], base: Path, budget: _ScanBudget, git_check: bool = True
    ) -> Optional[Tuple[str, float]]:
        """Check one path candidate, with its ``~`` and glob readings.

        Args:
            candidate: The path as the program receives it, before shell expansion.
            unquoted: Per character of ``candidate``, whether the shell sees it unquoted.
            base: Directory relative paths resolve against.
            budget: Directory entries the command's globs may still examine.
            git_check: Also refuse a path in a ``.git`` directory of the sandbox.

        Returns:
            ``(reason, risk)`` for the first violation found, else ``None``.
        """
        has_glob = any(u and c in _GLOB_CHARS for c, u in zip(candidate, unquoted, strict=True))
        if has_glob:
            problem = _glob_problem(candidate, unquoted)
            if problem:
                return problem

        # (path to resolve, glob pattern to expand or None)
        readings: List[Tuple[str, Optional[str]]] = []
        if candidate.startswith("~"):
            # /bin/sh expands an unquoted leading "~" ("~", "~/x", "~user/x");
            # a quoted one stays literal. Check both readings.
            try:
                expanded = os.path.expanduser(candidate)
            except ValueError:  # a NUL byte in the user name (pwd.getpwnam)
                expanded = candidate
            if expanded.startswith("~"):
                # Unknown user, or a form only some shells expand ("~+", "~-",
                # "~N"): the target cannot be known here, so fail closed.
                return (f"cannot expand home-relative path '{candidate}'", 0.8)
            cut = candidate.find("/") if "/" in candidate else len(candidate)
            home = expanded[: len(expanded) - (len(candidate) - cut)]
            pattern = glob.escape(home) + _glob_pattern(candidate[cut:], unquoted[cut:]) if has_glob else None
            readings.append((expanded, pattern))
        readings.append((candidate, _glob_pattern(candidate, unquoted) if has_glob else None))

        for path_text, pattern in readings:
            problem = self._path_outside_sandbox(path_text, candidate, base, git_check)
            if problem:
                return problem
            if pattern is not None:
                problem = self._glob_outside_sandbox(pattern, candidate, base, budget, git_check)
                if problem:
                    return problem
        return None

    def _glob_outside_sandbox(
        self, pattern: str, shown: str, base: Path, budget: _ScanBudget, git_check: bool = True
    ) -> Optional[Tuple[str, float]]:
        """Expand a glob the way the shell would and check every match.

        Args:
            pattern: A ``glob`` pattern; relative patterns expand under ``base``.
            shown: The argument as typed, for the reason text.
            base: Directory relative patterns expand against.
            budget: Directory entries the command's globs may still examine.
            git_check: Also refuse a match in a ``.git`` directory of the sandbox.

        Returns:
            ``(reason, risk)`` for the first match outside the sandbox, or when
            the expansion needs more directory entries than the budget allows;
            else ``None``.
        """
        matches = _expand_glob(pattern, base, budget)
        if matches is None:
            return (
                f"glob '{shown}' needs more than {_GLOB_SCAN_LIMIT} directory entries to expand; "
                "not checked against the sandbox",
                0.5,
            )
        for match in matches:
            problem = self._path_outside_sandbox(match, shown, base, git_check)
            if problem:
                return problem
        return None

    def _path_outside_sandbox(
        self, path_text: str, shown: str, base: Path, git_check: bool = True
    ) -> Optional[Tuple[str, float]]:
        """Resolve one path and check that it stays inside the sandbox.

        Args:
            path_text: The path to resolve; a relative one resolves under ``base``.
            shown: The argument as typed, for the reason text.
            base: Directory relative paths resolve against.
            git_check: Also refuse a path in a ``.git`` directory of the sandbox,
                as typed or resolved.

        Returns:
            ``(reason, risk)`` when the path leaves the sandbox, lies in a
            checked ``.git`` directory or cannot be resolved, else ``None``.
        """
        sandbox = self._sandbox_resolved
        if sandbox is None:
            return None
        try:
            path = Path(path_text)
            typed = path if path.is_absolute() else base / path
            resolved = typed.resolve()
            if resolved == _DEV_NULL:
                return None
            inside = resolved.relative_to(sandbox)
        except ValueError:
            expansion = f" (expands to '{path_text}')" if path_text != shown else ""
            return (f"path '{shown}'{expansion} resolves outside sandbox '{sandbox}'", 0.8)
        except (OSError, RuntimeError):
            return (f"cannot resolve path '{shown}'", 0.5)
        if git_check and (_has_git_component(inside.parts) or _has_git_component(_parts_below(typed, sandbox))):
            return (f"path '{shown}' lies in a .git directory of the sandbox; {_GIT_DIRECTORY_RISK}", 0.8)
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _deny(
        command: str,
        reasons: List[str],
        risk: float,
    ) -> ValidationResult:
        """Construct a DENIED ValidationResult.

        Args:
            command: The command that was denied.
            reasons: List of human-readable denial reasons.
            risk: Aggregate risk score.

        Returns:
            A frozen ``ValidationResult`` with verdict ``DENIED``.
        """
        return ValidationResult(
            verdict=CommandVerdict.DENIED,
            command=command,
            reasons=tuple(reasons),
            risk_score=risk,
        )

    def validate_path(self, path: str) -> ValidationResult:
        """Validate a filesystem path against sandbox and dangerous path patterns.

        Lightweight check for file-oriented actions (``WriteFile``, ``ReadFile``,
        etc.) that receive a path string rather than a full command string.

        Checks applied:
            1. Dangerous path patterns (sensitive files, kernel fs, traversal).
            2. Sandbox enforcement (if ``sandbox_dir`` is configured).

        Args:
            path: The filesystem path to validate.

        Returns:
            A ``ValidationResult`` with the verdict and any triggered reasons.
        """
        reasons: List[str] = []
        risk = 0.0
        path_kws = {"sensitive", "kernel", "path traversal", "device"}

        for compiled, desc, pat_risk in self._compiled_patterns:
            if any(kw in desc for kw in path_kws) and compiled.search(path):
                reasons.append(f"dangerous path pattern: {desc}")
                risk = max(risk, pat_risk)

        if self._sandbox_resolved:
            sandbox_reasons, sandbox_risk = self._check_path_sandbox([_ShellWord.literal_path(path)])
            reasons.extend(sandbox_reasons)
            risk = max(risk, sandbox_risk)

        if risk >= 0.7:
            result = self._deny(path, reasons, risk)
        elif risk >= 0.4:
            result = ValidationResult(
                verdict=CommandVerdict.NEEDS_REVIEW,
                command=path,
                reasons=tuple(reasons),
                risk_score=risk,
            )
        else:
            result = ValidationResult(
                verdict=CommandVerdict.ALLOWED,
                command=path,
                risk_score=risk,
            )
        self._audit(result)
        return result

    def _audit(self, result: ValidationResult) -> None:
        """Emit an audit log entry if the policy has audit_log enabled.

        Args:
            result: The validation result to audit.
        """
        if self.policy.audit_log and not result.is_allowed:
            _logger.warning(
                "CommandSanitizer [%s] %r — %s",
                result.verdict.value,
                result.command,
                "; ".join(result.reasons) if result.reasons else "no reasons",
            )
