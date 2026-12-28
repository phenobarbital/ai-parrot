"""Result envelopes of the FEAT-936 field-service tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .entities import Many2one, StockPicking
from .envelopes import BinaryFieldResult
from .fieldservice_entities import FsmActivity, FsmLocation, FsmOrder


class LoadingSummaryLine(BaseModel):
    """Loaded quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    total_qty: float


class ReturnSummaryLine(BaseModel):
    """Remaining draft-return quantity of one product in one unit of measure."""

    product_id: int
    product_name: str
    uom_id: int
    qty_to_return: float


class FsmReturnDraftResult(BaseModel):
    """Outcome of create_return_draft; ``partial`` keeps the created picking when a later step fails."""

    status: Literal["created", "denied", "conflict", "partial", "error"]
    picking: StockPicking | None = None
    attachment: BinaryFieldResult | None = None
    warnings: list[str] = Field(default_factory=list)


class FsmPickingOutcome(BaseModel):
    """Read-back outcome of one picking; wizard identifiers only, never a raw action/context dump."""

    picking_id: int
    status: Literal["validated", "already_done", "wizard_required", "unchanged", "error", "not_attempted"]
    state: str | None = None
    wizard_model: str | None = None
    wizard_id: int | None = None
    message: str | None = None


class FsmValidationResult(BaseModel):
    """Selected batch plus per-picking outcomes; ``ok`` only when every picking reached the terminal state."""

    ok: bool
    status: Literal["validated", "no_work", "denied", "partial", "blocked", "error"]
    picking_ids: list[int] = Field(default_factory=list)
    outcomes: list[FsmPickingOutcome] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class FsmActivityOutcome(BaseModel):
    """What happened to one requested activity (FEAT-1044 §2.9)."""

    activity_id: int
    name: str | None = None
    outcome: Literal["done", "error", "unknown", "not_attempted"]
    completed_by: Many2one = None
    warnings: list[str] = Field(default_factory=list)  # §2.9 matrix codes + author codes
    detail: str | None = None  # _user_error_message(exc) when outcome == "error"; never a raw fault


class FsmActivitiesResult(BaseModel):
    """Result of complete_fso_activities (§2.11 tables)."""

    order_id: int
    status: Literal["done", "partial", "denied", "conflict", "blocked", "error"]
    activities: list[FsmActivityOutcome] = Field(default_factory=list)
    activities_applied: bool | None = False  # None = cannot be known (§2.10)
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None


class FsmStageResult(BaseModel):
    """Before/after stage of complete_fso; ``applied`` is True only when this call changed state."""

    order_id: int
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error", "partial"]
    applied: bool
    from_stage: Many2one = None
    stage_id: Many2one = None
    stage_name: str | None = None
    method_used: str | None = None
    warnings: list[str] = Field(default_factory=list)
    detail: str | None = None  # Odoo's user-facing message (UserError/ValidationError…), one line, ≤ 200 chars
    activities: list[FsmActivityOutcome] = Field(default_factory=list)  # FEAT-1044: outcomes when activity_ids given
    activities_applied: bool | None = False  # FEAT-1044 §2.10; `applied` keeps its order-only meaning


class FsmMoveLine(BaseModel):
    """One stock move of an order's picking (v0.6); quantities are in the move's own unit of measure."""

    move_id: int
    product_id: int
    product_name: str
    uom_id: int
    demand_qty: float
    done_qty: float
    state: str
    returned_move_id: int | None = None


class FsmPickingDetail(BaseModel):
    """One non-cancelled delivery or return picking of the order with its move lines (v0.6)."""

    picking_id: int
    name: str | None = None
    state: str
    picking_type_code: Literal["outgoing", "incoming"]
    location_id: Many2one = None
    location_dest_id: Many2one = None
    date_done: str | None = None
    lines: list[FsmMoveLine] = Field(default_factory=list)


class FsmOrderDetail(BaseModel):
    """Read-only view of one order (v0.6): order, kiosk, deliveries, returns and the returns_pending flag."""

    order: FsmOrder
    location: FsmLocation | None = None
    deliveries: list[FsmPickingDetail] = Field(default_factory=list)
    returns: list[FsmPickingDetail] = Field(default_factory=list)
    returns_pending: bool = False
    activities: list[FsmActivity] = Field(default_factory=list)  # FEAT-1044; [] + a warning when unsupported/unreadable
    activities_pending: list[str] = Field(default_factory=list)  # names of required activities still todo
    warnings: list[str] = Field(default_factory=list)  # e.g. ``kiosk_unreadable`` (location left None)
