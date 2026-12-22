"""AgentTalk's optional CORS allowlist, exercised through real aiohttp_cors preflight and responses."""
import aiohttp_cors
import pytest
from aiohttp import web

from parrot.handlers import agenttalk_cors
from parrot.handlers.agenttalk_cors import SETTING, AgentTalkCorsMixin

ALLOWED = "https://reports.example.com"
OTHER = "https://evil.example.com"


class _View(AgentTalkCorsMixin, aiohttp_cors.CorsViewMixin, web.View):
    async def post(self) -> web.Response:
        return web.json_response({"ok": True})


@pytest.fixture
def setting(monkeypatch):
    def apply(value):
        monkeypatch.setattr(
            agenttalk_cors.config, "get", lambda key, fallback=None: value if key == SETTING else fallback
        )

    return apply


@pytest.fixture
async def client(aiohttp_client):
    app = web.Application()
    default = aiohttp_cors.ResourceOptions(
        allow_credentials=True, expose_headers="*", allow_headers="*", allow_methods="*"
    )
    cors = aiohttp_cors.setup(app, defaults={"*": default})
    cors.add(app.router.add_view("/chat", _View))
    return await aiohttp_client(app)


async def _probe(client, origin):
    preflight = await client.options("/chat", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
    actual = await client.post("/chat", headers={"Origin": origin})
    return preflight.status, actual.status


@pytest.mark.parametrize("value", ["", "  "])
async def test_unset_keeps_the_default(client, setting, value):
    setting(value)
    assert await _probe(client, OTHER) == (200, 200)


async def test_allowlist_admits_only_listed_origins(client, setting):
    setting(f"{ALLOWED}/, *")
    assert await _probe(client, ALLOWED) == (200, 200)
    assert await _probe(client, OTHER) == (403, 403)


async def test_none_denies_every_origin(client, setting):
    setting("none")
    assert await _probe(client, ALLOWED) == (403, 403)


async def test_same_origin_and_non_browser_requests_still_run(client, setting):
    setting("none")
    own = str(client.make_url("/")).rstrip("/")
    assert (await client.post("/chat", headers={"Origin": own})).status == 200
    assert (await client.post("/chat", headers={"Origin": OTHER, "Sec-Fetch-Site": "same-origin"})).status == 200
    assert (await client.post("/chat")).status == 200


def test_agent_talk_views_use_the_allowlist():
    from parrot.handlers.agent import AgentTalk

    assert AgentTalk.get_request_config.__func__ is AgentTalkCorsMixin.get_request_config.__func__
    assert AgentTalk.__mro__.index(AgentTalkCorsMixin) < AgentTalk.__mro__.index(web.View)
