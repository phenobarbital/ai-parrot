"""A form with a Loop is refused with a message, never with a 500 (FEAT-1083)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from parrot_formdesigner.api.handlers import FormAPIHandler
from parrot_formdesigner.api.render import _RENDERERS, _seed_default_renderers, handle_render
from parrot_formdesigner.core import FieldType, FormField, FormSchema, FormSection, RepeatConfig
from parrot_formdesigner.renderers import A2UIFormRenderer
from parrot_formdesigner.renderers.telegram.renderer import TelegramRenderer
from parrot_formdesigner.renderers.telegram.router import TelegramFormRouter
from parrot_formdesigner.services.registry import FormRegistry
from parrot_formdesigner.ui.handlers import FormPageHandler
from parrot_formdesigner.ui.telegram import TelegramWebAppHandler

MESSAGE = "is a repeatable group"


@pytest.fixture
def loop_form() -> FormSchema:
    """A required name and a Loop whose label holds characters a page must escape."""
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Item")
    loop = FormField(
        field_id="sales",
        field_type=FieldType.ARRAY,
        label="<Sales>",
        item_template=FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item]),
        repeat=RepeatConfig(),
    )
    name = FormField(field_id="name", field_type=FieldType.TEXT, label="Name", required=True)
    return FormSchema(
        form_id="loop-form",
        title="Loop",
        tenant="navigator",
        is_public=True,
        sections=[FormSection(section_id="s", fields=[name, loop])],
    )


def _registry(form: FormSchema) -> AsyncMock:
    registry = AsyncMock(spec=FormRegistry)
    registry.get.return_value = form
    registry.get_by_slug.return_value = form
    return registry


def _request(form: FormSchema, *, match_info: dict | None = None, query: dict | None = None, app: dict | None = None):
    request = MagicMock(spec=web.Request)
    request.match_info = {"form_uid": str(form.form_uid), "tenant": "navigator", **(match_info or {})}
    request.query = query or {}
    request.headers = {}
    request.app = app or {}
    request.get = MagicMock(side_effect=lambda key, default=None: "navigator" if key == "tenant" else default)
    request.__contains__ = MagicMock(return_value=False)
    return request


@pytest.fixture
def renderers():
    """The default renderers, restoring the global registry afterwards."""
    snapshot = dict(_RENDERERS)
    _seed_default_renderers()
    yield
    _RENDERERS.clear()
    _RENDERERS.update(snapshot)


@pytest.mark.parametrize("fmt", ["html", "pdf", "adaptive", "audio"])
async def test_render_route_answers_400(renderers, loop_form: FormSchema, fmt: str) -> None:
    request = _request(loop_form, match_info={"format": fmt}, app={"form_registry": _registry(loop_form)})
    response = await handle_render(request)
    assert response.status == 400
    assert MESSAGE in json.loads(response.body)["error"]


async def test_a2ui_dialect_answers_400(loop_form: FormSchema) -> None:
    pytest.importorskip("parrot.outputs.a2ui")
    snapshot = dict(_RENDERERS)
    _RENDERERS["a2ui"] = A2UIFormRenderer()
    registry = FormRegistry()
    await registry.register(loop_form)
    try:
        response = await FormAPIHandler(registry).get_schema(_request(loop_form, query={"dialect": "a2ui"}))
    finally:
        _RENDERERS.clear()
        _RENDERERS.update(snapshot)
    assert response.status == 400
    assert MESSAGE in json.loads(response.body)["error"]


def _assert_refused_page(response: web.Response) -> None:
    assert response.status == 400
    assert response.content_type == "text/html"
    assert MESSAGE in response.text
    assert "&lt;Sales&gt;" in response.text
    assert "<Sales>" not in response.text


async def test_html_page_answers_400(loop_form: FormSchema) -> None:
    handler = FormPageHandler(_registry(loop_form))
    _assert_refused_page(await handler.render_form(_request(loop_form)))


async def test_html_page_shown_again_answers_400(loop_form: FormSchema) -> None:
    handler = FormPageHandler(_registry(loop_form))
    request = _request(loop_form)
    request.post = AsyncMock(return_value={})  # the required name is missing, so the page is rendered again
    _assert_refused_page(await handler.submit_form(request))


async def test_telegram_webapp_page_answers_400(loop_form: FormSchema) -> None:
    response = await TelegramWebAppHandler(registry=_registry(loop_form)).serve_webapp(_request(loop_form))
    assert response.status == 400
    assert MESSAGE in response.text


async def test_telegram_chat_receives_the_message(loop_form: FormSchema) -> None:
    router = TelegramFormRouter(
        renderer=TelegramRenderer(base_url="https://example.com"), registry=_registry(loop_form)
    )
    bot, state = AsyncMock(), AsyncMock()

    await router.start_form("loop-form", 42, bot, state)

    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == 42
    assert MESSAGE in bot.send_message.await_args.args[1]
    state.set_state.assert_not_awaited()


async def test_audio_websocket_answers_an_error(aiohttp_client, loop_form: FormSchema) -> None:
    pytest.importorskip("parrot.voice.handler")
    from tests.formdesigner.audio_ws_harness import FakeLLM, _Env, connect, recv, start

    env = _Env(loop_form, FakeLLM())
    client = await aiohttp_client(env.app)
    ws = await connect(client, env)

    error = (await start(ws, env))[-1]

    assert error["type"] == "error"
    assert error["code"] == "FORM_NOT_SUPPORTED"
    assert MESSAGE in error["message"]
    assert (await recv(ws))["type"] == "_closed"
