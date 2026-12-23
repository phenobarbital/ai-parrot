"""A Loop goes from the HTTP request to the stored submission (FEAT-1083)."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from aiohttp import web
from parrot_formdesigner.api.handlers import FormAPIHandler
from parrot_formdesigner.core import (
    FieldType,
    FormField,
    FormSchema,
    FormSection,
    RepeatConfig,
    resolve_rule_references,
)
from parrot_formdesigner.services.registry import FormRegistry
from parrot_formdesigner.services.submissions import FormSubmissionStorage


def _sales_form() -> FormSchema:
    """A number question that drives a Loop of two required questions."""
    item = FormField(field_id="item", field_type=FieldType.TEXT, label="Which item was sold?", required=True)
    value = FormField(field_id="value", field_type=FieldType.NUMBER, label="Total sale value?", required=True)
    sales = FormField(
        field_id="sales",
        field_type=FieldType.ARRAY,
        label="Sales",
        repeat=RepeatConfig(mode="number", count_field_id="sales_count", entry_label="Sale"),
        constraints={"max_items": 20},
        item_template=FormField(field_id="sale", field_type=FieldType.GROUP, label="Sale", children=[item, value]),
    )
    count = FormField(field_id="sales_count", field_type=FieldType.INTEGER, label="How many sales did you make?")
    form = FormSchema(
        form_id="sales-form",
        title="Sales",
        tenant="navigator",
        is_public=True,
        sections=[FormSection(section_id="s", fields=[count, sales])],
    )
    return resolve_rule_references(form)


async def test_loop_submit_end_to_end(aiohttp_client) -> None:
    form = _sales_form()
    registry = FormRegistry()
    await registry.register(form)
    stored: list[Any] = []
    storage = MagicMock(spec=FormSubmissionStorage)
    storage.store = AsyncMock(side_effect=lambda submission, *args, **kwargs: stored.append(submission) or "sub-1")
    handler = FormAPIHandler(registry=registry, submission_storage=storage)

    async def _submit(request: web.Request) -> web.Response:
        request["tenant"] = request.match_info["tenant"]
        return await handler.submit_data(request)

    app = web.Application()
    app.router.add_post("/api/v1/{tenant}/forms/{form_uid}/data", _submit)
    client = await aiohttp_client(app)
    url = f"/api/v1/navigator/forms/{form.form_uid}/data"
    printer = {"item": "Printer", "value": "249"}
    ink = {"item": "Ink", "value": 18}

    response = await client.post(url, json={"sales_count": 2, "sales": [printer, ink]})
    assert response.status == 200, await response.text()
    assert len(stored) == 1
    assert stored[0].data["sales"] == [{"item": "Printer", "value": 249.0}, {"item": "Ink", "value": 18}]

    response = await client.post(url, json={"sales_count": 2, "sales": [printer, {"value": 18}]})
    assert response.status == 422
    errors = (await response.json())["errors"]
    assert errors == {"sales[1].item": ["Sale 2: Which item was sold? is required"]}

    response = await client.post(url, json={"sales_count": 3, "sales": [printer, ink]})
    assert response.status == 422
    assert (await response.json())["errors"] == {"sales": ["Sales: 3 entries expected, 2 received"]}
    assert len(stored) == 1
