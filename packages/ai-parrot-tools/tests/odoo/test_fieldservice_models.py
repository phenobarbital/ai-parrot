"""FEAT-936 — FSM model validation (spec §4 test_fsm_input_validation / test_fsm_wire_normalization)."""

from __future__ import annotations

import base64

import pytest
from pydantic import ValidationError

from parrot_tools.odoo.models.fieldservice_entities import FsmLocation, FsmOrder
from parrot_tools.odoo.models.fieldservice_envelopes import (
    FsmMoveLine,
    FsmOrderDetail,
    FsmPickingDetail,
    FsmStageResult,
    FsmValidationResult,
)
from parrot_tools.odoo.models.fieldservice_inputs import (
    CompleteFsoInput,
    CreateReturnDraftInput,
    GetFsoDetailInput,
    GetLoadingSummaryInput,
    GetTodayFsosInput,
    ReturnLine,
    ValidateLoadingPickInput,
)


@pytest.mark.parametrize("bad", [0, -1])
def test_ids_must_be_positive(bad: int) -> None:
    with pytest.raises(ValidationError):
        GetTodayFsosInput(rep_id=bad)
    with pytest.raises(ValidationError):
        CompleteFsoInput(order_id=bad)


@pytest.mark.parametrize("bad", ["2026-13-01", "2026-1-5", "15/12/2026", "today", ""])
def test_date_is_strict_iso(bad: str) -> None:
    with pytest.raises(ValidationError):
        GetLoadingSummaryInput(rep_id=1, date=bad)


def test_date_optional_and_valid() -> None:
    assert GetLoadingSummaryInput(rep_id=1).date is None
    assert GetLoadingSummaryInput(rep_id=1, date="2026-12-15").date == "2026-12-15"


def test_pin_keeps_leading_zeroes() -> None:
    assert ValidateLoadingPickInput(rep_id=1, pin="0042").pin == "0042"


@pytest.mark.parametrize("bad", ["12a4", "", " 1234", "12.4", "98x76"])
def test_pin_rejected_without_echo(bad: str) -> None:
    with pytest.raises(ValidationError) as exc_info:
        ValidateLoadingPickInput(rep_id=1, pin=bad)
    if bad.strip():
        assert bad not in str(exc_info.value)
        assert bad not in repr(exc_info.value.errors())
        assert bad not in exc_info.value.json()
        assert exc_info.value.__context__ is None


@pytest.mark.parametrize("qty", [0, -1, float("inf"), float("nan")])
def test_return_quantity_positive_finite(qty: float) -> None:
    with pytest.raises(ValidationError):
        ReturnLine(product_id=1, quantity=qty)


def test_return_draft_rules() -> None:
    line = {"product_id": 7, "quantity": 2}
    base = {"order_id": 1, "lines": [line], "reason": "damaged"}
    assert CreateReturnDraftInput(**base).reason == "damaged"

    with pytest.raises(ValidationError):
        CreateReturnDraftInput(**{**base, "lines": []})
    with pytest.raises(ValidationError):
        CreateReturnDraftInput(**{**base, "lines": [line, {"product_id": 7, "quantity": 1}]})
    with pytest.raises(ValidationError):
        CreateReturnDraftInput(**{**base, "reason": "  "})
    for bad_photo in (
        "/etc/passwd",
        "hello",
        "C:\\photo.png",
        "file:///tmp/x.png",
        "https://example.com/p.png",
        "http://169.254.169.254/latest/meta-data/",
    ):
        with pytest.raises(ValidationError):
            CreateReturnDraftInput(**{**base, "photo": bad_photo})

    for not_an_image in ("test", "none", base64.b64encode(b"x").decode(), base64.b64encode(b"hello world").decode()):
        with pytest.raises(ValidationError):  # strict base64 that is not an image
            CreateReturnDraftInput(**{**base, "photo": not_an_image})
    jpeg = base64.b64encode(b"\xff\xd8\xff\xe0\x00\x10JFIF").decode()
    assert CreateReturnDraftInput(**{**base, "photo": jpeg}).photo == jpeg
    png = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00").decode()
    assert CreateReturnDraftInput(**{**base, "photo": f"data:image/png;base64,{png}"}).photo == png  # bare base64 kept
    webp = base64.b64encode(b"RIFF\x00\x00\x00\x00WEBPVP8 ").decode()
    assert CreateReturnDraftInput(**{**base, "photo": webp}).photo == webp
    assert CreateReturnDraftInput(**{**base, "reason": "  padded  "}).reason == "padded"

    mixed = CreateReturnDraftInput(order_id=1, lines=[ReturnLine(product_id=1, quantity=1), line], reason="r")
    assert [item.product_id for item in mixed.lines] == [1, 7]


def test_entities_preserve_extras_and_nulls() -> None:
    order = FsmOrder(id=5, rep_id=3, person_id=[3, "Rep"], foo="bar")
    assert order.model_extra["foo"] == "bar"
    assert order.stage_id is None and order.route_sequence is None
    loc = FsmLocation(id=9)
    assert loc.latitude is None and loc.longitude is None and loc.planogram_ref is None


def test_order_rep_id_optional_never_fabricated() -> None:
    assert FsmOrder(id=5).rep_id is None
    assert FsmOrder(id=5, rep_id=3).rep_id == 3
    with pytest.raises(ValidationError):
        FsmOrder(id=5, rep_id="x")


def test_envelope_defaults() -> None:
    result = FsmStageResult(order_id=1, status="blocked", applied=False, warnings=["returns_pending"])
    assert result.warnings == ["returns_pending"]
    assert FsmValidationResult(ok=False, status="no_work").outcomes == []
    with pytest.raises(ValidationError):
        FsmStageResult(order_id=1, status="returns_pending", applied=False)


@pytest.mark.parametrize("bad", [0, -1])
def test_fso_detail_input_validation(bad: int) -> None:
    with pytest.raises(ValidationError):
        GetFsoDetailInput(order_id=bad)
    assert GetFsoDetailInput(order_id=1).order_id == 1


def test_detail_envelopes_shape_and_defaults() -> None:
    with pytest.raises(ValidationError):
        FsmPickingDetail(picking_id=1, state="assigned", picking_type_code="internal")
    picking = FsmPickingDetail(picking_id=1, state="assigned", picking_type_code="incoming")
    assert picking.lines == []
    assert picking.name is None
    assert picking.location_id is None
    assert picking.location_dest_id is None
    assert picking.date_done is None
    line = FsmMoveLine(move_id=1, product_id=2, product_name="P", uom_id=1, demand_qty=1, done_qty=0, state="done")
    assert line.returned_move_id is None
    detail = FsmOrderDetail(order=FsmOrder(id=5))
    assert detail.deliveries == []
    assert detail.returns == []
    assert detail.returns_pending is False
    assert detail.location is None
