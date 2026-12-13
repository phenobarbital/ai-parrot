"""Runner for spec-scoped ``parrot sdd techwiki check`` commands. Stdlib only."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from ..datatypes import Invocation, RunReport, TestTarget
from ..policy import TIERS, ScopePolicy
from .base import EXCERPT_MAX_LINES


def _options(argv: Sequence[str]) -> dict[str, str]:
    """Parse the check command's options without silently dropping unsupported arguments."""
    options: dict[str, str] = {}
    rest = iter(argv[4:])
    for token in rest:
        if token == "--json":
            continue
        key, separator, value = token.partition("=")
        if key not in {"--spec", "--root"} or key in options:
            raise ValueError(f"parrot-techwiki: unsupported or repeated option: {key}")
        if not separator:
            value = next(rest, "")
        if not value or value.startswith("-"):
            raise ValueError(f"parrot-techwiki: {key} requires a value")
        options[key] = value
    return options


class TechwikiAdapter:
    """Run one documentation check per spec, preserving the CLI's advisory policy."""

    kind: str = "parrot-techwiki"
    binaries: tuple[str, ...] = ("parrot",)
    default_tiers: frozenset[str] = frozenset(TIERS)
    report_format: str = "exit-code"

    def matches(self, argv: Sequence[str]) -> bool:
        """Recognize only the documentation check, never other SDD commands."""
        return len(argv) >= 4 and Path(argv[0]).name == "parrot" and tuple(argv[1:4]) == ("sdd", "techwiki", "check")

    def operands(self, argv: Sequence[str]) -> list[str] | None:
        """Return the declared spec, or no operands for an invalid check command."""
        if not self.matches(argv):
            return None
        try:
            spec = _options(argv).get("--spec")
        except ValueError:
            return []
        return [spec] if spec else []

    def is_broad(self, argv: Sequence[str], *, worktree: Path | None) -> bool:
        """Reject unscoped checks and roots that the planner cannot preserve."""
        if not self.operands(argv):
            return True
        root = Path(_options(argv).get("--root", "."))
        if worktree is None:
            return root != Path(".")
        return (worktree / root).resolve() != worktree.resolve()

    def mirror_targets(self, changed: Sequence[str], *, worktree: Path, settings: Mapping[str, str]) -> list[str]:
        """Select documentation checks only through explicit spec targets."""
        return []

    def distribution_of(self, target: str, *, settings: Mapping[str, str]) -> str:
        """Group by the entire spec path so multiple specs never collapse into one check."""
        if not target:
            raise ValueError("parrot-techwiki requires an explicit spec target")
        return target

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
        """Build a JSON-producing check against the active worktree and exactly one spec."""
        specs = {target.path for target in targets if target.path}
        if len(specs) != 1:
            raise ValueError("parrot-techwiki requires exactly one spec per invocation")
        return Invocation(
            distribution=distribution,
            argv=("parrot", "sdd", "techwiki", "check", "--spec", specs.pop(), "--root", ".", "--json"),
            targets=tuple(targets),
            runner=self.kind,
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
        """Read the CLI JSON from stdout; warnings remain advisory, malformed evidence fails."""
        node = f"{suite}::techwiki"
        status = "ok"
        outcome = "passed"
        detail = ""
        if timed_out:
            status, outcome, detail = "timed_out", "error", "Documentation check timed out"
        else:
            try:
                payload = json.loads(stdout)
                if not isinstance(payload, dict) or payload.get("status") not in {
                    "ok",
                    "warning",
                    "skipped",
                    "invalid",
                }:
                    raise ValueError("missing or unknown documentation status")
                if payload.get("policy") not in {"required", "none", "unset", "invalid"}:
                    raise ValueError("missing or unknown documentation policy")
                for key in ("present", "missing", "empty", "reason_codes"):
                    values = payload.get(key)
                    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
                        raise ValueError(f"invalid documentation field: {key}")
                if exit_code or payload["status"] == "invalid":
                    status, outcome = "failed", "error"
                    detail = "; ".join(payload["reason_codes"]) or f"Documentation check exited {exit_code}"
                elif payload["status"] == "skipped":
                    outcome = "skipped"
            except (ValueError, TypeError) as exc:
                status, outcome = "no_report", "error"
                detail = f"Invalid documentation check report: {exc}"
        failure_text = {}
        if outcome == "error":
            failure_text[node] = "\n".join(f"{detail}\n{stderr}".strip().splitlines()[:EXCERPT_MAX_LINES])
        return RunReport(
            runner=self.kind,
            suite=suite,
            tests=1,
            passed=int(outcome == "passed"),
            failed=0,
            errors=int(outcome == "error"),
            skipped=int(outcome == "skipped"),
            duration_s=duration_s,
            exit_code=exit_code,
            status=status,
            nodes=((node, outcome),),
            failure_text=failure_text,
        )

    def validate_settings(self, settings: Mapping[str, str], *, worktree: Path) -> list[str]:
        """Allow standard runner settings; the spec must be an explicit target."""
        return [
            f"parrot-techwiki: unsupported setting: {key}"
            for key in sorted(settings)
            if key not in {"tiers", "timeout_s"}
        ]


ADAPTER = TechwikiAdapter()
