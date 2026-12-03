"""ShellTool Security — re-export shim (FEAT-252).

The generic security engine (``CommandSanitizer`` / ``SecurityPolicy`` /
``SecurityLevel`` / ``ValidationResult`` / ``CommandVerdict`` /
``CommandRule`` / ``CommandSecurityError``) has been relocated into core
``parrot.security.command_sanitizer`` so that ``PythonCodeSanitizer`` and
``OutputScrubber`` can depend on it without creating an upward import.

All public names are re-exported verbatim here so every existing import of
the form ``from parrot_tools.shell_tool.security import ...`` keeps working
without any change at the call-site.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict, FrozenSet, Optional, Tuple

from parrot.security.command_sanitizer import (  # re-exported for backward compatibility (FEAT-252)
    SecurityLevel,
    CommandVerdict,
    ValidationResult,
    CommandRule,
    CommandSecurityError,
    SecurityPolicy,
    CommandSanitizer,
)

__all__ = [
    "SecurityLevel",
    "CommandVerdict",
    "ValidationResult",
    "CommandRule",
    "CommandSecurityError",
    "SecurityPolicy",
    "CommandSanitizer",
    # Shell-specific helpers below
    "SecureShellMixin",
]


def _env_value_names_path(key: str, value: object) -> bool:
    """Tell whether the value of an allowlisted environment variable could name a file.

    ``TZ`` may hold a zone name such as ``Europe/Madrid`` or a POSIX rule such
    as ``EST5EDT,M3.2.0/2,M11.1.0/2``, with or without a leading ``:``: libc
    looks a name up below the system zoneinfo directory, so only an absolute
    path or a ``..`` component lets it read another file. Every other
    allowlisted value is a locale, terminal name, number or flag, so it may
    not contain ``/`` and may not be ``..``.

    Args:
        key: The environment variable name (already on the allowlist).
        value: The value the caller wants to set.

    Returns:
        ``True`` when the value could select a file outside what the key's
        program reads by default, so it must be refused under a sandbox.
    """
    text = str(value)
    if key == "TZ":
        name = text[1:] if text.startswith(":") else text
        return name.startswith("/") or ".." in name.split("/")
    return "/" in text or text == ".."


# =============================================================================
# SecureShellMixin  (shell-specific — stays in shell_tool)
# =============================================================================


class SecureShellMixin:
    """Mixin that adds security validation to ShellTool via composition.

    Provides these public methods:

    - ``set_security_policy(policy)`` — attach a ``SecurityPolicy``; creates
      a ``CommandSanitizer`` internally.
    - ``validate_command(command, cwd=None)`` — return a ``ValidationResult``.
    - ``assert_command_safe(command, cwd=None)`` — raise ``CommandSecurityError``
      if the command is denied or requires review.
    - ``confine_work_dir(work_dir, base=None)`` — the working directory a
      command must run in; under a ``sandbox_dir`` it must lie inside it.
    - ``assert_env_safe(env)`` — under a ``sandbox_dir``, refuse environment
      overrides outside ``allowed_env_keys`` / ``allowed_env_prefixes``.

    Backward-compatible design: if no policy has been set (``_sanitizer`` is
    ``None``), ``validate_command`` returns ALLOWED for every command, matching
    the old no-security behaviour. ``confine_work_dir`` and ``assert_env_safe``
    change nothing unless the policy sets ``sandbox_dir``.

    The environment allowlist holds only variables that never make a program
    load code or read configuration from a caller-chosen path. ``HOME`` (the
    ``/bin/sh -lc`` login shell sources ``$HOME/.profile``), ``PATH``, ``LD_*``,
    ``BASH_ENV``, ``PYTHONPATH``, ``GIT_*`` and similar would let the caller run
    code the sanitizer never sees. The value of an allowed key may not name a
    file either: libc reads ``TZ=:/path`` and ``TZ=/path`` as a zone file, and
    under PERMISSIVE a value such as ``CI=/etc/passwd`` reaches a ``"$CI"``
    argument the path check never expands. So ``TZ`` must stay below the
    system zoneinfo directory (no absolute path, no ``..``) and every other
    value must contain no ``/`` and not be ``..``. Extend the allowlist on a
    subclass when a deployment needs more keys; if such a key must carry a
    path or URL, override ``env_value_allowed`` for that key too.

    Example:
        >>> class MyShell(SecureShellMixin):
        ...     pass
        >>> shell = MyShell()
        >>> shell.set_security_policy(SecurityPolicy.moderate())
        >>> shell.assert_command_safe("rm -rf /")  # raises CommandSecurityError
    """

    _sanitizer: Optional[CommandSanitizer] = None

    #: Environment variables a caller may set under a ``sandbox_dir`` policy.
    allowed_env_keys: FrozenSet[str] = frozenset(
        {
            "LANG",
            "LANGUAGE",
            "LC_ALL",
            "TZ",
            "TERM",
            "COLUMNS",
            "LINES",
            "NO_COLOR",
            "FORCE_COLOR",
            "CLICOLOR",
            "CLICOLOR_FORCE",
            "CI",
            "PYTHONUNBUFFERED",
            "PYTHONDONTWRITEBYTECODE",
            "PYTHONIOENCODING",
            "PYTHONUTF8",
            "PYTHONHASHSEED",
        }
    )
    #: Name prefixes a caller may set under a ``sandbox_dir`` policy.
    allowed_env_prefixes: Tuple[str, ...] = ("LC_",)

    def set_security_policy(self, policy: SecurityPolicy) -> None:
        """Attach a security policy, replacing any previously set policy.

        Args:
            policy: The ``SecurityPolicy`` to enforce on subsequent calls.
        """
        self._sanitizer = CommandSanitizer(policy, env_assignment_allowed=self.env_assignment_allowed)

    def env_assignment_allowed(self, key: str, value: str) -> bool:
        """Tell whether a ``NAME=value`` assignment in a command string may stand.

        The sanitizer asks this under a ``sandbox_dir`` for a leading assignment
        (``LC_ALL=C sort f``), an ``env`` operand and an ``export``-style
        argument, so the command string obeys the same allowlist as the ``env``
        argument (``allowed_env_keys``, ``allowed_env_prefixes`` and
        ``env_value_allowed``).

        Args:
            key: The variable name.
            value: The value, after quote removal.

        Returns:
            ``True`` when the key is allowlisted and the value is acceptable.
        """
        if key not in self.allowed_env_keys and not key.startswith(self.allowed_env_prefixes):
            return False
        return self.env_value_allowed(key, value)

    def _sandbox_root(self) -> Optional[Path]:
        """Return the resolved ``sandbox_dir`` of the active policy, if any.

        Returns:
            The resolved sandbox directory, or ``None`` when there is no policy
            or the policy sets no ``sandbox_dir``.
        """
        if self._sanitizer is None:
            return None
        return self._sanitizer.sandbox_root

    def validate_command(self, command: str, cwd: Optional[str] = None) -> ValidationResult:
        """Validate a command string against the active security policy.

        If no policy has been set, every command is ALLOWED (backward compat).

        Args:
            command: The raw command string to validate.
            cwd: The directory the command will run in (see
                ``CommandSanitizer.validate``). ``None`` means the sandbox root.

        Returns:
            A ``ValidationResult`` with the verdict, reasons, and risk score.
        """
        if self._sanitizer is None:
            return ValidationResult(
                verdict=CommandVerdict.ALLOWED,
                command=command,
                risk_score=0.0,
            )
        return self._sanitizer.validate(command, cwd=cwd)

    def confine_work_dir(self, work_dir: Optional[str], base: Optional[str] = None) -> str:
        """Return the working directory a command must run in.

        Without a ``sandbox_dir`` this keeps the historical behaviour: the
        tool-level directory (``base is None``) is resolved against the process
        working directory, as ``ShellToolArgs`` used to do, and a per-command or
        per-step directory is ``work_dir or base`` unresolved; with neither, the
        process working directory. With a ``sandbox_dir``, a relative
        ``work_dir`` is joined to ``base`` (or to the sandbox when ``base`` is
        ``None``), the result is checked with ``CommandSanitizer.validate_path``
        and returned resolved, so the check and the subprocess use the same
        directory.

        Args:
            work_dir: The requested working directory, or ``None``.
            base: The directory a relative ``work_dir`` is relative to, and the
                default when ``work_dir`` is empty. Must already be confined.

        Returns:
            The working directory to pass to the subprocess.

        Raises:
            CommandSecurityError: If the directory resolves outside the sandbox
                or matches a dangerous path pattern.
        """
        sandbox = self._sandbox_root()
        if sandbox is None or self._sanitizer is None:
            if work_dir and base is None:
                # ShellToolArgs no longer resolves work_dir (under a sandbox it is
                # relative to the sandbox), so resolve the tool-level one here:
                # file actions reject an unresolved path that still holds "../".
                return str(Path(work_dir).resolve())
            return work_dir or base or os.getcwd()
        start = Path(base) if base else sandbox
        target = Path(work_dir) if work_dir else start
        if not target.is_absolute():
            target = start / target
        result = self._sanitizer.validate_path(str(target))
        if not result.is_allowed:
            raise CommandSecurityError(
                f"Working directory denied: {str(target)!r}",
                result=result,
            )
        return str(target.resolve())

    def env_value_allowed(self, key: str, value: object) -> bool:
        """Tell whether an allowlisted environment variable may take ``value``.

        Override this on a subclass for an added key whose value is legitimately
        a path or URL, and defer to ``super()`` for every other key.

        Args:
            key: The environment variable name (already on the allowlist).
            value: The value the caller wants to set.

        Returns:
            ``False`` when the value could name a file (see ``_env_value_names_path``).
        """
        return not _env_value_names_path(key, value)

    def assert_env_safe(self, env: Optional[Dict[str, str]]) -> None:
        """Refuse environment overrides outside the allowlist under a sandbox.

        Does nothing without a ``sandbox_dir`` policy.

        Args:
            env: The environment variables the caller wants to add or override.

        Raises:
            CommandSecurityError: If any key is neither in ``allowed_env_keys``
                nor starts with one of ``allowed_env_prefixes``, or if the value
                of an allowed key is refused by ``env_value_allowed``.
        """
        if not env or self._sandbox_root() is None:
            return
        reasons = []
        rejected = []
        for key in sorted(env):
            if key not in self.allowed_env_keys and not key.startswith(self.allowed_env_prefixes):
                rejected.append(key)
                reasons.append(f"environment variable '{key}' may not be set under a sandbox_dir policy")
            elif not self.env_value_allowed(key, env[key]):
                rejected.append(key)
                reasons.append(f"value of environment variable '{key}' may not name a path under a sandbox_dir policy")
        if not rejected:
            return
        result = ValidationResult(
            verdict=CommandVerdict.DENIED,
            command="env " + " ".join(rejected),
            reasons=tuple(reasons),
            risk_score=0.9,
        )
        raise CommandSecurityError(
            f"Environment override denied: {', '.join(rejected)}",
            result=result,
        )

    def assert_command_safe(self, command: str, cwd: Optional[str] = None) -> None:
        """Validate and raise if the command is denied or needs review.

        ``NEEDS_REVIEW`` is treated as ``DENIED`` in automated contexts
        (per Open Q1 resolution in FEAT-038 spec).

        Args:
            command: The raw command string to validate.
            cwd: The directory the command will run in (see
                ``validate_command``).

        Raises:
            CommandSecurityError: If the command verdict is DENIED or
                NEEDS_REVIEW.
        """
        result = self.validate_command(command, cwd=cwd)
        if result.is_denied:
            raise CommandSecurityError(
                f"Command denied: {command!r}",
                result=result,
            )
        if result.verdict == CommandVerdict.NEEDS_REVIEW:
            raise CommandSecurityError(
                f"Command requires review (treated as denied): {command!r}",
                result=result,
            )
