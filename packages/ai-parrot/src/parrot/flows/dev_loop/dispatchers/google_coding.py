"""GoogleCodingDispatcher — orchestration glue between AgentsFlow and the
Google Antigravity CLI console (``agy``) in headless mode.

Mirrors the public ``dispatch`` contract of :class:`ClaudeCodeDispatcher`,
:class:`CodexCodeDispatcher`, and :class:`GeminiCodeDispatcher` so
Development can choose Antigravity as a coding-agent backend without
changing the dev-loop graph.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import re
import shutil
import sys
import tempfile
import time
import uuid
from collections.abc import Mapping
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Type

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parrot import conf
from parrot.core.events.lifecycle import TraceContext
from parrot.core.events.lifecycle.events.client import AfterClientCallEvent
from parrot.flows.dev_loop._subagent_defs import (
    CONVENTIONS_PREAMBLE,
    load_project_conventions,
    load_subagent_definition,
)
from parrot.flows.dev_loop.dispatchers._shared import (
    T,
    _DISPATCH_LABELS_CTX,
    _SESSION_HOST_CTX,
    _apply_to_session_host,
    bind_labels,
    normalize_payload,
    summarize_tool_input,
    DispatchExecutionError,
    DispatchOutputValidationError,
)
from parrot.flows.dev_loop.dispatchers.agy_usage import AgyUsageCodec
from parrot.flows.dev_loop.dispatchers.gemini import GeminiCodeDispatcher
from parrot.flows.dev_loop.experience import ExperienceInterceptor
from parrot.flows.dev_loop.models import (
    ClaudeCodeDispatchProfile,
    CodexCodeDispatchProfile,
    DispatchEvent,
    DispatchLabels,
    GeminiCodeDispatchProfile,
    GoogleCodingDispatchProfile,
)
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.session_state import SessionHost
from parrot.knowledge.wiki.experience.fastpath import agy_exit_code, redact
from parrot.knowledge.wiki.experience.models import CommandOutcome
from parrot.observability.context import usage_attribution

# agy's ``--sandbox`` can only read its workspace (the dispatch ``cwd``), so the
# ``--json-schema`` file must live inside it. The directory carries its own
# ``.gitignore`` (``*``) so the file never shows up in — or gets committed from —
# the worktree, whatever repository it belongs to.
_SCHEMA_DIR_PREFIX = ".dev_loop_agy_"
_SCHEMA_DIR_GITIGNORE = ".gitignore"

# agy >= 1.5.8 reports each tool call as ``step_update`` events with
# ``step_type: "tool"`` (``ACTIVE`` then ``DONE``, one ``step_index``); a
# ``run_command`` exit code exists only as text inside ``tool_info.output``.
_AGY_EXIT_CODE_RE = re.compile(r"Command exited with code (-?\d+)\.")
_AGY_COMMAND_OUTPUT_MARKER = "Command output:"
# agy parameter keys renamed to the shapes ``summarize_tool_input`` recognises.
_AGY_PARAM_ALIASES: Dict[str, str] = {"CommandLine": "command", "Path": "path"}


class AgyToolStep(BaseModel):
    """One agy ``step_update`` tool step (``step_type: "tool"``, agy >= 1.5.8).

    A tool call arrives twice with the same ``step_index``: ``ACTIVE`` (name and
    parameters only), then ``DONE`` (adds ``tool_info.output`` when the tool ran;
    a command agy refused has no output).

    Attributes:
        step_index: The step index shared by the ``ACTIVE`` and ``DONE`` updates.
        state: The step state as agy sent it (``"ACTIVE"`` / ``"DONE"`` observed).
        name: The tool name, e.g. ``run_command`` or ``read_file``.
        parameters: The tool parameters as agy sent them (``CommandLine``, ``Path``, ...).
        output: ``tool_info.output``; ``None`` when absent.
        exit_code: Parsed from ``Command exited with code N.`` in ``output``;
            ``None`` when the output carries no exit code.
        command_output: The text after ``Command output:`` in ``output``, stripped;
            ``None`` when the marker is absent. Locale-dependent.
    """

    model_config = ConfigDict(frozen=True)

    step_index: Optional[int] = None
    state: str = ""
    name: str = ""
    parameters: Dict[str, Any] = Field(default_factory=dict)
    output: Optional[str] = None
    exit_code: Optional[int] = None
    command_output: Optional[str] = None

    @property
    def command(self) -> Optional[str]:
        """The ``run_command`` command line, or ``None`` for any other tool."""
        value = self.parameters.get("CommandLine")
        return str(value) if value else None

    @property
    def done(self) -> bool:
        """Whether this is the step's terminal ``DONE`` update."""
        return self.state == "DONE"

    @property
    def is_error(self) -> Optional[bool]:
        """``True`` for a non-zero exit code, ``None`` when no exit code was reported."""
        if self.exit_code is None:
            return None
        return self.exit_code != 0


def parse_agy_tool_step(step_update: Any) -> Optional[AgyToolStep]:
    """Parse one agy ``step_update`` payload into an :class:`AgyToolStep`.

    Shared by the dispatcher's event mapping and by any consumer of agy
    stream-json command outcomes. Never raises.

    Args:
        step_update: The ``event["step_update"]`` value of an agy stream-json event.

    Returns:
        The parsed step when ``step_update`` is a dict with ``step_type == "tool"``;
        ``None`` for any other step or an unparseable payload.
    """
    try:
        if not isinstance(step_update, dict) or step_update.get("step_type") != "tool":
            return None
        tool_info = step_update.get("tool_info")
        if not isinstance(tool_info, dict):
            tool_info = {}
        name = tool_info.get("name") or step_update.get("tool_name") or ""
        parameters = tool_info.get("parameters")
        raw_output = tool_info.get("output")
        output = None if raw_output is None else str(raw_output)
        exit_code: Optional[int] = None
        command_output: Optional[str] = None
        if output is not None:
            match = _AGY_EXIT_CODE_RE.search(output)
            if match:
                exit_code = int(match.group(1))
            _, marker, rest = output.partition(_AGY_COMMAND_OUTPUT_MARKER)
            if marker:
                command_output = rest.strip()
        step_index = step_update.get("step_index")
        return AgyToolStep(
            step_index=step_index if isinstance(step_index, int) else None,
            state=str(step_update.get("state") or ""),
            name=str(name),
            parameters=dict(parameters) if isinstance(parameters, dict) else {},
            output=output,
            exit_code=exit_code,
            command_output=command_output,
        )
    except Exception:  # noqa: BLE001 - telemetry must never break a dispatch
        return None


def _experience_outcome(event: Mapping[str, Any], *, conversation_id: str) -> CommandOutcome | None:
    """Convert a terminal agy tool step into a command outcome via the shared parser.

    Args:
        event: One agy stream-json event carrying a ``step_update``.
        conversation_id: The agy conversation identity used in the observation id.

    Returns:
        The outcome for a ``DONE`` ``run_command`` step with a command and step index;
        ``None`` for anything else. ``ok`` is ``None`` when the output header carries no
        exit code (the parser's ``exit_code`` is deliberately not trusted).
    """
    step = parse_agy_tool_step(event.get("step_update"))
    if step is None or not step.done or step.name != "run_command":
        return None
    if step.step_index is None or not step.command:
        return None
    code = agy_exit_code(step.output or "")
    return CommandOutcome(
        command=step.command,
        ok=None if code is None else code == 0,
        error=redact(step.command_output or "")[:400],
        observation_id=f"{conversation_id}:{step.step_index}",
    )


class _AgyExperienceCollector:
    """Per-attempt collector of agy command outcomes for fallback replay.

    Deduplicates repeated ``DONE`` updates by ``step_index`` and holds outcomes
    until the stream reveals the agy conversation identity, so an observation id
    is never invented from anything else.
    """

    def __init__(self) -> None:
        self.conversation_id: Optional[str] = None
        self.outcomes: List[CommandOutcome] = []
        self._seen: set[int] = set()
        self._pending: Dict[int, Mapping[str, Any]] = {}

    def observe(self, event: Any) -> None:
        """Record one stream event. Never raises."""
        try:
            self._observe(event)
        except Exception:  # noqa: BLE001 - experience capture must never break a dispatch
            logging.getLogger(__name__).debug("agy experience capture failed", exc_info=True)

    def _observe(self, event: Any) -> None:
        if not isinstance(event, dict):
            return
        self._learn_conversation(event)
        su = event.get("step_update")
        if (event.get("type") or event.get("event")) != "step_update" or not isinstance(su, dict):
            return
        step = parse_agy_tool_step(su)
        if step is None or not step.done or step.name != "run_command":
            return
        if step.step_index is None or not step.command or step.step_index in self._seen:
            return
        self._seen.add(step.step_index)
        self._pending[step.step_index] = event
        self._flush()

    def _learn_conversation(self, event: Dict[str, Any]) -> None:
        if self.conversation_id:
            return
        sources: List[Any] = [event, event.get("step_update"), event.get("result"), event.get("init")]
        for source in sources:
            if not isinstance(source, dict):
                continue
            for key in ("conversation_id", "conversationId"):
                value = source.get(key)
                if isinstance(value, str) and value:
                    self.conversation_id = value
                    self._flush()
                    return

    def _flush(self) -> None:
        if not self.conversation_id:
            return
        pending, self._pending = self._pending, {}
        for index in sorted(pending):
            outcome = _experience_outcome(pending[index], conversation_id=self.conversation_id)
            if outcome is not None:
                self.outcomes.append(outcome)

    def finish(self) -> List[CommandOutcome]:
        """Return collected outcomes, discarding any whose conversation was never identified."""
        self._flush()
        if self._pending:
            logging.getLogger(__name__).debug(
                "dropping %d agy command outcome(s): conversation identity never reported", len(self._pending)
            )
            self._pending = {}
        return list(self.outcomes)


class GoogleCodingDispatcher:
    """Thin orchestration class over ``agy --print ... --output-format stream-json``.

    The class mirrors the public ``dispatch`` contract of
    :class:`ClaudeCodeDispatcher`, :class:`CodexCodeDispatcher`, and
    :class:`GeminiCodeDispatcher` so Development can choose a Google
    Antigravity CLI console in headless mode as a coding-agent backend
    without changing the dev-loop graph.
    """

    def __init__(
        self,
        *,
        max_concurrent: int,
        redis_url: str,
        stream_ttl_seconds: int,
        agy_bin: str = "agy",
    ) -> None:
        if max_concurrent < 1:
            raise ValueError("max_concurrent must be >= 1")
        self.logger = logging.getLogger(__name__)
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._redis_url = redis_url
        self.stream_ttl_seconds = stream_ttl_seconds
        self.agy_bin = agy_bin
        self._redis: Any = None
        self._event_registry_resolver: Optional[Callable[[str], Optional[Any]]] = None

        resolved = shutil.which(self.agy_bin) or shutil.which("agy")
        self.resolved_bin = resolved or self.agy_bin

    async def _get_redis(self) -> Any:
        if self._redis is None:
            import redis.asyncio as aioredis

            self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._redis

    async def _publish_event(
        self,
        stream_key: str,
        *,
        kind: str,
        run_id: str,
        node_id: str,
        payload: Dict[str, Any],
    ) -> None:
        """Wrap the event in a :class:`DispatchEvent` and ``XADD`` it.

        FEAT-496 root cause 7: this method previously wrote five flat
        Redis fields (``kind``, ``run_id``, ``node_id``, ``timestamp``,
        ``payload``-as-JSON-string) instead of the single ``{"event": ...}``
        field every other dispatcher writes and
        :class:`FlowStreamMultiplexer` expects — so every ``agy`` dispatch
        event surfaced in the console as ``event_kind="flow.unknown"`` and
        never reached session state at all. This now matches
        ``ClaudeCodeDispatcher._publish_event`` exactly: the session-host
        fold happens BEFORE the Redis round-trip (an independent failure
        domain), and a Redis failure never skips it.
        """
        event = DispatchEvent(
            kind=kind,  # type: ignore[arg-type]
            ts=time.time(),
            run_id=run_id,
            node_id=node_id,
            payload=normalize_payload(kind, payload),
        )
        _apply_to_session_host(event)
        try:
            r = await self._get_redis()
            await r.xadd(stream_key, {"event": event.model_dump_json()})
            await r.expire(stream_key, self.stream_ttl_seconds)
        except Exception as exc:
            self.logger.warning("Failed to publish dispatch event to Redis: %s", exc)

    async def dispatch(
        self,
        *,
        brief: BaseModel,
        profile: Any,
        output_model: Type[T],
        run_id: str,
        node_id: str,
        cwd: str,
        session_host: Optional[SessionHost] = None,
        labels: Optional[DispatchLabels] = None,
    ) -> T:
        """Dispatch a single agy CLI session and return its parsed output."""
        stream_key = f"flow:{run_id}:dispatch:{node_id}"
        schema_path: Optional[str] = None
        process: Any = None
        _host_token = _SESSION_HOST_CTX.set(session_host)
        # FEAT-496: bind labels alongside the session host, same discipline.
        _labels_token = bind_labels(labels)
        try:
            self._enforce_cwd_under_worktree_base(cwd)

            if isinstance(
                profile,
                (ClaudeCodeDispatchProfile, CodexCodeDispatchProfile, GeminiCodeDispatchProfile),
            ):
                profile = GoogleCodingDispatchProfile(
                    subagent=getattr(profile, "subagent", "sdd-worker"),
                    model=getattr(profile, "model", "auto"),
                    timeout_seconds=getattr(profile, "timeout_seconds", 1800),
                )
            if not isinstance(profile, GoogleCodingDispatchProfile):
                raise ValueError(f"Expected GoogleCodingDispatchProfile, got {type(profile).__name__}")

            await self._publish_event(
                stream_key,
                kind="dispatch.queued",
                run_id=run_id,
                node_id=node_id,
                payload={"profile": profile.model_dump(mode="json")},
            )
        except Exception:
            _SESSION_HOST_CTX.reset(_host_token)
            _DISPATCH_LABELS_CTX.reset(_labels_token)
            raise

        async with self._semaphore:
            collector = _AgyExperienceCollector()
            codec = AgyUsageCodec()
            t0 = time.perf_counter()
            attempt_uid = f"{run_id}:{node_id}:{uuid.uuid4().hex[:12]}"
            interceptor: Optional[ExperienceInterceptor] = None
            try:
                interceptor = ExperienceInterceptor(session=attempt_uid, cwd=cwd, seat=f"agy:{node_id}")
            except Exception:  # noqa: BLE001 - experience memory is fail-open
                self.logger.debug("experience interceptor unavailable", exc_info=True)
            try:
                try:
                    self._preflight_agy(cwd, profile)
                except DispatchExecutionError as exc:
                    await self._publish_event(
                        stream_key,
                        kind="dispatch.failed",
                        run_id=run_id,
                        node_id=node_id,
                        payload={
                            "error_class": "AgyPreflightError",
                            "error_message": str(exc),
                        },
                    )
                    raise
                schema_path = self._materialize_json_schema(output_model, cwd)
                prompt = self._build_agy_prompt(profile, brief, output_model, cwd=cwd)
                command = self._build_command(
                    profile=profile,
                    schema_path=schema_path,
                    prompt=prompt,
                )

                await self._publish_event(
                    stream_key,
                    kind="dispatch.started",
                    run_id=run_id,
                    node_id=node_id,
                    payload={
                        "cwd": cwd,
                        "subagent": profile.subagent,
                        "model": profile.model,
                    },
                )

                try:
                    async with asyncio.timeout(profile.timeout_seconds):
                        process = await self._create_process(
                            command,
                            cwd=cwd,
                            env={"PARROT_EXPERIENCE_SESSION": attempt_uid},
                        )
                        stderr_task = asyncio.create_task(self._read_stream(process.stderr))
                        result_data, assistant_text = await self._stream_stdout_events(
                            process.stdout,
                            stream_key=stream_key,
                            run_id=run_id,
                            node_id=node_id,
                            experience=collector,
                            usage=codec,
                        )
                        return_code = await process.wait()
                        stderr = await stderr_task
                except FileNotFoundError as exc:
                    await self._publish_event(
                        stream_key,
                        kind="dispatch.failed",
                        run_id=run_id,
                        node_id=node_id,
                        payload={
                            "error_class": "FileNotFoundError",
                            "error_message": f"agy CLI executable {self.resolved_bin!r} was not found on PATH",
                        },
                    )
                    raise DispatchExecutionError(f"agy CLI executable {self.resolved_bin!r} was not found") from exc
                except TimeoutError as exc:
                    if process is not None:
                        process.kill()
                        await process.wait()
                    await self._publish_event(
                        stream_key,
                        kind="dispatch.failed",
                        run_id=run_id,
                        node_id=node_id,
                        payload={
                            "error_class": "TimeoutError",
                            "error_message": f"dispatch exceeded {profile.timeout_seconds}s wall-clock cap",
                        },
                    )
                    raise DispatchExecutionError(
                        f"Dispatch exceeded {profile.timeout_seconds}s wall-clock cap"
                    ) from exc

                if return_code != 0:
                    await self._publish_event(
                        stream_key,
                        kind="dispatch.failed",
                        run_id=run_id,
                        node_id=node_id,
                        payload={
                            "exit_code": return_code,
                            "stderr_tail": stderr[-4000:],
                        },
                    )
                    raise DispatchExecutionError(
                        f"agy CLI dispatch failed with exit code {return_code}: {stderr[-1000:]}"
                    )

                try:
                    result = self._parse_and_validate_result(result_data, assistant_text, output_model)
                except DispatchOutputValidationError as exc:
                    # FEAT-496 (code-review finding): a mid-stream "result"
                    # CLI event already published dispatch.completed via
                    # _publish_agy_event (below) before this final validation
                    # runs — mirror claude.py/codex.py/gemini.py's corrective
                    # dispatch.output_invalid event so session state is not
                    # left stuck reporting "completed" for a dispatch whose
                    # output actually failed validation.
                    await self._publish_event(
                        stream_key,
                        kind="dispatch.output_invalid",
                        run_id=run_id,
                        node_id=node_id,
                        payload={
                            "raw_payload": exc.raw_payload[:8000],
                            "error_message": str(exc),
                        },
                    )
                    raise

                await self._publish_event(
                    stream_key,
                    kind="dispatch.completed",
                    run_id=run_id,
                    node_id=node_id,
                    payload={"output_model": output_model.__name__},
                )
                return result
            finally:
                exc_val = sys.exc_info()[1]
                try:
                    try:
                        self._emit_attempt_telemetry(self._terminal_telemetry(codec, profile, exc_val))
                    except Exception:  # noqa: BLE001 - telemetry must never change a dispatch result
                        self.logger.warning("Failed to build attempt telemetry for run=%s", run_id, exc_info=True)
                    if process is not None:
                        await self._emit_usage_event(
                            codec,
                            run_id=run_id,
                            node_id=node_id,
                            profile=profile,
                            duration_ms=(time.perf_counter() - t0) * 1000,
                        )
                    if interceptor is not None:
                        await interceptor.replay(collector.finish())
                except Exception:  # noqa: BLE001 - replay is fail-open and must not mask the dispatch result
                    self.logger.debug("experience replay failed", exc_info=True)
                finally:
                    _SESSION_HOST_CTX.reset(_host_token)
                    _DISPATCH_LABELS_CTX.reset(_labels_token)
                    if schema_path:
                        self._cleanup_json_schema(schema_path)

    def _build_command(
        self,
        *,
        profile: GoogleCodingDispatchProfile,
        schema_path: str,
        prompt: str,
    ) -> List[str]:
        """Build the ``agy --print ...`` command line."""
        cmd = [
            self.resolved_bin,
            "--print",
            prompt,
            "--output-format",
            "stream-json",
            "--json-schema",
            schema_path,
        ]
        if profile.dangerously_skip_permissions:
            cmd.append("--dangerously-skip-permissions")
        if profile.sandbox:
            cmd.append("--sandbox")
        if profile.mode:
            cmd.extend(["--mode", profile.mode])
        if profile.model and profile.model != "auto":
            cmd.extend(["--model", profile.model])
        if profile.agent:
            cmd.extend(["--agent", profile.agent])
        if profile.effort:
            cmd.extend(["--effort", profile.effort])
        return cmd

    def _build_agy_prompt(
        self,
        profile: GoogleCodingDispatchProfile,
        brief: BaseModel,
        output_model: Type[BaseModel],
        *,
        cwd: str = "",
    ) -> str:
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

        host = "google" if profile.subagent == "sdd-coder" else "claude"
        body = load_subagent_definition(profile.subagent, host=host)
        conventions = load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))
        output_prompt = self._build_prompt(brief, output_model)
        return (
            f"You are the `{profile.subagent}` dev-loop subagent.\n\n"
            f"Subagent instructions:\n{body}\n\n"
            f"{CONVENTIONS_PREAMBLE}\n{conventions}\n\n"
            f"{output_prompt}"
        )

    def _build_prompt(self, brief: BaseModel, output_model: Type[BaseModel]) -> str:
        schema_json = json.dumps(output_model.model_json_schema(), indent=2)
        brief_dump = brief.model_dump_json(indent=2)
        return (
            "TASK BRIEF:\n"
            f"{brief_dump}\n\n"
            "OUTPUT INSTRUCTIONS:\n"
            f"Your output MUST conform to the JSON schema for `{output_model.__name__}`:\n"
            f"```json\n{schema_json}\n```\n\n"
            "Return valid JSON matching this schema."
        )

    def _enforce_cwd_under_worktree_base(self, cwd: str) -> None:
        base = os.path.abspath(conf.WORKTREE_BASE_PATH)
        target = os.path.abspath(cwd)
        try:
            common = os.path.commonpath([base, target])
        except ValueError:
            common = ""
        if common != base:
            raise DispatchExecutionError(f"cwd {cwd!r} is not under WORKTREE_BASE_PATH={base!r}")

    def _materialize_json_schema(self, output_model: Type[BaseModel], cwd: str) -> str:
        """Write the output-model JSON schema to a sandbox-readable file.

        The file is created inside ``cwd`` (the only tree ``agy --sandbox`` can
        read), in a per-dispatch private directory whose own ``.gitignore``
        hides it from git. The directory is unique, so concurrent dispatches in
        the same ``cwd`` never share (or race on removing) it.

        Args:
            output_model: Pydantic model whose schema agy must conform to.
            cwd: The dispatch working directory (the task worktree).

        Returns:
            The absolute path of the written schema file.
        """
        schema = output_model.model_json_schema()
        schema_dir = tempfile.mkdtemp(prefix=_SCHEMA_DIR_PREFIX, dir=os.path.abspath(cwd))
        path = os.path.join(schema_dir, "dev_loop_agy_schema.json")
        try:
            with open(os.path.join(schema_dir, _SCHEMA_DIR_GITIGNORE), "w", encoding="utf-8") as fh:
                fh.write("*\n")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(schema, fh)
        except Exception:
            shutil.rmtree(schema_dir, ignore_errors=True)
            raise
        return path

    @staticmethod
    def _cleanup_json_schema(path: str) -> None:
        """Remove the per-dispatch schema directory created for ``path``.

        Failures are ignored, as for the previous temp-file cleanup.

        Args:
            path: The schema file returned by :meth:`_materialize_json_schema`.
        """
        schema_dir = os.path.dirname(path)
        if os.path.basename(schema_dir).startswith(_SCHEMA_DIR_PREFIX):
            shutil.rmtree(schema_dir, ignore_errors=True)

    def _preflight_agy(self, cwd: str, profile: GoogleCodingDispatchProfile) -> None:
        """Fail closed before any agy process starts (FEAT-966 AC-4).

        Order: (1) ``require_official_agy`` on the resolved binary — always; (2) ``_require_agy_hooks(cwd)`` when
        ``profile.dangerously_skip_permissions``. A valid hook in the main checkout does not satisfy this for a
        different ``cwd``.

        Raises:
            DispatchExecutionError: Carrying the launcher's message (checkout path and remedy).
        """
        from pathlib import Path  # noqa: PLC0415

        from parrot.flows.dev_loop.feature_launcher import (  # noqa: PLC0415
            LaunchError,
            _require_agy_hooks,
            require_official_agy,
        )

        try:
            require_official_agy(Path(self.resolved_bin))
            if profile.dangerously_skip_permissions:
                _require_agy_hooks(Path(cwd))
        except LaunchError as exc:
            raise DispatchExecutionError(str(exc)) from exc

    async def _create_process(
        self,
        command: Sequence[str],
        cwd: str,
        env: Optional[Mapping[str, str]] = None,
    ) -> Any:
        from parrot.flows.dev_loop.feature_launcher import agy_environment  # noqa: PLC0415

        extra: Dict[str, Any] = {"env": agy_environment({**os.environ, **(env or {})}, unattended=True)}
        return await asyncio.create_subprocess_exec(
            *command,
            cwd=cwd,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=8 * 1024 * 1024,
            **extra,
        )

    async def _read_stream(self, stream: Any) -> str:
        if stream is None:
            return ""
        data = await stream.read()
        if isinstance(data, bytes):
            return data.decode("utf-8", errors="replace")
        return str(data or "")

    def set_event_registry_resolver(self, resolver: Callable[[str], Optional[Any]]) -> None:
        """Wire a ``run_id -> EventRegistry`` lookup for harvested usage."""
        self._event_registry_resolver = resolver

    async def _emit_usage_event(
        self,
        codec: AgyUsageCodec,
        *,
        run_id: str,
        node_id: str,
        profile: GoogleCodingDispatchProfile,
        duration_ms: float,
    ) -> None:
        """Emit one fail-open lifecycle event for a completed agy process."""
        if self._event_registry_resolver is None:
            return
        try:
            registry = self._event_registry_resolver(run_id)
            if registry is None:
                return
            usage = codec.result()
            cost = self._reported_cost(codec)
            reported = usage.model_fields_set if usage is not None else set()
            with usage_attribution(run_id, seat=node_id):
                event = AfterClientCallEvent(
                    trace_context=TraceContext.new_root(),
                    client_name="agy",
                    model=codec.resolved_model or profile.model or "",
                    duration_ms=duration_ms,
                    input_tokens=usage.input_tokens if usage is not None else None,
                    output_tokens=usage.output_tokens if usage is not None else None,
                    source_type="dispatcher",
                    source_name="agy",
                    cache_read_tokens=usage.cache_read_tokens if "cache_read_tokens" in reported else None,
                    cache_creation_tokens=usage.cache_creation_tokens if "cache_creation_tokens" in reported else None,
                    reasoning_output_tokens=(
                        usage.reasoning_output_tokens if "reasoning_output_tokens" in reported else None
                    ),
                    source_cost_usd=cost,
                    pricing_policy="billed" if cost is not None else "subscription",
                )
                await registry.emit(event)
                registry.forward_to_global(event)
        except Exception:  # noqa: BLE001 - telemetry must never break a dispatch
            self.logger.warning(
                "Failed to emit AfterClientCallEvent for run=%s node=%s",
                run_id,
                node_id,
                exc_info=True,
            )

    @staticmethod
    def _reported_cost(codec: AgyUsageCodec) -> Optional[float]:
        """The stream's cost when it is a usable amount (finite and not negative), else None."""
        cost = codec.source_cost_usd
        return cost if cost is not None and math.isfinite(cost) and cost >= 0 else None

    @staticmethod
    def _terminal_telemetry(
        codec: AgyUsageCodec,
        profile: GoogleCodingDispatchProfile,
        error: Optional[BaseException],
    ) -> AttemptTelemetry:
        """Build one attempt's terminal telemetry, bounding values taken from the undocumented agy stream."""
        usage = codec.result()
        tokens = (usage.input_tokens, usage.output_tokens) if usage is not None else (None, None)
        input_tokens, output_tokens = (value if value is not None and value >= 0 else None for value in tokens)
        total_cost_usd, cost_source, cost_coverage = codec.cost_fields()
        if total_cost_usd != GoogleCodingDispatcher._reported_cost(codec):
            total_cost_usd, cost_source = None, "quota/unavailable"
        return AttemptTelemetry(
            resolved_model=(codec.resolved_model or profile.model or "")[:200],
            turns=codec.turns,
            terminal="failed" if error is not None else "completed",
            error_class=type(error).__name__[:120] if error is not None else "",
            provider_input_tokens=input_tokens,
            provider_output_tokens=output_tokens,
            total_cost_usd=total_cost_usd,
            cost_source=cost_source,
            cost_coverage=cost_coverage,
        )

    def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None:
        """Hand terminal telemetry to the bound session host's optional hook."""
        try:
            host = _SESSION_HOST_CTX.get()
            hook = getattr(host, "on_attempt_telemetry", None) if host is not None else None
            if hook is not None:
                hook(telemetry)
        except Exception:  # noqa: BLE001 - telemetry must never break a dispatch
            self.logger.debug("attempt telemetry hook failed", exc_info=True)

    async def _stream_stdout_events(
        self,
        stdout: Any,
        *,
        stream_key: str,
        run_id: str,
        node_id: str,
        experience: Optional[_AgyExperienceCollector] = None,
        usage: Optional[AgyUsageCodec] = None,
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        if stdout is None:
            return None, ""
        assistant_chunks: List[str] = []
        result_payload: Optional[Dict[str, Any]] = None

        while True:
            raw = await stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                await self._publish_event(
                    stream_key,
                    kind="dispatch.message",
                    run_id=run_id,
                    node_id=node_id,
                    payload={"raw_line": line},
                )
                continue

            if experience is not None:
                experience.observe(event)
            if usage is not None:
                usage.observe(event)

            event_type = event.get("type") or event.get("event")
            if event_type == "result":
                res = event.get("result", {})
                if isinstance(res, str):
                    try:
                        res = json.loads(res)
                    except Exception:
                        pass
                if isinstance(res, dict):
                    result_payload = res
            elif event_type == "step_update":
                su = event.get("step_update", {})
                if isinstance(su, dict):
                    text = su.get("text_delta")
                    if text:
                        assistant_chunks.append(text)

            await self._publish_agy_event(stream_key, event, run_id, node_id)

        return result_payload, "".join(assistant_chunks)

    async def _publish_agy_event(
        self,
        stream_key: str,
        event: Dict[str, Any],
        run_id: str,
        node_id: str,
    ) -> None:
        event_type = event.get("type") or event.get("event")
        kind = "dispatch.message"
        if event_type == "init":
            kind = "dispatch.started"
        elif event_type == "result":
            kind = "dispatch.completed"
        elif event_type == "step_update":
            su = event.get("step_update", {})
            st = su.get("step_type") if isinstance(su, dict) else None
            if st == "tool_call":
                kind = "dispatch.tool_use"
            elif st == "tool_response":
                kind = "dispatch.tool_result"
            elif st == "tool":
                # agy >= 1.5.8: one ``tool`` step per call, ACTIVE then DONE.
                state = su.get("state")
                if state == "ACTIVE":
                    kind = "dispatch.tool_use"
                elif state == "DONE":
                    kind = "dispatch.tool_result"

        payload: Dict[str, Any] = {"agy_event": event}
        payload.update(self._extract_agy_display(event))
        await self._publish_event(
            stream_key,
            kind=kind,
            run_id=run_id,
            node_id=node_id,
            payload=payload,
        )

    @staticmethod
    def _extract_agy_display(event: Dict[str, Any]) -> Dict[str, Any]:
        """Best-effort display projection of one agy CLI stream event.

        Never raises; never assumes a field exists — the CLI's event schema
        is not pinned by this repo. ``event["result"]`` may arrive as a
        JSON-encoded string rather than a dict (the same tolerance
        ``_stream_stdout_events`` already applies at line ~375).

        Args:
            event: The parsed agy CLI stdout JSON event.

        Returns:
            A dict of additive display keys (``model``/``cwd``/
            ``session_id`` for ``init``, ``tool_name``/``tool_input`` or
            ``is_error``/``result_snippet`` for a tool step, ``text`` for a
            text delta, turn/duration/status for a terminal ``result``).
            Empty when nothing recognisable is present.
        """
        try:
            out: Dict[str, Any] = {}
            if not isinstance(event, dict):
                return out
            event_type = event.get("type") or event.get("event")

            def _first(source: Dict[str, Any], keys: Sequence[str]) -> Any:
                for key in keys:
                    value = source.get(key)
                    if value:
                        return value
                return None

            if event_type == "init":
                for key in ("model", "cwd", "session_id"):
                    value = event.get(key)
                    if value:
                        out[key] = value
            elif event_type == "step_update":
                su = event.get("step_update")
                if isinstance(su, dict):
                    step_type = su.get("step_type")
                    if step_type == "tool_call":
                        tool_call = su.get("tool_call")
                        name = ""
                        args = None
                        if isinstance(tool_call, dict):
                            found_name = _first(tool_call, ("name", "tool", "toolName"))
                            name = str(found_name) if found_name else ""
                            for key in ("args", "arguments", "input"):
                                if tool_call.get(key) is not None:
                                    args = tool_call.get(key)
                                    break
                        if name:
                            out["tool_name"] = name
                        if args is not None:
                            out["tool_input"] = summarize_tool_input(name, args)
                    elif step_type == "tool_response":
                        tool_response = su.get("tool_response")
                        if isinstance(tool_response, dict):
                            found_name = _first(tool_response, ("name", "tool", "toolName"))
                            if found_name:
                                out["tool_name"] = str(found_name)
                            if tool_response.get("error") or tool_response.get("status") == "error":
                                out["is_error"] = True
                            response = tool_response.get("response")
                            if response is None:
                                response = tool_response.get("output")
                            if response is not None:
                                out["result_snippet"] = str(response)[:400]
                    elif step_type == "tool":
                        step = parse_agy_tool_step(su)
                        if step is not None:
                            if step.name:
                                out["tool_name"] = step.name
                            if step.parameters:
                                params = {_AGY_PARAM_ALIASES.get(k, k): v for k, v in step.parameters.items()}
                                out["tool_input"] = summarize_tool_input(step.name, params)
                            if step.done:
                                if step.exit_code is not None:
                                    out["exit_code"] = step.exit_code
                                    out["is_error"] = step.is_error
                                snippet = step.command_output if step.command_output is not None else step.output
                                if snippet:
                                    out["result_snippet"] = snippet[:400]
                    text_delta = su.get("text_delta")
                    if text_delta:
                        out["text"] = str(text_delta)[:400]
            elif event_type == "result":
                res = event.get("result")
                if isinstance(res, str):
                    try:
                        res = json.loads(res)
                    except Exception:  # noqa: BLE001
                        res = None
                if isinstance(res, dict):
                    for key in ("turns", "num_turns", "duration_ms", "status"):
                        if res.get(key) is not None:
                            out[key] = res[key]

            return out
        except Exception:  # noqa: BLE001 - telemetry must never break a dispatch
            return {}

    def _parse_and_validate_result(
        self,
        result_data: Optional[Dict[str, Any]],
        assistant_text: str,
        output_model: Type[T],
    ) -> T:
        if result_data:
            if "structured_output" in result_data and result_data["structured_output"]:
                try:
                    return output_model.model_validate(result_data["structured_output"])
                except ValidationError as exc:
                    self.logger.warning("structured_output validation failed, trying direct dict: %s", exc)
            try:
                return output_model.model_validate(result_data)
            except ValidationError as exc:
                self.logger.warning("direct dict validation failed, falling back to text parse: %s", exc)

        text_to_parse = ""
        if result_data and isinstance(result_data.get("response"), str):
            text_to_parse = result_data["response"]
        if not text_to_parse.strip():
            text_to_parse = assistant_text

        if not text_to_parse.strip():
            raise DispatchOutputValidationError(
                "agy did not produce structured output or text response.",
                raw_payload="",
            )

        json_text = GeminiCodeDispatcher._extract_last_json_object(text_to_parse)
        if json_text is None:
            raise DispatchOutputValidationError(
                "Could not locate a JSON object in agy output.",
                raw_payload=text_to_parse,
            )
        try:
            return output_model.model_validate_json(json_text)
        except ValidationError as exc:
            raise DispatchOutputValidationError(
                f"Output failed {output_model.__name__} validation: {exc}",
                raw_payload=json_text,
            ) from exc
