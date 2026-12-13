"""The three model arms of the coder-seat comparison (FEAT-964)."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel

from benchmarks.coder_seat_compare.models import ArmRun

CODEX_MODEL = "gpt-5.6-luna"
AGY_MODEL = "gemini-4-hydrogen"
ERGO_MODEL = "us.amazon.ergo-1.0"
# Output budget per Ergo turn: 8,192 ran out on the first edit turn (2026-12-05 and 2026-12-07 runs).
ERGO_MAX_TOKENS = 32_768
ARM_TIMEOUT_S = 900.0
_DRAIN_TIMEOUT_S = 10.0
# Captured before `import parrot`: navconfig loads project env files (secrets) into os.environ.
_BASE_ENV = dict(os.environ)

_ARM_PROMPT = "Read TASK.md in the current directory and do what it says."
_PROVIDERS = {
    "ergo": ("aws.bedrock", ERGO_MODEL),
    "codex": ("openai", CODEX_MODEL),
    "agy": ("gemini", AGY_MODEL),
}
_INPUT_TOKEN_KEYS = ("input_tokens", "prompt_tokens", "inputTokens", "promptTokenCount")
_OUTPUT_TOKEN_KEYS = ("output_tokens", "completion_tokens", "outputTokens", "candidatesTokenCount")


class _ErgoBrief(BaseModel):
    """The task prompt sent through the production Ergo seat loop."""

    task: str


class _ErgoOutput(BaseModel):
    """Minimal structured response required from the Ergo seat loop."""

    summary: str


class _UsageHost:
    """Session host that only keeps the dispatcher's terminal attempt telemetry."""

    def __init__(self) -> None:
        self.telemetry: Any = None

    def apply(self, action: Any) -> None:
        """Ignore session-state actions."""

    def on_attempt_telemetry(self, telemetry: Any) -> None:
        """Keep the telemetry of the finished attempt."""
        self.telemetry = telemetry


def _is_under(path: Path, base: Path) -> bool:
    """Return whether *path* resolves to a location inside *base*."""
    return path.resolve().is_relative_to(base.resolve())


def codex_argv(workdir: Path, prompt: str) -> list[str]:
    """Build the Codex command for workspace-write mode inside *workdir*."""
    return [
        "codex",
        "exec",
        "--ephemeral",
        "--skip-git-repo-check",
        "--sandbox",
        "workspace-write",
        "--cd",
        str(workdir),
        "-m",
        CODEX_MODEL,
        "--ignore-user-config",
        "--json",
        prompt,
    ]


def agy_argv(prompt: str) -> list[str]:
    """Build the agy print-mode command used by ``GoogleCodingDispatcher``."""
    return [
        "agy",
        "--print",
        prompt,
        "--output-format",
        "stream-json",
        "--model",
        AGY_MODEL,
        "--dangerously-skip-permissions",
    ]


def _cost(arm: str, input_tokens: Optional[int], output_tokens: Optional[int]) -> Optional[float]:
    """Return USD cost, or ``None`` when usage or the price row is unknown."""
    if input_tokens is None or output_tokens is None or arm not in _PROVIDERS:
        return None
    from parrot.observability.cost.calculator import CostCalculator

    provider, model = _PROVIDERS[arm]
    return CostCalculator().cost_usd(
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def _first_integer(value: dict[str, Any], keys: tuple[str, ...]) -> Optional[int]:
    """Return the first non-negative integer stored under one of *keys*."""
    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, int) and not isinstance(candidate, bool) and candidate >= 0:
            return candidate
    return None


def _usage_from_event(event: Any) -> tuple[Optional[int], Optional[int]]:
    """Extract one usage observation from a CLI JSON event, if present."""
    if isinstance(event, str):
        try:
            event = json.loads(event)
        except ValueError:
            return None, None
    if not isinstance(event, dict):
        return None, None
    for key in ("usage", "total_token_usage", "usage_metadata", "usageMetadata"):
        usage = event.get(key)
        if isinstance(usage, dict):
            return _first_integer(usage, _INPUT_TOKEN_KEYS), _first_integer(usage, _OUTPUT_TOKEN_KEYS)
    for key, nested in event.items():
        if key in {"item", "items"}:
            continue
        input_tokens, output_tokens = _usage_from_event(nested)
        if input_tokens is not None or output_tokens is not None:
            return input_tokens, output_tokens
    return None, None


def _turns_from_event(event: Any) -> Optional[int]:
    """Return an explicit turn count, or one for a completed-turn event."""
    if not isinstance(event, dict):
        return None
    for key in ("turns", "num_turns"):
        value = event.get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
    result = event.get("result")
    if isinstance(result, str):
        try:
            result = json.loads(result)
        except ValueError:
            result = None
    explicit = _turns_from_event(result)
    if explicit is not None:
        return explicit
    if event.get("type") == "turn.completed":
        return 1
    return None


def _parse_usage(stdout: bytes) -> tuple[Optional[int], Optional[int], Optional[int]]:
    """Aggregate token and turn observations from a JSON-lines CLI stream.

    A terminal ``result`` event with usage (agy) is already the run total and wins; adding it to the
    per-step observations would count every token twice.
    """
    input_total = 0
    output_total = 0
    turns_total = 0
    saw_input = False
    saw_output = False
    saw_turns = False
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        input_tokens, output_tokens = _usage_from_event(event)
        if isinstance(event, dict) and event.get("event") == "result" and input_tokens is not None:
            return input_tokens, output_tokens, _turns_from_event(event)
        if input_tokens is not None:
            input_total += input_tokens
            saw_input = True
        if output_tokens is not None:
            output_total += output_tokens
            saw_output = True
        event_turns = _turns_from_event(event)
        if event_turns is not None:
            turns_total += event_turns
            saw_turns = True
    return (
        input_total if saw_input else None,
        output_total if saw_output else None,
        turns_total if saw_turns else None,
    )


def _kill_group(process: asyncio.subprocess.Process) -> None:
    """Kill the arm's whole process group, so descendants cannot outlive the timeout."""
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


async def run_cli_arm(arm: str, argv: list[str], workdir: Path) -> ArmRun:
    """Run one CLI arm without a shell and capture failures, logs, usage, and elapsed time."""
    started = time.monotonic()
    stdout = b""
    stderr = b""
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(workdir),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            env=_BASE_ENV,
        )
    except OSError as exc:
        (workdir.parent / f"{arm}.stdout.log").write_bytes(stdout)
        (workdir.parent / f"{arm}.stderr.log").write_bytes(stderr)
        return ArmRun(
            arm=arm,
            model=_PROVIDERS[arm][1],
            launched=False,
            failure_reason=f"{type(exc).__name__}: {str(exc)[:300]}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )

    failure_reason: Optional[str] = None
    try:
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=ARM_TIMEOUT_S)
    except TimeoutError:
        _kill_group(process)
        try:
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=_DRAIN_TIMEOUT_S)
        except TimeoutError:
            pass  # a detached descendant still holds the pipes; give up on its output
        failure_reason = f"timed out after {ARM_TIMEOUT_S:g} seconds"
    except asyncio.CancelledError:
        _kill_group(process)
        raise
    else:
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip()[:300]
            suffix = f": {detail}" if detail else ""
            failure_reason = f"exit code {process.returncode}{suffix}"

    (workdir.parent / f"{arm}.stdout.log").write_bytes(stdout)
    (workdir.parent / f"{arm}.stderr.log").write_bytes(stderr)
    input_tokens, output_tokens, turns = _parse_usage(stdout)
    return ArmRun(
        arm=arm,
        model=_PROVIDERS[arm][1],
        launched=True,
        failure_reason=failure_reason,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        turns=turns,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=_cost(arm, input_tokens, output_tokens),
    )


async def run_ergo_arm(workdir: Path, prompt: str, max_tokens: int = ERGO_MAX_TOKENS) -> ArmRun:
    """Run the task through the production ``NovaCodeDispatcher`` seat loop.

    Args:
        workdir: The arm's materialized task directory (under ``WORKTREE_BASE_PATH``).
        prompt: The task prompt sent to the seat.
        max_tokens: Output budget per model turn. Ergo reasons inside this budget; the seat
            profile accepts at most 32768.

    Returns:
        The arm's run record.
    """
    started = time.monotonic()
    try:
        from parrot import conf
        from parrot.flows.dev_loop.dispatchers import NovaCodeDispatcher
        from parrot.flows.dev_loop.models import NovaCodeDispatchProfile
    except Exception as exc:  # noqa: BLE001 - an unavailable seat is a reportable arm failure
        return ArmRun(
            arm="ergo",
            model=ERGO_MODEL,
            launched=False,
            failure_reason=f"{type(exc).__name__}: {str(exc)[:300]}",
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )

    base = Path(conf.WORKTREE_BASE_PATH)
    if not _is_under(workdir, base):
        return ArmRun(
            arm="ergo",
            model=ERGO_MODEL,
            launched=False,
            failure_reason=(
                f"workdir {workdir} is not under WORKTREE_BASE_PATH={base}; " "export it before importing parrot"
            ),
            elapsed_ms=int((time.monotonic() - started) * 1000),
        )

    launched = False
    host = _UsageHost()
    try:
        dispatcher = NovaCodeDispatcher(
            max_concurrent=1,
            redis_url="redis://localhost:6379/15",
            stream_ttl_seconds=600,
        )
        profile = NovaCodeDispatchProfile(
            subagent="sdd-coder",  # as the sdd-coder engine does; the profile default is the orchestrator
            model=ERGO_MODEL,
            max_tokens=max_tokens,
            timeout_seconds=int(ARM_TIMEOUT_S),
        )
        launched = True
        await dispatcher.dispatch(
            brief=_ErgoBrief(task=prompt),
            profile=profile,
            output_model=_ErgoOutput,
            run_id=f"coder-compare-{uuid.uuid4().hex[:8]}",
            node_id="development.ergo",  # NodeId is a closed Literal; the suffix is the seat
            cwd=str(workdir),
            session_host=host,
        )
    except Exception as exc:  # noqa: BLE001 - an arm failure belongs in the comparison report
        failure_reason = f"{type(exc).__name__}: {str(exc)[:300]}"
    else:
        failure_reason = None
    telemetry = host.telemetry
    # A subtotal over turns with unreported usage would understate the arm: report unknown instead.
    complete = telemetry is not None and not telemetry.turns_with_unknown_usage
    input_tokens = telemetry.provider_input_tokens if complete else None
    output_tokens = telemetry.provider_output_tokens if complete else None
    return ArmRun(
        arm="ergo",
        model=ERGO_MODEL,
        launched=launched,
        failure_reason=failure_reason,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        turns=telemetry.turns if telemetry is not None else None,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=_cost("ergo", input_tokens, output_tokens),
    )
