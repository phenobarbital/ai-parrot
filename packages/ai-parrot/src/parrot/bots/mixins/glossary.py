"""GlossaryMixin — inject definitions of internal terms found in the question (FEAT-917)."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar, Token
from pathlib import Path
from typing import Any, AsyncIterator, List, Optional, Union

from parrot.bots.prompts.segments import CacheableSegment
from parrot.knowledge.wiki.glossary.gaps import jargon_candidates
from parrot.knowledge.wiki.glossary.locations import DB_NAME, layer_dirs
from parrot.knowledge.wiki.glossary.models import GlossaryBudget
from parrot.knowledge.wiki.glossary.service import GlossaryService
from parrot.knowledge.wiki.glossary.toolkit import GlossaryToolkit
from parrot.knowledge.wiki.glossary.view import GlossaryView
from parrot.utils.helpers import _current_ctx
from parrot.utils.tenancy import current_request_tenant, resolve_request_tenant

_glossary_block: ContextVar[Optional[str]] = ContextVar("parrot_glossary_block", default=None)
# The tenant resolved for the running call, boxed so that 'no tenant' differs from 'no call'.
_glossary_call_tenant: ContextVar[Optional[tuple[Optional[str]]]] = ContextVar("parrot_glossary_tenant", default=None)


class GlossaryMixin:
    """Inject glossary definitions for terms found in the user's question.

    Use it before the agent class: ``class MyAgent(GlossaryMixin, Agent)``. Terms are looked up in
    the deployment glossary planes (agent-tenant > agent > shared-tenant > shared) and the matched
    definitions are appended to the system prompt of that call only.

    Attributes:
        glossary_enabled: Turn injection on or off.
        glossary_fuzzy: Allow typo-tolerant matching.
        glossary_tenant_based: Also read the planes of the request tenant.
        glossary_budget: Limits for the rendered block.
        glossary_record_gaps: Record unknown tokens for curation. Off by default: the filter that
            keeps secrets out of the queue is best-effort.
    """

    glossary_enabled: bool = True
    glossary_fuzzy: bool = True
    glossary_tenant_based: bool = False
    glossary_budget: GlossaryBudget = GlossaryBudget()
    glossary_record_gaps: bool = False

    def _glossary_agents_dir(self) -> Optional[Path]:
        """Resolve the base agents directory, in the same order as skills.

        Returns:
            ``self._agents_dir`` when set, else ``self.agents_dir`` from
            ``AbstractBot``, else ``parrot.conf.AGENTS_DIR``, else None.
        """
        agents_dir = getattr(self, "_agents_dir", None)
        if agents_dir is not None:
            return Path(agents_dir)
        bot_agents_dir = getattr(self, "agents_dir", None)
        if bot_agents_dir is not None:
            return Path(bot_agents_dir)
        try:
            from parrot.conf import AGENTS_DIR  # noqa: PLC0415
        except ImportError:
            return None
        if AGENTS_DIR is None:
            return None
        return Path(AGENTS_DIR)

    def _glossary_tenant(self, tenant: Optional[str], ctx: Any) -> Optional[str]:
        """Resolve the tenant whose glossary planes apply to this call.

        Args:
            tenant: Tenant passed explicitly to the call.
            ctx: Request context of the call; the bound context is used when None.

        Returns:
            The tenant id when ``glossary_tenant_based``, else None. An invalid id yields None.
        """
        if not self.glossary_tenant_based:
            return None
        default = getattr(self, "_tenant_id", None) or getattr(self, "tenant_id", None)
        try:
            return resolve_request_tenant(tenant, ctx if ctx is not None else _current_ctx.get(), default)
        except ValueError:
            self.logger.warning("glossary: invalid tenant %r ignored", tenant)
            return None

    def _glossary_view(self, tenant: Optional[str]) -> Optional[GlossaryView]:
        """Return the cached glossary view for this agent and tenant.

        Args:
            tenant: Resolved tenant id, or None for the non-tenant layers.

        Returns:
            The view, or None when the agents directory is unresolved or a path is unsafe.
        """
        agents_dir = self._glossary_agents_dir()
        if agents_dir is None:
            return None
        agent_id = getattr(self, "name", None) or getattr(self, "agent_id", "default")
        views: dict[tuple[str, Optional[str]], GlossaryView] = self.__dict__.setdefault("_glossary_views", {})
        view = views.get((agent_id, tenant))
        if view is None:
            try:
                layers = layer_dirs(agents_dir, agent_id, tenant)
            except ValueError:
                self.logger.warning("glossary: unsafe plane path for agent %r", agent_id, exc_info=True)
                return None
            view = views[(agent_id, tenant)] = GlossaryView(layers, fuzzy=self.glossary_fuzzy)
        return view

    @staticmethod
    def _bind_glossary(block: Optional[str]) -> Optional[Token]:
        """Bind this call's block, masking the block of an enclosing call.

        A nested call without matches must not inherit the definitions (possibly of another agent
        or tenant) bound by the call around it.

        Args:
            block: Rendered glossary block, or None or empty when there is nothing to inject.

        Returns:
            The reset token, or None when the ContextVar did not need to change.
        """
        if not block and _glossary_block.get() is None:
            return None
        return _glossary_block.set(block or None)

    async def _enter_glossary(self, question: str, ctx: Any, tenant: Optional[str]) -> Optional[Token]:
        """Match, render and bind the block. Never raises.

        Args:
            question: The user's question.
            ctx: Request context of the call.
            tenant: Tenant passed explicitly to the call.

        Returns:
            The reset token to hand to :meth:`_exit_glossary`, or None.
        """
        if not self.glossary_enabled or not question:
            return self._bind_glossary(None)
        try:
            resolved = self._glossary_tenant(tenant, ctx)
            view = self._glossary_view(resolved)
            if view is None:
                return self._bind_glossary(None)
            matches = await asyncio.to_thread(view.resolve, question)
            if view.bank.get("entries"):
                try:
                    self._add_glossary_tools()
                except Exception:  # noqa: BLE001 — tool registration must not fail the request
                    self.logger.debug("glossary tool registration skipped", exc_info=True)
            if self.glossary_record_gaps:
                consumed = [tuple(match["span"]) for match in matches]
                candidates = jargon_candidates(question, consumed)
                if candidates:
                    self._schedule_gap_recording(resolved, candidates)
            if not matches:
                return self._bind_glossary(None)
            block = view.render(matches, self.glossary_budget)
            return self._bind_glossary(block)
        except Exception:  # noqa: BLE001 — the glossary must never fail a request
            self.logger.warning("glossary injection skipped", exc_info=True)
            return self._bind_glossary(None)

    def _glossary_request_view(self) -> Optional[GlossaryView]:
        """Return the view of the running call's tenant, else of the request-bound tenant."""
        call_tenant = _glossary_call_tenant.get()
        if call_tenant is not None:
            return self._glossary_view(call_tenant[0])
        tenant: Optional[str] = None
        if self.glossary_tenant_based:
            request_tenant = current_request_tenant()
            default = (
                request_tenant
                if request_tenant is not None
                else (getattr(self, "_tenant_id", None) or getattr(self, "tenant_id", None))
            )
            try:
                tenant = resolve_request_tenant(None, None, default)
            except ValueError:
                tenant = None
        return self._glossary_view(tenant)

    def _add_glossary_tools(self) -> None:
        """Register the glossary toolkit's tools once per instance."""
        if self.__dict__.get("_glossary_tools_added"):
            return

        toolkit = GlossaryToolkit(self._glossary_request_view)
        tools = toolkit.get_tools()
        tool_manager = getattr(self, "tool_manager", None)
        # ToolManager defines __len__, so an empty manager is falsy: test for presence.
        if tool_manager is not None and hasattr(tool_manager, "register_tool"):
            for tool in tools:
                tool_manager.register_tool(tool)
        elif hasattr(self, "_tools"):
            self._tools = getattr(self, "_tools", []) + tools
        self.__dict__["_glossary_tools_added"] = True

    def _schedule_gap_recording(self, tenant: Optional[str], tokens: list[str]) -> None:
        """Start a background gap-recording task for the first existing shared plane."""
        agents_dir = self._glossary_agents_dir()
        if agents_dir is None:
            return

        agent_id = getattr(self, "name", None) or getattr(self, "agent_id", "default")
        try:
            layers = layer_dirs(agents_dir, agent_id, tenant)
        except ValueError:
            return

        plane_dir = next(
            (
                directory
                for layer, directory in layers
                if layer in {"shared_tenant", "shared"} and (directory / DB_NAME).is_file()
            ),
            None,
        )
        if plane_dir is None:
            return

        task = asyncio.create_task(self._record_glossary_gaps(plane_dir, tokens))
        tasks = self.__dict__.setdefault("_glossary_gap_tasks", set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    async def _record_glossary_gaps(self, plane_dir: Path, tokens: list[str]) -> None:
        """Record gap candidates without allowing failures to escape the request."""
        try:
            service = GlossaryService.from_dir(plane_dir, layer="shared", read_only=False)
            await service.record_gaps(tokens)
        except Exception:  # noqa: BLE001 — gap recording is best effort
            self.logger.debug("glossary gap recording failed", exc_info=True)

    def _exit_glossary(self, token: Optional[Token]) -> None:
        """Undo :meth:`_enter_glossary`.

        Args:
            token: Token returned by :meth:`_enter_glossary`.
        """
        if token is None:
            return
        try:
            _glossary_block.reset(token)
        except ValueError:  # finalized in another context (async generator closed elsewhere)
            _glossary_block.set(None)

    def _bind_glossary_tenant(self, tenant: Optional[str], ctx: Any) -> Token:
        """Pin the tenant of this call, so ``define_term`` reads the same planes as the prompt.

        Not every ``ask`` implementation binds the request tenant, and a tool that fell back to the
        instance default would read another tenant's glossary.
        """
        try:
            resolved = self._glossary_tenant(tenant, ctx)
        except Exception:  # noqa: BLE001 — the glossary must never fail a request
            self.logger.debug("glossary tenant resolution failed", exc_info=True)
            resolved = None
        return _glossary_call_tenant.set((resolved,))

    @staticmethod
    def _unbind_glossary_tenant(token: Token) -> None:
        """Undo :meth:`_bind_glossary_tenant`."""
        try:
            _glossary_call_tenant.reset(token)
        except ValueError:  # finalized in another context (async generator closed elsewhere)
            _glossary_call_tenant.set(None)

    async def ask(self, question: str, *args: Any, **kwargs: Any) -> Any:
        """Run the base ``ask`` with the glossary block bound.

        Args:
            question: The user's question.
            *args: Positional arguments of the base method.
            **kwargs: Keyword arguments of the base method.

        Returns:
            The base method's response.
        """
        tenant_token = self._bind_glossary_tenant(kwargs.get("tenant"), kwargs.get("ctx"))
        token = None
        try:
            token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
            return await super().ask(question, *args, **kwargs)  # type: ignore[misc]
        finally:
            self._exit_glossary(token)
            self._unbind_glossary_tenant(tenant_token)

    async def ask_stream(self, question: str, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        """Stream the base ``ask_stream`` with the glossary block bound.

        Args:
            question: The user's question.
            *args: Positional arguments of the base method.
            **kwargs: Keyword arguments of the base method.

        Yields:
            The chunks of the base method.
        """
        # Each step of an async generator runs in the context of whoever drives it, so nothing may stay
        # bound across a ``yield``: resolve once, then bind around each step of the base stream.
        tenant_token = self._bind_glossary_tenant(kwargs.get("tenant"), kwargs.get("ctx"))
        token = None
        try:
            token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
            call_tenant = _glossary_call_tenant.get()
            block = _glossary_block.get()
        finally:
            self._exit_glossary(token)
            self._unbind_glossary_tenant(tenant_token)

        stream = super().ask_stream(question, *args, **kwargs)  # type: ignore[misc]
        iterator = stream.__aiter__()
        try:
            while True:
                tenant_step = _glossary_call_tenant.set(call_tenant)
                block_step = _glossary_block.set(block)
                try:
                    chunk = await iterator.__anext__()
                except StopAsyncIteration:
                    break
                finally:
                    _glossary_block.reset(block_step)
                    _glossary_call_tenant.reset(tenant_step)
                yield chunk
        finally:
            close = getattr(iterator, "aclose", None)
            if close is not None:
                await close()

    async def invoke(self, question: str, *args: Any, **kwargs: Any) -> Any:
        """Run the base ``invoke`` with the glossary block bound.

        Args:
            question: The user's question.
            *args: Positional arguments of the base method.
            **kwargs: Keyword arguments of the base method.

        Returns:
            The base method's response.
        """
        tenant_token = self._bind_glossary_tenant(kwargs.get("tenant"), kwargs.get("ctx"))
        token = None
        try:
            token = await self._enter_glossary(question, kwargs.get("ctx"), kwargs.get("tenant"))
            return await super().invoke(question, *args, **kwargs)  # type: ignore[misc]
        finally:
            self._exit_glossary(token)
            self._unbind_glossary_tenant(tenant_token)

    async def create_system_prompt(self, *args: Any, **kwargs: Any) -> Union[str, List]:
        """Append the bound glossary block to the rendered system prompt.

        The block is appended after template rendering, so definitions stay literal text.

        Args:
            *args: Positional arguments of the base method.
            **kwargs: Keyword arguments of the base method.

        Returns:
            The base prompt, with a trailing non-cacheable segment (list prompts) or the block
            appended (string prompts).
        """
        result = await super().create_system_prompt(*args, **kwargs)  # type: ignore[misc]
        block = _glossary_block.get()
        if not block:
            return result
        if isinstance(result, list):
            return [*result, CacheableSegment(text=f"\n\n{block}", cacheable=False)]
        return f"{result}\n\n{block}"
