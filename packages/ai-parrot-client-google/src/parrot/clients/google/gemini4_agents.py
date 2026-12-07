"""Managed agents and remote sandbox environments for the Gemini 4 client."""

import asyncio
import contextlib
import mimetypes
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional, Sequence, Union


from parrot.models import AIMessage, CompletionUsage, ToolCall

from . import gemini4_io
from .gemini4_io import EnvironmentConfig, ManagedAgentConfig, MediaInput
from .models import Gemini4Model, ManagedAgent

_MAX_FILE_PAGES = 1000


class Gemini4AgentsMixin:
    """Google Managed Agents and their sandbox environments."""

    @staticmethod
    def _managed_agent_value(agent: Union[str, ManagedAgent]) -> str:
        """Return the provider identifier for a managed-agent selector."""
        return agent.value if isinstance(agent, ManagedAgent) else str(agent)

    def _build_managed_agent_config(
        self,
        agent: Union[str, ManagedAgent],
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]],
        model: Optional[Union[str, Gemini4Model]],
        max_total_tokens: Optional[int],
    ) -> tuple[str, Dict[str, Any], str]:
        """Normalize the managed-agent selector and public wire configuration."""
        resolved_agent = self._managed_agent_value(agent)
        if isinstance(agent_config, ManagedAgentConfig):
            config_agent = self._managed_agent_value(agent_config.agent)
            if resolved_agent == ManagedAgent.ANTIGRAVITY.value and config_agent != resolved_agent:
                resolved_agent = config_agent
            wire_config = agent_config.to_agent_config_dict()
            if agent_config.agent_type is None:
                wire_config.pop("type")
        else:
            wire_config = dict(agent_config or {})
            config_agent = wire_config.pop("agent", None)
            if config_agent is not None and resolved_agent == ManagedAgent.ANTIGRAVITY.value:
                resolved_agent = self._managed_agent_value(config_agent)
            agent_type = wire_config.pop("agent_type", None)
            if agent_type is not None:
                wire_config.setdefault("type", agent_type)

        if "type" not in wire_config:
            wire_config["type"] = gemini4_io.managed_agent_type(resolved_agent)
        if wire_config.get("model") is not None:
            wire_config["model"] = gemini4_io.validate_gemini4_model(wire_config["model"], default=self._default_model)
        if model is not None:
            wire_config["model"] = gemini4_io.validate_gemini4_model(model, default=self._default_model)
        if max_total_tokens is not None:
            wire_config["max_total_tokens"] = max_total_tokens

        client_model = wire_config.get("model")
        resolved_client_model = gemini4_io.validate_gemini4_model(
            client_model if client_model is not None else self.model,
            default=self._default_model,
        )
        if wire_config["type"] == "antigravity":
            self._apply_antigravity_client_settings(wire_config, resolved_client_model)
        return resolved_agent, wire_config, resolved_client_model

    def _apply_antigravity_client_settings(self, wire_config: Dict[str, Any], model: str) -> None:
        """Carry the client's model and thinking level into an Antigravity ``agent_config``.

        The run then uses the model the response reports, and a client ``thinking_level`` is sent instead of
        being dropped. A ``thinking_level`` already in ``wire_config`` wins over the client's level. The
        provider decides whether it honours the level; a rejection propagates unchanged.

        Args:
            wire_config: The Antigravity ``agent_config`` being built, updated in place.
            model: The resolved Gemini 4 model of the run.

        Raises:
            ValueError: If the thinking level is not supported by ``model``. Raised before any API call.
        """
        if wire_config.get("model") is None:
            wire_config["model"] = model
        level = wire_config.get("thinking_level")
        if level is None:
            level = getattr(self, "thinking_level", None)
        if level is None:
            wire_config.pop("thinking_level", None)
            return
        generation_config = gemini4_io.build_generation_config(model=model, thinking_level=level) or {}
        wire_config["thinking_level"] = generation_config["thinking_level"]

    @classmethod
    def _build_managed_environment(
        cls,
        environment: Optional[Union[str, EnvironmentConfig]],
        environment_id: Optional[str],
    ) -> tuple[Optional[Union[str, Dict[str, Any]]], Optional[str]]:
        """Merge an optional persistent environment id into the managed-agent environment.

        A string other than ``"remote"`` is itself the identifier of an existing environment. An explicit
        ``environment_id`` replaces the one embedded in an environment configuration.

        Raises:
            ValueError: If ``environment`` and ``environment_id`` are two different identifier strings.
        """
        wire: Optional[Union[str, Dict[str, Any]]] = (
            environment.to_wire_dict() if isinstance(environment, EnvironmentConfig) else environment
        )
        named = wire if isinstance(wire, str) and wire != "remote" else None
        if environment_id is not None:
            if named is not None and named != environment_id:
                raise ValueError("environment and environment_id name different environments")
            wire = cls._remote_environment(wire, environment_id)
        resolved_id = environment_id or named
        if resolved_id is None and isinstance(wire, dict) and wire.get("environment_id") is not None:
            resolved_id = str(wire["environment_id"])
        return wire, resolved_id

    async def _build_managed_agent_payload(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent],
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]],
        model: Optional[Union[str, Gemini4Model]],
        environment: Optional[Union[str, EnvironmentConfig]],
        environment_id: Optional[str],
        previous_interaction_id: Optional[str],
        system_instruction: Optional[str],
        files: Optional[List[Union[str, Path]]],
        media: Optional[Sequence[MediaInput]],
        tools: Optional[List[Dict[str, Any]]],
        background: bool,
        max_total_tokens: Optional[int],
        continuation_token: Optional[str],
    ) -> tuple[Dict[str, Any], str, str, Optional[str]]:
        """Build a managed-agent request without adding a conflicting top-level model."""
        resolved_agent, wire_config, resolved_model = self._build_managed_agent_config(
            agent, agent_config, model, max_total_tokens
        )
        wire_environment, resolved_environment_id = self._build_managed_environment(environment, environment_id)
        interaction_input = await self._build_interaction_input(prompt, history=None, files=files, media=media)
        active_tools = self._build_tools(self._resolve_function_sources(tools) if tools or self.enable_tools else ())
        payload: Dict[str, Any] = {
            "agent": resolved_agent,
            "agent_config": wire_config,
            "input": interaction_input,
            "store": True if background else self.store,
            "automatic_continuation": self._effective_continuation(None, background),
            "background": background,
        }
        optional = {
            "environment": wire_environment,
            "previous_interaction_id": previous_interaction_id,
            "system_instruction": system_instruction,
            "tools": active_tools or None,
        }
        payload.update({key: value for key, value in optional.items() if value is not None})
        self._apply_continuation(payload, continuation_token)
        return payload, resolved_agent, resolved_model, resolved_environment_id

    def _managed_agent_message(
        self,
        *,
        prompt: str,
        model: str,
        agent: str,
        environment_id: Optional[str],
        interaction: Any,
        text: str,
        reasoning: Optional[str],
        usage: CompletionUsage,
        tool_calls: List[ToolCall],
        media: Optional[List[Dict[str, Any]]] = None,
        continuation_steps: Optional[Sequence[Dict[str, Any]]] = None,
    ) -> AIMessage:
        """Normalize a managed-agent response and preserve sandbox continuity metadata."""
        message = self._message_from_interaction(
            prompt=prompt,
            model=model,
            interaction=interaction,
            text=text,
            reasoning=reasoning,
            usage=usage,
            tool_calls=tool_calls,
            output_config=None,
            media=media,
            continuation_steps=continuation_steps,
        )
        handle = gemini4_io.interaction_to_handle(interaction)
        message.metadata.update(
            {
                "interaction_id": handle.id or message.metadata.get("interaction_id"),
                "status": handle.status or message.metadata.get("status"),
                "agent": handle.agent or agent,
                "environment_id": handle.environment_id or environment_id,
            }
        )
        return message

    async def run_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        background: bool = False,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
        max_iterations: int = 15,
        continuation_token: Optional[str] = None,
        continuation_steps: Optional[Sequence[Any]] = None,
    ) -> AIMessage:
        """Invoke a Google Managed Agent (Antigravity / Deep Research) asynchronously.

        Foreground runs execute the local function tools the agent asks for. Background runs return at
        once, so their function calls are reported in ``metadata['pending_function_calls']`` by
        ``wait_for_interaction()`` and are not executed.
        """
        prior_steps = self._normalize_continuation_steps(continuation_steps, continuation_token=continuation_token)
        token = self.bind_request_tools(tools)
        try:
            payload, resolved_agent, resolved_model, resolved_environment_id = await self._build_managed_agent_payload(
                prompt,
                agent=agent,
                agent_config=agent_config,
                model=model,
                environment=environment,
                environment_id=environment_id,
                previous_interaction_id=previous_interaction_id,
                system_instruction=system_instruction,
                files=files,
                media=media,
                tools=tools,
                background=background,
                max_total_tokens=max_total_tokens,
                continuation_token=continuation_token,
            )
            async with self._lifecycle(
                resolved_model, system_prompt=system_instruction, has_tools="tools" in payload
            ) as call:
                client = await self._ensure_client(model=resolved_model)
                interaction, text, reasoning = await self._run_rounds(
                    call,
                    client,
                    payload,
                    max_tokens=max_total_tokens,
                    timeout=timeout,
                    max_rounds=max_iterations,
                    label="managed-agent tool loop",
                    continuation_steps=prior_steps,
                )
                call.message = self._managed_agent_message(
                    prompt=prompt,
                    model=call.model,
                    agent=resolved_agent,
                    environment_id=resolved_environment_id,
                    interaction=interaction,
                    text=text,
                    reasoning=reasoning,
                    usage=call.usage,
                    tool_calls=call.tool_calls,
                    media=call.media,
                    continuation_steps=call.continuation_steps or None,
                )
            return call.message
        finally:
            self.reset_request_tools(token)

    async def stream_managed_agent(
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
        max_iterations: int = 15,
        continuation_token: Optional[str] = None,
        continuation_steps: Optional[Sequence[Any]] = None,
    ) -> AsyncIterator[Union[str, AIMessage]]:
        """Stream text deltas and a terminal ``AIMessage`` from a Google Managed Agent."""
        prior_steps = self._normalize_continuation_steps(continuation_steps, continuation_token=continuation_token)

        async def _produce(queue: asyncio.Queue) -> None:
            payload, resolved_agent, resolved_model, resolved_environment_id = await self._build_managed_agent_payload(
                prompt,
                agent=agent,
                agent_config=agent_config,
                model=model,
                environment=environment,
                environment_id=environment_id,
                previous_interaction_id=previous_interaction_id,
                system_instruction=system_instruction,
                files=files,
                media=media,
                tools=tools,
                background=False,
                max_total_tokens=max_total_tokens,
                continuation_token=continuation_token,
            )
            async with self._lifecycle(
                resolved_model, system_prompt=system_instruction, has_tools="tools" in payload
            ) as call:
                client = await self._ensure_client(model=resolved_model)
                state = await self._stream_rounds(
                    call,
                    client,
                    payload,
                    queue,
                    max_tokens=max_total_tokens,
                    timeout=timeout,
                    max_rounds=max_iterations,
                    label="managed-agent stream",
                    continuation_steps=prior_steps,
                )
                call.message = self._managed_agent_message(
                    prompt=prompt,
                    model=call.model,
                    agent=resolved_agent,
                    environment_id=resolved_environment_id,
                    interaction=state.interaction or {},
                    text="".join(call.text),
                    reasoning="".join(call.reasoning) or None,
                    usage=call.usage,
                    tool_calls=call.tool_calls,
                    media=self._stream_media(call, state),
                    continuation_steps=call.continuation_steps or None,
                )
            await queue.put(("item", call.message))

        async with contextlib.aclosing(self._relay_stream(tools, _produce)) as items:
            async for item in items:
                yield item

    # ------------------------------------------------------------------ environments

    @staticmethod
    def _validate_environment_id(environment_id: str) -> str:
        """Validate and return a non-empty remote environment identifier."""
        if not isinstance(environment_id, str) or not environment_id.strip():
            raise ValueError("environment_id must not be empty")
        return environment_id

    @staticmethod
    def _validate_remote_path(remote_path: str) -> str:
        """Validate a remote path before crossing the sandbox filesystem boundary."""
        if not isinstance(remote_path, str) or not remote_path.strip():
            raise ValueError("remote_path must not be empty")
        normalized = remote_path.replace("\\", "/")
        if "\x00" in normalized:
            raise ValueError("remote_path must not contain a NUL byte")
        if ".." in normalized.split("/"):
            raise ValueError("remote_path must not contain parent-traversal components")
        return remote_path

    async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]:
        """Provision a remote sandbox environment via ``client.aio.environments.create``."""
        # The create request is not the Interactions ``Environment`` shape: it takes no ``type``/``env``.
        if config.env:
            raise ValueError("env is not supported by environments.create")
        payload = config.to_wire_dict()
        payload.pop("type", None)
        payload.pop("env", None)
        if not payload.get("sources"):
            payload.pop("sources", None)
        environment_id = payload.pop("environment_id", None)
        if environment_id is not None:
            if config.sources:
                raise ValueError("sources cannot be combined with environment_id when forking an environment")
            payload["from_environment"] = self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        return self._plain_dict(await client.aio.environments.create(**payload))

    async def upload_environment_file(
        self,
        environment_id: str,
        remote_path: str,
        file: Union[str, Path, bytes],
        *,
        mime_type: Optional[str] = None,
        overwrite: bool = True,
    ) -> Dict[str, Any]:
        """Upload a file into a remote sandbox via ``client.aio.environments.files.upload``."""
        self._validate_environment_id(environment_id)
        self._validate_remote_path(remote_path)
        upload_file: bytes
        if isinstance(file, bytes):
            upload_file = file
        else:
            local_path = Path(file)
            upload_file = await asyncio.to_thread(local_path.read_bytes)
            if mime_type is None:
                mime_type, _ = mimetypes.guess_type(local_path.name)
        client = await self._ensure_client()
        uploaded = await client.aio.environments.files.upload(
            path=remote_path,
            file=upload_file,
            environment_id=environment_id,
            mime_type=mime_type,
            overwrite=overwrite,
        )
        return self._plain_dict(uploaded)

    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes:
        """Download a file from a remote sandbox via ``client.aio.environments.files.download``."""
        self._validate_environment_id(environment_id)
        self._validate_remote_path(remote_path)
        client = await self._ensure_client()
        return await client.aio.environments.files.download(path=remote_path, environment_id=environment_id)

    async def list_environment_files(self, environment_id: str, *, strict: bool = False) -> List[Dict[str, Any]]:
        """List every file in a remote sandbox, following ``client.aio.environments.files.list`` pages.

        Args:
            environment_id: The sandbox id.
            strict: Raise ``RuntimeError`` instead of returning a list that may be incomplete: the page cap is
                reached, a page token repeats, or a response carries no file list.
        """
        self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        files: List[Dict[str, Any]] = []
        page: Dict[str, Any] = {}
        seen: set[str] = set()
        for _ in range(_MAX_FILE_PAGES):
            response = self._plain_response_value(
                await client.aio.environments.files.list(environment=environment_id, path="", recursive=True, **page)
            )
            items = response.get("files") if isinstance(response, dict) else response
            if isinstance(items, list):
                files.extend(item if isinstance(item, dict) else {"value": item} for item in items)
            elif strict:
                raise RuntimeError("Gemini environment file listing returned no file list; listing incomplete")
            token = response.get("next_page_token") if isinstance(response, dict) else None
            if not token:
                return files
            if token in seen:
                if strict:
                    raise RuntimeError("Gemini environment file listing repeated a page token; listing incomplete")
                return files
            seen.add(token)
            page = {"page_token": token}
        if strict:
            raise RuntimeError(f"Gemini environment file listing exceeded {_MAX_FILE_PAGES} pages; listing incomplete")
        self.logger.warning("Gemini environment file listing stopped after %d pages.", _MAX_FILE_PAGES)
        return files

    async def delete_environment(self, environment_id: str) -> None:
        """Delete a remote sandbox via ``client.aio.environments.delete``."""
        self._validate_environment_id(environment_id)
        client = await self._ensure_client()
        await client.aio.environments.delete(environment_id)
