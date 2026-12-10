"""Request-local, policy-guarded tools for governed ontology agents (FEAT-1007 M4)."""

from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from parrot.tools.abstract import AbstractTool
from parrot.tools.manager import ToolManager
from parrot.tools.toolkit import AbstractToolkit, effective_access

logger = logging.getLogger(__name__)

Guard = Callable[[dict[str, Any]], None]
"""Raises PermissionError to deny a call, ValueError for a malformed argument."""


class SourceUnavailable(RuntimeError):
    """Raised by a toolkit factory; ``str(exc)`` is a safe, user-visible reason."""


class PolicyGuardedTool(AbstractTool):
    """Wrap a local read-only tool; run ontology guards before it; keep its framework gates."""

    def __init__(self, inner: AbstractTool, guards: Sequence[Guard] = (), *, policy_note: str | None = None) -> None:
        """Copy the inner tool's identity and gate metadata; append ``Ontology policy: <note>``.

        Raises:
            ValueError: When the inner tool is a known write tool or has a remote execution route.
        """
        description = inner.description or f"Tool: {inner.name}"
        if policy_note:
            description = f"{description}\n\nOntology policy: {policy_note}"
        super().__init__(name=inner.name, description=description)

        owner = getattr(getattr(inner, "bound_method", None), "__self__", None)
        method_name = getattr(inner, "_method_name", None)
        owner_access = effective_access(type(owner), method_name) if owner is not None and method_name else None
        routing_access = (inner.routing_meta or {}).get("access")
        if "write" in (getattr(inner, "access", None), routing_access, owner_access):
            raise ValueError(f"Tool {inner.name!r} is a write tool and cannot be ontology-guarded")
        if inner.executor is not None or inner._execution_route() is not None:
            raise ValueError(f"Tool {inner.name!r} has a remote execution route and cannot be ontology-guarded")

        self._inner = inner
        self._guards = tuple(guards)
        self.args_schema = inner.args_schema
        if hasattr(inner, "input_schema"):
            self.input_schema = inner.input_schema
        self.return_direct = getattr(inner, "return_direct", False)
        for attribute in ("bound_method", "_method_name", "_from_prefixed_toolkit", "_required_permissions"):
            if hasattr(inner, attribute):
                setattr(self, attribute, getattr(inner, attribute))
        self.credential_provider = inner.credential_provider
        self.enable_redaction = inner.enable_redaction
        self._tool_output_pipeline = inner._tool_output_pipeline
        self.routing_meta = copy.deepcopy(inner.routing_meta or {})

    def get_schema(self) -> dict[str, Any]:
        """Inner schema with this wrapper's name and policy-annotated description."""
        schema = dict(self._inner.get_schema())
        schema["name"] = self.name
        schema["description"] = self.description
        return schema

    def _execution_route(self) -> Any:
        """Delegate to super; raise ValueError for any non-None route (local-only execution)."""
        route = super()._execution_route()
        if route is not None:
            raise ValueError(f"Tool {self.name!r} is ontology-guarded and must execute in-process")
        return route

    async def _execute(self, **kwargs: Any) -> Any:
        """Run every guard, then the inner tool with this call's permission context."""
        for guard in self._guards:
            guard(kwargs)
        self._inner._current_pctx = self._current_pctx
        try:
            return await self._inner._execute(**kwargs)
        finally:
            self._inner._current_pctx = None


@dataclass
class OntologyToolBundle:
    """Tools of one turn plus the resources that own them."""

    tools: list[AbstractTool] = field(default_factory=list)
    toolkits: list[AbstractToolkit] = field(default_factory=list)
    local_managers: list[ToolManager] = field(default_factory=list)
    source_status: dict[str, str] = field(default_factory=dict)
    authorized_tool_names: list[str] = field(default_factory=list)
    _cleanup_task: asyncio.Task[None] | None = field(default=None, init=False, repr=False)

    async def cleanup(self) -> None:
        """Idempotently release every distinct owning manager via ``cleanup_toolkits()``.

        Cancellation of the caller propagates only after release attempts finish.
        """
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.get_running_loop().create_task(self._release())
        task = self._cleanup_task
        cancelled = False
        while True:
            try:
                await asyncio.shield(task)
                break
            except asyncio.CancelledError:
                if task.done():
                    raise
                cancelled = True
        if cancelled:
            raise asyncio.CancelledError

    async def _release(self) -> None:
        """Run cleanup_toolkits() once per distinct manager; log and isolate ordinary errors."""
        seen: set[int] = set()
        try:
            for manager in tuple(self.local_managers):
                manager_id = id(manager)
                if manager_id in seen:
                    continue
                seen.add(manager_id)
                try:
                    await manager.cleanup_toolkits()
                except Exception as exc:
                    logger.warning("Failed to clean up ontology ToolManager: %s", type(exc).__name__)
        finally:
            self.tools.clear()
            self.toolkits.clear()
            self.local_managers.clear()
