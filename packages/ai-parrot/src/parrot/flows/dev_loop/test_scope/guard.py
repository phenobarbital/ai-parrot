"""Over-broad pytest guard for sdd-coder attempts (FEAT-563, spec Module 3)."""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from .context import read_attempt_context
from .contract import parse_validation_commands
from .datatypes import ScopePlan
from .runners.base import RunnerAdapter
from .runners.registry import RunnerRegistry, load_registry
from .select import changed_files, plan_tests

BLOCK_MESSAGE: str = (
    "no scoped tests for this attempt — add test paths to the task's `## Validation Commands` "
    "or run a specific test file"
)
VERDICT_ARGV: tuple[str, ...] = ("python", "scripts/sdd/select_tests.py", "--tier", "task", "--run", "--verdict")
_ALLOW_SEPARATORS: frozenset[str] = frozenset({"&&", "||", ";", "|"})
_ACTIVATE_COMMANDS: frozenset[str] = frozenset({"source", "."})
_OUTPUT_FILTERS: frozenset[str] = frozenset({"tail", "head"})


@dataclass(frozen=True)
class GuardOutcome:
    """Guard decision for one command."""

    action: str  # "allow" | "verdict" | "block"
    argvs: tuple[tuple[str, ...], ...] = ()
    message: str = ""


def _runner_for(argv: Sequence[str], *, worktree: Path) -> RunnerAdapter | None:
    """Return the registered runner for ``argv``, or None when registry loading fails.

    The registry comes from the attempt's base ref, never the seat-writable working tree: without an
    attempt context only the built-in runners are used and no TOML is read.
    """
    ctx = read_attempt_context(worktree)
    try:
        registry = load_registry(worktree, ref=ctx.base_ref) if ctx is not None else RunnerRegistry({}, {})
        return registry.adapter_for_argv(argv)
    except ValueError:
        return None


def _task_plan(worktree: Path) -> ScopePlan | None:
    """Task-tier plan for the active attempt, or None when no attempt context exists."""
    ctx = read_attempt_context(worktree)
    if ctx is None:
        return None
    try:
        task_text = (worktree / ctx.task_file).read_text(encoding="utf-8")
    except OSError:
        task_text = ""
    declared = parse_validation_commands(task_text) if task_text else []
    try:
        registry = load_registry(worktree, ref=ctx.base_ref)
    except ValueError:
        return None
    return plan_tests(
        worktree=worktree,
        registry=registry,
        changed_files=changed_files(worktree, ctx.base_ref),
        tier="task",
        declared=declared,
    )


def guard_argv(argv: Sequence[str], *, worktree: Path) -> GuardOutcome:
    """Return a task-tier validation verdict for a broad registered runner command."""
    try:
        runner = _runner_for(argv, worktree=worktree)
        if runner is None or not runner.is_broad(argv, worktree=worktree):
            return GuardOutcome(action="allow")
        plan = _task_plan(worktree)
        if plan is None:
            return GuardOutcome(action="allow")
        if not plan.invocations:
            return GuardOutcome(action="block", message=BLOCK_MESSAGE)
        return GuardOutcome(
            action="verdict",
            argvs=((*VERDICT_ARGV, "--worktree", str(worktree)),),
            message=f"`{shlex.join(argv)}` runs through the validation verdict (tier=task)",
        )
    except Exception:  # noqa: BLE001 — a broken guard must never break a seat
        return GuardOutcome(action="allow")


def _drop_stderr_merge(tokens: Sequence[str]) -> list[str]:
    """Remove each ``2>&1`` that ends the command or precedes a pipe; leave any other redirection in place."""
    kept: list[str] = []
    index = 0
    while index < len(tokens):
        following = tokens[index + 3 : index + 4]
        if list(tokens[index : index + 3]) == ["2", ">&", "1"] and (not following or following[0] == "|"):
            index += 3
            continue
        kept.append(tokens[index])
        index += 1
    return kept


def _lone_runner_argv(
    segments: Sequence[Sequence[str]], separators: Sequence[str], *, worktree: Path
) -> tuple[list[str], str] | None:
    """Peel the wrappers a native coder puts around one command.

    Accepts, in this order and each at most once: ``cd <worktree root> &&``, ``source <…>/bin/activate &&`` and a
    final ``| tail`` or ``| head``. A ``cd`` elsewhere would change what the operands mean, so it is not peeled.

    Args:
        segments: The command split at its separators.
        separators: The separators between the segments.
        worktree: The attempt's worktree root.

    Returns:
        The remaining argv and the activation prefix to keep in a rewrite (empty, or ``source <path> && ``),
        or None when the command is a real compound.
    """
    rest = [list(segment) for segment in segments]
    joints = list(separators)
    activation = ""
    if joints and joints[0] == "&&" and len(rest[0]) == 2 and rest[0][0] == "cd":
        target = Path(rest[0][1])
        if not target.is_absolute() or target.resolve() != worktree.resolve():
            return None
        rest.pop(0)
        joints.pop(0)
    if joints and joints[0] == "&&" and len(rest[0]) == 2 and rest[0][0] in _ACTIVATE_COMMANDS:
        script = rest[0][1]
        # A path the shell would expand (`~`, `$VAR`) cannot be re-quoted without changing it.
        if not script.endswith("bin/activate") or shlex.quote(script) != script:
            return None
        activation = f"{shlex.join(rest[0])} && "
        rest.pop(0)
        joints.pop(0)
    if joints == ["|"] and rest[1] and rest[1][0] in _OUTPUT_FILTERS:
        rest.pop()
        joints.pop()
    return None if joints else (rest[0], activation)


def guard_bash(command: str, *, worktree: Path) -> tuple[GuardOutcome, str | None]:
    """Return a verdict command for one broad runner command, bare or wrapped; real compounds remain allowed."""
    try:
        if "$(" in command or "`" in command or "<<" in command:
            return GuardOutcome(action="allow", message="compound command outside the supported subset"), None

        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = _drop_stderr_merge(list(lexer))
        except ValueError:
            return GuardOutcome(action="allow", message="could not parse the command"), None

        punctuation = set(lexer.punctuation_chars)
        segments: list[list[str]] = [[]]
        separators: list[str] = []
        for token in tokens:
            if token in _ALLOW_SEPARATORS:
                separators.append(token)
                segments.append([])
            elif set(token) and set(token) <= punctuation:
                # a punctuation construct outside the supported separator subset
                # (redirection, subshell parens, background `&`, …)
                return GuardOutcome(action="allow", message="compound command outside the supported subset"), None
            else:
                segments[-1].append(token)

        lone = _lone_runner_argv(segments, separators, worktree=worktree)
        if lone is None:
            return GuardOutcome(action="allow"), None
        argv, activation = lone
        runner = _runner_for(argv, worktree=worktree)
        if runner is None or not runner.is_broad(argv, worktree=worktree):
            return GuardOutcome(action="allow"), None

        plan = _task_plan(worktree)
        if plan is None:
            return GuardOutcome(action="allow"), None
        if not plan.invocations:
            return GuardOutcome(action="block", message=BLOCK_MESSAGE), None

        verdict_argv = (*VERDICT_ARGV, "--worktree", str(worktree))
        # `select_tests.py` imports parrot, so the interpreter the coder activated must stay active.
        rewritten = f"cd {shlex.quote(str(worktree))} && {activation}{shlex.join(verdict_argv)}"
        return (
            GuardOutcome(
                action="verdict", argvs=(verdict_argv,), message="runner command uses validation verdict (tier=task)"
            ),
            rewritten,
        )
    except Exception:  # noqa: BLE001 — a broken guard must never break a seat
        return GuardOutcome(action="allow"), None
