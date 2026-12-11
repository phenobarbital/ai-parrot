"""Request-local ontology tools bound to one bot turn (FEAT-1007 M5)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Any

from parrot.bots.base import RequestToolPreparation
from parrot.knowledge.ontology.guarded_tools import OntologyToolBundle
from parrot.knowledge.ontology.principal import Principal
from parrot.tools.ambient_context import bind_ambient_permission_context, scoped_permission_context

logger = logging.getLogger(__name__)


@dataclass
class OntologyTurnState:
    """Per-turn holder of the guarded tools and the resolved principal."""

    bundle: OntologyToolBundle | None = None
    principal: Principal | None = None
    use_tools: bool = True
    # Set while BaseBot.invoke delegates to ask(): that ask() is this turn, not a nested one.
    ask_joins: bool = False


class OntologyTurnScope:
    """Async context manager installing a fresh turn state and releasing its bundle on exit."""

    def __init__(self, scope_var: ContextVar[OntologyTurnState | None]) -> None:
        self._scope_var = scope_var
        self._state: OntologyTurnState | None = None
        self._token: Token[OntologyTurnState | None] | None = None

    async def __aenter__(self) -> OntologyTurnState:
        """Install and return a fresh state for this turn."""
        self._state = OntologyTurnState()
        self._token = self._scope_var.set(self._state)
        return self._state

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        """Restore the previous state and release this turn's bundle."""
        del exc_type, tb
        if self._token is not None:
            try:
                self._scope_var.reset(self._token)
            except ValueError:
                # A stream closed from another task exits in another context, which never held this
                # binding. There is nothing to restore there, and the bundle must still be released.
                logger.debug("Ontology turn scope closed outside the context that opened it")
            self._token = None

        if self._state is None or self._state.bundle is None:
            return

        bundle = self._state.bundle
        self._state.bundle = None
        try:
            await bundle.cleanup()
        except asyncio.CancelledError:
            raise
        except Exception as cleanup_error:
            if exc is None:
                raise
            logger.warning("Failed to clean up ontology turn bundle: %s", type(cleanup_error).__name__)


class OntologyTurnToolsMixin:
    """Place before the bot class in the MRO. One ContextVar per instance."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._ontology_turn_var: ContextVar[OntologyTurnState | None] = ContextVar(
            f"ontology_turn_{id(self)}", default=None
        )

    def _ontology_turn_scope(self) -> OntologyTurnScope:
        """Create a fresh context manager for one public turn."""
        return OntologyTurnScope(self._ontology_turn_var)

    def _current_turn_state(self) -> OntologyTurnState | None:
        """Return the state bound to the current async context, if any."""
        return self._ontology_turn_var.get()

    async def _set_turn_bundle(self, bundle: OntologyToolBundle) -> None:
        """Store the bundle in the active state, cleaning a previous one; release it with no state."""
        state = self._current_turn_state()
        if state is None:
            await bundle.cleanup()
            return

        previous = state.bundle
        # Stored before the await: a cancellation here must leave the new bundle for the scope to release.
        state.bundle = bundle
        if previous is not None and previous is not bundle:
            await previous.cleanup()

    async def ask(self, *args: Any, **kwargs: Any) -> Any:
        """Run one ask turn with request-local ontology tools.

        The ``ask()`` that ``BaseBot.invoke`` delegates to joins the scope ``invoke`` opened; any
        other ``ask()``, a nested public one included, gets a fresh scope.

        Invariant: this mixin comes first in the MRO, and an ``ask()`` override placed ahead of it
        must not call ``self.ask()`` before ``super().ask()``, or that nested call joins the turn.
        """
        state = self._current_turn_state()
        if state is not None and state.ask_joins:
            state.ask_joins = False
            return await super().ask(*args, **kwargs)
        async with self._ontology_turn_scope():
            return await super().ask(*args, **kwargs)

    @scoped_permission_context
    async def conversation(self, *args: Any, **kwargs: Any) -> Any:
        """Run one conversation turn with request-local ontology tools."""
        async with self._ontology_turn_scope():
            # Routing resolves the caller before the base conversation runs, so bind it first.
            bind_ambient_permission_context(kwargs.get("permission_context"))
            return await super().conversation(*args, **kwargs)

    async def ask_stream(self, *args: Any, **kwargs: Any) -> AsyncGenerator[Any, None]:
        """Keep the scope open until exhaustion or close; close the delegated stream in finally."""
        async with self._ontology_turn_scope():
            stream = super().ask_stream(*args, **kwargs)
            try:
                async for chunk in stream:
                    yield chunk
            finally:
                await stream.aclose()

    @scoped_permission_context
    async def invoke(self, *args: Any, **kwargs: Any) -> Any:
        """The sole public invoke override: one fresh scope, caller use_tools on the state."""
        async with self._ontology_turn_scope() as state:
            state.use_tools = bool(kwargs.pop("use_tools", True))
            return await self._invoke_in_turn(*args, **kwargs)

    async def _invoke_in_turn(self, *args: Any, **kwargs: Any) -> Any:
        """Protected extension point; default reaches BaseBot.invoke inside the open scope."""
        return await super().invoke(*args, **kwargs)

    async def _invoke_turn(self, question: str, **kwargs: Any) -> Any:
        """Mark the delegated ``ask()`` as part of the open invoke turn, then run it.

        Args:
            question: The user's question.
            **kwargs: Arguments for ``ask()``.

        Returns:
            The response of the turn.
        """
        state = self._current_turn_state()
        if state is not None:
            state.ask_joins = True
        try:
            return await super()._invoke_turn(question, **kwargs)
        finally:
            if state is not None:
                state.ask_joins = False

    def _require_request_scoped_tools(self, client: Any) -> None:
        """Refuse a client that would register this caller's tools in the shared ToolManager.

        Raises:
            ValueError: If the client does not keep per-call tools request-scoped.
        """
        if not getattr(client, "supports_enforced_request_tools", False):
            raise ValueError(
                f"{type(self).__name__}: ontology tools require an LLM client with enforced request tools; "
                f"{type(client).__name__} does not support them."
            )

    def _fallback_client(self) -> Any:
        """Withhold a failover client that cannot keep this turn's tools request-scoped."""
        secondary = super()._fallback_client()
        state = self._current_turn_state()
        if secondary is None or state is None or state.bundle is None or not state.bundle.tools:
            return secondary
        if getattr(secondary, "supports_enforced_request_tools", False):
            return secondary
        logger.warning("Failover to %s skipped: it cannot keep ontology tools request-scoped", type(secondary).__name__)
        return None

    async def execute_llm_call(self, client: Any, method: str = "ask", **llm_kwargs: Any) -> Any:
        """Inside a turn, pass exactly the bundle tools and bind the ambient marker on the client."""
        state = self._current_turn_state()
        if state is not None:
            tools = list(state.bundle.tools) if state.bundle is not None else []
            allow_tools = bool(self.enable_tools and state.use_tools and llm_kwargs.get("use_tools", True) and tools)
            if allow_tools:
                self._require_request_scoped_tools(client)
            llm_kwargs["tools"] = tools if allow_tools else []
            llm_kwargs["use_tools"] = allow_tools
            client._permission_context = bind_ambient_permission_context(None)
        return await super().execute_llm_call(client, method, **llm_kwargs)

    async def _prepare_stream_request(
        self,
        question: str,
        *,
        llm: Any,
        rendered_history: Any,
        output_mode: Any,
        use_tools: bool,
        structured_output: Any,
        ctx: Any = None,
    ) -> RequestToolPreparation:
        """Overlay request-local ontology tools on a streamed LLM request."""
        state = self._current_turn_state()
        if state is None:
            return await super()._prepare_stream_request(
                question,
                llm=llm,
                rendered_history=rendered_history,
                output_mode=output_mode,
                use_tools=use_tools,
                structured_output=structured_output,
                ctx=ctx,
            )
        tools = list(state.bundle.tools) if state.bundle is not None else []
        allow_tools = bool(self.enable_tools and state.use_tools and use_tools and tools)
        if allow_tools:
            self._require_request_scoped_tools(llm)
        return RequestToolPreparation(
            use_tools=allow_tools,
            structured_output=structured_output,
            request_tools=tools if allow_tools else [],
        )

    def _get_default_tools(self, tools: list[Any] | None, *, use_tools: bool = True) -> list[Any]:
        """Return only explicitly passed tools, keeping the global manager free of business tools."""
        del use_tools
        return list(tools) if tools else []
