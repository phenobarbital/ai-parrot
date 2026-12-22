"""Vitest runner adapter (FEAT-709 M4). Stdlib only."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from ..datatypes import Invocation, RunReport, TestTarget
from ..policy import TIERS, ScopePolicy
from ..report import parse_junit_report

_TEST_SUFFIXES = (".test.ts", ".spec.ts", ".test.js", ".spec.js")
_SOURCE_SUFFIXES = (".svelte.ts", ".svelte", ".ts")
_DIAGNOSTIC_MAX_LINES = 30
_DIAGNOSTIC_MAX_CHARS = 4_000
# Stands in for a refused binary. Every executor runs the argv, so the refusal travels in it: exit 127 plus the
# reason on stderr is what `parse_report` already reports as `environment_error`.
_REFUSAL_SCRIPT = 'printf "%s\\n" "$1" >&2; exit 127'
# Provisions a worktree whose runner binary is missing (a fresh worktree, or a partial install without `.bin/vitest`)
# from the local pnpm store only: no network and no lifecycle scripts. A failed install, or one that finishes without
# supplying the binary, prints a diagnostic and exits 127, which reports as `environment_error`.
# Corepack is pointed at the cache in HOME, because a sandbox may move XDG_CACHE_HOME, and kept off the network.
_INSTALL_SCRIPT = (
    'COREPACK_ENABLE_NETWORK=0 COREPACK_HOME="${COREPACK_HOME:-$HOME/.cache/node/corepack}" '
    "pnpm install --offline --frozen-lockfile --ignore-scripts >&2 || "
    '{ echo "vitest: offline pnpm install failed; the local store must hold the lockfile deps" >&2; exit 127; }; '
    '[ -x "$0" ] || { echo "vitest: pnpm install finished but $0 is missing or not executable" >&2; exit 127; }; '
    'exec "$0" "$@"'
)
# Options that take their value as the next argument, so that value is not a file operand.
_VALUE_OPTIONS = frozenset({"-t", "-c", "-r"})


def _bounded_diagnostic(text: str) -> str:
    """Return a bounded tail of runner launch output."""
    lines = text.rstrip().splitlines()[-_DIAGNOSTIC_MAX_LINES:]
    return "\n".join(lines)[-_DIAGNOSTIC_MAX_CHARS:]


class VitestAdapter:
    """Build scoped Vitest invocations and normalize their JUnit reports."""

    kind = "vitest"
    binaries = ("pnpm", "vitest")
    default_tiers = frozenset(TIERS)
    report_format = "junit"

    @staticmethod
    def _contained_cwd(worktree: Path, settings: Mapping[str, str]) -> Path:
        """Return the resolved runner cwd, refusing one outside ``worktree``.

        Raises:
            ValueError: the configured ``cwd`` resolves (symlinks included) outside the worktree.
        """
        root = Path(worktree).resolve()
        cwd = (root / settings["cwd"]).resolve()
        if cwd != root and root not in cwd.parents:
            raise ValueError(f"vitest: cwd {settings['cwd']!r} must stay inside the worktree")
        return cwd

    def matches(self, argv: Sequence[str]) -> bool:
        """Return whether normalized ``argv`` names Vitest."""
        return bool(argv) and Path(argv[0]).name == "vitest"

    def operands(self, argv: Sequence[str]) -> list[str] | None:
        """Return positional operands after the optional ``run`` command."""
        if not self.matches(argv):
            return None
        arguments = list(argv[1:])
        if arguments and arguments[0] == "run":
            arguments = arguments[1:]
        operands: list[str] = []
        skip_value = False
        for argument in arguments:
            if skip_value:
                skip_value = False
            elif argument.startswith("-"):
                skip_value = argument in _VALUE_OPTIONS
            else:
                operands.append(argument)
        return operands

    def is_broad(self, argv: Sequence[str], *, worktree: Path | None) -> bool:
        """Return whether a Vitest command has no file operand."""
        ops = self.operands(argv)
        return ops is not None and not ops

    def mirror_targets(self, changed: Sequence[str], *, worktree: Path, settings: Mapping[str, str]) -> list[str]:
        """Return existing sibling Vitest files for changed UI source files."""
        cwd = self._contained_cwd(worktree, settings)
        targets: set[str] = set()
        for changed_path in changed:
            try:
                relative = (worktree / changed_path).resolve().relative_to(cwd)
            except ValueError:
                continue
            if relative.name.endswith(_TEST_SUFFIXES):
                continue

            source_suffix = next((suffix for suffix in _SOURCE_SUFFIXES if relative.name.endswith(suffix)), None)
            if source_suffix is None:
                continue
            stem = relative.name[: -len(source_suffix)]
            for test_suffix in _TEST_SUFFIXES:
                candidate = relative.with_name(f"{stem}{test_suffix}")
                if (cwd / candidate).is_file():
                    targets.add(candidate.as_posix())
        return sorted(targets)

    def distribution_of(self, target: str, *, settings: Mapping[str, str]) -> str:
        """Return the configured distribution name for a Vitest target."""
        return settings.get("distribution", "admin-ui")

    def invocation(
        self,
        targets: Sequence[TestTarget],
        *,
        distribution: str,
        worktree: Path,
        settings: Mapping[str, str],
        policy: ScopePolicy,
        report_path: str,
    ) -> Invocation:
        """Build the deterministic scoped Vitest invocation."""
        cwd = self._contained_cwd(worktree, settings)
        paths = sorted({target.path for target in targets})
        executable = cwd / "node_modules" / ".bin" / "vitest"
        argv = (str(executable), "run", "--reporter=junit", f"--outputFile={report_path}", *paths)
        root = Path(worktree).resolve()
        resolved = executable.resolve()
        if root not in resolved.parents:
            reason = (
                f"vitest: refusing to run {executable}: it resolves to {resolved}, outside the worktree. "
                "Install dependencies inside the worktree instead of linking them."
            )
            argv = ("/bin/sh", "-c", _REFUSAL_SCRIPT, "vitest-refused", reason)
        elif (cwd / "pnpm-lock.yaml").is_file() and not executable.exists():
            argv = ("/bin/sh", "-c", _INSTALL_SCRIPT, *argv)
        return Invocation(
            distribution=distribution,
            argv=argv,
            targets=tuple(targets),
            runner=self.kind,
            cwd=settings["cwd"],
            report_path=report_path,
            report_format=self.report_format,
        )

    def parse_report(
        self,
        *,
        report_path: Path | None,
        exit_code: int,
        stdout: str,
        stderr: str,
        duration_s: float,
        timed_out: bool,
        suite: str,
    ) -> RunReport:
        """Parse a Vitest JUnit report, failing red when no report is available."""
        launch_output = "\n".join(part.strip() for part in (stderr, stdout) if part.strip())
        report_missing = report_path is None or not report_path.exists()
        if not timed_out and exit_code == 127 and report_missing and launch_output:
            missing_path = str(report_path) if report_path is not None else "<not configured>"
            diagnostic = (
                "Vitest could not start from the configured worktree; "
                f"the expected JUnit report was not created at {missing_path}. Runner output:\n"
                f"{_bounded_diagnostic(launch_output)}"
            )
            return RunReport(
                self.kind,
                suite,
                0,
                0,
                0,
                0,
                0,
                duration_s,
                exit_code,
                "environment_error",
                diagnostic=diagnostic,
            )
        if report_path is None:
            status = "timed_out" if timed_out else "no_report"
            return RunReport(self.kind, suite, 0, 0, 0, 0, 0, duration_s, exit_code, status)
        return parse_junit_report(
            report_path,
            runner=self.kind,
            suite=suite,
            exit_code=exit_code,
            duration_s=duration_s,
            timed_out=timed_out,
        )

    def validate_settings(self, settings: Mapping[str, str], *, worktree: Path) -> list[str]:
        """Validate that the configured UI directory contains ``package.json``."""
        cwd = settings.get("cwd")
        if not cwd:
            return ["vitest: cwd is required"]
        try:
            self._contained_cwd(worktree, settings)
        except ValueError:
            return ["vitest: cwd must stay inside the worktree"]
        if not (worktree / cwd / "package.json").is_file():
            return [f"vitest: package.json not found in cwd {cwd!r}"]
        return []


ADAPTER = VitestAdapter()
