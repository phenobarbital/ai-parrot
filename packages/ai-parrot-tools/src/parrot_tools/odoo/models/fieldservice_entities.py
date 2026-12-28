"""Normalized OCA field-service entities (FEAT-936).

Wire rows keep unknown fields (``extra="allow"``); the declared fields are normalized keys,
not asserted Odoo field names (spec §2 Data Models, §8 Q1/Q3).
"""

from __future__ import annotations

from typing import Literal

from .entities import Many2one, _OdooEntity


class FsmOrder(_OdooEntity):
    """Normalized OCA field-service order; keeps unknown wire fields without guessing mappings."""

    name: str | None = None
    stage_id: Many2one = None
    rep_id: int | None = None  # normalized: fsm.order.person_id[0]; None = unassigned (spec v0.6 §2)
    location_id: Many2one = None
    scheduled_start: str | None = None  # normalized: scheduled_date_start
    route_sequence: int | None = None  # no route order exists in the target deployment (§8 Q1)


class FsmLocation(_OdooEntity):
    """Kiosk identity, address, coordinates and planogram from the verified relations (§8 Q3)."""

    name: str | None = None
    partner_id: Many2one = None
    address: str | None = None
    latitude: float | None = None  # None when unknown; never a fabricated 0.0
    longitude: float | None = None
    planogram_ref: str | None = None


class FsmActivity(_OdooEntity):
    """One OCA ``fsm.activity`` of an order (FEAT-1044); ``id`` is the activity id (entity convention)."""

    name: str | None = None
    required: bool = False
    state: Literal["todo", "done", "cancel"] | None = None  # OCA 16.0 selection
    sequence: int | None = None
    completed_by: Many2one = None
    completed_on: str | None = None
