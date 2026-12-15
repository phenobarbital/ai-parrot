"""Result envelopes of the FEAT-936 field-service tools."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .entities import Many2one, StockPicking
from .envelopes import BinaryFieldResult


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


class FsmStageResult(BaseModel):
    """Before/after stage of complete_fso; ``applied`` is True only when this call changed state."""

    order_id: int
    status: Literal["completed", "already_complete", "denied", "conflict", "blocked", "error"]
    applied: bool
    from_stage: Many2one = None
    stage_id: Many2one = None
    stage_name: str | None = None
    method_used: str | None = None
    warnings: list[str] = Field(default_factory=list)
