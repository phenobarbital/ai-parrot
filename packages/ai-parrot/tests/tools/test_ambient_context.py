"""Concurrent callers never see each other's identity through shared clients or tools."""

import asyncio

import pytest

from parrot.auth.permission import PermissionContext, UserSession
from parrot.tools.abstract import AbstractTool
from parrot.tools.ambient_context import (
    ambient_permission_context,
    bind_ambient_permission_context,
    scoped_permission_context,
)
from parrot.tools.manager import ToolManager


def _context(user: str) -> PermissionContext:
    return PermissionContext(session=UserSession(user_id=user, tenant_id=user, roles=frozenset()))


class _WhoAmI(AbstractTool):
    name = "who_am_i"
    description = "Return the caller seen after an await."

    async def _execute(self, **kwargs) -> str:
        await asyncio.sleep(0.02)
        pctx = self._current_pctx
        return pctx.session.user_id if pctx else "nobody"


@pytest.mark.asyncio
async def test_shared_tool_instance_keeps_each_callers_context() -> None:
    tool = _WhoAmI()

    async def _call(user: str) -> str:
        return (await tool.execute(_permission_context=_context(user))).result

    assert await asyncio.gather(_call("alice"), _call("bob")) == ["alice", "bob"]
    assert tool._current_pctx is None


@pytest.mark.asyncio
async def test_marker_on_a_shared_client_resolves_per_task() -> None:
    manager = ToolManager()
    manager.register_tool(_WhoAmI())
    client: dict[str, object] = {}

    @scoped_permission_context
    async def _ask(user: str | None) -> str:
        client["pctx"] = bind_ambient_permission_context(_context(user) if user else None)
        await asyncio.sleep(0.01)
        return await manager.execute_tool("who_am_i", {}, permission_context=client["pctx"])

    assert await asyncio.gather(_ask("alice"), _ask("bob")) == ["alice", "bob"]
    # The next caller without an identity inherits nobody's.
    assert await _ask(None) == "nobody"
    assert ambient_permission_context() is None


@pytest.mark.asyncio
async def test_stream_keeps_its_own_identity_and_closes_with_the_consumer() -> None:
    closed: list[str] = []

    @scoped_permission_context
    async def _stream(user: str):
        bind_ambient_permission_context(_context(user))
        try:
            while True:
                yield ambient_permission_context().session.user_id
        finally:
            closed.append(user)

    alice, bob = _stream("alice"), _stream("bob")
    assert await alice.__anext__() == "alice"
    assert ambient_permission_context() is None  # nothing stays with the consumer
    assert await bob.__anext__() == "bob"
    assert await alice.__anext__() == "alice"
    # A step run from another task still sees the stream's own caller.
    assert await asyncio.create_task(alice.__anext__()) == "alice"

    await alice.aclose()
    assert closed == ["alice"]
    await bob.aclose()


def test_unverified_identity_is_anonymous_to_the_catalog() -> None:
    from parrot.datacatalog.caller import UNVERIFIED_IDENTITY, CallerScope

    pctx = _context("mallory")
    pctx.session.metadata[UNVERIFIED_IDENTITY] = True

    assert CallerScope.from_permission_context(pctx).anonymous
