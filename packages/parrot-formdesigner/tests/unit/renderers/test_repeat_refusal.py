"""Renderers that cannot fill a Loop refuse the form (FEAT-1083)."""

import pytest
from parrot_formdesigner.core import FieldType, FormField, FormSchema, FormSection, RepeatConfig
from parrot_formdesigner.core.repeat import RepeatNotSupportedError
from parrot_formdesigner.renderers import (
    AdaptiveCardRenderer,
    HTML5Renderer,
    JsonSchemaRenderer,
    TeamsFormRenderer,
)
from parrot_formdesigner.renderers.a2ui import A2UIFormRenderer
from parrot_formdesigner.renderers.audio import AudioFormRenderer
from parrot_formdesigner.renderers.pdf import PdfRenderer
from parrot_formdesigner.renderers.telegram import TelegramRenderer
from parrot_formdesigner.renderers.xforms import XFormsRenderer


def _form(loop: bool) -> FormSchema:
    """One name question and an ARRAY that is a Loop when ``loop``."""
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Item")
    if loop:
        template = FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item])
    else:
        template = item
    array = FormField(
        field_id="sales",
        field_type=FieldType.ARRAY,
        label={"en": "My sales"},
        item_template=template,
        repeat=RepeatConfig() if loop else None,
    )
    name = FormField(field_id="name", field_type=FieldType.TEXT, label="Name")
    return FormSchema(
        form_id="r",
        title="R",
        tenant="acme",
        is_public=True,
        sections=[FormSection(section_id="s", fields=[name, array])],
    )


def _teams() -> TeamsFormRenderer:
    return TeamsFormRenderer("https://forms.test/", api_base_path="/api/v1", ui_base_path="", signing_secret="s")


RENDERS = {
    "html5": lambda form: HTML5Renderer().render(form),
    "a2ui": lambda form: A2UIFormRenderer().render(form),
    "adaptive_card": lambda form: AdaptiveCardRenderer().render(form),
    "adaptive_card_section": lambda form: AdaptiveCardRenderer().render_section(form, 0),
    "teams": lambda form: _teams().render(form, tenant="acme"),
    "teams_section": lambda form: _teams().render_section(form, 0, tenant="acme"),
    "pdf": lambda form: PdfRenderer().render(form),
    "telegram": lambda form: TelegramRenderer(base_url="https://example.com").render(form),
    "audio": lambda form: AudioFormRenderer().render(form),
}


@pytest.mark.parametrize("name", RENDERS)
async def test_renderers_refuse_loop(name: str) -> None:
    with pytest.raises(RepeatNotSupportedError, match="'My sales' is a repeatable group"):
        await RENDERS[name](_form(loop=True))


@pytest.mark.parametrize("name", RENDERS)
async def test_renderers_accept_a_plain_array(name: str) -> None:
    assert await RENDERS[name](_form(loop=False))


def test_audio_questions_refuse_loop() -> None:
    with pytest.raises(RepeatNotSupportedError):
        AudioFormRenderer().split_into_questions(_form(loop=True))


@pytest.mark.parametrize("renderer", [XFormsRenderer, JsonSchemaRenderer])
async def test_renderers_that_can_express_a_repetition(renderer: type) -> None:
    assert await renderer().render(_form(loop=True))
