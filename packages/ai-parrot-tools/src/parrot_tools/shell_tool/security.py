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
    code the sanitizer never sees. Extend the allowlist on a subclass when a
    deployment needs more keys.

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
        self._sanitizer = CommandSanitizer(policy)

    def _sandbox_root(self) -> Optional[Path]:
        """Return the resolved ``sandbox_dir`` of the active policy, if any.

        Returns:
            The resolved sandbox directory, or ``None`` when there is no policy
            or the policy sets no ``sandbox_dir``.
        """
        if self._sanitizer is None or not self._sanitizer.policy.sandbox_dir:
            return None
        return Path(self._sanitizer.policy.sandbox_dir).resolve()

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

        Without a ``sandbox_dir`` this keeps the historical rule:
        ``work_dir or base or os.getcwd()``, unresolved. With one, a relative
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

    def assert_env_safe(self, env: Optional[Dict[str, str]]) -> None:
        """Refuse environment overrides outside the allowlist under a sandbox.

        Does nothing without a ``sandbox_dir`` policy.

        Args:
            env: The environment variables the caller wants to add or override.

        Raises:
            CommandSecurityError: If any key is neither in ``allowed_env_keys``
                nor starts with one of ``allowed_env_prefixes``.
        """
        if not env or self._sandbox_root() is None:
            return
        rejected = sorted(
            key for key in env if key not in self.allowed_env_keys and not key.startswith(self.allowed_env_prefixes)
        )
        if not rejected:
            return
        result = ValidationResult(
            verdict=CommandVerdict.DENIED,
            command="env " + " ".join(rejected),
            reasons=tuple(
                f"environment variable '{key}' may not be set under a sandbox_dir policy" for key in rejected
            ),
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
