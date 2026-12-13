"""An A2A sender names itself, so nothing built from that name may reach restricted catalog data."""

from types import SimpleNamespace

import pytest

from parrot.a2a.server import A2AServer
from parrot.auth.permission import build_principal_context
from parrot.datacatalog.caller import bind_caller, current_caller


class _Agent:
    name = "agent"

    async def ask(self, question: str, **kwargs) -> bool:
        # What a tool does when it builds its own context from the forwarded user id.
        bind_caller(build_principal_context(principal=kwargs["user_id"], channel="tool"))
        return current_caller().anonymous


@pytest.mark.asyncio
async def test_text_path_stays_anonymous_to_the_catalog() -> None:
    server = SimpleNamespace(agent=_Agent(), _build_ask_kwargs=lambda message: {})
    server._unverified_caller = lambda user_id: A2AServer._unverified_caller(server, user_id)

    assert await A2AServer._ask_agent(server, "hi", SimpleNamespace(context_id=None), user_id="boss@corp") is True
