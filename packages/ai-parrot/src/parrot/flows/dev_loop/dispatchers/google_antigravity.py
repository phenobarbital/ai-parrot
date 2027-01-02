"""Google Antigravity managed-agent dispatcher (FEAT-966 M6).

Provider imports remain inside the methods that need them (FEAT-523).  The
operator probe established that a strict listing covers the whole environment
and does not carry hashes, so this module builds manifest hashes from downloaded
remote bytes before it permits any local application.
"""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import logging
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple, Type

from pydantic import BaseModel

from parrot.clients.factory import LLMFactory
from parrot.flows.dev_loop._subagent_defs import (
    CONVENTIONS_PREAMBLE,
    load_project_conventions,
    load_subagent_definition,
)
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError
from parrot.flows.dev_loop.dispatchers.antigravity_remote import (
    PROJECT_ROOT,
    RemoteEntry,
    RemoteFidelityError,
    RemoteManifest,
    SCRATCH_ROOT,
    build_baseline,
    diff_manifests,
    validate_remote_diff,
)
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher
from parrot.flows.dev_loop.models.google_antigravity import GoogleAntigravityDispatchProfile
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry
from parrot.flows.dev_loop.sdd_coder.fidelity import parse_task_files
from parrot.observability.context import usage_attribution

_CLEANUP_TIMEOUT_S = 60
_DIRECTORY_TYPES = frozenset({"directory", "dir", "folder"})
#: Directories the remote agent's own test and lint runs create; their files are never synced back.
_GENERATED_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})
#: How many listed paths a log line or an error quotes, to record the listing's path shape.
_LISTING_SAMPLE = 5


@dataclass
class _RecoveredOutput:
    """The validated ``final_output`` of a run whose managed-agent call raised afterwards."""

    content: str
    usage: Any = None
    error_class: str = ""


class GoogleAntigravityDispatcher(LLMCodeDispatcher):
    """sdd-coder seat over GeminiClient.run_managed_agent."""

    def __init__(self, *, max_concurrent: int, redis_url: str, stream_ttl_seconds: int) -> None:
        super().__init__(
            max_concurrent=max_concurrent,
            redis_url=redis_url,
            stream_ttl_seconds=stream_ttl_seconds,
            client_factory=self._create_gemini_client,
        )
        self.logger = logging.getLogger(__name__)

    def _create_gemini_client(self, llm: str, *, model_args: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:
        """Build a Gemini client lazily, validating model and thinking level before dispatch."""
        from parrot.clients.google import GeminiClient  # noqa: PLC0415 - provider import stays lazy (AC-8)
        from parrot.clients.google.models import Gemini4Model  # noqa: PLC0415 - provider import stays lazy (AC-8)

        _provider, model = LLMFactory.parse_llm_string(llm)
        try:
            return GeminiClient(model=model or None, thinking_level=kwargs.get("thinking_level"))
        except ValueError as exc:
            models = ", ".join(candidate.value for candidate in Gemini4Model)
            level = kwargs.get("thinking_level")
            raise DispatchExecutionError(
                f"Invalid Google Antigravity model={model!r}, thinking_level={level!r}; valid Gemini 4 models: {models}"
            ) from exc

    def _create_client(self, profile: GoogleAntigravityDispatchProfile, *, run_id: Optional[str] = None) -> Any:
        """Construct the client and inject the run's event registry when available."""
        client = self._client_factory(profile.llm, thinking_level=profile.thinking_level)
        if run_id is not None and self._event_registry_resolver is not None:
            registry = self._event_registry_resolver(run_id)
            if registry is not None and hasattr(client, "_events_registry"):
                client._events_registry = registry
        return client

    def _initial_messages(
        self,
        profile: GoogleAntigravityDispatchProfile,
        brief: BaseModel,
        output_model: Type[BaseModel],
        *,
        cwd: str = "",
    ) -> List[Dict[str, Any]]:
        """Build the seat's messages: the shared local-tool prompt, or a remote-sandbox prompt for ``remote_sync``.

        A ``remote_sync`` run has none of the loop's function tools (``final_output``, ``run_command``) and cannot see
        the local checkout, so its prompt names only the remote project and scratch roots and asks for the JSON object
        as the final message.

        Args:
            profile: The seat's dispatch profile.
            brief: The task brief.
            output_model: The structured result the run must produce.
            cwd: The local checkout, used here only to load the project conventions.

        Returns:
            One system message and one user message.
        """
        from parrot.flows.dev_loop.sdd_coder.fidelity import task_files_for_brief

        if profile.bridge_mode != "remote_sync":
            return super()._initial_messages(profile, brief, output_model, cwd=cwd)
        body = load_subagent_definition(profile.subagent)
        fields_block, required_block = self._output_field_blocks(output_model)
        conventions = load_project_conventions(cwd or None, files=task_files_for_brief(brief, cwd))
        system = (
            f"You are the `{profile.subagent}` dev-loop coding subagent, running as a Google Antigravity managed "
            "agent in a remote sandbox.\n"
            "How this run works:\n"
            f"- The repository files for this task are under `{PROJECT_ROOT}/`, and every path in the brief is "
            f"relative to it. An absolute path the brief names (a worktree or `repo_path`) is on another machine and "
            "is not in your sandbox.\n"
            f"- Put notes and temporary files under `{SCRATCH_ROOT}/`. Only the files the task declares as writable "
            f"are copied back from `{PROJECT_ROOT}/`; changing any other file there, or deleting a file, fails the "
            "attempt.\n"
            "- There is no `final_output` tool and no git repository, so do not commit: the host commits the files "
            "you change. Finish with a final message that is only the JSON object the user message describes.\n\n"
            f"Subagent instructions:\n{body}\n\n"
            f"{CONVENTIONS_PREAMBLE}\n{conventions}"
        )
        user = (
            f"Input brief:\n{brief.model_dump_json()}\n\n"
            f"When the work is complete, reply with only a JSON object matching the `{output_model.__name__}` "
            f"schema. Use these EXACT field names:\n{fields_block}\n\n"
            f"Required fields: {required_block}."
        )
        return [{"role": "system", "content": system}, {"role": "user", "content": user}]

    async def _dispatch_loop(
        self,
        *,
        brief: BaseModel,
        profile: GoogleAntigravityDispatchProfile,
        output_model: Type[BaseModel],
        run_id: str,
        node_id: str,
        stream_key: str,
        cwd: str,
    ) -> BaseModel:
        """Run the seat's bridge, validate its structured output, and emit terminal telemetry.

        The attempt's usage comes from the model response, or from a response received before a later step failed,
        or from the failure itself: the client leaves a failed call's tokens on ``exc.usage``.
        """
        message: Any = None
        billed: list[Any] = []  # a model response received before a later step failed
        failure: Optional[BaseException] = None
        resolved_model = ""
        terminal = "completed"
        error_class = ""
        with usage_attribution(run_id, node_id):
            try:
                if not getattr(brief, "task_file", ""):
                    raise DispatchExecutionError("Google Antigravity requires a task-scoped brief with task_file")
                client = self._create_client(profile, run_id=run_id)
                resolved_model = self._resolve_model(profile, client)
                messages = self._initial_messages(profile, brief, output_model, cwd=cwd)
                system_instruction = "\n".join(
                    str(item["content"]) for item in messages if item.get("role") == "system"
                )
                prompt = "\n".join(str(item["content"]) for item in messages if item.get("role") == "user")
                if profile.bridge_mode == "local_tools":
                    message = await self._run_local_tools(
                        client,
                        prompt=prompt,
                        system_instruction=system_instruction,
                        profile=profile,
                        cwd=cwd,
                        output_model=output_model,
                        stream_key=stream_key,
                        run_id=run_id,
                        node_id=node_id,
                    )
                else:
                    task_file = Path(cwd, brief.task_file)
                    writable = parse_task_files(await asyncio.to_thread(task_file.read_text, encoding="utf-8"))
                    read_only = [brief.task_file, brief.research.spec_path]
                    message = await self._run_remote_sync(
                        client,
                        prompt=prompt,
                        system_instruction=system_instruction,
                        profile=profile,
                        cwd=cwd,
                        writable=writable,
                        read_only=read_only,
                        on_message=billed.append,
                    )
                result = self._validate_text_output(str(getattr(message, "content", message)), output_model)
                await self._publish_event(
                    stream_key,
                    kind="dispatch.completed",
                    run_id=run_id,
                    node_id=node_id,
                    payload={
                        "output_model": output_model.__name__,
                        "incomplete_tasks": list(getattr(result, "incomplete_tasks", []) or []),
                    },
                )
                return result
            except BaseException as exc:  # cancellation and the wall-clock cap are failed attempts too
                terminal = "failed"
                error_class = type(exc).__name__
                failure = exc
                raise
            finally:
                if isinstance(message, _RecoveredOutput) and terminal == "completed":
                    terminal, error_class = "salvaged", message.error_class
                usage_source = message if message is not None else billed[-1] if billed else failure
                cost, source, coverage = self._cost_fields(usage_source)
                usage = self._reported_usage(usage_source)
                turns = self._turns(usage_source)
                self._emit_attempt_telemetry(
                    AttemptTelemetry(
                        resolved_model=resolved_model,
                        turns=turns,
                        terminal=terminal,
                        error_class=error_class,
                        provider_input_tokens=getattr(usage, "prompt_tokens", None),
                        provider_output_tokens=getattr(usage, "completion_tokens", None),
                        turns_with_unknown_usage=0 if usage is not None else max(turns, 1),
                        total_cost_usd=cost,
                        cost_source=source,
                        cost_coverage=coverage,
                    )
                )

    async def _run_remote_sync(
        self,
        client: Any,
        *,
        prompt: str,
        system_instruction: str,
        profile: GoogleAntigravityDispatchProfile,
        cwd: str,
        writable: Sequence[str],
        read_only: Sequence[str],
        on_message: Optional[Callable[[Any], None]] = None,
    ) -> Any:
        """Upload a baseline, validate the complete remote diff, then apply approved files locally."""
        from parrot.clients.google.gemini4_io import EnvironmentConfig  # noqa: PLC0415 - provider import is lazy
        from parrot.clients.google.models import ManagedAgent  # noqa: PLC0415 - provider import is lazy

        baseline = await asyncio.to_thread(build_baseline, cwd, writable=writable, read_only=read_only)
        environment_id: Optional[str] = None
        try:
            environment_id = await self._create_environment(client, EnvironmentConfig())
            for path in baseline.entries:
                await client.upload_environment_file(environment_id, f"{PROJECT_ROOT}/{path}", Path(cwd, path))
            message = await client.run_managed_agent(
                prompt,
                agent=ManagedAgent.ANTIGRAVITY,
                environment_id=environment_id,
                model=LLMFactory.parse_llm_string(profile.llm)[1] or None,
                system_instruction=system_instruction,
                timeout=profile.timeout_seconds,
            )
            if on_message is not None:
                on_message(message)
            try:
                listing = await client.list_environment_files(environment_id, strict=True)
            except RuntimeError as exc:
                raise RemoteFidelityError("incomplete_listing", str(exc)) from exc
            remote, contents = await self._remote_manifest(client, environment_id, listing, profile)
            diff = diff_manifests(baseline, remote)
            approved = validate_remote_diff(
                diff,
                baseline,
                remote,
                writable=writable,
                max_files=profile.max_remote_files,
                max_bytes=profile.max_remote_bytes,
            )
            await asyncio.to_thread(self._write_remote_files, cwd, approved, contents)
            return message
        finally:
            if environment_id is not None:
                await self._delete_environment(client, environment_id)

    @staticmethod
    async def _create_environment(client: Any, config: Any) -> str:
        """Create a remote environment and return its id."""
        environment = await client.create_environment(config)
        environment_id = str(environment.get("id") or environment.get("environment_id") or "")
        if not environment_id:
            raise DispatchExecutionError("Google Antigravity environment creation returned no environment id")
        return environment_id

    async def _delete_environment(self, client: Any, environment_id: str) -> None:
        """Delete a remote environment, shielded and bounded; a failure is logged, never raised."""
        try:
            await asyncio.wait_for(
                asyncio.shield(client.delete_environment(environment_id)), timeout=_CLEANUP_TIMEOUT_S
            )
        except Exception:  # noqa: BLE001 - cleanup must never mask the dispatch result
            self.logger.warning("Google Antigravity environment cleanup failed", exc_info=True)

    async def _run_local_tools(
        self,
        client: Any,
        *,
        prompt: str,
        profile: GoogleAntigravityDispatchProfile,
        cwd: str,
        output_model: Type[BaseModel],
        system_instruction: str = "",
        stream_key: str = "",
        run_id: str = "",
        node_id: str = "",
    ) -> Any:
        """Run the managed agent in the foreground with cwd-confined local tool adapters.

        The API requires a remote environment (probe C1), so one is created here and deleted on every exit path.
        Nothing is synced from it: the agent is told to work only through the local function tools. Each tool call
        is published as a ``dispatch.tool_use`` / ``dispatch.tool_result`` pair when a ``stream_key`` is given.

        A ``final_output`` the agent delivered is kept when the managed-agent call raises afterwards (for example when
        it runs out of iterations): the result is returned with the failure's usage. Cancellation still propagates.
        """
        from parrot.clients.google.gemini4_io import EnvironmentConfig  # noqa: PLC0415 - provider import is lazy
        from parrot.clients.google.models import ManagedAgent  # noqa: PLC0415 - provider import is lazy
        from parrot.tools.manager import ToolDefinition

        final_output: Optional[BaseModel] = None
        call_numbers = itertools.count(1)

        async def publish(kind: str, payload: Dict[str, Any]) -> None:
            if stream_key:
                await self._publish_event(stream_key, kind=kind, run_id=run_id, node_id=node_id, payload=payload)

        def make_adapter(schema: Dict[str, Any]) -> Any:
            function = schema["function"]
            tool_name = function["name"]

            async def adapter(**tool_args: Any) -> Any:
                nonlocal final_output
                call_id = f"antigravity-{next(call_numbers)}"
                await publish(
                    "dispatch.tool_use", {"tool_call_id": call_id, "tool_name": tool_name, "arguments": tool_args}
                )
                try:
                    if tool_name == "final_output":
                        final_output = self._validate_final_tool(tool_args, output_model)
                        result: Any = final_output.model_dump(mode="json")
                        published: Any = {"ok": True}
                    else:
                        result = published = await self._run_tool(
                            tool_name=tool_name,
                            tool_args=tool_args,
                            cwd=cwd,
                            profile=profile,
                        )
                except Exception as exc:
                    await publish(
                        "dispatch.tool_result",
                        {"tool_call_id": call_id, "tool_name": tool_name, "result": {"ok": False, "error": str(exc)}},
                    )
                    raise
                await publish(
                    "dispatch.tool_result", {"tool_call_id": call_id, "tool_name": tool_name, "result": published}
                )
                return result

            return ToolDefinition(
                name=tool_name,
                description=function["description"],
                input_schema=function["parameters"],
                function=adapter,
            )

        adapters = [make_adapter(schema) for schema in self._tool_schemas(output_model)]
        prompt += (
            "\n\nThe project exists only behind the provided function tools: read, edit and validate it with them. "
            "Your own remote sandbox is discarded, so changes made there are lost."
        )
        environment_id = await self._create_environment(client, EnvironmentConfig())
        try:
            message = await client.run_managed_agent(
                prompt,
                agent=ManagedAgent.ANTIGRAVITY,
                model=LLMFactory.parse_llm_string(profile.llm)[1] or None,
                environment_id=environment_id,
                system_instruction=system_instruction or None,
                tools=adapters,
                background=False,
                max_iterations=profile.max_turns,
                timeout=profile.timeout_seconds,
            )
        except Exception as exc:
            if final_output is None:
                raise
            self.logger.warning(
                "Google Antigravity managed agent raised %s after final_output; keeping the validated output",
                type(exc).__name__,
            )
            return _RecoveredOutput(
                content=final_output.model_dump_json(),
                usage=getattr(exc, "usage", None),
                error_class=type(exc).__name__,
            )
        finally:
            await self._delete_environment(client, environment_id)
        if final_output is not None:
            message.content = final_output.model_dump_json()
        return message

    async def _remote_manifest(
        self,
        client: Any,
        environment_id: str,
        listing: Sequence[Dict[str, Any]],
        profile: GoogleAntigravityDispatchProfile,
    ) -> Tuple[RemoteManifest, Dict[str, bytes]]:
        """Build the manifest of the project and scratch files from downloaded bytes (probe-selected hash source).

        The listing covers the whole environment: only files under ``PROJECT_ROOT`` (keyed relative to it) and
        ``SCRATCH_ROOT`` (keeping that prefix) enter the manifest, so nothing else can alias a project path.
        Files the agent's own test and lint runs generate (``__pycache__``, ``.pytest_cache`` and similar) are
        skipped, so they never count as undeclared changes. The listed count and sizes are checked against the
        profile limits before any download. The first ignored paths are logged, recording the listing's path shape.

        Raises:
            RemoteFidelityError: ``incomplete_listing`` when no listed file is under ``PROJECT_ROOT``, where the
                baseline was uploaded (the listing is not in the expected shape); ``limit_exceeded`` when the
                listing is over the file or byte limit.
        """
        selected: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        ignored: List[str] = []
        generated = 0
        project_files = 0
        for item in listing:
            if str(item.get("type", "file")).lower() in _DIRECTORY_TYPES:
                continue
            remote_path = str(item.get("path") or item.get("name") or "").lstrip("/")
            while remote_path.startswith("./"):
                remote_path = remote_path[2:]
            if remote_path.startswith((f"{PROJECT_ROOT}/", f"{SCRATCH_ROOT}/")) and self._is_generated(remote_path):
                generated += 1
            elif remote_path.startswith(f"{PROJECT_ROOT}/"):
                selected[remote_path.removeprefix(f"{PROJECT_ROOT}/")] = (remote_path, item)
                project_files += 1
            elif remote_path.startswith(f"{SCRATCH_ROOT}/"):
                selected[remote_path] = (remote_path, item)
            else:
                ignored.append(remote_path)
        if generated:
            self.logger.info("Google Antigravity listing: skipped %d generated cache files", generated)
        if ignored:
            self.logger.info(
                "Google Antigravity listing: ignored %d files outside the project and scratch, first: %s",
                len(ignored),
                ignored[:_LISTING_SAMPLE],
            )
        if not project_files:
            raise RemoteFidelityError(
                "incomplete_listing",
                f"no listed file is under {PROJECT_ROOT}/, where the baseline was uploaded; "
                f"{len(listing)} entries, first paths: {self._listing_sample(listing)}",
            )
        if len(selected) > profile.max_remote_files:
            raise RemoteFidelityError(
                "limit_exceeded", f"remote file count {len(selected)} exceeds {profile.max_remote_files}"
            )
        listed = sum(self._listed_size(item) for _, item in selected.values())
        if listed > profile.max_remote_bytes:
            raise RemoteFidelityError(
                "limit_exceeded", f"remote size {listed} bytes exceeds {profile.max_remote_bytes}"
            )

        entries: Dict[str, RemoteEntry] = {}
        contents: Dict[str, bytes] = {}
        for path, (remote_path, item) in selected.items():
            kind_value = str(item.get("type", "file")).lower()
            kind = "link" if "link" in kind_value else "file" if kind_value in {"file", "regular"} else "other"
            content = await client.download_environment_file(environment_id, remote_path)
            entries[path] = RemoteEntry(
                path=path,
                sha256=hashlib.sha256(content).hexdigest(),
                size=len(content),
                writable=False,
                kind=kind,
            )
            contents[path] = content
        return RemoteManifest(entries=entries), contents

    @staticmethod
    def _is_generated(remote_path: str) -> bool:
        """Whether a listed file is a cache the agent's own test or lint run wrote (never synced back)."""
        path = PurePosixPath(remote_path)
        return path.suffix == ".pyc" or not _GENERATED_DIRS.isdisjoint(path.parts[:-1])

    @staticmethod
    def _listing_sample(listing: Sequence[Dict[str, Any]]) -> List[str]:
        """The first listed paths as the listing gave them, to record its shape in an error."""
        return [str(item.get("path") or item.get("name") or "")[:200] for item in listing[:_LISTING_SAMPLE]]

    @staticmethod
    def _turns(source: Any) -> int:
        """Model rounds an attempt ran: the client's ``rounds`` count when the usage carries one.

        Without it, a model response (or a failure that carries usage) counts as one round, and a failure before
        any model call as none.
        """
        if source is None:
            return 0
        usage = getattr(source, "usage", None)
        extra = getattr(usage, "extra_usage", None)
        rounds = extra.get("rounds") if isinstance(extra, dict) else None
        if isinstance(rounds, int) and not isinstance(rounds, bool) and rounds > 0:
            return rounds
        return 1 if usage is not None or not isinstance(source, BaseException) else 0

    @staticmethod
    def _listed_size(item: Dict[str, Any]) -> int:
        """Size a listing item declares (``0`` when absent or unreadable; downloaded bytes are checked later)."""
        try:
            return max(int(item.get("size_bytes") or 0), 0)
        except (TypeError, ValueError):
            return 0

    @staticmethod
    def _write_remote_files(cwd: str, approved: Sequence[str], contents: Dict[str, bytes]) -> None:
        """Apply pre-validated remote bytes only to non-symlinked paths beneath the checkout."""
        root = Path(cwd).resolve()
        for path in approved:
            destination = root / path
            current = root
            for part in path.split("/"):
                current = current / part
                if current.is_symlink():
                    raise RemoteFidelityError("unsafe_path", f"local destination resolves through a link: {path}")
            if not destination.resolve().is_relative_to(root):
                raise RemoteFidelityError("unsafe_path", f"local destination escapes checkout: {path}")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(contents[path])

    @staticmethod
    def _reported_usage(message: Any) -> Any:
        """The message's usage, or ``None`` when the provider reported no tokens.

        The client fills absent counters with ``0``, and a billed call cannot use no tokens at all.
        """
        usage = getattr(message, "usage", None)
        if usage is None:
            return None
        if not (getattr(usage, "prompt_tokens", None) or getattr(usage, "completion_tokens", None)):
            return None
        return usage

    @classmethod
    def _cost_fields(cls, message: Any) -> Tuple[Optional[float], str, str]:
        """Return the Google token-price estimate and its explicitly partial coverage metadata."""
        usage = cls._reported_usage(message)
        if usage is None:
            return None, "unavailable", "unknown"
        input_tokens = getattr(usage, "prompt_tokens", None)
        output_tokens = getattr(usage, "completion_tokens", None)
        coverage = "partial" if (input_tokens is None) != (output_tokens is None) else "model_tokens_only"
        cost = getattr(usage, "estimated_cost", None)
        if cost is None:
            return None, "unavailable", coverage if coverage == "partial" else "unknown"
        return float(cost), "pricing_table_estimate", coverage
